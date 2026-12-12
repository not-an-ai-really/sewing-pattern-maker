#!/usr/bin/env python3
"""
aama.py - the pattern pieces as an apparel pattern DXF: the AAMA / ASTM D6673 layout that
pattern CAD and 3D garment programs import (IMPROVEMENTS_3D.md, 3D-1). 1 unit = 1 mm.

    python tools\\export.py --only skirt --format aama      -> <garment>_aama.dxf
    python tools\\aama.py --selftest

One BLOCK per piece, inserted where the piece is nested (as export.py's DXF), on numbered
layers:
    1   the cut line (closed POLYLINE) and the piece's text: Piece Name:, Size:, Quantity:,
        Material: (and Annotation: for each further fabric the piece is cut from)
    2   turn points: a POINT at every corner of the cut line
    3   curve points: a POINT at every other vertex of the cut line
    4   notches: a POINT on the cut line at each notch (two for a double notch)
    6   mirror line: a LINE along a fold edge (the piece is cut on the fold)
    7   grain line: a LINE
    8   internal lines: placement, pocket, dart, fold, adjust ... lines, and buttonholes
    13  drill holes: a POINT at each button
    14  sew line: the stitching line (closed POLYLINE)
    15  annotation text: notch letters and the words drawn on the piece
The style's text (Style Name:, Creation Date:, Author:, Sample Size:, Grading Rule Table:,
Units:) is on layer 1 in the ENTITIES section. Every piece is made for one person, so the
person's name is the size and there are no grade rules.

Written from public descriptions of the format's layer table (docs/3d_sources.md), not from
any program's files or code. The quality-validation layers (84-87) of the 2010 revision are
not written, and the file is DXF R12 (AutoCAD 12 ASCII) like export.py's.
"""
import datetime
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import numpy as np

from drafting import unit, signed_area
from export import _Dxf

BOUNDARY, TURN, CURVE, NOTCH, MIRROR, GRAIN, INTERNAL, DRILL, SEW, ANNOTATION = (
    "1", "2", "3", "4", "6", "7", "8", "13", "14", "15")
LAYERS = [(BOUNDARY, 7), (TURN, 3), (CURVE, 4), (NOTCH, 1), (MIRROR, 5), (GRAIN, 3), (INTERNAL, 6),
          (DRILL, 2), (SEW, 8), (ANNOTATION, 7)]
TURN_DEG = 20.0          # a cut-line vertex that turns more than this is a corner (turn point)


def _nearest_on(poly, p):
    """The point of the closed polyline poly nearest to p."""
    a = np.asarray(poly, float)
    b = np.roll(a, -1, axis=0)
    ab = b - a
    t = np.clip(np.einsum("ij,ij->i", p - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-12), 0, 1)
    q = a + ab * t[:, None]
    return q[int(np.argmin(np.hypot(*(q - p).T)))]


def turn_points(poly):
    """Indices of the corners of a closed polyline: where it turns more than TURN_DEG."""
    a = np.asarray(poly, float)
    out = []
    for i in range(len(a)):
        u, v = a[i] - a[i - 1], a[(i + 1) % len(a)] - a[i]
        nu, nv = np.hypot(*u), np.hypot(*v)
        if nu < 1e-9 or nv < 1e-9:
            continue
        c = np.clip(np.dot(u, v) / (nu * nv), -1, 1)
        if math.degrees(math.acos(c)) > TURN_DEG:
            out.append(i)
    return out


def notch_points(pc):
    """[(point on the cut line, letter)] for every notch of a piece; a double notch gives two
    points 8 mm apart, as export.py draws it."""
    seam = np.array(pc.seam, float)
    sgn = 1.0 if signed_area(pc.seam) > 0 else -1.0
    out = []
    for npnt, letter, double in pc.notches:
        npnt = np.asarray(npnt, float)
        i = int(np.argmin(np.hypot(*(seam - npnt).T)))
        u = unit(seam[(i + 1) % len(seam)] - seam[i - 1])
        nrm = sgn * np.array([u[1], -u[0]])
        sa = max(pc.sa[i], pc.sa[i - 1])
        for dk in ((-4.0, 4.0) if double else (0.0,)):
            out.append((_nearest_on(pc.cutline, npnt + u * dk + nrm * sa), letter))
    return out


