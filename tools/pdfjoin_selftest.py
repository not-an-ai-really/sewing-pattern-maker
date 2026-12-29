#!/usr/bin/env python3
"""
pdfjoin_selftest.py - print-at-home PDFs cut into pages here, in the ways designers do it, and joined again (pdfjoin.py).

A sheet of this app's own pieces is cut into Letter or A4 pages: with a border, without, with a strip repeated, with blank
margins, rows or columns first, empty pages left out, covers before them, turned pages, layers. How the pages lie is known,
so what propose() says can be checked to the page and the step to a tenth of a mm. The joined sheet is drawn and compared
with the sheet before it was cut.
"""
import io
import os
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import pdfjoin  # noqa: E402
import pdfpattern  # noqa: E402

PT = 72 / 25.4
LETTER, A4 = (215.9, 279.4), (210.0, 297.0)


# ------------------------------------------------------------------ a sheet, and how it is cut

def pieces(key, who="womens_sample", wide=560.0):
    """A garment's pieces laid beside each other: ([(polyline mm, width pt)], (w, h)). Names are drawn as lines, as most designers' files have them."""
    import paper
    import wardrobe
    from matplotlib.textpath import TextPath
    raw, m = wardrobe.load_measurements(os.path.join(HERE, "..", "models", who + ".json"))
    G = wardrobe.build_garment(key, raw, m, name="x")
    placed, w, h = paper.best_pack(G.pieces, wide, paper.Geo("letter", "trim"))
    out = []
    for pc, dx, dy in placed:
        at = np.array([dx, dy])
        cut = np.asarray(pc.cutline, float) + at
        out.append((np.vstack([cut, cut[:1]]), 1.2))
        s = np.asarray(pc.seam, float) + at
        out.append((np.vstack([s, s[:1]]), 0.5))
        a, b = (np.asarray(q, float) + at for q in pc.grain) if getattr(pc, "grain", None) is not None else (None, None)
        if a is not None:
            out.append((np.array([a, b]), 0.5))
        c = cut.mean(axis=0)
        for poly in TextPath((0, 0), pc.name, size=11).to_polygons():
            out.append((np.asarray(poly) * [1, -1] + c, 0.4))
    return out, (w, h)


def _pdf(path, pages, layers=()):
    """A PDF: pages [(w mm, h mm, content bytes, /Rotate)]; a font /F and the layers /L0, /L1 ... are there to use."""
    objs = ["", ""]
    ocg = []
    for name in layers:
        objs.append("<< /Type /OCG /Name (%s) >>" % name)
        ocg.append("%d 0 R" % len(objs))
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")
    res = "<< /Font << /F %d 0 R >> /Properties << %s >> >>" % (len(objs), " ".join("/L%d %s" % q for q in enumerate(ocg)))
    kids = []
    for w, h, content, turn in pages:
        objs.append(b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream")
        objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.4f %.4f] /Rotate %d /Contents %d 0 R /Resources %s >>" % (
            w * PT, h * PT, turn, len(objs), res))
        kids.append("%d 0 R" % len(objs))
    objs[0] = "<< /Type /Catalog /Pages 2 0 R %s >>" % ("/OCProperties << /OCGs [%s] /D << /ON [%s] >> >>" % (" ".join(ocg), " ".join(ocg)) if ocg else "")
    objs[1] = "<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join(kids), len(kids))
    out, offs = bytearray(b"%PDF-1.6\n"), []
    for k, body in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % k + (body if isinstance(body, bytes) else body.encode("latin-1")) + b"\nendobj\n"
    at = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, at)
    with open(path, "wb") as f:
        f.write(bytes(out))


def _draw(lines, ox, oy, h, layers=None):
    """Content (bytes) that draws the lines moved by ox, oy mm on a page h mm high."""
    out = []
    for q, (P, w) in enumerate(lines):
        A = (np.asarray(P) + [ox, oy]) * PT
        A[:, 1] = h * PT - A[:, 1]
        s = "%.2f w %.3f %.3f m " % (w, *A[0]) + " ".join("%.3f %.3f l" % (x, y) for x, y in A[1:]) + " S"
        out.append("/OC /L%d BDC %s EMC" % (layers(q), s) if layers else s)
    return "\n".join(out).encode()


