#!/usr/bin/env python3
r"""
seamly.py - patterns made with Seamly2D or Valentina, drafted here from their measurements (IMPROVEMENTS.md, 60).

    python tools\seamly.py trousers.sm2d                       what is in it, and which measurements it needs
    python tools\seamly.py trousers.sm2d --measures anna.smis
    python tools\seamly.py jacket.val --measures sizes.vst --size 52 --height 182
    python tools\seamly.py --selftest

Such a file (.val, .sm2d) holds no outline. It holds the drafting: "from A go down back length / 2", curves between the
points, and which points and curves go round each piece. read() goes through these steps again, with a measurement file or
a person's measurements, and gives a pattern_io.Drawing: the stitching line of each piece with its curves, the allowance
of every edge, notches, the grain line, lines inside the piece, how many to cut. pattern_io.build() makes the pieces.

    P = Pattern(path)          the steps; P.needs: the measurements it is drafted from; P.wants: the file it names
    D = P.draw(values)         values {Seamly's name: mm}; NeedsMeasures when some are missing

A step that has no answer (two lines that do not meet) is not given a place all the same, as those programs do: the
pieces that hang on it are refused, with the step's name. Written from the public file format; no code from any other
program.
"""
import argparse
import math
import os
import re
import sys
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import measures  # noqa: E402
import pattern_io  # noqa: E402
from measures import MeasureError, formula  # noqa: E402
from pattern_io import FormatError, Shape  # noqa: E402

EXTENSIONS = (".val", ".sm2d")
MAX_STEPS = 60000
QUARTER = 4.0 / 3.0 * math.tan(math.pi / 8) / math.sqrt(2)          # the handles of a quarter circle, by the distance of its ends
ON = 0.6                        # mm: a point this near a curve is on it, and the piece's edge follows the curve from there
FORMULAS = ("length", "angle", "radius", "angle1", "angle2", "length1", "length2", "radius1", "radius2", "c1Radius", "c2Radius", "cRadius",
            "rotationAngle", "kAsm1", "kAsm2", "kCurve")
DRAWN = re.compile(r"(AngleLine_|Line_|(Angle1|Angle2|C1Length|C2Length|Radius1|Radius2|Radius)?(SplPath|Spl|ElArc|Arc)_)")
MATERIALS = {"0": "self", "1": "lining", "2": "interfacing", "3": "interlining"}


class NeedsMeasures(FormatError):
    """The pattern is drafted from measurements that were not given. .names: which; .wants: the file it names."""

    def __init__(self, names, wants, given=0):
        self.names, self.wants, self.given = list(names), wants, given
        self.pattern = None
        FormatError.__init__(self, "this pattern is drafted from body measurements%s: %s%s" % (
            ", and %d of them %s missing" % (len(self.names), "is" if len(self.names) == 1 else "are") if given else "",
            ", ".join(self.names[:12]) + (" and %d more" % (len(self.names) - 12) if len(self.names) > 12 else ""),
            ". The file it names is %s" % os.path.basename(wants.replace("\\", "/")) if wants else ""))


class Failed(measures.NoValue):
    """A step that has no answer, and why."""


# ------------------------------------------------------------------ geometry (mm, y down; angles in degrees, y up)

def V(x, y):
    return np.array([float(x), float(y)])


def toward(deg):
    return V(math.cos(math.radians(deg)), -math.sin(math.radians(deg)))


def angle(a, b):
    v = np.asarray(b) - np.asarray(a)
    return math.degrees(math.atan2(-v[1], v[0])) % 360.0


def dist(a, b):
    return float(np.hypot(*(np.asarray(b) - np.asarray(a))))


def meet(a, b, c, d):
    """Where the lines ab and cd, as long as need be, cross."""
    u, v, w = b - a, d - c, c - a
    det = u[0] * v[1] - u[1] * v[0]
    if abs(det) < 1e-9 * max(1e-9, np.hypot(*u) * np.hypot(*v)):
        raise Failed("its two lines are parallel")
    return a + u * ((w[0] * v[1] - w[1] * v[0]) / det)


def line_circle(c, r, a, b):
    """Where the line ab meets a circle, in the order from a to b."""
    L = dist(a, b)
    if L < 1e-9:
        raise Failed("its line has no length")
    u = (b - a) / L
    at = float((c - a) @ u)
    foot = a + u * at
    off = dist(c, foot)
    if off > r * (1 + 1e-9) + 1e-9:
        raise Failed("its line passes the circle by %.1f mm" % (off - r))
    h = math.sqrt(max(0.0, r * r - off * off))
    return [foot - u * h, foot + u * h]


def circles(c1, r1, c2, r2):
    """Where two circles cross: first the point to the right of the way from c1 to c2, as seen, then the other (Seamly's order)."""
    d = dist(c1, c2)
    if d < 1e-9 or d > (r1 + r2) * (1 + 1e-9) + 1e-9 or d < abs(r1 - r2) * (1 - 1e-9) - 1e-9:
        raise Failed("its two circles do not meet")
    u = (c2 - c1) / d
    x = (d * d + r1 * r1 - r2 * r2) / (2 * d)
    h = math.sqrt(max(0.0, r1 * r1 - x * x))
    n = V(-u[1], u[0])
    return [c1 + u * x + n * h, c1 + u * x - n * h]


_GX, _GW = np.polynomial.legendre.leggauss(24)


