#!/usr/bin/env python3
"""
export.py — the pattern pieces as vector files, 1 unit = 1 mm.

    python tools\\export.py                       # every garment: SVG + DXF
    python tools\\export.py --only shirt --format svg
    python tools\\export.py --selftest

Output, per garment, in out\\wardrobe\\<garment>\\export\\:
    <garment>.svg          every piece nested on one sheet, one Inkscape LAYER per piece
                           (cut line, stitch line, notches + letters, grain, fold, marks, labels)
    <garment>.dxf          the same as DXF R12 (AutoCAD 12 ASCII): each piece is a BLOCK named
                           after its ID, inserted at its place; layers CUT, SEAM, MARK, NOTCH,
                           GRAIN, TEXT. Units mm. Opens in Inkscape, LibreCAD, QCAD, AutoCAD and
                           laser / plotter / cutting-machine software.
    pieces\\<piece>.svg     one piece per file (for a cutting machine, or to edit one piece)
                           Below the pieces a square of 100 mm (layer CHECK) to measure.
    <garment>_cut.svg      (--format cut) for a cutting machine, and <garment>.plt (HPGL) for a plotter:
                           whole pieces, cut and score lines on layers of their own (cutter.py)
    <garment>_aama.dxf     (--format aama) the apparel pattern DXF that pattern CAD and 3D garment
                           programs import: cut and sew lines, notches, grain, folds as mirror
                           lines and each piece's name and quantity on the AAMA / ASTM layers
                           (aama.py)

Use them to edit a piece in Inkscape, send it to a plotter, laser or vinyl cutter, or bring it
into CAD. Everything is drawn from the same geometry as the PNGs and PDFs.
"""
import argparse
import html
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import numpy as np

from drafting import cut_lines, unit, signed_area, MM_PER_IN

PT = 0.3528          # mm per point
SHEET_W = 1500.0     # mm: nesting width of the combined sheet (a wide fabric)
DASH = {             # SVG dash patterns (mm) for the piece's construction-line styles
    "ref": "2 3", "fold": "8 4", "cf": "12 3 2 3", "roll": "12 3 2 3", "place": "5 3",
    "pocket": None, "slit": None, "dart": None, "crease": "14 4", "balance": "16 4 3 4",
}


# ------------------------------------------------------------------ geometry shared by both formats

def piece_marks(pc):
    """Everything on a piece as plain geometry (piece mm, y down):
    dict(cut=[pts], seam=[pts], lines=[(pts, style)], notches=[(p0, p1, letter, letter_xy)],
         grain=(a, b, [arrowhead polylines]) or None, buttons=[(c, r)], holes=[(a, b)],
         texts=[(xy, text, size_mm, rot_deg, bold)])."""
    out = dict(cut=[np.asarray(p, float) for p in pc.cutline], seam=[np.asarray(p, float) for p in pc.seam],
               lines=[([np.asarray(p, float) for p in pts], st) for pts, st in pc.lines],
               notches=[], grain=None, buttons=list(pc.buttons), holes=list(pc.holes), texts=[])
    seam = np.array(pc.seam)
    sgn = 1.0 if signed_area(pc.seam) > 0 else -1.0
    for npnt, letter, double in pc.notches:
        at, _, nrm, _ = pc.tick(npnt)
        out["notches"] += [(p0, p1, letter, at - nrm * 14) for p0, p1 in pc.ticks(npnt, double)]
    if pc.grain is not None:
        a, b = np.asarray(pc.grain[0], float), np.asarray(pc.grain[1], float)
        d = unit(b - a)
        n = np.array([-d[1], d[0]])
        heads = [[a + d * 12 + n * 5, a, a + d * 12 - n * 5], [b - d * 12 + n * 5, b, b - d * 12 - n * 5]]
        out["grain"] = (a, b, heads)
        ang = math.degrees(math.atan2(-d[1], d[0]))
        ang = ang + 180 if (ang > 90 or ang < -90) else ang
        out["texts"].append(((a + b) / 2 + np.array([d[1], -d[0]]) * 8, "GRAIN", 5.0, ang, False))
    for (a, b) in pc.fold:
        a, b = np.asarray(a, float), np.asarray(b, float)
        d = unit(b - a)
        n_in = -sgn * np.array([d[1], -d[0]])
        if np.hypot(*(b - a)) > 60:
            ang = math.degrees(math.atan2(-d[1], d[0]))
            ang = ang + 180 if (ang > 90 or ang < -90) else ang
            out["texts"].append(((a + b) / 2 + n_in * 12, "PLACE ON FOLD", 6.0, ang, True))
    for p, txt, size, rot in pc.texts:
        out["texts"].append((np.asarray(p, float), txt, size * 0.9 * PT * 1.6, rot, False))
    lab = pc.label_at if pc.label_at is not None else np.mean(seam, axis=0)
    lines = [pc.garment, "%s  %s" % (pc.id, pc.name)] + cut_lines(pc.cuts)
    if getattr(pc, "stamp", None):
        lines.append(pc.stamp)
    bx0, bx1, by0, by1 = pc.bbox
    size = max(3.0, min(9.0, 0.05 * min(bx1 - bx0, by1 - by0)))
    th = math.radians(pc.label_rot)
    down = np.array([math.sin(th), math.cos(th)])          # next line, piece mm (y down)
    y0 = -(len(lines) - 1) / 2 * size * 1.3
    for k, s in enumerate(lines):
        out["texts"].append((np.asarray(lab, float) + down * (y0 + k * size * 1.3), s,
                             size * (0.6 if k == len(lines) - 1 and getattr(pc, "stamp", None) else 1.0),
                             pc.label_rot, k <= 1))
    return out