def cut_up(path, sheet, paper=LETTER, margin=(12.7, 12.7), step=None, clip="window", border=True, names=None, by="rows", covers=1, after=0,
           skip=False, glue=False, turn=0, layers=None, layer_names=(), whole=False, severed=False):
    """Cut a sheet into pages. margin: where a page's window begins; step: what each page adds (None: what lies between the
    margins). severed: the lines themselves end at the join (not only clipped), so no shape is on two pages. clip: "window" (nothing beyond the window), "page" (a page shows what it has room for: strips repeat), or mm that
    it goes on beyond the window. -> {(col, row): page}, step"""
    lines, (W, H) = [(np.asarray(P, float), w) for P, w in sheet[0]], sheet[1]
    pw, ph = paper
    mx, my = margin
    sx, sy = step or (pw - 2 * mx, ph - 2 * my)
    cols, rows = int(np.ceil(W / sx)), int(np.ceil(H / sy))
    order = [(c, r) for r in range(rows) for c in range(cols)] if by == "rows" else [(c, r) for c in range(cols) for r in range(rows)]
    text = lambda x, y, size, words: b"BT /F %d Tf %.2f %.2f Td (%s) Tj ET\n" % (size, x * PT, (ph - y) * PT, words.encode())
    pages, cells = [], {}
    for q in range(covers):
        body = b"".join(text(20, 30 + 9 * k, 11, "Instructions %d: cut line %d and sew the side seams with care" % (q + 1, k)) for k in range(22))
        pages.append((pw, ph, body, 0))
    for c, r in order:
        ox, oy = mx - c * sx, my - r * sy
        over = 0.0 if clip == "window" else 1e3 if clip == "page" else float(clip)
        x0, y0, x1, y1 = max(mx - over, 0), max(my - over, 0), min(mx + sx + over, pw), min(my + sy + over, ph)
        here = lines if whole else [ln for ln in lines if (ln[0].max(axis=0) + [ox, oy] > [x0, y0]).all() and (ln[0].min(axis=0) + [ox, oy] < [x1, y1]).all()]
        if skip and not any(_inside(P + [ox, oy], x0, y0, x1, y1) for P, _w in here):
            continue
        idx = {id(ln): k for k, ln in enumerate(lines)}
        lay = (lambda k, h_=here: layers(idx[id(h_[k])])) if layers else None
        if severed:
            here = [(q, w) for P, w in here for q in _sever(P, x0 - ox, y0 - oy, x1 - ox, y1 - oy)]
            lay = None
        body = b"q %.3f %.3f %.3f %.3f re W n\n" % (x0 * PT, (ph - y1) * PT, (x1 - x0) * PT, (y1 - y0) * PT) + _draw(here, ox, oy, ph, lay) + b"\nQ\n"
        if border:
            body += b"0.8 w %.3f %.3f %.3f %.3f re S\n" % (mx * PT, (ph - my - sy) * PT, sx * PT, sy * PT)
        if names:
            body += text(mx + 4, my + 12, 20, names(c, r))
        if glue:
            body += text(pw / 2 - 20, ph - 4, 9, "glue here") + text(8, 8, 7, "My pattern  print at 100 %")
        cells[c, r] = len(pages)
        if turn:                                         # the same page, stored lying down
            body = b"q 0 1 -1 0 %.3f 0 cm\n" % (ph * PT) + body + b"Q\n"
            pages.append((ph, pw, body, 90))
        else:
            pages.append((pw, ph, body, 0))
    for q in range(after):
        pages.append((pw, ph, text(30, 60, 14, "Thank you for sewing with us %d" % q), 0))
    _pdf(path, pages, layer_names)
    c0, r0 = min(c for c, _r in cells), min(r for _c, r in cells)
    empty = [cells[c, r] for c, r in cells if not any(_inside(P + [mx - c * sx, my - r * sy], mx, my, mx + sx, my + sy) for P, _w in lines)]
    return {(c - c0, r - r0): p for (c, r), p in cells.items()}, (sx, sy), empty, list(range(len(pages) - after, len(pages)))


