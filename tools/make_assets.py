#!/usr/bin/env python3
"""
make_assets.py — images for the app (tools/app.py), written to assets/:

    icon.ico, icon.png          the app icon (title bar, taskbar, the .exe)
    thumbs/<garment>[_dark].png small picture of each garment: its front and back (preview.py)
    body_upper[_dark].png       measuring diagrams, numbered like the fields in the app
    body_lower[_dark].png       (_dark: drawn in the dark theme's accent colour)
    body_lengths[_dark].png

    python tools\\make_assets.py

All images have a transparent background and mid-tone colours, so they read on the app's
light and dark themes alike. build_exe.bat runs this before packaging.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image, ImageDraw

ASSETS = os.path.join(PROJECT, "assets")
THEMES = {"": "#005fb8", "_dark": "#57c8ff"}    # file suffix -> accent (the app's light / dark)
ACCENT = "#005fb8"
FILL = (0.0, 0.37, 0.72, 0.14)
FIG = "#9ca3af"

# ------------------------------------------------------------------ measuring diagrams
# Each section: (file, [(field key, number, kind, geometry)]); numbers match app.SECTIONS.
# Figure coordinates: x 0..100, y 0..200 (down). kind: "h" horizontal line (x0, x1, y),
# "v" any segment ((x0, y0), (x1, y1)).

def _half_body():
    return [(50, 23), (54, 24), (55, 30), (69, 33), (73, 40), (76, 62), (77, 80), (78, 98),
            (79, 106), (75, 108), (73, 98), (71, 80), (69, 62), (66, 44), (65, 52), (61, 68),
            (66, 86), (65, 100), (62, 140), (60, 186), (56, 190), (52, 188), (51, 140), (50, 104)]


def body_outline():
    r = _half_body()
    left = [(100 - x, y) for x, y in reversed(r[1:-1])]
    return r + left


DIAGRAMS = {   # (key, number, kind, geometry, badge position)
    "body_upper": [
        ("chest", 1, "h", (33, 67, 52), (85, 53)),
        ("high_bust", 2, "h", (33, 67, 44.5), (85, 43.5)),
        ("neck", 3, "h", (45.5, 54.5, 27), (39, 25)),
        ("shoulder", 4, "h", (31, 69, 33), (23, 31)),
        ("apex_depth", 5, "v", ((54, 25), (57, 52)), (62, 38)),
        ("apex_span", 6, "h", (43, 57, 58), (50, 64)),
        ("bicep", 7, "h", (24.5, 31.5, 55), (17, 56)),
        ("wrist", 8, "h", (72.5, 78.5, 98), (86, 98)),
    ],
    "body_lower": [
        ("waist_body", 1, "h", (38.5, 61.5, 68), (31, 67)),
        ("seat", 2, "h", (33.5, 66.5, 86), (26, 87)),
        ("pant_waist", 3, "h", (37, 63, 76), (29, 77)),
        ("waist_hip", 4, "v", ((68, 68), (68, 86)), (67, 93)),
        ("rise", 5, "v", ((84, 68), (84, 102)), (90, 85)),
        ("thigh", 6, "h", (51, 65, 112), (73, 113)),
        ("crotch_length", 7, "v", ((50, 76), (50, 104)), (44, 97)),
    ],
    "body_lengths": [
        ("height", 1, "v", ((92, 5), (92, 190)), (97, 100)),
        ("nape_waist", 2, "v", ((50, 26), (50, 68)), (55, 45)),
        ("sleeve", 3, "v", ((70, 33), (79, 98)), (82, 62)),
        ("inseam", 4, "v", ((53, 106), (56, 188)), (60, 150)),
        ("skirt_length", 5, "v", ((27, 68), (27, 145)), (22, 110)),
        ("dress_length", 6, "v", ((14, 26), (14, 150)), (8, 90)),
    ],
}


def _set_accent(hexcol):
    global ACCENT, FILL
    ACCENT = hexcol
    r, g, b = (int(hexcol[i:i + 2], 16) / 255 for i in (1, 3, 5))
    FILL = (r, g, b, 0.16)


def draw_diagram(name, items, path, px=(260, 460)):
    fig = plt.figure(figsize=(px[0] / 100, px[1] / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 100)
    ax.set_ylim(200, 0)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.add_patch(plt.Circle((50, 14), 9, facecolor=(0.61, 0.64, 0.69, 0.25), edgecolor=FIG, lw=1.2))
    ax.add_patch(plt.Polygon(body_outline(), closed=True, facecolor=(0.61, 0.64, 0.69, 0.25),
                             edgecolor=FIG, lw=1.2))
    for key, n, kind, g, (lx, ly) in items:
        p0, p1 = ((g[0], g[2]), (g[1], g[2])) if kind == "h" else g
        ax.annotate("", xy=p1, xytext=p0, arrowprops=dict(arrowstyle="<|-|>,head_width=0.25,head_length=0.5",
                                                         color=ACCENT, lw=1.8, shrinkA=0, shrinkB=0))
        ax.text(lx, ly, str(n), ha="center", va="center", fontsize=10, fontweight="bold", color="white",
                bbox=dict(boxstyle="circle,pad=0.25", facecolor=ACCENT, edgecolor="none"))
    fig.savefig(path, transparent=True)
    plt.close(fig)


# ------------------------------------------------------------------ garment thumbnails

def thumb_fills():
    r, g, b, a = FILL
    return {"body": (r, g, b, a), "sleeve": (r, g, b, a * 0.6), "collar": (r, g, b, a * 1.8)}


def draw_thumb(G, path, px=(240, 150)):
    """The finished garment, front and back (preview.py), as the app's cards show a person's
    own design, so the stock pictures and the designs look alike."""
    import preview
    preview.sketch_png(G, path, px=px, titles=False, ink=ACCENT, fills=thumb_fills(), bg=None, lw=1.1)


def draw_pieces_thumb(G, path, px=(240, 150)):
    """The garment's biggest pieces (cut lines) side by side, scaled to fit."""
    pcs = sorted(G.pieces, key=lambda pc: -(pc.bbox[1] - pc.bbox[0]) * (pc.bbox[3] - pc.bbox[2]))[:4]
    fig = plt.figure(figsize=(px[0] / 100, px[1] / 100), dpi=100)
    ax = fig.add_axes([0.04, 0.06, 0.92, 0.88])
    x = 0.0
    for pc in pcs:
        cut = np.array(pc.cutline)
        cut = cut - [cut[:, 0].min(), cut[:, 1].min()]
        ax.add_patch(plt.Polygon(cut + [x, 0], closed=True, facecolor=FILL, edgecolor=ACCENT, lw=1.3))
        seam = np.array(pc.seam) - np.array(pc.cutline).min(axis=0) + [x, 0]
        ax.plot(*np.vstack([seam, seam[:1]]).T, color=ACCENT, lw=0.5, ls=(0, (3, 2)), alpha=0.7)
        x += cut[:, 0].max() + 60
    ax.set_xlim(-20, x - 40)
    ax.set_ylim(max(np.ptp(np.array(pc.cutline)[:, 1]) for pc in pcs) + 20, -20)
    ax.set_aspect("equal")
    ax.axis("off")
    fig.savefig(path, transparent=True)
    plt.close(fig)