def nest(pieces, width=SHEET_W):
    """[(piece, dx, dy)], sheet w, h: the pieces nested by translation (paper.shelf_pack)."""
    import paper
    return paper.shelf_pack(pieces, width)


# ------------------------------------------------------------------ SVG

def _d(pts, close=True):
    s = "M " + " L ".join("%.3f %.3f" % (p[0], p[1]) for p in pts)
    return s + (" Z" if close else "")


def svg_piece_group(pc, dx, dy, layer=True):
    k = piece_marks(pc)
    T = lambda pts: [np.asarray(p) + [dx, dy] for p in pts]
    g = ['<g id="%s" %s>' % (html.escape(pc.id), ('inkscape:groupmode="layer" inkscape:label="%s"'
                                                   % html.escape(pc.ref)) if layer else "")]
    g.append('<path class="cut" d="%s" fill="none" stroke="#000" stroke-width="0.6"/>' % _d(T(k["cut"])))
    g.append('<path class="seam" d="%s" fill="none" stroke="#666" stroke-width="0.35" '
             'stroke-dasharray="4 2.5"/>' % _d(T(k["seam"])))
    for pts, st in k["lines"]:
        dash = DASH.get(st)
        g.append('<path class="mark %s" d="%s" fill="none" stroke="#000" stroke-width="%s"%s/>' % (
            st, _d(T(pts), close=False), "0.6" if dash is None else "0.4",
            (' stroke-dasharray="%s"' % dash) if dash else ""))
    for p0, p1, letter, lp in k["notches"]:
        a, b = T([p0, p1])
        g.append('<line class="notch" x1="%.3f" y1="%.3f" x2="%.3f" y2="%.3f" stroke="#000" stroke-width="0.8"/>'
                 % (a[0], a[1], b[0], b[1]))
        if letter:
            q = T([lp])[0]
            g.append('<text class="notch" x="%.3f" y="%.3f" font-size="5" font-family="sans-serif" '
                     'font-weight="bold" text-anchor="middle" dominant-baseline="middle">%s</text>'
                     % (q[0], q[1], html.escape(letter)))
    if k["grain"] is not None:
        a, b, heads = k["grain"]
        a, b = T([a, b])
        g.append('<line class="grain" x1="%.3f" y1="%.3f" x2="%.3f" y2="%.3f" stroke="#000" stroke-width="0.5"/>'
                 % (a[0], a[1], b[0], b[1]))
        for hd in heads:
            g.append('<path class="grain" d="%s" fill="none" stroke="#000" stroke-width="0.5"/>'
                     % _d(T(hd), close=False))
    for c, r in k["buttons"]:
        c = T([c])[0]
        g.append('<circle class="button" cx="%.3f" cy="%.3f" r="%.3f" fill="none" stroke="#000" '
                 'stroke-width="0.5"/>' % (c[0], c[1], r))
    for a, b in k["holes"]:
        a, b = T([a, b])
        g.append('<line class="buttonhole" x1="%.3f" y1="%.3f" x2="%.3f" y2="%.3f" stroke="#000" '
                 'stroke-width="0.8"/>' % (a[0], a[1], b[0], b[1]))
    for p, txt, size, rot, bold in k["texts"]:
        q = T([p])[0]
        g.append('<text x="%.3f" y="%.3f" font-size="%.2f" font-family="sans-serif"%s text-anchor="middle" '
                 'dominant-baseline="middle"%s>%s</text>' % (
                     q[0], q[1], size, ' font-weight="bold"' if bold else "",
                     (' transform="rotate(%.1f %.3f %.3f)"' % (-rot, q[0], q[1])) if rot else "",
                     html.escape(txt)))
    g.append("</g>")
    return "\n".join(g)