def piece_text(pc, size):
    """The piece's text lines (layer 1): name, size, quantity and material of the main fabric,
    one Annotation: per further fabric."""
    cuts = list(pc.cuts or [])
    lines = ["Piece Name: %s %s" % (pc.id, pc.name), "Size: %s" % size]
    if cuts:
        fab, n, how = cuts[0]
        lines += ["Quantity: %d" % n, "Material: %s" % fab]
        lines += ["Annotation: also cut %d in %s (%s)" % (n_, f_, h_) for f_, n_, h_ in cuts[1:]]
    if pc.fold:
        lines.append("Annotation: cut on the fold (layer 6 is the fold)")
    return lines


def _ascii(s):
    return "".join(ch if 32 <= ord(ch) < 127 else "-" for ch in str(s))


def piece_entities(D, pc, size):
    """One piece's entities, in its own coordinates (y up, as DXF)."""
    import export
    k = export.piece_marks(pc)
    cut = k["cut"]
    D.poly(cut, BOUNDARY, True)
    corners = set(turn_points(cut))
    for i, p in enumerate(cut):
        D.point(p, TURN if i in corners else CURVE)
    for p, letter in notch_points(pc):
        D.point(p, NOTCH)
    for a, b in pc.fold:
        D.line(np.asarray(a, float), np.asarray(b, float), MIRROR)
    if k["grain"] is not None:
        a, b, _heads = k["grain"]
        D.line(a, b, GRAIN)
    for pts, st in k["lines"]:
        if len(pts) > 1:
            D.poly(pts, INTERNAL, False)
    for a, b in k["holes"]:
        D.line(np.asarray(a, float), np.asarray(b, float), INTERNAL)
    for c, r in k["buttons"]:
        D.point(np.asarray(c, float), DRILL)
    D.poly(k["seam"], SEW, True)
    # the piece's text on layer 1, in a column at its label point
    bx0, bx1, by0, by1 = pc.bbox
    lab = np.asarray(pc.label_at if pc.label_at is not None else np.mean(cut, axis=0), float)
    h = max(3.0, min(8.0, 0.04 * min(bx1 - bx0, by1 - by0)))
    lines = piece_text(pc, size)
    for j, s in enumerate(lines):
        D.text(lab + [0.0, (j - (len(lines) - 1) / 2) * h * 1.5], _ascii(s), h, 0.0, BOUNDARY)
    for p0, p1, letter, lp in k["notches"]:
        if letter:
            D.text(lp, letter, 5.0, 0.0, ANNOTATION)
    for p, txt, sz, rot in pc.texts:
        D.text(np.asarray(p, float), _ascii(txt), max(2.5, sz * 0.4), rot, ANNOTATION)


def write(G, path, size=None, width=None):
    """Write garment G as an AAMA / ASTM pattern DXF. size: the size name on every piece
    (default: the person the garment was drafted for). Returns [(piece, dx, dy)]."""
    import export
    D = Writer()
    placed, sw, sh = export.nest(G.pieces, width or export.SHEET_W)
    size = _ascii(size or getattr(G, "person", None) or "made to measure")
    D.g(0, "SECTION"); D.g(2, "HEADER")
    D.g(9, "$ACADVER"); D.g(1, "AC1009")
    D.g(9, "$EXTMIN"); D.g(10, 0.0); D.g(20, float(-sh)); D.g(30, 0.0)
    D.g(9, "$EXTMAX"); D.g(10, float(sw)); D.g(20, 0.0); D.g(30, 0.0)
    D.g(0, "ENDSEC")
    D.g(0, "SECTION"); D.g(2, "TABLES")
    D.g(0, "TABLE"); D.g(2, "LAYER"); D.g(70, len(LAYERS) + 1)
    for name, col in [("0", 7)] + LAYERS:
        D.g(0, "LAYER"); D.g(2, name); D.g(70, 0); D.g(62, col); D.g(6, "CONTINUOUS")
    D.g(0, "ENDTAB")
    D.g(0, "ENDSEC")
    D.g(0, "SECTION"); D.g(2, "BLOCKS")
    for pc, dx, dy in placed:
        D.g(0, "BLOCK"); D.g(8, "0"); D.g(2, pc.id); D.g(70, 0)
        D.g(10, 0.0); D.g(20, 0.0); D.g(30, 0.0); D.g(3, pc.id)
        piece_entities(D, pc, size)
        D.g(0, "ENDBLK"); D.g(8, "0")
    D.g(0, "ENDSEC")
    D.g(0, "SECTION"); D.g(2, "ENTITIES")
    style = ["Style Name: %s" % G.title, "Creation Date: %s" % datetime.date.today().strftime("%m/%d/%Y"),
             "Author: Sewing Pattern Maker", "Sample Size: %s" % size, "Grading Rule Table: none",
             "Units: METRIC"]
    if getattr(G, "stamp", None):
        style.append("Annotation: %s" % G.stamp)
    for j, s in enumerate(style):
        D.text(np.array([0.0, -12.0 - 8.0 * j]), _ascii(s), 5.0, 0.0, BOUNDARY)
    for pc, dx, dy in placed:
        D.g(0, "INSERT"); D.g(8, "0"); D.g(2, pc.id)
        D.g(10, float(dx)); D.g(20, float(-dy)); D.g(30, 0.0)
    D.g(0, "ENDSEC")
    D.g(0, "EOF")
    with open(path, "w", encoding="ascii", newline="\r\n") as f:
        f.write("\n".join(D.o) + "\n")
    return placed