# ------------------------------------------------------------------ your shape (fit.FIGURES)
# A small figure for each choice on the Measurements page: the body in grey, the part the
# choice is about in the accent colour. Coordinates x 0..60, y 0..80 (down). Side views face
# right (front on the right).

def _profile(back=0.0, tummy=0.0, seat=0.0):
    """Side view: back line (nape to calf) and front line (throat to shin). back > 0 rounds
    the upper back (< 0 straightens it), tummy > 0 a round tummy, seat > 0 a fuller seat."""
    from drafting import catmull
    bk = catmull([(27, 18), (23.5 - 4.0 * back, 27), (24.5 - 1.2 * back, 35), (26.5, 44),
                  (22.5 - 4.5 * seat, 53), (24.5 - 1.5 * seat, 61), (26, 70), (27, 80)], 8)
    fr = catmull([(33, 19), (38.5, 28), (37.5, 36), (36.5 + 5.0 * tummy, 45.5), (37, 55), (35.5, 66),
                  (34.5, 80)], 8)
    return [tuple(p) for p in bk], [tuple(p) for p in fr]


def _front(slope=0.0, arm=0.0):
    """Front view, upper body, the right half (x >= 30): neck, shoulder (slope > 0 sloping,
    < 0 square), the arm hanging (arm > 0 a fuller upper arm). Returns (outline, shoulder
    line, outer arm line)."""
    from drafting import catmull
    sy = 24 + 3.2 * slope
    r = [tuple(p) for p in catmull([(33.5, 17), (34.5, 21), (45, sy - 0.8), (49.5, sy + 2),
                                    (51.5 + 2.2 * arm, 36), (51 + 1.4 * arm, 50), (50.5, 62)], 8)]
    inner = [tuple(p) for p in catmull([(46, 62), (45.5 + 0.6 * arm, 48), (43.5, 35), (42, 37), (41, 50),
                                        (41.5, 62)], 8)]
    return r + inner, r[8:25], r[24:41]