def _svg_doc(w, h, body, title):
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<svg xmlns="http://www.w3.org/2000/svg" '
            'xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape" '
            'width="%.3fmm" height="%.3fmm" viewBox="0 0 %.3f %.3f">\n<title>%s</title>\n%s\n</svg>\n'
            % (w, h, w, h, html.escape(title), body))


def svg_square(x, y):
    """A square of 100 mm on a layer of its own: programs disagree about the size of a file, a ruler does not.
    pattern_io.py measures it when the file comes back."""
    return ('<g id="check-100mm" inkscape:groupmode="layer" inkscape:label="CHECK">\n'
            '<rect x="%.3f" y="%.3f" width="100" height="100" fill="none" stroke="#000" stroke-width="0.4"/>\n'
            '<text x="%.3f" y="%.3f" font-size="7" font-family="sans-serif" text-anchor="middle">100 x 100 mm</text>\n</g>'
            % (x, y, x + 50, y + 52))


def write_svg(G, path, width=SHEET_W):
    placed, sw, sh = nest(G.pieces, width)
    M = 10.0
    body = "\n".join([svg_piece_group(pc, dx + M, dy + M) for pc, dx, dy in placed] + [svg_square(M, sh + 2 * M)])
    with open(path, "w", encoding="utf-8") as f:
        f.write(_svg_doc(sw + 2 * M, sh + 3 * M + 100.0, body, "%s — 1:1, mm%s" % (
            G.title, (" — " + G.stamp) if getattr(G, "stamp", None) else "")))
    return placed, M


def write_piece_svg(pc, path):
    bx0, bx1, by0, by1 = pc.bbox
    M = 5.0
    body = svg_piece_group(pc, -bx0 + M, -by0 + M, layer=False)
    with open(path, "w", encoding="utf-8") as f:
        f.write(_svg_doc(bx1 - bx0 + 2 * M, by1 - by0 + 2 * M, body, pc.ref))


# ------------------------------------------------------------------ DXF (R12 ASCII)

LAYERS = [("CUT", 7), ("SEAM", 8), ("MARK", 5), ("NOTCH", 1), ("GRAIN", 3), ("TEXT", 7)]


class _Dxf:
    def __init__(self):
        self.o = []

    def g(self, code, val):
        self.o.append("%3d" % code)
        self.o.append(("%.4f" % val) if isinstance(val, float) else str(val))

    def poly(self, pts, layer, closed):
        self.g(0, "POLYLINE"); self.g(8, layer); self.g(66, 1); self.g(70, 1 if closed else 0)
        self.g(10, 0.0); self.g(20, 0.0); self.g(30, 0.0)
        for p in pts:
            self.g(0, "VERTEX"); self.g(8, layer); self.g(10, float(p[0])); self.g(20, float(-p[1])); self.g(30, 0.0)
        self.g(0, "SEQEND"); self.g(8, layer)

    def line(self, a, b, layer):
        self.g(0, "LINE"); self.g(8, layer)
        self.g(10, float(a[0])); self.g(20, float(-a[1])); self.g(30, 0.0)
        self.g(11, float(b[0])); self.g(21, float(-b[1])); self.g(31, 0.0)

    def circle(self, c, r, layer):
        self.g(0, "CIRCLE"); self.g(8, layer); self.g(10, float(c[0])); self.g(20, float(-c[1])); self.g(30, 0.0)
        self.g(40, float(r))

    def text(self, p, s, h, rot, layer):
        s = "".join(ch if 32 <= ord(ch) < 127 else "-" for ch in s)
        self.g(0, "TEXT"); self.g(8, layer); self.g(10, float(p[0])); self.g(20, float(-p[1])); self.g(30, 0.0)
        self.g(40, float(h)); self.g(1, s); self.g(50, float(rot)); self.g(72, 1); self.g(73, 2)
        self.g(11, float(p[0])); self.g(21, float(-p[1])); self.g(31, 0.0)


