#!/usr/bin/env python3
"""
rulers.py - the inch-gauge field every 1:1 piece picture is drawn in (wardrobe.py renders
the pieces with it; pattern_tool.py, the older standalone tool, too): white inch rulers along
the bottom and left so a yardstick check can be done straight on the fabric.
"""
import matplotlib.pyplot as plt

MM_PER_INCH = 25.4

# Every pattern image is drawn inside an inch-gauge field so a yardstick check can be done
# straight on fabric: at least GAUGE_MM per axis, white inch rulers along the visual bottom
# (X) and left (Y) edges. Ruler content lives in reserved edge bands; measurement gates read
# only inside piece windows, so ticks never contaminate a gate.
GAUGE_IN = 36.0
GAUGE_MM = GAUGE_IN * MM_PER_INCH          # 914.4 mm
RULER_BAND = 45.0                          # reserved edge band for ticks + labels (mm)
TICK_MINOR = 14.0                          # tick length at every inch
TICK_MAJOR = 24.0                          # tick length at every 6 inches
MARGIN_TOP = 30.0                          # visual clearance above content
LABEL_ROOM = 40.0                          # visual clearance below content (labels live here)


def gauge_canvas(minx, maxx, miny, maxy, invert_y=False):
    """Data bounds for a canvas at least GAUGE_MM per axis with the content bbox inside the
    inner area clear of the ruler bands. Returns (x0, vtop, x1, vbottom, shift_x, shift_y),
    where vtop/vbottom are the data values at image row 0 / last row."""
    need_w = maxx - minx
    need_h = maxy - miny
    x0 = 0.0
    x1 = max(GAUGE_MM, need_w + RULER_BAND + MARGIN_TOP)
    shift_x = RULER_BAND + MARGIN_TOP - minx
    h = max(GAUGE_MM, need_h + RULER_BAND + MARGIN_TOP + LABEL_ROOM)
    if invert_y:
        vtop, vbottom = 0.0, h
        shift_y = RULER_BAND + MARGIN_TOP - miny
    else:
        vtop, vbottom = h, 0.0
        shift_y = (h - RULER_BAND - MARGIN_TOP) - maxy
    return x0, vtop, x1, vbottom, shift_x, shift_y


def draw_inch_rulers(ax, dpi=100.0, grid=True):
    """X ruler along the visual bottom edge and Y ruler along the visual left edge of the
    current data window: minor tick every inch, major tick + label every 6 inches, light grey
    6-inch grid (grid=False: ticks only). Grey stays below the gates' >128 white-run
    threshold; labels sit above the tick zone so a tick-spacing gate can read a clean
    row/column. Labels are ~8 mm tall so they can be read on the fabric from standing."""
    x0, x1 = ax.get_xlim()
    yb, yt = ax.get_ylim()                 # yb is the data value at the figure bottom
    ysign = 1.0 if yt > yb else -1.0       # inward direction from the visual bottom edge
    inch = MM_PER_INCH

    ax.add_patch(plt.Rectangle((x0, yb), x1 - x0, yt - yb, fill=False,
                               edgecolor="white", lw=3 * 72 / dpi))
    n_x = int((x1 - x0) // inch)
    n_y = int(abs(yt - yb) // inch)
    # grid sits UNDER the pieces (patches are zorder 1): drawn on top, grey lines cut every
    # white piece into runs on fabric and in the gates
    if grid:
        for i in range(1, n_x + 1):
            if i % 6 == 0:
                ax.plot([x0 + i * inch, x0 + i * inch], [yb, yt],
                        color=(0.35, 0.35, 0.35), lw=1 * 72 / dpi, zorder=0.5)
        for i in range(1, n_y + 1):
            if i % 6 == 0:
                ax.plot([x0, x1], [yb + ysign * i * inch, yb + ysign * i * inch],
                        color=(0.35, 0.35, 0.35), lw=1 * 72 / dpi, zorder=0.5)

    lw = 4 * 72 / dpi                      # 1 mm ticks
    fs = 22                                # ~8 mm digits
    for i in range(0, n_x + 1):
        x = x0 + i * inch
        ln = TICK_MAJOR if i % 6 == 0 else TICK_MINOR
        ax.plot([x, x], [yb, yb + ysign * ln], color="white", lw=lw)
        if i % 6 == 0:
            ax.text(x, yb + ysign * (RULER_BAND - 9), str(i), color="white",
                    fontsize=fs, ha="center", va="center")
    for i in range(0, n_y + 1):
        y = yb + ysign * i * inch
        ln = TICK_MAJOR if i % 6 == 0 else TICK_MINOR
        ax.plot([x0, x0 + ln], [y, y], color="white", lw=lw)
        if i % 6 == 0:
            ax.text(x0 + RULER_BAND - 11, y, str(i), color="white", fontsize=fs,
                    ha="center", va="center")

    ax.text(x1 - MARGIN_TOP, yb + ysign * (RULER_BAND - 20),
            "INCHES — tick = 1 in (25.4 mm)%s" % (", grid = 6 in" if grid else ""),
            color="white", fontsize=13, ha="right", va="center")
