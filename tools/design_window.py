#!/usr/bin/env python3
"""
design_window.py - the design screen (IMPROVEMENTS.md, 30 and 31): the flat pieces on a drawing
board and, beside them, the garment sewn on the person's body. An edit on either shows on both.

    open_designer(...)      the window (designer.open_designer passes on to it)
    DesignWindow            the window: the model (designer.Model) and its parts
    Board                   the flat pieces, 1:1 in mm on a grid
    Body                    the garment on the body: pane3d.Pane, draped by live.Worker
    Sketch                  the flat sketch with its ease bands
    Panel                   garment, versions, details, the selected point, notes
    Finished                the finished measurements

The mouse on the body is turned into a place on the flat, drafted piece, and from there on every edit
is the board's: the same model, undo, reach, notes and Save.
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import design
import designer
import fit
import lengths
import parts
import people
import pockets
import preview
from designer import ALT, CTRL, DARK, DASH, DEFAULT_REACH, LIGHT, MAC, PICK_PX, UIF

SHIFT = 0x1
STD = "Standard"
GOOD = "#1e8e3e"
SIDE_WORDS = {"both": "Both sides", "left": "Left only", "right": "Right only"}
OFF_ROW = 60.0             # mm a button is dragged sideways out of its row to take it off
MOVES = {"line": "moves the seam", "fit": "takes in / lets out"}
EDGE_PX, CORNER_PX = 12, 9  # px: how close to a stitching line or a corner the mouse takes hold of it
OTHER = "Cmd" if MAC else "Ctrl"                          # held down: part of an edge, not all of it (or the other way round)
FOLD = "This edge is the fold: it stays straight. Pull the hem, the neckline or a side seam."
GRIPS = {"size": "Pull it for another size; Shift keeps width and depth in proportion.", "deep": "Pull it: how deep the bag behind it hangs.",
         "turn": "Pull the knob round to turn it. It stops at level, upright and halfway; %s: anywhere." % ("Option" if MAC else "Alt")}
SPIN = 5.0                 # degrees a notch of the wheel turns what is held


def tint(colour, rgb, how):
    """A window colour (#rrggbb) with a share of a piece's colour in it."""
    c = [int(colour[k:k + 2], 16) for k in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(round(a * (1 - how) + 255 * b * how)) for a, b in zip(c, rgb))


class Part:
    """A part of the window: w is the DesignWindow."""

    def __init__(self, w):
        self.w, self.M, self.C, self.S, self.tk, self.ttk = w, w.M, w.C, w.S, w.tk, w.ttk


# ------------------------------------------------------------------ the flat pieces

class Board(Part):
    def __init__(self, w, parent):
        super().__init__(w)
        self.z, self.px, self.py = 0.5, 40.0, 40.0
        self.hover = self.hover_mark = self.drag = self.pan = None
        self.hold = None                                    # (piece, where it is held): moved about on the board
        self.reins = None                                   # (its piece, line, where the mouse took hold): the edge that is pulled
        self.spot = None                                    # (piece, place) pointed at on the body
        self.grip = None                                    # what is pulled of the selected pocket: a corner, its knob (designer.grips)
        self.cv = cv = self.tk.Canvas(parent, bg=self.C["board"], highlightthickness=0, cursor="crosshair", takefocus=1)
        cv.bind("<Motion>", self.on_move)
        cv.bind("<Leave>", lambda e: (w.body.point(None), w.light(None)))
        cv.bind("<ButtonPress-1>", self.on_press)
        cv.bind("<B1-Motion>", self.on_drag)
        cv.bind("<ButtonRelease-1>", self.on_release)
        for b in (2, 3):
            cv.bind("<ButtonPress-%d>" % b, lambda e: setattr(self, "pan", (e.x, e.y, self.px, self.py)))
            cv.bind("<B%d-Motion>" % b, self.on_drag)
            cv.bind("<ButtonRelease-%d>" % b, self.on_release)
        for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            cv.bind(ev, self.on_wheel)
        cv.bind("<Configure>", lambda e: self.redraw())
        cv.bind("<f>", lambda e: self.fit())
        w.edit_keys(cv)

    SX = lambda self, x: x * self.z + self.px
    SY = lambda self, y: y * self.z + self.py
    WX = lambda self, sx: (sx - self.px) / self.z
    WY = lambda self, sy: (sy - self.py) / self.z
    tol = lambda self: max(PICK_PX, self.S(PICK_PX)) / self.z

    def fit(self, *_):
        self.cv.update_idletasks()
        w, h = max(self.cv.winfo_width(), 200), max(self.cv.winfo_height(), 200)
        x0, y0, x1, y1 = self.M.extent()
        self.z = min((w - 80) / max(x1 - x0, 1), (h - 80) / max(y1 - y0, 1))
        self.px = (w - (x1 - x0) * self.z) / 2 - x0 * self.z
        self.py = (h - (y1 - y0) * self.z) / 2 - y0 * self.z
        self.redraw()

    def show_all(self):
        """Fit the view when a piece lies outside it."""
        x0, y0, x1, y1 = self.M.extent()
        if self.SX(x0) < 0 or self.SY(y0) < 0 or self.SX(x1) > self.cv.winfo_width() or self.SY(y1) > self.cv.winfo_height():
            self.fit()

    def flat(self, pts, off):
        out = []
        for p in pts:
            out += [self.SX(p[0] + off[0]), self.SY(p[1] + off[1])]
        return out

    def redraw(self):
        cv, C, M, SX, SY, z = self.cv, self.C, self.M, self.SX, self.SY, self.z
        cv.delete("all")
        w, h = cv.winfo_width(), cv.winfo_height()
        step = 10.0 if z > 1.4 else (50.0 if z > 0.25 else 100.0)
        x = math.floor(self.WX(0) / step) * step
        while SX(x) < w:
            major = abs(x / step) % (5 if step == 10 else 2) < 1e-6
            cv.create_line(SX(x), 0, SX(x), h, fill=C["grid2"] if major else C["grid"])
            x += step
        y = math.floor(self.WY(0) / step) * step
        while SY(y) < h:
            major = abs(y / step) % (5 if step == 10 else 2) < 1e-6
            cv.create_line(0, SY(y), w, SY(y), fill=C["grid2"] if major else C["grid"])
            y += step
        cv.create_text(8, h - 8, anchor="sw", fill=C["sub"], font=(UIF, 9), text="grid %g mm" % step)
        ink, names, words = C["text"], [], []
        for pc in M.G.pieces:
            off = M.pos[pc.name]
            rgb = self.w.body.colour_of(pc.name)
            cv.create_polygon(self.flat(pc.cutline, off), fill=C["piece"] if rgb is None else tint(C["piece"], rgb, 0.20), outline=ink, width=2)
            if getattr(pc, "edited", False):       # the outline as drafted, for comparison
                cv.create_line(self.flat(list(pc.seam0) + [pc.seam0[0]], off), fill=C["grid2"], dash=(2, 3))
            cv.create_line(self.flat(list(pc.seam) + [pc.seam[0]], off), fill=C["seam"], dash=(5, 3))
            for pts, st in pc.lines:
                kw = dict(fill=ink if st != "ref" else C["seam"])
                if st in DASH:
                    kw["dash"] = DASH[st]
                cv.create_line(self.flat(pts, off), **kw)
            if pc.grain is not None:
                cv.create_line(self.flat(pc.grain, off), fill=C["seam"], arrow="both")
            for p, r in pc.buttons:
                cv.create_oval(SX(p[0] + off[0] - r), SY(p[1] + off[1] - r), SX(p[0] + off[0] + r), SY(p[1] + off[1] + r), outline=ink)
            for a, b in pc.holes:
                cv.create_line(self.flat([a, b], off), fill=ink, width=2)
            for p, letter, double in pc.notches:
                x_, y_ = SX(p[0] + off[0]), SY(p[1] + off[1])
                cv.create_oval(x_ - 3, y_ - 3, x_ + 3, y_ + 3, fill=ink, outline="")
                if letter and z > 0.3:
                    words.append(cv.create_text(x_ + 9, y_ - 9, text=letter, fill=ink, font=(UIF, 9, "bold")))
            for p, txt, size, rot in pc.texts:
                if size * z * 0.75 >= 6.5:            # (smaller than that they only clutter the piece)
                    words.append(cv.create_text(SX(p[0] + off[0]), SY(p[1] + off[1]), text=txt, anchor="sw", fill=C["sub"],
                                                font=(UIF, int(size * z * 0.75)), angle=rot))
            lab = pc.label_at if pc.label_at is not None else np.mean(np.array(pc.seam), axis=0)
            name = "%s  %s" % (pc.id, pc.name)
            if M.changed and pc.name in M.changed:     # differs from the print you have
                name = "● " + name
            bx0, bx1, by0, by1 = pc.bbox
            room = ((bx1 - bx0) if pc.label_rot == 0 else (by1 - by0)) * z      # px along the text
            names.append((cv.create_text(SX(lab[0] + off[0]), SY(lab[1] + off[1]), text=name, fill=ink, tags=("name",),
                                         font=(UIF, -max(9, min(int(17 * self.w.scale), int(room / (0.62 * len(name))))), "bold"), angle=pc.label_rot),
                          (SX(bx0 + off[0]), SY(by0 + off[1]), SX(bx1 + off[0]), SY(by1 + off[1])), pc.label_rot != 0))
            for p in design.seam_points(pc):           # corners: good places to grab
                x_, y_ = SX(p[0] + off[0]), SY(p[1] + off[1])
                cv.create_rectangle(x_ - 3, y_ - 3, x_ + 3, y_ + 3, outline=C["seam"], fill=C["piece"])
        self._clear_names(names, [cv.bbox(i) for i in words])
        self._handles()

    def _clear_names(self, names, taken):
        """The pieces' names off the letters and words (taken: their boxes) and off each other: a little up or down inside
        the piece, or beside a narrow one; where that is not enough (many pieces on a small board) along the piece too, and on two
        lines. A name always stays at its piece. names: [(text item, the piece's box, written upright)]."""
        cv, two = self.cv, {}
        for t, _, _ in names:
            cv.tag_raise(t)
        spots = [self._name_spots(cv.bbox(t), piece, 0 if upright else 1) for t, piece, upright in names]
        one = [len(B) for B, _ in spots]
        stuck, put = self._arrange(spots, taken, 6)
        if stuck:                                             # each of them may go on two lines then, where one does not do
            for i, (t, piece, upright) in enumerate(names):
                text = cv.itemcget(t, "text")
                j = min((j for j, c in enumerate(text) if c == " " and text[j + 1:j + 2] != " "), key=lambda j: abs(2 * j - len(text)))
                two[i] = text[:j].rstrip() + "\n" + text[j + 1:]
                cv.itemconfigure(t, text=two[i], justify="center")
                spots[i] = tuple(np.concatenate(q) for q in zip(spots[i], self._name_spots(cv.bbox(t), piece, 0 if upright else 1)))
                cv.itemconfigure(t, text=text)
            stuck, put = self._arrange(spots, taken, 12)
        for i, (t, _, _) in enumerate(names):
            B, late = spots[i][0], put[i] >= one[i]
            if late:
                cv.itemconfigure(t, text=two[i])
            cv.move(t, *(B[put[i]] - B[one[i] if late else 0])[:2])

    @staticmethod
    def _arrange(spots, taken, tries):
        """A place for every name: (those without a clear one, {name: which of its spots})."""
        order, best = list(range(len(spots))), None
        for _ in range(tries):                                # those that found no room choose first the next time
            boxes, put, stuck = np.array(taken, float).reshape(-1, 4), {}, []
            for i in order:
                B, cost = spots[i]
                over = np.clip(np.minimum(B[:, None, 2:], boxes[None, :, 2:]) - np.maximum(B[:, None, :2], boxes[None, :, :2]), 0, None).prod(2).sum(1) + cost
                put[i] = int(np.argmin(over))                 # (the first one that is clear, or the one least covered)
                if over[put[i]] > 0:
                    stuck.append(i)
                boxes = np.vstack([boxes, B[put[i]]])
            if best is None or len(stuck) < len(best[0]):
                best = stuck, put
            if not stuck:
                break
            order = stuck + [i for i in order if i not in stuck]
        return best

    def _name_spots(self, box, piece, k):
        """Where a piece's name can go, the best place first: (its boxes there, how much of each the board's edge cuts off)."""
        a, tall, wide = 1 - k, box[k + 2] - box[k], box[3 - k] - box[1 - k]      # k: the way across the words, a: along them
        across = [0.0]
        for n in range(1, 1 + max(6, int(2 * (piece[k + 2] - piece[k]) / tall))):
            across += [d for d in (-n * tall / 2, n * tall / 2) if box[k] + d > piece[k] and box[k + 2] + d < piece[k + 2]]
        n = sum(abs(d) <= 3 * tall for d in across)
        across = across[:n] + [piece[k + 2] + 1 - box[k], piece[k] - 1 - box[k + 2]] + across[n:]
        ends = sorted((piece[a], piece[a + 2] - wide))        # it slides inside its piece; one longer than that, from end to end
        moves = [(0.0, d) for d in across]
        across += [d + s * n * tall / 2 for n in (1, 2) for d, s in ((piece[k + 2] + 1 - box[k], 1), (piece[k] - 1 - box[k + 2], -1))]     # (a line further off at most)
        moves += sorted(((s - box[a], d) for s in np.linspace(*ends, 13) for d in across), key=lambda q: math.hypot(*q))
        d = np.round(np.array(moves)[:, ::-1] if k == 0 else np.array(moves))
        B = np.array(box, float) + np.hstack([d, d])
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        if not (piece[0] >= 0 and piece[1] >= 0 and piece[2] <= w and piece[3] <= h):
            return B, np.zeros(len(B))                        # (a piece that is not all in view: its name may be cut off as well)
        seen = np.clip(np.minimum(B[:, 2:], [w, h]) - np.maximum(B[:, :2], 0), 0, None).prod(1)
        return B, (B[:, 2:] - B[:, :2]).prod(1) - seen

    def _handles(self):
        cv, C, M, SX, SY = self.cv, self.C, self.M, self.SX, self.SY
        boxes, said, chosen = [], None, M.sel is not None and M.sel < len(M.edits)
        if self.hover_mark is not None and self.drag is None:
            boxes.append(self.hover_mark[:2])
        if chosen and design.is_mark(M.edits[M.sel]):
            pc_ = M.piece(M.edits[M.sel]["piece"])
            if pc_ is not None:
                boxes.append((pc_, M.edits[M.sel]["mark"]))
        for n_, (pc_, name) in enumerate(boxes):
            q = M.mark_frame(pc_, name, 4.0 / self.z)
            if q is not None:
                cv.create_line(self.flat(np.vstack([q, q[:1]]), (0.0, 0.0)), fill=C["accent"], dash=(4, 3), width=2)
                if n_ == len(boxes) - 1 and chosen and design.is_mark(M.edits[M.sel]):      # its size in words, under it
                    said = SX(q[:, 0].min()), SY(q[:, 1].max()) + self.S(4), self.w.tag(M.sel), "nw"
        for k, e in enumerate(M.edits):
            hp, pc = M.handle_pos(k), M.piece(e["piece"])
            if hp is None or pc is None or (k != M.sel and design.is_part(e)):      # (a part shows by itself)
                continue
            hx, hy, r = SX(hp[0]), SY(hp[1]), 7 if k == M.sel else 5
            if design.is_mark(e):                      # a moved mark: a square handle
                cv.create_rectangle(hx - r, hy - r, hx + r, hy + r, fill=C["accent"], outline=C["piece"], width=2)
            else:
                off = M.pos[pc.name]
                ax_, ay_ = SX(e["at"][0] + off[0]), SY(e["at"][1] + off[1])
                if design.is_whole(e) and k == M.sel:  # the edge, and thinner what goes along with it
                    for n_, (name, q, all_) in enumerate(M.moved_lines(k)):
                        cv.create_line(self.flat(q, M.pos[name]), fill=C["accent"], width=(4 if name == pc.name else 3) if all_ or n_ == 0 else 1)
                cv.create_line(ax_, ay_, hx, hy, fill=C["accent"], dash=(3, 2))
                cv.create_oval(ax_ - 3, ay_ - 3, ax_ + 3, ay_ + 3, outline=C["accent"])
                cv.create_oval(hx - r, hy - r, hx + r, hy + r, fill=C["accent"], outline=C["piece"], width=2)
            if k == M.sel and said is None:
                said = hx + 12, hy - 12, self.w.words(k), "sw"
        if chosen and M.edits[M.sel]["piece"] in M.pos:
            self.show_grips(M.sel, M.pos[M.edits[M.sel]["piece"]])
        if said is not None:                          # on a slip of the board's colour, and never past its edge
            t = cv.create_text(said[0], said[1], anchor=said[3], fill=C["accent"], font=(UIF, 10, "bold"), text=said[2])
            x0, y0, x1, y1 = cv.bbox(t)
            cv.move(t, min(0, cv.winfo_width() - 8 - x1), min(0, cv.winfo_height() - 8 - y1))
            cv.tag_lower(cv.create_rectangle(*cv.bbox(t), fill=C["board"], width=0), t)
        for hp in M.linked():                         # moved along: not draggable
            hx, hy = SX(hp[0]), SY(hp[1])
            cv.create_polygon(hx, hy - 6, hx + 6, hy, hx, hy + 6, hx - 6, hy, fill=C["piece"], outline=C["accent"], width=2)
        if self.hover is not None and self.drag is None:
            x_, y_ = SX(self.hover[4][0]), SY(self.hover[4][1])
            cv.create_oval(x_ - 6, y_ - 6, x_ + 6, y_ + 6, outline=C["accent"], width=2)
        self.show_light()
        self.show_spot()
        self.show_ghost()

    def show_grips(self, k, off):
        """What the size of the selected pocket or button is pulled by, the knob that turns it, and the bag behind an opening."""
        cv, C, M = self.cv, self.C, self.M
        bag = M.behind(k)
        if bag is not None:
            cv.create_line(self.flat(bag, off), fill=C["accent"], dash=(2, 4))
        r, s = max(5, self.S(5)), M.shape(k)
        for g in M.grips(k, self.w.scale / self.z):
            x, y = self.flat([g["at"]], off)
            if g["do"] == "turn":
                x0, y0 = self.flat([g["root"]], off)
                cv.create_line(x0, y0, x, y, fill=C["accent"], width=2)
                cv.create_oval(x - r - 1, y - r - 1, x + r + 1, y + r + 1, fill=C["piece"], outline=C["accent"], width=2)
            else:                                             # (as it lies)
                u, v = parts.axes(s if s["part"] not in designer.SMALL else {})
                a, b = (r + 3, r - 2) if g["do"] == "deep" else (r, r)
                cv.create_polygon([c for i, j in ((-a, -b), (a, -b), (a, b), (-a, b)) for c in np.array([x, y]) + u * i + v * j], fill=C["piece"], outline=C["accent"], width=2)

    def grip_at(self, x, y):
        """The grip of the selected pocket or button under a place of the board, or None."""
        M, k = self.M, self.M.sel
        off = M.pos.get(M.edits[k]["piece"]) if k is not None and k < len(M.edits) else None
        if off is None:
            return None
        near = [(math.hypot(*(np.array(self.flat([g["at"]], off)) - [x, y])), i, g) for i, g in enumerate(M.grips(k, self.w.scale / self.z))]
        best = min(near, key=lambda q: q[:2], default=None)
        return best[2] if best is not None and best[0] <= max(PICK_PX, self.S(PICK_PX)) else None

    def over_grip(self, e):
        """The mouse is over a grip of what is selected: what it does. True when it is."""
        g = self.grip_at(e.x, e.y)
        if g is None:
            return False
        self.w.light(None)
        self.w.body.point(None)
        self.w.status(GRIPS[g["do"]])
        self.w.cursor(self.cv, "exchange" if g["do"] == "turn" else "sizing")
        if self.hover is not None or self.hover_mark is not None:
            self.hover = self.hover_mark = None
            self.redraw()
        return True

    def show_light(self):
        """The edge or corner under the mouse, here or on the body: what a pull would take hold of."""
        cv, h = self.cv, self.w.lit
        cv.delete("lit")
        if h is None or h["piece"] not in self.M.pos or self.drag is not None:
            return
        off = self.M.pos[h["piece"]]
        for q in h["lines"]:
            cv.create_line(self.flat(q, off), fill=self.C["accent"], width=5 if h["kind"] == "edge" else 3, capstyle="round", tags="lit")
        if h["kind"] == "corner":
            x_, y_ = self.flat(h["lines"][0][:1], off)
            cv.create_rectangle(x_ - 6, y_ - 6, x_ + 6, y_ + 6, fill=self.C["accent"], outline=self.C["piece"], width=2, tags="lit")

    def show_ghost(self):
        """What is being dragged from the tray, at its true size where it would go."""
        cv, g = self.cv, self.w.ghost
        cv.delete("ghost")
        if g is None or g["e"]["piece"] not in self.M.pos:
            return
        for q, _ in parts.outline(g["e"]):
            cv.create_line(self.flat(q, self.M.pos[g["e"]["piece"]]), fill=GOOD if g["why"] is None else self.C["warn"], width=3, tags="ghost")

    def spot_at(self, x, y):
        """(piece name, place on it, None) under a place of the board, or None."""
        at = self.piece_at(self.WX(x), self.WY(y))
        return None if at is None else (at[0].name, np.array(at[1], float), None)

    def show_spot(self):
        """Where the mouse is on the body, on the flat piece."""
        self.cv.delete("spot")
        if self.spot is None or self.spot[0] not in self.M.pos:
            return
        p = np.asarray(self.spot[1]) + self.M.pos[self.spot[0]]
        x_, y_ = self.SX(p[0]), self.SY(p[1])
        for a, b in (((-9, 0), (9, 0)), ((0, -9), (0, 9))):
            self.cv.create_line(x_ + a[0], y_ + a[1], x_ + b[0], y_ + b[1], fill=self.C["accent"], width=2, tags="spot")

    def point(self, spot):
        if spot is None and self.spot is None:
            return
        self.spot = spot
        self.show_spot()

    def piece_at(self, wx, wy):
        for pc in self.M.G.pieces:
            x, y = wx - self.M.pos[pc.name][0], wy - self.M.pos[pc.name][1]
            bx0, bx1, by0, by1 = pc.bbox
            if bx0 <= x <= bx1 and by0 <= y <= by1:
                S = np.asarray(pc.seam, float)
                A, B = S, np.roll(S, -1, axis=0)
                cross = (A[:, 1] > y) != (B[:, 1] > y)
                xs = A[cross, 0] + (y - A[cross, 1]) * (B[cross, 0] - A[cross, 0]) / (B[cross, 1] - A[cross, 1])
                if (xs > x).sum() % 2:
                    return pc, (x, y)
        return None

    def edge_at(self, x, y):
        """The whole edge or corner under a place of the board (designer.edge_under), or None."""
        M, wx, wy, best = self.M, self.WX(x), self.WY(y), None
        px, on = self.S(1.0) if self.S(1.0) > 1 else 1.0, self.piece_at(wx, wy)
        for pc in M.G.pieces if on is None else on[:1]:       # (on a piece: its own edges, not those of the one beside it)
            o, (x0, x1, y0, y1) = M.pos[pc.name], pc.bbox
            far = EDGE_PX * px / self.z
            if not (x0 - far <= wx - o[0] <= x1 + far and y0 - far <= wy - o[1] <= y1 + far):
                continue
            h = M.edge_under(pc.name, wx - o[0], wy - o[1], far, CORNER_PX * px / self.z)
            if h is not None:
                q = np.vstack(h["lines"]) + o
                d = float(np.hypot(*(q - [wx, wy]).T).min())
                if best is None or d < best[0]:
                    best = (d, h)
        return None if best is None else best[1]

    def on_move(self, e):
        M, wx, wy = self.M, self.WX(e.x), self.WY(e.y)
        if self.over_grip(e):
            return
        if self.w.takes_whole(e):
            return self.over_edge(e)
        self.w.light(None)
        hv = M.nearest(wx, wy)
        txt = self.w.at(wx, wy)
        if hv[0] <= self.tol():
            pc, i = hv[1], hv[2]
            en = pc.edges[i]
            self.hover = hv
            if en:
                Lm = pc.edge_len(en)
                txt += "     %s — %s: %.0f mm (%.1f in), seam allowance %.0f mm" % (pc.ref, en, Lm, Lm / 25.4, pc.sa[i])
            else:
                txt += "     %s" % pc.ref
        else:
            self.hover = None
        self.hover_mark = None if self.hover is not None else M.mark_at(wx, wy, alone=bool(e.state & CTRL))
        if self.hover_mark is not None:
            txt += "     " + self.w.say_mark(*self.hover_mark)
        self.w.status(txt)
        self.redraw()
        self.cv.configure(cursor="crosshair")
        if self.hover is not None:
            self.w.body.point((hv[1].name, np.asarray(hv[4]) - M.pos[hv[1].name]))
        else:
            at = self.piece_at(wx, wy)
            self.w.body.point(None if at is None else (at[0].name, at[1]))

    def over_edge(self, e):
        """The mouse moves over the board, and a pull would take a whole edge: that one lights up, here and on the body."""
        M, wx, wy = self.M, self.WX(e.x), self.WY(e.y)
        old, self.hover = (self.hover, self.hover_mark), None
        self.hover_mark, k = M.mark_at(wx, wy, alone=bool(e.state & CTRL)), M.pick(wx, wy, self.tol())
        hit = None if self.hover_mark is not None or k is not None else self.edge_at(e.x, e.y)
        txt = self.w.at(wx, wy)
        if k is not None:
            txt = self.w.say_edit(k)
        elif self.hover_mark is not None:
            txt = self.w.say_mark(*self.hover_mark)
        elif hit is not None:
            txt = self.w.say_hit(hit)
        elif self.piece_at(wx, wy) is not None:
            txt += "     %s: drag it to move the piece on the board" % self.piece_at(wx, wy)[0].ref
        self.w.status(txt)
        self.w.light(hit if hit is not None and hit["kind"] != "fold" else None)
        self.cv.configure(cursor="hand2" if self.hover_mark is not None or k is not None or self.w.lit is not None else "crosshair")
        if (old[0], old[1] and old[1][1:]) != (None, self.hover_mark and self.hover_mark[1:]):
            self.redraw()
        at = self.piece_at(wx, wy)
        self.w.body.point(None if at is None or self.w.lit is not None else (at[0].name, at[1]))

    def on_press(self, e):
        self.cv.focus_set()
        M, wx, wy = self.M, self.WX(e.x), self.WY(e.y)
        self.w.grabbed()
        g = self.grip_at(e.x, e.y)
        if g is not None:
            self.drag, self.grip = M.sel, g
            M.take_grip(M.sel, g, [wx, wy] - M.pos[M.edits[M.sel]["piece"]])
            return
        k, alone = M.pick(wx, wy, self.tol()), bool(e.state & CTRL)
        if k is not None and design.is_whole(M.edits[k]) and not self.w.takes_whole(e):
            k = None                                          # only a part of the edge is wanted: a point of its own
        if k is None:
            hit = M.mark_at(wx, wy, alone=alone)
            if hit is not None:
                k = M.mark_edit(*hit)
        if k is None and self.w.takes_whole(e):
            hit = self.edge_at(e.x, e.y)
            if hit is not None and hit["kind"] == "fold":
                self.w.status(FOLD)
            elif hit is not None:
                k = M.grab_edge(hit, self.w.panel.pull if self.w.on_seam(hit) else "fit")
        elif k is None:
            hv = M.nearest(wx, wy)
            if hv[0] <= self.tol():
                move = self.w.panel.pull if M.is_seam(hv[1], hv[2]) else "fit"
                k = M.add_point(hv[1], hv[2], hv[3], self.w.panel.reach(), move=move)
        if k is None:
            hit = M.mark_at(wx, wy, self.tol(), alone)
            if hit is not None:
                k = M.mark_edit(*hit)
        if k is None:
            if M.tidy():
                M.build()
            M.sel = None
            at = self.piece_at(wx, wy)
            if at is None:
                self.pan = (e.x, e.y, self.px, self.py)
            else:                                             # the inside of a piece: it is moved about on the board
                self.hold = (at[0].name, np.array([wx, wy]) - M.pos[at[0].name], np.array(M.pos[at[0].name]))
                self.cv.configure(cursor="fleur")
            self.w.update()
            return
        M.sel = k
        self.w.light(None)
        M.start_drag(k, wx, wy)
        if design.is_whole(M.edits[k]) and M.edits[k]["grab"] == "edge":
            own = [q for q in M.moved_lines(k)[:1] if q[0] == M.edits[k]["piece"]]
            got = M.edge_of(k)
            if own or got is not None:
                name = M.edits[k]["piece"]
                self.reins = (name, own[0][1] if own else np.asarray(M.piece(name).seam, float)[got[1].spans[got[2]]], e.x, e.y)
        self.drag = k
        self.w.take_part(k, [wx, wy] - M.pos[M.edits[k]["piece"]] if M.edits[k]["piece"] in M.pos else None)
        self.w.update()

    def follow(self, e):
        """The edge that is pulled goes with the mouse at once; the redrafted pieces come a moment later."""
        name, q, x, y = self.reins
        d = np.array([(e.x - x) / self.z, (e.y - y) / self.z])
        n = self.M.across(self.drag)
        self.cv.delete("reins")
        self.cv.create_line(self.flat(q + (d if n is None else n * float(d @ n)), self.M.pos[name]), fill=self.C["accent"], width=2, dash=(6, 3), tags="reins")

    def on_drag(self, e):
        if self.drag is not None:
            if self.reins is not None:
                self.follow(e)
            self.w.soon(lambda: self.dragged(e))
        elif self.hold is not None and self.M.piece(self.hold[0]) is not None:
            X, Y = self.cv.winfo_rootx() + e.x, self.cv.winfo_rooty() + e.y
            self.M.pos[self.hold[0]] = np.array([self.WX(e.x), self.WY(e.y)]) - self.hold[1]
            self.w.away(self.hold[0], self.w.tray.under(X, Y))
            self.redraw()
        elif self.pan is not None:
            x0, y0, px, py = self.pan
            self.px, self.py = px + e.x - x0, py + e.y - y0
            self.redraw()

    def dragged(self, e):
        if self.drag is None:
            return
        M, k = self.M, self.drag
        if self.grip is not None:
            return self.w.pull_grip(k, [self.WX(e.x), self.WY(e.y)] - M.pos[M.edits[k]["piece"]], e)
        if design.is_part(M.edits[k]):
            return self.w.carry(k, self.w.spot_under(self.cv, e.x, e.y), free=bool(e.state & ALT))
        M.drag_to(k, self.WX(e.x), self.WY(e.y), snap=0 if (e.state & ALT) else 1.0)
        if not self.w.leaving(k, self.w.spot_under(self.cv, e.x, e.y)):
            self.w.status(self.w.words(k))
        self.w.update(pulling=True)

    def on_release(self, e):
        self.w.now()
        held = self.hold
        k, self.drag, self.pan, self.grip, self.hold, self.reins = self.drag, None, None, None, None, None
        self.cv.configure(cursor="crosshair")
        if held is not None and self.w.tray.under(self.cv.winfo_rootx() + e.x, self.cv.winfo_rooty() + e.y):
            if not self.w.left() and held[0] in self.M.pos:
                self.M.pos[held[0]] = held[2]                 # it belongs to the garment: back to its place on the board
                self.redraw()
            return
        if not self.w.let_go(k):
            self.w.settle(k)

    def on_wheel(self, e):
        up = getattr(e, "delta", 0) > 0 or getattr(e, "num", 0) == 4
        if self.w.spin(up, e):
            return
        f = 1.15 if up else 1 / 1.15
        z = max(0.05, min(8.0, self.z * f))
        wx, wy = self.WX(e.x), self.WY(e.y)
        self.z, self.px, self.py = z, e.x - wx * z, e.y - wy * z
        self.redraw()


# ------------------------------------------------------------------ the garment on the body

class Body(Part):
    """What the window shows, sewn on the person. Edits made here go through the model like the board's."""

    def __init__(self, w, parent, live=True):
        super().__init__(w)
        import pane3d
        self.pane3d = pane3d
        self.pane = p = pane3d.Pane(parent, self.C, self.S, UIF, dark=w.dark)
        self.frame = p.frame
        self.worker, self.trim, self.trim_of, self.asked, self.grab, self.spot, self.failed = None, None, None, None, None, None, None
        p.on_press, p.on_drag, p.on_release, p.on_hover, p.on_double, p.on_wheel = self.press, self.dragged, self.release, self.hover, self.double, w.spin
        w.edit_keys(p.cv)
        old = p.set_mode
        p.set_mode = lambda m: (old(m), self.refresh())
        for (group, text), chip in p.chips.items():
            if group == "mode":
                for ev in ("<Button-1>", "<Return>", "<space>"):
                    chip.bind(ev, lambda e, v=pane3d.MODES[text]: p.set_mode(v))
        self.order()
        if live:
            try:
                import live as live_
                self.worker = live_.Worker(self.M.m)
                p.say("Getting the body ready…")
                self._after = w.win.after(30, self.poll)
            except Exception as ex:                          # noqa: BLE001 - the window works without it
                p.say("No 3D view: %s" % ex, warn=True)

    def order(self):
        """One colour a piece, in the order of the pieces."""
        self.pane.order = {pc.name: i for i, pc in enumerate(self.M.G.pieces)}

    def colour_of(self, name):
        """The colour a piece has on the body, None for one that is not shown there."""
        c = self.pane.cloth
        if c is None or c.key != self.M.key or not any(p["name"] == name for p in c.panels):
            return None
        return self.pane.colour_of(name)

    def new_person(self):
        """Other measurements: another body, and the garment is sewn anew on it."""
        if self.worker is not None:
            import live
            self.worker.close()
            self.worker, self.asked = live.Worker(self.M.m), None
            self.pane.clear()
            self.pane.say("Getting the body ready…")

    # ---- the drape
    def ask(self):
        """Drape the design as shown now, if it is not the one asked for last."""
        if self.worker is None:
            return
        cfg = self.M.live_cfg()
        now = (self.M.key, repr((self.M.options, [e for e in self.M.edits if not design.is_mark(e)], self.M.link, cfg.get("adjust_garment"),
                                 cfg.get("fit"), cfg.get("adjust"))))
        if now != self.asked:
            if self.asked is None or self.asked[0] != now[0]:
                self.pane.clear()
                self.order()
                self.pane.say("Sewing…")
            self.asked = now
            self.id = self.worker.show(self.M.key, cfg)

    def poll(self):
        if not self.w.win.winfo_exists():
            return
        got = self.worker.poll()
        for k, s in enumerate(got):
            if s["what"] == "body":
                self.pane.set_body(s)
                if self.pane.cloth is None:
                    self.pane.say("Sewing…")
            elif s["what"] == "busy":
                self.pane.say("Sewing it anew…")
            elif s["what"] == "failed":
                if s["id"] in (0, getattr(self, "id", 0)):
                    self.failed = s["why"]
                    self.pane.clear()
                    self.pane.say("No 3D view of this one: %s" % s["why"], warn=True)
                    self.w.board.redraw()
            elif s["what"] == "moved" and any(n["what"] in ("moved", "scene") for n in got[k + 1:]):
                continue                                      # a newer picture is here already
            else:
                self.failed = None
                first = self.pane.cloth is None
                self.pane.show(s)
                state = s["state"]
                self.pane.say({"sewing": "Sewing…", "hanging": "Hanging…", "settling": "Settling…"}.get(state, ""))
                if state == "settled" and s.get("problems"):
                    self.pane.say("Check: " + "; ".join(s["problems"]) + ".", warn=True)
                self.refresh()
                if first:
                    self.w.board.redraw()
        self._after = self.w.win.after(25, self.poll)

    # ---- pockets, handles, the place pointed at
    def refresh(self, pulling=False):
        """After the model or the cloth changed: what is painted on it, and the handles. pulling: a seam is
        being pulled; pockets and buttons catch up when it is let go."""
        if self.trim_of is not self.M.G and not (pulling and self.trim is not None):
            import trim3d
            self.trim, self.trim_of = trim3d.Trim(self.M.G), self.M.G
        import sewn
        self.pane.trust = sewn.checked(self.M.raw, self.M.key)
        c = self.pane.cloth
        if c is not None and self.trim is not None:           # pockets are painted on, linings and facings can be seen under Inside
            c.alias = {n: s for n, s, _ in self.trim.inner}
            drawn = any(s.kind in ("patch", "flap", "welt") for s in self.trim.shapes)
            under = [w for w, k in (("lining", "LINING"), ("facings", "FACING")) if any(k in n for n in c.alias)]
            under += [w for w in c.left_out if w.startswith("fly") and self.trim.fly]
            left = [w for w in c.left_out if w not in under and (w != "pockets" or not drawn)]
            self.pane.left_out = left + (["%s (press Inside)" % ", ".join(under)] if under and self.pane.mode != "inside" else [])
        self.repaint()

    def repaint(self):
        c, M = self.pane.cloth, self.M
        if c is None or c.key != M.key or self.trim is None:
            self.pane.paint([])
            return
        chosen, bag = set(), []
        if M.sel is not None and M.sel < len(M.edits) and design.is_mark(M.edits[M.sel]):
            e = M.edits[M.sel]
            chosen = {(e["piece"], e["mark"])} | {(p, f) for (p, f), of in M.G.flap_of.items() if (p, of) == (e["piece"], e["mark"])}
            q = M.behind(M.sel)
            if q is not None:
                bag = self.line_on(c, e["piece"], q, self.accent(), 1.5, worn=self._worn(M.sel))
        if self.pane.mode == "inside":
            items = self.trim.inside_items(c, self.pane.colour_of) + bag
        else:
            items = self.trim.items(c, self.pane.colour_of, fills=self.pane.mode == "fabric", chosen=chosen) + bag
        items += self.seam_now(c) + self.lit_now(c) + self.ghost_now(c)
        self.pane.paint(items)
        self.handles()

    def ghost_now(self, c):
        """What is being dragged from the tray, on the cloth where it would go."""
        g = self.w.ghost
        if g is None:
            return []
        out, x0 = [], None
        pc = self.M.piece(g["e"]["piece"])
        if pc is not None and parts.centred(pc, g["e"]):
            x0 = parts.fold_x(pc)
        for q, _ in parts.outline(g["e"]):
            q = self.pane3d.dense(q, 8.0)
            for k, h in c.from_draft(g["e"]["piece"], q if x0 is None else np.maximum(q, [x0, -1e9]), None if g["e"]["side"] == "both" else g["e"]["side"]):
                P, N = c.on_body(k, h)
                out.append(self.pane3d.ribbon(P, N, 4.0, 4.0) + ((0.12, 0.56, 0.24) if g["why"] is None else (0.85, 0.19, 0.15),))
        return out

    def spot_at(self, x, y):
        """(piece name, place on the drafted piece, side of the body) under a place of the view, or None."""
        c = self.pane.cloth
        if c is None or c.key != self.M.key or self.w.shown != "body":
            return None
        hit = self.near(x, y, self.pane.at(x, y))
        if hit is None:
            return None
        name, q, panel = self.place(hit)
        p = c.panels[panel]
        worn = p["worn"] if not p["whole"] else "left" if c._side_of(panel, [hit["flat"]]) > 0 else "right"
        return name, np.array(q, float), worn

    def accent(self):
        return tuple(int(self.C["accent"][k:k + 2], 16) / 255.0 for k in (1, 3, 5))

    def _worn(self, k):
        """The one side of the body that part k is on, or None for both."""
        e = self.M.edits[k]
        return e["side"] if design.is_part(e) and e["side"] != "both" and not parts.centred(self.M.piece(e["piece"]), e) else None

    def line_on(self, c, name, q, colour, wide=4.0, lift=3.0, worn=None):
        """A line of a piece, painted on the cloth."""
        out = []
        for k, h in c.from_draft(name, self.pane3d.dense(q, 12.0), worn):
            P, N = c.on_body(k, h)
            out.append(self.pane3d.ribbon(P, N, wide, lift) + (colour,))
        return out

    def lit_now(self, c):
        """The edge or corner under the mouse, here or on the board."""
        h = self.w.lit
        if h is None or self.grab is not None or self.w.board.drag is not None or self.M.piece(h["piece"]) is None:
            return []
        return [t for q in h["lines"] for t in self.line_on(c, h["piece"], q, self.accent(), 7.0)]

    def seam_now(self, c):
        """While a seam is pulled, where it runs now: at once, before the cloth has settled."""
        name, edge = (self.grab["piece"], self.grab["edge"]) if self.grab is not None else (None, None)
        k = self.w.board.drag if self.grab is None else self.grab["k"]
        if k is not None and k < len(self.M.edits) and design.is_whole(self.M.edits[k]):
            return [t for name_, q, all_ in self.M.moved_lines(k) if all_ or self.M.edits[k]["grab"] == "corner"
                    for t in self.line_on(c, name_, q, (0.95, 0.62, 0.15))]
        k = self.w.board.drag
        if name is None and k is not None and not design.is_mark(self.M.edits[k]):
            p_, i = self.M._index(self.M.edits[k])            # pulled on the board
            if i is not None:
                name, edge = p_.name, p_.edges[i] or p_.edges[i - 1]
        if name is None or edge is None:
            return []
        out = []
        pc = self.M.piece(name)
        if pc is None:
            return []
        for run in pc.edge_runs(edge):
            q = self.pane3d.dense(run, 12.0)
            for k, h in c.from_draft(pc.name, q):
                P, N = c.on_body(k, h)
                out.append(self.pane3d.ribbon(P, N, 4.0, 3.0) + ((0.95, 0.62, 0.15),))
        return out

    def handles(self):
        c, M, out = self.pane.cloth, self.M, []
        if c is None or c.key != M.key:
            self.pane.handles = []
            return

        def put(name, q, **kw):
            for k, h in c.from_draft(name, [q]):
                P, N = c.on_body(k, h)
                out.append(dict(at=(P + N * 2.0)[0], **kw))
        for k, e in enumerate(M.edits):
            hp = M.handle_pos(k) if k == M.sel or not design.is_part(e) else None
            if hp is not None:
                put(e["piece"], hp - M.pos[e["piece"]], kind="mark" if design.is_mark(e) else "point", chosen=k == M.sel, edit=k,
                    text=self.w.words(k) if k == M.sel and not design.is_mark(e) else None)
                box = M.mark_frame(M.piece(e["piece"]), e["mark"]) if k == M.sel and design.is_mark(e) else None
                if box is not None:                           # (its size in words, under it)
                    low = box - M.pos[e["piece"]]
                    put(e["piece"], (low[2] + low[3]) / 2, kind="text", text=self.w.tag(k))
        self.put_grips(c, out)
        for e in M.G.design_linked:
            pc, i = M._index(e)
            if pc is not None and i is not None:
                put(pc.name, pc.seam[i], kind="linked")
        if self.spot is not None:
            put(self.spot[0], self.spot[1], kind="point")
        self.pane.handles = out

    def put_grips(self, c, out):
        """The grips of what is selected, on every copy of its piece: on the cloth, and the knob that turns it a little above it."""
        M, k, cam = self.M, self.M.sel, self.pane.cam
        s = M.shape(k) if k is not None and k < len(M.edits) else None
        if s is None:
            return
        size, worn = (max(1, self.pane.cv.winfo_width()), max(1, self.pane.cv.winfo_height())), self._worn(k)
        for i, (panel, h) in enumerate(c.from_draft(s["piece"], [s["at"]], worn)):
            px = self.w.scale * self.pane.mm(float(cam.project(c.on_body(panel, h)[0], *size)[1][0]))
            there = lambda *q: c.on_body(panel, c.from_draft(s["piece"], q, worn)[i][1])
            for g in M.grips(k, px):
                own = dict(edit=k, grip=g, copy=i, worn=worn)
                if g["do"] != "turn":
                    P, N = there(g["at"])
                    out.append(dict(own, kind="grip", at=P[0] + N[0] * 2.0))
                    continue
                far = math.hypot(*(g["at"] - g["root"]))      # straight on from the pocket's upper edge, on the cloth or beside it
                P, N = there(g["root"], g["root"] + (g["at"] - g["root"]) * 12.0 / far)
                up = (P[1] - P[0]) / max(float(np.linalg.norm(P[1] - P[0])), 1e-9)
                out.append(dict(own, kind="knob", at=P[0] + up * far + N[0] * 8.0, stem=P[0] + N[0] * 2.0))

    def take_grip(self, h, e):
        """A grip on the body is taken hold of. The mouse's place on the flat piece is reckoned from the grip, for the knob from
        the middle of what it turns."""
        M, c, g, k = self.M, self.pane.cloth, h["grip"], h["edit"]
        s = M.shape(k)
        base = g["at"] if g["do"] != "turn" else parts.put(s, s["at"], parts.middle(s))[0]
        panel, q = c.from_draft(s["piece"], [base], h["worn"])[h["copy"]]
        X = c.on_body(panel, q)[0][0]
        x, y = self.pane.cam.project(X, self.pane.cv.winfo_width(), self.pane.cv.winfo_height())[0][0]
        p = c.panels[panel]
        self.grab = dict(fresh=False, k=k, piece=s["piece"], panel=panel, flat=q[0], at=X, x=x, y=y, base=base, grip=g, mark=True, edge=None,
                         side=p["worn"] if not p["whole"] else "left" if c._side_of(panel, q) > 0 else "right")
        M.take_grip(k, g, self.grip_place(e))

    def grip_place(self, e):
        """Where the mouse is on the flat piece whose grip is held: under it, or past the cloth straight on."""
        g = self.grab
        at = self.w.spot_under(self.pane.cv, e.x, e.y) if g["grip"]["do"] != "turn" else None
        return at[1] if at is not None and at[0] == g["piece"] and at[2] == g["side"] else g["base"] + self.pull(e)[0]

    def point(self, spot):
        """The place under the mouse on the board (piece, place on it), shown on the body."""
        if spot is None and self.spot is None:
            return
        self.spot = spot
        self.handles()
        self.pane._over()

    # ---- the mouse on the body
    def place(self, hit):
        """(piece name, place on the drafted piece, panel) of at()'s answer. Under Inside it is the lining or facing there: it lies on the
        same lines as the cloth, so everything else goes on as with the cloth itself."""
        c = self.pane.cloth
        q = c.to_draft(hit["panel"], hit["flat"])[0]
        name = c.panels[hit["panel"]]["name"]
        if self.pane.mode == "inside" and self.trim is not None:
            inner = self.trim.behind(name, q)
            name = inner if inner is not None and self.M.piece(inner) is not None else name
        return name, q, hit["panel"]

    def near(self, x, y, hit):
        """at(), or the nearest cloth within a few pixels (a hem is grabbed from just beside it)."""
        if hit is not None or self.pane.cloth is None or self.pane.photo is None:
            return hit
        r = self.S(7)
        v = self.pane.r.under(x, y, r)
        j, i = np.where(v[..., 0] > 0.5)
        if not len(i):
            return None
        k = int(np.argmin((i - r) ** 2 + (j - r) ** 2))
        return self.pane.at(x + i[k] - r, y + j[k] - r)

    def hover(self, hit, e):
        M, c = self.M, self.pane.cloth
        if c is None or c.key != M.key:
            return
        h = self.handle_at(e.x, e.y)
        if h is not None and h.get("grip"):
            self.w.light(None)
            self.w.board.point(None)
            self.w.status(GRIPS[h["grip"]["do"]])
            return self.w.cursor(self.pane.cv, "exchange" if h["grip"]["do"] == "turn" else "sizing")
        hit = self.near(e.x, e.y, hit)
        if hit is None:
            self.w.board.point(None)
            self.pane.cv.configure(cursor="")
            return
        name, q, _ = self.place(hit)
        self.w.board.point((name, q))
        pc = M.piece(name)
        if pc is None:
            return
        txt, cur, lit = "%s, %s" % (pc.ref, "behind the %s" % c.alias[name].lower() if name in c.alias else "on the body"), "", None
        if self.pane.mode != "inside" or name in c.alias:
            if M.without(name)[0] is not None:
                txt += ": drag it off the garment to take it off"
        whole = self.w.takes_whole(e)
        s = None if whole else M.seam_at(name, q[0], q[1], self.S(PICK_PX) * hit["mm"])
        mark = M.mark_at(*(q + M.pos[name]), alone=bool(e.state & CTRL))
        if whole and mark is None and h is None:
            lit = self.edge_at(name, q, hit)
        if lit is not None:
            txt, cur = self.w.say_hit(lit, True), "" if lit["kind"] == "fold" else "hand2"
            lit = None if lit["kind"] == "fold" else lit
        self.w.light(lit)
        if h is not None:
            txt, cur = self.w.say_edit(h["edit"]), "hand2"
        elif mark is not None and mark[0] is pc:
            txt, cur = self.w.say_mark(*mark), "hand2"
        elif s is not None:
            en = pc.edges[s[0]]
            txt = "%s — %s: %s" % (pc.ref, en or "edge", "pull it along the cloth to move the seam, away from the body to let out"
                                   if M.is_seam(pc, s[0]) else "pull it to reshape it")
            cur = "hand2"
        self.w.status(txt)
        self.pane.cv.configure(cursor=cur)

    def edge_at(self, name, q, hit):
        """The whole edge or corner of a piece near place q of it (hit: pane.at's answer), or None."""
        px = self.S(1.0) if self.S(1.0) > 1 else 1.0
        return self.M.edge_under(name, q[0], q[1], EDGE_PX * px * hit["mm"], CORNER_PX * px * hit["mm"])

    def handle_at(self, x, y):
        """The handle (handles()) under a place of the view, or None."""
        best = None
        for h in self.pane.handles:
            if h.get("edit") is None:
                continue
            xy, z = self.pane.cam.project(h["at"], self.pane.cv.winfo_width(), self.pane.cv.winfo_height())
            d = math.hypot(xy[0, 0] - x, xy[0, 1] - y)
            slack = self.pane3d.KNOB_OFF if h["kind"] == "knob" else 14.0
            if d <= self.S(PICK_PX) and self.pane.seen(xy[0, 0], xy[0, 1], z[0], slack) and (best is None or d < best[0]):
                best = (d, h)
        return None if best is None else best[1]

    def press(self, hit, e):
        """True when something was grabbed; else the drag turns the body."""
        M, c = self.M, self.pane.cloth
        if c is None or c.key != M.key:
            return False
        h = self.handle_at(e.x, e.y)
        if h is not None and h.get("grip"):                   # (the knob may stand beside the cloth)
            self.w.grabbed()
            self.take_grip(h, e)
            return True
        hit = self.near(e.x, e.y, hit)
        if hit is None:
            return False
        name, q, panel = self.place(hit)
        pc = M.piece(name)
        if pc is None:
            return False
        off, k, edge, seam = M.pos[name], None, None, False
        self.w.grabbed()
        if h is not None and M.edits[h["edit"]]["piece"] == name:
            k = h["edit"]
        if k is None:
            mark = M.mark_at(*(q + off), alone=bool(e.state & CTRL))
            if mark is not None and mark[0] is pc:
                k = M.mark_edit(*mark)
        s = None
        if k is None and self.w.takes_whole(e):
            lit = self.edge_at(name, q, hit)
            if lit is not None and lit["kind"] == "fold":
                self.w.status(FOLD)
            elif lit is not None:
                seam = self.w.on_seam(lit)
                k = M.grab_edge(lit, self.w.panel.pull if seam else "fit")
        elif k is None:
            s = M.seam_at(name, q[0], q[1], self.S(PICK_PX) * hit["mm"])
        if k is None and s is not None:
            seam = M.is_seam(pc, s[0])
            k = M.add_point(pc, s[0], s[1], self.w.panel.reach(), move=self.w.panel.pull if seam else "fit")
        if k is None:
            if M.without(name)[0] is None:
                return False                                  # the drag turns the body
            self.grab = dict(piece_off=name, piece=name, edge=None, k=None, mark=False, fresh=False)
            self.w.status("%s: drag it off the garment to remove it." % name.capitalize())
            return True
        M.sel = k
        self.w.light(None)
        e0 = M.edits[k]
        if design.is_whole(e0):
            seam = seam or self.w.on_seam(dict(piece=name, names=(), k=(M.edge_of(k) or (0, 0, None))[2]))
        elif not design.is_mark(e0):
            pc, i = M._index(e0)
            edge = pc.edges[i] or pc.edges[i - 1]
            seam = M.is_seam(pc, i) or M.is_seam(pc, i - 1)
        hp = M.handle_pos(k)
        fresh = getattr(M, "_just_made", False)
        M.start_drag(k, *hp)
        self.w.take_part(k, q)
        X = c.on_body(panel, [hit["flat"]])[0][0]
        self.grab = dict(fresh=fresh, k=k, piece=e0["piece"], panel=panel, flat=np.array(hit["flat"]), at=X, x=e.x, y=e.y, from_=np.array(hp, float),
                         edge=edge, seam=seam, way=None, mark=design.is_mark(e0))
        self.w.update()
        return True

    def pull(self, e):
        """How far the mouse has pulled, on the drafted piece: (the move along the cloth, how far off the body)."""
        g, c = self.grab, self.pane.cloth
        move = self.pane.cam.shift(g["at"], e.x - g["x"], e.y - g["y"], max(1, self.pane.cv.winfo_height()))
        d, out = c.pull(g["panel"], [g["flat"]], move)
        q = c.to_draft(g["panel"], np.vstack([g["flat"], g["flat"] + d]))
        if c.panels[g["panel"]]["whole"]:                     # both ends on the half that was grabbed
            f = c.from_draft(g["piece"], q[:1])
            half = int(np.argmin([np.hypot(*(h[0] - g["flat"])) for _, h in f]))
            back = lambda v: v if half == 0 else c._over_fold(c.panels[g["panel"]], v)
            q = back(np.vstack([g["flat"], g["flat"] + d]))
        return q[1] - q[0], out

    def dragged(self, e):
        if self.grab is not None:
            self.w.soon(lambda: self.pulled(e))

    def pulled(self, e):
        g, M = self.grab, self.M
        if g is None:
            return
        if g.get("piece_off"):
            return self.w.away(g["piece_off"], self.w.spot_under(self.pane.cv, e.x, e.y) is None)
        if g.get("grip"):
            return self.w.pull_grip(g["k"], self.grip_place(e), e)
        if design.is_part(M.edits[g["k"]]):
            return self.w.carry(g["k"], self.w.spot_under(self.pane.cv, e.x, e.y), free=bool(e.state & ALT))
        d, out = self.pull(e)
        if not g["mark"]:
            n = M.outward(g["k"])
            if g["seam"]:
                # along the cloth: the seam moves; away from the body or toward it: let out, take in
                if g["way"] is None and math.hypot(e.x - g["x"], e.y - g["y"]) >= self.S(6):
                    g["way"] = "fit" if abs(out) > abs(float(d @ n)) else "line"
                if g["way"] is None:
                    return
                way = {"fit": "line", "line": "fit"}[g["way"]] if e.state & SHIFT else g["way"]
                self.turn_to(way, g)
                if g["way"] == "fit":
                    d = n * out
            elif abs(out) > math.hypot(*d):
                d = n * out                                   # a hem or neckline pulled off the body grows outward
        to = g["from_"] + d
        M.drag_to(g["k"], to[0], to[1], snap=0 if (e.state & ALT) else 1.0)
        if not (g["mark"] and self.w.leaving(g["k"], self.w.spot_under(self.pane.cv, e.x, e.y))):
            self.w.status(self.w.words(g["k"]))
        self.w.update(pulling=not g["mark"])

    def turn_to(self, way, g):
        """The seam in hand moves as a line, or is taken in and let out."""
        M, k = self.M, g["k"]
        if M.edits[k].get("move") == way:
            return
        if design.is_whole(M.edits[k]) and design.counts(M.edits[k]) and not g.get("turned"):      # what it did before stays: this is another move
            e, got = M.edits[k], M.edge_of(k)
            if got is not None:
                k = M.grab_edge(dict(piece=e["piece"], kind=e["grab"], k=got[2], i=got[1].corner_at(np.array(e["at"])), at=e["at"],
                                     names=got[1].names[got[2]] if got[2] is not None else ()), way)
                g.update(k=k, turned=True, from_=np.array(M.handle_pos(k), float))
                M.start_drag(k, *g["from_"])
        M.edits[k]["move"] = way

    def hold_again(self, e):
        """What is held was turned under the mouse: the drag goes on from here."""
        g, hit = self.grab, self.near(e.x, e.y, self.pane.at(e.x, e.y))
        if hit is None:
            return
        hp = np.array(self.M.handle_pos(g["k"]), float)
        g.update(panel=hit["panel"], flat=np.array(hit["flat"]), at=self.pane.cloth.on_body(hit["panel"], [hit["flat"]])[0][0], x=e.x, y=e.y, from_=hp)
        self.M.start_drag(g["k"], *hp)
        self.w.take_part(g["k"], self.place(hit)[1])

    def release(self, e):
        self.w.now()
        g, self.grab = self.grab, None
        if g is not None and g.get("piece_off"):
            self.w.left()
            return
        if g is not None and g["mark"] and self.w.let_go(g["k"]):
            return
        if g is not None and g["fresh"] and not design.is_whole(self.M.edits[g["k"]]) and not g["mark"]:
            self.M.drop_if_still(g["k"])                      # a seam that was only touched (a whole edge or a pocket stays chosen: for a number)
        self.w.settle(g["k"] if g is not None else None)

    def double(self, hit, e):
        """A piece double-clicked on the body is brought to the middle of the board."""
        if hit is None or self.pane.cloth is None:
            return
        pc, b = self.M.piece(self.place(hit)[0]), self.w.board
        if pc is not None:
            o, (x0, x1, y0, y1) = self.M.pos[pc.name], pc.bbox
            b.px = b.cv.winfo_width() / 2 - ((x0 + x1) / 2 + o[0]) * b.z
            b.py = b.cv.winfo_height() / 2 - ((y0 + y1) / 2 + o[1]) * b.z
            b.redraw()

    def close(self):
        if self.worker is not None:
            try:
                self.w.win.after_cancel(self._after)
            except Exception:                                 # noqa: BLE001 - it has just run
                pass
            self.worker.close()
        self.pane.close()


# ------------------------------------------------------------------ the flat sketch, the finished measurements

class Sketch(Part):
    def __init__(self, w, parent):
        super().__init__(w)
        self.cv = self.tk.Canvas(parent, bg=self.C["card"], highlightthickness=0)
        self.cv.bind("<Configure>", lambda e: self.draw())
        self.fill = {"body": self.C["piece"], "sleeve": self.C["grid"], "collar": self.C["grid2"]}

    def draw(self):
        pv, C, M = self.cv, self.C, self.M
        pv.delete("all")
        w, h = max(pv.winfo_width(), 60), max(pv.winfo_height(), 120)
        try:
            V = preview.views(M.G)
        except Exception as ex:                       # a sketch must never stop the editing
            pv.create_text(w / 2, h / 2, text="no sketch\n(%s)" % ex, fill=C["sub"], width=w - 20)
            return
        ext = [preview.extent(V[k]) for k in ("front", "back")]
        gw = max(e[2] - e[0] for e in ext) or 1.0
        gh = max(e[3] - e[1] for e in ext) or 1.0
        side = w > 1.35 * h                            # a wide pane: front and back beside each other
        cw, ch = (w / 2, h) if side else (w, (h - 16) / 2)
        z = min(max(cw - 2 * self.S(78), 0.5 * cw) / gw, (ch - 40) / gh)          # (room beside it for the ease in words)
        for n_, key in enumerate(("front", "back")):
            x0, y0, x1, y1 = ext[n_]
            left, top = (n_ * cw, 0) if side else (0, n_ * ch)
            ox = left + cw / 2 - (x0 + x1) / 2 * z
            oy = top + 24 + (ch - 30 - (y1 - y0) * z) / 2 - y0 * z
            pv.create_text(left + 8, top + 10, anchor="w", text=key.upper(), fill=C["sub"], font=(UIF, 9, "bold"))
            for kind, q, st in V[key]:
                if kind == "mark":                   # where the upper arm's ease goes, not a line
                    continue
                xy = []
                for p in q:
                    xy += [p[0] * z + ox, p[1] * z + oy]
                if kind == "fill":
                    pv.create_polygon(xy, fill=self.fill[st], outline="")
                elif kind == "dot":
                    r = max(1.5, st * z)
                    pv.create_oval(xy[0] - r, xy[1] - r, xy[0] + r, xy[1] + r, outline=C["text"])
                elif len(xy) >= 4:
                    pv.create_line(xy, fill=C["text"] if kind == "line" else C["seam"], **({"dash": (3, 2)} if kind == "dash" else {}))
            if key == "front":                       # ease at chest, waist, hip, upper arm, seat (preview.py)
                try:
                    bands = preview.ease_bands(M.G, V["front"])
                except Exception:
                    bands = []
                for b in bands:
                    yy = b["y"] * z + oy
                    for p0, p1 in b["segs"] or [((x0, b["y"]), (x1, b["y"]))]:
                        pv.create_line(p0[0] * z + ox, p0[1] * z + oy, p1[0] * z + ox, p1[1] * z + oy, fill=b["colour"], width=4)
                    left_ = b["what"] == "upper arm"      # beside the chest's words otherwise
                    t_ = pv.create_text((x0 * z + ox - 4) if left_ else (x1 * z + ox + 4), yy, anchor="e" if left_ else "w",
                                        fill=b["colour"], font=(UIF, 8, "bold"), text="%s %+.0f\n%s" % (b["what"], b["ease"], b["word"]))
                    bx = pv.bbox(t_)
                    pv.move(t_, max(0, 3 - bx[0]) - max(0, bx[2] - w + 3), 0)


class Finished(Part):
    """The finished measurements: type the one you want (IMPROVEMENTS.md, 16)."""

    def __init__(self, w, parent):
        super().__init__(w)
        self.frame = self.tk.Frame(parent, bg=self.C["card"])
        self.entries, self.now = {}, None
        self.frame.bind("<Configure>", lambda e: self.paint())      # as many side by side as there is room for

    def paint(self):
        tk, C, S, M = self.tk, self.C, self.S, self.M
        cols = max(1, min(3, self.frame.winfo_width() // S(240)))
        now = [(M.key, cols, self.w.unit)] + [(l_, "%.0f" % v, c) for l_, v, c in M.finished()]
        if now == self.now:
            return
        self.now = now
        for ch in self.frame.winfo_children():
            ch.destroy()
        self.entries.clear()
        num, unit = (lambda v: lengths.show(v, self.w.unit)), self.w.unit
        tk.Label(self.frame, text="Finished, %s (type a number and press Enter to change it for this garment only)" % unit, bg=C["card"],
                 fg=C["sub"], anchor="w", font=(UIF, 9)).grid(row=0, column=0, columnspan=6, sticky="w", pady=(S(4), 0))
        body = getattr(M.G, "body", None) or {}
        for n, (label, mm, can) in enumerate(M.finished()):
            row, col = 1 + n // cols, (n % cols) * 2
            ref = body.get("bust", body.get("chest")) if label in ("chest", "top chest", "bust") else None
            tk.Label(self.frame, text=label + (" (ease %s)" % lengths.show(mm - ref, unit, plus=True) if ref else ""), bg=C["card"], fg=C["text"] if can else C["sub"],
                     anchor="e", font=(UIF, 9)).grid(row=row, column=col, sticky="e", padx=(S(10) if col else 0, S(4)), pady=S(1))
            if can:
                e = self.ttk.Entry(self.frame, width=6, justify="right", font=(UIF, 10))
                e.insert(0, num(mm))
                e.grid(row=row, column=col + 1, sticky="w", pady=S(1))
                e.bind("<Return>", lambda ev, l_=label, e=e: self.set(l_, e))
                self.entries[label] = e
            else:
                tk.Label(self.frame, text=num(mm), bg=C["card"], fg=C["sub"], font=(UIF, 10)).grid(row=row, column=col + 1, sticky="w")

    def set(self, label, e):
        w = self.w
        was = dict((l_, v) for l_, v, _ in self.M.finished()).get(label)
        try:
            v = lengths.typed(e.get(), was, w.unit)
        except ValueError as ex:
            w.status("%s." % ex, warn=True)
            return "break"
        self.now = None                                       # (the box shows what was typed: paint it again)
        w.win.configure(cursor="watch")
        w.win.update_idletasks()
        try:
            now, note = self.M.set_finished(label, v)
        except Exception as ex:
            w.status(str(ex), warn=True)
            return "break"
        finally:
            w.win.configure(cursor="")
        w.update()
        w.status("%s is now %.0f mm (for this garment only)%s. Save to keep it." % (label, now, ("; " + note) if note else ""))
        return "break"


# ------------------------------------------------------------------ the panel on the right

class Panel(Part):
    def __init__(self, w, parent):
        super().__init__(w)
        tk, ttk, C, S, M = self.tk, self.ttk, self.C, self.S, self.M
        FS = (UIF, 10)
        self.frame = side = tk.Frame(parent, bg=C["card"], width=S(330), highlightthickness=1, highlightbackground=C["border"])
        side.pack_propagate(False)
        pad = dict(padx=S(16))
        self.pull = "line"                                  # what a pull on a seam does, on the board
        # bottom of the panel first, so it keeps its room when the window is short; the rest scrolls then
        self.L(side, "Point at a seam, a pocket or a button, flat or on the body: the line below the boards says what a pull does there. "
               "Wheel: zoom. Right-drag: pan. F: fit.", colour=C["sub"], wraplength=S(295)).pack(side="bottom", fill="x", pady=(0, S(10)), **pad)
        foot = tk.Frame(side, bg=C["card"])
        foot.pack(side="bottom", fill="x", pady=S(10), **pad)
        self.sheet, self.outer = tk.Canvas(side, bg=C["card"], highlightthickness=0), side
        self.sbar = ttk.Scrollbar(side, orient="vertical", command=self.sheet.yview)
        self.sheet.configure(yscrollcommand=self.sbar.set)
        self.sheet.pack(side="left", fill="both", expand=True)
        side = self.inner = tk.Frame(self.sheet, bg=C["card"])
        self.sheet.create_window(0, 0, anchor="nw", window=side, tags="in")
        side.bind("<Configure>", self.stretch)
        self.sheet.bind("<Configure>", self.stretch)
        w.win.bind("<MouseWheel>", self.on_wheel)
        self.L(side, "Garment", True).pack(fill="x", pady=(S(10), S(2)), **pad)
        self.gbox = ttk.Combobox(side, values=[t for _, t in w.garments], state="readonly", font=FS)
        self.gbox.set(w.titles[M.key])
        self.gbox.pack(fill="x", **pad)
        # versions of this garment's design: the one shown is the one that gets built
        self.vbox = ttk.Combobox(side, state="readonly", font=FS, width=12)      # a row of its own: beside its buttons there was no room to read it
        self.vbox.pack(fill="x", pady=(S(6), 0), **pad)
        vrow = tk.Frame(side, bg=C["card"])
        vrow.pack(fill="x", pady=(S(4), 0), **pad)
        self.b_vdel = ttk.Button(vrow, text="Delete", width=6, style="Design.TButton", command=self.ver_delete)
        self.b_vren = ttk.Button(vrow, text="Rename", width=7, style="Design.TButton", command=self.ver_rename)
        for b_ in (self.b_vdel, self.b_vren, ttk.Button(vrow, text="New version", style="Design.TButton", command=self.ver_new)):
            b_.pack(side="right", padx=(S(4), 0))
        self.vbox.bind("<<ComboboxSelected>>", self.on_version)
        drow = tk.Frame(side, bg=C["card"])
        drow.pack(fill="x", pady=(S(10), S(2)), **pad)
        ttk.Button(drow, text="Compare…", style="Design.TButton", command=w.open_compare).pack(side="right")
        self.L(drow, "Details", True).pack(side="left")
        self.optf = tk.Frame(side, bg=C["card"])
        self.optf.pack(fill="x", **pad)
        self.L(side, "A pull", True).pack(fill="x", pady=(S(10), S(2)), **pad)
        wrow = tk.Frame(side, bg=C["card"])
        wrow.pack(fill="x", **pad)
        self.vwhole = tk.BooleanVar(value=M.whole)
        for v, words in ((True, "The whole edge"), (False, "Only a part of it")):
            ttk.Radiobutton(wrow, text=words, value=v, variable=self.vwhole, style="Design.TRadiobutton",
                            command=self.on_whole).pack(side="left", padx=(0, S(8)))
        prow = tk.Frame(side, bg=C["card"])
        prow.pack(fill="x", **pad)
        self.vpull = tk.StringVar(value=self.pull)
        for v in ("line", "fit"):
            ttk.Radiobutton(prow, text=MOVES[v].capitalize(), value=v, variable=self.vpull, style="Design.TRadiobutton",
                            command=self.on_pull).pack(side="left", padx=(0, S(8)))
        self.L(side, "Selected", True).pack(fill="x", pady=(S(10), S(2)), **pad)
        self.selinfo = self.L(side, "", colour=C["sub"], wraplength=S(295))
        self.selinfo.pack(fill="x", **pad)
        selrow = tk.Frame(side, bg=C["card"])
        selrow.pack(fill="x", pady=(S(4), 0), **pad)
        self.vdx, self.vdy, self.vr = tk.StringVar(), tk.StringVar(), tk.DoubleVar(value=DEFAULT_REACH)
        self.lx = self.L(selrow, "move  x")
        self.lx.pack(side="left")
        self.edx = ttk.Entry(selrow, textvariable=self.vdx, width=6, justify="right", font=FS)
        self.edx.pack(side="left", padx=(S(4), S(8)))
        self.ly = self.L(selrow, "y")
        self.ly.pack(side="left")
        self.edy = ttk.Entry(selrow, textvariable=self.vdy, width=6, justify="right", font=FS)
        self.edy.pack(side="left", padx=(S(4), S(4)))
        self.lmm = self.L(selrow, w.unit, colour=C["sub"])
        self.lmm.pack(side="left")
        self.rrow = rrow = tk.Frame(side, bg=C["card"])
        rrow.pack(fill="x", pady=(S(4), 0), **pad)
        self.partf = tk.Frame(side, bg=C["card"])           # for a pocket or button that was put on
        self.prow = tk.Frame(self.partf, bg=C["card"])
        self.prow.pack(fill="x")
        self.vw, self.vh, self.vside, self.vflap = tk.StringVar(), tk.StringVar(), tk.StringVar(), tk.BooleanVar()
        self.L(self.prow, "size").pack(side="left")
        self.ew, self.eh = (ttk.Entry(self.prow, textvariable=v, width=5, justify="right", font=FS) for v in (self.vw, self.vh))
        self.ew.pack(side="left", padx=(S(4), S(2)))
        self.eh.pack(side="left", padx=(0, S(6)))
        self.bside = ttk.Combobox(self.prow, values=[SIDE_WORDS[s] for s in parts.SIDES], textvariable=self.vside, state="readonly", width=10, font=FS)
        self.bside.pack(side="left")
        self.cflap = ttk.Checkbutton(self.partf, text="With a flap", variable=self.vflap, style="Design.TCheckbutton", command=self.part_typed)
        self.vbutton = tk.BooleanVar()
        self.cbutton = ttk.Checkbutton(self.partf, text="The flap closes with a button", variable=self.vbutton, style="Design.TCheckbutton", command=self.part_typed)
        self.trow, self.vturn = tk.Frame(self.partf, bg=C["card"]), tk.StringVar()
        self.L(self.trow, "turned").pack(side="left")
        self.eturn = ttk.Entry(self.trow, textvariable=self.vturn, width=5, justify="right", font=FS)
        self.eturn.pack(side="left", padx=(S(4), S(4)))
        self.L(self.trow, "\u00b0  (0 level, 90 upright)", colour=C["sub"]).pack(side="left")
        for w_ in (self.ew, self.eh, self.eturn):
            w_.bind("<Return>", self.part_typed)
            w_.bind("<FocusOut>", self.part_typed)
        self.bside.bind("<<ComboboxSelected>>", self.part_typed)
        self.L(rrow, "reach").pack(side="left")
        self.rscale = ttk.Scale(rrow, from_=10, to=400, variable=self.vr, orient="horizontal")
        self.rscale.pack(side="left", fill="x", expand=True, padx=S(6))
        self.rlab = self.L(rrow, w.length(DEFAULT_REACH), colour=C["sub"], width=7)
        self.rlab.pack(side="left")
        self.brow = brow = tk.Frame(side, bg=C["card"])
        brow.pack(fill="x", pady=(S(8), 0), **pad)
        self.b_remove = ttk.Button(brow, text="Remove point", style="Design.TButton", command=w.remove)
        self.b_remove.pack(side="left")
        self.b_reset = ttk.Button(brow, text="Reset outlines", style="Design.TButton", command=lambda: (M.reset_outlines(), w.update()))
        self.b_reset.pack(side="left", padx=S(6))
        self.vlink = tk.BooleanVar(value=M.link)
        ttk.Checkbutton(side, text="Move the matching seams too", variable=self.vlink, style="Design.TCheckbutton",
                        command=lambda: (M.set_link(self.vlink.get()), w.update())).pack(fill="x", pady=(S(6), 0), **pad)
        self.L(side, "Notes", True).pack(fill="x", pady=(S(10), S(2)), **pad)
        self.notes = tk.Text(side, height=6, wrap="word", relief="flat", bg=C["bg"], fg=C["text"], font=(UIF, 10), padx=S(8), pady=S(6))
        self.notes.tag_configure("warn", foreground=C["warn"])
        self.notes.pack(fill="both", expand=True, **pad)
        self.b_save = ttk.Button(foot, text="Save design", style="Design.Accent.TButton", command=w.save)
        self.b_save.pack(side="right")
        ttk.Button(foot, text="Close", style="Design.TButton", command=w.close).pack(side="right", padx=S(6))
        self.b_undo = ttk.Button(foot, text="Undo", style="Design.TButton", command=w.undo)
        self.b_undo.pack(side="left")
        for ent in (self.edx, self.edy):
            ent.bind("<Return>", self.typed)
            ent.bind("<FocusOut>", self.typed)
        self.rscale.configure(command=self.reach_moved)
        self.rscale.bind("<ButtonPress-1>", lambda e: M.sel is not None and M.push(), add="+")
        self.rscale.bind("<ButtonRelease-1>", lambda e: w.update(), add="+")
        self.gbox.bind("<<ComboboxSelected>>", self.on_garment)
        self.opt_vars = {}

    def stretch(self, *_):
        """As high as the panel, or higher and then with a scroll bar."""
        need, room = self.inner.winfo_reqheight(), self.sheet.winfo_height()
        self.sheet.itemconfigure("in", width=self.sheet.winfo_width(), height=max(need, room))
        self.sheet.configure(scrollregion=(0, 0, 1, max(need, room)))
        if (need > room + 1) != bool(self.sbar.winfo_manager()) and room > 1:
            self.sbar.pack(side="right", fill="y", before=self.sheet) if need > room + 1 else self.sbar.pack_forget()

    def on_wheel(self, e):
        """The wheel anywhere over the panel moves it, but not over what uses the wheel itself."""
        over = self.w.win.winfo_containing(e.x_root, e.y_root)
        if self.sbar.winfo_manager() and over is not None and str(over).startswith(str(self.outer)) and over.winfo_class() not in ("Text", "TCombobox", "TSpinbox"):
            self.sheet.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def see(self, wdg):
        """Scroll so far that a row of the panel is in sight."""
        self.inner.update_idletasks()
        need, room, y, h = self.inner.winfo_height(), self.sheet.winfo_height(), wdg.winfo_y(), wdg.winfo_height()
        top = self.sheet.canvasy(0)
        if wdg.winfo_manager() and need > room > 1 and not (top <= y and y + h <= top + room):
            self.sheet.yview_moveto(max(0.0, (y + h + self.S(8) - room if y + h > top + room else y - self.S(30)) / need))

    def L(self, master, text, bold=False, colour=None, **kw):
        return self.tk.Label(master, text=text, bg=self.C["card"], fg=colour or self.C["text"], anchor="w", justify="left",
                             font=(UIF, 10 if not bold else 11, "bold" if bold else "normal"), **kw)

    def reach(self):
        return self.vr.get()

    def on_whole(self):
        self.M.whole = bool(self.vwhole.get())
        self.w.light(None)
        self.refresh()

    def on_pull(self):
        """The switch: for new points, and for the one that is selected."""
        self.pull = self.vpull.get()
        M = self.M
        if M.sel is not None and M.sel < len(M.edits) and not design.is_mark(M.edits[M.sel]):
            pc, i = M._index(M.edits[M.sel])
            if pc is not None and i is not None and (M.is_seam(pc, i) or M.is_seam(pc, i - 1)):
                M.set_move(M.sel, self.pull)
                self.w.update()

    # ---- the details that can be switched
    def build_options(self):
        tk, ttk, S, M = self.tk, self.ttk, self.S, self.M
        FS = (UIF, 10)
        for ch in self.optf.winfo_children():
            ch.destroy()
        self.opt_vars.clear()
        spec = design.OPTIONS.get(M.key, [])
        if not spec:
            self.L(self.optf, "This garment has no switchable details yet. You can still reshape its outlines.", colour=self.C["sub"],
                   wraplength=S(295)).pack(fill="x")
            return
        for k, label, kind, d, extra in spec:
            extra = design.choices(M.key, k, M.options) if kind == "choice" else extra
            off = not design.applies(M.key, k, M.options)
            row = tk.Frame(self.optf, bg=self.C["card"])
            row.pack(fill="x", pady=S(2))
            if kind == "bool":
                v = tk.BooleanVar(value=M.options[k])
                wdg = ttk.Checkbutton(row, text=label, variable=v, style="Design.TCheckbutton", command=lambda k=k, v=v: self.change(k, v.get()))
                wdg.pack(side="left")
            elif kind == "int":
                self.L(row, label).pack(side="left")
                v = tk.IntVar(value=M.options[k])
                wdg = ttk.Spinbox(row, from_=extra[0], to=extra[1], textvariable=v, width=4, font=FS, justify="right",
                                  command=lambda k=k, v=v: self.change(k, v.get()))
                wdg.bind("<Return>", lambda e, k=k, v=v: self.change(k, v.get()))
                wdg.bind("<FocusOut>", lambda e, k=k, v=v: self.change(k, v.get()))
                wdg.pack(side="right")
            else:
                self.L(row, label).pack(side="left")
                v = tk.StringVar(value=dict(extra)[M.options[k]])
                wdg = ttk.Combobox(row, values=[t for _, t in extra], textvariable=v, state="readonly", width=24, font=FS)
                wdg.bind("<<ComboboxSelected>>", lambda e, k=k, v=v, extra=extra: self.change(k, next(c for c, t in extra if t == v.get())))
                wdg.pack(side="right")
            if off:
                wdg.state(["disabled"])
            self.opt_vars[k] = v

    def change(self, k, value):
        M = self.M
        before, was = M.state(), dict(M.options)
        try:
            M.set_option(k, value)
        except Exception as ex:                     # a combination that does not draft
            M.options, M.edits, M.link = before[:3]
            M.build(relayout=True)
            self.w.messagebox.showerror("Design", "That combination could not be drafted:\n%s" % ex, parent=self.w.win)
        self.w.win.after_idle(lambda: (self.build_options(), self.w.board.fit(), self.w.update()))
        gone = M.went_with(was)
        if gone:
            self.w.win.after_idle(lambda: self.w.status(gone + "."))

    # ---- versions and garments
    def paint_versions(self):
        self.vbox.configure(values=[STD] + self.M.versions())
        self.vbox.set(self.M.version or STD)
        for b_ in (self.b_vren, self.b_vdel):
            b_.state(["!disabled"] if self.M.version else ["disabled"])

    def edits_unsaved(self):
        M = self.M
        live = [e for e in M.edits if design.counts(e)]
        return (M.options, live, M.link or not live) != (M.saved[0], M.saved[1], M.saved[2] or not M.saved[1])

    def on_version(self, *_):
        M, new = self.M, None if self.vbox.get() == STD else self.vbox.get()
        if new == M.version:
            return
        if self.edits_unsaved():
            ans = self.w.messagebox.askyesnocancel("Design", "Save the changes to %s first?" % (M.version or "the standard design"), parent=self.w.win)
            if ans is None:
                return self.paint_versions()
            if ans:
                self.w.save()
        M.select_version(new)
        self.w.all_new()

    def ver_new(self):
        name = self.w.simpledialog.askstring("New version", "A name for the new version (it starts as a copy of what is shown now), for "
                                             "example 'buttons, no collar':", parent=self.w.win)
        if name and name.strip():
            self.M.new_version(name)
            self.w.all_new()

    def ver_rename(self):
        M = self.M
        if not M.version:
            return
        name = self.w.simpledialog.askstring("Rename version", "New name for '%s':" % M.version, initialvalue=M.version, parent=self.w.win)
        if name and name.strip() and name.strip() != M.version:
            M.rename_version(name)
            self.w.update()

    def ver_delete(self):
        if self.M.version and self.w.messagebox.askyesno("Design", "Delete the version '%s'? The standard design is shown instead." % self.M.version,
                                                         parent=self.w.win):
            self.M.delete_version()
            self.w.all_new()

    def on_garment(self, *_):
        w, M = self.w, self.M
        new = next(k for k, t in w.garments if t == self.gbox.get())
        if new == M.key:
            return
        if M.dirty:
            ans = w.messagebox.askyesnocancel("Design", "Save the changes to the %s first?" % w.titles[M.key], parent=w.win)
            if ans is None:
                self.gbox.set(w.titles[M.key])
                return
            w.save() if ans else w.forget()
        M.load(new)
        w.status("")                 # (what it said was about the garment before)
        w.all_new()

    # ---- the selected point and the notes
    def typed(self, *_):
        M, w = self.M, self.w
        if M.sel is None:
            return
        e = M.edits[M.sel]
        far = M.across(M.sel) if design.is_whole(e) else None
        try:
            if far is not None:
                was = float(np.array(e["d"]) @ far)
                v = w.read(self.vdx.get(), was)
                if v != was:
                    M.set_out(M.sel, v)
            else:
                M.set_d(M.sel, w.read(self.vdx.get(), e["d"][0]), w.read(self.vdy.get(), e["d"][1]))
        except ValueError as ex:
            w.update()
            return w.status("%s." % ex, warn=True)
        self.w.settle(M.sel)

    def part_typed(self, *_):
        """The size, turn, side or flap of the selected pocket, button or zip: one that was put on, or the garment's own."""
        M, k = self.M, self.M.sel
        s = M.shape(k) if k is not None and k < len(M.edits) else None
        if s is None:
            return
        kw = {}
        if design.is_part(M.edits[k]):
            kw["side"] = next((w_ for w_, t in SIDE_WORDS.items() if t == self.vside.get()), s["side"])
            if s["part"] == "patch":
                kw["flap"] = bool(self.vflap.get())
                kw["button"] = bool(self.vbutton.get()) and kw["flap"]
        for key, v in (("w", self.vw), ("h", self.vh), ("rot", self.vturn)):
            try:
                if key == "rot" and M.turns(k):
                    got, was = float(v.get().replace(",", ".")), float("%g" % round(s.get(key, 0.0), 1))
                elif key in s and key != "rot":
                    got, was = self.w.read(v.get(), s[key]), round(s[key], 1)
                else:
                    continue
                if abs(got - was) >= 0.05 and got != s.get(key):
                    kw[key] = got
            except ValueError:
                pass
        why = M.set_part(k, **kw) if kw else None
        self.w.update()
        if why:
            self.w.status("Not changed: %s." % why, warn=True)

    def reach_moved(self, *_):
        self.rlab.configure(text=self.w.length(self.vr.get()))
        if self.M.sel is not None:
            self.M.set_reach(self.M.sel, round(self.vr.get() / 5) * 5, undoable=False)
            self.w.board.redraw()

    def refresh(self):
        M, w, k = self.M, self.w, self.M.sel
        on = k is not None and k < len(M.edits)
        mk = on and design.is_mark(M.edits[k])
        pt = on and design.is_part(M.edits[k])
        s = M.shape(k) if on else None                        # (a pocket or a button, put on or the garment's own)
        wh = on and design.is_whole(M.edits[k])
        far = M.across(k) if wh else None                     # (an edge that moves straight has one number, not two)
        for row, there in ((self.rrow, not mk and not wh and (on or not M.whole)), (self.partf, s is not None)):
            if bool(row.winfo_manager()) != bool(there):
                row.pack(fill="x", pady=(self.S(4), 0), padx=self.S(16), before=self.brow) if there else row.pack_forget()
        self.b_remove.configure(text="Remove" if pt else "Put it back" if wh or mk else "Remove point")
        self.lx.configure(text="out by" if far is not None else "move  x")
        for wdg in (self.ly, self.edy):
            if bool(wdg.winfo_manager()) == (far is not None):
                wdg.pack_forget() if far is not None else wdg.pack(side="left", padx=(self.S(4), self.S(4)) if wdg is self.edy else 0, before=self.lmm)
        if s is not None:
            for v, key in ((self.vw, "w"), (self.vh, "h")):
                v.set(w.number(s[key]) if key in s else "")
            self.eh.state(["!disabled"] if "h" in s else ["disabled"])
            self.vside.set(SIDE_WORDS[s["side"]])
            self.vturn.set("%g" % (round(s.get("rot", 0.0), 1) + 0.0))
            self.vflap.set(bool(s.get("flap")))
            self.vbutton.set(bool(s.get("button")))
            for wdg, there, y in ((self.bside, pt, None), (self.trow, M.turns(k), 4), (self.cflap, pt and s["part"] == "patch", 4), (self.cbutton, pt and s.get("flap"), 2)):
                if bool(wdg.winfo_manager()) != bool(there):
                    wdg.pack_forget() if not there else wdg.pack(side="left") if y is None else wdg.pack(fill="x", pady=(self.S(y), 0))
        for wdg in (self.edx, self.edy, self.rscale, self.b_remove):
            wdg.state(["!disabled"] if on and not (mk and wdg is self.rscale) and not (wdg in (self.edx, self.edy) and M.stays(k)) else ["disabled"])
        if on:
            e = M.edits[k]
            pc = M.piece(e["piece"])
            where = pc.ref if pc else e["piece"]
            if wh:
                also = [M.piece(n).ref for n in dict.fromkeys(q[0] for q in M.moved_lines(k)) if n != e["piece"] and M.piece(n) is not None]
                self.selinfo.configure(text="on %s: %s%s" % (where, w.both(M.say_whole(k)), ". Goes along: %s" % ", ".join(also) if also else ""))
                got = M.edge_of(k)
                if got is not None and w.on_seam(dict(piece=e["piece"], names=(), k=got[2])):
                    self.vpull.set(e["move"])
            elif mk:
                self.selinfo.configure(text="%s on %s%s" % (parts.named(e["mark"]), where, {
                    "first": " (first one: the row is respaced)", "last": " (last one: the row is respaced)"}.get(e.get("end"), "")))
            else:
                pc_, i = M._index(e)
                seam = pc_ is not None and i is not None and (M.is_seam(pc_, i) or M.is_seam(pc_, i - 1))
                self.selinfo.configure(text="on %s%s" % (where, ": it " + MOVES[e.get("move", "fit")] if seam else ""))
                if seam and e.get("move"):
                    self.vpull.set(e["move"])
            self.vdx.set(w.number(float(np.array(e["d"]) @ far) if far is not None else e["d"][0]))
            self.vdy.set(w.number(e["d"][1]))
            if not mk and not wh:
                self.vr.set(e["r"])
                self.rlab.configure(text=w.length(e["r"]))
        else:
            self.vpull.set(self.pull)
            self.selinfo.configure(text="nothing — pull an edge of a piece or a seam on the body, or drag a pocket")
            self.vdx.set("")
            self.vdy.set("")
            self.rlab.configure(text=w.length(self.vr.get()))
        if on and k != getattr(self, "_seen", None):           # (another one was selected: its numbers are in sight)
            self.see(self.brow)
        self._seen = k if on else None
        self.b_reset.state(["!disabled"] if any(not design.is_part(e) for e in M.edits) else ["disabled"])
        self.b_undo.state(["!disabled"] if M.undo else ["disabled"])
        self.b_save.state(["!disabled"] if M.dirty else ["disabled"])
        notes = self.notes
        notes.configure(state="normal")
        notes.delete("1.0", "end")
        own = design.describe(M.key, M.options)
        lines = []
        if own:
            lines.append("Design: " + "; ".join(own) + ".")
        lines.append("%d pieces, %d sewing steps." % (len(M.G.pieces), len(M.G.steps)))
        if M.changed:
            lines.append("● Changed since your print (reprint only these): %s." % ", ".join(pc.ref for pc in M.G.pieces if pc.name in M.changed))
        elif M.changed is not None:
            lines.append("Every piece still matches your print.")
        for n in M.notes:
            notes.insert("end", "• " + w.both(n) + "\n\n", "warn")
        if M.G.design_info:
            lines.append("Changed edges: " + "; ".join(M.G.design_info) + ".")
        if M.G.notions:
            lines.append("Notions: " + "; ".join(M.G.notions) + ".")
        notes.insert("end", w.both("\n\n".join(lines)))
        notes.configure(state="disabled")
        w.win.title("Design — %s%s%s" % (w.titles[M.key], (" — " + M.version) if M.version else "", " *" if M.dirty else ""))
        self.paint_versions()


# ------------------------------------------------------------------ the window

class Tray(Part):
    """The strip above both views: parts to drag onto the flat pieces or the body, and after them what this garment can have and has not now
    (sleeves, collars, linings ...). A piece that is dragged onto the strip, or off the body, comes off the garment."""
    TILES = (("patch", "Patch pocket", {}), ("patch", "With a flap", {"flap": True}), ("welt", "Welt pocket", {}), ("zip", "Zip", {}),
             ("button", "Button", {}), ("hole", "Buttonhole", {}), ("snap", "Snap", {}))

    def __init__(self, w, parent):
        super().__init__(w)
        tk, C, S = self.tk, self.C, self.S
        self.frame = tk.Frame(parent, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        self.held, self.tiles, self.cut, self.extra, self.offered = None, [], None, [], None
        self.lines = [tk.Frame(self.frame, bg=C["card"]) for _ in range(5)]
        self.said = tk.Label(self.frame, text="Drag onto the garment:", bg=C["card"], fg=C["sub"], font=(UIF, 10), padx=S(10))
        self.bar = tk.Frame(self.frame, bg=C["border"], width=max(1, S(1)), height=S(24))      # between the parts and the garment's own details
        for kind, words, kw in self.TILES:
            t = self.tile(kind, words, kw)
            t.bind("<Return>", lambda e, k=kind, kw=kw: self.middle(k, kw))
            self.tiles.append(t)
        self.offer()
        self.frame.bind("<Configure>", lambda e: self.flow(e.width))

    def tile(self, kind, words, kw):
        tk, C, S, w = self.tk, self.C, self.S, self.w
        t = tk.Frame(self.frame, bg=C["card"], cursor="hand2", takefocus=1, highlightthickness=1, highlightbackground=C["card"], highlightcolor=C["accent"])
        pic = tk.Canvas(t, width=S(30), height=S(30), bg=C["card"], highlightthickness=0)
        pic.pack(side="left", padx=(S(4), 0), pady=S(2))
        self.picture(pic, kind, kw)
        lab = tk.Label(t, text=words, bg=C["card"], fg=C["text"], font=(UIF, 10), padx=S(6))
        lab.pack(side="left")
        for x in (t, pic, lab):
            x.bind("<ButtonPress-1>", lambda e: self.take(kind, kw))
            x.bind("<B1-Motion>", lambda e, x=x: w.soon(lambda: self.over(x.winfo_rootx() + e.x, x.winfo_rooty() + e.y, bool(e.state & ALT))))
            x.bind("<ButtonRelease-1>", lambda e: (w.now(), self.drop()))
        return t

    def offer(self):
        """The tiles of the garment's own details: the ones it does not have now."""
        want = self.M.details()
        if want == self.offered:
            return
        self.offered = want
        for t in self.extra:
            t.destroy()
        self.extra = []
        for key, value, words in want:
            t = self.tile("detail", words, dict(key=key, value=value, words=words))
            t.bind("<Return>", lambda e, k=key, v=value: self.w.panel.change(k, v))
            t.detail = (key, value)
            self.extra.append(t)
        self.cut = None
        self.frame.update_idletasks()
        self.flow(self.frame.winfo_width() if self.frame.winfo_width() > 1 else None)

    def flow(self, wide=None):
        """The tiles on one line, or on more where the window is too narrow."""
        all_ = [self.said] + self.tiles + ([self.bar] if self.extra else []) + self.extra
        self.frame.update_idletasks()
        size = [x.winfo_reqwidth() + (2 * self.S(3) if x is not self.said else 0) for x in all_]
        rows, room = [[]], 0
        for x, a in zip(all_, size):
            if wide is not None and rows[-1] and room + a > wide - 4 and len(rows) < len(self.lines):
                rows.append([])
                room = 0
            rows[-1].append(x)
            room += a
        cut = [len(r) for r in rows]
        if cut == self.cut:
            return
        self.cut = cut
        for x in all_:
            x.pack_forget()
        for line in self.lines:
            line.pack_forget()
        for line, row in zip(self.lines, rows):
            for x in row:
                x.pack(in_=line, side="left", **({} if x is self.said else dict(padx=self.S(3), pady=self.S(3))))
            line.pack(fill="x")

    def under(self, X, Y):
        """Is this place of the screen on the strip?"""
        f = self.frame
        return 0 <= X - f.winfo_rootx() < f.winfo_width() and 0 <= Y - f.winfo_rooty() < f.winfo_height()

    def detail(self, cv, kw):
        """The picture of a sleeve, a collar, a lining ... (in a square of 30)."""
        s, ink = self.S(30) / 30.0, self.C["text"]
        wide = max(1, int(1.6 * s))
        line = lambda *q, **k: cv.create_line([v * s for v in q], fill=ink, width=k.pop("width", wide), **k)
        key, v = kw["key"], kw["value"]
        if key == "sleeves":
            long_ = {"short": 13, "three_quarter": 19}.get(v, 25)
            at = lambda y: (y - 5) * 0.14
            if v in ("puff", "bell", "bishop"):
                x = {"puff": (7, 7, 4, 9, 4, 14, 9, 17, 9, 20, 21, 20, 21, 17, 26, 14, 26, 9, 23, 7, 19, 4, 11, 4, 7, 7),
                     "bell": (7, 7, 10, 16, 5, 26, 15, 27.5, 25, 26, 20, 16, 23, 7, 15, 3, 7, 7),
                     "bishop": (7, 7, 5, 20, 10, 24, 10, 28, 20, 28, 20, 24, 25, 20, 23, 7, 15, 3, 7, 7)}[v]
                line(*x)
                if v != "bell":
                    line(9, 17, 21, 17) if v == "puff" else line(10, 24, 20, 24)
                    for k in (12, 15, 18):
                        line(k, 5, k, 9, width=1) if v == "puff" else line(k, 20, k, 24, width=1)
                return
            line(7 + at(long_), long_, 7, 7, 15, 3, 23, 7, 23 - at(long_), long_, 7 + at(long_), long_)
            if v in ("long_cuff", "long_band"):
                line(9, 21, 21, 21)
            if v == "long_cuff":
                cv.create_oval(18 * s, 22 * s, 20 * s, 24 * s, outline=ink)
        elif key == "neck":
            line(3, 9, 9, 4)
            line(21, 4, 27, 9)
            line(3, 9, 3, 26)
            line(27, 9, 27, 26)
            way = {"v": (9, 4, 15, 19, 21, 4), "square": (9, 4, 10, 15, 20, 15, 21, 4), "boat": (9, 4, 12, 7, 18, 7, 21, 4),
                   "scoop": (9, 4, 9.5, 11, 12, 15.5, 15, 17, 18, 15.5, 20.5, 11, 21, 4)}.get(v, (9, 4, 10, 8, 12.5, 10.5, 15, 11, 17.5, 10.5, 20, 8, 21, 4))
            line(*way, width=2 * wide)
        elif key == "leg":
            k, h = {"slim": (10, 11), "wide": (6, 5), "flared": (10, 5)}.get(v, (8, 8.5))        # the outer edge at knee and hem
            for s_ in (1, -1):
                x = lambda a: 15 + s_ * (a - 15)
                line(15, 11, x(14), 27, x(h), 27, x(k), 17, x(7), 9, x(8), 3, 15, 3)
        elif key == "front":                                  # a trouser top, its fly, and the pleats beside it
            line(4, 27, 7, 7, 23, 7, 26, 27)
            line(7, 7, 7, 3, 23, 3, 23, 7)
            line(15, 3, 15, 27)
            if v == "pleats":
                for x in (11, 19):
                    line(x, 7, x + (x - 15) * 0.25, 18)
                    line(x, 7, x + (x - 15) * 0.6, 12, width=1)
        elif key == "shape":
            top, low = (8, 26) if self.M.key == "skirt" else (10, 27)
            out = {"a_line": 5, "flared": 1.5, "gathered": 3}.get(v, 8 if self.M.key == "skirt" else 9)
            if v.startswith("waist"):                         # a bodice, and the skirt on it
                line(9, 3, 21, 3, 19.5, 12, 10.5, 12, 9, 3)
                top, up, out = 10.5, 12, 1.5 if v == "waist_flared" else 3
                line(top, up, 30 - top, up, 30 - out, low, out, low, top, up)
                if v == "waist_gathered":
                    for x in (12.5, 15, 17.5):
                        line(x, up, 15 + 1.7 * (x - 15), low - 6, width=1)
                return
            line(top, 5, 30 - top, 5, 30 - out, low, out, low, top, 5)
            if v == "gathered":
                for x in (11, 15, 19):
                    line(x, 5, 15 + 1.5 * (x - 15), low - 6, width=1)
        elif key == "collar":
            if v == "point":
                line(5, 9, 15, 13, 25, 9, 28, 19, 21, 21, 15, 13, 9, 21, 2, 19, 5, 9)
            elif v == "classic":
                line(6, 7, 15, 11, 24, 7, 27, 18, 20, 20, 15, 14, 10, 20, 3, 18, 6, 7)
                line(6, 7, 6, 4, 15, 8, 24, 4, 24, 7)
            else:
                line(5, 10, 9, 16, 15, 18, 21, 16, 25, 10)
                line(5, 10, 6, 5, 15, 12, 24, 5, 25, 10) if v == "stand" else line(6, 6, 10, 12, 15, 14, 20, 12, 24, 6, 25, 10)
        elif "lining" in key:
            legs = v == "knee" or key == "pants_lining" or not any(k == "sleeves" or "collar" in k or v_ == "body" for k, v_, _ in self.M.details() + [(key, v, "")])
            shape = (8, 4, 22, 4, 25, 27, 17, 27, 15, 13, 13, 27, 5, 27, 8, 4) if legs else (10, 4, 20, 4, 27, 10, 24, 15, 21, 13, 21, 27, 9, 27, 9, 13, 6, 15, 3, 10, 10, 4)
            line(*shape)
            low = 18 if v == "knee" else 26
            for x in range(-6, 26, 5):
                line(max(9, x), max(6, 9 - x + 6) if x < 9 else 6, min(21, x + low - 6), min(low, 6 + 21 - x) if x > -6 else low, width=1)
        elif key == "belt_loops":
            line(3, 11, 27, 11)
            line(3, 19, 27, 19)
            for x in (8, 15, 22):
                line(x, 8, x, 22, width=2 * wide)
        elif key == "storm_flap":
            line(11, 3, 19, 3, 19, 27, 11, 27, 11, 3)
        elif key == "drawstring":
            line(3, 9, 27, 9)
            line(12, 9, 9, 24)
            line(18, 9, 21, 24)
        elif key == "closure":
            return self.picture(cv, "zip" if v == "zip" else "button", {})
        else:
            return self.picture(cv, "patch", {"flap": "flap" in key})

    def picture(self, cv, kind, kw):
        if kind == "detail":
            return self.detail(cv, kw)
        s, ink = self.S(30) / 30.0, self.C["text"]
        line = lambda *q, **k: cv.create_line([v * s for v in q], fill=ink, width=max(1, int(1.6 * s)), **k)
        if kind == "patch":
            line(6, 7, 24, 7, 24, 22, 20, 26, 10, 26, 6, 22, 6, 7)
            if kw.get("flap"):
                cv.create_polygon([v * s for v in (4, 4, 26, 4, 26, 11, 23, 14, 7, 14, 4, 11)], fill=self.C["piece"], outline=ink, width=max(1, int(1.6 * s)))
        elif kind == "welt":
            line(4, 11, 26, 11, 26, 19, 4, 19, 4, 11)
        elif kind == "zip":
            line(3, 15, 27, 15)
            for x in range(4, 27, 4):
                line(x, 11, x, 15)
                line(x + 2, 15, x + 2, 19)
        elif kind == "hole":
            line(6, 15, 24, 15)
            line(6, 11, 6, 19)
            line(24, 11, 24, 19)
        else:
            cv.create_oval(7 * s, 7 * s, 23 * s, 23 * s, outline=ink, width=max(1, int(1.6 * s)))
            for x, y in (((12, 12), (18, 12), (12, 18), (18, 18)) if kind == "button" else ((15, 15),)):
                r = 1.3 if kind == "button" else 4.0
                cv.create_oval((x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s, outline=ink)

    def take(self, kind, kw):
        if kind == "detail":
            self.held = dict(detail=(kw["key"], kw["value"]), words=kw["words"])
            self.w.status("%s: drag it onto the garment, on the board or on the body." % kw["words"])
            return
        self.held = self.M.new_part(kind, **kw)
        self.w.status("%s: drag it onto a flat piece or onto the body." % parts.KINDS[kind][0])

    def over(self, X, Y, free=False):
        """The mouse with a part in hand, at a place of the screen."""
        if self.held is None:
            return
        w, M = self.w, self.M
        at = w.spot_on(X, Y)
        w.ghost = w.does = None
        if "detail" in self.held:                             # it has one place on the garment: anywhere will do
            words = self.held["words"]
            w.does = ("",) + self.held["detail"] if at is not None else None
            return w.status("Let go: %s." % words if at is not None else "%s: let go over the garment to put it on." % words)
        if at is None:
            w.status("%s: let go over the garment to put it there." % parts.KINDS[self.held["part"]][0])
        else:
            name, q, worn = at
            w.does = M.closing(self.held["part"], name, q)
            if w.does is not None:                            # at the front opening: it changes how it closes
                w.status("Let go to %s." % w.does[0] if w.does[1] else "Not here: %s." % w.does[0], warn=not w.does[1])
            else:
                small = parts.small(self.held)
                e, why = M.fits(self.held, name, q - [0, 0 if small else 0.5 * self.held.get("h", 0) if self.held["part"] == "patch" else 0], free)
                w.ghost = dict(e=e, why=why, free=free)
                w.status("%s %s the %s, %s." % (parts.title(e), "in a seam of" if e["part"] == "seam" else "on", name.lower(), parts.size_words(e)) if why is None else "Not here: %s." % why, warn=why is not None)
        w.board.show_ghost()
        if w.shown == "body":
            w.body.repaint()

    def drop(self):
        w, M, g, does = self.w, self.M, self.w.ghost, self.w.does
        held, self.held, w.ghost, w.does = self.held, None, None, None
        if held is None or ("detail" in held and does is None):
            return
        why = None
        if does is not None:
            if does[1]:
                was = dict(M.options)
                w.panel.change(does[1], does[2])
                if "detail" in held:
                    back = "Undo, or the old one's tile above, changes it back." if held["detail"][0] in ("neck", "leg", "shape", "front") else \
                        "Drag it off, or Undo, to take it off again."
                    gone = M.went_with(was)
                    w.win.after_idle(lambda: w.status("%s: on. %s" % (held["words"], gone + "." if gone else back)))
                return
            why = does[0]
        elif g is not None:
            why = g["why"] or M.add_part(held, g["e"]["piece"], g["e"]["at"], free=True)[1]
        w.panel.build_options()
        w.update()
        if why:
            w.status("Not put on: %s." % why, warn=True)
        elif g is not None:
            e = M.edits[M.sel]
            w.status("%s is %s the %s. Drag it to move it%s." % (parts.title(e), "in a seam of" if e["part"] == "seam" else "on", e["piece"].lower(),
                     "" if parts.small(e) else ", pull its lower end for a longer one" if e["part"] == "seam" else ", pull a corner for its size"))
            w.board.show_all()

    def middle(self, kind, kw):
        """With the keyboard: onto the middle of the piece of the selected point, or the front."""
        M = self.M
        k = M.edits[M.sel]["piece"] if M.sel is not None and M.sel < len(M.edits) else None
        name = next((n for n in (k, "FRONT", "TOP FRONT", "FRONT AND BACK") if n and parts.host_of(M.G, n)), None)
        if name is None:
            return
        S = np.asarray(M.piece(name).seam, float)
        e, why = M.fits(M.new_part(kind, **kw), name, (S.min(0) + S.max(0)) / 2, reach=150.0)
        self.held, self.w.ghost = e, dict(e=e, why=why, free=True)
        self.drop()


class DesignWindow:
    def __init__(self, parent, path, key="vest", garments=None, dark=False, on_saved=None, name=None, save=None, scale=1.0,
                 printed=None, prefs=None, on_closed=None, live=True, unit="mm"):
        import tkinter as tk
        from tkinter import messagebox, simpledialog, ttk
        import wardrobe as W
        from garments import BUILDERS
        self.tk, self.ttk, self.messagebox, self.simpledialog = tk, ttk, messagebox, simpledialog
        self.C, self.dark, self.scale, self.S = DARK if dark else LIGHT, dark, scale, lambda px: int(px * scale)
        self.path, self.on_saved, self.prefs = path, on_saved, prefs if prefs is not None else {}
        self.unit = unit if unit in lengths.PER else "mm"
        self.write = save or (lambda path_, raw_, garment: people.update(path_, "design", raw_, garment))
        self.on_closed = on_closed
        C, S = self.C, self.S
        raw, m = W.load_measurements(path)
        self.garments = garments or [(k, k.replace("_", " ").capitalize()) for k in BUILDERS]
        self.titles = dict(self.garments)
        if key not in self.titles:
            key = self.garments[0][0]
        self.M = M = designer.Model(raw, m, key, name, printed=printed)
        self.win = win = tk.Toplevel(parent)
        win.title("Design — %s" % self.titles[key])
        win.configure(bg=C["bg"])
        win.geometry("%dx%d" % (min(S(1760), win.winfo_screenwidth() - 80), min(S(900), win.winfo_screenheight() - 120)))
        win.minsize(min(S(1000), win.winfo_screenwidth() - 80), min(S(560), win.winfo_screenheight() - 120))
        st = ttk.Style(win)
        st.configure("Design.TCheckbutton", font=(UIF, 10), background=C["card"], foreground=C["text"])
        st.configure("Design.TRadiobutton", font=(UIF, 10), background=C["card"], foreground=C["text"])
        st.configure("Design.TButton", font=(UIF, 10), padding=(10, 4))
        st.configure("Design.Accent.TButton", font=(UIF, 10, "bold"), padding=(12, 4))
        win.model = M
        self.panel = Panel(self, win)
        self.panel.frame.pack(side="right", fill="y")
        self.ghost = self.does = self.held_off = None       # a part from the tray, over a piece or over the front opening
        self.off, self.top = False, None
        self.lit = None                                      # the edge or corner under the mouse (designer.edge_under)
        self.tray = Tray(self, win)
        self.tray.frame.pack(side="top", fill="x")
        self.bar = tk.Label(win, text="", anchor="w", bg=C["bg"], fg=C["sub"], padx=S(10), pady=S(4))
        self.bar.pack(side="bottom", fill="x")
        self.split = tk.PanedWindow(win, orient="horizontal", bg=C["border"], sashwidth=max(4, S(5)), bd=0, sashrelief="flat")
        self.split.pack(side="left", fill="both", expand=True)
        self.split.bind("<ButtonRelease-1>", self.keep_split)
        left, right = tk.Frame(self.split, bg=C["board"]), tk.Frame(self.split, bg=C["card"])
        self.split.add(left, minsize=S(240), stretch="always")
        self.split.add(right, minsize=S(240), stretch="always")
        # the right side: the body or the sketch, with the finished measurements under both
        tabs = tk.Frame(right, bg=C["card"])
        tabs.pack(side="top", fill="x", padx=S(8), pady=(S(6), 0))
        self.tabs = {}
        for t, words in (("body", "On the body"), ("sketch", "Sketch and ease")):
            b = tk.Label(tabs, text=words, bg=C["card"], fg=C["text"], font=(UIF, 10, "bold"), padx=S(8), pady=S(4), cursor="hand2", takefocus=1,
                         highlightthickness=1, highlightbackground=C["card"], highlightcolor=C["accent"])
            b.pack(side="left")
            for ev in ("<Button-1>", "<Return>", "<space>"):
                b.bind(ev, lambda e, t=t: self.tab(t))
            self.tabs[t] = b
        self.finished = Finished(self, right)
        self.finished.frame.pack(side="bottom", fill="x", padx=S(12), pady=(0, S(8)))
        self.stack = tk.Frame(right, bg=C["card"])
        self.stack.pack(fill="both", expand=True)
        self.body = Body(self, self.stack, live=live)
        self.sketch = Sketch(self, self.stack)
        self.board = Board(self, left)
        self.board.cv.pack(fill="both", expand=True)
        self.shown = self._soon = self._newest = None
        self.tab(self.prefs.get("view", "body"))
        for keys, do in ((("<Control-z>",), lambda e: self.undo(True)), (("<Control-y>",), lambda e: self.undo(False)), (("<Control-s>",), lambda e: self.save())):
            for k in keys:
                win.bind(k, do)
        if MAC:                                  # and the Mac's own keys: Cmd+Z, Cmd+Shift+Z, Cmd+S
            win.bind("<Command-z>", lambda e: self.undo(True))
            win.bind("<Command-Z>", lambda e: self.undo(False))
            win.bind("<Command-y>", lambda e: self.undo(False))
            win.bind("<Command-s>", lambda e: self.save())
        win.protocol("WM_DELETE_WINDOW", self.close)
        # (what the app's window test and other tools use)
        win.window = self
        win.redraw, win.fit, win.update_all, win.build_options = self.board.redraw, self.board.fit, self.update, self.panel.build_options
        win.fin_entries, win.set_finished, win.open_compare = self.finished.entries, self.finished.set, self.open_compare
        win.bind("<Destroy>", lambda e: e.widget is win and self._gone())
        self.panel.build_options()
        self.panel.refresh()
        self.finished.paint()
        win.after(60, self._opened)
        self.board.cv.focus_set()

    def _opened(self):
        if not self.win.winfo_exists():
            return
        self.win.update_idletasks()
        w = self.split.winfo_width()
        self.split.sash_place(0, int(w * min(0.8, max(0.2, float(self.prefs.get("split", 0.55))))), 0)
        self.win.update_idletasks()
        self.keep_split()
        self.board.fit()
        self.body.ask()

    def keep_split(self, *_):
        """Remember where the divider is (when it is let go: at the end the widgets are gone already)."""
        self.prefs["split"] = round(self.split.sash_coord(0)[0] / max(1, self.split.winfo_width()), 3)

    # ---- what every part uses
    def edit_keys(self, cv):
        """Nudge, remove: on the board and on the body."""
        cv.bind("<Delete>", self.remove)
        cv.bind("<BackSpace>", self.remove)
        for key_, (dx, dy) in (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, -1)), ("Down", (0, 1))):
            cv.bind("<%s>" % key_, lambda e, dx=dx, dy=dy: self.nudge(dx, dy))
            cv.bind("<Shift-%s>" % key_, lambda e, dx=dx, dy=dy: self.nudge(5 * dx, 5 * dy))
        cv.bind("<bracketleft>", lambda e: self.turn(-SPIN))
        cv.bind("<bracketright>", lambda e: self.turn(SPIN))

    # lengths, in the units of the app (lengths.py); the model works in mm
    def number(self, mm):
        """A length as its box shows it: mm to a tenth, inches in sixteenths, cm to a tenth."""
        return "%g" % (round(mm, 1) + 0.0) if self.unit == "mm" else lengths.show(mm, self.unit, 16)

    def read(self, text, was):
        """What a box says -> mm: `was` as long as it still shows that. ValueError when it is no length."""
        return float(was) if text.strip() == self.number(was) else round(lengths.parse(text, self.unit, signed=True), 1)

    def length(self, mm):
        return "%s %s" % (lengths.show(mm, self.unit), self.unit)

    def at(self, x, y):
        return "x %s  y %s %s" % (lengths.show(x, self.unit), lengths.show(y, self.unit), self.unit)

    def both(self, text):
        """Words with lengths in mm, with their inches for somebody who uses those."""
        return lengths.in_inches(text) if self.unit == "in" else text

    def set_unit(self, unit):
        if unit != self.unit and unit in lengths.PER:
            self.unit = unit
            self.panel.lmm.configure(text=unit)
            self.update()
            self.finished.paint()

    def status(self, text, warn=False):
        self.bar.configure(text=self.both(text), fg=self.C["warn"] if warn else self.C["sub"])

    def words(self, k):
        """What an edit does, in a few words."""
        M, e = self.M, self.M.edits[k]
        d = np.array(e["d"])
        far = math.hypot(*d)
        if design.is_part(e):
            return "%s, %s%s" % (parts.title(e), parts.size_words(e), "" if e["side"] == "both" or e.get("edge") == "cb" else ", %s side" % e["side"])
        if design.is_mark(e):
            o, went = M.own(k), "%+.0f, %+.0f mm" % (d[0], d[1])
            if o is None or e.get("end"):
                return "%s %s" % ({"first": "first button", "last": "last button"}.get(e.get("end"), parts.named(e["mark"])), went)
            return "%s, %s%s" % (parts.named(e["mark"]), pockets.size_words(M.shape(k)), ", moved " + went if far >= 0.05 else "")
        if design.is_whole(e):
            return M.say_whole(k)
        pc, i = M._index(e)
        if pc is None or i is None:
            return "%+.0f, %+.0f mm" % (d[0], d[1])
        edge = next((x for x in (pc.edges[i], pc.edges[i - 1]) if x), "edge")
        seam = M.is_seam(pc, i) or M.is_seam(pc, i - 1)
        if not seam or "move" not in e:
            return "%s %+.0f, %+.0f mm" % (edge, d[0], d[1])
        out = float(d @ M.outward(k))
        edge = "armhole" if edge == "cap" else edge.replace(" seam", "")
        if e["move"] == "line":
            onto = pc.name if out < 0 else M.partner(k)
            return "%s seam moved %.0f mm%s" % (edge, far, " onto the %s" % onto.lower() if far >= 0.5 and onto else "")
        return "%s %s %.0f mm" % (edge, "let out" if out >= 0 else "taken in", far)

    def tag(self, k):
        """A pocket or a button in the fewest words, for the pictures: its size and turn, or while it is moved how far it went."""
        M, e, b, g = self.M, self.M.edits[k], self.board, self.body.grab
        s, held = M.shape(k), (b.drag == k and b.grip is None) or (g is not None and g["k"] == k and not g.get("grip"))
        if s is None or e.get("end") or (held and not design.is_part(e) and math.hypot(*e["d"]) >= 0.05):
            return "%+.0f, %+.0f mm" % tuple(e["d"])
        return self.both(parts.size_words(e) if design.is_part(e) else pockets.size_words(s))

    # ---- whole edges
    def takes_whole(self, e):
        """Would a pull that starts now take the whole edge? The switch says so; Ctrl held down: the other way round."""
        return self.M.whole != bool(getattr(e, "state", 0) & CTRL)

    def light(self, hit):
        """Light up the edge or corner under the mouse, on the board and on the body."""
        same = lambda a, b: a is b or (a is not None and b is not None and all(a[q] == b[q] for q in ("piece", "kind", "k", "i")))
        if same(hit, self.lit) and (hit is None or getattr(self, "_lit_of", None) is self.M.G):
            return
        self.lit, self._lit_of = hit, self.M.G
        self.board.show_light()
        if self.shown == "body":
            self.body.repaint()

    def on_seam(self, hit):
        """Is an edge sewn to another piece edge to edge (so a pull can move the seam, or take in and let out)?"""
        M = self.M
        if hit["k"] is None or M.piece(hit["piece"]) is None:
            return False
        idx = M.rim(hit["piece"]).spans[hit["k"]]
        return any(M.is_seam(M.piece(hit["piece"]), int(i)) for i in (idx[0], idx[len(idx) // 2 - 1]))

    def say_hit(self, hit, body=False):
        """What the mouse is over, and what a pull there does."""
        M, pc = self.M, self.M.piece(hit["piece"])
        if hit["kind"] == "fold":
            return "%s: %s" % (pc.ref, FOLD)
        if hit["kind"] == "corner":
            return "%s — corner of %s. Pull it: both edges swing with it." % (pc.ref, " and ".join(sorted(designer._plain(x) for x in hit["names"])))
        q = np.asarray(hit["lines"][0], float)
        long = float(np.hypot(*np.diff(q, axis=0).T).sum())
        does = "all of it moves; %s: only a part" % OTHER
        if body and self.on_seam(hit):
            does = "along the cloth moves the seam, away from the body lets out"
        return "%s — %s, %.0f mm (%.1f in). Pull it: %s." % (pc.ref, " + ".join(sorted(designer._plain(x) for x in hit["names"])) or "edge", long, long / 25.4, does)

    def settle(self, k):
        """After a pull was let go, or a number typed: never past the place where a piece would fold over itself."""
        why = self.M.stay_in_shape(k)
        self.update()
        if k is None or k >= len(self.M.edits) or not design.is_whole(self.M.edits[k]):
            return
        if any([self.M.make_room(n) for n in dict.fromkeys(q[0] for q in self.M.moved_lines(k))]):
            self.board.redraw()
        self.status({None: self.words(k), "held": "It stays as it was: %s." % getattr(self.M, "_why", ""),
                     "room": "%s: that is as far as it goes." % self.words(k),
                     "fold": "%s: that is as far as it goes, further on a piece would fold over itself." % self.words(k)}[why], warn=why == "held")

    # ---- a piece of its own taken off: a collar, a cuff, a lining
    def away(self, name, off):
        """While a piece is dragged: over the strip, or off the body (off), it comes off when it is let go."""
        self.leaves = None
        if not off:
            return
        key, value, words = self.M.without(name)
        if key is None:
            return self.status("%s." % words, warn=True)
        self.leaves = (name, key, value, words)
        self.status("Let go to take off the %s: %s." % (name.lower(), words))

    def left(self):
        """After such a drag. True when the piece came off."""
        got, self.leaves = getattr(self, "leaves", None), None
        if got is None:
            return False
        name, key, value, words = got
        self.panel.change(key, value)
        self.win.after_idle(lambda: self.status("%s taken off: %s. Undo puts it back." % (name.capitalize(), words)))
        return True

    # ---- parts: on the garment, off it, from one view to the other
    def spot_on(self, X, Y):
        """What is under a place of the screen, on the board or on the body: (piece, place, side) or None."""
        for cv, part in ((self.board.cv, self.board),) + (((self.body.pane.cv, self.body),) if self.shown == "body" else ()):
            x, y = X - cv.winfo_rootx(), Y - cv.winfo_rooty()
            if 0 <= x < cv.winfo_width() and 0 <= y < cv.winfo_height():
                return part.spot_at(x, y)
        return None

    def spot_under(self, cv, x, y):
        return self.spot_on(cv.winfo_rootx() + x, cv.winfo_rooty() + y)

    def say_mark(self, pc, name, end=None):
        """What the mouse is over, and what can be done with it."""
        o = self.M.G.own.get((pc.name, name))
        if o is not None and o.kind == "front":
            return "%s on %s, in the hem: click it and pull a corner for another size, or drag it off the garment to remove it." % (parts.named(name), pc.ref)
        how = {"first": " The first button: it respaces the row.", "last": " The last button: it respaces the row."}.get(end, "")
        flap = " (%s: only the line)" % OTHER if any((p, of) == (pc.name, name) for (p, _), of in self.M.G.flap_of.items()) else ""
        return "%s on %s: drag to move it%s, off the garment to remove it. Click it for its size and its turn.%s" % (parts.named(name), pc.ref, flap, how)

    def say_edit(self, k):
        """The mouse is over the handle of something that was changed already."""
        M, e = self.M, self.M.edits[k]
        if design.is_mark(e) and M.piece(e["piece"]) is not None:
            return self.say_mark(M.piece(e["piece"]), e["mark"], e.get("end"))
        return "%s. Pull it on; Del puts it back." % self.words(k)

    def cursor(self, cv, name):
        """A pointer that not every system has."""
        try:
            cv.configure(cursor=name)
        except self.tk.TclError:
            cv.configure(cursor="hand2")

    def grabbed(self):
        """Before a drag: what the undo list ends with, to see whether the drag is on it."""
        self.top, self.off, self.held_off = (self.M.undo[-1] if self.M.undo else None), False, None

    def _on_list(self):
        return bool(self.M.undo) and self.M.undo[-1] is not self.top

    def take_part(self, k, q):
        """Part k was taken at place q of its piece: it keeps its distance from the mouse."""
        e = self.M.edits[k]
        if design.is_part(e) and q is not None:
            self.held_off = parts.shown(self.M.piece(e["piece"]), e["mark"]) - np.asarray(q, float)

    def carry(self, k, at, free=False):
        self.off = at is None
        if at is None:
            self.status("Let go here to take %s off the garment." % parts.named(self.M.edits[k]["mark"]))
            return
        why = self.M.carry(k, at[0], at[1] + (self.held_off if self.held_off is not None else 0.0), free, undoable=not self._on_list(), side=at[2])
        self.update()
        self.status(self.words(k) if why is None else "Not there: %s." % why, warn=why is not None)

    def pull_grip(self, k, q, e):
        """A corner or the knob of what is selected is pulled to place q of its piece."""
        why = self.M.pull_grip(k, q, free=bool(e.state & ALT), even=bool(e.state & SHIFT), undoable=not self._on_list())
        self.update()
        self.status(self.words(k) if why is None else "%s: no further, %s." % (self.words(k), why), warn=why is not None)

    def spin(self, up, e):
        """The wheel, while a pocket or a button is held: it turns, with Shift it grows or shrinks. True when something is held."""
        M, b, g = self.M, self.board, self.body.grab
        k = b.drag if b.drag is not None else g["k"] if g is not None else None
        s = M.shape(k) if k is not None and k < len(M.edits) else None
        if s is None or b.grip is not None or (g or {}).get("grip"):
            return k is not None
        self.now()
        if e.state & SHIFT:
            f = 1.05 if up else 1 / 1.05
            kw = {x: float(round(s[x] * f + (0.5 if up else -0.5))) for x in ("w", "h") if s.get(x)}
        elif M.turns(k):
            kw = dict(rot=SPIN * (round(s.get("rot", 0.0) / SPIN) + (1 if up else -1)))
        else:
            return True
        why = M.set_part(k, undoable=not self._on_list(), **kw)
        if g is not None:
            self.body.hold_again(e)
        else:
            M.start_drag(k, b.WX(e.x), b.WY(e.y))
            self.take_part(k, [b.WX(e.x), b.WY(e.y)] - M.pos[M.edits[k]["piece"]])
        M._pushed = self._on_list()
        self.update()
        self.status(self.words(k) if why is None else "Not here: %s." % why, warn=why is not None)
        return True

    def leaving(self, k, at):
        """True (and it says so) when a pocket the garment comes with, or a button of its row, is held off the
        garment."""
        M, e = self.M, self.M.edits[k]
        self.off = False
        if not design.is_mark(e):
            return False
        far = at is None
        if e["mark"] == "buttons" and not far:
            pc = M.piece(e["piece"])
            u = design.mark_axis(pc, "buttons") if pc is not None else None
            c = M.handle_pos(k) - M.pos[e["piece"]] if u is not None else None
            far = c is not None and (at[0] != e["piece"] or abs(float((at[1] - c) @ [-u[1], u[0]])) > OFF_ROW)
        if far:
            self.off = True
            self.status("Let go here to take %s off the garment." % ("one button" if e["mark"] == "buttons" else "the " + e["mark"].lower()))
        return far

    def let_go(self, k):
        """After a drag: True when it ended off the garment and the part was taken off."""
        off, self.off = self.off, False
        if k is None or not off or k >= len(self.M.edits):
            return False
        if not self._on_list():
            self.M.push()
        what = self.words(k).split(",")[0] if design.is_part(self.M.edits[k]) else self.M.edits[k]["mark"].capitalize()
        why = self.M.take_off(k)
        self.panel.build_options()
        self.update()
        self.status("%s: %s." % (what, "taken off. Undo puts it back" if why is None else why), warn=why is not None)
        return True

    def update(self, pulling=False):
        """After any change to the model. pulling: with the mouse, more to come."""
        self.board.redraw()
        if self.shown == "sketch":
            self.sketch.draw()
        self.tray.offer()
        self.panel.refresh()
        self.finished.paint()
        self.body.ask()
        self.body.refresh(pulling)

    def soon(self, do):
        """Do the newest thing asked for once the window has nothing else to do: of many places of a moving
        mouse only the last one counts."""
        self._newest = do
        if self._soon is None:
            self._soon = self.win.after_idle(self._run)

    def _run(self):
        self._soon, do, self._newest = None, self._newest, None
        if do is not None and self.win.winfo_exists():
            do()

    def now(self):
        """What soon() still holds, at once."""
        if self._soon is not None:
            self.win.after_cancel(self._soon)
            self._run()

    def all_new(self):
        """Another version or garment is shown."""
        self.panel.vlink.set(self.M.link)
        self.panel.build_options()
        self.body.order()
        self.board.fit()
        self.update()

    def tab(self, which):
        if which == self.shown:
            return
        self.shown = which
        for w in (self.body.frame, self.sketch.cv):
            w.pack_forget()
        (self.body.frame if which == "body" else self.sketch.cv).pack(fill="both", expand=True, padx=self.S(4), pady=self.S(4))
        for t, b in self.tabs.items():
            b.configure(fg=self.C["accent"] if t == which else self.C["sub"])
        self.prefs["view"] = which
        if which == "sketch":
            self.sketch.draw()

    def nudge(self, dx, dy):
        k, M = self.M.sel, self.M
        if k is not None:
            d, n = M.moved(k), M.across(k)
            if n is not None:                                 # an edge moves across itself: by the arrow that points that way
                if abs(n[0] if dx else n[1]) > 0.35:
                    far = float(d @ n)
                    M.set_out(k, round(far) + (dx + dy) * (1 if (n[0] if dx else n[1]) > 0 else -1))
            else:
                M.set_d(k, d[0] + dx, d[1] + dy)
            self.update()

    def turn(self, by):
        """With the keyboard: the selected pocket or button turned by so many degrees."""
        M, k = self.M, self.M.sel
        if k is not None and k < len(M.edits) and M.turns(k):
            why = M.set_part(k, rot=round(M.shape(k).get("rot", 0.0)) + by)
            self.update()
            self.status(self.words(k) if why is None else "Not here: %s." % why, warn=why is not None)

    def remove(self, *_):
        if self.M.sel is not None:
            self.M.remove(self.M.sel)
            self.update()

    def undo(self, back=True):
        if self.M.step(back):
            self.panel.vlink.set(self.M.link)
            self.panel.build_options()
            self.update()

    def take_over(self, data):
        """The person's file was changed by another window: go on with the new data. What is not saved here
        stays as it is."""
        if self.M.take_over(data, fit.numeric(data)):
            self.body.new_person()
        self.panel.build_options()
        self.update()

    def forget(self):
        """The changes shown are not wanted: the person's data is what the file holds."""
        try:
            self.M.raw = people.read(self.path)
        except (OSError, ValueError):
            pass

    def show_garment(self, key):
        """Another garment, as if it was chosen in the list."""
        if key in self.titles and key != self.M.key:
            self.panel.gbox.set(self.titles[key])
            self.panel.on_garment()

    def save(self, *_):
        self.M.commit()
        data = self.write(self.path, self.M.raw, self.M.key)      # (only this garment's design: people.py)
        if data is not None:
            self.M.take_over(data, fit.numeric(data))
        self.update()
        self.status("Saved. The next 'Make my patterns' uses this design.")
        if self.on_saved:
            self.on_saved(self.M.key)

    def close(self, *_):
        if self.M.dirty:
            ans = self.messagebox.askyesnocancel("Design", "Save the changes to this design?", parent=self.win)
            if ans is None:
                return
            if ans:
                self.save()
        self.win.destroy()

    def _gone(self):
        """The window is closed: the 3D process ends."""
        self.body.close()
        if self.on_closed:
            self.on_closed()

    # ---- one option across its values, the pieces it changes overlaid (IMPROVEMENTS.md, 20)
    COMPARE = ["#0067c0", "#d93025", "#1e8e3e", "#e37400"]

    def open_compare(self):
        tk, ttk, C, S, M, win = self.tk, self.ttk, self.C, self.S, self.M, self.win
        spec = design.OPTIONS.get(M.key, [])
        if not spec:
            return None
        labels, FS = [o[1] for o in spec], (UIF, 10)
        cw = tk.Toplevel(win)
        cw.title("Compare — %s" % self.titles[M.key])
        cw.configure(bg=C["bg"])
        cw.geometry("%dx%d" % (min(S(1000), win.winfo_screenwidth() - 80), min(S(640), win.winfo_screenheight() - 120)))
        top = tk.Frame(cw, bg=C["bg"])
        top.pack(fill="x", padx=S(12), pady=S(8))
        tk.Label(top, text="Option", bg=C["bg"], fg=C["text"], font=(UIF, 10, "bold")).pack(side="left")
        box = ttk.Combobox(top, values=labels, state="readonly", font=FS, width=32)
        box.set(labels[0])
        box.pack(side="left", padx=S(8))
        legend = tk.Frame(top, bg=C["bg"])
        legend.pack(side="left", padx=S(12))
        tk.Label(cw, text="Each value of the option, everything else as designed now; only the pieces it changes "
                          "are drawn, each at its top point.", bg=C["bg"], fg=C["sub"], anchor="w", font=(UIF, 9)).pack(fill="x", padx=S(12))
        cc = tk.Canvas(cw, bg=C["board"], highlightthickness=0)
        cc.pack(fill="both", expand=True, padx=S(12), pady=(S(4), S(12)))
        data = {}

        def recompute(*_):
            cw.configure(cursor="watch")
            cw.update_idletasks()
            try:
                data["labs"], data["rows"] = M.compare(spec[labels.index(box.get())][0])
            finally:
                cw.configure(cursor="")
            paint()

        def paint(*_):
            cc.delete("all")
            for ch in legend.winfo_children():
                ch.destroy()
            labs, rows = data.get("labs", []), data.get("rows", [])
            for i, lab in enumerate(labs):
                tk.Label(legend, text="■ " + lab, fg=self.COMPARE[i % 4], bg=C["bg"], font=FS).pack(side="left", padx=(0, S(10)))
            w, h = max(cc.winfo_width(), 200), max(cc.winfo_height(), 150)
            if not rows:
                cc.create_text(w / 2, h / 2, fill=C["sub"], width=w - 40, font=FS,
                               text="No piece changes its outline with this option: it changes marks, buttons or the sewing steps only.")
                return
            exts = []
            for n, ser in rows:
                pts = np.vstack([q for q in ser if q is not None])
                exts.append((pts.min(axis=0), pts.max(axis=0)))
            gap = 60.0
            tw = sum(hi[0] - lo[0] for lo, hi in exts) + gap * (len(exts) - 1)
            th = max(hi[1] - lo[1] for lo, hi in exts)
            z = min((w - 40) / max(tw, 1.0), (h - 70) / max(th, 1.0))
            x = 20.0
            for (n, ser), (lo, hi) in zip(rows, exts):
                ox, oy = x - lo[0] * z, 45 - lo[1] * z
                cc.create_text(x, 22, text=n.title(), anchor="w", fill=C["text"], font=(UIF, 9, "bold"))
                for i, q in enumerate(ser):
                    if q is not None:
                        cc.create_line([c for p in list(q) + [q[0]] for c in (p[0] * z + ox, p[1] * z + oy)], fill=self.COMPARE[i % 4], width=2)
                x += (hi[0] - lo[0] + gap) * z
        box.bind("<<ComboboxSelected>>", recompute)
        cc.bind("<Configure>", paint)
        cw.compare_box, cw.compare_data, cw.compare_now = box, data, recompute
        cw.after_idle(recompute)
        return cw


def open_designer(parent, path, key="vest", **kw):
    """The design window (a Toplevel of `parent`). path: the person's JSON file. garments: [(key, title)]
    offered in the garment list. save(path, data, garment) replaces people.update: it saves that garment's
    design and returns the person's data as it is now (or None). prefs: a dict
    that keeps what the window remembers (its divider, which view). Returns the window; win.model is the
    Model, win.window the DesignWindow."""
    return DesignWindow(parent, path, key, **kw).win
