#!/usr/bin/env python3
r"""
pattern_io.py - pattern pieces read from SVG and DXF files (IMPROVEMENTS.md, 60).

    python tools\pattern_io.py coat.svg                        what is in the file: pieces, scale, layers
    python tools\pattern_io.py coat.dxf --unit in --json coat.json
    python tools\pattern_io.py coat.svg --layer "Size 12" --lines cut --allowance 10
    python tools\pattern_io.py --selftest

What it reads
    SVG     paths (curves stay curves), basic shapes, <use>, nested transforms, Inkscape and Illustrator
            layers, text; this app's own classes (cut, seam, notch, grain, mark ...) and FreeSewing's
    DXF     text DXF of any version: LINE, POLYLINE, LWPOLYLINE, ARC, CIRCLE, ELLIPSE, SPLINE, POINT, TEXT,
            MTEXT, blocks and inserts, $INSUNITS; this app's own layers, and the numbered layers of the
            AAMA / ASTM D6673 pattern DXF
    VAL, SM2D   patterns of Valentina and Seamly2D, drafted from body measurements (seamly.py)

The result is a list of pattern_doc pieces (mm, y down) and a report of what each line in the file became and
what was left out. Nothing is guessed in silence: a file that does not say how big it is raises NeedsScale with
the sizes the likely answers would give, and a piece that cannot be cut safely is refused with the reason.

Written from the public format references in docs/open_pattern_resources.md; no code from any other program.
"""
import argparse
import copy
import json
import math
import os
import re
import sys
from collections import Counter, OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import pattern_doc  # noqa: E402

EXTENSIONS = (".svg", ".dxf", ".val", ".sm2d")          # the last two are drafted from measurements (seamly.py)
MAX_BYTES = 60 * 1024 * 1024
MAX_SHAPES = 150000         # lines and marks in one drawing, copies of a block or symbol counted each time
MAX_COPIES = 20000          # of these, copies within copies: a small file can ask for millions
FLAT = 0.05                 # mm: how far a flattened curve may stray from the file's own
JOIN, GAP = 0.1, 1.0        # mm: line ends this close are one point; a gap up to GAP is closed, and said
CORNER_DEG = 25.0           # an outline that turns more than this has a corner: a new edge begins
MIN_AREA = 300.0            # mm2: a closed line smaller than this is a mark, not a piece
MAX_ALLOWANCE = 60.0        # mm: two outlines further apart than this are not one piece's cut and stitching line
UNITS = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8, "pt": 25.4 / 72, "pc": 25.4 / 6,
         "q": 0.25, "px": 25.4 / 96}
SVG_TEXT = 0.9 * 0.3528 * 1.6            # mm of SVG font size per unit of a piece's text size (export.piece_marks)


class FormatError(ValueError):
    """A file that cannot be read as a pattern; the message says why."""


class NeedsScale(FormatError):
    """The file does not say how long its units are. .choices: [(words, mm per unit, width mm, height mm)]."""

    def __init__(self, why, choices):
        self.choices = choices
        super().__init__("%s Say how big it is: %s." % (why, "; ".join(
            "%s makes it %.0f x %.0f mm" % (w, a, b) for w, _k, a, b in choices)))


# ------------------------------------------------------------------ what a file holds

class Shape:
    """One thing drawn in a file, in the file's own units (y down). kind: path, text or point."""

    def __init__(self, kind, layer="", scope="", role=None, **kw):
        self.kind, self.layer, self.scope, self.role = kind, layer, scope, role
        self.start, self.segs, self.closed = None, [], False       # path: segs are ("L", p) or ("C", c1, c2, p)
        self.at, self.text, self.size, self.rot = None, "", 0.0, 0.0
        self.hidden, self.style, self.names, self.twice = False, "mark", (), False
        self.pts = None                                             # filled in by build(): mm
        self.__dict__.update(kw)

    def ends(self):
        return self.start, (self.segs[-1][-1] if self.segs else self.start)


class Drawing:
    def __init__(self, path, kind):
        self.path, self.kind = path, kind
        self.shapes, self.copies = [], 0
        self.mm = None                      # mm per unit, or None when the file does not say
        self.scale_words = ""
        self.why_no_scale = ""
        self.square = None                  # what the 100 mm square of this app's files measures, in the drawing's units
        self.maker = ""                     # "this app", "FreeSewing", "AAMA / ASTM" or ""
        self.dropped = Counter()
        self.scopes = OrderedDict()         # scope -> the name its group or block has
        self.fabric = {}                    # scope -> fabric, where the file says it
        self.cuts = {}                      # scope -> [(fabric, how many, how)], where the file says it
        self.refused, self.told = [], []    # pieces the reader itself could not make (name, why, []), and what else to say

    def put(self, s, depth=0):
        self.copies += depth > 1
        if len(self.shapes) >= MAX_SHAPES or self.copies > MAX_COPIES:
            raise FormatError("there are too many lines in this drawing (%s)" % (
                "copies of copies" if self.copies > MAX_COPIES else "more than %d" % MAX_SHAPES))
        self.shapes.append(s)

    def layers(self):
        """[(name, shown in the file, how many lines and marks)] in the order of the file."""
        out = OrderedDict()
        for s in self.shapes:
            q = out.setdefault(s.layer, [False, 0])
            q[0] |= not s.hidden
            q[1] += 1
        return [(k, v[0], v[1]) for k, v in out.items()]


def P(x, y):
    return np.array([float(x), float(y)])


# ------------------------------------------------------------------ affine maps: (2x2, offset)

IDENTITY = (np.eye(2), np.zeros(2))


def _mul(a, b):
    """a after b."""
    return a[0] @ b[0], a[0] @ b[1] + a[1]


def _ap(t, p):
    return t[0] @ np.asarray(p, float) + t[1]


def _moved(s, t):
    """A shape with a map applied to it (curves: to their control points, which is exact)."""
    if s.start is not None:
        s.start = _ap(t, s.start)
        s.segs = [(q[0],) + tuple(_ap(t, p) for p in q[1:]) for q in s.segs]
    if s.at is not None:
        s.at = _ap(t, s.at)
        s.size *= math.sqrt(abs(np.linalg.det(t[0])))
        u = t[0] @ np.array([math.cos(math.radians(s.rot)), math.sin(math.radians(s.rot))])
        s.rot = math.degrees(math.atan2(u[1], u[0]))
    return s


def _arc_cubics(c, ax, ay, a0, a1):
    """An arc of the ellipse c + ax cos t + ay sin t as cubics, an eighth of a turn each (true to 1e-6 of the radius)."""
    n = max(1, int(math.ceil(abs(a1 - a0) / (math.pi / 4) - 1e-9)))
    h = (a1 - a0) / n
    k = 4.0 / 3.0 * math.tan(h / 4)
    at = lambda t: c + ax * math.cos(t) + ay * math.sin(t)
    d = lambda t: -ax * math.sin(t) + ay * math.cos(t)
    return [("C", at(a0 + h * i) + k * d(a0 + h * i), at(a0 + h * (i + 1)) - k * d(a0 + h * (i + 1)), at(a0 + h * (i + 1)))
            for i in range(n)]


def _flat(start, segs, tol):
    """[points of each segment, its own start left out]."""
    out, cur = [], start
    for q in segs:
        if q[0] == "L":
            pts = [q[1]]
        else:
            pts = [cur]
            pattern_doc._flat_cubic(cur, q[1], q[2], q[3], tol, pts)
            pts = pts[1:]
        out.append(pts)
        cur = q[-1]
    return out


# ------------------------------------------------------------------ what a layer or class name means

ROLE_WORDS = (                  # the first that fits
    ("ignore", r"\b(ignore|hidden|template|guides?|background|frame|border|title ?block|defpoints)\b"),
    ("fold", r"\b(on (the )?fold|cut ?on ?fold|mirror( ?line)?|fold ?edge)\b"),
    ("cut", r"\b(seam ?allowances?|allowances?|sa|cut(ting)?( ?lines?)?|cutlines?|boundary|outlines?|contours?|perimeter)\b"),
    ("seam", r"\b(seams?( ?lines?)?|sew(ing)?( ?lines?)?|stitch(ing)?( ?lines?)?|sewline)\b"),
    ("notch", r"\b(notch(es)?|balance ?marks?)\b"),
    ("grain", r"\b(grain( ?lines?)?|straight ?grain)\b"),
    ("drill", r"\b(drill( ?holes?)?|punch)\b"),
    ("text", r"\b(texts?|labels?|annotations?|titles?)\b"),
    ("mark", r"\b(marks?|marking|internals?|darts?|pockets?|placement|details?|folds?|buttons?|buttonholes?)\b"),
)


def role_of(name):
    """What a layer called `name` holds, by the words in it; None when they do not say."""
    words = re.sub(r"[_\-./]+", " ", re.sub(r"([a-z])([A-Z])", r"\1 \2", str(name or ""))).lower()
    return next((r for r, pat in ROLE_WORDS if re.search(pat, words)), None)


ROLES = ("cut", "seam", "notch", "grain", "fold", "mark", "drill", "button", "hole", "text", "ignore")


# ------------------------------------------------------------------ SVG

SVG_NS = "http://www.w3.org/2000/svg"
INK = "{http://www.inkscape.org/namespaces/inkscape}"
XLINK = "{http://www.w3.org/1999/xlink}href"
NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
SKIP = {"defs", "symbol", "clipPath", "mask", "pattern", "marker", "metadata", "title", "desc", "style", "script",
        "namedview", "linearGradient", "radialGradient", "filter"}


def _number(v):
    """A number in a file. One without end (1e999, nan) is no length: FormatError."""
    x = float(v)
    if not math.isfinite(x):
        raise FormatError("the file has a number without end in it (%s)" % str(v).strip()[:20])
    return x


def _nums(s):
    return [_number(v) for v in NUM.findall(s or "")]