def _sever(P, x0, y0, x1, y1):
    """The parts of a polyline inside a box."""
    out, run = [], []
    P = np.asarray(P, float)
    for a, b in zip(P[:-1], P[1:]):
        t0, t1, d = 0.0, 1.0, b - a
        for q, lo, hi in ((0, x0, x1), (1, y0, y1)):
            if d[q] == 0:
                if not lo <= a[q] <= hi:
                    t0, t1 = 1.0, 0.0
            else:
                u, v = sorted(((lo - a[q]) / d[q], (hi - a[q]) / d[q]))
                t0, t1 = max(t0, u), min(t1, v)
        if t0 >= t1:
            if run:
                out.append(np.array(run))
            run = []
            continue
        if not run or t0 > 0:
            if run:
                out.append(np.array(run))
            run = [a + d * t0]
        run.append(a + d * t1)
        if t1 < 1:
            out.append(np.array(run))
            run = []
    if run:
        out.append(np.array(run))
    return [q for q in out if len(q) > 1]


def _inside(P, x0, y0, x1, y1):
    """Does a polyline go through this box?"""
    A, B = np.asarray(P[:-1]), np.asarray(P[1:])
    t = np.linspace(0, 1, 40)[:, None, None]
    Q = A + (B - A) * t
    return bool(((Q[..., 0] > x0) & (Q[..., 0] < x1) & (Q[..., 1] > y0) & (Q[..., 1] < y1)).any())


A1 = lambda c, r: "%s%d" % (chr(65 + c), r + 1)
A1_rows = lambda c, r: "%d%s" % (c + 1, chr(65 + r))

STYLES = {
    "a border, rows": dict(),
    "a border, columns first, two covers": dict(by="columns", covers=2, names=None),
    "a border, more printed beyond it": dict(clip=6.0, glue=True),
    "no border, cut at the edge of the print": dict(border=False, margin=(10.0, 12.0)),
    "no border, a strip of 15 mm repeated": dict(border=False, margin=(6.35, 6.35), step=(188.2, 251.7), clip="page"),
    "A4, whole pages edge to edge": dict(border=False, paper=A4, margin=(0.0, 0.0), covers=0),
    "A4, a border, names 1A, columns first": dict(paper=A4, margin=(15.0, 20.0), names=A1_rows, by="columns", glue=True),
    "empty pages left out": dict(skip=True, covers=1),
    "empty pages left out, no border, a page after": dict(skip=True, border=False, covers=0, after=1),
    "pages stored lying down": dict(turn=90, names=A1),
    "everything drawn on every page, clipped": dict(whole=True, clip="page", margin=(9.0, 9.0), step=(190.0, 254.0)),
}


def same(cells, truth, empty=(), extra=()):
    """Are the pages in the same places? An empty page may be missing, a page after the pattern may be taken along."""
    if len(cells) < 1:
        return False
    a, b = {p: q for q, p in cells.items()}, {p: q for q, p in truth.items()}
    both = [p for p in b if p in a]
    d = {(a[p][0] - b[p][0], a[p][1] - b[p][1]) for p in both}
    return len(d) == 1 and set(b) - set(a) <= set(empty) and set(a) - set(b) <= set(extra)


def try_style(args):
    """One garment cut in one style: (passed, words). A file whose groups of pages no line holds together may be put together
    wrongly, but then it must say that it is not sure."""
    key, name, severed = args
    p = os.path.join(tempfile.mkdtemp(), "x.pdf")
    truth, step, empty, extra = cut_up(p, pieces(key), severed=severed, **STYLES[name])
    try:
        P = pdfjoin.propose(p)
    except pdfjoin.JoinError as ex:
        return False, "%s, %s: refused: %s" % (key, name, ex)
    off = max(abs(P.step[0] - step[0]), abs(P.step[1] - step[1]))
    right = same(P.cells, truth, empty, extra)
    ok = off < 0.15 and (right or (not P.sure and P.parts > 1 and severed and "left out" in name))
    return ok, "%s, %s%s: %d pages %s, the step %.2f mm off%s" % (
        key, name, ", lines ending at the joins" if severed else "", len(truth), "in their places" if right else "NOT in their places, and it says so" if ok else "NOT IN THEIR PLACES",
        off, "" if P.sure else " (not sure)")