def dxf_piece_entities(D, pc):
    k = piece_marks(pc)
    D.poly(k["cut"], "CUT", True)
    D.poly(k["seam"], "SEAM", True)
    for pts, st in k["lines"]:
        D.poly(pts, "MARK", False)
    for p0, p1, letter, lp in k["notches"]:
        D.line(p0, p1, "NOTCH")
        if letter:
            D.text(lp, letter, 5.0, 0.0, "NOTCH")
    if k["grain"] is not None:
        a, b, heads = k["grain"]
        D.line(a, b, "GRAIN")
        for hd in heads:
            D.poly(hd, "GRAIN", False)
    for c, r in k["buttons"]:
        D.circle(c, r, "MARK")
    for a, b in k["holes"]:
        D.line(a, b, "MARK")
    for p, txt, size, rot, bold in k["texts"]:
        D.text(p, txt, size * 0.75, rot, "TEXT")


def write_dxf(G, path, width=SHEET_W):
    placed, sw, sh = nest(G.pieces, width)
    D = _Dxf()
    D.g(0, "SECTION"); D.g(2, "HEADER")
    D.g(9, "$ACADVER"); D.g(1, "AC1009")
    D.g(9, "$EXTMIN"); D.g(10, 0.0); D.g(20, float(-sh)); D.g(30, 0.0)
    D.g(9, "$EXTMAX"); D.g(10, float(sw)); D.g(20, 0.0); D.g(30, 0.0)
    D.g(0, "ENDSEC")
    D.g(0, "SECTION"); D.g(2, "TABLES")
    D.g(0, "TABLE"); D.g(2, "LAYER"); D.g(70, len(LAYERS))
    for name, col in LAYERS:
        D.g(0, "LAYER"); D.g(2, name); D.g(70, 0); D.g(62, col); D.g(6, "CONTINUOUS")
    D.g(0, "ENDTAB")
    D.g(0, "ENDSEC")
    D.g(0, "SECTION"); D.g(2, "BLOCKS")
    for pc, dx, dy in placed:
        D.g(0, "BLOCK"); D.g(8, "0"); D.g(2, pc.id); D.g(70, 0)
        D.g(10, 0.0); D.g(20, 0.0); D.g(30, 0.0); D.g(3, pc.id)
        dxf_piece_entities(D, pc)
        D.g(0, "ENDBLK"); D.g(8, "0")
    D.g(0, "ENDSEC")
    D.g(0, "SECTION"); D.g(2, "ENTITIES")
    for pc, dx, dy in placed:
        D.g(0, "INSERT"); D.g(8, "0"); D.g(2, pc.id)
        D.g(10, float(dx)); D.g(20, float(-dy)); D.g(30, 0.0)
    D.g(0, "ENDSEC")
    D.g(0, "EOF")
    with open(path, "w", encoding="ascii", newline="\r\n") as f:
        f.write("\n".join(D.o) + "\n")
    return placed


def export_garment(G, outdir, formats=("svg", "dxf")):
    os.makedirs(os.path.join(outdir, "pieces"), exist_ok=True)
    # a design can remove pieces: do not leave their old SVGs beside the new ones
    for fn in os.listdir(outdir):
        if fn in (G.key + ".svg", G.key + ".dxf", G.key + ".plt", G.key + "_cut.svg", G.key + "_aama.dxf", G.key + "_garment3d.json"):
            os.remove(os.path.join(outdir, fn))
    pdir = os.path.join(outdir, "pieces")
    for fn in os.listdir(pdir):
        if fn.endswith(".svg"):
            os.remove(os.path.join(pdir, fn))
    files = []
    if "svg" in formats:
        p = os.path.join(outdir, G.key + ".svg")
        write_svg(G, p)
        files.append(p)
        for pc in G.pieces:
            write_piece_svg(pc, os.path.join(outdir, "pieces", pc.slug + ".svg"))
    if "dxf" in formats:
        p = os.path.join(outdir, G.key + ".dxf")
        write_dxf(G, p)
        files.append(p)
    if "cut" in formats:
        import cutter
        files += cutter.write(G, outdir)
    if "aama" in formats:
        import aama
        p = os.path.join(outdir, G.key + "_aama.dxf")
        aama.write(G, p)
        files.append(p)
    if "g3d" in formats:
        import g3d
        files.append(g3d.write(G, os.path.join(outdir, G.key + "_garment3d.json")))
    return files