FIGURE_SHAPE = {   # choice -> how far from the middle one (drawing units of _profile / _front)
    "shoulders": {"sloping": 1.0, "average": 0.0, "square": -1.0},
    "back": {"erect": -0.7, "average": 0.0, "rounded": 1.2},
    "tummy": {"flat": -0.2, "average": 0.0, "round": 1.0},
    "seat": {"flat": -0.6, "average": 0.0, "full": 1.0},
    "arms": {"slim": -0.7, "average": 0.0, "full": 1.0},
}


def draw_figure(key, value, path, px=(72, 96)):
    """The picture of one shape choice (fit.FIGURES): a front view for shoulders and arms,
    a side view for the back, tummy and seat."""
    t = FIGURE_SHAPE[key][value]
    fig = plt.figure(figsize=(px[0] / 100, px[1] / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 60)
    ax.set_ylim(80, 0)
    ax.set_aspect("equal")
    ax.axis("off")
    grey = (0.61, 0.64, 0.69, 0.30)
    accent = dict(color=ACCENT, lw=2.6, solid_capstyle="round")
    if key in ("shoulders", "arms"):
        right, shoulder, arm = _front(slope=t if key == "shoulders" else 0.0, arm=t if key == "arms" else 0.0)
        mirror = lambda pts: [(60 - x, y) for x, y in pts]
        ax.add_patch(plt.Circle((30, 9), 6.5, facecolor=grey, edgecolor=FIG, lw=1.0))
        ax.add_patch(plt.Polygon(right + mirror(right)[::-1], closed=True, facecolor=grey, edgecolor=FIG, lw=1.0))
        part = shoulder if key == "shoulders" else arm
        for q in (part, mirror(part)):
            ax.plot(*np.array(q).T, **accent)
    else:
        bk, fr = _profile(**{key: t})
        ax.add_patch(plt.Circle((31, 10), 6.5, facecolor=grey, edgecolor=FIG, lw=1.0))
        ax.add_patch(plt.Polygon(bk + fr[::-1], closed=True, facecolor=grey, edgecolor=FIG, lw=1.0))
        n = 8                                                  # points a span (catmull)
        part = {"back": bk[:3 * n + 1], "seat": bk[3 * n:6 * n + 1], "tummy": fr[2 * n:5 * n + 1]}[key]
        ax.plot(*np.array(part).T, **accent)
    fig.savefig(path, transparent=True)
    plt.close(fig)


# ------------------------------------------------------------------ what one sees on a garment that does not fit (sewn.SIGNS)
# The garment in grey, the folds in the accent colour, arrows where something is too tight, too short or too long.
# Coordinates x 0..100, y 0..100 (down).

_HALF = {   # the right half of each garment, from the centre top round to the centre bottom
    "top": [(50, 19), (56, 17), (60, 11), (74, 16), (90, 52), (81, 56), (71, 38), (71, 90), (50, 90)],
    "back": [(50, 13), (56, 12), (60, 11), (74, 16), (90, 52), (81, 56), (71, 38), (71, 90), (50, 90)],
    "pants": [(50, 8), (67, 8), (72, 32), (69, 95), (54, 95), (50, 45)],
    "skirt": [(50, 14), (65, 14), (76, 40), (80, 88), (50, 88)],
}
SIGN_PICTURES = {   # sign -> (garment, folds, arrows (from, to), dashed lines: where it should be); "=": the same mirrored
    "shoulder_drag": ("top", [[(60, 14), (64, 24), (70, 33)], [(57, 19), (61, 29), (68, 37)], "="], [], []),
    "shoulder_fold": ("back", [[(38, 21), (50, 24), (62, 21)], [(36, 26), (50, 29), (64, 26)]], [], []),
    "shoulder_wide": ("top", [], [((69, 8), (80, 11)), "="], [[(69, 14), (67, 30)], "="]),
    "shoulder_narrow": ("top", [[(75, 20), (81, 27)], [(75, 25), (80, 32)], "="], [((81, 11), (70, 7)), "="], [[(79, 19), (76, 32)], "="]),
    "neck_tight": ("top", [[(40, 13), (43, 19), (50, 22), (57, 19), (60, 13)]], [((40, 3), (46, 10)), ((60, 3), (54, 10))], []),
    "neck_loose": ("top", [[(41, 13), (44, 19), (50, 21), (56, 19), (59, 13)]], [((47, 12), (38, 6)), ((53, 12), (62, 6))], []),
    "neck_back": ("back", [[(42, 10), (50, 6), (58, 10)], [(30, 88), (50, 82), (70, 88)]], [((50, 74), (50, 60))], []),
    "chest_tight": ("top", [[(31, 38), (42, 40), (50, 39)], [(31, 45), (42, 44), (50, 45)], "="], [((26, 41), (14, 41)), "="], []),
    "chest_loose": ("top", [[(37, 34), (35, 56), (37, 78)], [(44, 34), (42, 58), (44, 82)], "="], [((14, 66), (26, 66)), "="], []),
    "back_folds": ("back", [[(33, 55), (50, 58), (67, 55)], [(33, 61), (50, 64), (67, 61)], [(34, 67), (50, 69), (66, 67)]], [], []),
    "waist_tight": ("top", [[(31, 54), (42, 59), (50, 60)], [(31, 72), (42, 67), (50, 65)], "="], [((26, 63), (14, 63)), "="], []),
    "waist_loose": ("top", [[(37, 50), (35, 64), (37, 86)], [(44, 52), (42, 66), (44, 88)], "="], [((14, 63), (26, 63)), "="], []),
    "hips_tight": ("skirt", [[(26, 38), (38, 41), (50, 40)], [(25, 46), (38, 45), (50, 46)], "="], [((20, 42), (8, 42)), "="], []),
    "hips_tight_top": ("top", [[(31, 80), (42, 83), (50, 82)], [(31, 87), (42, 86), (50, 87)], "="], [((26, 84), (14, 84)), "="], []),
    "arm_tight": ("top", [[(70, 25), (66, 32), (71, 39)], [(66, 24), (61, 34), (67, 42)], "="], [((86, 62), (75, 45)), "="], []),
    "arm_lifts": ("top", [[(71, 44), (62, 52), (60, 64)], [(71, 52), (65, 58), (64, 68)], "="], [((88, 40), (92, 26)), "="], []),
    "sleeve_tight": ("top", [[(75, 25), (81, 24), (84, 30)], [(76, 33), (83, 31), (87, 38)], "="], [((86, 28), (95, 25)), "="], []),
    "sleeve_short": ("top", [], [((87, 57), (92, 68)), "="], [[(83, 72), (95, 67)], "="]),
    "sleeve_long": ("top", [], [((90, 65), (86, 54)), "="], [[(77, 47), (87, 43)], "="]),
    "top_short": ("top", [], [((40, 80), (40, 97)), ((60, 80), (60, 97))], [[(29, 98), (71, 98)]]),
    "top_long": ("top", [], [((40, 96), (40, 79)), ((60, 96), (60, 79))], [[(29, 77), (71, 77)]]),
    "crotch_up": ("pants", [[(50, 45), (42, 38), (32, 35)], [(50, 49), (42, 44), (32, 43)], "="], [((50, 64), (50, 50))], []),
    "crotch_low": ("pants", [[(40, 52), (50, 57), (60, 52)], [(39, 58), (50, 63), (61, 58)]], [((50, 30), (50, 43))], [[(38, 34), (62, 34)]]),
    "seat_tight": ("pants", [[(29, 28), (40, 31), (50, 30)], [(28, 36), (40, 35), (50, 36)], "="], [((24, 32), (12, 32)), "="], []),
    "seat_loose": ("pants", [[(37, 14), (35, 28), (37, 42)], [(44, 14), (42, 28), (44, 40)], "="], [((12, 28), (25, 28)), "="], []),
    "seat_down": ("pants", [[(33, 9), (50, 17), (67, 9)], [(33, 52), (41, 45), (48, 42)], [(33, 58), (41, 51), (47, 47)], "="], [((50, 20), (50, 31))], []),
    "seat_folds": ("pants", [[(31, 48), (39, 51), (47, 48)], [(31, 54), (39, 57), (47, 54)], [(33, 8), (50, 3), (67, 8)], "="], [], []),
    "waistband_tight": ("pants", [[(33, 8), (67, 8)], [(33, 13), (67, 13)]], [((30, 10), (20, 10)), ((13, 10), (4, 10)), "="], []),
    "legs_short": ("pants", [], [((38, 84), (38, 97)), "="], [[(29, 99), (48, 99)], "="]),
    "legs_long": ("pants", [], [((38, 98), (38, 85)), "="], [[(28, 82), (48, 82)], "="]),
    "skirt_short": ("skirt", [], [((40, 78), (40, 95)), "="], [[(20, 97), (80, 97)]]),
    "skirt_long": ("skirt", [], [((40, 92), (40, 76)), "="], [[(21, 73), (79, 73)]]),
}


def draw_sign(key, path, px=(120, 116)):
    """The picture of one thing to see on a garment (sewn_window.py)."""
    from drafting import catmull
    base, folds, arrows, dashes = SIGN_PICTURES[key]
    flip = lambda q: [(100 - x, y) for x, y in q]

    def both(items):
        return [q for q in items if q != "="] + ([flip(q) for q in items if q != "="] if "=" in items else [])
    fig = plt.figure(figsize=(px[0] / 100, px[1] / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 100)
    ax.set_ylim(101, 0)
    ax.set_aspect("equal")
    ax.axis("off")
    half = _HALF[base]
    ax.add_patch(plt.Polygon(half + flip(half)[::-1], closed=True, facecolor=(0.61, 0.64, 0.69, 0.28), edgecolor=FIG, lw=1.1))
    for q in both(folds):
        ax.plot(*np.array(catmull(q, 8)).T, color=ACCENT, lw=1.7, solid_capstyle="round")
    for q in both(dashes):
        ax.plot(*np.array(q).T, color=ACCENT, lw=1.3, ls=(0, (3, 2)))
    for p0, p1 in both(arrows):
        ax.annotate("", xy=p1, xytext=p0, arrowprops=dict(arrowstyle="-|>,head_width=0.22,head_length=0.4", color=ACCENT, lw=1.6, shrinkA=0, shrinkB=0))
    fig.savefig(path, transparent=True)
    plt.close(fig)


# ------------------------------------------------------------------ icon

def draw_icon(path_png, path_ico):
    S = 512
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([16, 16, S - 16, S - 16], radius=110, fill=(37, 99, 235, 255))
    # a bodice pattern piece: cut line + dashed stitch line
    piece = [(150, 110), (215, 125), (330, 108), (360, 210), (330, 250), (345, 400), (165, 400), (175, 250),
             (140, 210)]
    d.polygon(piece, fill=(255, 255, 255, 255))
    inner = [(x * 0.84 + 0.16 * 250, y * 0.84 + 0.16 * 255) for x, y in piece]
    for i in range(len(inner)):
        a, b = np.array(inner[i]), np.array(inner[(i + 1) % len(inner)])
        L = np.hypot(*(b - a))
        for t in np.arange(0, L, 22):
            p, q = a + (b - a) * t / L, a + (b - a) * min(L, t + 12) / L
            d.line([tuple(p), tuple(q)], fill=(37, 99, 235, 255), width=7)
    # a yellow tape measure across the bottom
    d.rounded_rectangle([70, 410, S - 70, 462], radius=12, fill=(250, 204, 21, 255))
    for k, x in enumerate(range(90, S - 80, 22)):
        d.line([(x, 410), (x, 428 if k % 2 else 440)], fill=(120, 80, 0, 255), width=4)
    im.save(path_png)
    im.save(path_ico, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def main():
    os.makedirs(os.path.join(ASSETS, "thumbs"), exist_ok=True)
    if "--diagrams" in sys.argv:                 # only the measuring diagrams
        for suf, acc in THEMES.items():
            _set_accent(acc)
            for name, items in DIAGRAMS.items():
                draw_diagram(name, items, os.path.join(ASSETS, name + suf + ".png"))
        return
    os.makedirs(os.path.join(ASSETS, "signs"), exist_ok=True)
    for suf, acc in THEMES.items():
        _set_accent(acc)
        for key in SIGN_PICTURES:
            draw_sign(key, os.path.join(ASSETS, "signs", key + suf + ".png"))
    if "--signs" in sys.argv:
        return
    draw_icon(os.path.join(ASSETS, "icon.png"), os.path.join(ASSETS, "icon.ico"))
    import fit
    os.makedirs(os.path.join(ASSETS, "figures"), exist_ok=True)
    for suf, acc in THEMES.items():
        _set_accent(acc)
        for name, items in DIAGRAMS.items():
            draw_diagram(name, items, os.path.join(ASSETS, name + suf + ".png"))
        for key, _, opts, _ in fit.FIGURES:
            for value, _, _ in opts:
                draw_figure(key, value, os.path.join(ASSETS, "figures", "%s_%s%s.png" % (key, value, suf)))
    import wardrobe as W
    from garments import BUILDERS
    _, mw = W.load_measurements(os.path.join(PROJECT, "models", "womens_sample.json"))
    _, mm = W.load_measurements(os.path.join(PROJECT, "models", "mens_sample.json"))
    from womens import WOMENS
    for key, fn in BUILDERS.items():
        G = fn(mw if key in WOMENS else mm)
        for suf, acc in THEMES.items():
            _set_accent(acc)
            draw_thumb(G, os.path.join(ASSETS, "thumbs", key + suf + ".png"))
    print("assets written to", ASSETS)


if __name__ == "__main__":
    main()
