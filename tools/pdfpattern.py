#!/usr/bin/env python3
"""
pdfpattern.py — a PDF pattern (one bought, not drafted here) on the projector
(IMPROVEMENTS.md, 25).

A PDF page carries its size in points (1/72 in), so it can be drawn at a known number of
pixels per mm and shown by keystone.LiveModel exactly like a drafted piece: warped through
the calibration, in stops with overlap when it is bigger than the light, moved, turned and
mirrored with the keys. Use a pattern's projector or A0 ("copy shop") file: a print-at-home
file's pages overlap by margins that differ from one designer to the next: here they are shown
page by page, and pdfjoin.py joins them.

Layers. Many patterns put each size on its own layer (PDF optional content). layers() lists
them with their default state; items(..., show=[names]) shows only those: the file's default
layer configuration is rewritten in memory (pypdf) before it is drawn (pypdfium2, which
honours it). Both libraries are permissively licensed (BSD / Apache), unlike PyMuPDF (AGPL),
which matters for an .exe passed to friends.

The page is drawn black on white and turned into the projector's white on black (the room
light styles of the viewer recolour it like any frame); thin lines are strengthened so a
0.25 pt line still shows.

    python tools\\pdfpattern.py layers pattern.pdf
    python tools\\pdfpattern.py --selftest
    python tools\\keystone.py live --calib calib.json --w 1920 --h 1080 pattern.pdf --layer "Size 12"
"""
import io
import os
import sys

import numpy as np

MM_PER_PT = 25.4 / 72.0
PX_PER_MM = 5.0              # drawing resolution: 127 dpi, a 0.25 pt line is still a pixel wide
BOOST = 1.6                  # inverted grey * this: faint anti-aliased lines become bright


def _reader(path):
    from pypdf import PdfReader
    return PdfReader(path)


def _ocgs(root):
    """[(name, indirect ref)] of every layer of a PDF catalog, in the file's order."""
    ocp = root.get("/OCProperties")
    if ocp is None:
        return []
    ocp = ocp.get_object()
    out = []
    for ref in ocp.get("/OCGs", []):
        g = ref.get_object()
        out.append((str(g.get("/Name", "layer %d" % (len(out) + 1))), ref))
    return out


def layers(path):
    """[(name, shown by default)] of the PDF's layers; [] for a file without layers."""
    r = _reader(path)
    root = r.trailer["/Root"]
    found = _ocgs(root)
    if not found:
        return []
    d = root["/OCProperties"].get_object().get("/D", {})
    d = d.get_object() if hasattr(d, "get_object") else d
    base_on = str(d.get("/BaseState", "/ON")) != "/OFF"
    on_ids = {x.idnum for x in d.get("/ON", []) if hasattr(x, "idnum")}
    off_ids = {x.idnum for x in d.get("/OFF", []) if hasattr(x, "idnum")}
    out = []
    for name, ref in found:
        i = getattr(ref, "idnum", None)
        out.append((name, (i in on_ids) or (base_on and i not in off_ids)))
    return out


def with_layers(path, show):
    """The PDF (bytes) with only the layers named in `show` switched on in its default
    configuration, which is what a viewer draws; the file on disk is not touched."""
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, NameObject
    w = PdfWriter(clone_from=path)
    root = w._root_object
    found = _ocgs(root)
    if found:
        ocp = root["/OCProperties"].get_object()
        d = ocp.get("/D")
        d = d.get_object() if d is not None else None
        if d is None:
            from pypdf.generic import DictionaryObject
            d = DictionaryObject()
            ocp[NameObject("/D")] = d
        show = set(show)
        d[NameObject("/BaseState")] = NameObject("/ON")
        d[NameObject("/ON")] = ArrayObject([ref for name, ref in found if name in show])
        d[NameObject("/OFF")] = ArrayObject([ref for name, ref in found if name not in show])
        for k in ("/AS", "/Locked"):            # an auto state (print / view) would override /OFF
            if k in d:
                del d[k]
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def _units(src):
    """[how many points one unit of each page is]: 1, but for sheets longer than 5 m, which say so with /UserUnit. pdfium
    takes no notice of it: such a page would be shown too small."""
    try:
        out = []
        for page in _reader(io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src).pages:
            u = float(page.get("/UserUnit", 1.0))
            out.append(u if 0.01 <= u <= 1000 else 1.0)
        return out
    except Exception:                                 # noqa: BLE001 - pdfium reads files that pypdf does not
        return []


