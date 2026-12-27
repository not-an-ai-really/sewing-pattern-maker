#!/usr/bin/env python3
"""
diagrams.py — the measuring pictures on the Measurements page: a figure with an arrow for each field that is shown, numbered as the fields are.
The men's form, the women's and "only what I need" each show other fields, so the app draws them as it goes (IMPROVEMENTS.md, 45).

    im = picture("body_upper", ["chest", "neck"], accent="#005fb8")      # a PIL image with a transparent ground

Figure coordinates: x 0..100, y 0..200 (down). kind: "h" a horizontal line (x0, x1, y), "v" any line ((x0, y0), (x1, y1)).
"""
import functools
import math

from PIL import Image, ImageDraw, ImageFont

GREY = (156, 163, 175)
SHARP = 4                # drawn this much larger, then made smaller: smooth lines


def _half_body():
    return [(50, 23), (54, 24), (55, 30), (69, 33), (73, 40), (76, 62), (77, 80), (78, 98),
            (79, 106), (75, 108), (73, 98), (71, 80), (69, 62), (66, 44), (65, 52), (61, 68),
            (66, 86), (65, 100), (62, 140), (60, 186), (56, 190), (52, 188), (51, 140), (50, 104)]


def body_outline():
    r = _half_body()
    left = [(100 - x, y) for x, y in reversed(r[1:-1])]
    return r + left


DIAGRAMS = {   # (key, kind, geometry, where its number stands)
    "body_upper": [
        ("chest", "h", (33, 67, 52), (85, 53)),
        ("high_bust", "h", (33, 67, 44.5), (85, 43.5)),
        ("neck", "h", (45.5, 54.5, 27), (39, 25)),
        ("shoulder", "h", (31, 69, 33), (23, 31)),
        ("apex_depth", "v", ((54, 25), (57, 52)), (62, 38)),
        ("apex_span", "h", (43, 57, 58), (50, 64)),
        ("bicep", "h", (24.5, 31.5, 55), (17, 56)),
        ("wrist", "h", (72.5, 78.5, 98), (86, 98)),
    ],
    "body_lower": [
        ("waist_body", "h", (38.5, 61.5, 68), (31, 67)),
        ("seat", "h", (33.5, 66.5, 86), (26, 87)),
        ("pant_waist", "h", (37, 63, 76), (29, 77)),
        ("waist_hip", "v", ((68, 68), (68, 86)), (67, 93)),
        ("rise", "v", ((84, 68), (84, 102)), (90, 85)),
        ("thigh", "h", (51, 65, 112), (73, 113)),
        ("crotch_length", "v", ((50, 76), (50, 104)), (44, 97)),
    ],
    "body_lengths": [
        ("height", "v", ((92, 5), (92, 190)), (97, 100)),
        ("nape_waist", "v", ((50, 26), (50, 68)), (55, 45)),
        ("sleeve", "v", ((70, 33), (79, 98)), (82, 62)),
        ("inseam", "v", ((53, 106), (56, 188)), (60, 150)),
        ("skirt_length", "v", ((27, 68), (27, 145)), (22, 110)),
        ("dress_length", "v", ((14, 26), (14, 150)), (8, 90)),
    ],
}


@functools.lru_cache(None)
def _font(px):
    from matplotlib import font_manager as fm
    return ImageFont.truetype(fm.findfont(fm.FontProperties(family="DejaVu Sans", weight="bold")), px)


def picture(name, keys, accent, size=(260, 460)):
    """The figure of DIAGRAMS[name] with the arrows of these fields, numbered 1, 2, 3 in the order of keys."""
    w, h = size[0] * SHARP, size[1] * SHARP
    f = min(w / 100.0, h / 200.0)
    at = lambda p: ((p[0] - 50.0) * f + w / 2, (p[1] - 100.0) * f + h / 2)
    ink = tuple(int(accent[i:i + 2], 16) for i in (1, 3, 5)) + (255,)
    im = Image.new("RGBA", (w, h), GREY + (0,))
    d = ImageDraw.Draw(im)
    x, y = at((50, 14))
    for shape in ("head", "body"):
        if shape == "head":
            d.ellipse([x - 9 * f, y - 9 * f, x + 9 * f, y + 9 * f], fill=GREY + (64,), outline=GREY + (255,), width=int(0.8 * f))
        else:
            pts = [at(p) for p in body_outline()]
            d.polygon(pts, fill=GREY + (64,))
            d.line(pts + pts[:2], fill=GREY + (255,), width=int(0.8 * f), joint="curve")
    items = {k: rest for k, *rest in DIAGRAMS[name]}
    for n, k in enumerate(keys, 1):
        kind, g, spot = items[k]
        a, b = (at(p) for p in (((g[0], g[2]), (g[1], g[2])) if kind == "h" else g))
        L = math.hypot(b[0] - a[0], b[1] - a[1])
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        head = min(3.6 * f, 0.4 * L)
        d.line([(a[0] + ux * head / 2, a[1] + uy * head / 2), (b[0] - ux * head / 2, b[1] - uy * head / 2)], fill=ink, width=int(1.1 * f))
        for p, s in ((a, 1), (b, -1)):
            q = (p[0] + s * ux * head, p[1] + s * uy * head)
            d.polygon([p, (q[0] - uy * head / 2, q[1] + ux * head / 2), (q[0] + uy * head / 2, q[1] - ux * head / 2)], fill=ink)
    for n, k in enumerate(keys, 1):                       # the numbers over every arrow
        x, y = at(items[k][2])
        r = 5.0 * f
        d.ellipse([x - r, y - r, x + r, y + r], fill=ink)
        d.text((x, y), str(n), font=_font(int(6.2 * f)), fill=(255, 255, 255, 255), anchor="mm")
    return im.resize(size, Image.LANCZOS)