def drawn(kw, tmp, key="skirt"):
    """The joined sheet beside the sheet before it was cut: (share of its lines that are missing, sizes, plan, bytes)."""
    sheet = pieces(key)
    p = os.path.join(tmp, "d%d.pdf" % abs(hash(str(kw))))
    truth, step, _e, _x = cut_up(p, sheet, **kw)
    P = pdfjoin.propose(p)
    data = pdfjoin.write_pdf(P)
    W, H = P.size()
    q, d = next((q, d) for q, v in truth.items() for d, u in P.cells.items() if u == v)
    m = kw.get("margin", (12.7, 12.7))
    full = os.path.join(tmp, "full.pdf")
    _pdf(full, [(W, H, _draw(sheet[0], m[0] + (d[0] - q[0]) * step[0], m[1] + (d[1] - q[1]) * step[1], H), 0)])
    a, mpp = pdfpattern.render(data, 0, 3.0)
    f, _ = pdfpattern.render(full, 0, 3.0)
    h, w = min(a.shape[0], f.shape[0]), min(a.shape[1], f.shape[1])
    A, F = a[:h, :w, 0] > 90, f[:h, :w, 0] > 90
    lost = float((F & ~pdfjoin._grow(A, 1)).sum() / F.sum())
    return lost, abs(a.shape[1] * mpp - W) + abs(a.shape[0] * mpp - H), P, data


def part_sheet(_):
    tmp, out = tempfile.mkdtemp(), []
    for words, kw in (("a border", {}), ("a strip repeated", dict(border=False, margin=(6.35, 6.35), step=(188.2, 251.7), clip="page")),
                      ("pages lying down", dict(turn=90)), ("empty pages left out", dict(skip=True))):
        lost, size, P, data = drawn(kw, tmp)
        out.append((lost < 0.002 and size < 2.0, "the joined sheet drawn beside the sheet before it was cut, %s: %.2f %% of its lines missing" % (words, 100 * lost)))
    # a size on each layer: the joined sheet has them still
    lay = os.path.join(tmp, "layers.pdf")
    sheet = pieces("skirt")
    cut_up(lay, sheet, layers=lambda k: k % 2, layer_names=("Size 10", "Size 12"))
    P = pdfjoin.propose(lay)
    done = os.path.join(tmp, "joined.pdf")
    pdfjoin.write_pdf(P, done)
    before = open(lay, "rb").read()
    ink = [int((pdfjoin.items(P, show=s)[0][0][:, :, 0] > 90).sum()) for s in (None, ["Size 10"], ["Size 12"], [])]
    out.append((pdfpattern.layers(done) == [("Size 10", True), ("Size 12", True)] and len(pdfpattern.page_sizes(done)) == 1 and ink[0] > max(ink[1:3]) and
                min(ink[1:3]) > 1.2 * ink[3] and abs(ink[0] + ink[3] - ink[1] - ink[2]) < 0.05 * ink[0] and open(lay, "rb").read() == before,
                "the joined PDF is one page with the layers of the file, each shown alone; the file itself is not touched"))
    # a sheet longer than a PDF page may be in points
    big = os.path.join(tmp, "big.pdf")
    far = P.changed(cols=12)
    far.step = (500.0, far.step[1])
    pdfjoin.write_pdf(far, big)
    w = pdfpattern.page_sizes(big)[0][0]
    arr, mpp, _b, _l = pdfjoin.items(far)[0]
    out.append((abs(w - far.size()[0]) < 1 and abs(arr.shape[1] * mpp - far.size()[0]) < 5, "a sheet of %.1f m keeps its size (%.1f m in the PDF, %.1f m on the projector)" % (
        far.size()[0] / 1000, w / 1000, arr.shape[1] * mpp / 1000)))
    return out