def _length(s):
    """'210mm' -> (210.0, 'mm'); (None, '') when there is none."""
    m = re.match(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([a-zA-Z%]*)\s*$", s or "")
    return (_number(m.group(1)), m.group(2).lower()) if m else (None, "")


def _svg_transform(s):
    out = IDENTITY
    for name, args in re.findall(r"([a-zA-Z]+)\s*\(([^)]*)\)", s or ""):
        v = _nums(args)
        try:
            if name == "matrix":
                t = (np.array([[v[0], v[2]], [v[1], v[3]]]), P(v[4], v[5]))
            elif name == "translate":
                t = (np.eye(2), P(v[0], v[1] if len(v) > 1 else 0))
            elif name == "scale":
                t = (np.diag([v[0], v[1] if len(v) > 1 else v[0]]), np.zeros(2))
            elif name == "rotate":
                a = math.radians(v[0])
                R = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
                c = P(v[1], v[2]) if len(v) > 2 else np.zeros(2)
                t = (R, c - R @ c)
            elif name in ("skewX", "skewY"):
                k = math.tan(math.radians(v[0]))
                t = (np.array([[1, k], [0, 1]]) if name == "skewX" else np.array([[1, 0], [k, 1]]), np.zeros(2))
            else:
                continue
        except IndexError:
            raise FormatError("a transform in the file is not complete: %s(%s)" % (name, args))
        out = _mul(out, t)
    return out


def svg_path(d):
    """[(start, segments, closed)] of an SVG path's subpaths; every curve as a cubic."""
    i, n = 0, len(d)
    subs, cur, start, segs = [], np.zeros(2), None, []
    last_c = last_q = None

    def gap():
        nonlocal i
        while i < n and d[i] in " \t\r\n,":
            i += 1

    def number():
        nonlocal i
        gap()
        m = NUM.match(d, i)
        if not m:
            raise FormatError("a path in the file cannot be read near %r" % d[max(0, i - 10):i + 10])
        i = m.end()
        return _number(m.group())

    def flag():
        nonlocal i
        gap()
        if i >= n or d[i] not in "01":
            raise FormatError("an arc in the file cannot be read near %r" % d[max(0, i - 10):i + 10])
        i += 1
        return d[i - 1] == "1"

    def end(closed):
        nonlocal segs
        if start is not None and segs:
            subs.append((start, segs, closed))
        segs = []

    cmd = None
    while True:
        gap()
        if i >= n:
            break
        if d[i].isalpha():
            cmd = d[i]
            i += 1
            if cmd in "zZ":
                if start is not None:
                    if np.hypot(*(cur - start)) > 1e-9:
                        segs.append(("L", start.copy()))
                    end(True)
                    cur = start.copy()
                last_c = last_q = None
                continue
        elif cmd is None or cmd in "zZ":
            raise FormatError("a path in the file does not begin with a move")
        rel, c = cmd.islower(), cmd.upper()
        o = cur if rel else np.zeros(2)
        pt = lambda: P(number(), number()) + o
        nc = nq = None
        if c == "M":
            end(False)
            cur = start = pt()
            cmd = "l" if rel else "L"
        elif start is None:
            raise FormatError("a path in the file does not begin with a move")
        elif c in "LHV":
            cur = pt() if c == "L" else P(number() + o[0], cur[1]) if c == "H" else P(cur[0], number() + o[1])
            segs.append(("L", cur))
        elif c in "CS":
            c1 = pt() if c == "C" else (2 * cur - last_c if last_c is not None else cur)
            nc = pt()
            cur = pt()
            segs.append(("C", c1, nc, cur))
        elif c in "QT":
            nq = pt() if c == "Q" else (2 * cur - last_q if last_q is not None else cur)
            p = pt()
            segs.append(("C", cur + (nq - cur) * 2 / 3, p + (nq - p) * 2 / 3, p))
            cur = p
        elif c == "A":
            rx, ry, phi = abs(number()), abs(number()), math.radians(number())
            large, sweep = flag(), flag()
            p = pt()
            if np.hypot(*(p - cur)) > 1e-12:
                segs += _svg_arc(cur, p, rx, ry, phi, large, sweep)
            cur = p
        else:
            raise FormatError("a path in the file has the unknown command %r" % cmd)
        last_c, last_q = nc, nq
        if segs and start is not None and segs[-1][-1] is not cur:
            segs[-1] = segs[-1][:-1] + (cur,)
    end(False)
    return subs


def _svg_arc(a, b, rx, ry, phi, large, sweep):
    if rx < 1e-12 or ry < 1e-12:
        return [("L", b)]
    R = np.array([[math.cos(phi), -math.sin(phi)], [math.sin(phi), math.cos(phi)]])
    q = R.T @ ((a - b) / 2)
    lam = (q[0] / rx) ** 2 + (q[1] / ry) ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    den = (rx * q[1]) ** 2 + (ry * q[0]) ** 2
    k = math.sqrt(max(0.0, ((rx * ry) ** 2 - den) / max(den, 1e-300))) * (-1 if large == sweep else 1)
    c1 = k * P(rx * q[1] / ry, -ry * q[0] / rx)
    c = R @ c1 + (a + b) / 2
    t0 = math.atan2((q[1] - c1[1]) / ry, (q[0] - c1[0]) / rx)
    t1 = math.atan2((-q[1] - c1[1]) / ry, (-q[0] - c1[0]) / rx)
    if sweep and t1 < t0:
        t1 += 2 * math.pi
    elif not sweep and t1 > t0:
        t1 -= 2 * math.pi
    out = _arc_cubics(c, R @ P(rx, 0), R @ P(0, ry), t0, t1)
    out[-1] = out[-1][:-1] + (b,)
    return out


def _svg_shape(tag, get):
    """[(start, segments, closed)] of a basic shape."""
    f = lambda k: (_length(get(k))[0] or 0.0)
    if tag == "line":
        return [(P(f("x1"), f("y1")), [("L", P(f("x2"), f("y2")))], False)]
    if tag in ("polyline", "polygon"):
        v = _nums(get("points"))
        q = [P(*v[i:i + 2]) for i in range(0, len(v) - 1, 2)]
        if len(q) < 2:
            return []
        shut = tag == "polygon"
        return [(q[0], [("L", p) for p in q[1:] + ([q[0]] if shut else [])], shut)]
    if tag in ("circle", "ellipse"):
        rx, ry = (f("r"), f("r")) if tag == "circle" else (f("rx"), f("ry"))
        c = P(f("cx"), f("cy"))
        if rx <= 0 or ry <= 0:
            return []
        return [(c + P(rx, 0), _arc_cubics(c, P(rx, 0), P(0, ry), 0, 2 * math.pi), True)]
    x, y, w, h = f("x"), f("y"), f("width"), f("height")
    if w <= 0 or h <= 0:
        return []
    rx, ry = f("rx") or f("ry"), f("ry") or f("rx")
    rx, ry = min(rx, w / 2), min(ry, h / 2)
    if not rx:
        q = [P(x, y), P(x + w, y), P(x + w, y + h), P(x, y + h)]
        return [(q[0], [("L", p) for p in q[1:] + [q[0]]], True)]
    segs, a = [], -math.pi / 2
    start = P(x + rx, y)
    for line, c in ((P(x + w - rx, y), P(x + w - rx, y + ry)), (P(x + w, y + h - ry), P(x + w - rx, y + h - ry)),
                    (P(x + rx, y + h), P(x + rx, y + h - ry)), (P(x, y + ry), P(x + rx, y + ry))):
        segs.append(("L", line))
        segs += _arc_cubics(c, P(rx, 0), P(0, ry), a, a + math.pi / 2)
        a += math.pi / 2
    return [(start, segs, True)]


FS_FABRIC = {"fabric": "self", "lining": "lining", "interfacing": "interfacing", "canvas": "canvas", "various": "other",
             "contrast": "contrast"}


def read_svg(path):
    import xml.etree.ElementTree as ET
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as ex:
        raise FormatError("this is not a readable SVG file (%s)" % ex)
    tag = lambda e: e.tag.rsplit("}", 1)[-1] if isinstance(e.tag, str) else ""
    if tag(root) != "svg":
        raise FormatError("this file is not an SVG drawing")
    D = Drawing(path, "SVG")
    # the scale: a real width or height, against the view box
    (w, wu), (h, hu) = _length(root.get("width")), _length(root.get("height"))
    vb = _nums(root.get("viewBox"))
    vb = vb if len(vb) == 4 and vb[2] > 0 and vb[3] > 0 else None
    real = lambda v, u: v is not None and v > 0 and u in UNITS and u != "px"
    base = IDENTITY
    if real(w, wu) or real(h, hu):
        kx = w * UNITS[wu] / (vb[2] if vb else w) if real(w, wu) else None
        ky = h * UNITS[hu] / (vb[3] if vb else h) if real(h, hu) else None
        if not vb:                                                      # no view box: one unit is a CSS pixel, 96 to the inch
            kx = ky = UNITS["px"]
        kx, ky = kx or ky, ky or kx
        if abs(kx - ky) > 1e-3 * max(kx, ky):
            if (root.get("preserveAspectRatio") or "").strip().startswith("none"):
                base = (np.diag([1.0, ky / kx]), np.zeros(2))
            else:
                kx = min(kx, ky)
        D.mm = kx
        D.scale_words = "the file says it is %s wide" % root.get("width") if real(w, wu) else (
            "the file says it is %s high" % root.get("height"))
    else:
        D.why_no_scale = "This SVG gives no size in mm or inches%s." % (
            " (only in pixels, which programs read differently)" if w or vb else "")
    css = " ".join(e.text or "" for e in root.iter() if tag(e) == "style")
    gone = set(re.findall(r"\.([\w-]+)[^{}]*\{[^}]*display\s*:\s*none", css))
    byid = {e.get("id"): e for e in root.iter() if isinstance(e.tag, str) and e.get("id")}
    if any(re.search(r"-part-", k or "") for k in byid) and ("freesewing" in " ".join(root.keys()).lower()
                                                            or any((k or "").startswith("fs-") for k in byid)):
        D.maker = "FreeSewing"
    own = lambda e: any(tag(c) == "path" and "cut" in (c.get("class") or "").split() for c in e) and any(
        tag(c) == "path" and "seam" in (c.get("class") or "").split() for c in e)
    if any(tag(e) == "g" and own(e) for e in root.iter()):
        D.maker = "this app"

    def style(e, k):
        m = re.search(r"(?:^|;)\s*%s\s*:\s*([^;]+)" % re.escape(k), e.get("style") or "")
        return (m.group(1) if m else e.get(k) or "").strip()

    def add(e, t, layer, scope, hidden, names, depth):
        g = tag(e)
        if not g or g in SKIP:
            return
        cls = (e.get("class") or "").split()
        hidden = hidden or style(e, "display") == "none" or style(e, "visibility") == "hidden" or bool(gone & set(cls))
        t = _mul(t, _svg_transform(e.get("transform")))
        if g == "g" and (e.get("id") or "").startswith("check-100mm"):          # (export.svg_square, cutter.py: not a piece)
            for c in e:
                shapes = _svg_shape("rect", c.get) if tag(c) == "rect" else svg_path(c.get("d") or "") if tag(c) == "path" else []
                if shapes:
                    a, segs, _shut = shapes[0]
                    pts = np.array([a] + [s[-1] for s in segs])
                    at_ = _mul(t, _svg_transform(c.get("transform")))
                    pts = np.array([_ap(at_, p) for p in pts])
                    D.square = float(max(np.ptp(pts[:, 0]), np.ptp(pts[:, 1])))
                    break
            return
        if g in ("g", "svg", "a", "switch"):
            name = e.get(INK + "label") or e.get("id") or ""
            if e is not root and g == "svg":
                t = _mul(t, (np.eye(2), P(_length(e.get("x"))[0] or 0, _length(e.get("y"))[0] or 0)))
            if e is not root and name:
                if D.maker == "this app" and own(e) or D.maker == "FreeSewing" and "-part-" in name:
                    scope = "%s#%d" % (e.get("id") or name, len(D.scopes))
                    D.scopes[scope] = re.sub(r"^.*-part-", "", name)
                    if D.maker == "this app":
                        D.scopes[scope] = e.get("id") or name
                elif e.get(INK + "groupmode") == "layer" or not layer and D.maker != "FreeSewing":
                    layer = name
                if not name.startswith("fs-"):
                    names = names + (name,)
            for c in e:
                add(c, t, layer, scope, hidden, names, depth)
            return
        if g == "use":
            ref = (e.get(XLINK) or e.get("href") or "").lstrip("#")
            t2 = _mul(t, (np.eye(2), P(_length(e.get("x"))[0] or 0, _length(e.get("y"))[0] or 0)))
            low = ref.lower()
            role = ("notch" if "notch" in low else "hole" if "buttonhole" in low else
                    "button" if re.search(r"button|snap", low) else None)
            if role:
                s = Shape("point", layer, scope, role, at=P(0, 0), size=8.0, hidden=hidden)
                D.put(_moved(s, t2), depth)
            elif ref in byid and depth < 8:
                target = byid[ref]
                for c in (list(target) if tag(target) == "symbol" else [target]):
                    add(c, t2, layer, scope, hidden, names, depth + 1)
            else:
                D.dropped["a reference to something that is not in the file"] += 1
            return
        if g == "text":
            if any(tag(c) == "textPath" for c in e.iter()):
                D.dropped["words written along a line"] += 1
                return
            rows = [" ".join("".join(c.itertext()).split()) for c in e if tag(c) == "tspan"]
            words = " ".join([" ".join((e.text or "").split())] + [r for r in rows if r]).strip()
            if not words:
                return
            first = next((c for c in e.iter() if c is not e and tag(c) == "tspan" and c.get("x")), None)
            at = lambda k: next((v[0] for v in (_nums(e.get(k)), _nums(first.get(k) if first is not None else ""),
                                                _nums(e.get("data-text-" + k))) if v), 0.0)
            size = _length(style(e, "font-size"))[0] or 5.0
            role = "notch" if "notch" in cls else "text"
            s = Shape("text", layer, scope, role, at=P(at("x"), at("y")), text=words, size=size, hidden=hidden,
                      names=tuple(cls))
            D.put(_moved(s, t), depth)
            return
        if g == "path":
            subs = svg_path(e.get("d") or "")
        elif g in ("rect", "circle", "ellipse", "line", "polyline", "polygon"):
            subs = _svg_shape(g, e.get)
        else:
            D.dropped["a picture (a tracing background cannot be made into pieces)" if g == "image" else "<%s>" % g] += 1
            return
        role, st = None, "mark"
        if D.maker == "this app" and scope:
            role = next((r for c, r in (("cut", "cut"), ("seam", "seam"), ("notch", "notch"), ("grain", "grain"),
                                        ("button", "button"), ("buttonhole", "hole")) if c in cls), "mark")
            if "mark" in cls:
                role, st = "mark", next((c for c in cls if c != "mark"), "mark")
        elif D.maker == "FreeSewing" and scope:
            fab = next((c for c in cls if c in FS_FABRIC), None)
            marker = (e.get("marker-start") or "") + (e.get("marker-end") or "") + style(e, "marker-start")
            if "cutonfold" in marker.lower():
                role = "fold"
            elif "grainline" in marker.lower():
                role = "grain"
            elif fab and "sa" in cls:
                role = "cut"
            elif fab and not {"help", "dashed", "dotted", "lashed"} & set(cls):
                role = "seam"
                if fab != "contrast":
                    D.fabric.setdefault(scope, FS_FABRIC[fab])
            else:
                role = "mark"
        for a, segs, shut in subs:
            s = Shape("path", layer, scope, role, hidden=hidden, style=st, names=names)
            s.start, s.segs, s.closed = a, segs, shut
            D.put(_moved(s, t), depth)

    add(root, base, "", "", False, (), 0)
    return D


# ------------------------------------------------------------------ DXF

INSUNITS = {1: ("inches", 25.4), 2: ("feet", 304.8), 4: ("mm", 1.0), 5: ("cm", 10.0), 6: ("metres", 1000.0),
            10: ("yards", 914.4), 14: ("decimetres", 100.0)}
AAMA_ROLES = {"1": "cut", "2": "ignore", "3": "ignore", "4": "notch", "5": "ignore", "6": "fold", "7": "grain",
              "8": "mark", "9": "mark", "10": "mark", "11": "mark", "13": "drill", "14": "seam", "15": "text",
              "80": "notch", "81": "notch", "82": "notch", "83": "notch",
              "84": "ignore", "85": "ignore", "86": "ignore", "87": "ignore"}
OWN_ROLES = {"CUT": "cut", "SEAM": "seam", "MARK": "mark", "NOTCH": "notch", "GRAIN": "grain", "TEXT": "text"}


def _dxf_pairs(path):
    with open(path, "rb") as f:
        raw = f.read()
    if raw.startswith(b"AutoCAD Binary DXF"):
        raise FormatError("this is a binary DXF; save it as an ASCII (text) DXF")
    if raw[:4] in (b"AC10", b"AC15", b"AC18", b"AC21", b"AC24", b"AC27", b"AC32"):
        raise FormatError("this is a DWG drawing; save it as a DXF")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
    lines = text.splitlines()
    out = []
    try:
        for i in range(0, len(lines) - 1, 2):
            out.append((int(lines[i]), lines[i + 1].strip()))
    except ValueError:
        raise FormatError("this is not a DXF file, or it is damaged (line %d should be a number)" % (i + 1))
    if not any(c == 0 and v == "SECTION" for c, v in out):
        raise FormatError("this is not a DXF file: it has no sections")
    return out


def _mtext(s):
    s = re.sub(r"\\[pP](?![a-zA-Z]*;)|\\~", " ", s)
    s = re.sub(r"\\[A-Za-z][^;\\{}]*;", "", s)
    return " ".join(re.sub(r"\\[LlOoKk]|[{}]", "", s).split())


def _bulge(a, b, k):
    """A polyline segment from a to b with a bulge (the tangent of a quarter of its angle), y up."""
    if abs(k) < 1e-9 or np.hypot(*(b - a)) < 1e-12:
        return [("L", b)]
    d = b - a
    c = (a + b) / 2 + P(-d[1], d[0]) * (1 - k * k) / (4 * k)
    v = a - c
    t = 4 * math.atan(k)
    out = _arc_cubics(c, v, P(-v[1], v[0]), 0.0, t)
    out[-1] = out[-1][:-1] + (b,)
    return out


def _spline(ent):
    """(start, segments, rough) of a SPLINE; (None, None, False) when it has no points.

    Up to degree 3 without weights it is a cubic from knot to knot, exactly; any other one is worked out point by
    point. rough: it had only the points it goes through, which are joined by straight lines."""
    C, U, W, k = np.array(ent["ctrl"], float).reshape(-1, 2), ent["knots"], ent["weights"], ent["degree"]
    if len(C) < 2 or len(U) != len(C) + k + 1 or not 1 <= k <= 10:
        F = np.array(ent["fit"], float).reshape(-1, 2)
        return (F[0], [("L", q) for q in F[1:]], True) if len(F) > 1 else (None, None, False)
    U = np.asarray(U, float)
    w = np.asarray(W if len(W) == len(C) else np.ones(len(C)), float)
    H = np.column_stack([C * w[:, None], w])

    def at(i, us):
        """de Boor on the span from knot i, one parameter for each of its k steps (all alike: the point itself)."""
        d = [H[j + i - k].copy() for j in range(k + 1)]
        for r, u in enumerate(us, 1):
            for j in range(k, r - 1, -1):
                lo, hi = U[j + i - k], U[j + 1 + i - r]
                a = (u - lo) / (hi - lo) if hi > lo else 0.0
                d[j] = (1 - a) * d[j - 1] + a * d[j]
        return d[k][:2] / d[k][2]
    spans = [i for i in range(k, len(C)) if U[i + 1] > U[i] + 1e-12]
    if not spans:
        return None, None, False
    start, segs = at(spans[0], [U[spans[0]]] * k), []
    cur = start
    for i in spans:
        a, b = U[i], U[i + 1]
        if k <= 3 and np.ptp(w) < 1e-12:
            to = at(i, [b] * k)
            if k == 1:
                segs.append(("L", to))
            elif k == 2:
                q = at(i, [a, b])
                segs.append(("C", cur + (q - cur) * 2 / 3, to + (q - to) * 2 / 3, to))
            else:
                segs.append(("C", at(i, [a, a, b]), at(i, [a, b, b]), to))
            cur = to
        else:
            n = k * (24 if len(spans) < 9 else 12)
            segs += [("L", at(i, [u] * k)) for u in np.linspace(a, b, n + 1)[1:]]
            cur = segs[-1][-1]
    return start, segs, False


def read_dxf(path):
    pairs = _dxf_pairs(path)
    D = Drawing(path, "DXF")
    head, blocks, ents, comments = {}, {}, [], []
    off_layers = set()
    section = var = block = None
    ent = poly = None
    want = False

    def put(e):
        if e is None:
            return
        if e["type"] == "LAYER":
            if e.get("flags", 0) & 1 or e.get("color", 7) < 0:
                off_layers.add(e.get("name", ""))
        elif section == "BLOCKS":
            if block is not None:
                block["ents"].append(e)
        elif section == "ENTITIES":
            ents.append(e)

    for code, val in pairs:
        if code == 999:
            comments.append(val)
            continue
        if code == 0:
            if val == "VERTEX" and poly is not None:
                ent = {"type": "VERTEX", "p": [0.0, 0.0], "bulge": 0.0, "flags": 0}
                poly["v"].append(ent)
                continue
            if val == "SEQEND":
                put(poly)
                ent = poly = None
                continue
            if ent is not None and ent["type"] not in ("VERTEX", "BLOCK"):
                put(ent)
            ent = poly = None
            if val == "SECTION":
                want = True
            elif val == "ENDSEC":
                section = None
            elif val == "BLOCK":
                block = {"name": "", "base": [0.0, 0.0], "ents": []}
                ent = {"type": "BLOCK"}
            elif val == "ENDBLK":
                if block is not None:
                    blocks[block["name"]] = block
                block = None
            elif section in ("BLOCKS", "ENTITIES", "TABLES"):
                ent = {"type": val, "layer": "0", "v": [], "f": {}, "ctrl": [], "fit": [], "knots": [], "weights": [],
                       "degree": 3, "flags": 0, "text": ""}
                if val == "POLYLINE":
                    poly = ent
            continue
        if want and code == 2:
            section, want = val, False
            continue
        if section == "HEADER":
            if code == 9:
                var = val
            elif var:
                head.setdefault(var, val)
            continue
        if ent is None:
            continue
        num = lambda: _number(val)
        try:
            kind = ent["type"]
            if kind == "BLOCK":
                if code == 2:
                    block["name"] = val
                elif code in (10, 20):
                    block["base"][code // 10 - 1] = num()
            elif kind == "LAYER":
                if code == 2:
                    ent["name"] = val
                elif code == 70:
                    ent["flags"] = int(num())
                elif code == 62:
                    ent["color"] = int(num())
            elif kind == "VERTEX":
                if code in (10, 20):
                    ent["p"][code // 10 - 1] = num()
                elif code == 42:
                    ent["bulge"] = num()
                elif code == 70:
                    ent["flags"] = int(num())
            elif code == 8:
                ent["layer"] = val
            elif code in (1, 3) and kind in ("TEXT", "MTEXT", "ATTRIB"):
                ent["text"] += val
            elif code == 2:
                ent["name"] = val
            elif kind == "LWPOLYLINE" and code in (10, 20, 42):
                if code == 10:
                    ent["v"].append({"p": [num(), 0.0], "bulge": 0.0, "flags": 0})
                elif ent["v"]:
                    if code == 20:
                        ent["v"][-1]["p"][1] = num()
                    else:
                        ent["v"][-1]["bulge"] = num()
            elif kind == "SPLINE" and code in (10, 20, 11, 21, 40, 41, 71):
                if code in (10, 11):
                    ent["ctrl" if code == 10 else "fit"].append([num(), 0.0])
                elif code in (20, 21):
                    ent["ctrl" if code == 20 else "fit"][-1][1] = num()
                elif code == 71:
                    ent["degree"] = int(num())
                else:
                    ent["knots" if code == 40 else "weights"].append(num())
            elif code == 70:
                ent["flags"] = int(num())
            elif 10 <= code <= 59 or code in (60, 67, 71, 72, 73, 210, 220, 230):
                ent["f"][code] = num()
        except FormatError:
            raise
        except (ValueError, IndexError):
            raise FormatError("this DXF is damaged: %r is not a number (code %d of a %s)" % (val, code, ent["type"]))
    layers = {e["layer"] for b in blocks.values() for e in b["ents"]} | {e["layer"] for e in ents}
    texts = [e["text"] for b in blocks.values() for e in b["ents"] if e["text"]] + [e["text"] for e in ents if e["text"]]
    aama = any(re.match(r"\s*piece name\s*:", t, re.I) for t in texts) and "1" in layers
    ours = not aama and ({"CUT", "SEAM"} <= layers) and layers <= set(OWN_ROLES) | {"0"}
    D.maker = "AAMA / ASTM" if aama else "this app" if ours else ""
    D.aama_own = aama and any("sewing pattern maker" in t.lower() for t in texts)

    # ---- the scale
    unit = next((re.sub(r".*:", "", t).strip().upper() for t in texts if re.match(r"\s*units\s*:", t, re.I)), "")
    ins = int(float(head.get("$INSUNITS", 0) or 0))
    if any("1 unit = 1 mm" in c for c in comments):
        D.mm, D.scale_words = 1.0, "the file says 1 unit is 1 mm"
    elif aama and unit.startswith(("METRIC", "MM")):
        D.mm, D.scale_words = 1.0, "its text says Units: METRIC (mm)"
    elif aama and unit.startswith(("ENGLISH", "IMPERIAL", "INCH")):
        D.mm, D.scale_words = 25.4, "its text says Units: %s (inches)" % unit
    elif ins in INSUNITS:
        D.mm, D.scale_words = INSUNITS[ins][1], "the drawing is in %s ($INSUNITS)" % INSUNITS[ins][0]
    elif ours:
        D.mm, D.scale_words = 1.0, "it is this app's own DXF: mm"
    else:
        D.why_no_scale = "This DXF does not say whether it is in mm or inches."

    # ---- the entities
    FLIP = (np.diag([1.0, -1.0]), np.zeros(2))

    def emit(e, t, scope, layer0, depth):
        kind, f = e["type"], e["f"]
        if f.get(67) == 1:
            D.dropped["the paper sheet of the drawing (paper space)"] += 1
            return
        layer = layer0 if e["layer"] == "0" and layer0 else e["layer"]
        role = AAMA_ROLES.get(layer) if aama else OWN_ROLES.get(layer) if ours else None
        if f.get(230, 1.0) < 0 and kind not in ("LINE", "POINT", "ELLIPSE", "SPLINE"):
            t = _mul(t, (np.diag([-1.0, 1.0]), np.zeros(2)))         # drawn from behind: x runs the other way
        hidden = e["layer"] in off_layers or f.get(60) == 1
        g = lambda k, d=0.0: f.get(k, d)

        def out(start, segs, closed):
            is_ = {"CIRCLE": "button", "LINE": "hole"}.get(kind, role) if ours and role == "mark" else role
            s = Shape("path", layer, scope, is_, hidden=hidden)
            s.start, s.segs, s.closed = np.asarray(start, float), segs, closed
            D.put(_moved(s, t), depth)
        if kind == "LINE":
            out(P(g(10), g(20)), [("L", P(g(11), g(21)))], False)
        elif kind in ("POLYLINE", "LWPOLYLINE"):
            if kind == "POLYLINE" and e["flags"] & (16 | 64):
                D.dropped["a 3D mesh"] += 1
                return
            v = [q for q in e["v"] if not q["flags"] & 16]           # (16: the frame of a fitted curve, not on it)
            if len(v) < 2:
                return
            shut = bool(e["flags"] & 1)
            Q = [P(*q["p"]) for q in v]
            segs = []
            for i in range(len(Q) if shut else len(Q) - 1):
                b = Q[(i + 1) % len(Q)]
                if np.hypot(*(b - Q[i])) > 1e-9:
                    segs += _bulge(Q[i], b, v[i]["bulge"])
            if segs:
                out(Q[0], segs, shut or (len(segs) > 2 and np.hypot(*(Q[-1] - Q[0])) < 1e-6))
        elif kind in ("CIRCLE", "ARC"):
            r, c = g(40), P(g(10), g(20))
            a0, a1 = (0.0, 360.0) if kind == "CIRCLE" else (g(50), g(51))
            a1 = a1 if a1 > a0 else a1 + 360.0
            segs = _arc_cubics(c, P(r, 0), P(0, r), math.radians(a0), math.radians(a1))
            out(c + r * P(math.cos(math.radians(a0)), math.sin(math.radians(a0))), segs, kind == "CIRCLE")
        elif kind == "ELLIPSE":
            c, ax = P(g(10), g(20)), P(g(11), g(21))
            ay = P(-ax[1], ax[0]) * g(40, 1.0) * (-1.0 if g(230, 1.0) < 0 else 1.0)
            t0, t1 = g(41), g(42, 2 * math.pi)
            t1 = t1 if t1 > t0 else t1 + 2 * math.pi
            out(c + ax * math.cos(t0) + ay * math.sin(t0), _arc_cubics(c, ax, ay, t0, t1), t1 - t0 > 2 * math.pi - 1e-6)
        elif kind == "SPLINE":
            start, segs, rough = _spline(e)
            if not segs:
                D.dropped["a spline without points"] += 1
                return
            if rough:
                D.dropped["the curve between the points of a spline (it has no control points: straight lines instead)"] += 1
            out(start, segs, np.hypot(*(segs[-1][-1] - start)) < 1e-6)
        elif kind == "POINT":
            D.put(_moved(Shape("point", layer, scope, role, at=P(g(10), g(20)), hidden=hidden), t), depth)
        elif kind in ("TEXT", "MTEXT", "ATTRIB"):
            words = _mtext(e["text"]) if kind == "MTEXT" else e["text"].replace("%%d", "°").replace("%%c", "Ø").strip()
            if not words:
                return
            centred = kind != "MTEXT" and (g(72) or g(73)) and (11 in f)
            rot = math.degrees(math.atan2(g(21), g(11))) if kind == "MTEXT" and 11 in f else g(50)
            s = Shape("text", layer, scope, role or "text", at=P(g(11), g(21)) if centred else P(g(10), g(20)), text=words,
                      size=g(40, 5.0), rot=rot, hidden=hidden)
            D.put(_moved(s, t), depth)
        elif kind == "INSERT":
            b = blocks.get(e.get("name", ""))
            if b is None or depth > 8:
                D.dropped["a block that is not in the file"] += 1
                return
            if g(71, 1) * g(70, 1) > 1 or e["flags"] > 1:
                D.dropped["the repeats of a block inserted as a grid (one is kept)"] += 1
            a = math.radians(g(50))
            R = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]) @ np.diag([g(41, 1.0), g(42, 1.0)])
            t2 = _mul(t, (R, P(g(10), g(20)) - R @ P(*b["base"])))
            if not scope:
                scope = "%s#%d" % (b["name"], len(D.scopes))
                D.scopes[scope] = b["name"]
            for q in b["ents"]:
                emit(q, t2, scope, layer, depth + 1)
        elif kind not in ("VIEWPORT", "ATTDEF", "SEQEND"):
            D.dropped[kind] += 1
    for e in ents:
        emit(e, FLIP, "", "", 0)
    if not D.shapes and blocks:                                    # pieces kept as blocks that nobody inserted
        for b in blocks.values():
            if not b["name"].startswith("*"):
                D.scopes[b["name"]] = b["name"]
                for q in b["ents"]:
                    emit(q, FLIP, b["name"], "", 1)
    return D


def read(path, **kw):
    """The drawing in an SVG or DXF file, before it is made into pieces. A Seamly or Valentina pattern is drafted for it:
    kw are the measurements, as seamly.read takes them."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in EXTENSIONS:
        raise FormatError("%s files cannot be read as pieces; use SVG, DXF, or a Seamly or Valentina pattern" % (ext or "such"))
    if os.path.getsize(path) > MAX_BYTES:
        raise FormatError("the file is larger than %d MB" % (MAX_BYTES // 1024 // 1024))
    if ext in (".val", ".sm2d"):
        import seamly
        return seamly.read(path, **kw)
    try:
        D = read_svg(path) if ext == ".svg" else read_dxf(path)
    except RecursionError:
        raise FormatError("the groups in this file are nested too deep")
    if not D.shapes:
        raise FormatError("there is nothing drawn in this file that could be a piece")
    return D


# ------------------------------------------------------------------ geometry

def _len(P_):
    A = np.asarray(P_, float)
    return float(np.hypot(*np.diff(A, axis=0).T).sum()) if len(A) > 1 else 0.0


def _dense(P_, step=5.0):
    """Points along a closed line, one every `step` mm at least."""
    A = np.asarray(P_, float)
    out = []
    for a, b in zip(A, np.roll(A, -1, axis=0)):
        n = max(1, int(np.hypot(*(b - a)) / step))
        out.append(a + (b - a) * np.arange(n)[:, None] / n)
    return np.vstack(out)


def _near(poly, pts):
    """(how far each point is from a closed line, the nearest point on it)."""
    S, Q = np.asarray(poly, float), np.asarray(pts, float).reshape(-1, 2)
    ab = np.roll(S, -1, axis=0) - S
    L2 = np.maximum((ab * ab).sum(axis=1), 1e-12)
    t = np.clip(((Q[:, None] - S) * ab).sum(axis=2) / L2, 0.0, 1.0)
    G = S + ab * t[..., None]
    d = np.hypot(*(G - Q[:, None]).transpose(2, 0, 1))
    j = d.argmin(axis=1)
    return d[np.arange(len(Q)), j], G[np.arange(len(Q)), j]


def apart(a, b):
    """The furthest two closed lines are from each other, both ways (mm)."""
    return max(float(_near(a, _dense(b, 3.0))[0].max()), float(_near(b, _dense(a, 3.0))[0].max()))


def _within(outer, pts, slack=0.3):
    from drafting import depths
    return float((depths(outer, pts) >= -slack).mean())


def _loop(shape, mm):
    """The closed line of a shape as (points, [first point of each segment]), mm, no point twice."""
    pts, first = [shape.start * mm], []
    for q in _flat(shape.start * mm, [(s[0],) + tuple(p * mm for p in s[1:]) for s in shape.segs], FLAT):
        first.append(len(pts) - 1)
        pts += [p for p in q if np.hypot(*(p - pts[-1])) > 1e-4]
        if not len(q):
            continue
    if len(pts) > 1 and np.hypot(*(pts[-1] - pts[0])) < JOIN:
        pts.pop()
    return pts, first


def _nodes(ends, tol):
    """A number for each point; points within tol of each other have the same one."""
    grid, out, at = {}, [], []
    for x, y in ends:
        i, j = int(math.floor(x / tol)), int(math.floor(y / tol))
        k = next((k for a in (0, -1, 1) for b in (0, -1, 1) for k in grid.get((i + a, j + b), ())
                  if abs(at[k][0] - x) <= tol and abs(at[k][1] - y) <= tol), None)
        if k is None:
            k = len(at)
            at.append((x, y))
            grid.setdefault((i, j), []).append(k)
        out.append(k)
    return out, at


def _chain(shapes, mm, tol):
    """Closed loops made of open lines that meet end to end. -> ([joined shapes], [lines left over])

    Where more than two lines meet, the way round the outside is the outline, and what is inside it is left over."""
    if not shapes:
        return [], []
    node, at = _nodes([p * mm for s in shapes for p in s.ends()], tol)
    e = [(node[2 * i], node[2 * i + 1]) for i in range(len(shapes))]
    live, same, near = set(), set(), {}
    for i, (a, b) in enumerate(e):
        s = shapes[i]
        if a == b:
            continue
        q = [p for v in s.segs for p in v[1:]][:-1]                # the same line drawn twice counts once
        c = np.mean([s.start, s.segs[-1][-1]] + q, axis=0) * mm
        key = (min(a, b), max(a, b), len(s.segs), round(c[0] / tol / 2), round(c[1] / tol / 2))
        if key in same:
            s.twice = tol <= JOIN
            continue
        same.add(key)
        live.add(i)
        near.setdefault(a, set()).add(i)
        near.setdefault(b, set()).add(i)

    def drop(i):
        live.discard(i)
        for n in e[i]:
            near[n].discard(i)

    def peel(nodes):                                               # a line with a loose end is in no loop
        todo = [n for n in nodes if len(near[n]) == 1]
        while todo:
            n = todo.pop()
            for i in list(near[n]):
                drop(i)
                todo += [m for m in e[i] if len(near[m]) == 1]

    def leaving(i, n):
        """The direction in which line i goes away from its end at n."""
        s = shapes[i]
        pts = [s.start] + [p for v in s.segs for p in v[1:]]
        pts = pts if e[i][0] == n else pts[::-1]
        far = max(np.hypot(*(p - pts[0])) for p in pts)
        v = next(p - pts[0] for p in pts[1:] if np.hypot(*(p - pts[0])) > 0.02 * far)
        return math.atan2(v[1], v[0])
    out, used = [], set()
    peel(list(near))
    order = sorted(near, key=lambda n: at[n])
    for first in order:                                            # from the leftmost point, always the next line round: the outside
        while near[first]:
            way, cur, back, been, last = [], first, math.pi, {first: 0}, None
            walked = set()
            while True:
                left = [i for i in near[cur] if (i, cur) not in walked]
                if not left:
                    break
                turn = lambda i: (leaving(i, cur) - back) % (2 * math.pi) or 2 * math.pi
                i = min(left, key=lambda i: ((2 * math.pi if i == last else turn(i)), i))
                walked.add((i, cur))
                to = e[i][1] if e[i][0] == cur else e[i][0]
                way.append((i, cur))
                back, cur, last = leaving(i, to), to, i
                if cur not in been:
                    been[cur] = len(way)
                    continue
                loop, way = way[been[cur]:], way[:been[cur]]       # round to where it has been: that much is a loop
                for _i, n in loop:
                    if n != cur:
                        been.pop(n, None)
                if len({i for i, _n in loop}) == len(loop) > 1:
                    out.append((loop[0][1], loop))
                if cur == first and not way:
                    break
            gone = walked and {i for i, _n in walked}
            peel_at = {n for i in gone or () for n in e[i]}
            for i in list(gone or near[first]):
                drop(i)
            peel(peel_at)
    made = []
    for n0, loop in out:
        s0 = shapes[loop[0][0]]
        J = Shape("path", s0.layer, s0.scope, s0.role, closed=True, names=s0.names, style=s0.style, is_=s0.is_)
        for i, n in loop:
            s = shapes[i]
            used.add(i)
            start, segs = s.start, s.segs
            if e[i][0] != n:                                       # against the way it was drawn
                pts = [s.start] + [q[-1] for q in segs]
                start = pts[-1]
                segs = [("L", pts[m]) if segs[m][0] == "L" else ("C", segs[m][2], segs[m][1], pts[m])
                        for m in range(len(segs) - 1, -1, -1)]
            if J.start is None:
                J.start = start
            J.segs += segs
        J.segs[-1] = J.segs[-1][:-1] + (J.start,)
        made.append(J)
    return made, [s for i, s in enumerate(shapes) if i not in used]


def inset(cut, by):
    """The stitching line inside a cut line, `by` mm (one number, or one per segment) from it; None when there is no room."""
    from drafting import signed_area, unit, _isect, cut_loops
    C = [np.asarray(p, float) for p in cut]
    n = len(C)
    by = [float(by)] * n if np.isscalar(by) else list(by)
    s = 1.0 if signed_area(C) > 0 else -1.0
    rows = []
    for i in range(n):
        u = unit(C[(i + 1) % n] - C[i])
        rows.append((C[i] - s * by[i] * np.array([u[1], -u[0]]), u))
    out = []
    for i in range(n):
        (a, u), (b, v) = rows[i - 1], rows[i]
        turn = u[0] * v[1] - u[1] * v[0]
        q = _isect(a, u, b, v) if abs(turn) > 1e-6 else None
        out.append(q if q is not None and np.hypot(*(q - C[i])) < 6 * max(by[i - 1], by[i], 1.0) else b)
    out = [np.asarray(q, float) for q in cut_loops(out, most=1e9 if n < 40 else 400.0)]
    if len(out) < 3 or signed_area(out) * s <= 0 or _within(C, out) < 0.999:
        return None
    # (more than half the width: the edges have changed places and make a neat outline that is not `by` from anything)
    Q, A, B = _dense(out, 5.0), np.asarray(C), np.roll(np.asarray(C), -1, axis=0) - np.asarray(C)
    t = np.clip(((Q[:, None] - A) * B).sum(axis=2) / np.maximum((B * B).sum(axis=1), 1e-12), 0.0, 1.0)
    far = np.sqrt(((A + B * t[..., None] - Q[:, None]) ** 2).sum(axis=2))
    return out if (far >= np.asarray(by) * 0.98 - 0.1).all() else None


def allowances(seam, cut):
    """How far outside each segment of the stitching line the cut line is (mm), measured straight out of its middle."""
    from drafting import signed_area
    S, C = np.asarray(seam, float), np.asarray(cut, float)
    ab = np.roll(S, -1, axis=0) - S
    u = ab / np.maximum(np.hypot(*ab.T), 1e-12)[:, None]
    out = (1.0 if signed_area(S) > 0 else -1.0) * np.column_stack([u[:, 1], -u[:, 0]])
    mid = S + ab / 2
    e = np.roll(C, -1, axis=0) - C
    w = C[None] - mid[:, None]
    det = out[:, None, 0] * e[None, :, 1] - out[:, None, 1] * e[None, :, 0]
    ok = np.abs(det) > 1e-12
    d = np.where(ok, det, 1.0)
    a = (w[..., 0] * e[None, :, 1] - w[..., 1] * e[None, :, 0]) / d
    b = (w[..., 0] * out[:, None, 1] - w[..., 1] * out[:, None, 0]) / d
    a = np.where(ok & (b >= -1e-9) & (b <= 1 + 1e-9) & (a > -0.35), a, np.inf).min(axis=1)
    near = _near(C, mid)[0]
    a = np.where(a > 3 * near + 5.0, near, a)
    return [round(max(float(v), 0.0), 2) for v in a]


def corners(pts, deg=CORNER_DEG):
    """The points of a closed line where it has a corner."""
    A = np.asarray(pts, float)
    d = np.roll(A, -1, axis=0) - A
    a = np.arctan2(d[:, 1], d[:, 0])
    turn = np.abs((a - np.roll(a, 1) + math.pi) % (2 * math.pi) - math.pi)
    return [int(i) for i in np.flatnonzero(turn > math.radians(deg))]


def _thin(pts, tol):
    """Fewer points on a closed line, none further than tol from it (Douglas-Peucker between its corners)."""
    A = np.asarray(pts, float)
    keep = set(corners(A)) or {0, len(A) // 2}
    if len(keep) == 1:
        keep.add((min(keep) + len(A) // 2) % len(A))
    K = sorted(keep)
    todo = [(a, b if b > a else b + len(A)) for a, b in zip(K, K[1:] + K[:1])]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        Q = A[np.arange(a, b + 1) % len(A)]
        v = Q[-1] - Q[0]
        L = np.hypot(*v)
        d = np.abs(v[0] * (Q[:, 1] - Q[0, 1]) - v[1] * (Q[:, 0] - Q[0, 0])) / L if L > 1e-9 else np.hypot(*(Q - Q[0]).T)
        k = int(d.argmax())
        if d[k] > tol:
            keep.add((a + k) % len(A))
            todo += [(a, a + k), (a + k, b)]
    return [A[i] for i in sorted(keep)]


# ------------------------------------------------------------------ pieces

HOW = {"mirror pair": "pair", "on fold": "fold", "1 layer, print side up": "single", "on the bias": "bias"}


def _own_cut(line):
    """'CUT 2 FABRIC (mirror pair)' -> ('self', 2, 'pair'); None for any other words (drafting.cut_lines)."""
    m = re.match(r"^CUT (\d+) (.+?)(?: \(([^()]*)\))?$", line)
    if not m:
        return None
    extra = m.group(3) or ""
    how = HOW.get(extra) or ("pair" if extra.endswith("mirror pairs") else "two" if not extra else None)
    fab = m.group(2) if how else line[len("CUT %s " % m.group(1)):]
    return "self" if fab == "FABRIC" else fab.lower(), int(m.group(1)), how or "two"


FABRICS = (("interfacing", r"interfacing|fusible|fuse|stabili[sz]er"), ("lining", r"lining|liner"),
           ("self", r"self|main|shell|outer|fashion|fabric"))


def fabric_name(words):
    """The app's name for a fabric, by the words in it; its own name when they say something else."""
    w = " ".join(str(words or "").lower().split())
    return next((k for k, pat in FABRICS if re.search(r"\b(%s)\b" % pat, w)), w) or "self"


def _said_cut(texts):
    """What words such as 'Cut 2', 'CUT 1 ON FOLD' or 'cut 2 lining' on a piece say: [(fabric, count, how)] or None."""
    out = OrderedDict()
    for t in texts:
        for m in re.finditer(r"\bcut\s*:?\s*(\d{1,2})\b(?!\s*(?:mm|cm|in\b|\"|/))((?:(?!\bcut\b)[^;.\n]){0,40})", t, re.I):
            n, rest = int(m.group(1)), m.group(2)
            if 1 <= n <= 20:
                how = "fold" if re.search(r"\bfold\b", rest, re.I) else "bias" if re.search(r"\bbias\b", rest, re.I) else (
                    "pair" if n % 2 == 0 else "single")
                fab = next((k for k, pat in FABRICS if re.search(r"\b(%s)\b" % pat, rest, re.I)), "self")
                out.setdefault(fab, (fab, n, how))
    return list(out.values()) or None


class Result:
    """pieces: pattern_doc documents, laid out as in the file (.places: where each was). report: plain words."""

    def __init__(self, D):
        self.drawing, self.pieces, self.places = D, [], []
        self.scale_words, self.dropped = D.scale_words, Counter(D.dropped)
        self.used = Counter()               # (what it became, layer) -> how many
        self.refused = []                   # (name, why, [closed lines, mm])
        self.told = OrderedDict()           # what to say -> the pieces it is about

    def note(self, words, piece=None):
        q = self.told.setdefault(words, [])
        if piece and piece not in q:
            q.append(piece)

    @property
    def notes(self):
        """What was decided without the file saying so, each with the pieces it is about."""
        return [(("%s: " % ", ".join(q if len(q) < 5 else q[:3] + ["%d more" % (len(q) - 3)])) if q else "") + t
                for t, q in self.told.items()]

    def words(self):
        D = self.drawing
        out = ["%s%s: %s." % (D.kind, " from " + D.maker if D.maker else "", self.scale_words)]
        out.append("%d piece%s read%s." % (len(self.pieces), "" if len(self.pieces) == 1 else "s", (
            ", %d refused" % len(self.refused)) if self.refused else ""))
        for d in self.pieces:
            A = np.asarray(d.get("cut") or d["seam"], float)
            c = d["cuts"][0]
            sa = [v for v in d["sa"] if v > 0]
            out.append("  %s: %.0f x %.0f mm, cut %d %s (%s), %s" % (
                d["name"], np.ptp(A[:, 0]), np.ptp(A[:, 1]), c["count"], c["fabric"], c["how"],
                "allowance %g mm" % np.median(sa) if sa else "no seam allowance"))
        for name, why, _ in self.refused:
            out.append("  REFUSED %s: %s" % (name, why))
        kinds = OrderedDict()
        for (role, layer), n in self.used.items():
            kinds.setdefault(role, []).append("%d%s" % (n, " on %s" % layer if layer else ""))
        out += ["  %s: %s" % (k, ", ".join(v)) for k, v in kinds.items()]
        out += ["NOTE " + t for t in self.notes]
        out += ["LEFT OUT %d x %s" % (n, k) for k, n in self.dropped.items()]
        return out


def _choices(D, shapes):
    A = np.vstack([np.array([s.start] + [q[-1] for q in s.segs]) for s in shapes if s.start is not None] or [np.zeros((1, 2))])
    w, h = np.ptp(A, axis=0)
    opts = ([("96 per inch (Inkscape, browsers)", UNITS["px"]), ("72 per inch (Illustrator)", UNITS["pt"]),
             ("90 per inch (Inkscape before 0.92)", 25.4 / 90), ("mm", 1.0)] if D.kind == "SVG" else
            [("mm", 1.0), ("cm", 10.0), ("inches", 25.4)])
    return [(words, k, w * k, h * k) for words, k in opts]


def build(D, mm=None, layers=None, roles=None, lines="auto", allowance=None):
    """The pieces in a drawing. -> Result

    mm: mm per unit, instead of what the file says (needed when it says nothing: NeedsScale)
    layers: only these (default: those shown in the file); roles: {layer: one of ROLES}, instead of what its name says
    lines: "auto" (two outlines, one inside the other, are the cut and the stitching line), "cut" (every outline is
           a cut line) or "seam" (every outline is a stitching line)
    allowance: mm. With a cut line only: what is in it already (the stitching line is put that far inside);
               with a stitching line only: what is added."""
    from drafting import signed_area
    roles = dict(roles or {})
    bad = [r for r in roles.values() if r not in ROLES]
    if bad:
        raise FormatError("a layer cannot be %r; it is one of %s" % (bad[0], ", ".join(ROLES)))
    seen = {s.layer for s in D.shapes if not s.hidden}               # (what is hidden on a layer that is shown stays so)
    shapes = [copy.copy(s) for s in D.shapes if (s.layer in layers if layers is not None else True)
              and (not s.hidden or (layers is not None and s.layer not in seen))]
    if not shapes and not D.refused:
        raise FormatError("none of the chosen layers has anything on it")
    if mm is not None:
        if not (math.isfinite(float(mm)) and 1e-6 < float(mm) < 1e6):
            raise FormatError("the scale has to be a number above 0")
    k = float(mm or D.mm or 0)
    if not k:
        raise NeedsScale(D.why_no_scale, _choices(D, shapes))
    if allowance is not None and not 0 <= float(allowance) <= MAX_ALLOWANCE:
        raise FormatError("the allowance has to be between 0 and %.0f mm" % MAX_ALLOWANCE)
    R = Result(D)
    R.refused += D.refused
    for t in D.told:
        R.note(t)
    if D.square and abs(D.square * k - 100.0) > 0.5:
        R.note("CHECK THE SIZE: the square of 100 mm in this file comes out at %.1f mm, so another program has rescaled it. "
               "1 unit is %.6g mm by that square" % (D.square * k, 100.0 / D.square))
    if mm is not None:
        R.scale_words = "1 unit is %g mm, as you said" % float(mm)
    hid = {s.layer for s in D.shapes if s.hidden and (layers is None or s.layer in layers)}
    if layers is None and hid - seen:
        R.note("hidden layers were left out: %s" % ", ".join(sorted(q or "(no name)" for q in hid - seen)))
    if hid & seen:
        R.note("what is hidden on a layer that is shown was left out: %s" % ", ".join(sorted(q or "(no name)" for q in hid & seen)))
    role = lambda s: roles.get(s.layer) or s.role or (role_of(s.layer) if not D.maker else None)
    scoped = OrderedDict()
    for s in shapes:
        s.is_ = role(s)
        if s.is_ == "ignore":
            R.used["not needed", s.layer] += 1
            continue
        scoped.setdefault(s.scope, []).append(s)
    for scope, group in scoped.items():
        _scope(R, D, scope, group, k, lines, allowance)
    names = set()
    for d in R.pieces:
        base, n = d["name"], 2
        while d["name"] in names:
            d["name"], n = "%s %d" % (base, n), n + 1
        names.add(d["name"])
    if not R.pieces and not R.refused:
        raise FormatError("no closed outline was found that could be a piece")
    return R


def _shut_on_edge(s, sews, k):
    """Closes an open cut line whose two ends lie on the line of one long straight edge of a stitching line. -> done?"""
    a, b = (p * k for p in s.ends())
    if len(s.segs) < 3 or np.hypot(*(a - b)) < 20.0:
        return False
    for t in sews:
        if not t.closed:
            continue
        pts = _loop(t, k)[0]
        ks = corners(pts, 8.0)
        for i, j in zip(ks, ks[1:] + ks[:1]):
            p, q = pts[i], pts[j]
            L = np.hypot(*(q - p))
            if L < 20.0 or j not in ((i + 1) % len(pts),):
                continue
            off = lambda z: abs((q - p)[0] * (z[1] - p[1]) - (q - p)[1] * (z[0] - p[0])) / L
            if max(off(a), off(b)) < 1.5 and 0.8 * L < np.hypot(*(a - b)) < L + 2 * MAX_ALLOWANCE:
                s.segs = s.segs + [("L", s.start)]
                s.closed = True
                return True
    return False


def _scope(R, D, scope, group, k, lines, allowance):
    """The pieces of one group or block of the file (or of all that is in none)."""
    from drafting import signed_area
    rest, loops = [], []
    can = lambda s: s.kind == "path" and s.is_ in (None, "cut", "seam")
    opened = OrderedDict()
    for s in group:
        if can(s) and s.closed:
            loops.append(s)
        elif can(s):
            opened.setdefault((s.layer, s.is_), []).append(s)
        else:
            rest.append(s)
    for key, open_ in opened.items():
        for tol in (JOIN, GAP):
            if not open_:
                break
            made, open_ = _chain(open_, k, tol)
            again = [s for s in open_ if s.twice]
            if again:
                R.dropped["a line that is drawn twice"] += len(again)
                open_ = [s for s in open_ if not s.twice]
            for s in list(open_):                                   # one line that nearly comes back to its start
                a, b = s.ends()
                if len(s.segs) > 2 and np.hypot(*(a - b)) * k <= tol:
                    open_.remove(s)
                    if np.hypot(*(a - b)) * k > 1e-6:
                        s.segs = s.segs + [("L", s.start)]
                    s.closed = True
                    made.append(s)
            loops += made
            if made and tol == GAP:
                R.note("%d outline%s with a gap of up to %g mm closed%s" % (
                    len(made), "" if len(made) == 1 else "s", GAP, " on " + key[0] if key[0] else ""))
        if key[1] == "cut":
            sews = [s for s in loops if s.is_ == "seam"] or [s for (_l, is_), q in opened.items() if is_ == "seam" for s in q]
            for s in list(open_):
                if _shut_on_edge(s, sews, k):
                    open_.remove(s)
                    loops.append(s)
                    R.note("the cut line is open where it meets a straight edge (a fold): it was closed along that edge")
        if open_ and key[1]:
            R.note("%d open %s line%s%s: no outline comes of %s, so %s a mark" % (
                len(open_), "cut" if key[1] == "cut" else "stitching", "" if len(open_) == 1 else "s", (
                    " on " + key[0]) if key[0] else "", *(("it", "it is") if len(open_) == 1 else ("them", "each is"))))
        rest += open_
    for s in loops:
        s.pts, s.first = _loop(s, k)
        s.area = abs(signed_area(s.pts)) if len(s.pts) > 2 else 0.0
    small = [s for s in loops if s.area < (MIN_AREA if s.is_ is None else 1.0)]
    rest += small
    loops = sorted((s for s in loops if s not in small), key=lambda s: -s.area)
    if lines != "auto":
        for s in loops:
            s.is_ = None
    # which outline lies in which: the cut lines first, else the outermost of all
    cuts = [s for s in loops if s.is_ == "cut"] or None
    tops, inner = [], []
    for s in loops:
        s.host = next((t for t in tops if _within(t.pts, _dense(s.pts, 10.0)) > 0.98), None)
        if s.host is not None or (cuts and s.is_ is None and scope):
            inner.append(s)
        else:
            tops.append(s)
            s.sew, s.also = None, []
    for s in inner:
        s.top = t = s.host or min(tops, key=lambda q: _near(q.pts, [np.mean(s.pts, axis=0)])[0][0])
        s.gap = _near(t.pts, _dense(s.pts, 10.0))[0]
        s.alike = s.area > 0.4 * t.area and np.percentile(s.gap, 95) <= MAX_ALLOWANCE
    unsaid = Counter(id(s.top) for s in inner if s.alike and s.is_ is None)
    for s in inner:
        t = s.top
        # not said by the layer: only when it is the one such line, on the same layer (sizes lie in each other too)
        guess = (s.is_ is None and t.is_ in (None, "cut") and s.alike and np.median(s.gap) > 1.0 and unsaid[id(t)] == 1
                 and (s.layer == t.layer or t.is_ == "cut"))
        if (s.is_ == "seam" or guess) and lines == "auto" and t.sew is None and t.is_ != "seam":
            t.sew = s
            if s.is_ is None:
                R.note("of two outlines, one inside the other, the outer was taken as the cut line and the inner as "
                       "the stitching line (%.0f mm apart)" % np.median(s.gap))
        else:
            if s.alike:
                t.also.append(s)
            rest.append(s)
    # what belongs to which piece
    mine = {id(t): [] for t in tops}
    lost = Counter()
    for s in rest:
        q = (np.array([s.at * k]) if s.at is not None else
             np.vstack([[s.start * k]] + [[p[-1] * k] for p in s.segs]))
        s.mm = q
        t = None
        if len(tops) == 1 and scope:
            t = tops[0]
        elif tops:
            for c in sorted(tops, key=lambda c: c.area):
                if _within(c.pts, q) >= 0.5:
                    t = c
                    break
            else:
                far = [(_near(c.pts, q)[0].min(), i) for i, c in enumerate(tops)]
                if min(far)[0] < 20.0 and s.is_ in ("notch", "grain", "fold"):
                    t = tops[min(far)[1]]
        if t is None:
            lost["words" if s.kind == "text" else "points" if s.kind == "point" else "lines"] += 1
        else:
            mine[id(t)].append(s)
    if D.maker == "AAMA / ASTM" and not tops and not scope:         # the style's own text: its name, date, size
        R.used["the style's text", ""] += lost.pop("words", 0)
    for what, n in lost.items():
        R.dropped["%s outside every piece" % what if tops else "%s of a group without an outline%s" % (
            what, " (%s)" % D.scopes.get(scope, scope) if scope else "")] += n
    for i, t in enumerate(tops):
        name = D.scopes.get(scope) if scope and len(tops) == 1 else None
        if not scope:
            alone = [n for n in reversed(t.names) if sum(n in q.names for q in tops) == 1 and not role_of(n)]
            name = alone[0] if alone else None
        elif len(tops) > 1:
            name = "%s %d" % (D.scopes.get(scope), i + 1)
        _piece(R, D, t, mine[id(t)], name, k, lines, allowance, scope)


def _piece(R, D, top, marks, name, k, lines, allowance, scope):
    from drafting import signed_area
    own = getattr(top, "sa", None) if allowance is None else None      # an allowance for each of its segments (seamly.py)
    known = "seam" if lines == "seam" or (lines == "auto" and top.is_ == "seam") else "cut"
    cut, sew = (top, top.sew) if known == "cut" else (None, top)
    texts = [s for s in marks if s.kind == "text"]
    pid, cuts, label_at, label_rot, drop, pairs = None, None, None, 0.0, set(), False
    # ---- what the words say: this app's own label, or the AAMA text
    if D.maker == "this app" and scope:
        ref = next((i for i, s in enumerate(texts) if re.match(re.escape(name) + r"\s+\S", s.text) and i), None)
        if ref is not None:
            block = texts[max(ref - 1, 0):]
            pid, name = name, texts[ref].text[len(name):].strip()
            cuts = [c for c in (_own_cut(s.text) for s in block) if c] or None
            label_at = np.mean([s.at * k for s in block[:2 + len(cuts or [])]], axis=0)
            label_rot = -texts[ref].rot
            drop |= {id(s) for s in block}
    elif D.maker == "AAMA / ASTM":
        say, more = {}, []
        for s in texts:
            m = re.match(r"\s*([A-Za-z ]+?)\s*:\s*(.*)$", s.text)
            if m and s.is_ == "cut":
                also = re.match(r"also cut (\d+) in (.+) \((pair|two|fold|single|bias)\)$", m.group(2))        # (aama.py)
                if also:
                    more.append((fabric_name(also.group(2)), int(also.group(1)), also.group(3)))
                say.setdefault(m.group(1).lower(), m.group(2).strip())
                drop.add(id(s))
        pid = name
        full = say.get("piece name") or name
        name = full[len(pid) + 1:] if pid and full.startswith(pid + " ") else full
        n = re.search(r"\d+", say.get("quantity", ""))
        n = min(20, max(1, int(n.group()))) if n else 1
        cuts = [(fabric_name(say.get("material")), n, "pair" if n % 2 == 0 else "single")] + more
        if n % 2 == 0:
            pairs = True
    title = next((s for s in texts if "title-name" in s.names), None) if D.maker == "FreeSewing" else None
    if title is not None:
        name = title.text
        drop.add(id(title))
    elif D.maker == "FreeSewing" and name:
        name = name.split(".")[-1]
    if not name:
        inside = [s for s in texts if re.search("[A-Za-z]{3}", s.text)]
        big = max(inside, key=lambda s: s.size) if inside else None
        if big is not None:                                        # "Front - cut 2 on fold": the name is what comes before that
            name = (re.sub(r"[\s,;:(-]*\bcut\s*:?\s*\d.*$", "", big.text, flags=re.I).strip() or big.text)[:40]
            drop.add(id(big))
        else:
            name = "PIECE %d" % (len(R.pieces) + len(R.refused) + 1)
    name = " ".join(str(name).upper().split())
    if pairs:
        R.note("an even number to cut is taken as mirrored pairs (the file does not say)", name)

    def refuse(why):
        R.refused.append((name, why, [np.asarray(q.pts) for q in (cut, sew) if q is not None]))

    # ---- the fold
    folds = [s for s in marks if s.is_ == "fold" and s.kind == "path"]
    cuts = cuts or D.cuts.get(scope) or _said_cut([s.text for s in texts])
    on_fold = bool(folds) or any(c[2] == "fold" for c in cuts or [])
    C = cut.pts if cut is not None else None
    S = sew.pts if sew is not None else None
    outline = S if S is not None else C
    if pattern_doc.self_intersections(outline) or (S is not None and C is not None and pattern_doc.self_intersections(C)):
        refuse("its outline crosses itself")
        return

    def is_fold(P_, ids, slack=0.5):
        """A stretch of a closed line can lie on a fold: it is straight, and all of the piece is on one side of it."""
        A = np.asarray(P_, float)
        p, q = A[ids[0]], A[(ids[-1] + 1) % len(A)]
        v = q - p
        off = (v[0] * (A[:, 1] - p[1]) - v[1] * (A[:, 0] - p[0])) / max(np.hypot(*v), 1e-9)
        return np.abs(off[ids]).max() <= slack and min(off.max(), -off.min()) <= slack

    def on_edge(P_, a, b, slack=1.5):
        """The straight stretch of a closed line between corners that holds a and b: (its ends, its segments)."""
        ks = corners(P_, 8.0)
        if len(ks) < 2:
            return None
        best = None
        for i, j in zip(ks, ks[1:] + ks[:1]):
            ids = [m % len(P_) for m in range(i, j if j > i else j + len(P_))]
            p, q = np.asarray(P_[i]), np.asarray(P_[j])
            v = q - p
            L = np.hypot(*v)
            if L < 10:
                continue
            off = lambda z: abs(v[0] * (z[1] - p[1]) - v[1] * (z[0] - p[0])) / L
            along = [(np.asarray(z) - p) @ v / L for z in (a, b)]
            if max(off(a), off(b)) <= slack and min(along) > -slack and max(along) < L + slack and is_fold(P_, ids):
                if best is None or L > best[0]:
                    best = (L, p, q, ids)
        return best and best[1:]
    for s in marks:                                                 # "Fold line": a crease, or the fold itself if it lies along an edge
        if s.is_ == "mark" and s.kind == "path" and re.search(r"fold", s.layer or "", re.I):
            got = on_edge(outline, s.mm[0], s.mm[-1])
            if got and np.hypot(*(s.mm[-1] - s.mm[0])) > 0.6 * np.hypot(*(got[1] - got[0])):
                s.is_, on_fold = "fold", True
                folds.append(s)
    fold, fold_ids = None, []
    for s in sorted(folds, key=lambda s: -np.hypot(*(s.mm[-1] - s.mm[0]))):
        got = on_edge(outline, s.mm[0], s.mm[-1])
        if got:
            fold, fold_ids = got[:2], got[2]
            break
    # ---- the allowances
    simple = lambda Q: _thin(Q, 0.03) if len(Q) > 400 else Q
    path = None
    if S is not None and C is not None and signed_area(S) * signed_area(C) < 0:
        C = C[::-1]
    if S is not None:
        curved = any(q[0] == "C" for q in sew.segs)
        if not curved and own is None:
            S = simple(S)
            if fold is not None:
                got = on_edge(S, *fold)
                fold, fold_ids = (got[:2], got[2]) if got else (None, [])
        if C is not None:
            sa = allowances(S, C)
            if max(sa) > 100.0:
                refuse("its cut line is %.0f mm outside its stitching line" % max(sa))
                return
        else:
            sa = [float(allowance or 0.0)] * len(S)
            if own is not None:
                for n, a in enumerate(sew.first):
                    for i in range(a, sew.first[n + 1] if n + 1 < len(sew.first) else len(S)):
                        sa[i] = float(own[n])
            elif not allowance:
                R.note("a stitching line only, and no allowance was given: it has none", name)
            for i in fold_ids:
                sa[i] = 0.0
    else:
        curved = any(q[0] == "C" for q in cut.segs) and not allowance
        C = C if curved else simple(C)
        if fold is not None and not curved:
            got = on_edge(C, *fold)
            fold, fold_ids = (got[:2], got[2]) if got else (None, [])
        if allowance:
            S = inset(C, [0.0 if i in fold_ids else float(allowance) for i in range(len(C))])
            if S is None:
                refuse("there is no room for a stitching line %g mm inside its outline" % allowance)
                return
            sa = allowances(S, C)
            if fold is not None:
                got = on_edge(S, *[np.asarray(_near(S, [q])[1][0]) for q in fold])
                fold, fold_ids = (got[:2], got[2]) if got else (None, [])
        else:
            S, sa = C, [0.0] * len(C)
            R.note("one outline: it is the cut line as it is; the seam allowance in it is not known", name)
    # the fold of a file that only says so in words: this app's own label beside the edge, or the one edge without allowance
    said = [s for s in texts if s.text.upper() == "PLACE ON FOLD"]
    drop |= {id(s) for s in said}
    if on_fold and fold is None and max(sa) > 0.3:
        ks = corners(S, 8.0)
        best = None
        for i, j in zip(ks, ks[1:] + ks[:1]):
            ids = [m % len(S) for m in range(i, j if j > i else j + len(S))]
            p, q = np.asarray(S[i], float), np.asarray(S[j], float)
            L = np.hypot(*(q - p))
            if not ids or max(sa[m] for m in ids) > 0.3 or L < 10 or not is_fold(S, ids):
                continue
            if D.maker == "this app" and not said and L > 60.5:     # export.py puts the words on every longer fold
                continue
            far = min((np.hypot(*(s.mm[0] - (p + q) / 2)) for s in said), default=0.0)
            score = far if said else -L
            if best is None or score < best[0]:
                best = (score, p, q, ids)
        if best is not None:
            fold, fold_ids = (best[1], best[2]), best[3]
    if fold is not None:
        for i in fold_ids:
            sa[i] = 0.0
        cuts = cuts or [("self", 1, "fold")]
        if not any(c[2] == "fold" for c in cuts):
            cuts = [(c[0], c[1], "fold") for c in cuts]
    elif on_fold:
        R.note("cut on the fold, but the fold edge was not found: it is one half, cut singly", name)
        cuts = [(c[0], c[1], "single" if c[2] == "fold" else c[2]) for c in cuts or [("self", 1, "single")]]
    if not cuts:
        cuts = [(D.fabric.get(scope, "self"), 1, "single")]
        R.note("the file does not say how many to cut; one is assumed", name)
    # ---- the edges, from corner to corner
    ks = corners(S)
    turn = ks[0] if ks else 0
    edge, names, m = 1, [None] * len(S), 0
    for j in range(len(S)):
        i = (turn + j) % len(S)
        if j and i in ks:
            edge += 1
        names[i] = "edge %d" % edge
    shift = -np.min(np.asarray(C if C is not None else S, float), axis=0)
    xy = lambda p: pattern_doc.xy(np.asarray(p, float) + shift)
    d = {"id": pid or "X1", "name": name, "custom": True,
         "cuts": [{"fabric": f, "count": n, "how": h} for f, n, h in cuts]}
    src = sew if sew is not None else cut
    if curved:
        segs, cur = [], src.start * k
        at = {tuple(np.round(p, 4)): i for i, p in reversed(list(enumerate(S)))}
        for n, (q, first) in enumerate(zip(src.segs, src.first)):
            to = q[-1] * k
            if np.hypot(*(to - cur)) <= 1e-4 and q[0] == "L":
                continue
            a = first % len(S)
            b = src.first[n + 1] if n + 1 < len(src.first) else len(S)
            own_ = sa[a:max(b, a + 1)] or [sa[a]]
            v = {"kind": "line", "to": xy(to)} if q[0] == "L" else {
                "kind": "cubic", "c1": xy(q[1] * k), "c2": xy(q[2] * k), "to": xy(to)}
            v.update(edge=names[a], sa=float(np.median(own_)))
            segs.append(v)
            cur = to
        d["path"] = {"start": xy(src.start * k), "closed": True, "segments": segs}
    else:
        d["seam"], d["sa"], d["edges"] = [xy(p) for p in S], sa, names
    if fold is not None:
        d["fold"] = [{"a": xy(fold[0]), "b": xy(fold[1])}]
    # ---- notches, grain, marks, words
    ink = [s for s in marks if s.kind != "text" and s.is_ == "notch"]
    letters = [s for s in texts if s.is_ == "notch" or (D.maker == "AAMA / ASTM" and len(s.text) <= 2)]
    if letters and not ink:
        letters = []
    drop |= {id(s) for s in letters}
    spots = []
    for s in ink:
        q = s.mm if len(s.mm) == 1 else np.vstack([s.mm[:-1] + (s.mm[1:] - s.mm[:-1]) * f for f in np.linspace(0, 1, 21)])
        far, on = _near(S, q)
        i = int(far.argmin())
        spots.append([on[i], None, False])
    if spots:
        A = np.array([s.mm.mean(axis=0) for s in ink])
        for i in range(len(spots)):                                 # a double notch: two marks 8 mm apart
            for j in range(i + 1, len(spots)):
                if spots[i] and spots[j] and 7.0 < np.hypot(*(A[i] - A[j])) < 8.7 and not spots[i][2]:
                    twins = [s for s in letters if np.hypot(*(s.mm[0] - (A[i] + A[j]) / 2)) < 22.0]
                    if not twins or len(twins) > 1 and twins[0].text == twins[1].text:
                        spots[i] = [_near(S, [(A[i] + A[j]) / 2])[1][0], None, True]
                        spots[j] = None
        spots = [q for q in spots if q]
        seen = set()
        for s in letters:
            free = [(np.hypot(*(s.mm[0] - q[0])), i) for i, q in enumerate(spots) if q[1] is None]
            here = (s.text, tuple(np.round(s.mm[0], 1)))
            if free and min(free)[0] < 40.0 and here not in seen:
                spots[min(free)[1]][1] = s.text
                seen.add(here)
    d["notches"] = [{"at": xy(p), "letter": t, "double": two} for p, t, two in spots]
    grains = [s for s in marks if s.is_ == "grain" and s.kind == "path"]
    if grains:
        g = max(grains, key=lambda s: np.hypot(*(s.mm[-1] - s.mm[0])))
        if np.hypot(*(g.mm[-1] - g.mm[0])) > 5.0:
            d["grain"] = {"a": xy(g.mm[0]), "b": xy(g.mm[-1])}
            drop |= {id(s) for s in texts if s.text.upper() in ("GRAIN", "GRAINLINE", "GRAIN LINE")}
    A = np.asarray(S, float)
    c = (A.min(axis=0) + A.max(axis=0)) / 2
    along = (fold[1] - fold[0]) / np.hypot(*(fold[1] - fold[0])) if fold is not None else None      # cloth is folded along its grain
    if "grain" not in d:
        v = along if along is not None else P(0, 1)
        h = 0.22 * float(np.ptp(A @ v))
        d["grain"] = {"a": xy(c - v * h), "b": xy(c + v * h)}
        R.note("no grain line: one was drawn %s; check it" % ("along the fold" if along is not None else "straight up"), name)
    elif along is not None:
        a, b = (np.asarray(d["grain"][q], float) for q in "ab")
        u, mid, L = (b - a) / np.hypot(*(b - a)), (a + b) / 2, np.hypot(*(b - a))
        turned = math.degrees(math.acos(min(1.0, abs(float(u @ along)))))
        if 0.05 < turned < 5.0:
            v = along * (1 if u @ along > 0 else -1) * L / 2
            d["grain"] = {"a": pattern_doc.xy(mid - v), "b": pattern_doc.xy(mid + v)}
            R.note("the grain line is not quite along the fold; it was turned to it", name)
        elif turned >= 5.0:
            R.note("its grain line does not run along its fold, so no cutting layout can be made of it: turn the grain, or cut it "
                   "whole (Piece options in the design window)", name)
    d["lines"], d["texts"], d["buttons"], d["holes"] = [], [], [], []
    for s in marks:
        R.used[{None: "marks", "mark": "marks", "drill": "drill holes", "button": "buttons", "hole": "buttonholes", "cut": "marks",
                "seam": "marks", "notch": "notches", "grain": "grain lines", "fold": "fold lines", "text": "words"}[
                    "text" if s.kind == "text" else s.is_], s.layer] += 1
        if s.kind == "text":
            if id(s) not in drop:
                size = s.size * k / SVG_TEXT * (1 / 0.75 if D.kind == "DXF" else 1.0)
                d["texts"].append({"at": xy(s.mm[0]), "text": s.text, "size": round(min(60.0, max(4.0, size)), 2),
                                   "rot": round(-s.rot, 2) + 0.0})
        elif s.is_ in ("notch", "grain", "fold"):
            continue
        elif s.kind == "point" or s.is_ == "drill":
            c = np.mean(s.mm, axis=0)
            if s.is_ == "button" or (s.is_ == "drill" and getattr(D, "aama_own", False)):
                d["buttons"].append({"at": xy(c), "r": 6.0})
            elif s.is_ == "hole":
                d["holes"].append({"a": xy(c - [9, 0]), "b": xy(c + [9, 0])})
            else:
                d["lines"] += [{"points": [xy(c - v), xy(c + v)], "style": "mark"} for v in (P(4, 0), P(0, 4))]
        elif s.is_ == "button":
            Q = np.array(_loop(s, k)[0])
            d["buttons"].append({"at": xy((Q.min(axis=0) + Q.max(axis=0)) / 2), "r": round(float(np.ptp(Q[:, 0]) / 2), 2)})
        elif s.is_ == "hole":
            d["holes"].append({"a": xy(s.mm[0]), "b": xy(s.mm[-1])})
        else:
            Q, _ = _loop(s, k)
            Q = Q + [Q[0]] if s.closed else Q
            style = s.style
            if (style == "mark" and len(Q) == 3 and re.search(r"dart", s.layer or "", re.I)
                    and _near(C if C is not None else S, [Q[0], Q[2]])[0].max() < 25.0):
                style = "dart"                                      # mouth, tip, mouth: one that can be moved (freeform.move_dart)
            if len(Q) > 1:
                d["lines"].append({"points": [xy(p) for p in Q], "style": style})
    if label_at is not None:
        d["label_at"], d["label_rot"] = xy(label_at), round(label_rot, 2) + 0.0
    if top.also and lines == "auto":
        R.note("another outline of nearly the same shape lies inside it and became a mark. If the file has several "
               "sizes, choose one size's layer", name)
    R.used["cut lines" if known == "cut" else "stitching lines", top.layer] += 1
    if known == "cut" and top.sew is not None:
        R.used["stitching lines", top.sew.layer] += 1
    # ---- the file's own cut line, where the allowances alone would not give it
    try:
        d = pattern_doc.normalize_piece(d)
        if cut is not None:
            want = [xy(p) for p in (C if S is not C else S)]
            if apart(pattern_doc.piece_from_doc(d).cutline, want) > 0.02 and top.sew is not None or allowance:
                d = pattern_doc.give_cut(d, want)
        wrong = pattern_doc.validate_piece(d)
    except (ValueError, IndexError, ZeroDivisionError, FloatingPointError) as ex:
        wrong = ["its outline cannot be used (%s)" % ex]
    if wrong:
        refuse("; ".join(wrong))
        return
    R.pieces.append(d)
    R.places.append([float(v) for v in -shift])


def load(path, measures=None, **kw):
    """read() and build() in one. measures: the file a Seamly or Valentina pattern is drafted from, if not the one it names."""
    return build(read(path, **({"source": measures} if measures else {})), **kw)


# ------------------------------------------------------------------ on the projector

def picture(d, px=5.0):
    """A piece (or, for one that was refused, its bare outlines) white on black: (RGB array, mm per px)."""
    from PIL import Image, ImageDraw
    import export
    k = None
    if isinstance(d, dict):
        pc = pattern_doc.piece_from_doc(d)
        k = export.piece_marks(pc)
        polys = [(k["cut"], 255, 3, True)]
        if any(pc.sa):
            polys.append((k["seam"], 150, 2, True))
        polys += [(q, 200, 2, False) for q, _st in k["lines"]] + [(q[:2], 255, 4, False) for q in k["notches"]]
        if k["grain"]:
            polys += [(k["grain"][:2], 200, 2, False)] + [(h, 200, 2, False) for h in k["grain"][2]]
        polys += [(q, 255, 3, False) for q in k["holes"]]
    else:
        polys = [(q, 255, 3, True) for q in d]
    A = np.vstack([np.asarray(q, float) for q, *_ in polys])
    lo, pad = A.min(axis=0), 10.0
    w, h = np.ceil((np.ptp(A, axis=0) + 2 * pad) * px).astype(int)
    if w * h > 120e6:
        raise FormatError("a piece of %.1f x %.1f m is too large to show; is the scale right?" % (w / px / 1000, h / px / 1000))
    im = Image.new("L", (int(w), int(h)), 0)
    dr = ImageDraw.Draw(im)
    T = lambda p: tuple((np.asarray(p, float) - lo + pad) * px)
    for q, grey, wide, shut in polys:
        q = [T(p) for p in q]
        dr.line(q + (q[:1] if shut else []), fill=grey, width=wide, joint="curve")
    if k:
        import keystone
        for c, r in k["buttons"]:
            x, y = T(c)
            dr.ellipse([x - r * px, y - r * px, x + r * px, y + r * px], outline=255, width=2)
        for p, words, size, rot, _bold in k["texts"]:
            f = keystone._font(max(10, int(size * px)))
            box = dr.textbbox((0, 0), words, font=f)
            t = Image.new("L", (box[2] - box[0] + 4, box[3] - box[1] + 4), 0)
            ImageDraw.Draw(t).text((2 - box[0], 2 - box[1]), words, font=f, fill=220)
            t = t.rotate(rot, expand=True) if rot else t
            x, y = T(p)
            im.paste(220, (int(x - t.width / 2), int(y - t.height / 2)), t)
    return np.repeat(np.asarray(im)[:, :, None], 3, axis=2), 1.0 / px


def items(path, only=None, **kw):
    """keystone.LiveModel items, one per piece, at true size; a piece that was refused shows its outlines.
    only: the names of the pieces to show."""
    R = path if isinstance(path, Result) else load(path, **kw)
    base = os.path.splitext(os.path.basename(R.drawing.path))[0]
    out = []
    todo = [(d, d["name"]) for d in R.pieces if only is None or d["name"] in only]
    if only is None:
        todo += [(polys, n) for n, _w, polys in R.refused if polys]
    for d, name in todo:
        arr, mpp = picture(d)
        out.append((arr, mpp, (0, 0, arr.shape[1], arr.shape[0]), "%s: %s" % (base, name)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?")
    ap.add_argument("--unit", help="how long one unit of the file is: mm, cm, in, pt, px (96 per inch) or a number of mm")
    ap.add_argument("--layer", action="append", help="only this layer; repeat for more")
    ap.add_argument("--role", action="append", default=[], metavar="LAYER=ROLE", help="what a layer holds: " + ", ".join(ROLES))
    ap.add_argument("--lines", choices=["auto", "cut", "seam"], default="auto", help="what an outline is")
    ap.add_argument("--allowance", type=float, help="mm: in the cut line already, or to add to a stitching line")
    ap.add_argument("--json", help="write the pieces to this file (docs/freeform.md)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        import pattern_io_selftest
        return pattern_io_selftest.main()
    if not a.file:
        ap.print_help()
        return 2
    try:
        mm = None
        if a.unit:
            mm = UNITS[a.unit.lower()] if a.unit.lower() in UNITS else float(a.unit)
        D = read(a.file)
        for name, shown, n in D.layers():
            print("layer %-24s %4d%s" % (name or "(no name)", n, "" if shown else "  hidden"))
        R = build(D, mm, a.layer, dict(r.rsplit("=", 1) for r in a.role), a.lines, a.allowance)
    except (OSError, ValueError) as ex:
        print("Cannot use %s: %s" % (a.file, ex))
        return 1
    print("\n".join(R.words()))
    if a.json:
        pattern_doc.to_json({"format": pattern_doc.FORMAT, "version": pattern_doc.VERSION, "kind": "pieces",
                             "pieces": R.pieces}, a.json, indent=1)
        print("written: %s" % a.json)
    return 0 if R.pieces else 1


if __name__ == "__main__":
    sys.exit(main())