class Curve:
    """Cubics in a row (4 points each, mm). kind: Spl, SplPath, Arc or ElArc; name: what its lengths are called."""

    def __init__(self, cubics, kind="Spl", name="", ends=(), radii=(), angles=None):
        self.cubics = [np.asarray(q, float) for q in cubics]
        self.kind, self.name, self.ends, self.radii, self.angles = kind, name, ends, radii, angles

    @staticmethod
    def _speed(q, t):
        t = np.asarray(t)[:, None]
        d = 3 * ((1 - t) ** 2 * (q[1] - q[0]) + 2 * (1 - t) * t * (q[2] - q[1]) + t ** 2 * (q[3] - q[2]))
        return np.hypot(d[:, 0], d[:, 1])

    @classmethod
    def _part(cls, q, t):
        """Length of a cubic from 0 to t."""
        out = 0.0
        for i in range(4):
            a, b = t * i / 4, t * (i + 1) / 4
            out += float(cls._speed(q, a + (b - a) * (_GX + 1) / 2) @ _GW) * (b - a) / 2
        return out

    @property
    def lengths(self):
        return [self._part(q, 1.0) for q in self.cubics]

    @property
    def length(self):
        return float(sum(self.lengths))

    @property
    def start(self):
        return self.cubics[0][0]

    @property
    def end(self):
        return self.cubics[-1][3]

    @staticmethod
    def at(q, t):
        s = 1 - t
        return s ** 3 * q[0] + 3 * s * s * t * q[1] + 3 * s * t * t * q[2] + t ** 3 * q[3]

    @staticmethod
    def split(q, t):
        a, b, c = q[0] + (q[1] - q[0]) * t, q[1] + (q[2] - q[1]) * t, q[2] + (q[3] - q[2]) * t
        d, e = a + (b - a) * t, b + (c - b) * t
        f = d + (e - d) * t
        return np.array([q[0], a, d, f]), np.array([f, e, c, q[3]])

    def spot(self, s):
        """(which cubic, t) at the length s from the start."""
        Ls = self.lengths
        if not 0 <= s <= sum(Ls) * (1 + 1e-9) + 1e-6:
            raise Failed("%.1f mm along it is not on a curve of %.1f mm" % (s, sum(Ls)))
        for i, L in enumerate(Ls):
            if s <= L or i == len(Ls) - 1:
                lo, hi = 0.0, 1.0
                for _ in range(48):
                    t = (lo + hi) / 2
                    if self._part(self.cubics[i], t) < s:
                        lo = t
                    else:
                        hi = t
                return i, (lo + hi) / 2
            s -= L

    def cut(self, i, t):
        """The two halves, as lists of cubics; a half without length is an empty list."""
        a, b = self.split(self.cubics[i], t)
        A = self.cubics[:i] + ([a] if t > 1e-7 else [])
        B = ([b] if t < 1 - 1e-7 else []) + self.cubics[i + 1:]
        return A, B

    def turned(self):
        return Curve([q[::-1] for q in self.cubics[::-1]], self.kind, self.name, self.ends[::-1], self.radii)

    def flat(self, n=48):
        """(points, (cubic, t) of each)."""
        ts = np.linspace(0, 1, n + 1)
        P, W = [self.cubics[0][0]], [(0, 0.0)]
        for i, q in enumerate(self.cubics):
            for t in ts[1:]:
                P.append(self.at(q, t))
                W.append((i, float(t)))
        return np.array(P), W

    def near(self, p, last=False):
        """(distance, cubic, t) of the place on the curve nearest to p; `last`: of two equally near, the later."""
        P, W = self.flat()
        d = np.hypot(*(P - p).T)
        ks = np.flatnonzero(d <= d.min() + 1e-6)
        k = int(ks[-1] if last else ks[0])
        lo, hi = W[max(k - 1, 0)], W[min(k + 1, len(W) - 1)]
        i = W[k][0]
        spans = [(j, a, b) for j, a, b in ((lo[0], lo[1], 1.0 if lo[0] != i else hi[1] if hi[0] == i else 1.0),
                                          (i, 0.0 if lo[0] != i else lo[1], hi[1] if hi[0] == i else 1.0),
                                          (hi[0], 0.0 if hi[0] != i else lo[1] if lo[0] == i else 0.0, hi[1])) if b > a]
        best = (float(d[k]), i, W[k][1])
        g = (math.sqrt(5) - 1) / 2
        for j, a, b in spans:
            f = lambda t: dist(self.at(self.cubics[j], t), p)
            for _ in range(40):
                x, y = b - g * (b - a), a + g * (b - a)
                a, b = (a, y) if f(x) < f(y) else (x, b)
            t = (a + b) / 2
            if f(t) < best[0] - 1e-9:
                best = (f(t), j, t)
        return best

    def moved(self, A, b):
        return Curve([q @ A.T + b for q in self.cubics], self.kind, self.name, self.ends, self.radii)

    def crossings(self, a, b, ray=False):
        """Where the curve meets the line ab (`ray`: only from a onwards)."""
        u = (b - a) / max(dist(a, b), 1e-12)
        n = V(-u[1], u[0])
        P, W = self.flat(64)
        h = (P - a) @ n
        out = []
        for k in range(len(P) - 1):
            if h[k] == 0 or h[k] * h[k + 1] < 0 or (k == len(P) - 2 and h[k + 1] == 0):
                (i, t0), (j, t1) = W[k], W[k + 1]
                t0 = t0 if i == j else 0.0
                q = self.cubics[j]
                f0 = float((self.at(q, t0) - a) @ n)
                for _ in range(50):
                    m = (t0 + t1) / 2
                    f = float((self.at(q, m) - a) @ n)
                    if f * f0 > 0:
                        t0, f0 = m, f
                    else:
                        t1 = m
                p = self.at(q, (t0 + t1) / 2 if h[k] else t0)
                if not ray or (p - a) @ u > -1e-6:
                    if not any(dist(p, o) < 1e-6 for o in out):
                        out.append(p)
        return out


def arc(c, r, a1, a2, name=""):
    """An arc round c from angle a1 on to a2, against the clock (as seen)."""
    if r <= 0:
        raise Failed("its radius is %.2f mm" % r)
    span = (a2 - a1) % 360.0
    if span < 1e-9:
        span = 360.0
    q = pattern_io._arc_cubics(c, V(r, 0), V(0, -r), math.radians(a1), math.radians(a1 + span))
    return Curve(_cubics(c + r * toward(a1), q), "Arc", name, (), (r,), (a1 % 360.0, (a1 + span) % 360.0))


def ellipse(c, r1, r2, a1, a2, turn, name=""):
    if min(r1, r2) <= 0:
        raise Failed("one of its radii is 0")
    span = (a2 - a1) % 360.0
    span = span if span > 1e-9 else 360.0
    ax, ay = toward(turn) * r1, toward(turn + 90) * r2
    at = lambda deg: math.atan2(math.sin(math.radians(deg)) / r2, math.cos(math.radians(deg)) / r1)     # the ray at deg meets it here
    t1 = at(a1)
    t2 = at(a1 + span) if span < 360.0 - 1e-9 else t1
    while t2 <= t1 + 1e-9:
        t2 += 2 * math.pi
    q = pattern_io._arc_cubics(c, ax, ay, t1, t2)
    return Curve(_cubics(c + ax * math.cos(t1) + ay * math.sin(t1), q), "ElArc", name, (), (r1, r2), (a1 % 360.0, a2 % 360.0))


def _cubics(start, segs):
    out, cur = [], start
    for q in segs:
        out.append(np.array([cur, q[1], q[2], q[3]]))
        cur = q[3]
    return out


def _smooth(p1, p4, a1, a2):
    """The lengths of the two handles of a smooth curve through two points in given directions (Hobby 1986)."""
    L, chord = dist(p1, p4), angle(p1, p4)
    th, ph = math.radians(a1 - chord), math.radians(chord + 180.0 - a2)

    def rho(a, b):
        up = 2 + math.sqrt(2) * (math.sin(a) - math.sin(b) / 16) * (math.sin(b) - math.sin(a) / 16) * (math.cos(a) - math.cos(b))
        return up / (1 + (math.sqrt(5) - 1) / 2 * math.cos(a) + (3 - math.sqrt(5)) / 2 * math.cos(b))
    return L * rho(th, ph) / 3, L * rho(ph, th) / 3


# ------------------------------------------------------------------ the steps of a pattern

def _yes(v):
    return str(v).strip().lower() in ("1", "true", "yes")


def _deg(e, *names):
    return next((e.get(n) for n in names if e.get(n) is not None), None)