# ------------------------------------------------------------------ self-test: read both back

def _read_dxf(path):
    """Tiny DXF R12 reader for our own files: {block: [closed polylines on layer CUT]}, inserts."""
    lines = open(path, encoding="ascii").read().splitlines()
    pairs = [(int(lines[i]), lines[i + 1].strip()) for i in range(0, len(lines) - 1, 2)]
    blocks, inserts, cur, poly, layer, in_vertex, ins = {}, [], None, None, None, False, None
    vx = None
    for code, val in pairs:
        if code == 0:
            if in_vertex and vx is not None and poly is not None:
                poly.append(vx)
            in_vertex, vx = False, None
            if ins is not None:
                inserts.append(ins)
                ins = None
            if val == "BLOCK":
                cur = "?"
            elif val == "POLYLINE":
                poly = []
            elif val == "VERTEX":
                in_vertex, vx = True, [0.0, 0.0]
            elif val == "SEQEND":
                if poly is not None and layer == "CUT" and cur:
                    blocks.setdefault(cur, []).append(np.array(poly))
                poly = None
            elif val == "INSERT":
                ins = {"x": 0.0, "y": 0.0}
            elif val == "ENDBLK":
                cur = None
        elif code == 2 and cur == "?":
            cur = val
        elif code == 2 and ins is not None:
            ins["name"] = val
        elif code == 8 and poly is not None and not in_vertex:
            layer = val
        elif code == 10 and in_vertex:
            vx[0] = float(val)
        elif code == 20 and in_vertex:
            vx[1] = float(val)
        elif code == 10 and ins is not None:
            ins["x"] = float(val)
        elif code == 20 and ins is not None:
            ins["y"] = float(val)
    return blocks, inserts