def part_odd(_):
    from PIL import Image
    import pypdfium2 as pdfium
    tmp, out = tempfile.mkdtemp(), []
    p = os.path.join(tmp, "x.pdf")
    truth, step, empty, extra = cut_up(p, pieces("skirt"))
    # the same pages as scans
    pdf = pdfium.PdfDocument(p)
    pics = [pdf[i].render(scale=200 / 72).to_pil().convert("L").rotate(0.0) for i in range(len(pdf))]
    pdf.close()
    scan = os.path.join(tmp, "scan.pdf")
    pics[0].save(scan, save_all=True, append_images=pics[1:], resolution=200.0)
    P = pdfjoin.propose(scan)
    off = max(abs(P.step[0] - step[0]), abs(P.step[1] - step[1]))
    out.append((same(P.cells, truth, empty, extra) and off < 0.2 and any("scans" in w for w in P.words()), "pages that are pictures: in their places, the step %.2f mm off; it says that they are scans" % off))
    # put right by hand
    P = pdfjoin.propose(p)
    Q = P.changed(cols=4)
    R = Q.changed(cols=3, pages="2-13")
    gap = P.changed(pages="2-4, 0, 5-9")
    out.append((Q.cols == 4 and Q.share() < 0.6 and R.cells == P.cells and R.lines == P.lines and (0, 1) not in gap.cells and gap.cells[1, 1] == 4,
                "by hand: 4 pages in a row (%.0f of %.0f lines go on), and back to 3 (%.0f of %.0f); an empty place" % (*Q.lines, *P.lines)))
    said = []
    for kw in (dict(pages="2-99"), dict(pages="x"), dict(pages="2-5, 3"), dict(cols=0), dict(step=(900, 200)), dict(start=(180, 0)), dict(pages="0")):
        try:
            P.changed(**kw)
            said.append("ACCEPTED %s" % kw)
        except pdfjoin.JoinError as ex:
            said.append(str(ex))
    out.append((not any("ACCEPTED" in s for s in said), "what cannot be is refused in words: %s" % "; ".join(said)))
    # a test square that is not as large as it says
    words = []
    for side, turn in ((100.0, 0), (96.5, 0), (96.5, 90)):
        pages = []
        for q in range(4):
            y0 = 279.4 - 60 - side
            body = b"1 w %.3f %.3f %.3f %.3f re S\nBT /F 10 Tf %.2f %.2f Td (test square 10 x 10 cm) Tj ET\n" % (
                40 * PT, y0 * PT, side * PT, side * PT, 60 * PT, (y0 + 40) * PT) if q == 0 else b"1 w 0 %d m 612 %d l S" % (300, 300)
            pages.append((279.4, 215.9, b"q 0 1 -1 0 %.3f 0 cm\n" % (279.4 * PT) + body + b"\nQ", 90) if turn else (215.9, 279.4, body, 0))
        s = os.path.join(tmp, "s.pdf")
        _pdf(s, pages)
        words.append([w for w in pdfjoin.propose(s).words() if "square" in w])
    out.append((not words[0] and all(len(w) == 1 and "96.5 mm" in w[0] and "3.5 % smaller" in w[0] for w in words[1:]), "a test square of 10 cm that is 96.5 mm is reported: %s" % (words[1] or "NOT")))
    # files that are no such pattern
    bad = {"nothing in it": b"", "no PDF": b"hello" * 50, "cut off": open(p, "rb").read()[:3000]}
    A0 = (841.0, 1189.0)
    line = b"1 w 10 10 m 500 500 l S"
    _pdf(os.path.join(tmp, "one"), [(215.9, 279.4, line, 0)])
    _pdf(os.path.join(tmp, "a0"), [(*A0, line, 0)] * 3)
    _pdf(os.path.join(tmp, "blank"), [(215.9, 279.4, b"", 0)] * 5)
    _pdf(os.path.join(tmp, "many"), [(215.9, 279.4, line, 0)] * 401)
    for q, name in (("one", "one page"), ("a0", "A0 pages"), ("blank", "empty pages"), ("many", "401 pages")):
        bad[name] = open(os.path.join(tmp, q), "rb").read()
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter(clone_from=PdfReader(p))
    w.encrypt("secret", algorithm="RC4-128")
    buf = io.BytesIO()
    w.write(buf)
    bad["a password"] = buf.getvalue()
    said, slow = [], 0.0
    for name, data in bad.items():
        f = os.path.join(tmp, "bad.pdf")
        with open(f, "wb") as fh:
            fh.write(data)
        t0 = time.time()
        try:
            pdfjoin.propose(f)
            said.append("%s: ACCEPTED" % name)
        except pdfjoin.JoinError as ex:
            said.append("%s: %s" % (name, str(ex)[:60]))
        slow = max(slow, time.time() - t0)
    out.append((not any("ACCEPTED" in s for s in said) and slow < 20, "files that cannot be joined are refused (%s)" % "; ".join(said)))
    # pages that have nothing to do with each other: something comes of it, but it does not claim to be right
    rng = np.random.default_rng(5)
    pages = []
    for _ in range(9):
        body = b"\n".join(b"1 w %.1f %.1f m %.1f %.1f l S" % tuple(rng.uniform((0, 0, 0, 0), (612, 792, 612, 792))) for _ in range(12))
        pages.append((215.9, 279.4, body, 0))
    _pdf(os.path.join(tmp, "r.pdf"), pages)
    P = pdfjoin.propose(os.path.join(tmp, "r.pdf"))
    out.append((not P.sure and any(w.startswith("CHECK") for w in P.words()), "nine pages of lines at random: it is not sure (%s)" % P.words()[2]))
    return out