def page_sizes(path):
    """[(width, height) mm] of each page."""
    import pypdfium2 as pdfium
    units = _units(path)
    pdf = pdfium.PdfDocument(path)
    try:
        return [tuple(v * MM_PER_PT * (units[i] if i < len(units) else 1.0) for v in pdf[i].get_size()) for i in range(len(pdf))]
    finally:
        pdf.close()


def render(src, i, px_per_mm=PX_PER_MM, invert=True):
    """Page i (0-based) of a PDF (path or bytes) as an RGB array at px_per_mm, white lines on
    black when invert; and the mm per px it was drawn at (the page's own size / pixels)."""
    import pypdfium2 as pdfium
    units = _units(src)
    unit = units[i] if i < len(units) else 1.0
    pdf = pdfium.PdfDocument(src)
    try:
        page = pdf[i]
        w_pt, h_pt = (v * unit for v in page.get_size())
        img = page.render(scale=px_per_mm * MM_PER_PT * unit, fill_color=(255, 255, 255, 255)).to_pil().convert("L")
        page.close()
    finally:
        pdf.close()
    g = np.asarray(img, dtype=np.float32)
    if invert:
        g = np.clip((255.0 - g) * BOOST, 0, 255)
    rgb = np.repeat(g.astype(np.uint8)[:, :, None], 3, axis=2)
    return rgb, (w_pt * MM_PER_PT) / rgb.shape[1]


def parse_pages(text, n):
    """'all', '' or '1-3, 5' -> 0-based page numbers that exist."""
    text = (text or "").strip().lower()
    if text in ("", "all"):
        return list(range(n))
    out = []
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        a, _, b = part.partition("-")
        lo, hi = int(a), int(b or a)
        out += [k - 1 for k in range(min(lo, hi), max(lo, hi) + 1) if 1 <= k <= n]
    return list(dict.fromkeys(out))


def items(path, pages=None, show=None, px_per_mm=PX_PER_MM):
    """keystone.LiveModel items, one per page: (RGB array, mm per px, content box, label).
    pages: 0-based page numbers (None: all); show: the layer names to show (None: as the
    file has them)."""
    src = with_layers(path, show) if show is not None and layers(path) else path
    n = len(page_sizes(path))
    name = os.path.splitext(os.path.basename(path))[0]
    out = []
    for i in (range(n) if pages is None else pages):
        arr, mpp = render(src, i, px_per_mm)
        label = "%s, page %d of %d%s" % (name, i + 1, n, (" (%s)" % ", ".join(show)) if show else "")
        out.append((arr, mpp, (0, 0, arr.shape[1], arr.shape[0]), label))
    return out


# ------------------------------------------------------------------ selftest

def _test_pdf(path, w_mm=400.0, h_mm=300.0):
    """A PDF page w x h mm with two layers, "Size 10" and "Size 12", each a 100 mm square
    (2 pt lines), at different places; and a third square on no layer."""
    pt = lambda mm: mm / MM_PER_PT
    sq = lambda x, y: "%.3f %.3f %.3f %.3f re S" % (pt(x), pt(h_mm - y - 100), pt(100), pt(100))
    content = ("2 w 0 0 0 RG\n/OC /L1 BDC %s EMC\n/OC /L2 BDC %s EMC\n%s\n"
               % (sq(20, 20), sq(200, 120), sq(20, 180))).encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R /OCProperties << /OCGs [5 0 R 6 0 R] "
        b"/D << /Order [5 0 R 6 0 R] /ON [5 0 R 6 0 R] >> >> >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %.3f %.3f] /Contents 4 0 R "
         "/Resources << /Properties << /L1 5 0 R /L2 6 0 R >> >> >>" % (pt(w_mm), pt(h_mm))).encode(),
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /OCG /Name (Size 10) >>",
        b"<< /Type /OCG /Name (Size 12) >>",
    ]
    out, offs = bytearray(b"%PDF-1.6\n"), []
    for k, body in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % k + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    with open(path, "wb") as f:
        f.write(bytes(out))


def _squares(arr, mpp):
    """Side lengths (mm) of the bright squares in an item: the bounding box of each
    connected group of lit columns / rows, found by splitting at empty gaps."""
    lit = arr[:, :, 0] > 128
    out = []
    cols = np.where(lit.any(axis=0))[0]
    if not len(cols):
        return out
    groups = np.split(cols, np.where(np.diff(cols) > 5)[0] + 1)
    for g in groups:
        sub = lit[:, g[0]:g[-1] + 1]
        rows = np.where(sub.any(axis=1))[0]
        for rg in np.split(rows, np.where(np.diff(rows) > 5)[0] + 1):
            out.append(((g[-1] - g[0]) * mpp, (rg[-1] - rg[0]) * mpp))
    return sorted(out)