def selftest():
    import xml.etree.ElementTree as ET
    import wardrobe as W
    raw, m = W.load_measurements(os.path.join(PROJECT, "models", "measurements.json"))
    G = W.build_garment("shirt", raw, m)
    out = os.path.join(PROJECT, "out", "selftest_export")
    os.makedirs(os.path.join(out, "pieces"), exist_ok=True)
    stale = os.path.join(out, "pieces", "stale.svg")
    with open(stale, "w", encoding="utf-8") as f:
        f.write("stale")
    files = export_garment(G, out)
    ok = not os.path.exists(stale)
    print("  [%s] a piece removed from the design does not leave its old SVG behind" % (
        "PASS" if ok else "FAIL"))
    # SVG: the document is mm (width "...mm" = viewBox units), every piece's cut path has the
    # piece's own size, and the pieces don't overlap
    root = ET.parse(files[0]).getroot()
    ns = {"s": "http://www.w3.org/2000/svg"}
    vb = [float(v) for v in root.get("viewBox").split()]
    ok1 = abs(float(root.get("width")[:-2]) - vb[2]) < 1e-6 and abs(float(root.get("height")[:-2]) - vb[3]) < 1e-6
    worst = 0.0
    boxes = {}
    sq = root.find("s:g[@id='check-100mm']/s:rect", ns)
    okq = sq is not None and sq.get("width") == sq.get("height") == "100" and float(sq.get("y")) + 100 < vb[3]
    print("  [%s] a square of 100 mm below the pieces, to measure" % ("PASS" if okq else "FAIL"))
    ok = ok and okq
    for g in root.findall("s:g", ns):
        if g.get("id") == "check-100mm":
            continue
        d = g.find("s:path[@class='cut']", ns).get("d")
        pts = np.array([[float(a) for a in seg.strip().split()] for seg in d[1:-1].replace("M", "").split("L")])
        pc = next(p for p in G.pieces if p.id == g.get("id"))
        bx0, bx1, by0, by1 = pc.bbox
        worst = max(worst, abs(np.ptp(pts[:, 0]) - (bx1 - bx0)), abs(np.ptp(pts[:, 1]) - (by1 - by0)))
        boxes[pc.id] = (pts[:, 0].min(), pts[:, 0].max(), pts[:, 1].min(), pts[:, 1].max())
    ok2 = len(boxes) == len(G.pieces) and worst < 0.01
    print("  [%s] SVG %s: mm document (viewBox = mm size), %d piece layers, cut lines true to %.4f mm" % (
        "PASS" if ok1 and ok2 else "FAIL", os.path.basename(files[0]), len(boxes), worst))
    # DXF: every piece is a block whose CUT polyline has the piece's size; inserts at the nesting
    blocks, inserts = _read_dxf(files[1])
    worst_d = 0.0
    for pc in G.pieces:
        poly = blocks[pc.id][0]
        bx0, bx1, by0, by1 = pc.bbox
        worst_d = max(worst_d, abs(np.ptp(poly[:, 0]) - (bx1 - bx0)), abs(np.ptp(poly[:, 1]) - (by1 - by0)))
    ok3 = len(blocks) == len(G.pieces) and len(inserts) == len(G.pieces) and worst_d < 0.01
    # the same nesting in both: SVG layer box = DXF insert + block box (y flipped), minus the SVG margin
    agree = 0.0
    for ins in inserts:
        poly = blocks[ins["name"]][0]
        sb = boxes[ins["name"]]
        agree = max(agree, abs((poly[:, 0].min() + ins["x"] + 10.0) - sb[0]),
                    abs((-(poly[:, 1].max() + ins["y"]) + 10.0) - sb[2]))
    ok4 = agree < 0.01
    print("  [%s] DXF %s: R12, %d blocks + inserts, cut lines true to %.4f mm, same layout as the SVG (%.4f mm)"
          % ("PASS" if ok3 and ok4 else "FAIL", os.path.basename(files[1]), len(blocks), worst_d, agree))
    ok = ok and ok1 and ok2 and ok3 and ok4
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main(argv=None):
    from garments import BUILDERS
    import wardrobe as W
    import fit
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="+", choices=list(BUILDERS), help="garments (default all)")
    ap.add_argument("--format", nargs="+", choices=["svg", "dxf", "cut", "aama", "g3d"], default=["svg", "dxf"],
                    help="cut: SVG for a cutting machine and HPGL for a plotter (cutter.py); aama: the apparel pattern DXF for pattern CAD and 3D programs (aama.py); g3d: the sewn garment "
                         "as an open JSON file, with the measurements in it (g3d.py, docs/garment3d_format.md)")
    ap.add_argument("--measurements", default=W.default_measurements())
    ap.add_argument("--out", default=W.default_out())
    ap.add_argument("--fit", choices=fit.FIT_ORDER)
    ap.add_argument("--name")
    ap.add_argument("--force", action="store_true",
                    help="export even when a check fails; every piece is stamped with the failure")
    ap.add_argument("--shrink", help="main fabric not washed before cutting: %% along the grain, or along x "
                                     "across ('4' or '4x1'); the pieces are exported that much larger")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    try:
        shrink = W.parse_shrink(args.shrink)
    except ValueError as ex:
        raise SystemExit(str(ex))
    try:
        raw, m = W.load_measurements(args.measurements)
    except (OSError, ValueError) as ex:
        raise SystemExit("Cannot read %s: %s" % (args.measurements, ex))
    print("Measurements: %s" % args.measurements)
    names = args.only or list(BUILDERS)
    try:
        import needs
        issues = fit.validate_measurements(raw, "mm", women=W.has_womens(names) or None,
                                           force=args.force, path=args.measurements, needed=needs.needed(raw, names))
    except fit.MeasurementError as ex:
        for line in fit.report(ex.issues):
            print("  [MEASUREMENTS] " + line)
        print("Fix %s, or add --force to export anyway." % args.measurements)
        print("EXPORT FAIL")
        return 2
    for line in fit.report(issues):
        print("  [MEASUREMENTS] " + line)
    name = args.name or fit.person_name(raw, args.measurements)
    measurement_errors = any(level == "error" for level, _, _ in issues)
    built = []
    for gname in names:
        G = W.build_garment(gname, raw, m, args.fit, name)
        if shrink:
            W.add_shrinkage(G, *shrink)
        bad = W.failed_checks(G)
        if bad and not args.force:
            print("%-24s %d seam check(s) failed: %s" % (
                G.title, len(bad), "; ".join(b[0] for b in bad)))
            print("No SVG/DXF written. Fix the measurements or design, or use --force to stamp the failure.")
            print("EXPORT FAIL")
            return 2
        if bad:
            W.mark_warning(G, "SEAM CHECK FAILED")
        if measurement_errors:
            W.mark_warning(G, "MEASUREMENTS FORCED")
        built.append(G)
    for G in built:
        files = export_garment(G, os.path.join(args.out, *G.folder.split("/"), "export"), args.format)
        print("%-24s %s" % (G.title, "  ".join(files)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