class Pattern:
    """The file, read but not drafted yet."""

    def __init__(self, path):
        self.path = path
        try:
            r = measures._root(path)
        except MeasureError as ex:
            raise FormatError(str(ex))
        if r.tag != "pattern":
            raise FormatError("this is not a Seamly or Valentina pattern (it begins with <%s>)" % r.tag)
        self.root = r
        self.version = (r.findtext("version") or "").strip()
        try:
            self.unit = measures.unit_of(r.findtext("unit") or "cm")
        except MeasureError as ex:
            raise FormatError(str(ex))
        self.k = measures.UNITS[self.unit]
        self.wants = (r.findtext("measurements") or "").strip()
        self.blocks = [e for e in r if e.tag in ("draw", "draftBlock")]
        self.steps, self.model, self.parts = [], {}, []
        for b in self.blocks:
            for part in b:
                if part.tag == "calculation":
                    self.steps += [(b.get("name") or "", e) for e in part]
                elif part.tag == "modeling":
                    for e in part.iter():
                        if e.tag in ("point", "spline", "arc", "elArc", "path") and e.get("id"):
                            self.model[e.get("id")] = e
                elif part.tag in ("details", "pieces"):
                    self.parts += [(b.get("name") or "", e) for e in part if e.tag in ("detail", "piece")]
        if len(self.steps) > MAX_STEPS:
            raise FormatError("there are too many steps in this pattern (more than %d)" % MAX_STEPS)
        self.own = OrderedDict()
        for e in r.iter():
            if e.tag in ("increment", "variable") and e.get("name"):
                self.own[e.get("name")] = e.get("formula") if e.get("formula") is not None else e.get("base") or "0"
        self.needs = self._needs()

    def _needs(self):
        """The measurements its formulas name, in the order they come up: all of them, not only those a step gets as far as."""
        out, seen = OrderedDict(), set()

        def look(text):
            try:
                T = measures.tokens(str(text))
            except MeasureError:                                      # said by the step itself, later
                return
            for i, (kind, t) in enumerate(T):
                if kind != "name" or t in measures.CONSTANTS or (t in measures.FUNCTIONS and T[i + 1:i + 2] == [("op", "(")]):
                    continue
                if t in self.own:
                    if t not in seen:
                        seen.add(t)
                        look(self.own[t])
                elif not t.startswith("#") and not t.startswith("Current") and not DRAWN.match(t):
                    out[t] = True
        for _b, e in self.steps:
            for q in e.iter():
                for a in FORMULAS:
                    if q.get(a):
                        look(q.get(a))
        for _b, e in self.parts:
            for q in [e] + list(e.iter("node")) + list(e.iter("grainline")):
                for a in ("width", "before", "after", "length", "rotation"):
                    if q.get(a) and q.tag != "data":
                        look(q.get(a))
        return list(out)

    def beside(self):
        """The measurement file this pattern names, where it is beside the pattern (or where it says)."""
        if not self.wants:
            return None
        here, name = os.path.dirname(os.path.abspath(self.path)), self.wants.replace("\\", "/")
        base = os.path.splitext(name.split("/")[-1])[0]
        tries = [os.path.join(here, *[q for q in name.split("/") if q]), os.path.join(here, name.split("/")[-1])]
        tries += [os.path.join(here, base + x) for x in measures.ONE + measures.SIZES]
        return next((os.path.normpath(p) for p in tries if os.path.isfile(p)), None)

    # ---- drafting

    def draw(self, values=None, words="", needs=False):
        """The pattern, drafted. values: {Seamly's name: mm, or degrees}. -> pattern_io.Drawing"""
        return _Draft(self, values or {}, words).run(needs)


