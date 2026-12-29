#!/usr/bin/env python3
"""
join_window.py - the window that joins the pages of a print-at-home PDF pattern into one sheet (pdfjoin.py; IMPROVEMENTS.md, 60).

It shows the sheet as pdfjoin.propose() thinks the pages lie, every page with its number, and what speaks for it. The pages,
how many are in a row, how they are counted and how much each one adds can be corrected; the picture follows. A click on the
picture shows that place large, to see whether the lines meet.

    win = JoinWindow(parent, path, look, unit="cm", show=None, kept=None, actions=[("Show it", fn, True), ("Save as one PDF...", fn, False)])
    fn(plan)      a pdfjoin.Plan; True: the window closes first
    kept          how it was joined before (pdfjoin.saved): the window begins with that

Tests: win.wait().
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import lengths  # noqa: E402
import pdfjoin  # noqa: E402
from import_window import Working  # noqa: E402

COUNTED = (("rows", "row by row"), ("columns", "column by column"))


class JoinWindow(Working):
    def __init__(self, parent, path, look, unit="mm", show=None, actions=(), kept=None):
        import tkinter as tk
        from tkinter import ttk
        self._setup(parent, look, "Join the pages of %s" % os.path.basename(path))
        self.path, self.unit, self.P, self.error, self.at, self.photo, self._scale = path, unit, None, "", None, None, None
        C, S, w = self.C, self.S, self.win
        self.lab(w, os.path.basename(path), 13, "bold").pack(anchor="w", padx=S(14), pady=(S(10), 0))
        self.head = self.lab(w, "Looking at the pages...", 10, colour=C["sub"])
        self.head.pack(anchor="w", padx=S(14))
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(side="bottom", fill="x", padx=S(14), pady=S(10))
        self.buttons = []
        for q, (words, fn, closes) in enumerate(actions):
            b = ttk.Button(foot, text=words, style=look["button"] if q else look["accent"], state="disabled", command=lambda f=fn, c=closes: self.act(f, c))
            b.pack(side="right", padx=(S(8), 0))
            self.buttons.append(b)
        ttk.Button(foot, text="Cancel", style=look["button"], command=self.close).pack(side="right")
        body = tk.Frame(w, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=S(14), pady=(S(6), 0))
        side = self.side = tk.Frame(body, bg=C["bg"])
        side.pack(side="left", fill="y", padx=(0, S(12)))
        right = tk.Frame(body, bg=C["bg"])
        right.pack(side="left", fill="both", expand=True)
        self.notes = tk.Text(right, height=6, wrap="word", bg=C["card"], fg=C["text"], relief="flat", font=self.F(9), padx=S(8), pady=S(6))
        self.notes.pack(side="bottom", fill="x", pady=(S(8), 0))
        self.hint = self.lab(right, "Click the picture to see a place large.", 9, colour=C["sub"])
        self.hint.pack(side="bottom", anchor="w")
        self.cv = tk.Canvas(right, width=S(480), height=S(400), bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<Configure>", lambda e: self.draw())
        self.cv.bind("<Button-1>", self.click)
        self.vpages, self.vcols, self.vby = tk.StringVar(), tk.StringVar(), tk.StringVar(value=COUNTED[0][1])
        self.vsx, self.vsy, self.vkx, self.vky = (tk.StringVar() for _ in range(4))
        self.boxes = []

        def field(title, *vars_, words="", between="x"):
            self.lab(side, title, 10, "bold").pack(anchor="w", pady=(S(8), 0))
            row = tk.Frame(side, bg=C["bg"])
            row.pack(anchor="w")
            for q, v in enumerate(vars_):
                if q:
                    self.lab(row, between, 10).pack(side="left", padx=S(4))
                e = ttk.Entry(row, textvariable=v, width=8 if len(vars_) > 1 else 18, font=self.F(10))
                e.pack(side="left")
                e.bind("<Return>", lambda _e: self.changed())
                e.bind("<FocusOut>", lambda _e: self.changed())
                self.boxes.append(e)
            if len(vars_) > 1:
                self.lab(row, unit, 10).pack(side="left", padx=S(4))
            if words:
                self.lab(side, words, 9, colour=C["sub"], wraplength=S(250)).pack(anchor="w")
        field("Pattern pages", self.vpages, words="In their order, without covers: 3-32, or 1-4, 0, 5-9 with 0 for an empty place.")
        field("Pages in a row", self.vcols)
        self.lab(side, "They are counted", 10, "bold").pack(anchor="w", pady=(S(8), 0))
        self.by = ttk.Combobox(side, textvariable=self.vby, state="readonly", values=[t for _k, t in COUNTED], width=18, font=self.F(10))
        self.by.pack(anchor="w")
        self.by.bind("<<ComboboxSelected>>", lambda _e: self.changed())
        field("Each page adds", self.vsx, self.vsy, words="From one join to the next: the size of the printed border, or of the page without the strip that is glued under.")
        field("Starting at", self.vkx, self.vky, words="How far the join is from the left and the top edge of the paper.", between=",")
        ttk.Button(side, text="Work it out again", style=look["button"], command=self.again).pack(anchor="w", pady=(S(12), 0))
        self.kept, self.show = kept, show
        self._start((lambda: pdfjoin.restore(path, kept, show)) if kept else (lambda: pdfjoin.propose(path, show)), self._proposed)
        w.after(30, self._poll)

    # ---- the answer, and what is put right
    def _proposed(self, P, ex):
        if ex is not None and self.kept:                               # (the file is another one now: worked out anew)
            return self.again()
        if ex is not None:
            self.error = str(ex)
            self.head.configure(text="These pages cannot be joined.")
            self.say([self.error[:1].upper() + self.error[1:] + "."])
            return
        self.first = P
        self._show(P, None, fill=True)

    def _fill(self):
        P, f = self.P, lambda v: lengths.show(v, self.unit) if self.unit == "in" else ("%.2f" % (v / (10 if self.unit == "cm" else 1))).rstrip("0").rstrip(".")
        self.vpages.set(P.order[0] if P.order else "")
        self.vcols.set(str(P.order[1]) if P.order else "")
        self.vby.set(dict(COUNTED)[P.order[2]] if P.order else COUNTED[0][1])
        for v, q in ((self.vsx, P.step[0]), (self.vsy, P.step[1]), (self.vkx, P.start[0]), (self.vky, P.start[1])):
            v.set(f(q))
        self._was = self._read()

    def _read(self):
        return tuple(v.get().strip() for v in (self.vpages, self.vcols, self.vby, self.vsx, self.vsy, self.vkx, self.vky))

    def again(self):
        if self.kept:                                                  # what the window began with is not what the pages say
            self.kept = None
            self.head.configure(text="Looking at the pages...")
            self._want = (lambda: pdfjoin.propose(self.path, self.show), self._proposed)
            return
        if self.P is not None or self.error:
            self._show(self.first, None, fill=True) if getattr(self, "first", None) else None

    def changed(self):
        """A box was changed: the plan with what differs. A box that was not touched keeps its exact number."""
        if self.P is None and not getattr(self, "first", None):
            return
        now = self._read()
        if now == self._was:
            return
        base, was, self._was = self.P or self.first, self._was, now
        kw = {}
        try:
            if now[0] != was[0] and now[0]:
                kw["pages"] = now[0]
            if now[1] != was[1] and now[1]:
                if not now[1].isdigit():
                    raise pdfjoin.JoinError("Pages in a row is a whole number, such as 5")
                kw["cols"] = int(now[1])
            if now[2] != was[2]:
                kw["by"] = {t: k for k, t in COUNTED}[now[2]]
            for q, name in ((3, "step"), (5, "start")):
                if now[q:q + 2] != was[q:q + 2]:
                    old = getattr(base, name)
                    kw[name] = tuple(lengths.parse(now[q + a], self.unit) if now[q + a] != was[q + a] else old[a] for a in (0, 1))
        except ValueError as ex:
            self._show(None, ex)
            return
        self._want = (lambda: base.changed(**kw), lambda P, ex: self._show(P, ex))

    def _show(self, P, ex, fill=False):
        self.error = str(ex) if ex is not None else ""
        if P is None:
            self.say([self.error[:1].upper() + self.error[1:].rstrip(".") + "."])
        else:
            self.P, self._scale = P, None
            words = P.words(self.unit)
            self.head.configure(text=words[0])
            self.say((["This is worked out from the lines on the pages. Look at the joins before you cut."] if P.sure or P.how in ("by hand", "as you joined them before") else
                      ["This may be wrong: look at the joins, and correct the numbers on the left."]) + words[1:])
            if fill:
                self._fill()
        for b in self.buttons:
            b.configure(state="normal" if P is not None else "disabled")
        self.draw()

    # ---- the picture
    def draw(self):
        from PIL import Image, ImageTk
        cv, C, P = self.cv, self.C, self.P
        w, h = cv.winfo_width(), cv.winfo_height()
        cv.delete("all")
        if P is None or w < 60:
            return
        W, H = P.size()
        fit = min((w - 12) / W, (h - 12) / H)
        k = fit if self.at is None else pdfjoin.RES
        key = (w, h, k, self.at)
        if self._scale != key:
            if self.at is None:
                a = pdfjoin.picture(P, k * 2)                         # thin lines stay to be seen when four pixels become one
                n = np.asarray(Image.fromarray(a).resize((max(1, int(W * k)), max(1, int(H * k))), Image.BOX), np.float32) * 2.6
            else:
                if getattr(self, "_large", None) is None or self._large[0] is not P:
                    self._large = P, pdfjoin.picture(P, k)
                a = self._large[1]
                x0, y0 = (int(min(max(q * k - z / 2, 0), max(m - z, 0))) for q, z, m in ((self.at[0], w, a.shape[1]), (self.at[1], h, a.shape[0])))
                self._corner = x0, y0
                n = a[y0:y0 + h, x0:x0 + w].astype(np.float32)
            n = np.clip(n, 0, 255)[:, :, None] / 255
            rgb = [np.array([v / 257 for v in cv.winfo_rgb(C[q])]) for q in ("card", "text")]
            self.photo = ImageTk.PhotoImage(Image.fromarray((rgb[0] * (1 - n) + rgb[1] * n).astype(np.uint8)))
            self._scale = key
        ox, oy = (6, 6) if self.at is None else (-self._corner[0], -self._corner[1])
        self._map = ox, oy, k
        cv.create_image(max(ox, 0) if self.at is None else 0, max(oy, 0) if self.at is None else 0, image=self.photo, anchor="nw")
        for (c, r), p in P.cells.items():
            x0, y0, x1, y1 = P.window(c, r)
            a = [ox + (c * P.step[0] + x0) * k, oy + (r * P.step[1] + y0) * k, ox + (c * P.step[0] + x1) * k, oy + (r * P.step[1] + y1) * k]
            cv.create_rectangle(*a, outline=C["accent"], dash=(3, 3))
            cv.create_text(a[2] - 6, a[3] - 4, text=str(p + 1), anchor="se", fill=C["accent"], font=self.F(9 if self.at is None else 14, "bold"))

    def click(self, e):
        """A place clicked is shown large; a click there shows the whole sheet again."""
        if self.P is None:
            return
        if self.at is None:
            ox, oy, k = self._map
            self.at = (e.x - ox) / k, (e.y - oy) / k
        else:
            self.at = None
        self.hint.configure(text="Click the picture to see a place large." if self.at is None else "Click again to see the whole sheet.")
        self.draw()

    def act(self, fn, closes):
        self.changed()
        if self._want is not None or self._busy is not None or self.P is None or self.error:
            return
        P = self.P
        if closes:
            self.win.destroy()
        fn(P)