def selftest():
    import tempfile
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import keystone
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))

    tmp = tempfile.mkdtemp()
    p = os.path.join(tmp, "two sizes.pdf")
    _test_pdf(p)
    check(layers(p) == [("Size 10", True), ("Size 12", True)], "the layers are read: %s" % layers(p))
    w, h = page_sizes(p)[0]
    check(abs(w - 400) < 0.01 and abs(h - 300) < 0.01, "the page is 400 x 300 mm (%.2f x %.2f)" % (w, h))
    shown = {}
    for show in (None, ["Size 10"], ["Size 12"], []):
        it = items(p, show=show)[0]
        shown[str(show)] = _squares(it[0], it[1])
    sides = [s for v in shown.values() for sq in v for s in sq]
    check(len(shown["None"]) == 3 and len(shown["['Size 10']"]) == 2 and len(shown["['Size 12']"]) == 2
          and len(shown["[]"]) == 1 and all(abs(s - 100) < 1.0 for s in sides),
          "each layer shown alone: all three squares, then two (its own and the one on no layer), then "
          "the one on no layer; every square 100 mm within 1 mm (%s)" % {k: len(v) for k, v in shown.items()})
    # through a tilted projector: the item's square lands 100 mm on the floor
    W, H = 1920, 1080
    quad = [(0.0, 0.0), (1500.0, 60.0), (1440.0, 900.0), (40.0, 840.0)]
    arr, mpp, box, label = items(p, show=["Size 10"])[0]
    # just the square on its layer, cropped, so it is shown whole in one stop
    c0, r0 = int(10 / mpp), int(10 / mpp)
    one = arr[r0:int(130 / mpp), c0:int(130 / mpp)]
    model = keystone.LiveModel([(one, mpp, (0, 0, one.shape[1], one.shape[0]), label)], quad, W, H,
                               rulers=False)
    frame = np.asarray(model.render())
    lit = frame[:, :, :3].max(axis=2) > 128
    # where each lit display pixel lands on the floor (the model's own maps), keeping those on
    # the item (the caption sits outside it)
    cx, cy = model.centre()
    X, Y = model.X[lit], model.Y[lit]
    on = (np.abs(X - cx) < 62) & (np.abs(Y - cy) < 62)
    side_x, side_y = (float(np.ptp(X[on])), float(np.ptp(Y[on]))) if on.any() else (0.0, 0.0)
    check(abs(side_x - 100) < 2.5 and abs(side_y - 100) < 2.5,
          "through a tilted projector the square lands %.1f x %.1f mm on the floor" % (side_x, side_y))
    # a page whose unit is two points (sheets longer than 5 m are written so) is twice as large
    from pypdf import PdfWriter
    from pypdf.generic import FloatObject, NameObject
    w_ = PdfWriter(clone_from=p)
    w_.pages[0][NameObject("/UserUnit")] = FloatObject(2.0)
    q = os.path.join(tmp, "large units.pdf")
    w_.write(q)
    it = items(q)[0]
    big = _squares(it[0], it[1])
    check(abs(page_sizes(q)[0][0] - 800) < 0.02 and len(big) == 3 and all(abs(s - 200) < 1.5 for sq in big for s in sq),
          "a page that counts in units of 2 points: %.0f mm wide, its squares %s mm" % (page_sizes(q)[0][0], [round(sq[0]) for sq in big]))
    check(parse_pages("1-3, 5", 4) == [0, 1, 2] and parse_pages("", 2) == [0, 1] and parse_pages("2", 3) == [1],
          "page ranges: '1-3, 5' of 4 pages, '' and '2'")
    print("HEADLESS PASS" if ok else "HEADLESS FAIL")
    return 0 if ok else 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--selftest":
        return selftest()
    if len(argv) == 2 and argv[0] == "layers":
        found = layers(argv[1])
        for name, on in found:
            print("%s %s" % ("[x]" if on else "[ ]", name))
        if not found:
            print("(no layers)")
        for i, (w, h) in enumerate(page_sizes(argv[1])):
            print("page %d: %.0f x %.0f mm" % (i + 1, w, h))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