class _Draft:
    def __init__(self, P, values, words):
        self.P, self.k, self.values, self.said = P, P.k, values, words
        self.missing, self.objs, self.curves, self.kinds = OrderedDict(), {}, {}, {}
        self.numbers, self.busy, self.here = {}, set(), None
        self.names, self.looked, self.told = {}, False, []            # names: point -> its number, the latest so far (blocks repeat them)

    # ---- numbers

    def size(self):
        s = self.values.get("size")
        return s if s is not None else self.values.get("bust_circ")

    def value(self, name):
        """A name in a formula, in the pattern's own unit."""
        if name in ("CurrentLength",):
            if self.here is None:
                raise Failed("CurrentLength means nothing here")
            return self.here / self.k
        if name == "CurrentSeamAllowance":
            return self.width / self.k
        if name in self.numbers:
            return self.numbers[name]
        if name in self.P.own:
            if name in self.busy:
                raise Failed("%s is worked out from itself" % name)
            self.busy.add(name)
            before, self.looked = self.looked, False
            try:
                v = formula(self.P.own[name], self.value)
            finally:
                self.busy.discard(name)
            if not self.looked:                                       # (one that looks at the drawing may change as that goes on)
                self.numbers[name] = v
            self.looked |= before
            return v
        if name in self.values:
            return self.values[name] / (1.0 if measures.is_angle(name) else self.k)
        v = self.drawn(name)
        if v is not None:
            return v
        if name.startswith("#"):
            raise Failed("the pattern has no value called %s" % name)
        self.missing.setdefault(name, True)
        raise Failed("the measurement %s is missing" % name)

    def _pair(self, rest):
        """'A_B' as two points; their names may have a _ themselves."""
        q = rest.split("_")
        for i in range(1, len(q)):
            a, b = "_".join(q[:i]), "_".join(q[i:])
            if a in self.names and b in self.names:
                return self.obj(self.names[a]), self.obj(self.names[b])
        return None

    def drawn(self, name):
        """The length or angle of something drawn before: Line_A_B, AngleLine_A_B, Spl_A_B, SplPath_A_B_Seg_2, Arc_A ..."""
        self.looked = True
        for head in ("AngleLine_", "Line_"):
            if name.startswith(head):
                q = self._pair(name[len(head):])
                if q is None:
                    raise Failed("%s names a point that is not there" % name)
                return angle(*q) if head == "AngleLine_" else dist(*q) / self.k
        m = re.match(r"(Angle1|Angle2|C1Length|C2Length|Radius1|Radius2|Radius)?((?:SplPath|Spl|ElArc|Arc)_.+?)(?:_Seg_(\d+))?$", name)
        if not m:
            return None
        what, base, seg = m.group(1), m.group(2), m.group(3)
        c = self.curves.get(base)
        if c is None and base.count("_") > 1:
            c = self.curves.get(base.rsplit("_", 1)[0]) if base.startswith(("Arc_", "ElArc_")) else None
        if c is None:
            raise Failed("%s names a curve that is not there" % name)
        if isinstance(c, Failed):
            raise Failed("%s: %s" % (base, c))
        if seg:
            if not 1 <= int(seg) <= len(c.cubics):
                raise Failed("%s: the curve has %d parts" % (name, len(c.cubics)))
            return c.lengths[int(seg) - 1] / self.k
        first, last = c.cubics[0], c.cubics[-1]
        if what is None:
            return c.length / self.k
        if what.startswith("Radius"):
            return c.radii[1 if what == "Radius2" and len(c.radii) > 1 else 0] / self.k if c.radii else 0.0
        if what.startswith("C"):
            return (dist(first[0], first[1]) if what[1] == "1" else dist(last[3], last[2])) / self.k
        if c.angles:
            return c.angles[0 if what == "Angle1" else 1]
        return angle(first[0], first[1] if dist(first[0], first[1]) > 1e-6 else first[2]) if what == "Angle1" else angle(
            last[3], last[2] if dist(last[3], last[2]) > 1e-6 else last[1])

    def num(self, e, attr, default=None):
        t = e.get(attr)
        if t is None or not t.strip():
            if default is None:
                raise Failed("it has no %s" % attr)
            return default
        return formula(t, self.value)

    def mm(self, e, attr, default=None):
        v = self.num(e, attr, default)
        return v * self.k

    # ---- things

    def obj(self, id_, want=None):
        id_ = str(id_)
        seen = 0
        while id_ not in self.objs and id_ in self.P.model and seen < 30:
            id_, seen = self.P.model[id_].get("idObject") or "", seen + 1
        o = self.objs.get(id_)
        if o is None:
            if any(t.get("type") == "unionDetails" for t in self.P.root.iter("tools")):
                raise Failed("two pieces were joined to make it (the tool Union), and the file does not say how it came out. Make it "
                             "again as a piece of its own in Seamly2D")
            raise Failed("it needs something (number %s) that is not in the file" % (id_ or "?"))
        if isinstance(o, Failed):
            raise Failed(str(o))
        if want is Curve and not isinstance(o, Curve) or want is np.ndarray and isinstance(o, Curve):
            raise Failed("it needs a %s and finds something else" % ("curve" if want is Curve else "point"))
        return o

    def pt(self, e, *names):
        t = _deg(e, *names)
        if t is None:
            raise Failed("it has no %s" % names[0])
        return self.obj(t, np.ndarray)

    def cv(self, e, *names):
        t = _deg(e, *names)
        if t is None:
            raise Failed("it has no %s" % names[0])
        return self.obj(t, Curve)

    def keep(self, id_, o, name=None):
        self.objs[str(id_)] = o
        if isinstance(o, Curve) and o.name:
            self.curves[o.name] = o
        if name:
            self.kinds[str(id_)] = name
            self.names[name] = str(id_)

    def called(self, id_):
        id_ = str(id_)
        return self.kinds.get(id_, id_)

    def run(self, needs):
        self.width, self.wrong = 0.0, OrderedDict()
        for block, e in self.P.steps:
            id_ = e.get("id")
            kind = (e.get("type") or "").strip()
            self.here = None
            try:
                with np.errstate(all="ignore"):
                    self.step(e, e.tag, kind, id_)
            except (Failed, MeasureError, ArithmeticError, IndexError) as ex:
                f = Failed(str(ex))
                label = e.get("name") or e.get("name1") or {"line": "a line", "operation": "a move or turn"}.get(e.tag, "a curve")
                if "is missing" not in str(ex) and not str(ex).startswith("step "):
                    f = Failed("step %s (%s): %s" % (label, kind or e.tag, ex))
                    if e.tag != "line":
                        self.wrong.setdefault(str(f), block)
                self.fail(e, id_, f)
        D = pattern_io.Drawing(self.P.path, "Pattern")
        D.mm, D.maker = 1.0, "Seamly2D" if self.P.path.lower().endswith(".sm2d") else "Valentina"
        D.cuts, D.told = {}, []
        n = 0
        for block, e in self.P.parts:
            n += 1
            scope = "piece %d" % n
            D.scopes[scope] = (e.get("name") or "").strip() or "%s %d" % (block or "piece", n)
            try:
                self.piece(D, scope, block, e)
            except (Failed, MeasureError, ArithmeticError, IndexError) as ex:
                D.refused.append((D.scopes[scope], str(ex), []))
        lack = [m for m in OrderedDict.fromkeys(self.P.needs + list(self.missing)) if m not in self.values]
        if lack:
            raise NeedsMeasures(lack, self.P.wants, len(set(self.P.needs) & set(self.values)))
        if needs:
            return None
        D.told += self.told
        if not self.P.parts:
            raise FormatError("this pattern is a draft without pieces: %d steps, and no piece was made of them. Make its pieces "
                              "in Seamly2D or Valentina first" % len(self.P.steps))
        D.scale_words = "drafted again in %s%s" % (self.P.unit, ", from " + self.said if self.said else (
            ", without any body measurement" if not self.P.needs else ""))
        if self.wrong:
            D.told.append("%d of the %d steps %s no answer with these measurements: %s" % (
                len(self.wrong), len(self.P.steps), "has" if len(self.wrong) == 1 else "have",
                "; ".join(list(self.wrong)[:3]) + ("; ..." if len(self.wrong) > 3 else "")))
        return D

    def fail(self, e, id_, f):
        self.objs[str(id_)] = f
        if e.get("name"):
            self.kinds[str(id_)] = e.get("name")
            self.names[e.get("name")] = str(id_)
        t = e.get("type") or ""
        if t.startswith("cut"):
            self.objs[str(int(id_) + 1)] = self.objs[str(int(id_) + 2)] = f
        for a in ("point1", "point2"):
            if t == "trueDarts" and e.get(a):
                self.objs[e.get(a)] = f
        for d in e.iter("destination"):
            for i in d:
                self.objs[i.get("idObject") or ""] = f

    # ---- one step

    def step(self, e, tag, kind, id_):
        if tag == "line":
            return
        if tag == "point":
            self.keep(id_, self.point(e, kind, id_), e.get("name"))
        elif tag == "spline":
            self.keep(id_, self.spline(e, kind))
        elif tag in ("arc", "elArc"):
            self.keep(id_, self.arc(e, tag, kind))
        elif tag == "operation":
            self.operation(e, kind)
        else:
            raise Failed("the tool %r is not known" % (tag + (" " + kind if kind else "")))

    def point(self, e, kind, id_):
        if kind in ("single", "sing le"):
            return V(self.num(e, "x"), self.num(e, "y")) * self.k
        if kind == "endLine":
            return self.pt(e, "basePoint") + toward(self.num(e, "angle")) * self.mm(e, "length")
        if kind == "alongLine":
            a, b = self.pt(e, "firstPoint"), self.pt(e, "secondPoint")
            self.here = dist(a, b)
            L = self.mm(e, "length")
            if self.here < 1e-9:
                if abs(L) < 1e-9:
                    return a.copy()
                raise Failed("its line has no length")
            return a + (b - a) / self.here * L
        if kind == "normal":
            a, b = self.pt(e, "firstPoint"), self.pt(e, "secondPoint")
            return a + toward(angle(a, b) + 90.0 + self.num(e, "angle", 0.0)) * self.mm(e, "length")
        if kind == "bisector":
            a, b, c = (self.pt(e, n) for n in ("firstPoint", "secondPoint", "thirdPoint"))
            p, q = angle(b, a), angle(b, c)
            turn = (q - p + 180.0) % 360.0 - 180.0
            return b + toward(p + turn / 2) * self.mm(e, "length")
        if kind == "shoulder":
            a, b, c = self.pt(e, "p1Line"), self.pt(e, "p2Line"), self.pt(e, "pShoulder")
            L = self.mm(e, "length")
            if L <= dist(c, b):
                raise Failed("its length of %.1f mm does not reach past the end of its line" % L)
            return line_circle(c, L, a, b)[1]
        if kind == "pointOfContact":
            c, a, b = self.pt(e, "center"), self.pt(e, "firstPoint"), self.pt(e, "secondPoint")
            q = line_circle(c, self.mm(e, "radius"), a, b)
            u, L = (b - a) / dist(a, b), dist(a, b)
            on = [p for p in q if -1e-6 <= (p - a) @ u <= L + 1e-6]
            return min(on or q, key=lambda p: dist(a, p))
        if kind == "lineIntersect":
            return meet(*(self.pt(e, n) for n in ("p1Line1", "p2Line1", "p1Line2", "p2Line2")))
        if kind in ("pointOfIntersection", "intersectXY"):
            return V(self.pt(e, "firstPoint")[0], self.pt(e, "secondPoint")[1])
        if kind == "height":
            p, a, b = self.pt(e, "basePoint"), self.pt(e, "p1Line"), self.pt(e, "p2Line")
            if dist(a, b) < 1e-9:
                raise Failed("its line has no length")
            return a + (b - a) * float((p - a) @ (b - a)) / dist(a, b) ** 2
        if kind == "triangle":
            a, b, p, q = (self.pt(e, n) for n in ("axisP1", "axisP2", "firstPoint", "secondPoint"))
            start = meet(a, b, p, q)
            u = (b - a) / dist(a, b)
            hits = [h for h in line_circle((p + q) / 2, dist(p, q) / 2, a, b) if (h - start) @ u > 1e-9]
            if not hits:
                raise Failed("no right angle over its line lies on its axis")
            return min(hits, key=lambda h: dist(start, h))
        if kind == "lineIntersectAxis":
            p = self.pt(e, "basePoint")
            return meet(p, p + toward(self.num(e, "angle")) * 100.0, self.pt(e, "p1Line"), self.pt(e, "p2Line"))
        if kind == "curveIntersectAxis":
            p = self.pt(e, "basePoint")
            u = toward(self.num(e, "angle")) * 100.0                  # forwards first; only when nothing is there, backwards
            hits = self.cv(e, "curve").crossings(p, p + u, ray=True) or self.cv(e, "curve").crossings(p, p - u, ray=True)
            if not hits:
                raise Failed("its line does not meet the curve")
            hit, c, name = min(hits, key=lambda h: dist(p, h)), self.cv(e, "curve"), e.get("name") or ""
            if len(c.ends) == 2:                                      # its two parts have lengths by name, but are no curves of their own
                _d, i, t = c.near(hit)
                for part, ends in zip(c.cut(i, t), ((c.ends[0], name), (name, c.ends[1]))):
                    self.curves["%s_%s" % (c.kind, "_".join(ends))] = Curve(part or [[hit] * 4], c.kind, "", ends)
            return hit
        if kind in ("cutSpline", "cutSplinePath", "cutArc"):
            c = self.cv(e, "spline", "splinePath", "arc", "curve")
            self.here = c.length
            s = self.mm(e, "length")
            if (e.get("direction") or "").lower() == "backward" or s < 0:
                s = c.length - abs(s) if s >= 0 else c.length + s
            if not -1e-6 <= s <= c.length + 1e-6:                     # Seamly takes the end of the curve then; the shape is the author's
                self.told.append("step %s lies %.0f mm along a curve of %.0f mm: its end was taken, as Seamly does" % (
                    e.get("name"), s, c.length))
            i, t = c.spot(min(max(s, 0.0), c.length))
            A, B = c.cut(i, t)
            p = Curve.at(c.cubics[i], t)
            name, id0 = e.get("name") or "", int(id_)
            head = {"cutSpline": "Spl", "cutSplinePath": "SplPath", "cutArc": "Arc"}[kind]
            for n, (part, ends) in enumerate(((A, (c.ends[:1] + (name,))), (B, ((name,) + c.ends[-1:]))), 1):
                q = Curve(part or [[p] * 4], c.kind, "" if head == "Arc" else "%s_%s" % (head, "_".join(ends)), ends, c.radii)
                if c.angles and part:
                    q.angles = tuple(angle(self._centre(c), z) for z in (q.start, q.end))
                self.keep(id0 + n, q)
            return p
        if kind == "pointOfIntersectionArcs":
            a, b = self.cv(e, "firstArc"), self.cv(e, "secondArc")
            q = circles(self._centre(a), a.radii[0], self._centre(b), b.radii[0])
            on = [p for p in q if a.near(p)[0] < 0.05 and b.near(p)[0] < 0.05]
            if not on:
                raise Failed("its two arcs do not meet")
            return self._which(q if len(on) == 2 else on, e)
        if kind == "pointOfIntersectionCircles":
            return self._which(circles(self.pt(e, "c1Center"), self.mm(e, "c1Radius"), self.pt(e, "c2Center"), self.mm(e, "c2Radius")), e)
        if kind in ("pointFromCircleAndTangent", "pointFromArcAndTangent"):
            p = self.pt(e, "tangent")
            if kind == "pointFromArcAndTangent":
                a = self.cv(e, "arc")
                c, r = self._centre(a), a.radii[0]
            else:
                a, c, r = None, self.pt(e, "cCenter"), self.mm(e, "cRadius")
            d = dist(p, c)
            if d < r - 1e-9:
                raise Failed("its point lies inside the circle")
            q = circles(p, math.sqrt(max(d * d - r * r, 0.0)), c, r)
            if a is not None:
                on = [z for z in q if a.near(z)[0] < 0.05]
                if not on:
                    raise Failed("no tangent touches the arc")
                q = q if len(on) == 2 else on
            return self._which(q, e)
        if kind == "pointOfIntersectionCurves":
            a, b = self.cv(e, "curve1"), self.cv(e, "curve2")
            P, _w = a.flat(64)
            hits = []
            for p, q in zip(P, P[1:]):
                L = dist(p, q)
                if L > 1e-9:
                    hits += [h for h in b.crossings(p, q, ray=True) if (h - p) @ (q - p) / L <= L + 1e-6]
            if not hits:
                raise Failed("its two curves do not cross")
            low, right = e.get("vCrossPoint") == "2", e.get("hCrossPoint") == "2"
            y = max(h[1] for h in hits) if low else min(h[1] for h in hits)
            row = [h for h in hits if abs(h[1] - y) < 0.05]
            return max(row, key=lambda h: h[0]) if right else min(row, key=lambda h: h[0])
        if kind == "trueDarts":
            a, b, d1, d2, d3 = (self.pt(e, n) for n in ("baseLineP1", "baseLineP2", "dartP1", "dartP2", "dartP3"))
            turn = (angle(d2, d1) - angle(d2, d3)) % 360.0            # closing the dart lays d3 on d1
            bb = d2 + toward(angle(d2, b) + turn) * dist(d2, b)
            p1 = meet(a, bb, d2, d1)
            p2 = d2 + toward(angle(d2, p1) - turn) * dist(d2, p1)
            self.keep(e.get("point1"), p1, e.get("name1"))
            self.keep(e.get("point2"), p2, e.get("name2"))
            return p1
        raise Failed("the tool %r is not known" % kind)

    def _centre(self, c):
        """The middle of a circle's arc, from its curve."""
        q = c.cubics[0]
        a, b, r = q[0], q[1], c.radii[0]
        u = (b - a) / dist(a, b)
        n = V(-u[1], u[0])
        return min((a + n * r, a - n * r), key=lambda z: abs(dist(z, q[3]) - r))

    def _which(self, q, e):
        n = 2 if str(e.get("crossPoint") or "1") == "2" else 1
        return q[min(n, len(q)) - 1]

    def _named(self, a, b, head, e):
        n = "%s_%s_%s" % (head, self.called(a), self.called(b))
        return n + ("_%s" % e.get("duplicate") if (e.get("duplicate") or "0") != "0" else "")

    def spline(self, e, kind):
        if kind in ("simple", "simpleInteractive"):
            a, b = self.pt(e, "point1"), self.pt(e, "point4")
            a1, a2 = self.num(e, "angle1"), self.num(e, "angle2")
            if e.get("length1") is not None:
                l1, l2 = self.mm(e, "length1"), self.mm(e, "length2")
            else:                                                 # the older way: a part of the way between the points, times factors
                L = self.num(e, "kCurve", 1.0) * QUARTER * dist(a, b)
                l1, l2 = L * self.num(e, "kAsm1", 1.0), L * self.num(e, "kAsm2", 1.0)
            if _yes(e.get("autoSmooth")):
                l1, l2 = _smooth(a, b, a1, a2)
            mode = e.get("lengthMode") or "0"
            made = lambda f: Curve([[a, a + toward(a1) * l1 * (f if mode != "2" else 1), b + toward(a2) * l2 * (f if mode != "1" else 1), b]],
                                   "Spl", self._named(e.get("point1"), e.get("point4"), "Spl", e),
                                   (self.called(e.get("point1")), self.called(e.get("point4"))))
            if mode != "0" and e.get("length"):
                want, lo, hi = self.mm(e, "length"), 0.0, 1.0
                while made(hi).length < want and hi < 64:
                    hi *= 2
                if not made(0.0).length - 0.05 <= want <= made(hi).length + 0.05:
                    raise Failed("a curve between its points cannot be %.1f mm long" % want)
                for _ in range(50):
                    m = (lo + hi) / 2
                    lo, hi = (m, hi) if made(m).length < want else (lo, m)
                return made((lo + hi) / 2)
            return made(1.0)
        if kind == "cubicBezier":
            q = [self.pt(e, "point%d" % i) for i in (1, 2, 3, 4)]
            return Curve([q], "Spl", self._named(e.get("point1"), e.get("point4"), "Spl", e),
                         (self.called(e.get("point1")), self.called(e.get("point4"))))
        nodes = [q for q in e if q.tag == "pathPoint"]
        ids = [q.get("pSpline") for q in nodes]
        if len(nodes) < 2:
            raise Failed("its curve has fewer than two points")
        ends = (self.called(ids[0]), self.called(ids[-1]))
        P = [self.obj(i, np.ndarray) for i in ids]
        if kind == "cubicBezierPath":
            n = (len(P) - 1) // 3
            if not n:
                raise Failed("its curve has fewer than four points")
            return Curve([P[3 * i:3 * i + 4] for i in range(n)], "SplPath", self._named(ids[0], ids[3 * n], "SplPath", e),
                         (ends[0], self.called(ids[3 * n])))
        if kind not in ("path", "pathInteractive"):
            raise Failed("the tool %r is not known" % ("spline " + kind))
        out = []
        for i in range(len(P) - 1):
            a, b, u, w = P[i], P[i + 1], nodes[i], nodes[i + 1]
            if u.get("length2") is not None or w.get("length1") is not None:
                h1 = toward(self.num(u, "angle2")) * self.mm(u, "length2", 0.0)
                h2 = toward(self.num(w, "angle1")) * self.mm(w, "length1", 0.0)
            else:                                                 # one angle: the way out; the way in is opposite
                L = self.num(e, "kCurve", 1.0) * QUARTER * dist(a, b)
                h1 = toward(self.num(u, "angle")) * L * self.num(u, "kAsm2", 1.0)
                h2 = toward(self.num(w, "angle") + 180.0) * L * self.num(w, "kAsm1", 1.0)
            out.append([a, a + h1, b + h2, b])
        return Curve(out, "SplPath", self._named(ids[0], ids[-1], "SplPath", e), ends)

    def arc(self, e, tag, kind):
        c, name = self.pt(e, "center"), self.called(e.get("center"))
        a1 = self.num(e, "angle1")
        head = "Arc_" if tag == "arc" else "ElArc_"
        n = head + name
        if n in self.curves:
            n += "_%s" % e.get("id")
        if tag == "arc":
            r = self.mm(e, "radius")
            if kind == "arcWithLength":
                L = self.mm(e, "length")
                if r <= 0 or not L:
                    raise Failed("its radius or its length is 0")
                turn = math.degrees(L / r)
                if abs(turn) > 360.0 + 1e-6:
                    raise Failed("its length goes more than once round")
                return arc(c, r, a1, a1 + turn, n) if turn > 0 else arc(c, r, a1 + turn, a1, n).turned()
            return arc(c, r, a1, self.num(e, "angle2"), n)
        r1, r2, turn = self.mm(e, "radius1"), self.mm(e, "radius2"), self.num(e, "rotationAngle", 0.0)
        if e.get("length") is not None:
            whole = ellipse(c, r1, r2, a1, a1 + 360.0, turn, n)
            L = self.mm(e, "length")
            i, t = whole.spot(L % whole.length if L != whole.length else L)
            part, _rest = whole.cut(i, t)
            return Curve(part, "ElArc", n, (), (r1, r2))
        return ellipse(c, r1, r2, a1, self.num(e, "angle2"), turn, n)

    def operation(self, e, kind):
        if kind == "rotation":
            c, A = self.pt(e, "center"), _turn(self.num(e, "angle"))
            b = c - A @ c
        elif kind == "moving":
            v = toward(self.num(e, "angle")) * self.mm(e, "length")
            r = self.num(e, "rotationAngle", 0.0)
            A, b = np.eye(2), v
            if abs(r % 360.0) > 1e-9:
                ps = [self.obj(i.get("idObject") or i.get("id")) for s in e.iter("source") for i in s]
                if (e.get("center") or "0") != "0":
                    c = self.pt(e, "center") + v
                else:                                                 # the middle of all that is moved
                    q = np.vstack([p[None] if isinstance(p, np.ndarray) else p.flat()[0] for p in ps])
                    c = (q.min(axis=0) + q.max(axis=0)) / 2 + v
                A = _turn(r)
                b = A @ (v - c) + c
        elif kind in ("flippingByLine", "flippingByAxis"):
            if kind == "flippingByLine":
                p, q = self.pt(e, "p1Line"), self.pt(e, "p2Line")
            else:
                p = self.pt(e, "center")
                q = p + (V(0, 1) if e.get("axisType") == "1" else V(1, 0))
            if dist(p, q) < 1e-9:
                raise Failed("its line has no length")
            u = (q - p) / dist(p, q)
            A = 2 * np.outer(u, u) - np.eye(2)
            b = p - A @ p
        else:
            raise Failed("the tool %r is not known" % kind)
        src = [(i.get("idObject") or i.get("id"), i.get("alias")) for s in e.iter("source") for i in s]
        dst = [i.get("idObject") for s in e.iter("destination") for i in s]
        suffix = e.get("suffix") or ""
        for (s, alias), d in zip(src, dst):
            try:
                o = self.obj(s)
            except Failed as ex:
                self.objs[d] = ex
                continue
            if isinstance(o, Curve):
                q = o.moved(A, b)
                q.ends = tuple(n + suffix for n in o.ends)
                q.name = alias or (o.name + suffix if o.name else "")
                if q.ends:
                    self.curves["%s_%s" % (o.kind, "_".join(q.ends))] = q
                if o.radii and o.kind == "Arc":
                    c = self._centre(q)
                    q.angles = (angle(c, q.start), angle(c, q.end))
                self.keep(d, q)
            else:
                name = alias or self.called(s) + suffix
                self.keep(d, A @ o + b, name)

    # ---- one piece

    def piece(self, D, scope, block, e):
        where = V(float(e.get("mx") or 0), float(e.get("my") or 0)) * self.k
        put = lambda kind, role, **kw: D.put(Shape(kind, block, scope, role, **kw))
        if e.get("width") is not None:
            self.width = self.mm(e, "width")
        has = _yes(e.get("seamAllowance") if e.get("seamAllowance") is not None else e.get("supplement") or "0")
        inside = _yes(e.get("seamAllowanceBuiltIn"))
        holder = e.find("nodes")
        nodes = [q for q in (holder if holder is not None else e) if q.tag == "node" and q.get("nodeType", "Contour") == "Contour"
                 and not _yes(q.get("excluded"))]
        if len(nodes) < 2:
            raise Failed("it has no outline")
        start, segs, sa, cuts = self.outline(nodes, True, has and not inside)
        start, segs, sa, holes, spikes = untangled(start, segs, sa)
        if not inside and not has:
            D.told.append("%s has no seam allowance in the file" % D.scopes[scope])
        move = lambda q: tuple(p + where for p in q)
        round_ = pattern_io._loop(Shape("path", start=start + where, segs=[(q[0],) + move(q[1:]) for q in segs]), 1.0)[0]
        if len(round_) < 3 or pattern_io.pattern_doc.self_intersections(round_):
            D.refused.append((D.scopes[scope], "its outline crosses itself" if len(round_) > 2 else "its outline has no size", [np.array(round_)]))
            return
        put("path", "cut" if inside else "seam", start=start + where, segs=[(q[0],) + move(q[1:]) for q in segs], closed=True,
            sa=None if inside else sa)
        if inside:
            D.told.append("%s has its seam allowance in its outline: taken as the cut line" % D.scopes[scope])
        for p in cuts:
            put("point", "notch", start=p + where)
        for a, s in holes:                                            # a dart inside the piece, reached along a line drawn there and back
            put("path", "mark", start=a + where, segs=[(z[0],) + move(z[1:]) for z in s], closed=True)
        if holes:
            D.told.append("%s: %s inside it, joined to its edge by a line drawn there and back, became %s" % (
                D.scopes[scope], *(("a shape", "a mark (a dart, probably)") if len(holes) == 1 else ("%d shapes" % len(holes), "marks (darts, probably)"))))
        elif spikes:
            D.told.append("%s: a line of its outline that is drawn there and back was left out" % D.scopes[scope])
        # ---- lines inside
        inner = e.find("iPaths")
        for rec in inner if inner is not None else []:
            m = self.P.model.get(rec.get("path") or "")
            q = m.find("nodes") if m is not None else None
            if q is None:
                continue
            try:
                a, s, _sa, _c = self.outline([n for n in q if n.tag == "node" and not _yes(n.get("excluded"))], False, False)
            except Failed as ex:
                D.told.append("%s: a line inside it was left out (%s)" % (D.scopes[scope], ex))
                continue
            if s:
                put("path", "mark", start=a + where, segs=[(z[0],) + move(z[1:]) for z in s])
        if e.find("csa") is not None and len(e.find("csa")):
            D.told.append("%s has a seam allowance drawn by hand: its even width was taken instead" % D.scopes[scope])
        # ---- the fold
        folds = [i for i, n in enumerate(nodes) if n.get("foldLine")]
        fold = False
        if len(folds) == 2:
            a, b = (self.obj(nodes[i].get("idObject"), np.ndarray) + where for i in folds)
            put("path", "fold", start=a, segs=[("L", b)])
            fold = True
        # ---- grain
        g = e.find("grainline")
        if g is not None and _yes(g.get("visible")):
            try:
                pins = [g.get(n) for n in ("topPin", "bottomPin", "topAnchorPoint", "bottomAnchorPoint") if (g.get(n) or "0") != "0"]
                if len(pins) >= 2:
                    a, b = self.obj(pins[0], np.ndarray), self.obj(pins[1], np.ndarray)
                else:
                    P = np.array([start] + [s[-1] for s in segs])
                    mid, L = (P.min(axis=0) + P.max(axis=0)) / 2, self.mm(g, "length", 0.0)
                    v = toward(self.num(g, "rotation", 90.0))
                    L = L if L > 10 else 0.4 * float(np.ptp(P @ v))
                    a = V(float(g.get("mx") or 0), float(g.get("my") or 0)) * self.k
                    if not all(pattern_io._within(P, [z]) > 0.99 for z in (a + v * L * 0.02, a + v * L)):
                        a = mid - v * L / 2                      # its place is the label's, on the sheet: only the direction counts
                    b = a + v * L
                put("path", "grain", start=a + where, segs=[("L", b + where)])
            except (Failed, MeasureError) as ex:
                D.told.append("%s: its grain line was left out (%s)" % (D.scopes[scope], ex))
        # ---- how many
        data = e.find("data")
        cuts = []
        if data is not None:
            on = fold or _yes(data.get("onFold"))
            mate = lambda n: "fold" if on else "pair" if n % 2 == 0 and not _yes(e.get("forbidFlipping")) else "single"
            for m in data.iter("mcp"):
                n = max(1, min(20, int(float(m.get("cutNumber") or 1))))
                fab = pattern_io.fabric_name(m.get("userDef")) if m.get("material") == "4" and m.get("userDef") else MATERIALS.get(
                    m.get("material") or "0", "self")
                how = "fold" if m.get("placement") == "1" else mate(n)
                cuts.append((fab, n, how))
            if not cuts and data.get("quantity"):
                n = max(1, min(20, int(float(data.get("quantity")))))
                cuts.append((pattern_io.fabric_name(data.get("material") or data.get("fabric") or "self"), n, mate(n)))
        if fold and not cuts:
            cuts = [("self", 1, "fold")]
        if cuts:
            D.cuts[scope] = list(OrderedDict(((f, (f, n, h)) for f, n, h in cuts)).values())

    def outline(self, nodes, closed, allowance):
        """(start, segments, the allowance of each, places of notches) of a row of points and curves."""
        items = []
        for n in nodes:
            o = self.obj(n.get("idObject"))
            if isinstance(o, Curve):
                items.append((n, o.turned() if _yes(n.get("reverse") or "0") else o))
            else:
                items.append((n, o))
        N = len(items)

        def beside(i, step):
            j = i + step
            if not closed and not 0 <= j < N:
                return None
            return items[j % N][1]

        def trimmed(i):
            """A curve of the outline from the point before it to the point after it, where these lie on it."""
            c = items[i][1]
            a, b = beside(i, -1), beside(i, 1)
            if isinstance(b, np.ndarray):
                d, j, t = c.near(b, last=True)
                if d <= ON and dist(b, c.end) > 1e-3:
                    A, _B = c.cut(j, t)
                    if A:
                        c = Curve(A, c.kind)
            if isinstance(a, np.ndarray):
                d, j, t = c.near(a)
                if d <= ON and dist(a, c.start) > 1e-3:
                    _A, B = c.cut(j, t)
                    if B:
                        c = Curve(B, c.kind)
            return c
        segs, sa, cuts, cur, start = [], [], [], None, None
        after = None                                                  # the allowance the last point gives the edge that follows

        def wide(before):
            if not allowance:
                return 0.0
            q = [v for v in (after, before) if v is not None]
            if len(q) == 2 and abs(q[0] - q[1]) > 0.05:
                self.tapers = True
            return max(q + [self.width] * (len(q) < 2))
        self.tapers = False

        def own(n, attr):
            t = n.get(attr)
            if t is None or not str(t).strip():
                return None
            v = formula(t, self.value) * self.k
            return v if v >= 0 else None

        def line(p, w):
            nonlocal cur
            if cur is not None and dist(cur, p) > 0.05:
                segs.append(("L", p))
                sa.append(w)
            cur = p if cur is None or dist(cur, p) > 0.05 else cur
        first_before = None
        for i, (n, o) in enumerate(items):
            if isinstance(o, Curve):
                c = trimmed(i)
                nxt = items[(i + 1) % N] if closed or i + 1 < N else None
                w = wide(own(nxt[0], "before") if nxt and isinstance(nxt[1], np.ndarray) else None)
                if cur is None:
                    cur = start = c.start
                line(c.start, w)
                for q in c.cubics:
                    if max(dist(q[0], z) for z in q[1:]) > 1e-3:
                        segs.append(("C", q[1], q[2], q[3]))
                        sa.append(w)
                cur = c.end
                after = None if not nxt or not isinstance(nxt[1], np.ndarray) else after
            else:
                before = own(n, "before")
                if start is None:
                    cur, start, first_before = o, o, before
                else:
                    line(o, wide(before))
                after = own(n, "after")
                if _yes(n.get("notch") or n.get("passmark") or "0"):
                    cuts.append(o)
        if closed and dist(cur, start) > 0.05:
            w = wide(first_before)
            segs.append(("L", start))
            sa.append(w)
        if closed and len(segs) < 2:
            raise Failed("its outline has no size")
        return start, segs, sa, cuts