class Writer(_Dxf):
    def point(self, p, layer):
        self.g(0, "POINT"); self.g(8, layer); self.g(10, float(p[0])); self.g(20, float(-p[1])); self.g(30, 0.0)


# ------------------------------------------------------------------ reading it back (tests)

def read(path):
    """Our AAMA file back: ({block: [entity]}, [insert], [style text]). An entity is a dict
    with "type", "layer" and its points ("pts", y flipped back to the pattern's y down),
    "text" for TEXT, "closed" for POLYLINE."""
    with open(path, encoding="ascii") as f:
        lines = f.read().splitlines()
    pairs = [(int(lines[i]), lines[i + 1].strip()) for i in range(0, len(lines) - 1, 2)]
    blocks, inserts, style = {}, [], []
    section, block, ent, poly = None, None, None, None

    def close():
        if ent is None:
            return
        if ent["type"] == "TEXT" and block is None and section == "ENTITIES":
            style.append(ent)
        elif ent["type"] == "INSERT":
            inserts.append(ent)
        elif block is not None and ent["type"] in ("POINT", "LINE", "TEXT", "POLYLINE"):
            blocks.setdefault(block, []).append(ent)
    expect_name = False
    for code, val in pairs:
        if code == 0:
            if val == "VERTEX" and poly is not None:
                poly["pts"].append([0.0, 0.0])
                ent = {"type": "VERTEX"}
                continue
            if val == "SEQEND":
                ent = poly
                poly = None
                close()
                ent = None
                continue
            if ent is not None and ent.get("type") != "VERTEX":
                close()
            ent = None
            if val == "SECTION":
                expect_name = True
            elif val == "BLOCK":
                block = "?"
            elif val == "ENDBLK":
                block = None
            elif val in ("POINT", "LINE", "TEXT", "INSERT"):
                ent = {"type": val, "pts": [[0.0, 0.0], [0.0, 0.0]] if val == "LINE" else [[0.0, 0.0]]}
            elif val == "POLYLINE":
                poly = {"type": "POLYLINE", "pts": [], "closed": False}
                ent = poly
            continue
        if expect_name and code == 2:
            section, expect_name = val, False
            continue
        if block == "?" and code == 2:
            block = val
            continue
        if ent is None:
            continue
        if ent["type"] == "VERTEX":
            if code in (10, 20):
                poly["pts"][-1][code // 10 - 1] = float(val) * (1 if code == 10 else -1)
            continue
        if code == 8:
            ent["layer"] = val
        elif ent["type"] == "POLYLINE":
            if code == 70:
                ent["closed"] = bool(int(val) & 1)
        elif code in (10, 20):
            ent["pts"][0][code // 10 - 1] = float(val) * (1 if code == 10 else -1)
        elif code in (11, 21) and ent["type"] == "LINE":
            ent["pts"][1][code // 10 - 1] = float(val) * (1 if code == 11 else -1)
        elif code == 1:
            ent["text"] = val
        elif code == 2 and ent["type"] == "INSERT":
            ent["name"] = val
    return blocks, inserts, style


def _on_poly(poly, p):
    return float(np.hypot(*(_nearest_on(poly, np.asarray(p, float)) - p)))


def selftest(garments=("skirt", "shirt", "sport_coat")):
    import shutil
    import tempfile
    import wardrobe as W
    raw, m = W.load_measurements(os.path.join(PROJECT, "models", "measurements.json"))
    tmp = tempfile.mkdtemp()
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    try:
        for g in garments:
            G = W.build_garment(g, raw, m, name="Test Person")
            path = os.path.join(tmp, g + "_aama.dxf")
            write(G, path)
            blocks, inserts, style = read(path)
            P_ = {pc.id: pc for pc in G.pieces}
            size_err = on_err = grain_err = 0.0
            n_notch = n_want = 0
            qty_bad, mirror_bad, sew_bad = [], [], []
            for pid, ents in blocks.items():
                pc = P_[pid]
                cut = [e for e in ents if e["type"] == "POLYLINE" and e.get("layer") == BOUNDARY]
                sew = [e for e in ents if e["type"] == "POLYLINE" and e.get("layer") == SEW]
                c = np.array(cut[0]["pts"]) if cut else np.zeros((1, 2))
                size_err = max(size_err, float(np.abs(c - np.asarray(pc.cutline, float)).max()) if len(c) == len(
                    pc.cutline) else 1e9)
                if not (len(sew) == 1 and sew[0]["closed"] and len(sew[0]["pts"]) == len(pc.seam)
                        and np.abs(np.array(sew[0]["pts"]) - np.asarray(pc.seam, float)).max() < 1e-3):
                    sew_bad.append(pid)
                pts = [e["pts"][0] for e in ents if e["type"] == "POINT" and e.get("layer") in (TURN, CURVE)]
                on_err = max([on_err] + [float(np.hypot(*(c - p).T).min()) for p in pts])
                if len(pts) != len(c):
                    on_err = 1e9
                notches = [e["pts"][0] for e in ents if e["type"] == "POINT" and e.get("layer") == NOTCH]
                n_notch += len(notches)
                n_want += sum(2 if d else 1 for _, _, d in pc.notches)
                on_err = max([on_err] + [_on_poly(c, p) for p in notches])
                gl = [e for e in ents if e["type"] == "LINE" and e.get("layer") == GRAIN]
                if pc.grain is not None:
                    want = np.hypot(*(np.asarray(pc.grain[1], float) - np.asarray(pc.grain[0], float)))
                    grain_err = max(grain_err, abs(np.hypot(*(np.subtract(*gl[0]["pts"]))) - want) if gl else 1e9)
                texts = [e.get("text", "") for e in ents if e["type"] == "TEXT" and e.get("layer") == BOUNDARY]
                q = [int(t.split(":")[1]) for t in texts if t.startswith("Quantity:")]
                if q != [pc.cuts[0][1]] or "Piece Name: %s %s" % (pc.id, pc.name) not in texts \
                        or "Size: Test Person" not in texts:
                    qty_bad.append(pid)
                mir = [e for e in ents if e["type"] == "LINE" and e.get("layer") == MIRROR]
                if len(mir) != len(pc.fold):
                    mirror_bad.append(pid)
            stext = {e.get("text", "").split(":")[0] for e in style if e.get("layer") == BOUNDARY}
            check(len(blocks) == len(G.pieces) == len(inserts) and size_err < 1e-3 and not sew_bad,
                  "%s: %d pieces, a block each, inserted; the cut line (layer 1) and the sew line (14) true to "
                  "%.4f mm%s" % (G.title, len(blocks), size_err, "; sew line wrong on %s" % sew_bad if sew_bad else ""))
            check(n_notch == n_want and on_err < 0.05 and grain_err < 1e-3,
                  "%s: %d notches (layer 4), turn and curve points (2, 3) on the cut line within %.3f mm, grain lines "
                  "(7) true to %.4f mm" % (G.title, n_notch, on_err, grain_err))
            check(not qty_bad and not mirror_bad and {"Style Name", "Units", "Sample Size"} <= stext,
                  "%s: each piece's name, size and quantity (from its cuts: %d pieces of fabric), a mirror line "
                  "(6) on each fold, the style text%s" % (
                      G.title, sum(pc.cuts[0][1] for pc in G.pieces if pc.cuts),
                      "; wrong on %s %s" % (qty_bad, mirror_bad) if qty_bad or mirror_bad else ""))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        sys.exit(selftest())
    print(__doc__)
