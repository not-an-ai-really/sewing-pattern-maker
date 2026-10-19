"""make_demo_pattern.py — tiny 500x400 mm test pattern (black bg, white rect +
ruler ticks) for trying `keystone.py apply` without a real sewing pattern."""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image

MM = 25.4
W_MM, H_MM, DPI = 500, 400, 100

fig, ax = plt.subplots(figsize=(W_MM / MM, H_MM / MM), dpi=DPI)
fig.subplots_adjust(left=0, bottom=0, right=1, top=1)
ax.set_xlim(0, W_MM)
ax.set_ylim(0, H_MM)
ax.set_aspect("equal")
ax.set_facecolor("black")
ax.axis("off")
ax.add_patch(plt.Rectangle((50, 50), 400, 300, facecolor="white",
                           edgecolor="white"))
for i in range(0, 401, 50):
    ax.plot([50 + i, 50 + i], [50, 70], color="black", lw=2)
    ax.text(50 + i, 30, str(i), color="white", fontsize=14, ha="center")
    ax.plot([50, 70], [50 + i, 50 + i], color="black", lw=2)
    ax.text(30, 50 + i, str(i), color="white", fontsize=14,
            ha="right", va="center")
ax.text(250, 380, "DEMO 1:1 — inner rect is 400 x 300 mm",
        color="white", fontsize=20, ha="center")

out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "..", "out", "demo_pattern.png")
fig.savefig(out, format="png", facecolor="black")
print("wrote", out, Image.open(out).size)