def untangled(start, segs, sa):
    """An outline that comes back to a point it has passed is several loops. The largest is the piece; those inside it are
    marks (darts, mostly), and a line there and back is nothing. -> start, segs, sa, [(start, segs)] inside, how many of no size"""
    from drafting import signed_area
    P = [start] + [s[-1] for s in segs]
    todo, loops = [0], []                                             # points passed, by number
    use = {}                                                          # point -> the segment that leads to it, on the way so far
    for i in range(1, len(P)):
        back = next((j for j in reversed(todo) if dist(P[j], P[i]) < 0.02), None)
        use[i] = i - 1
        if back is None or (back == 0 and i == len(P) - 1):
            todo.append(i)
            continue
        at = todo.index(back)
        loops.append((P[back], [use[j] for j in todo[at + 1:]] + [i - 1]))
        todo = todo[:at + 1]
    if not loops:
        return start, segs, sa, [], 0
    loops.append((P[0], [use[j] for j in todo[1:]]))
    shape = []
    for a, ids in loops:
        q, cur = [a], a
        for g in pattern_io._flat(a, [segs[j] for j in ids], 0.05):
            q += list(g)
        shape.append((abs(signed_area(np.array(q))) if len(ids) > 1 else 0.0, a, ids, q))
    real = sorted((s for s in shape if s[0] > 1.0), key=lambda s: -s[0])
    if not real:
        return start, segs, sa, [], 0
    _area, a, ids, q = real[0]
    inside = [s for s in real[1:] if pattern_io._within(q, pattern_io._dense(np.array(s[3]), 4.0)) > 0.98]
    if len(inside) < len(real) - 1:                                   # two parts that only touch: not one piece; left as it is, to be refused
        return start, segs, sa, [], 0
    return a, [segs[j] for j in ids], [sa[j] for j in ids], [(s[1], [segs[j] for j in s[2]]) for s in inside], len(shape) - len(real)


