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
        self.poly = self.poly_done = self.poly_most = None  # free-form: the polygon being drawn, world mm
        self.poly_cursor = None
        self.poly_curve = False
        self.line = None                                    # free-form: the places clicked of a cut line, world mm
        self.line_done = self.line_cursor = None
        self.shown = []                                     # [(piece, points)]: edges that are being chosen, drawn thick
        self.cut = None                                     # (piece, from, to, does it hinge at its end): the cut line that is chosen
        self.edit_points = None                         # free-form: piece whose anchors are being edited
        self.point_sel = None
        self.point_drag = None
        self.handle_drag = None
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
        cv.bind("<Return>", lambda e: self.finish_polygon())
        cv.bind("<Escape>", lambda e: self.cancel_polygon() if self.poly is not None else self.end_line() if self.line is not None else self.stop_point_edit())
        cv.bind("<Delete>", lambda e: self.delete_point())
        cv.bind("<a>", lambda e: self.add_point_at_cursor())
        cv.bind("<A>", lambda e: self.add_point_at_cursor())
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

    def start_polygon(self, curve=False, done=None, most=None, words=None):
        """Draw a new piece: click its corners, Enter closes it, Escape leaves it.

        curve: the corners become a smooth closed Bézier outline; its handles can then be
        pulled with Edit points. done: not a piece but places for something else: done(the places, world mm), or done(None)
        when it is given up; most: it is ready after this many clicks."""
        self.poly, self.poly_cursor, self.poly_curve = [], None, bool(curve)
        self.poly_done, self.poly_most = done, most
        self.drag = self.pan = self.hold = None
        self.cv.focus_set()
        self.w.status("Draw a %spiece: click each corner, Enter when it is closed, Escape to stop. "
                      "Alt leaves the 10 mm grid." % ("curved " if curve else "") if words is None else words)
        self.redraw()

    def cancel_polygon(self):
        if self.poly is None:
            return
        done, self.poly_done = self.poly_done, None
        self.poly = self.poly_cursor = None
        self.poly_curve = False
        self.w.status("Drawing stopped.")
        self.redraw()
        if done is not None:
            done(None)

    def finish_polygon(self):
        if self.poly is None:
            return
        pts, self.poly, self.poly_cursor = self.poly, None, None
        curve, self.poly_curve = self.poly_curve, False
        done, self.poly_done = self.poly_done, None
        if done is not None:
            self.redraw()
            done(pts or None)
            return
        if len(pts) < 3:
            self.w.status("A piece needs at least three corners.", warn=True)
            self.redraw()
            return
        name = self.M.add_freeform_polygon(pts, curve=curve)
        if name is None:
            why = getattr(self.M, "_last_error", None)
            self.w.status("That outline could not be made into a piece%s." % (": " + why if why else ""), warn=True)
            self.redraw()
            return
        self.w.all_new()
        self.w.status("%s: a custom piece. Pull its edges, and give it seams with Add a seam." % name)

    # ---- a cut line across a piece
    def start_line(self, done, words):
        """Two clicks on a piece; then done(its name, from, to) in its own mm, or done(None) when it is given up."""
        self.poly = None
        self.line, self.line_done, self.line_words, self.line_cursor = [], done, words, None
        self.drag = self.pan = self.hold = None
        self.cv.focus_set()
        self.w.status(words)
        self.redraw()

    def end_line(self, *got):
        done, self.line, self.line_done, self.line_cursor = self.line_done, None, None, None
        self.redraw()
        if done is not None:
            done(*(got or (None,)))

    def line_point(self, wx, wy, alt=False):
        """The place for an end of the line: a point of an outline when one is near, else just there."""
        q, how = self._snap_world(wx, wy, alt, True)
        return q if how.startswith("snapped") else np.array([wx, wy], float)

    def take_line(self):
        """The two clicks are there: the piece they cross, and the line from outline to outline."""
        import freeform_edit
        a, b = self.line
        best = None
        for pc in self.M.G.pieces:
            off = np.asarray(self.M.pos[pc.name], float)
            try:
                p, q = freeform_edit.across(pc.seam, a - off, b - off)
            except ValueError:
                continue
            u = (b - a) / max(math.hypot(*(b - a)), 1e-9)
            over = min((b - a) @ u, (q + off - a) @ u) - max(0.0, (p + off - a) @ u)       # (how much of the line is in this piece)
            if best is None or over > best[0]:
                best = (over, pc.name, p, q)
        if best is None:
            self.line = []
            self.w.status("That line crosses no piece. " + self.line_words, warn=True)
            self.redraw()
            return
        self.end_line(*best[1:])

    # ---- point and Bézier-handle editing on the board
    def start_point_edit(self, name):
        self.edit_points = name
        self.point_sel = None
        self.point_drag = self.handle_drag = None
        self.poly = None
        self.cv.focus_set()
        self.w.status("Edit points: drag a corner or a round Bézier handle; A adds a point, "
                      "Delete removes the selected corner, Esc leaves.")
        self.redraw()

    def stop_point_edit(self):
        if self.edit_points is None:
            return
        self.edit_points = self.point_sel = self.point_drag = self.handle_drag = None
        self.w.panel.refresh()
        self.w.status("Point editing finished.")
        self.redraw()

    def _edit_doc(self):
        if self.edit_points is None:
            return None
        return self.M.freeform_piece(self.edit_points)

    def _edit_runtime_name(self):
        return getattr(self.M.G, "freeform_names", {}).get(self.edit_points, self.edit_points)

    def _anchor_world(self, name, index):
        doc = self._edit_doc()
        if doc is None:
            return None
        import freeform_edit
        A = freeform_edit.anchors(doc)
        if not (0 <= int(index) < len(A)):
            return None
        off = self.M.pos.get(name, (0.0, 0.0))
        return np.asarray(A[int(index)], float) + off

    def point_place(self):
        """Where the selected corner is, in its piece's own mm, or None."""
        doc = self._edit_doc() if self.point_sel is not None else None
        if doc is None:
            return None
        import freeform_edit
        A = freeform_edit.anchors(doc)
        return [float(v) for v in A[self.point_sel]] if 0 <= self.point_sel < len(A) else None

    def _anchor_at(self, x, y):
        """(anchor index, distance px) of the nearest anchor of the edited piece."""
        doc = self._edit_doc()
        if doc is None:
            return None
        import freeform_edit
        A = freeform_edit.anchors(doc)
        off = self.M.pos.get(self._edit_runtime_name(), (0.0, 0.0))
        best = None
        for i, p in enumerate(A):
            q = np.asarray(p, float) + off
            d = math.hypot(self.SX(q[0]) - x, self.SY(q[1]) - y)
            if best is None or d < best[0]:
                best = (d, i)
        return None if best is None or best[0] > max(12, self.S(12)) else best

    def _handle_at(self, x, y):
        """(segment, 'c1'/'c2', distance px) of a Bézier handle under the mouse."""
        doc = self._edit_doc()
        if doc is None:
            return None
        import freeform_edit
        off = self.M.pos.get(self._edit_runtime_name(), (0.0, 0.0))
        best = None
        for i, _a, c1, c2, _e in freeform_edit.handles(doc):
            for which, p in (("c1", c1), ("c2", c2)):
                q = np.asarray(p, float) + off
                d = math.hypot(self.SX(q[0]) - x, self.SY(q[1]) - y)
                if best is None or d < best[0]:
                    best = (d, i, which)
        return None if best is None or best[0] > max(10, self.S(10)) else best

    def add_point_at_cursor(self):
        """A: put an anchor in the segment nearest the mouse (or the selected anchor's next segment)."""
        if self.edit_points is None:
            return
        doc = self._edit_doc()
        if doc is None:
            return
        import freeform_edit
        A = freeform_edit.anchors(doc)
        off = self.M.pos.get(self._edit_runtime_name(), (0.0, 0.0))
        wx, wy = self.WX(self.cv.winfo_pointerx() - self.cv.winfo_rootx()), self.WY(self.cv.winfo_pointery() - self.cv.winfo_rooty())
        p = np.array([wx, wy]) - off
        best = None
        for i in range(len(A)):
            a, b = np.asarray(A[i], float), np.asarray(A[(i + 1) % len(A)], float)
            ab = b - a
            t = float(np.clip((p - a) @ ab / max(ab @ ab, 1e-9), 0.05, 0.95))
            q = a + ab * t
            d = math.hypot(*(self.flat([q], off) - np.array(self.flat([p + off], (0, 0)))))
            if best is None or d < best[0]:
                best = (d, i, t)
        if best is None:
            return
        try:
            self.M.freeform_point(self.edit_points, "add_anchor", best[1], t=best[2])
        except ValueError as ex:
            self.w.status("Not added: %s" % ex, warn=True)
            return
        self.point_sel = best[1] + 1
        self.w.update()
        self.w.status("Point added. Drag it, or A for another.")

    def delete_point(self):
        if self.edit_points is None or self.point_sel is None:
            return
        try:
            self.M.freeform_point(self.edit_points, "delete_anchor", self.point_sel)
        except ValueError as ex:
            self.w.status("Not deleted: %s" % ex, warn=True)
            return
        self.point_sel = None
        self.w.update()
        self.w.status("Point deleted. Undo puts it back.")

    def _snap_world(self, wx, wy, alt=False, edges=False):
        """The clicked point, snapped to nearby anchors, with `edges` to an outline or a fold, or else to the 10 mm grid."""
        if alt:
            return np.array([wx, wy]), ""
        best = None
        for pc in self.M.G.pieces:
            off = self.M.pos.get(pc.name, (0, 0))
            for p in pc.seam:
                q = np.asarray(p, float) + off
                d = math.hypot(self.SX(q[0]) - self.SX(wx), self.SY(q[1]) - self.SY(wy))
                if d <= max(9, self.S(9)) and (best is None or d < best[0]):
                    best = (d, q, "point")
        if best is not None:
            return best[1], "snapped to a point"
        if edges:
            p, near = np.array([wx, wy], float), max(6, self.S(6)) / self.z
            for pc in self.M.G.pieces:
                A = np.asarray(pc.seam, float) + self.M.pos.get(pc.name, (0, 0))
                D = np.roll(A, -1, axis=0) - A
                t = np.clip(((p - A) * D).sum(1) / np.maximum((D * D).sum(1), 1e-12), 0, 1)
                Q = A + D * t[:, None]
                far = np.hypot(*(Q - p).T)
                k = int(np.argmin(far))
                if far[k] <= near:
                    near, best = far[k], Q[k]
            if best is not None:
                return best, "snapped to an edge"
        step = 10.0
        q = np.array([round(wx / step) * step, round(wy / step) * step])
        return q, "10 mm grid"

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
        self.show_point_edit()
        self.show_cut()
        if self.poly is not None:
            pts = list(self.poly) + ([self.poly_cursor] if self.poly_cursor is not None else [])
            if len(pts) >= 2:
                cv.create_line(self.flat(pts, (0.0, 0.0)), fill=C["accent"], width=2)
            if len(self.poly) >= 3 and self.poly_done is None:
                cv.create_line(self.flat([self.poly[-1], self.poly[0]], (0.0, 0.0)),
                               fill=C["accent"], width=2, dash=(4, 3))
            for p in self.poly:
                x_, y_ = SX(p[0]), SY(p[1])
                cv.create_oval(x_ - 3, y_ - 3, x_ + 3, y_ + 3, fill=C["accent"], outline="")

    def show_cut(self):
        """The cut line that is being drawn, or the one that is chosen: a dot where it hinges, a gap mark where it opens."""
        cv, C = self.cv, self.C
        pts, hinge = None, False
        if self.line is not None:
            pts = list(self.line) + ([self.line_cursor] if self.line_cursor is not None else [])
        for name, P in self.shown:
            if name in self.M.pos and len(P) > 1:
                cv.create_line(self.flat(P, self.M.pos[name]), fill=C["accent"], width=max(4, self.S(5)), capstyle="round")
        if pts:
            pass
        elif self.cut is not None and self.cut[0] in self.M.pos:
            off = np.asarray(self.M.pos[self.cut[0]], float)
            pts, hinge = [np.asarray(self.cut[1]) + off, np.asarray(self.cut[2]) + off], self.cut[3]
        if not pts:
            return
        if len(pts) > 1:
            cv.create_line(self.flat(pts, (0.0, 0.0)), fill=C["accent"], width=2, dash=(6, 3))
        r = max(4, self.S(4))
        for i, p in enumerate(pts):
            x, y = self.SX(p[0]), self.SY(p[1])
            cv.create_oval(x - r, y - r, x + r, y + r, outline=C["accent"], width=2, fill=C["accent"] if hinge and i == 1 else C["board"])

    def show_point_edit(self):
        """The anchors and Bézier handles of the custom piece being edited."""
        if self.edit_points is None:
            return
        doc = self._edit_doc()
        if doc is None:
            return
        import freeform_edit
        cv, C, off = self.cv, self.C, self.M.pos.get(self._edit_runtime_name(), (0.0, 0.0))
        A = freeform_edit.anchors(doc)
        for i, _a, c1, c2, _e in freeform_edit.handles(doc):
            a = np.asarray(A[i], float) + off
            for p in (c1, c2):
                q = np.asarray(p, float) + off
                cv.create_line(self.flat([a - off, q - off], off), fill=C["sub"], dash=(2, 3))
                cv.create_oval(self.SX(q[0]) - 3, self.SY(q[1]) - 3, self.SX(q[0]) + 3,
                               self.SY(q[1]) + 3, fill=C["board"], outline=C["accent"])
        for i, p in enumerate(A):
            q = np.asarray(p, float) + off
            r = 5 if i == self.point_sel else 4
            cv.create_rectangle(self.SX(q[0]) - r, self.SY(q[1]) - r, self.SX(q[0]) + r,
                                self.SY(q[1]) + r, fill=C["accent"] if i == self.point_sel else C["piece"],
                                outline=C["accent"], width=2)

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
        if self.poly is not None:
            q, how = self._snap_world(wx, wy, bool(e.state & ALT), True)
            self.poly_cursor = q
            if self.poly_done is None:
                self.w.status("Click the next corner (%d so far); Enter closes the piece, Escape stops. %s" %
                              (len(self.poly), how))
            self.redraw()
            return
        if self.line is not None:
            self.line_cursor = self.line_point(wx, wy, bool(e.state & ALT))
            self.redraw()
            return
        if self.edit_points is not None:
            h, a = self._handle_at(e.x, e.y), self._anchor_at(e.x, e.y)
            if h is not None:
                self.w.status("Bézier handle: drag it to change the curve.")
            elif a is not None:
                self.w.status("Corner %d: drag it, Delete removes it, A adds a point." % (a[1] + 1))
            else:
                self.w.status("Edit points of %s: drag a corner or a round Bézier handle; A adds, Delete removes, Esc leaves."
                              % self.edit_points)
            self.redraw()
            return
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
        if self.poly is not None:
            q, _how = self._snap_world(wx, wy, bool(e.state & ALT), True)
            self.poly.append(q)
            self.poly_cursor = None
            if self.poly_most is not None and len(self.poly) >= self.poly_most:
                self.finish_polygon()
                return
            self.redraw()
            return
        if self.line is not None:
            q = self.line_point(wx, wy, bool(e.state & ALT))
            if not self.line or math.hypot(*(q - self.line[0])) * self.z > 6:
                self.line.append(q)
            if len(self.line) == 2:
                self.take_line()
            else:
                self.redraw()
            return
        if self.edit_points is not None:
            h = self._handle_at(e.x, e.y)
            if h is not None:
                self.M.push()
                self.handle_drag = (h[1], h[2])
                self.point_sel = h[1]
                self.redraw()
                return
            a = self._anchor_at(e.x, e.y)
            if a is not None:
                self.point_sel = a[1]
                self.M.push()
                self.point_drag = (self.edit_points, a[1])
                self.w.panel.refresh()
                self.redraw()
                return
            self.point_sel = None
            self.w.panel.refresh()
            self.redraw()
            return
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
        if self.point_drag is not None:
            name, index = self.point_drag
            off = self.M.pos.get(name, (0.0, 0.0))
            q, _ = self._snap_world(self.WX(e.x), self.WY(e.y), bool(e.state & ALT))
            try:
                self.M.preview_freeform_point(name, index, q - off)
            except ValueError:
                pass
            self.w.update()
            return
        if self.handle_drag is not None:
            name = self.edit_points
            off = self.M.pos.get(name, (0.0, 0.0))
            q, _ = self._snap_world(self.WX(e.x), self.WY(e.y), bool(e.state & ALT))
            try:
                self.M.preview_freeform_handle(name, self.handle_drag[0], self.handle_drag[1], q - off)
            except ValueError:
                pass
            self.w.update()
            return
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
        if self.poly is not None or self.line is not None:
            return
        self.w.now()
        if self.point_drag is not None or self.handle_drag is not None:
            self.point_drag = self.handle_drag = None
            self.w.update()
            return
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
        self.pose, self.told = "stand", ""
        if live:
            import poses
            p.add_poses({k: v[0] for k, v in poses.POSES.items()}, self.take_pose)
            try:
                import live as live_
                self.worker = live_.Worker(self.M.m)
                p.say("Getting the body ready…")
                self._after = w.win.after(30, self.poll)
            except Exception as ex:                          # noqa: BLE001 - the window works without it
                p.say("No 3D view: %s" % ex, warn=True)

    def take_pose(self, key):
        """The body moves, and the garment with it (poses.py)."""
        self.pose, self.told = key, ""
        self.ask()
        self.refresh()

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
        now = (self.M.key, repr((self.M.options, [e for e in self.M.edits if not design.is_mark(e)], self.M.link,
                                 self.M.freeform, cfg.get("adjust_garment"), cfg.get("fit"), cfg.get("adjust"))), self.pose)
        if now != self.asked:
            if self.asked is None or self.asked[0] != now[0]:
                self.pane.clear()
                self.order()
                self.pane.say("Sewing…")
            self.asked, self.told = now, ""
            self.id = self.worker.show(self.M.key, cfg, self.pose)

    def poll(self):
        if not self.w.win.winfo_exists():
            return
        got = self.worker.poll()
        for k, s in enumerate(got):
            if s["what"] == "body":
                self.pane.set_body(s)
                if self.pane.cloth is None:
                    self.pane.say("Sewing…")
            elif s["what"] == "said":                         # what the pose does to the garment
                if s["id"] == getattr(self, "id", 0):
                    self.told = " ".join(s["words"]) + " " + s["guide"]
                    self.refresh()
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
                self.pane.say({"sewing": "Sewing…", "hanging": "Hanging…", "settling": "Settling…", "moving": "Moving…"}.get(state, ""))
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
        self.pane.trust = self.told or sewn.checked(self.M.raw, self.M.key)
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
        self.L(side, "Free-form", True).pack(fill="x", pady=(S(10), S(2)), **pad)
        ffrow = tk.Frame(side, bg=C["card"])
        ffrow.pack(fill="x", **pad)
        ttk.Button(ffrow, text="Draw piece", style="Design.TButton", command=lambda: w.board.start_polygon()).pack(
            side="left")
        ttk.Button(ffrow, text="Draw curve", style="Design.TButton", command=lambda: w.board.start_polygon(curve=True)).pack(
            side="left", padx=S(4))
        ffrow2 = tk.Frame(side, bg=C["card"])
        ffrow2.pack(fill="x", pady=(S(4), 0), **pad)
        ttk.Button(ffrow2, text="Edit points", style="Design.TButton", command=self.free_points).pack(
            side="left")
        ttk.Button(ffrow2, text="Add seam…", style="Design.TButton", command=self.free_seam).pack(
            side="left", padx=S(4))
        ffrow3 = tk.Frame(side, bg=C["card"])
        ffrow3.pack(fill="x", pady=(S(4), 0), **pad)
        ttk.Button(ffrow3, text="Dart…", style="Design.TButton", command=self.free_dart).pack(
            side="left")
        ttk.Button(ffrow3, text="Delete", style="Design.TButton", command=self.free_delete).pack(
            side="left", padx=S(4))
        ffrow4 = tk.Frame(side, bg=C["card"])
        ffrow4.pack(fill="x", pady=(S(4), 0), **pad)
        ttk.Button(ffrow4, text="Piece options…", style="Design.TButton", command=self.free_options).pack(
            side="left")
        ttk.Button(ffrow4, text="Marks…", style="Design.TButton", command=self.free_marks).pack(
            side="left", padx=S(4))
        ffrow5 = tk.Frame(side, bg=C["card"])
        ffrow5.pack(fill="x", pady=(S(4), 0), **pad)
        ttk.Button(ffrow5, text="Ops…", style="Design.TButton", command=self.free_ops).pack(
            side="left")
        ttk.Button(ffrow5, text="Steps…", style="Design.TButton", command=self.free_steps).pack(
            side="left", padx=S(4))
        ffrow6 = tk.Frame(side, bg=C["card"])
        ffrow6.pack(fill="x", pady=(S(4), 0), **pad)
        ttk.Button(ffrow6, text="Mirror", style="Design.TButton", command=self.free_mirror).pack(
            side="left")
        ttk.Button(ffrow6, text="Duplicate", style="Design.TButton", command=self.free_duplicate).pack(
            side="left", padx=S(4))
        ffrow7 = tk.Frame(side, bg=C["card"])
        ffrow7.pack(fill="x", pady=(S(4), 0), **pad)
        ttk.Button(ffrow7, text="Allowances…", style="Design.TButton", command=self.free_sa).pack(
            side="left")
        ttk.Button(ffrow7, text="Blank board", style="Design.TButton", command=self.free_blank).pack(
            side="left", padx=S(4))
        ffrow8 = tk.Frame(side, bg=C["card"])
        ffrow8.pack(fill="x", pady=(S(4), 0), **pad)
        ttk.Button(ffrow8, text="Import a pattern file…", style="Design.TButton", command=self.free_import).pack(
            side="left")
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

    # ---- free-form pieces and operations
    def _custom_names(self):
        return [d["name"] for d in self.M.freeform.get("pieces", [])]

    def _pick_custom(self, title, action, extra=None):
        """A small dialog: choose a custom piece, then `action(name)`."""
        names = self._custom_names()
        if not names:
            self.w.messagebox.showinfo("Design", "Draw a custom piece first.", parent=self.w.win)
            return
        dw = self.tk.Toplevel(self.w.win)
        dw.title(title)
        dw.configure(bg=self.C["card"])
        dw.transient(self.w.win)
        pv = self.tk.StringVar()
        box = self.ttk.Combobox(dw, textvariable=pv, state="readonly", width=32, values=names)
        box.current(0)
        box.pack(padx=self.S(14), pady=self.S(12))
        if extra:
            extra(dw, pv)
        row = self.tk.Frame(dw, bg=self.C["card"])
        row.pack(fill="x", padx=self.S(14), pady=self.S(12))

        def ok():
            name = pv.get()
            try:
                action(name)
            except (TypeError, ValueError) as ex:
                self.w.status("Not changed: %s" % ex, warn=True)
                return
            dw.destroy()
            self.w.all_new()
        self.ttk.Button(row, text="OK", style="Design.Accent.TButton", command=ok).pack(side="right")
        self.ttk.Button(row, text="Cancel", style="Design.TButton", command=dw.destroy).pack(side="right", padx=self.S(6))

    def free_points(self):
        """Choose a custom piece, then edit its anchors and Bézier handles on the board."""
        names = self._custom_names()
        if not names:
            self.w.messagebox.showinfo("Design", "Draw a custom piece first.", parent=self.w.win)
            return
        dw = self.tk.Toplevel(self.w.win)
        dw.title("Edit points")
        dw.configure(bg=self.C["card"])
        dw.transient(self.w.win)
        self.L(dw, "Which custom piece?").pack(anchor="w", padx=self.S(14), pady=(self.S(12), self.S(2)))
        pv = self.tk.StringVar()
        box = self.ttk.Combobox(dw, textvariable=pv, state="readonly", width=30, values=names)
        box.current(0)
        box.pack(padx=self.S(14))
        row = self.tk.Frame(dw, bg=self.C["card"])
        row.pack(fill="x", padx=self.S(14), pady=self.S(8))

        def board():
            name = pv.get()
            dw.destroy()
            self.w.board.start_point_edit(name)
        self.ttk.Button(row, text="Edit on board", style="Design.Accent.TButton", command=board).pack(side="left")
        self.ttk.Button(row, text="Smooth outline", style="Design.TButton",
                        command=lambda: (self.M.freeform_smooth_outline(pv.get()), dw.destroy(), self.w.all_new())).pack(
                            side="left", padx=self.S(4))
        row2 = self.tk.Frame(dw, bg=self.C["card"])
        row2.pack(fill="x", padx=self.S(14), pady=(0, self.S(4)))
        self.L(row2, "corner").pack(side="left")
        iv = self.tk.StringVar(value="1")
        self.ttk.Entry(row2, textvariable=iv, width=5).pack(side="left", padx=self.S(4))
        bv = self.tk.StringVar(value=self.w.number(20))
        self.L(row2, "bend").pack(side="left")
        self.ttk.Entry(row2, textvariable=bv, width=5).pack(side="left", padx=self.S(4))
        self.L(row2, self.w.unit, colour=self.C["sub"]).pack(side="left")

        def point_op(action):
            try:
                i = max(0, int(iv.get()) - 1)
                if action == "curve_segment":
                    self.M.freeform_curve(pv.get(), i, bend=self.w.read(bv.get(), 20.0))
                else:
                    self.M.freeform_point(pv.get(), action, i)
            except (TypeError, ValueError) as ex:
                self.w.status("Not changed: %s" % ex, warn=True)
                return
            dw.destroy()
            self.w.all_new()
        for text, action in (("Smooth", "smooth_anchor"), ("Corner", "corner_anchor"),
                             ("Curve segment", "curve_segment")):
            self.ttk.Button(row2, text=text, style="Design.TButton",
                            command=lambda a=action: point_op(a)).pack(side="left", padx=self.S(4))
        self.L(dw, "On the board: drag a corner or a round Bézier handle; A adds, Delete removes, Esc leaves.",
               colour=self.C["sub"], wraplength=self.S(330)).pack(anchor="w", padx=self.S(14), pady=(0, self.S(10)))

    def free_mirror(self):
        self._pick_custom("Mirror a custom piece", lambda name: self.M.mirror_freeform_piece(name, axis=0, copy=True))

    def free_duplicate(self):
        self._pick_custom("Duplicate a custom piece", lambda name: self.M.duplicate_freeform_piece(name))

    def free_ops(self):
        """Slash and spread, opening from a hinge, lengthen/shorten, flare/gathers, split, join."""
        names = [pc.name for pc in self.M.G.pieces]
        if not names:
            return None
        tk, ttk, S, C, w, board = self.tk, self.ttk, self.S, self.C, self.w, self.w.board
        LINE, HINGE = ("Slash and spread", "Open from a hinge", "Lengthen / shorten", "Split piece"), "Open from a hinge"
        ops = ["Open from a hinge", "Slash and spread", "Lengthen / shorten", "Add flare", "Add gathers", "Split piece", "Join two pieces"]
        dw = tk.Toplevel(w.win)
        dw.title("Pattern operation")
        dw.configure(bg=C["card"])
        dw.transient(w.win)

        def row(top=6):
            f = tk.Frame(dw, bg=C["card"])
            f.pack(fill="x", padx=S(14), pady=(S(top), 0))
            return f
        r = row(12)
        self.L(r, "What to do", width=12).pack(side="left")
        op = tk.StringVar(value="Slash and spread")
        ob = ttk.Combobox(r, textvariable=op, state="readonly", width=30, values=ops)
        ob.pack(side="left")
        r = row()
        self.L(r, "Piece", width=12).pack(side="left")
        pv = tk.StringVar(value=names[0])
        box = ttk.Combobox(r, textvariable=pv, state="readonly", width=30, values=names)
        box.pack(side="left")
        r_line = row()
        self.L(r_line, "Cut line", width=12).pack(side="left")
        b_line = ttk.Button(r_line, text="Draw it on the piece...", style="Design.TButton")
        b_line.pack(side="left")
        r_at = row()
        self.L(r_at, "or straight", width=12).pack(side="left")
        av = tk.StringVar(value="down")
        a_box = ttk.Combobox(r_at, textvariable=av, state="readonly", width=7, values=["down", "across"])
        a_box.pack(side="left")
        self.L(r_at, "at").pack(side="left", padx=(S(8), S(4)))
        atv = tk.StringVar(value="0")
        ttk.Entry(r_at, textvariable=atv, width=7).pack(side="left")
        self.L(r_at, w.unit, colour=C["sub"]).pack(side="left", padx=S(4))
        r_am = row()
        self.L(r_am, "How much", width=12).pack(side="left")
        amv = tk.StringVar(value=w.number(20))
        ttk.Entry(r_am, textvariable=amv, width=7).pack(side="left")
        l_wide = self.L(r_am, "eased over")
        wv = tk.StringVar(value=w.number(40))
        e_wide = ttk.Entry(r_am, textvariable=wv, width=7)
        self.L(r_am, w.unit, colour=C["sub"]).pack(side="right")
        r_edge = row()
        self.L(r_edge, "Edge", width=12).pack(side="left")
        ev = tk.StringVar()
        eb = ttk.Combobox(r_edge, textvariable=ev, width=14)
        eb.pack(side="left")
        r_b = row()
        self.L(r_b, "Second piece", width=12).pack(side="left")
        b2v = tk.StringVar()
        b2 = ttk.Combobox(r_b, textvariable=b2v, state="readonly", width=16)
        b2.pack(side="left")
        self.L(r_b, "its edge").pack(side="left", padx=S(4))
        b2e = tk.StringVar()
        b2eb = ttk.Combobox(r_b, textvariable=b2e, width=12)
        b2eb.pack(side="left")
        help_ = self.L(dw, "", colour=C["sub"], wraplength=S(420))
        help_.pack(anchor="w", padx=S(14), pady=(S(8), 0))
        foot = row(8)
        foot.pack_configure(pady=S(12))
        chosen = dict(line=None)
        WORDS = {HINGE: "The piece is cut along the line and opens where you click first; it hangs together where you click second, and no other seam changes its length. "
                        "The side without the fold turns.",
                 "Slash and spread": "What lies beyond the line moves away from it, eased in over the width given.",
                 "Lengthen / shorten": "What lies beyond the line moves; a number below 0 shortens.",
                 "Add flare": "The edge gets wider, the far side of the piece stays.", "Add gathers": "The edge gets longer, to be gathered.",
                 "Split piece": "Two pieces, each with an allowance at the new seam and a notch in its middle. Marks stay with the side they are on. "
                                "The new seam needs a step: Add seam.",
                 "Join two pieces": "The two edges must be as long as each other. The marks of both pieces stay."}

        def edges_of(name):
            pc = self.M.piece(name)
            return sorted({q for q in pc.edges if q}) if pc is not None else []

        def fill(*_):
            vals = edges_of(pv.get())
            eb.configure(values=vals)
            if vals and ev.get() not in vals:
                ev.set("hem" if "hem" in vals else "waist" if "waist" in vals else vals[0])
            others = [n for n in names if n != pv.get()]
            b2.configure(values=others)
            if others and b2v.get() not in others:
                b2v.set(others[0])
            fill_b2()

        def fill_b2(*_):
            vals = edges_of(b2v.get())
            b2eb.configure(values=vals)
            if vals and b2e.get() not in vals:
                b2e.set(vals[0])

        def paint(*_):
            """Only the rows this operation uses, and the line as it is chosen."""
            which, line = op.get(), chosen["line"]
            if line is not None and line[0] != pv.get():
                chosen["line"] = line = None
            for f, on in ((r_line, which in LINE), (r_at, which in LINE and which != HINGE and line is None), (r_am, which not in ("Split piece", "Join two pieces")),
                          (r_edge, which in ("Add flare", "Add gathers", "Join two pieces")), (r_b, which == "Join two pieces")):
                f.pack_forget()
                if on:
                    f.pack(fill="x", padx=S(14), pady=(S(6), 0), before=help_)
            for q in (l_wide, e_wide):
                q.pack_forget()
                if which in ("Slash and spread", "Lengthen / shorten"):
                    q.pack(side="left", padx=(S(8), 0))
            b_line.configure(text="Draw it on the piece..." if line is None else "%s %s long; draw another..." % (w.number(math.dist(line[1], line[2])), w.unit))
            help_.configure(text=WORDS[which])
            board.cut = None if line is None or which not in LINE else (line[0], line[1], line[2], which == HINGE)
            board.redraw()

        def draw():
            dw.withdraw()

            def got(name, a=None, b=None):
                if not dw.winfo_exists():
                    return
                if name is not None:
                    pv.set(name)
                    fill()
                    chosen["line"] = (name, [float(v) for v in a], [float(v) for v in b])
                paint()
                dw.deiconify()
                dw.lift()
            board.start_line(got, "Cut line: click where the cut opens, then where it hinges. Escape stops." if op.get() == HINGE else
                             "Cut line: click on both sides of the piece. Escape stops.")

        def close():
            board.cut = None
            if board.line is not None:
                board.line_done = None
                board.end_line()
            dw.destroy()
            board.redraw()

        def ok():
            name, which = pv.get(), op.get()
            line = None if chosen["line"] is None or which not in LINE else [chosen["line"][1], chosen["line"][2]]
            axis = 0 if av.get() == "down" else 1
            try:
                at, amount, width = w.read(atv.get(), 0.0), w.read(amv.get(), 20.0), w.read(wv.get(), 40.0)
                if which == HINGE:
                    if line is None:
                        raise ValueError("draw the cut line on the piece first")
                    self.M.hinge_spread(name, line, amount=amount)
                elif which == "Slash and spread":
                    self.M.slash_spread(name, axis=axis, at=at, amount=amount, width=width, line=line)
                elif which == "Lengthen / shorten":
                    self.M.lengthen_shorten(name, at=at, amount=amount, axis=axis, width=width, line=line)
                elif which == "Add flare":
                    self.M.flare_piece(name, ev.get(), amount=amount)
                elif which == "Add gathers":
                    self.M.flare_piece(name, ev.get(), amount=amount, gather=True)
                elif which == "Split piece":
                    self.M.split_freeform_piece(name, normal=(1.0, 0.0) if axis == 0 else (0.0, 1.0), at=at, line=line)
                elif which == "Join two pieces":
                    if not b2v.get() or b2v.get() == name:
                        raise ValueError("choose two different pieces to join")
                    self.M.join_freeform_pieces(name, ev.get(), b2v.get(), b2e.get())
            except (TypeError, ValueError) as ex:
                help_.configure(text="Not done: %s." % ex)
                w.status("Not done: %s" % ex, warn=True)
                return
            close()
            w.all_new()
            w.status("%s: the operation is saved with the design; Undo puts it back." % which)
        b_line.configure(command=draw)
        box.bind("<<ComboboxSelected>>", lambda e: (fill(), paint()))
        ob.bind("<<ComboboxSelected>>", paint)
        b2.bind("<<ComboboxSelected>>", fill_b2)
        dw.protocol("WM_DELETE_WINDOW", close)
        dw.bind("<Escape>", lambda e: close())
        ttk.Button(foot, text="Do it", style="Design.Accent.TButton", command=ok).pack(side="right")
        ttk.Button(foot, text="Cancel", style="Design.TButton", command=close).pack(side="right", padx=S(6))
        fill()
        paint()
        dw.op, dw.amount, dw.piece, dw.chosen, dw.draw, dw.ok, dw.paint, dw.close = op, amv, pv, chosen, draw, ok, paint, close       # (for the app's own test)
        return dw

    def free_marks(self):
        """Add a notch, button, buttonhole, text or an internal line to a custom piece."""
        import freeform
        names = self._custom_names()
        if not names:
            self.w.messagebox.showinfo("Design", "Draw a custom piece first.", parent=self.w.win)
            return
        dw = self.tk.Toplevel(self.w.win)
        dw.title("Marks on a piece")
        dw.configure(bg=self.C["card"])
        dw.transient(self.w.win)
        pv = self.tk.StringVar()
        box = self.ttk.Combobox(dw, textvariable=pv, state="readonly", width=30, values=names)
        box.current(0)
        box.pack(padx=self.S(14), pady=(self.S(12), self.S(4)))
        kv = self.tk.StringVar(value="notch")
        kinds = ["notch", "internal line", "text", "button", "buttonhole"]
        kb = self.ttk.Combobox(dw, textvariable=kv, state="readonly", width=30, values=kinds)
        kb.pack(padx=self.S(14))
        row = self.tk.Frame(dw, bg=self.C["card"])
        row.pack(fill="x", padx=self.S(14), pady=self.S(6))
        xv, yv = (self.tk.StringVar(value=self.w.number(20)) for _ in range(2))
        for label, var in (("x", xv), ("y", yv)):
            self.L(row, label).pack(side="left")
            self.ttk.Entry(row, textvariable=var, width=7).pack(side="left", padx=self.S(4))
        self.L(row, self.w.unit, colour=self.C["sub"]).pack(side="left")
        tv = self.tk.StringVar()
        self.L(row, "text/letter").pack(side="left", padx=(self.S(8), 0))
        self.ttk.Entry(row, textvariable=tv, width=10).pack(side="left", padx=self.S(4))
        row2 = self.tk.Frame(dw, bg=self.C["card"])
        row2.pack(fill="x", padx=self.S(14))
        sv = self.tk.StringVar(value=self.w.number(10))
        self.L(row2, "size/radius").pack(side="left")
        self.ttk.Entry(row2, textvariable=sv, width=6).pack(side="left", padx=self.S(4))
        lv = self.tk.StringVar(value="0,0; %s,0" % self.w.number(100))
        self.L(row2, "line: x,y; x,y").pack(side="left", padx=(self.S(8), 0))
        self.ttk.Entry(row2, textvariable=lv, width=20).pack(side="left", padx=self.S(4))
        curved = self.tk.BooleanVar(value=False)
        row4 = self.tk.Frame(dw, bg=self.C["card"])
        row4.pack(fill="x", padx=self.S(14), pady=(self.S(8), 0))
        self.ttk.Button(row4, text="Click it on the piece...", style="Design.TButton", command=lambda: click()).pack(side="left")
        self.ttk.Checkbutton(row4, text="a curved line", variable=curved, style="Design.TCheckbutton").pack(side="left", padx=self.S(8))
        self.L(dw, "Coordinates are in %s from the piece's original top-left corner." % self.w.unit,
               colour=self.C["sub"], wraplength=self.S(380)).pack(anchor="w", padx=self.S(14), pady=self.S(6))
        row3 = self.tk.Frame(dw, bg=self.C["card"])
        row3.pack(fill="x", padx=self.S(14), pady=self.S(12))

        def points():
            out = []
            for part in lv.get().split(";"):
                x, y = part.split(",")
                out.append([self.w.read(x, 0.0), self.w.read(y, 0.0)])
            return out

        def click():
            """The places are clicked on the board: one, or for a line as many as it needs and then Enter."""
            line, board = kv.get() == "internal line", self.w.board
            dw.withdraw()

            def got(pts):
                if not dw.winfo_exists():
                    return
                if pts:
                    on = board.piece_at(*pts[0])
                    if on is not None and on[0].name in names:
                        pv.set(on[0].name)
                    off = self.M.pos.get(pv.get(), (0.0, 0.0))
                    pts = [[float(p[0] - off[0]), float(p[1] - off[1])] for p in pts]
                    if line:
                        lv.set("; ".join("%s,%s" % (self.w.number(x), self.w.number(y)) for x, y in pts))
                    else:
                        xv.set(self.w.number(pts[0][0]))
                        yv.set(self.w.number(pts[0][1]))
                dw.deiconify()
                dw.lift()
            board.start_polygon(done=got, most=None if line else 1, words="Click the places of the line, then Enter; Escape stops. Alt leaves the 10 mm grid." if line else
                                "Click where the %s goes; Escape stops. Alt leaves the 10 mm grid." % kv.get())

        def ok():
            name, kind = pv.get(), kv.get()
            try:
                x, y = self.w.read(xv.get(), 20.0), self.w.read(yv.get(), 20.0)
                size = self.w.read(sv.get(), 10.0)
                if kind == "notch":
                    self.M.edit_freeform(freeform.add_notch, name, [x, y],
                                         letter=tv.get().strip() or None)
                elif kind == "internal line":
                    import freeform_edit
                    self.M.edit_freeform(freeform.add_internal_line, name, freeform_edit.smooth_line(points()) if curved.get() else points(), style="mark")
                elif kind == "text":
                    self.M.edit_freeform(freeform.add_text, name, [x, y], tv.get() or "TEXT", size=size)
                elif kind in ("button", "buttonhole"):
                    self.M.edit_freeform(freeform.add_button, name, [x, y], r=size,
                                         hole=kind == "buttonhole")
            except (TypeError, ValueError) as ex:
                self.w.status("Not added: %s" % ex, warn=True)
                return
            dw.destroy()
            self.w.all_new()
        self.ttk.Button(row3, text="Add", style="Design.Accent.TButton", command=ok).pack(side="right")
        self.ttk.Button(row3, text="Cancel", style="Design.TButton", command=dw.destroy).pack(side="right", padx=self.S(6))
        dw.kind, dw.curved, dw.line, dw.click, dw.ok = kv, curved, lv, click, ok       # (for the app's own test)
        return dw

    def free_sa(self):
        """The allowance of every edge of a custom piece, in the person's units."""
        import freeform
        names = self._custom_names()
        if not names:
            self.w.messagebox.showinfo("Design", "Draw a custom piece first.", parent=self.w.win)
            return
        dw = self.tk.Toplevel(self.w.win)
        dw.title("Edge seam allowances")
        dw.configure(bg=self.C["card"])
        dw.transient(self.w.win)
        pv = self.tk.StringVar()
        box = self.ttk.Combobox(dw, textvariable=pv, state="readonly", width=30, values=names)
        box.current(0)
        box.pack(padx=self.S(14), pady=self.S(10))
        outer = self.tk.Frame(dw, bg=self.C["card"])
        outer.pack(fill="both", expand=True, padx=self.S(14))
        cv = self.tk.Canvas(outer, bg=self.C["card"], highlightthickness=0, height=self.S(300))
        sb = self.ttk.Scrollbar(outer, orient="vertical", command=cv.yview)
        cv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        cv.pack(side="left", fill="both", expand=True)
        rows = self.tk.Frame(cv, bg=self.C["card"])
        cv.create_window(0, 0, anchor="nw", window=rows)
        rows.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
        entries = []

        def load(*_):
            for w in rows.winfo_children():
                w.destroy()
            entries.clear()
            d = freeform.piece(self.M.freeform, pv.get())
            if d is None:
                return
            groups = []
            for i, edge in enumerate(d["edges"]):
                if edge not in [g[0] for g in groups]:
                    groups.append([edge, []])
                next(g for g in groups if g[0] == edge)[1].append(i)
            for r, (edge, idx) in enumerate(groups):
                self.L(rows, "%s  (%d segment%s)" % (edge, len(idx), "s" if len(idx) != 1 else "")).grid(
                    row=r, column=0, sticky="w", padx=(0, self.S(8)), pady=self.S(1))
                var = self.tk.StringVar(value=self.w.number(d["sa"][idx[0]]))
                self.ttk.Entry(rows, textvariable=var, width=8).grid(row=r, column=1, pady=self.S(1))
                self.L(rows, self.w.unit, colour=self.C["sub"]).grid(row=r, column=2, sticky="w")
                entries.append((var, idx))
        box.bind("<<ComboboxSelected>>", load)
        load()
        row = self.tk.Frame(dw, bg=self.C["card"])
        row.pack(fill="x", padx=self.S(14), pady=self.S(12))

        def save():
            try:
                d = freeform.piece(self.M.freeform, pv.get())
                vals = list(d["sa"])
                for var, idx in entries:
                    if var.get().strip() == self.w.number(d["sa"][idx[0]]):
                        continue
                    value = self.w.read(var.get(), d["sa"][idx[0]])
                    for i in idx:
                        vals[i] = value
                self.M.edit_freeform(freeform.set_edge_allowances, pv.get(), vals)
            except (TypeError, ValueError) as ex:
                self.w.status("Not changed: %s" % ex, warn=True)
                return
            dw.destroy()
            self.w.all_new()
        self.ttk.Button(row, text="Save", style="Design.Accent.TButton", command=save).pack(side="right")
        self.ttk.Button(row, text="Cancel", style="Design.TButton", command=dw.destroy).pack(side="right", padx=self.S(6))

    def free_steps(self):
        """Edit, reorder, add and remove the custom pieces' sewing steps."""
        import freeform
        def steps():
            return freeform.materialize_steps(self.M.G, self.M.freeform, self.M.m)["steps"]
        dw = self.tk.Toplevel(self.w.win)
        dw.title("Sewing steps")
        dw.configure(bg=self.C["card"])
        dw.transient(self.w.win)
        self.L(dw, "These are the steps for the custom pieces. The garment builder's own steps stay as they are.",
               colour=self.C["sub"], wraplength=self.S(420)).pack(anchor="w", padx=self.S(14), pady=(self.S(12), self.S(6)))
        lb = self.tk.Listbox(dw, width=62, height=12, bg=self.C["bg"], fg=self.C["text"], font=(UIF, 10))
        lb.pack(padx=self.S(14), pady=self.S(4))

        def refresh():
            lb.delete(0, "end")
            items = steps()
            for i, st in enumerate(items):
                lb.insert("end", "%d. %s — %s" % (i + 1, st.get("title", "Sew"),
                                                    " ".join(st.get("body", []))[:70]))
            lb.selection_clear(0, "end")
            if items:
                lb.selection_set(min(getattr(refresh, "at", 0), len(items) - 1))
        refresh()
        row = self.tk.Frame(dw, bg=self.C["card"])
        row.pack(fill="x", padx=self.S(14), pady=self.S(8))

        def chosen():
            sel = lb.curselection()
            return int(sel[0]) if sel else None

        def edit():
            i = chosen()
            if i is None:
                return
            st = steps()[i]
            title = self.w.simpledialog.askstring("Step", "Title:", initialvalue=st.get("title", "Sew"), parent=self.w.win)
            if title is None:
                return
            body = self.w.simpledialog.askstring("Step", "Instructions (use | between lines):",
                                                 initialvalue=" | ".join(st.get("body", [])), parent=self.w.win)
            if body is None:
                return
            self.M.edit_freeform_step(i, title=title, body=[q.strip() for q in body.split("|") if q.strip()])
            refresh.at = i
            refresh()
            self.w.update()

        def move(d):
            i = chosen()
            if i is not None:
                refresh.at = max(0, i + d)
                self.M.move_freeform_step(i, d)
                refresh()
                self.w.update()

        def delete():
            i = chosen()
            if i is not None:
                refresh.at = max(0, i - 1)
                self.M.remove_freeform_step(i)
                refresh()
                self.w.update()

        def add():
            title = self.w.simpledialog.askstring("New step", "Title:", initialvalue="Sew", parent=self.w.win)
            if not title:
                return
            body = self.w.simpledialog.askstring("New step", "Instructions (use | between lines):", parent=self.w.win)
            if body is None:
                return
            self.M.add_freeform_step(title=title, body=[q.strip() for q in body.split("|") if q.strip()])
            refresh.at = len(self.M.freeform.get("steps", [])) - 1
            refresh()
            self.w.update()
        for text, cmd in (("Edit", edit), ("Up", lambda: move(-1)), ("Down", lambda: move(1)),
                          ("Delete", delete), ("Add step", add)):
            self.ttk.Button(row, text=text, style="Design.TButton", command=cmd).pack(side="left", padx=self.S(2))
        self.ttk.Button(row, text="Close", style="Design.Accent.TButton", command=dw.destroy).pack(side="right")

    def free_dart(self):
        """Move one of the garment's darts to another seam of its piece."""
        import freeform
        M = self.M
        ttk = self.ttk
        darts = [(pc.name, i) for pc in M.G.pieces for i in range(len(freeform.dart_lines(pc)))]
        if not darts:
            self.w.messagebox.showinfo("Design", "This design has no dart to move.", parent=self.w.win)
            return
        dw = self.tk.Toplevel(self.w.win)
        dw.title("Move a dart")
        dw.configure(bg=self.C["card"])
        dw.transient(self.w.win)
        self.L(dw, "Which dart?").pack(anchor="w", padx=self.S(14), pady=(self.S(12), self.S(2)))
        pv = self.tk.StringVar()
        which = ttk.Combobox(dw, textvariable=pv, state="readonly", width=34,
                             values=["%s — dart %d" % (n, i + 1) for n, i in darts])
        which.current(0)
        which.pack(padx=self.S(14))
        self.L(dw, "To which seam?").pack(anchor="w", padx=self.S(14), pady=(self.S(10), self.S(2)))
        ev = self.tk.StringVar()
        edges = ttk.Combobox(dw, textvariable=ev, state="readonly", width=34)
        edges.pack(padx=self.S(14))

        def edge_values(*_):
            pc = M.piece(darts[which.current()][0])
            vals = sorted({e for e in pc.edges if e})
            edges.configure(values=vals)
            if vals:
                ev.set("shoulder" if "shoulder" in vals else vals[0])
        which.bind("<<ComboboxSelected>>", edge_values)
        edge_values()
        row_turn = self.tk.Frame(dw, bg=self.C["card"])
        row_turn.pack(fill="x", padx=self.S(14))
        self.L(row_turn, "Turn it").pack(side="left")
        ang = self.tk.StringVar(value="0")
        ttk.Entry(row_turn, textvariable=ang, width=6).pack(side="left", padx=self.S(4))
        self.L(row_turn, "degrees (0 keeps the dart straight)", colour=self.C["sub"]).pack(side="left")
        row = self.tk.Frame(dw, bg=self.C["card"])
        row.pack(fill="x", padx=self.S(14), pady=self.S(12))

        def ok():
            name, i = darts[which.current()]
            edge = ev.get()
            if not edge:
                return
            try:
                turn = float(ang.get() or 0.0)
            except ValueError:
                turn = 0.0
            M.move_dart(name, i, edge, angle=turn)
            dw.destroy()
            self.w.all_new()
            self.w.status("The dart is on the %s%s. Undo puts it back." %
                          (edge, " and turned" if turn else ""))
        ttk.Button(row, text="Move", style="Design.Accent.TButton", command=ok).pack(side="right")
        ttk.Button(row, text="Cancel", style="Design.TButton", command=dw.destroy).pack(side="right", padx=self.S(6))

    def free_seam(self):
        """Sew two edges of custom or drafted pieces together; of a piece that was drawn or imported also only a stretch of an edge."""
        import freeform
        import freeform_edit
        M, S, C, tk, ttk, w, board = self.M, self.S, self.C, self.tk, self.ttk, self.w, self.w.board
        names = [pc.name for pc in M.G.pieces]
        if len(names) < 2:
            w.messagebox.showinfo("Design", "Draw two pieces first.", parent=w.win)
            return None
        dw = tk.Toplevel(w.win)
        dw.title("Add a seam")
        dw.configure(bg=C["card"])
        dw.transient(w.win)
        sides = []
        for label, first in (("First piece", 0), ("Second piece", 1)):
            q = dict(piece=tk.StringVar(value=names[first]), edge=tk.StringVar(), a=tk.StringVar(), b=tk.StringVar(), long=0.0)
            self.L(dw, label).pack(anchor="w", padx=S(14), pady=(S(10), S(2)))
            box = ttk.Combobox(dw, textvariable=q["piece"], state="readonly", width=30, values=names)
            box.pack(padx=S(14))
            q["edges"] = ttk.Combobox(dw, textvariable=q["edge"], state="readonly", width=30)
            q["edges"].pack(padx=S(14), pady=(S(2), 0))
            r = tk.Frame(dw, bg=C["card"])
            r.pack(fill="x", padx=S(14), pady=(S(2), 0))
            self.L(r, "from").pack(side="left")
            q["ea"] = ttk.Entry(r, textvariable=q["a"], width=7)
            q["ea"].pack(side="left", padx=S(4))
            self.L(r, "to").pack(side="left")
            q["eb"] = ttk.Entry(r, textvariable=q["b"], width=7)
            q["eb"].pack(side="left", padx=S(4))
            q["of"] = self.L(r, "", colour=C["sub"])
            q["of"].pack(side="left")
            q["from"] = self.L(dw, "", colour=C["sub"], wraplength=S(330))
            q["from"].pack(anchor="w", padx=S(14))
            box.bind("<<ComboboxSelected>>", lambda _e, q=q: fill(q))
            q["edges"].bind("<<ComboboxSelected>>", lambda _e, q=q: whole(q))
            for k in ("a", "b"):
                q[k].trace_add("write", lambda *_: light())
            sides.append(q)

        def run_of(q, start=0.0, end=None):
            """(length, points, the edge before it, can a stretch of it be sewn) of a chosen edge."""
            d = freeform.piece(M.freeform, q["piece"].get())
            if d is not None and q["edge"].get() in d["edges"]:
                return (*freeform_edit.edge_run(d, q["edge"].get(), start, end), True)
            pc = M.piece(q["piece"].get())
            runs = [np.asarray(r, float) for r in pc.edge_runs(q["edge"].get())] if pc is not None and q["edge"].get() else []
            P = max(runs, key=len) if runs else np.zeros((0, 2))
            return float(np.hypot(*np.diff(P, axis=0).T).sum()) if len(P) > 1 else 0.0, P, "", False

        def fill(q):
            pc = M.piece(q["piece"].get())
            vals = sorted({e for e in pc.edges if e}) if pc is not None else []
            q["edges"].configure(values=vals)
            if vals and q["edge"].get() not in vals:
                q["edge"].set(vals[0])
            whole(q)

        def whole(q):
            """The whole edge, to begin with."""
            q["long"], _P, before, part = run_of(q)
            for k in ("ea", "eb"):
                q[k].configure(state="normal" if part else "disabled")
            q["of"].configure(text="of %s %s" % (w.number(q["long"]), w.unit))
            q["from"].configure(text="Counted from the corner at its %s." % before if part and before != q["edge"].get() else "" if part else "A drafted piece is sewn along the whole edge.")
            q["a"].set(w.number(0))
            q["b"].set(w.number(q["long"]))

        def stretch(q):
            """(from, to) mm, None for the whole edge."""
            a, b = w.read(q["a"].get(), 0.0), w.read(q["b"].get(), q["long"])
            near = 0.6 * (25.4 / 16 if w.unit == "in" else 1.0)          # (a length typed or shown is rounded)
            return None if a < near and b > q["long"] - near else (a, min(b, q["long"]) if b < q["long"] + near else b)

        def light():
            board.shown = []
            for q in sides:
                try:
                    board.shown.append((q["piece"].get(), run_of(q, *(stretch(q) or (0.0, None)))[1]))
                except (TypeError, ValueError):
                    pass                                                # (a number that is being typed)
            board.redraw()
        extra = tk.Frame(dw, bg=C["card"])
        extra.pack(fill="x", padx=S(14), pady=(S(8), 0))
        self.L(extra, "Direction").pack(side="left")
        direction = tk.StringVar(value="as drawn")
        ttk.Combobox(extra, textvariable=direction, state="readonly", width=11, values=["as drawn", "reverse"]).pack(side="left", padx=S(4))
        self.L(extra, "Match").pack(side="left")
        match = tk.StringVar()
        ttk.Entry(extra, textvariable=match, width=8).pack(side="left", padx=S(4))
        self.L(extra, "layer").pack(side="left")
        role = tk.StringVar()
        ttk.Combobox(extra, textvariable=role, width=10, values=["", "shell", "lining", "facing", "interfacing"]).pack(side="left", padx=S(4))
        said = self.L(dw, "", colour=C["warn"], wraplength=S(330))
        said.pack(anchor="w", padx=S(14), pady=(S(6), 0))

        def suggest():
            got = M.freeform_suggestions(sides[0]["piece"].get())
            if not got:
                w.status("No likely partner found for %s." % sides[0]["piece"].get(), warn=True)
                return
            best = got[0]
            for q, k in zip(sides, "ab"):
                q["piece"].set(best[k]["piece"])
                q["edge"].set(best[k]["edge"])
                fill(q)
            w.status("Suggested: %s %s to %s %s (%.0f%% of the length)." % (best["a"]["piece"], best["a"]["edge"], best["b"]["piece"], best["b"]["edge"], 100 * best["ratio"]))

        def as_long():
            """The longer of the two edges only as far as the other goes, from where its stretch begins."""
            try:
                got = [stretch(q) or (0.0, q["long"]) for q in sides]
            except ValueError:
                return
            wide = [b - a for a, b in got]
            k = int(wide[1] > wide[0])
            if run_of(sides[k])[3] and abs(wide[0] - wide[1]) > 0.5:
                sides[k]["b"].set(w.number(got[k][0] + wide[1 - k]))

        def close():
            board.shown = []
            dw.destroy()
            board.redraw()

        def ok():
            A, B = sides
            try:
                if (A["piece"].get(), A["edge"].get()) == (B["piece"].get(), B["edge"].get()):
                    raise ValueError("a seam needs two different edges")
                M.add_freeform_seam(A["piece"].get(), A["edge"].get(), B["piece"].get(), B["edge"].get(), title="%s to %s" % (A["piece"].get(), B["piece"].get()),
                                    direction=direction.get(), match=[q.strip() for q in match.get().replace(",", " ").split()], role=role.get(),
                                    a_stretch=stretch(A), b_stretch=stretch(B))
            except ValueError as ex:
                said.configure(text="Not added: %s." % ex)
                return
            s = M.freeform["seams"][-1]
            close()
            w.all_new()
            w.status("Seam added: %s %s to %s %s." % (s["a"]["piece"], s["a"]["edge"], s["b"]["piece"], s["b"]["edge"]))
        row = tk.Frame(dw, bg=C["card"])
        row.pack(fill="x", padx=S(14), pady=S(12))
        ttk.Button(row, text="Add seam", style="Design.Accent.TButton", command=ok).pack(side="right")
        ttk.Button(row, text="Suggest", style="Design.TButton", command=suggest).pack(side="right", padx=S(6))
        ttk.Button(row, text="As long as the other", style="Design.TButton", command=as_long).pack(side="right")
        ttk.Button(row, text="Cancel", style="Design.TButton", command=close).pack(side="right", padx=S(6))
        dw.protocol("WM_DELETE_WINDOW", close)
        dw.bind("<Escape>", lambda e: close())
        for q in sides:
            fill(q)
        dw.sides, dw.fill, dw.as_long, dw.ok, dw.said, dw.close = sides, fill, as_long, ok, said, close                      # (for the app's own test)
        return dw

    def free_delete(self):
        M = self.M
        ttk = self.ttk
        names = [p["name"] for p in M.freeform.get("pieces", [])]
        if not names:
            self.w.messagebox.showinfo("Design", "This design has no custom piece to delete.", parent=self.w.win)
            return
        dw = self.tk.Toplevel(self.w.win)
        dw.title("Delete a custom piece")
        dw.configure(bg=self.C["card"])
        dw.transient(self.w.win)
        self.L(dw, "Which custom piece?").pack(anchor="w", padx=self.S(14), pady=(self.S(12), self.S(2)))
        pv = self.tk.StringVar()
        box = ttk.Combobox(dw, textvariable=pv, state="readonly", width=32, values=names)
        box.current(0)
        box.pack(padx=self.S(14))
        row = self.tk.Frame(dw, bg=self.C["card"])
        row.pack(fill="x", padx=self.S(14), pady=self.S(12))

        def ok():
            M.remove_freeform_piece(pv.get())
            dw.destroy()
            self.w.all_new()
            self.w.status("%s deleted. Undo puts it back." % pv.get())
        ttk.Button(row, text="Delete", style="Design.Accent.TButton", command=ok).pack(side="right")
        ttk.Button(row, text="Cancel", style="Design.TButton", command=dw.destroy).pack(side="right", padx=self.S(6))

    def free_options(self):
        """Name, fabric, cut, place, grain and fold of a custom piece."""
        import freeform
        M = self.M
        ttk = self.ttk
        docs = M.freeform.get("pieces", [])
        if not docs:
            self.w.messagebox.showinfo("Design", "Draw a custom piece first.", parent=self.w.win)
            return
        dw = self.tk.Toplevel(self.w.win)
        dw.title("Custom piece")
        dw.configure(bg=self.C["card"])
        dw.transient(self.w.win)
        pv = self.tk.StringVar()
        box = ttk.Combobox(dw, textvariable=pv, state="readonly", width=30,
                           values=[d["name"] for d in docs])
        box.current(0)
        box.pack(padx=self.S(14), pady=(self.S(12), self.S(6)))
        nv, fv, cv, hv, plv, gv, fov, rv = (self.tk.StringVar() for _ in range(8))
        for label, var in (("Name", nv), ("Fabric", fv), ("Place in the 3D view", plv)):
            self.L(dw, label).pack(anchor="w", padx=self.S(14), pady=(self.S(4), 0))
            ttk.Entry(dw, textvariable=var, width=32).pack(padx=self.S(14))
        row = self.tk.Frame(dw, bg=self.C["card"])
        row.pack(fill="x", padx=self.S(14), pady=(self.S(4), 0))
        self.L(row, "Cut").pack(side="left")
        ttk.Spinbox(row, from_=1, to=20, textvariable=cv, width=4).pack(side="left", padx=self.S(4))
        how = ttk.Combobox(row, textvariable=hv, state="readonly", width=10,
                           values=["single", "pair", "two", "fold", "bias"])
        how.pack(side="left", padx=self.S(4))
        row2 = self.tk.Frame(dw, bg=self.C["card"])
        row2.pack(fill="x", padx=self.S(14), pady=(self.S(4), 0))
        self.L(row2, "Grain").pack(side="left")
        grain = ttk.Combobox(row2, textvariable=gv, state="readonly", width=12,
                             values=["as drawn", "lengthwise", "crosswise"])
        grain.pack(side="left", padx=self.S(4))
        self.L(row2, "Fold edge").pack(side="left", padx=(self.S(8), 0))
        fold = ttk.Combobox(row2, textvariable=fov, state="readonly", width=12)
        fold.pack(side="left", padx=self.S(4))
        self.L(row2, "Role").pack(side="left", padx=(self.S(8), 0))
        ttk.Combobox(row2, textvariable=rv, state="readonly", width=10,
                     values=["shell", "lining", "facing", "interfacing", "other"]).pack(side="left", padx=self.S(4))

        def load(*_):
            d = freeform.piece(M.freeform, pv.get())
            if d is None:
                return
            nv.set(d["name"])
            fv.set(d["cuts"][0]["fabric"])
            cv.set(str(d["cuts"][0]["count"]))
            hv.set(d["cuts"][0]["how"])
            plv.set(d.get("place") or "")
            rv.set(d.get("role") or "shell")
            gv.set("as drawn")
            edges = sorted({e for e in d["edges"] if e})
            fold.configure(values=["none"] + edges)
            fov.set("none")
        box.bind("<<ComboboxSelected>>", load)
        load()
        row3 = self.tk.Frame(dw, bg=self.C["card"])
        row3.pack(fill="x", padx=self.S(14), pady=self.S(12))

        def save():
            d = freeform.piece(M.freeform, pv.get())
            if d is None:
                return
            if hv.get() == "fold" and fov.get() == "none":
                self.w.status("A piece cut on the fold needs its fold edge.", warn=True)
                return
            kw = {"cuts": [(fv.get().strip() or "self", max(1, int(cv.get() or 1)), hv.get())],
                  "place": plv.get().strip(), "role": rv.get().strip() or "shell"}
            if nv.get().strip() and nv.get().strip() != d["name"]:
                kw["name"] = nv.get().strip()
            P = np.asarray(d["seam"], float)
            lo, hi = P.min(axis=0), P.max(axis=0)
            mid = (lo + hi) / 2
            if gv.get() == "lengthwise":
                ln = max(20.0, 0.45 * (hi[1] - lo[1]))
                kw["grain"] = {"a": [float(mid[0]), float(mid[1] - ln / 2)],
                               "b": [float(mid[0]), float(mid[1] + ln / 2)]}
            elif gv.get() == "crosswise":
                ln = max(20.0, 0.45 * (hi[0] - lo[0]))
                kw["grain"] = {"a": [float(mid[0] - ln / 2), float(mid[1])],
                               "b": [float(mid[0] + ln / 2), float(mid[1])]}
            if fov.get() != "none":
                got = freeform.fold_edge(d, fov.get())
                if got is not None:
                    kw["fold"] = [got[0]]
                    sa = list(d["sa"])
                    for i in got[1]:
                        sa[i] = 0.0
                    kw["sa"] = sa
            try:
                M.set_freeform_piece(d["name"], **kw)
            except (TypeError, ValueError) as ex:
                self.w.status("Not changed: %s" % ex, warn=True)
                return
            dw.destroy()
            self.w.all_new()
            self.w.status("%s: its fabric, cut and place are changed." % (kw.get("name") or d["name"]))
        ttk.Button(row3, text="Save", style="Design.Accent.TButton", command=save).pack(side="right")
        ttk.Button(row3, text="Cancel", style="Design.TButton", command=dw.destroy).pack(side="right", padx=self.S(6))

    def free_blank(self):
        """A new empty board: pieces drawn there make a garment of their own."""
        w = self.w
        if "custom" not in w.titles:
            w.garments.append(("custom", "Blank / custom"))
            w.titles["custom"] = "Blank / custom"
            self.gbox.configure(values=[t for _, t in w.garments])
        self.gbox.set(w.titles["custom"])
        self.on_garment()

    def free_import(self, path=None, kept=None):
        """Pieces from a pattern file made elsewhere (pattern_io.py): the window that asks how big it is and what is in
        it (import_window.py), then the pieces on this board or on one of their own. kept: how it was set up before (library.py).
        Returns that window."""
        import import_window
        w, M = self.w, self.M
        if path is None:
            from tkinter import filedialog
            path = filedialog.askopenfilename(
                parent=w.win, title="A pattern file", filetypes=[("Pattern pieces", "*.svg *.dxf *.sm2d *.val")],
                initialdir=w.prefs.get("import_dir") or os.path.expanduser("~"))
            if not path:
                return None
            w.prefs["import_dir"] = os.path.dirname(path)

        def put(R, docs, blank):
            if blank and M.key != "custom":
                self.free_blank()
                if M.key != "custom":                    # they would rather not leave the garment that is open
                    w.status("Nothing was imported.")
                    return
            try:
                names = M.import_pieces(docs)
            except ValueError as ex:
                w.status("Nothing was imported: %s" % ex, warn=True)
                return
            w.all_new()
            w.status("%d piece%s from %s on the board. Pair the seams with Add seam; Undo takes %s off again." % (
                len(names), "" if len(names) == 1 else "s", os.path.basename(path), "it" if len(names) == 1 else "them"))
        look = dict(C=self.C, S=self.S, F=lambda size, weight="normal": (UIF, size, weight),
                    button="Design.TButton", accent="Design.Accent.TButton")
        import fit
        who = os.path.splitext(os.path.basename(getattr(w, "path", "") or "this person"))[0]
        return import_window.ImportWindow(w.win, path, put, look, unit=w.unit, kept=kept, person=(who, fit.numeric(M.raw)), extra=None if M.key == "custom" else (
            "on a blank board, not with the %s" % w.titles[M.key].lower(), True))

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
        return ((M.options, live, M.link or not live) != (M.saved[0], M.saved[1], M.saved[2] or not M.saved[1])
                or M.freeform != (M.saved[4] if len(M.saved) > 4 else {}))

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
    def point_typed(self):
        """The exact place of the corner that is selected with Edit points, in the piece's own mm."""
        w, b = self.w, self.w.board
        was = b.point_place()
        try:
            to = [w.read(v.get(), q) for v, q in zip((self.vdx, self.vdy), was)]
            if max(abs(p - q) for p, q in zip(to, was)) > 0.005:
                self.M.freeform_point(b.edit_points, "move_anchor", b.point_sel, xy=to)
        except ValueError as ex:
            w.update()
            return w.status("Not moved: %s." % ex, warn=True)
        w.update()

    def typed(self, *_):
        M, w = self.M, self.w
        if w.board.point_place() is not None:
            return self.point_typed()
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
        at = w.board.point_place()
        if at is not None:
            self.lx.configure(text="at  x")
            self.selinfo.configure(text="corner %d of %s, from the piece's own zero point" % (w.board.point_sel + 1, w.board.edit_points))
            for wdg, v, q in ((self.edx, self.vdx, at[0]), (self.edy, self.vdy, at[1])):
                wdg.state(["!disabled"])
                v.set(w.number(q))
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
        pc = self.M.piece(hit["piece"])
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