def part_own(args):
    """This app's own print PDFs, whose page names say how they lie."""
    import contextlib
    import paper
    import wardrobe
    key, mode, blanks, size = args
    raw, m = wardrobe.load_measurements(os.path.join(HERE, "..", "models", "mens_sample.json"))
    p = os.path.join(tempfile.mkdtemp(), "own.pdf")
    with contextlib.redirect_stdout(io.StringIO()):
        g = paper.make_pdf(wardrobe.build_garment(key, raw, m, name="x"), p, paper=size, mode=mode, blanks=blanks)["geo"]
    truth = {(ord(n[0]) - 65, int(n[1:]) - 1): i for n, i in paper.page_ids(p).items()}
    P = pdfjoin.propose(p)
    off = max(abs(P.step[0] - g.sx), abs(P.step[1] - g.sy))
    return [(P.cells == truth and off < 0.15, "our own %s on %s, %s: %d pages in their places, the step %.2f mm off" % (key, size, "nothing cut off" if mode == "notrim" else "margins cut off", len(truth), off))]


def run(job):
    t0 = time.time()
    fn, arg = job
    try:
        got = globals()[fn](arg)
        got = [got] if fn == "try_style" else got
    except Exception:                                                # noqa: BLE001 - a failure of this part, not of the others
        import traceback
        got = [(False, "%s %s:\n%s" % (fn, arg, traceback.format_exc()))]
    return got, time.time() - t0


def main():
    jobs = [("part_odd", None), ("part_sheet", None)]
    jobs += [("part_own", a) for a in (("vest", "notrim", True, "letter"), ("vest", "trim", True, "letter"), ("shirt", "notrim", False, "a4"))]
    jobs += [("try_style", ("tee", s, v)) for s in STYLES for v in (False, True)] + [("try_style", ("skirt", s, v)) for s in STYLES for v in (False, True)]
    n = ok = 0
    with ProcessPoolExecutor(max(1, min(12, (os.cpu_count() or 4) // 2))) as ex:
        for got, _t in ex.map(run, jobs):
            for good, words in got:
                n, ok = n + 1, ok + bool(good)
                print("  [%s] %s" % ("PASS" if good else "FAIL", words))
    print("PDF JOIN %s (%d checks)" % ("PASS" if ok == n else "FAIL", n))
    return 0 if ok == n else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