def _turn(deg):
    """A turn against the clock, as seen, with y down."""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, s], [-s, c]])


# ------------------------------------------------------------------ what the rest of the app calls

def values_of(source, at=None):
    """({Seamly's name: mm}, words) of a measurement file, or of a person of this app (a dict)."""
    if isinstance(source, dict):
        return measures.seamly_values(source), "the measurements of " + (source.get("_size") or "this person")
    M = measures.read(source, at=at)
    if M.kind.startswith("a Seamly"):
        out = dict(M.values)
        for n, v in M.at.items():
            out.setdefault(n, v)
    else:                                                             # any other list, by this app's names for them
        out = measures.seamly_values(measures.person(M)[0])
    return out, os.path.basename(source) + (" (%s)" % ", ".join("%s %g cm" % (k, v / 10) for k, v in M.at.items()) if M.at else "")


def read(path, source=None, at=None, more=None):
    """A pattern drafted: source: a measurement file or a person (default: the file it names, when that is beside it);
    at: {"size": mm, "height": mm} in a table of sizes; more: {name: mm} typed by hand. -> pattern_io.Drawing"""
    if os.path.getsize(path) > pattern_io.MAX_BYTES:
        raise FormatError("the file is larger than %d MB" % (pattern_io.MAX_BYTES // 1024 // 1024))
    P = Pattern(path)
    source = source if source is not None else P.beside()
    try:
        vals, words = values_of(source, at) if source is not None and P.needs else ({}, "")
    except (MeasureError, OSError) as ex:
        raise FormatError("the measurements could not be read: %s" % ex)
    vals.update(more or {})
    try:
        D = P.draw(vals, words or ("what was typed" if more else ""))
    except NeedsMeasures as ex:
        ex.pattern, ex.source, ex.words = P, source, words
        raise
    D.pattern, D.source = P, source
    return D


def main(argv=None):
    ap = argparse.ArgumentParser(description="Seamly2D and Valentina patterns, drafted from measurements")
    ap.add_argument("file", nargs="?")
    ap.add_argument("--measures", help="a measurement file (.smis .vit .smms .vst .csv .json) or a person of this app")
    ap.add_argument("--size", type=float, help="in a table of sizes: the size, cm")
    ap.add_argument("--height", type=float, help="and the height, cm")
    ap.add_argument("--json", help="write the pieces here")
    ap.add_argument("--picture", help="write a picture of the pieces here")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        import seamly_selftest
        return seamly_selftest.run()
    if not a.file:
        ap.error("which file?")
    try:
        src = a.measures
        if src and os.path.basename(os.path.dirname(os.path.abspath(src))) == "people":
            import people
            src = people.read(src)
        D = read(a.file, src, {k: v * 10 for k, v in (("size", a.size), ("height", a.height)) if v})
        R = pattern_io.build(D)
    except (FormatError, OSError) as ex:
        print("%s" % ex)
        return 1
    print("\n".join(R.words()))
    if a.json:
        import json
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(R.pieces, f)
    return 0


if __name__ == "__main__":
    sys.modules.setdefault("seamly", sys.modules["__main__"])
    sys.exit(main())
