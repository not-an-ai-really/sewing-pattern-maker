#!/usr/bin/env python3
"""
designer.py — see a garment's pattern pieces and change the design with the mouse.

    python tools\\designer.py                          # the vest, for the person open in the app
    python tools\\designer.py --garment jacket --measurements "C:\\...\\people\\Jeff.json"
    python tools\\designer.py --selftest               # the editing model, no window

The window shows every piece 1:1 in mm on a grid (cut line solid, stitching line dashed,
pocket placements, buttons, grain). On the right: the details that can be switched for
this garment (collar style, zip or buttons and how many, each pocket) and the point that
is selected.

    pull an edge or a corner      all of it moves (1 mm steps; arrow keys nudge, Shift = 5 mm), on the board or on
                                  the body. The edge it is sewn to on another piece goes with it, and
                                  a sleeve, collar, hood or waistband sewn to a changed edge is
                                  re-drafted to fit; untick "Move the matching seams too" to
                                  move one side only
    Ctrl and pull                 a part of an edge: a point on the stitching line and what lies within its reach
                                  ("Only a part of it" in the panel does the same without the key)
    drag the inside of a piece    move it on the board
    drag a pocket or buttons      move a pocket placement (with its words) inside the piece; a row
                                  of buttons moves along itself, and dragging its top or bottom
                                  button respaces the row. Marks you have not moved follow the
                                  outline when it is reshaped near them.
    Reach                         how far along the seam the outline follows the point
    Delete                        put the selected edge back, or remove the selected point
    mouse wheel / right-drag      zoom / pan            F  fit everything in the window
    Ctrl+Z / Ctrl+Y               undo / redo (on a Mac also Cmd+Z / Cmd+Shift+Z, Cmd+S saves)
    Finished (under the sketch)   type the finished chest, length, sleeve ... you want and press
                                  Enter: the correction that gives it is kept for this garment only
                                  ("adjust_garment"), on top of the design as it is now
    Compare...                    one detail across its values (each collar, each sleeve length,
                                  with and without a pocket ...): the pieces it changes, overlaid

Everything is redrafted as you go: seam allowances, notches, the cutting layout, the
notions list and the sewing steps all follow, and so does the flat sketch of the finished
garment (front and back, preview.py) beside the drawing board. When an edited edge no longer matches the
edge it is sewn to, the note under the options says by how much. Save writes the design
into the person's file ("design": see design.py); the next "Make my patterns" uses it.
"""
import argparse
import copy
import math
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import design
import fit
import parts
import preview
from drafting import plen

GAP = 45.0            # mm between pieces on the drawing board
PICK_PX = 9           # px: how close a click must be to a point or to the stitching line
DEFAULT_REACH = 120.0
MAC = sys.platform == "darwin"
UIF = "Helvetica Neue" if MAC else "Segoe UI"   # the window's text
ALT = 0x10 if MAC else 0x20000                  # Option on a Mac, Alt on Windows (event.state)
CTRL = 0x8 if MAC else 0x4                      # Command on a Mac, Ctrl on Windows


class Model:
    """Everything the window edits, without the window: options + outline points of one
    garment for one person, redrafted on every change."""

    def __init__(self, raw, m, key, name=None, printed=None):
        self.raw, self.m, self.name = raw, m, name
        self.printed = printed          # (garment, person data) -> manifest of the print, or None
        self.pos = {}
        self.move = "fit"               # what a pull on a seam does: "fit" (in / out) or "line" (moves the seam)
        self.whole = True               # a pull takes the whole edge, corner to corner; else the outline round one point
        self.load(key)

    def take_over(self, raw, m):
        """The person's data as another window has just saved it. What is not saved here stays: this
        garment's design as shown. Returns True when the measurements are others."""
        raw, body = copy.deepcopy(raw), m != self.m
        if raw == self.raw and not body:
            return False
        own = {k: (self.raw.get(k) or {}).get(self.key) for k in ("design", "adjust_garment")}
        same, dirty = all((raw.get(k) or {}).get(self.key) == v for k, v in own.items()), self.dirty
        if dirty and not same:
            for k, v in own.items():
                sub = dict(raw.get(k) or {})
                sub.pop(self.key, None)
                raw[k] = dict(sub, **({self.key: v} if v else {}))
                if not raw[k]:
                    del raw[k]
        rest = lambda d: {k: v for k, v in d.items() if k not in ("design", "adjust_garment", "_checks", "outfits")}
        other = body or rest(raw) != rest(self.raw)
        self.raw, self.m = raw, m
        if not dirty and not same:                            # (a finished size typed in the preview, say)
            key, self.key = self.key, None
            self.load(key)
        elif other:
            self.build()
        return body

    # ---- state
    def load(self, key, version=design.CURRENT):
        """Open a garment's design: its selected version (or the named one; None = the
        standard design)."""
        if getattr(self, "key", None) != key:                 # another garment: nothing of it is changed yet
            self.saved_own = copy.deepcopy((self.raw.get("adjust_garment") or {}).get(key) or {})
            self._renamed = False
        self.key = key
        D = design.for_garment(self.raw, key, version)
        self.options, self.edits, self.link = D["options"], D["edits"], D["link"]
        self.version = D["version"] if version == design.CURRENT else version
        self.saved = self.state()
        self.saved_version = design.current_version(self.raw, key)
        self.sel = None
        self.undo, self.redo = [], []
        self.build(relayout=True)

    # ---- versions (design.py): the person's data changes at once; Save writes the file
    def versions(self):
        return design.versions(self.raw, self.key)

    def select_version(self, name):
        """Show another saved version (None = the standard design); unsaved changes to the
        one shown are dropped (the window asks first)."""
        design.select_version(self.raw, self.key, name)
        saved = self.saved_version
        self.load(self.key, name)
        self.saved_version = saved

    def new_version(self, name):
        """A new version, a copy of what is shown now (unsaved changes included). Returns its name."""
        saved = self.saved_version
        n = design.new_version(self.raw, self.key, name, copy_of=None)
        design.store(self.raw, self.key, self.options, self.edits, link=self.link, version=n)
        self.load(self.key, n)
        self.saved_version = saved
        return n

    def rename_version(self, name):
        if not self.version:
            return None
        n = design.rename_version(self.raw, self.key, self.version, name)
        if self.saved_version == self.version:
            self.saved_version = n
        self.version = n
        self._renamed = True
        return n

    def delete_version(self):
        if self.version:
            saved = self.saved_version
            design.delete_version(self.raw, self.key, self.version)
            self.load(self.key, None)
            self.saved_version = saved
            self._renamed = True

    def state(self):
        """What undo and Save compare: the design, and this garment's own corrections from a
        changed finished measurement (set_finished)."""
        return copy.deepcopy((self.options, self.edits, self.link,
                              ((self.raw.get("adjust_garment") or {}).get(self.key) or {})))

    def _set_own(self, own):
        allg = self.raw.setdefault("adjust_garment", {})
        if own:
            allg[self.key] = copy.deepcopy(own)
        else:
            allg.pop(self.key, None)
        if not allg:
            self.raw.pop("adjust_garment", None)

    def push(self):
        self.undo.append(self.state())
        del self.undo[:-100]
        self.redo = []

    def step(self, back=True):
        src, dst = (self.undo, self.redo) if back else (self.redo, self.undo)
        if not src:
            return False
        dst.append(self.state())
        self.options, self.edits, self.link, own = src.pop()
        self._set_own(own)
        self.sel = None
        self.build()
        return True

    @property
    def dirty(self):
        live = [e for e in self.edits if design.counts(e)]
        return ((self.options, live, self.link or not live) != (
            self.saved[0], self.saved[1], self.saved[2] or not self.saved[1])
            or self.state()[3] != getattr(self, "saved_own", self.state()[3])
            or self.version != self.saved_version or getattr(self, "_renamed", False))

    def live_cfg(self):
        """The person's data with the design as shown now (saved or not)."""
        cfg = {k: v for k, v in self.raw.items() if k != "design"}
        v = self.version or design.OLD_NAME
        cfg["design"] = {self.key: {"current": v, "versions": {
            v: {"options": self.options, "edits": self.edits, "link": self.link}}}}
        return cfg

    def finished(self):
        """[(label, mm, can be typed)] the garment's finished measurements as drafted now."""
        return [(l_, v, l_ in fit.FINISHED_EDIT) for l_, v in self.G.finished]

    def set_finished(self, label, target):
        """Change a finished measurement (chest, length, sleeve ...) to `target` mm for this
        garment only (wardrobe.set_finished, on the design as shown): the correction that moves
        it goes into the person's "adjust_garment". A length past that correction's limit is made up by
        a longer (shorter) hem, a pull like any other. Undoable. Returns (mm now, note)."""
        import finished
        import wardrobe as W
        self.push()
        cfg = copy.deepcopy(self.live_cfg())
        now, _key, _val, note = W.set_finished(cfg, self.m, self.key, label, float(target))
        self._set_own(((cfg.get("adjust_garment") or {}).get(self.key)) or {})
        self.build()
        names, edge = finished.HEMS.get(finished.plain(label), ((), None))
        pc = next((self.piece(n) for n in names if self.piece(n) is not None), None)
        if pc is not None and edge in pc.edges and abs(float(target) - now) > 1.0:
            k = self.hem_pull(pc.name, edge, float(target) - now)
            self.stay_in_shape(k)
            now = dict(self.G.finished).get(label)
            note = "the last %.0f mm as a pulled hem" % math.hypot(*self.edits[k]["d"]) if design.counts(self.edits[k]) else note
            self.sel = None
            self.tidy()
        return now, note

    def hem_pull(self, name, edge, mm):
        """Pull a whole edge mm further out of its piece, with the edit that moves it already or a new one. Returns its place."""
        import edges
        R = self.rim(name)
        k = next(k for k, ns in enumerate(R.names) if edge in ns)
        q = R.S[R.spans[k]]
        at = edges.along(q, edges.arcs(q), edges.arcs(q)[-1] / 2)[0]
        undo = list(self.undo)
        e = self.grab_edge(dict(piece=name, kind="edge", k=k, i=None, at=[float(v) for v in at], names=()), "fit")
        self.undo = undo                                      # (the caller's step takes it back too)
        n = self.across(e)
        n = n if n is not None else R.out(k)
        self.hold_on(e)
        self.set_d(e, *(np.array(self.edits[e]["d"]) + n * mm), undoable=False)
        return e

    def option_values(self, key):
        """[(value, label)] to compare for one option: off / on, every choice, or the lowest,
        middle and highest number."""
        _, _, kind, _, extra = next(o for o in design.OPTIONS.get(self.key, []) if o[0] == key)
        if kind == "bool":
            return [(False, "without"), (True, "with")]
        if kind == "int":
            lo, hi = extra
            return [(v, str(v)) for v in sorted({lo, (lo + hi) // 2, hi})]
        return list(extra)

    def compare(self, key):
        """One option across its values, the rest of the design as shown (IMPROVEMENTS.md, 20).
        Returns (labels, rows): rows = [(piece name, [stitching line relative to its top
        point, or None where that value has no such piece])] for every piece whose outline
        changes with the option or that only some values have."""
        import wardrobe as W
        vals = self.option_values(key)
        builds = []
        for v, _lab in vals:
            cfg = self.live_cfg()
            ver = next(iter(cfg["design"][self.key]["versions"].values()))
            ver["options"] = design.clean_options(self.key, dict(self.options, **{key: v}))
            builds.append({pc.name: pc for pc in W.build_garment(self.key, cfg, self.m).pieces})
        names = list(dict.fromkeys(n for b_ in builds for n in b_))

        def rel(pc):
            S_ = np.asarray(pc.seam, float)
            top = S_[S_[:, 1] <= S_[:, 1].min() + 0.5]
            return S_ - top[np.argmin(top[:, 0])]

        def sig(q):
            return None if q is None else (round(plen(list(q) + [q[0]]), 1), tuple(np.round(np.ptp(q, axis=0), 1)))
        rows = []
        for n in names:
            series = [rel(b_[n]) if n in b_ else None for b_ in builds]
            if len({sig(q) for q in series}) > 1:
                rows.append((n, series))
        return [lab for _, lab in vals], rows

    def build(self, relayout=False):
        import wardrobe as W
        self.G = W.build_garment(self.key, self.live_cfg(), self.m, name=self.name)
        for pc in self.G.pieces:
            if not hasattr(pc, "seam0"):
                pc.seam0 = pc.seam
        self.notes = list(self.G.design_notes)
        # pieces that no longer match the print you have (paper.py manifests): None = no print
        self.changed = None
        base = self.printed(self.key, self.design_cfg()) if self.printed else None
        if base:
            old = base.get("pieces") or {}
            cut = self.G
            if base.get("shrink"):             # printed larger for a fabric that shrinks: compare alike
                import copy
                cut = copy.deepcopy(self.G)
                W.add_shrinkage(cut, *base["shrink"])
            self.changed = [pc.name for pc in cut.pieces
                            if (old.get(pc.name) or {}).get("fingerprint") != pc.fingerprint()]
        own = tuple(g["name"].lower() + " inside " for pc in self.G.pieces for g in getattr(pc, "part_marks", ()))
        for label, a, b, tol in self.G.checks:
            if (own and label.startswith(own)) or design.FOLDED in label:      # (said in words already: parts.check, design._say_folded)
                continue
            if not ((a >= b) if tol is None else abs(a - b) <= tol):
                self.notes.append("Seam check failed: %s (%.0f vs %.0f mm)." % (label, a, b))
        names = {pc.name for pc in self.G.pieces}
        if relayout or not names & set(self.pos):
            self.layout()
        elif names != set(self.pos):
            self.layout_new()

    def design_cfg(self):
        """The person's data with the version shown selected (what a build would use)."""
        cfg = dict(self.raw)
        if self.version:
            cfg = __import__("copy").deepcopy(self.raw)
            design.select_version(cfg, self.key, self.version)
        return cfg

    def layout(self):
        """Pieces in rows on the drawing board, tallest first; positions stay put while editing."""
        pcs = sorted(self.G.pieces, key=lambda p: -(p.bbox[3] - p.bbox[2]))
        area = sum((p.bbox[1] - p.bbox[0] + GAP) * (p.bbox[3] - p.bbox[2] + GAP) for p in pcs)
        limit = max(max(p.bbox[1] - p.bbox[0] for p in pcs) + 1, 1.5 * math.sqrt(area))
        self.pos = {}
        x = y = rowh = 0.0
        for pc in pcs:
            bx0, bx1, by0, by1 = pc.bbox
            if x > 0 and x + (bx1 - bx0) > limit:
                x, y, rowh = 0.0, y + rowh + GAP, 0.0
            self.pos[pc.name] = np.array([x - bx0, y - by0])
            x += bx1 - bx0 + GAP
            rowh = max(rowh, by1 - by0)

    def layout_new(self):
        """Pieces that came with a part go in rows under the others, which stay where they are."""
        old = [pc for pc in self.G.pieces if pc.name in self.pos]
        self.pos = {pc.name: self.pos[pc.name] for pc in old}
        x0 = min(pc.bbox[0] + self.pos[pc.name][0] for pc in old)
        x1 = max(pc.bbox[1] + self.pos[pc.name][0] for pc in old)
        x, y, rowh = x0, max(pc.bbox[3] + self.pos[pc.name][1] for pc in old) + GAP, 0.0
        for pc in sorted((pc for pc in self.G.pieces if pc.name not in self.pos), key=lambda p: -(p.bbox[3] - p.bbox[2])):
            bx0, bx1, by0, by1 = pc.bbox
            if x > x0 and x + (bx1 - bx0) > x1:
                x, y, rowh = x0, y + rowh + GAP, 0.0
            self.pos[pc.name] = np.array([x - bx0, y - by0])
            x += bx1 - bx0 + GAP
            rowh = max(rowh, by1 - by0)

    def make_room(self, name):
        """A piece that grew over its neighbours on the board pushes them aside. True when one had to move."""
        box = lambda pc: np.array(pc.bbox, float) + np.repeat(self.pos[pc.name], 2)
        todo, moved = [name], False
        for _ in range(200):
            if not todo:
                break
            a = self.piece(todo.pop(0))
            for pc in self.G.pieces if a is not None else ():
                if pc is a or pc.name == name:
                    continue
                A, B = box(a), box(pc)
                over = np.array([A[1] - B[0], B[1] - A[0], A[3] - B[2], B[3] - A[2]])          # to its right, its left, under it, over it
                if (over <= 2.0).any():
                    continue
                way = 0 if over[0] < over[2] and A[0] < B[0] else 2
                self.pos[pc.name] = self.pos[pc.name] + (np.array([1.0, 0.0]) if way == 0 else np.array([0.0, 1.0])) * (over[way] + GAP / 2)
                todo.append(pc.name)
                moved = True
        return moved

    def piece(self, name):
        return next((pc for pc in self.G.pieces if pc.name == name), None)

    def extent(self):
        xs, ys = [], []
        for pc in self.G.pieces:
            bx0, bx1, by0, by1 = pc.bbox
            o = self.pos[pc.name]
            xs += [bx0 + o[0], bx1 + o[0]]
            ys += [by0 + o[1], by1 + o[1]]
        return min(xs), min(ys), max(xs), max(ys)

    # ---- picking (world mm = piece mm + the piece's place on the board)
    def nearest(self, wx, wy):
        """Closest point of any stitching line: (distance mm, piece, segment index, t, world xy)."""
        best = None
        for pc in self.G.pieces:
            p = np.array([wx, wy]) - self.pos[pc.name]
            a = np.array(pc.seam)
            ab = np.roll(a, -1, axis=0) - a
            L2 = np.maximum((ab * ab).sum(axis=1), 1e-12)
            t = np.clip(((p - a) * ab).sum(axis=1) / L2, 0.0, 1.0)
            q = a + ab * t[:, None]
            d = np.hypot(*(q - p).T)
            i = int(np.argmin(d))
            if best is None or d[i] < best[0]:
                best = (float(d[i]), pc, i, float(t[i]), q[i] + self.pos[pc.name])
        return best

    def _index(self, e):
        pc = self.piece(e["piece"])
        if pc is None:
            return None, None
        s0 = np.array(pc.seam0)
        d = np.hypot(*(s0 - np.array(e["at"])).T)
        i = int(np.argmin(d))
        return (pc, i) if d[i] <= design.STALE else (pc, None)

    def linked(self):
        """World positions of the points that moved along on the sewn-to edges."""
        out = []
        for e in self.G.design_linked:
            pc, i = self._index(e)
            if pc is not None and i is not None:
                out.append(np.asarray(pc.seam[i]) + self.pos[pc.name])
        return out

    def set_link(self, on):
        if bool(on) != self.link:
            self.push()
            self.link = bool(on)
            self.build()

    def marks_of(self, pc):
        """The movable marks of a piece (design.marks), named as drafted."""
        return getattr(pc, "marks", None) or design.marks(pc)

    def _mark_handle(self, e):
        pc = self.piece(e["piece"])
        g = next((g for g in self.marks_of(pc) if g["name"] == e["mark"]), None) if pc else None
        if g is None:
            return None
        q = design.mark_points(pc, g, with_texts=False)
        u = design.mark_axis(pc, g["name"]) if e.get("end") else None
        if u is not None:
            t = q @ u
            c = q[int(np.argmin(t))] if e["end"] == "first" else q[int(np.argmax(t))]
        else:
            c = (q.min(axis=0) + q.max(axis=0)) / 2
        return c + self.pos[pc.name]

    def mark_at(self, wx, wy, tol=0.0):
        """(piece, mark name, end) of the mark under (wx, wy): a button or buttonhole within
        tol of it (the first / last of a row gives end 'first' / 'last'), else the smallest
        placement whose box, grown by tol, holds the point. None when there is none."""
        best = None
        for pc in self.G.pieces:
            p = np.array([wx, wy]) - self.pos[pc.name]
            for g in self.marks_of(pc):
                if g["kind"] == "buttons":
                    items = [(np.asarray(pc.buttons[i][0], float), pc.buttons[i][1]) for i in g["buttons"]]
                    items += [((np.asarray(a, float) + np.asarray(b, float)) / 2,
                               math.hypot(*(np.asarray(b, float) - np.asarray(a, float))) / 2)
                              for a, b in (pc.holes[i] for i in g["holes"])]
                    u = design.mark_axis(pc, g["name"])
                    for c, r in items:
                        if math.hypot(*(p - c)) <= r + tol:
                            end = None
                            if u is not None:
                                ts = [float(q @ u) for q, _ in items]
                                t = float(c @ u)
                                end = "first" if t <= min(ts) + 1 else ("last" if t >= max(ts) - 1 else None)
                            return pc, g["name"], end
                    continue
                if g.get("seam"):                             # a zip lies on the line itself: it is what is grabbed there
                    if parts._along(pc.lines[g["lines"][0]][0], p)[1] <= max(tol, ON_ZIP):
                        return pc, g["name"], None
                    continue
                q = design.mark_points(pc, g, with_texts=False)
                (x0, y0), (x1, y1) = q.min(axis=0) - tol, q.max(axis=0) + tol
                if x0 <= p[0] <= x1 and y0 <= p[1] <= y1:
                    area = (x1 - x0) * (y1 - y0)
                    if best is None or area < best[0]:
                        best = (area, pc, g["name"], None)
        return None if best is None else best[1:]

    def mark_box(self, pc, name):
        """World (x0, y0, x1, y1) of a mark as drawn, or None."""
        g = next((g for g in self.marks_of(pc) if g["name"] == name), None)
        if g is None:
            return None
        q = design.mark_points(pc, g) + self.pos[pc.name]
        return q[:, 0].min(), q[:, 1].min(), q[:, 0].max(), q[:, 1].max()

    def mark_edit(self, pc, name, end=None):
        """Index of the edit that moves this mark; made (d = 0) when there is none yet."""
        for k, e in enumerate(self.edits):
            if design.is_mark(e) and e["piece"] == pc.name and e["mark"] == name and e.get("end") == end:
                self.sel = k
                return k
        self.push()
        e = {"piece": pc.name, "mark": name, "d": [0.0, 0.0]}
        if end:
            e["end"] = end
        self.edits.append(e)
        self.sel = len(self.edits) - 1
        self._just_made = True
        self.build()
        return self.sel

    def handle_pos(self, k):
        """World position of point k as drawn (None when its piece or outline is gone)."""
        if design.is_mark(self.edits[k]):
            return self._mark_handle(self.edits[k])
        pc, i = self._index(self.edits[k])
        if pc is None or i is None:
            return None
        return np.asarray(pc.seam[i]) + self.pos[pc.name]

    def pick(self, wx, wy, tol):
        best = None
        for k in range(len(self.edits)):
            hp = self.handle_pos(k)
            if hp is None:
                continue
            d = math.hypot(hp[0] - wx, hp[1] - wy)
            if d <= tol and (best is None or d < best[0]):
                best = (d, k)
        return None if best is None else best[1]

    # ---- editing
    def add_point(self, pc, i, t, reach=DEFAULT_REACH, move=None):
        n = len(pc.seam0)
        at = np.asarray(pc.seam0[i]) + (np.asarray(pc.seam0[(i + 1) % n]) - np.asarray(pc.seam0[i])) * t
        self.push()
        self.edits.append({"piece": pc.name, "at": [float(at[0]), float(at[1])], "d": [0.0, 0.0],
                           "r": float(reach), "move": move or self.move})
        self.sel = len(self.edits) - 1
        self._just_made = True                       # (adding it and dragging it is one step to undo)
        self.build()
        return self.sel

    # ---- whole edges and corners (edges.py)
    def rim(self, name):
        """A piece's outline as edges between corners: places in it, the same as drafted (seam0) and as shown (seam)."""
        if getattr(self, "_rims_of", None) is not self.G:
            self._rims, self._rims_of = {}, self.G
        if name not in self._rims:
            import edges
            self._rims[name] = edges.rim(self.piece(name))
        return self._rims[name]

    def edge_under(self, name, x, y, tol, corner=0.0):
        """The edge or corner that a place (x, y) on a piece as shown belongs to, or None. tol: how many mm from the
        stitching line still count (outside it, all of the seam allowance does); corner: how many from a corner.
        -> {"piece", "kind": "edge" | "corner" | "fold", "k": which edge, "i": which corner, "at": the place on the outline as
        drafted, "lines": what is lit up for it}."""
        pc = self.piece(name)
        R = self.rim(name) if pc is not None else None
        if R is None or not R.spans:
            return None
        S, p = np.asarray(pc.seam, float), np.array([x, y], float)
        for i in sorted(R.corners, key=lambda i: math.hypot(*(S[i] - p)))[:1]:
            ks = [k for k, idx in enumerate(R.spans) if i in (int(idx[0]), int(idx[-1]))]
            room = min(float(np.hypot(*np.diff(S[R.spans[k]], axis=0).T).sum()) for k in ks)
            if math.hypot(*(S[i] - p)) <= min(corner, 0.3 * room):
                near = [S[R.spans[k]] if int(R.spans[k][0]) == i else S[R.spans[k]][::-1] for k in ks]
                return dict(piece=name, kind="corner", k=ks[0], i=i, at=[float(v) for v in np.asarray(pc.seam0[i])],
                            lines=[_first(q, 60.0) for q in near], names=set().union(*(R.names[k] for k in ks)))
        ab = np.roll(S, -1, axis=0) - S
        t = np.clip(((p - S) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0.0, 1.0)
        d = np.hypot(*(S + ab * t[:, None] - p).T)
        tol = min(tol, 0.3 * min(np.ptp(S[:, 0]), np.ptp(S[:, 1])))     # (the middle of a narrow band is its inside)
        i = int(np.argmin(d))
        while math.hypot(*ab[i]) < 1e-6:
            i = (i + 1) % len(S)
        outside = R.sign * float(ab[i][0] * (p - S[i])[1] - ab[i][1] * (p - S[i])[0]) < 0
        if d[i] > (max(tol, pc.sa[i]) if outside else tol):
            return None
        k = R.span_at.get(i)
        if k is None:
            return None
        a, b = np.asarray(pc.seam0[i], float), np.asarray(pc.seam0[(i + 1) % len(S)], float)
        return dict(piece=name, kind="fold" if R.on_fold(k) else "edge", k=k, i=None, at=[float(v) for v in a + (b - a) * t[i]],
                    lines=[S[R.spans[k]]], names=R.names[k])

    def tidy(self):
        """Edges that were only taken hold of, never moved, leave the list."""
        keep = [e for e in self.edits if design.counts(e) or not design.is_whole(e)]
        gone, self.edits = len(keep) != len(self.edits), keep
        if gone:
            self.sel = None
        return gone

    def grab_edge(self, hit, move=None):
        """The edit that moves what edge_under() found: one that does it already goes on, else a new one (its move still 0)."""
        gone, R = self.tidy(), self.rim(hit["piece"])
        kind, move = hit["kind"], "line" if "yoke seam" in hit["names"] and hit["kind"] == "edge" else move or self.move
        for k, e in enumerate(self.edits):
            if not design.is_whole(e) or e["piece"] != hit["piece"] or e["grab"] != kind or e["move"] != move:
                continue
            if kind == "corner":
                same = R.corner_at(np.array(e["at"])) == hit["i"]
            else:                                             # (a curve goes with the mouse where it is taken hold of: elsewhere it is another pull)
                same = R.edge_at(e["at"]) == hit["k"] and ((R.straight(hit["k"]) and not any("underarm" in x for x in hit["names"]))
                                                           or abs(R.share(hit["k"], e["at"]) - R.share(hit["k"], hit["at"])) < 0.15)
            if same:
                self.sel = k
                self._just_made = False
                if gone:
                    self.build()
                return k
        self.push()
        self.edits.append({"piece": hit["piece"], "at": list(hit["at"]), "d": [0.0, 0.0], "r": DEFAULT_REACH, "move": move, "grab": kind})
        self.sel = len(self.edits) - 1
        self._just_made = True
        self.build()
        return self.sel

    def edge_of(self, k):
        """(piece, its Rim, which edge) of a whole edge that is moved; (piece, Rim, None) of a corner; None when it is gone."""
        e = self.edits[k]
        pc = self.piece(e["piece"])
        R = self.rim(e["piece"]) if pc is not None else None
        if R is None or not R.spans or R.nearest(np.array(e["at"]))[1] > design.STALE:
            return None
        return pc, R, R.edge_at(e["at"]) if e["grab"] == "edge" else None

    def across(self, k):
        """The one direction an edge moves in (out of the piece), or None: a curve and a corner go where the mouse goes."""
        got = self.edge_of(k) if design.is_whole(self.edits[k]) else None
        return got[1].out(got[2]) if got is not None and got[2] is not None and got[1].straight(got[2]) else None

    def set_out(self, k, mm, undoable=True):
        """An edge that moves straight: this many mm out of its piece (a hem: longer)."""
        n = self.across(k)
        if n is not None:
            self.hold_on(k)
            self.set_d(k, *(n * float(mm)), undoable=undoable)

    def moved_lines(self, k):
        """What moves with whole edge or corner k, as shown: [(piece, line, does it move as a whole?)], the edge itself first."""
        at = [q for q, e in enumerate(self.edits) if not design.is_mark(e)]
        if k not in at:
            return []
        out = []
        for i, name, idx, whole in self.G.design_whole:
            pc = self.piece(name) if i == at.index(k) else None
            if pc is not None and max(idx) < len(pc.seam):
                out.append((name, np.asarray(pc.seam, float)[idx], whole))
        return sorted(out, key=lambda q: q[0] != self.edits[k]["piece"])

    def folds(self):
        return sum("folds over" in n for n in self.G.design_notes)

    def hold_on(self, k):
        """A pull on a whole edge or corner begins: how things are now (stay_in_shape, held)."""
        e = self.edits[k]
        self._from = dict(at=list(e["at"]), d=np.array(e["d"], float), folds=self.folds(), went=self._went(k), seen=[])

    def _follows(self, k):
        """The share of its pull that an edge or corner has followed since hold_on(); None: hardly pulled."""
        now, d = self._went(k), np.array(self.edits[k]["d"], float) - self._from["d"]
        far = math.hypot(*d)
        if now is None or self._from["went"] is None or far < 3.0:
            return None
        return float((now - self._from["went"]) @ d) / far ** 2

    def stay_in_shape(self, k):
        """A pull was let go: an edge that was pulled further than it goes, or until a piece folds over itself, is set
        back to the last place that still works. Returns None, or why: "fold" / "room" / "held" (it does not move at all)."""
        f = getattr(self, "_from", None)
        if f is None or k is None or k >= len(self.edits) or not design.is_whole(self.edits[k]) or f["at"] != self.edits[k]["at"]:
            return None
        e, n = self.edits[k], self.across(k)
        d1 = np.array(e["d"], float)
        if math.hypot(*(d1 - f["d"])) < 4.0:
            return None

        pull = d1 - f["d"]
        far = math.hypot(*pull)

        def at(s):
            d = f["d"] + pull * s
            e["d"] = [float(v) for v in (n * round(float(d @ n)) if n is not None else np.round(d))]
            self.build()
            return self.folds() > f["folds"], self._follows(k)
        fold, share = self.folds() > f["folds"], self._follows(k)
        if not fold and (share is None or share >= 0.85):
            return None
        # what the mouse went through on its way there is known already: (share of the pull, does it fold, does it follow)
        seen = sorted((float((d - f["d"]) @ pull) / far ** 2, fo, sh) for d, fo, sh in f["seen"]
                      if abs(float((d - f["d"]) @ [-pull[1], pull[0]])) < 0.17 * max(far * math.hypot(*(d - f["d"])), 1e-9))
        d1_ = list(e["d"])
        small = next(((fo, sh) for s, fo, sh in seen if sh is not None and s < 0.5), None) or at(max(0.12, 6.0 / far))
        if not fold and small[1] is not None and small[1] - share < 0.15:       # it follows by the same share all the way
            if share > 0.35:
                e["d"] = d1_
                self.build()
                return None
            why = self.held(k)
            e["d"] = [float(v) for v in f["d"]]
            self.build()
            self._why = why
            return "held"
        need = None if small[1] is None else min(0.85, small[1] - 0.1)
        bad = lambda fo, sh: fo or (need is not None and sh is not None and sh < need)
        hi = min([s for s, fo, sh in seen if s > 0 and bad(fo, sh)] + [1.0])
        lo = max([s for s, fo, sh in seen if 0 <= s < hi and not bad(fo, sh)] + [0.0])
        for _ in range(6):
            if (hi - lo) * far <= 3.0:
                break
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if bad(*at(mid)) else (mid, hi)
        at(lo)
        return "fold" if fold else "room"

    def _went(self, k):
        """How far the place where edit k holds its edge or corner has moved from where it was drafted: (x, y), or None."""
        got = self.edge_of(k) if design.is_whole(self.edits[k]) else None
        if got is None:
            return None
        pc, R, j = got
        at = np.array(self.edits[k]["at"], float)
        idx = [R.corner_at(at)] if j is None else R.spans[j]
        i = int(idx[int(np.argmin(np.hypot(*(R.S[idx] - at).T)))])
        return np.asarray(pc.seam[i], float) - R.S[i]

    def held(self, k):
        """Why an edge does not go where it is pulled: a collar is as long as its neckline."""
        pc, R, j = self.edge_of(k)
        if j is None:
            i = R.corner_at(np.array(self.edits[k]["at"]))
            if any(R.on_fold(n) for n, idx in enumerate(R.spans) if i in (int(idx[0]), int(idx[-1]))):
                return "this corner lies on the fold and only moves along it"
        q = R.S[R.spans[j]] if j is not None else R.S[:1]
        ends = pc.bbox[1] - pc.bbox[0] > 1.5 * (pc.bbox[3] - pc.bbox[2])
        if ends and abs(q[-1][0] - q[0][0]) > abs(q[-1][1] - q[0][1]):      # the long edge of a band: only its ends hang on another piece
            return "there is no room for it to go further"
        for part, to in (("HEM BAND", "the hem"), ("SLEEVE BAND", "the sleeve"), ("CUFF", "the sleeve"), ("WAISTBAND", "the waist"), ("COLLAR", "the neckline"),
                         ("NECKBAND", "the neckline"), ("HOOD", "the neckline"), ("STAND", "the neckline")):
            if part in pc.name:
                return "the %s is as long as %s it is sewn to: pull that, and it follows" % (pc.name.lower(), to)
        return "there is no room for it to go further"

    def say_whole(self, k):
        """What moving a whole edge or a corner does, in a few words."""
        e, got = self.edits[k], self.edge_of(k)
        d = np.array(e["d"], float)
        if got is None:
            return "%+.0f, %+.0f mm" % (d[0], d[1])
        pc, R, j = got
        sleeve = "SLEEVE" in pc.name
        if j is None:
            i = R.corner_at(np.array(e["at"]))
            names = [x for x in dict.fromkeys((pc.edges[i - 1], pc.edges[i])) if x]
            return "corner of the %s %+.0f, %+.0f mm" % (" and the ".join(_plain(x) for x in names), d[0], d[1])
        names = R.names[j]
        edge = next((x for x in EDGE_WORDS if x in names), sorted(names)[0] if names else "edge")
        far = float(d @ R.out(j)) if R.straight(j) else math.copysign(math.hypot(*d), float(d @ self.outward(k)))
        if edge == "hem":
            return "%s %.0f mm %s" % ("sleeve" if sleeve else "legs" if "inseam" in pc.edges else "hem", abs(far), "longer" if far >= 0 else "shorter")
        if edge == "yoke seam":
            return "yoke seam moved %.0f mm" % abs(far)
        if e["move"] == "line" and self.is_seam(pc, int(R.spans[j][0])):
            onto = pc.name if far < 0 else self.partner(k)
            if self.partner(k) == pc.name:            # a sleeve's one seam: it goes round the arm
                return "%s moved %.0f mm round the %s" % (_plain(edge), abs(far), "arm" if sleeve else "body")
            return "%s moved %.0f mm%s" % (_plain(edge), abs(far), " onto the %s" % onto.lower() if abs(far) >= 0.5 and onto else "")
        if edge == "neck" and not any(x in pc.name for x in ("COLLAR", "BAND", "HOOD")):
            return "neckline %.0f mm %s" % (abs(far), ("lower" if far < 0 else "higher") if abs(d[1]) >= abs(d[0]) else ("wider" if far < 0 else "closer"))
        a, b = EDGE_WORDS.get(edge, ("out", "in"))
        return "%s %.0f mm %s" % ("sleeve" if sleeve and "underarm" in edge else _plain(edge), abs(far), a if far >= 0 else b)

    def drop_if_still(self, k):
        """Take back a point that was only touched, never moved."""
        if k < len(self.edits) and self.edits[k]["d"] == [0.0, 0.0] and self.undo and not design.is_part(self.edits[k]):
            self.options, self.edits, self.link, own = self.undo.pop()
            self._set_own(own)
            self.sel = None
            self.build()

    def start_drag(self, k, wx=None, wy=None):
        e = self.edits[k]
        hp = self.handle_pos(k)
        if design.is_mark(e) or design.is_whole(e):
            # a mark or a whole edge follows the mouse from where it was grabbed
            self._grab = (np.array(e["d"], float), np.array([wx, wy], float) if wx is not None else hp)
            if design.is_whole(e):
                self.hold_on(k)
            self._pushed = getattr(self, "_just_made", False)
            self._just_made = False
            return
        pc = self.piece(e["piece"])
        local = hp - self.pos[pc.name]
        # what the OTHER points add at this spot stays as it is while this one moves
        self._others = local - np.array(e["at"]) - np.array(e["d"])
        self._pushed = getattr(self, "_just_made", False)
        self._just_made = False

    def drag_to(self, k, wx, wy, snap=1.0):
        e = self.edits[k]
        if design.is_mark(e):
            d0, m0 = self._grab
            d = d0 + (np.array([wx, wy], float) - m0)
            pc = self.piece(e["piece"])
            u = design.mark_axis(pc, e["mark"]) if pc is not None else None
            if u is not None:                       # a button row moves along itself only
                d = u * float(d @ u)
            if snap:
                d = np.round(d / snap) * snap
            self.set_d(k, d[0], d[1], undoable=not getattr(self, "_pushed", True))
            self._pushed = True
            return
        if design.is_whole(e):
            d0, m0 = self._grab
            d, n = d0 + (np.array([wx, wy], float) - m0), self.across(k)
            if n is not None:                       # straight across itself
                far = float(d @ n)
                d = n * (round(far / snap) * snap if snap else far)
            elif snap:
                d = np.round(d / snap) * snap
            self.set_d(k, d[0], d[1], undoable=not getattr(self, "_pushed", True))
            self._pushed = True
            self._from["seen"].append((np.array(self.edits[k]["d"], float), self.folds() > self._from["folds"], self._follows(k)))
            return
        pc = self.piece(e["piece"])
        d = np.array([wx, wy]) - self.pos[pc.name] - np.array(e["at"]) - self._others
        if snap:
            d = np.round(d / snap) * snap
        self.set_d(k, d[0], d[1], undoable=not getattr(self, "_pushed", True))
        self._pushed = True

    # ---- parts: pockets, buttons and zips put on by hand (parts.py)
    def catch(self, pc, e, tol=6.0):
        """The part moved a little, to stand level with or above another mark of its piece."""
        F, at = parts.outline(e), np.array(parts.spot(e))
        q = np.vstack([s for s, st in F[:1]])
        mine = [(q[:, 0].min(), q[:, 0].max()), (q[:, 1].min(), q[:, 1].max())]
        best = [None, None]
        for g in self.marks_of(pc):
            if g["name"] == e["mark"] or g["kind"] == "buttons":
                continue
            o = design.mark_points(pc, g, with_texts=False)
            for a in (0, 1):
                lo, hi = o[:, a].min(), o[:, a].max()
                ways = [lo - mine[a][0], hi - mine[a][1]] + ([(lo + hi) / 2 - sum(mine[a]) / 2] if a == 0 else [])
                d = min(ways, key=abs)
                if abs(d) <= tol and (best[a] is None or abs(d) < abs(best[a])):
                    best[a] = d
        return dict(e, at=[float(v + (b if b is not None else round(v) - v)) for v, b in zip(at, best)], d=[0.0, 0.0])

    def fits(self, e, piece, at, free=False, reach=25.0):
        """(the part e at place `at` of a piece as shown, where it fits, None) or (the part there, why not)."""
        e = dict(e, piece=piece, at=[float(at[0]), float(at[1])], d=[0.0, 0.0])
        pc = parts.host_of(self.G, piece)
        if pc is None:
            return e, "nothing can be put on the %s" % piece.lower()
        if e["part"] in ("zip", "seam"):                      # near a seam a zip goes into it, elsewhere it is a pocket's
            edges = parts.seams_of(self.G, pc)
            got, why = parts.in_seam(pc, dict(e, w=max(e["w"], 9 * parts.MM_PER_IN) if e["part"] == "zip" else e["w"]), at, edges, IN_SEAM if e["part"] == "zip" else OFF_SEAM) if edges else (e, "")
            if why is None:
                return (dict(got, side="left") if e["part"] == "zip" and got["edge"] != "cb" else got), None
            if e["part"] == "seam":
                e = dict(parts.as_pocket(e), piece=piece, at=[float(at[0]), float(at[1])])
        ground = parts.Ground(pc, e["mark"])
        if not free:
            c = self.catch(pc, e)
            if ground.why_not(c) is None and (ground.x0 is None or abs(c["at"][0] - ground.x0) > 1.0):
                return c, None
        return parts.place(pc, e, reach, ground)

    def _put(self, k, e):
        """Part k is e, whose place is on the piece as shown: kept where it was drafted."""
        want, back = np.array(e["at"]), self.edits[k]
        self.edits[k] = e
        self.build()
        for _ in range(2):
            pc = self.piece(e["piece"])
            at = parts.shown(pc, e["mark"]) if pc is not None else None
            if at is None:                                    # it did not fit after all
                self.edits[k] = back
                self.build()
                return "it does not fit there"
            off = at - want
            if np.abs(off).max() < 0.3 or not getattr(pc, "edited", False):
                break
            self.edits[k] = e = dict(e, at=[float(v) for v in np.array(e["at"]) - off])
            self.build()
        return None

    def new_part(self, kind, **kw):
        return parts.new(kind, "", (0.0, 0.0), self.edits, **kw)

    def add_part(self, e, piece, at, free=False):
        """A new part e at a place of a piece as shown: (its number among the edits, None) or (None, why not)."""
        got, why = self.fits(e, piece, at, free)
        if why is None:
            self.push()
            self.edits.append(got)
            why = self._put(len(self.edits) - 1, got)
            if why is None:
                self.sel = len(self.edits) - 1
                return self.sel, None
            del self.edits[-1]
            self.undo.pop()
            self.build()
        return None, why

    def carry(self, k, piece, at, free=False, undoable=True, side=None):
        """Part k goes along with the mouse, to another piece too: None, or why it stays where it is.
        side: the side of the body the mouse is on; a part for one side only changes over with it."""
        e = self.edits[k]
        got, why = self.fits(e, piece, at, free)
        if side and got["side"] not in ("both", side):
            got, e = dict(got, side=side), dict(e, piece="")
        if why is None and (got["piece"] != e["piece"] or np.abs(np.array(got["at"]) - parts.shown(self.piece(e["piece"]), e["mark"])).max() > 0.05):
            if undoable:
                self.push()
            why = self._put(k, got)
        return why

    def set_part(self, k, undoable=True, **kw):
        """Another size, side or flap for part k: None, or why it cannot be."""
        e = self.edits[k]
        new = parts.clean(dict(e, **kw))
        if new == parts.clean(e):
            return None
        if e["part"] == "seam":
            if undoable:
                self.push()
            pc = self.piece(e["piece"])
            got, why = parts.in_seam(pc, new, parts.shown(pc, e["mark"]), parts.seams_of(self.G, pc))
            return why or self._put(k, got)
        at = parts.shown(self.piece(e["piece"]), e["mark"])
        got, why = self.fits(new, e["piece"], at if at is not None else parts.spot(e), free=True, reach=40.0)
        if why is None:
            if undoable:
                self.push()
            why = self._put(k, got)
        return why

    def option_behind(self, piece, mark):
        """The detail (an option that is on) that puts this mark on the piece, or None."""
        import wardrobe as W
        for key, _, kind, _, _ in design.OPTIONS.get(self.key, []):
            if kind == "bool" and self.options.get(key):
                cfg = self.live_cfg()
                v = cfg["design"][self.key]["versions"][self.version or design.OLD_NAME]
                v["options"], v["edits"] = dict(self.options, **{key: False}), []
                pc = next((p for p in W.build_garment(self.key, cfg, self.m).pieces if p.name == piece), None)
                if pc is not None and not any(g["name"] == mark for g in design.marks(pc)):
                    return key
        return None

    def take_off(self, k):
        """What was dragged off the garment goes: a part, a pocket the garment comes with (its detail is
        switched off) or one button of a row. How it was before the drag is the last thing on the undo list.
        None, or why not."""
        e = self.edits[k]
        if not design.is_part(e) and self.undo:              # (as it was before the drag)
            self.edits = copy.deepcopy(self.undo[-1][1])
        if design.is_part(e):
            del self.edits[k]
        elif e["mark"] == "buttons":
            lo = next((x[4][0] or 4 for x in design.OPTIONS.get(self.key, []) if x[0] == "buttons"), None)
            if lo is None or self.row(e["piece"]) <= lo:
                return "this row keeps %s" % ("its buttons" if lo is None else "at least %d buttons" % lo)
            self.options = dict(self.options, buttons=self.row(e["piece"]) - 1)
        else:
            key = self.option_behind(e["piece"], e["mark"])
            if key is None:
                return "the %s belongs to this garment" % e["mark"].lower()
            self.options = design.clean_options(self.key, dict(self.options, **{key: False}))
            self.edits = [x for x in self.edits if not (design.is_mark(x) and not design.is_part(x) and (x["piece"], x["mark"]) == (e["piece"], e["mark"]))]
        self.sel = None
        self.build(relayout=not design.is_part(e))
        return None

    def opening(self, piece, at, tol=25.0):
        """True when a place on a piece as shown is at the garment's front opening or its row of buttons."""
        pc = self.piece(piece)
        if pc is None or pc.name not in ("FRONT", "TOP FRONT") or pc.fold:
            return False
        lines = [np.asarray(p, float) for p, st in pc.lines if st == "cf"] + [np.asarray(r, float) for r in pc.edge_runs("cf")]
        return any(np.hypot(*(parts._dense(q) - at).T).min() <= tol for q in lines)

    def row(self, piece):
        """How many buttons the garment's own row on a piece has (a shirt's option can be 0: by its length)."""
        if self.options.get("buttons"):
            return self.options["buttons"]
        pc = self.piece(piece)
        g = next((g for g in self.marks_of(pc) if g["name"] == "buttons"), None) if pc is not None else None
        return 0 if g is None else len(g["holes"]) or len(g["buttons"])

    def closing(self, kind, piece, at):
        """What a button or zip dropped at the front opening does: (words, option, value), (why not, None, None), or
        None when it is not there."""
        if kind not in ("button", "snap", "zip") or not self.opening(piece, at):
            return None
        has = {x[0]: x for x in design.OPTIONS.get(self.key, [])}
        now = self.options.get("closure")
        if kind == "zip":
            if now == "buttons":
                return "close the front with a zip", "closure", "zip"
            has_zip = now == "zip" or any("separating zip" in n for n in self.G.notions)
            return ("the front has a zip already" if has_zip else "this front cannot be changed to a zip yet"), None, None
        if now == "zip":
            return "close the front with buttons", "closure", "buttons"
        if "buttons" in has:
            n, hi = self.row(piece), has["buttons"][4][1]
            return ("add a button to the row (%d)" % (n + 1), "buttons", n + 1) if n < hi else ("this front takes %d buttons at most" % hi, None, None)
        if any("separating zip" in n for n in self.G.notions):
            return "this front closes with a zip only", None, None
        return None

    def set_d(self, k, dx, dy, undoable=True):
        if design.is_part(self.edits[k]):                    # typed or nudged: moved by that much
            e = self.edits[k]
            at = parts.shown(self.piece(e["piece"]), e["mark"])
            return self.carry(k, e["piece"], np.array(at) + [dx, dy], free=True, undoable=undoable) if at is not None else None
        n, most = math.hypot(dx, dy), design.MAX_WHOLE if self.edits[k].get("grab") == "edge" else design.MAX_MOVE
        if n > most:
            dx, dy = dx * most / n, dy * most / n
        if [dx, dy] == self.edits[k]["d"]:
            return
        if undoable:
            self.push()
        self.edits[k]["d"] = [float(dx), float(dy)]
        self.build()

    def seam_at(self, name, x, y, tol):
        """The stitching line of one piece within tol of its own point (x, y): (segment, t, distance), or
        None. (The board's nearest() looks at every piece.)"""
        pc = self.piece(name)
        if pc is None:
            return None
        a = np.array(pc.seam)
        ab = np.roll(a, -1, axis=0) - a
        t = np.clip(((np.array([x, y]) - a) * ab).sum(axis=1) / np.maximum((ab * ab).sum(axis=1), 1e-12), 0.0, 1.0)
        d = np.hypot(*(a + ab * t[:, None] - [x, y]).T)
        i = int(np.argmin(d))
        return (i, float(t[i]), float(d[i])) if d[i] <= tol else None

    def is_seam(self, pc, i):
        """True when segment i of a piece's outline is sewn to another piece edge to edge, so that it can be
        moved as a line."""
        links = design.seam_links(self.G) if self.link else {}
        return any(L.shell and not L.same for L in links.get((pc.name, pc.edges[i]), []))

    def partner(self, k):
        """The name of the piece on the other side of the seam at point k, or None."""
        pc, i = self._index(self.edits[k])
        if pc is None or i is None:
            return None
        from drafting import plen
        for edge in dict.fromkeys(e for e in (pc.edges[i], pc.edges[i - 1]) if e):
            runs = pc.edge_runs(edge)
            for L in design.seam_links(self.G).get((pc.name, edge), []):
                if L.same or not L.shell or L.ka >= len(runs):
                    continue
                s, d = design._on_run_k(runs[L.ka], np.asarray(pc.seam[i], float))
                u = s / max(plen(runs[L.ka]), 1e-9)          # (its links were made on the draft: by share of the edge)
                pc0 = max(L.a[-1], 1e-9) if len(design.seam_links(self.G)[(pc.name, edge)]) == 1 else max(
                    q.a[-1] for q in design.seam_links(self.G)[(pc.name, edge)] if q.ka == L.ka)
                if d < 1.0 and L.a[0] / pc0 - 0.02 <= u <= L.a[-1] / pc0 + 0.02:
                    return L.other
        return None

    def set_move(self, k, move):
        """Make point k move its seam ("line") or take in / let out ("fit")."""
        if design.is_mark(self.edits[k]) or self.edits[k].get("move") == move:
            return
        self.push()
        self.edits[k]["move"] = move
        self.build()

    def outward(self, k):
        """Unit direction out of the piece at point k (on the piece)."""
        n = self.across(k)
        if n is not None:
            return n
        pc, i = self._index(self.edits[k])
        a = np.array(pc.seam)
        t = a[(i + 1) % len(a)] - a[i - 1]
        t = t / max(math.hypot(*t), 1e-9)
        from drafting import signed_area
        s = 1.0 if signed_area(pc.seam) > 0 else -1.0
        return s * np.array([t[1], -t[0]])

    def set_reach(self, k, r, undoable=True):
        if design.is_mark(self.edits[k]) or design.is_whole(self.edits[k]):
            return
        r = max(design.MIN_R, min(design.MAX_R, float(r)))
        if r == self.edits[k]["r"]:
            return
        if undoable:
            self.push()
        self.edits[k]["r"] = r
        self.build()

    def remove(self, k):
        self.push()
        del self.edits[k]
        self.sel = None
        self.build()

    def reset_outlines(self):
        if any(not design.is_part(e) for e in self.edits):
            self.push()
            self.edits = [e for e in self.edits if design.is_part(e)]
            self.sel = None
            self.build()

    def set_option(self, key, value):
        new = design.clean_options(self.key, dict(self.options, **{key: value}))
        if new != self.options:
            self.push()
            self.options = new
            self.sel = None
            self.build(relayout=True)

    def commit(self):
        """Write the design into self.raw as the version shown, and select it (the caller
        saves the file). Changes made to the standard design become a new version."""
        v = self.version
        if v is None and (self.options != design.defaults(self.key) or
                          any(design.counts(e) for e in self.edits)):
            v = design.new_version(self.raw, self.key, design.OLD_NAME, copy_of=None)
        if v is None:
            design.select_version(self.raw, self.key, None)
        else:
            design.store(self.raw, self.key, self.options, self.edits, link=self.link, version=v)
        D = design.for_garment(self.raw, self.key)
        self.options, self.edits, self.link = D["options"], D["edits"], D["link"]
        self.version = self.saved_version = D["version"]
        self._renamed = False
        self.saved = self.state()
        self.saved_own = self.saved[3]
        self.sel = None
        self.build()


# what an edge that moved out of its piece, or into it, did
EDGE_WORDS = {"hem": ("longer", "shorter"), "waist": ("higher", "lower"), "neck": ("higher", "lower"), "shoulder": ("higher", "lower"),
              "side": ("let out", "taken in"), "armhole": ("further out", "further in"), "cap": ("higher", "lower"), "inseam": ("let out", "taken in"),
              "underarm front": ("let out", "taken in"), "underarm back": ("let out", "taken in"), "crotch": ("let out", "taken in"),
              "seat seam": ("let out", "taken in"), "cb": ("let out", "taken in"), "cf": ("further over", "further back"),
              "front edge": ("further over", "further back"), "yoke seam": ("lower", "higher"), "top": ("higher", "lower"), "outer": ("wider", "narrower")}


def _plain(edge):
    """An edge's name for people."""
    return {"cb": "centre back", "cf": "front edge", "cb end": "centre back end", "cf end": "centre front end", "long edge": "long edge",
            "neck": "neckline", "side": "side seam", "cap": "sleeve cap", "underarm front": "sleeve seam",
            "underarm back": "sleeve seam", "outer": "outer edge", "inner": "inner edge"}.get(edge, edge)


def _first(Q, mm):
    """The first mm of a line."""
    Q = np.asarray(Q, float)
    c = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(Q, axis=0).T))])
    n = int(np.searchsorted(c, mm))
    if n >= len(Q):
        return Q
    return np.vstack([Q[:n], [np.interp(mm, c, Q[:, 0]), np.interp(mm, c, Q[:, 1])]])


ON_ZIP = 9.0               # mm from a zip in a seam within which it is the zip that is grabbed, not the seam
OFF_SEAM = 60.0            # mm a zip is pulled away from its seam to take it out
IN_SEAM = 16.0             # mm from a seam within which a zip goes into it


LIGHT = dict(bg="#f3f3f3", card="#ffffff", border="#d0d0d0", text="#1a1a1a", sub="#5f5f5f",
             accent="#0067c0", on_accent="#ffffff", board="#fbfbfb", grid="#e6e9ee", grid2="#d3d8e0",
             piece="#ffffff", seam="#6a6a6a", warn="#b3261e")
DARK = dict(bg="#202020", card="#2b2b2b", border="#3a3a3a", text="#f2f2f2", sub="#a8a8a8",
            accent="#57c8ff", on_accent="#000000", board="#181818", grid="#242628", grid2="#303338",
            piece="#262626", seam="#9a9a9a", warn="#ff8a80")
DASH = {"ref": (2, 4), "fold": (8, 4), "cf": (12, 3, 2, 3), "roll": (12, 3, 2, 3), "place": (5, 3),
        "crease": (14, 4), "balance": (16, 4, 3, 4)}


def open_designer(parent, path, key="vest", **kw):
    """The designer window (design_window.py): the flat pieces and the garment on the body. A Toplevel of
    `parent`; win.model is the Model."""
    import design_window
    return design_window.open_designer(parent, path, key, **kw)


# ------------------------------------------------------------------ selftest + command line

def selftest():
    import wardrobe as W
    raw, m = W.load_measurements(os.path.join(HERE, "..", "models", "measurements.json"))
    raw.pop("design", None)
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))

    M = Model(raw, m, "vest")
    fr = M.piece("FRONT")
    run = fr.edge_runs("side")[0]
    target = (run[0] + run[-1]) / 2 + M.pos["FRONT"]
    hit = M.nearest(target[0] + 2, target[1])
    check(hit[1].name == "FRONT" and hit[1].edges[hit[2]] == "side" and hit[0] < 2.5,
          "a click 2 mm off the front side seam finds it (%s %s, %.1f mm away)" % (
              hit[1].name, hit[1].edges[hit[2]], hit[0]))
    k = M.add_point(hit[1], hit[2], hit[3])
    M.start_drag(k)
    M.drag_to(k, target[0] + 25.4, target[1] + 3.2)
    hp = M.handle_pos(k)
    d = M.edits[k]["d"]
    check(abs(hp[0] - (target[0] + 25.4)) <= 0.51 and abs(hp[1] - (target[1] + 3.2)) <= 0.51 and
          d == [round(d[0]), round(d[1])],
          "dragging the new point: it follows the mouse in 1 mm steps (moved %s)" % M.edits[k]["d"])
    # a second point close by: dragging it must not be thrown off by the first one's pull
    hit2 = M.nearest(hp[0] - 1, hp[1] + 60)
    k2 = M.add_point(hit2[1], hit2[2], hit2[3], reach=60)
    M.start_drag(k2)
    p2 = M.handle_pos(k2)
    M.drag_to(k2, p2[0] - 10, p2[1])
    q2 = M.handle_pos(k2)
    check(abs(q2[0] - (p2[0] - 10)) < 0.6 and abs(q2[1] - p2[1]) < 0.6,
          "a second point on the already moved outline also lands under the mouse")
    check(M.pick(q2[0] + 1, q2[1] + 1, 4) == k2 and M.pick(q2[0] + 30, q2[1] + 30, 4) is None,
          "points are picked within the click tolerance only")
    n_before = len(M.G.pieces)
    M.set_option("chest_pocket", False)
    check(len(M.G.pieces) == n_before - 1 and len(M.edits) == 2 and M.handle_pos(0) is not None,
          "switching the chest pocket off drops its piece and keeps the outline points")
    M.set_option("collar", "none")
    M.set_option("closure", "buttons")
    M.set_option("buttons", 4)
    check(len(M.piece("FRONT").buttons) == 4 and M.piece("STAND COLLAR") is None,
          "collar off, 4 buttons: the front shows 4 buttons and the collar piece is gone")
    while M.step(True):
        pass
    check(not M.edits and M.options == design.defaults("vest") and not M.dirty,
          "undo walks all the way back to the drafted vest")
    while M.step(False):
        pass
    check(len(M.edits) == 2 and M.options["buttons"] == 4 and M.dirty, "redo restores every change")
    M.commit()
    D = design.for_garment(M.raw, "vest")
    check(not M.dirty and len(D["edits"]) == 2 and D["options"]["collar"] == "none" and
          "chest_pocket" in M.raw["design"]["vest"]["options"] and
          "lower_pockets" not in M.raw["design"]["vest"]["options"],
          "saving stores the edits and only the options that differ from the standard design")
    M.reset_outlines()
    for kk, _, _, d, _ in design.OPTIONS["vest"]:
        M.set_option(kk, d)
    M.commit()
    check("design" not in M.raw, "back to standard and saved: nothing is left in the person's file")
    M.load("vest")
    fr = M.piece("FRONT")
    run = fr.edge_runs("side")[0]
    t = (run[0] + run[-1]) / 2 + M.pos["FRONT"]
    hit = M.nearest(t[0], t[1])
    k = M.add_point(hit[1], hit[2], hit[3])
    back0 = M.piece("BACK").edge_len("side")
    M.set_d(k, 20, 0)
    check(len(M.linked()) == 1 and not M.notes and abs(M.piece("BACK").edge_len("side") - back0) > 0.3,
          "matching seams: one point on the front side seam moves the back's side seam too, no warning")
    M.remove(k)
    sl0 = M.piece("SLEEVE") if M.piece("SLEEVE") else None
    M.load("shirt")
    run = M.piece("FRONT").edge_runs("armhole")[0]
    t = run[len(run) // 2] + M.pos["FRONT"]
    hit = M.nearest(t[0], t[1])
    cap0 = M.piece("SLEEVE").edge_len("cap")
    k = M.add_point(hit[1], hit[2], hit[3], reach=90)
    M.set_d(k, -15, 0)
    k2 = M.add_point(*M.nearest(*(np.asarray(M.piece("SLEEVE").seam[5]) + M.pos["SLEEVE"]))[1:4])
    check(abs(M.piece("SLEEVE").edge_len("cap") - cap0) > 2 and not M.notes and M.handle_pos(k2) is not None,
          "a deeper armhole re-drafts the sleeve cap as you drag (%.0f -> %.0f mm), and the re-drafted "
          "sleeve can still be picked and given a point" % (cap0, M.piece("SLEEVE").edge_len("cap")))
    M.load("vest")
    fr = M.piece("FRONT")
    run = fr.edge_runs("side")[0]
    t = (run[0] + run[-1]) / 2 + M.pos["FRONT"]
    hit = M.nearest(t[0], t[1])
    k = M.add_point(hit[1], hit[2], hit[3])
    back0 = M.piece("BACK").edge_len("side")
    M.set_d(k, 20, 0)
    M.set_link(False)
    check(not M.linked() and M.notes and abs(M.piece("BACK").edge_len("side") - back0) < 1e-6,
          "with 'move the matching seams too' off only the front moves, and the mismatch is reported")
    M.commit()
    check(M.raw["design"]["vest"].get("link") is False and not M.dirty, "the choice is saved with the design")
    M.set_link(True)
    M.reset_outlines()
    M.commit()
    M.load("muslin_pants")
    hit = M.nearest(*(np.asarray(M.G.pieces[0].seam[3]) + M.pos[M.G.pieces[0].name]))
    k = M.add_point(hit[1], hit[2], hit[3])
    M.set_d(k, 0, 12)
    check(M.G.pieces[0].edited and not design.OPTIONS.get("muslin_pants"),
          "the fitting muslins have no switchable details but their outlines can be edited too")

    # marks: click inside the vest's chest pocket and drag it (IMPROVEMENTS.md, 6)
    M = Model(copy.deepcopy(raw), m, "vest")
    fr = M.piece("FRONT")
    g = next(g for g in M.marks_of(fr) if g["name"] == "CHEST POCKET")
    q = design.mark_points(fr, g, with_texts=False)
    inside = (q.min(axis=0) + q.max(axis=0)) / 2 + M.pos["FRONT"]
    hit = M.mark_at(*inside)
    check(hit is not None and hit[0].name == "FRONT" and hit[1] == "CHEST POCKET" and M.mark_at(*(inside - 500)) is None,
          "a click inside the chest pocket finds it, a click on empty board does not")
    n_undo = len(M.undo)
    k = M.mark_edit(*hit)
    M.start_drag(k, *inside)
    M.drag_to(k, inside[0] + 19.6, inside[1] + 0.3)
    M.drag_to(k, inside[0] + 20.2, inside[1] - 0.2)
    q2 = design.mark_points(M.piece("FRONT"), g, with_texts=False)
    check(M.edits[k]["d"] == [20.0, 0.0] and np.allclose(q2 - q, [20, 0]) and len(M.undo) == n_undo + 1
          and np.allclose(M.handle_pos(k), inside + [20, 0]),
          "dragging it: the pocket follows the mouse in 1 mm steps (moved %s), as one undo step" % M.edits[k]["d"])
    M.step(back=True)
    check(not M.edits and np.allclose(design.mark_points(M.piece("FRONT"), g, with_texts=False), q),
          "undo puts the pocket back where it was drafted")
    M.step(back=False)
    M.commit()
    check(M.raw["design"]["vest"]["edits"] == [{"piece": "FRONT", "mark": "CHEST POCKET", "d": [20.0, 0.0]}],
          "saving stores the moved pocket in the person's file")
    M.load("vest")
    check(np.allclose(design.mark_points(M.piece("FRONT"), g, with_texts=False), q + [20, 0]),
          "opening the design again shows the pocket where it was moved")
    # a button row: the first button grabbed respaces the row; the row only moves along itself
    M.set_option("closure", "buttons")
    fr = M.piece("FRONT")
    top = min((p_ for p_, _ in fr.buttons), key=lambda p_: p_[1]) + M.pos["FRONT"]
    hit = M.mark_at(*top)
    k = M.mark_edit(*hit)
    M.start_drag(k, *top)
    M.drag_to(k, top[0] + 15, top[1] + 30)
    check(hit[1:] == ("buttons", "first") and M.edits[k]["d"] == [0.0, 30.0] and not M.notes,
          "the top button grabbed: the row is respaced, the drag only goes along the row (%s)" % M.edits[k]["d"])

    # versions (IMPROVEMENTS.md, 8)
    M = Model(copy.deepcopy(raw), m, "vest")
    M.set_option("collar", "none")
    n = M.new_version("no collar")
    check(M.version == n and M.options["collar"] == "none" and M.dirty and " · no collar" in M.G.stamp,
          "New: a version that starts as a copy of what is shown, unsaved changes included")
    M.commit()
    check(not M.dirty and design.current_version(M.raw, "vest") == n, "Save stores it and selects it")
    M.select_version(None)
    check(M.version is None and M.options == design.defaults("vest") and M.dirty,
          "showing the standard design instead is a change to save (it decides what gets built)")
    M.commit()
    check(design.current_version(M.raw, "vest") is None and design.versions(M.raw, "vest") == [n] and not M.dirty,
          "saved: the standard design is built, the version is kept")
    M.select_version(n)
    M.rename_version("no collar, zip")
    M.commit()
    check(design.versions(M.raw, "vest") == ["no collar, zip"] and design.current_version(M.raw, "vest") == "no collar, zip",
          "Rename, then Save: the version has its new name")

    # changed since your print (IMPROVEMENTS.md, 10): the print is the standard vest
    G0 = Model(copy.deepcopy(raw), m, "vest").G
    base = {"pieces": {pc.name: {"fingerprint": pc.fingerprint()} for pc in G0.pieces}}
    M = Model(copy.deepcopy(raw), m, "vest", printed=lambda key, cfg: base if key == "vest" else None)
    same = M.changed == []
    M.set_option("chest_pocket", False)
    check(same and M.changed == ["FRONT"],
          "a print of the standard vest: nothing changed at first; the chest pocket switched off "
          "marks only the front (%s)" % M.changed)
    # a print made larger for a fabric that shrinks (IMPROVEMENTS.md, 26): the design window works
    # at the drafted size and still finds nothing changed
    import wardrobe as W_s
    Gs = copy.deepcopy(G0)
    W_s.add_shrinkage(Gs, 4.0, 1.0)
    base_s = {"shrink": [4.0, 1.0], "pieces": {pc.name: {"fingerprint": pc.fingerprint()} for pc in Gs.pieces}}
    Ms = Model(copy.deepcopy(raw), m, "vest", printed=lambda key, cfg: base_s if key == "vest" else None)
    big = Ms.piece("FRONT").seam
    check(Ms.changed == [] and abs(np.ptp(np.array(big)[:, 1]) - np.ptp(np.array(G0.pieces[1].seam)[:, 1])) < 0.01,
          "a print 4%% larger for shrinkage: the design window shows the drafted size and nothing changed (%s)"
          % Ms.changed)

    # a finished measurement typed in the designer (IMPROVEMENTS.md, 16), on top of an unsaved
    # outline edit: the vest's front side seam pulled out 15 mm
    import wardrobe as W_
    r16 = copy.deepcopy(raw)
    M = Model(r16, m, "vest")
    fr = M.piece("FRONT")
    run = fr.edge_runs("side")[0]
    t = (run[0] + run[-1]) / 2 + M.pos["FRONT"]
    k = M.add_point(*M.nearest(t[0], t[1])[1:4])
    M.set_d(k, 15, 0)
    fin = lambda: dict(M.G.finished)["chest"]
    c0 = fin()
    tee0 = dict(W_.build_garment("tee", r16, m).finished)["chest"]
    now, _note = M.set_finished("chest", c0 + 40)
    own = (r16.get("adjust_garment") or {}).get("vest") or {}
    check(abs(fin() - (c0 + 40)) <= 2 and abs(now - fin()) < 0.01 and own.get("chest_ease") and M.dirty and
          dict(W_.build_garment("tee", r16, m).finished)["chest"] == tee0,
          "the vest's finished chest typed 40 mm larger with its outline edit still unsaved: %.0f -> %.0f mm, as "
          "the vest's own correction (%+.0f), the tee unchanged" % (c0, fin(), own.get("chest_ease", 0)))
    M.step(back=True)
    undone = abs(fin() - c0) < 0.5 and not (r16.get("adjust_garment") or {}).get("vest")
    M.step(back=False)
    check(undone and abs(fin() - (c0 + 40)) <= 2, "undo takes the finished chest back, redo brings it again")
    M.commit()
    check(not M.dirty and (r16.get("adjust_garment") or {}).get("vest", {}).get("chest_ease"),
          "Save keeps it in the person's data")

    # one option across its values (IMPROVEMENTS.md, 20)
    M = Model(copy.deepcopy(raw), m, "tee")
    labs, rows = M.compare("sleeves")
    sl = dict(rows).get("SLEEVE")
    lens = [float(np.ptp(q[:, 1])) for q in sl] if sl and all(q is not None for q in sl) else []
    band = [q is not None for q in dict(rows).get("SLEEVE BAND", [])]
    check([n for n, _ in rows] == ["SLEEVE", "SLEEVE BAND"] and len(lens) == 4 and lens[0] < lens[1] < lens[2]
          and lens[3] < lens[2] and band == [False, False, False, True] and M.options["sleeves"] == "short",
          "compare the tee's sleeves: the sleeve changes, short < three-quarter < long (%s mm), the banded one "
          "is shorter by its band, which only it has; the design shown is left as it was"
          % ", ".join("%.0f" % v for v in lens))
    labs, rows = Model(copy.deepcopy(raw), m, "vest").compare("collar")
    check(labs[0].startswith("Stand") and {n: [q is not None for q in ser] for n, ser in rows} ==
          {"STAND COLLAR": [True, False, False], "COLLAR": [False, True, False]},
          "compare the vest's collars: each collar piece only where it belongs, nothing else changes")
    # whole edges (IMPROVEMENTS.md 46): taken hold of near the line, all of it moves, and what is sewn to it
    import edges
    M = Model(copy.deepcopy(raw), m, "tee")

    def near(name, edge, off, share=0.5):
        """A place `off` mm inside a piece from the middle of an edge."""
        R = M.rim(name)
        j = next(j for j, ns in enumerate(R.names) if edge in ns)
        q = np.asarray(M.piece(name).seam, float)[R.spans[j]]
        return edges.along(q, edges.arcs(q), edges.arcs(q)[-1] * share)[0] - R.out(j) * off

    def pull(name, edge, mm, move=None, steps=6, share=0.5):
        p = near(name, edge, 4.0, share)
        k = M.grab_edge(M.edge_under(name, p[0], p[1], 9.0), move)
        q0 = p + M.pos[name]
        M.start_drag(k, *q0)
        n = M.outward(k)
        for s in range(1, steps + 1):
            q = q0 + n * mm * s / steps
            M.drag_to(k, q[0], q[1])
        return k
    fin = lambda what: dict(M.G.finished)[what]
    long0, wide0 = fin("length, back neck to hem"), fin("chest")
    hem0 = {n: float(np.max(np.asarray(M.piece(n).seam)[:, 1])) for n in ("FRONT", "BACK")}
    k = pull("FRONT", "hem", 60)
    hem1 = {n: float(np.max(np.asarray(M.piece(n).seam)[:, 1])) - hem0[n] for n in hem0}
    check(M.edits[k]["grab"] == "edge" and all(abs(v - 60) < 1.5 for v in hem1.values()) and abs(fin("length, back neck to hem") - long0 - 60) < 1.5
          and len(M.undo) == 1 and not M.notes and {q[0] for q in M.moved_lines(k)} == {"FRONT", "BACK"},
          "the front's hem pulled 60 mm by a place near its line: front %+.0f, back %+.0f mm, finished length %+.0f mm (%s)"
          % (hem1["FRONT"], hem1["BACK"], fin("length, back neck to hem") - long0, M.say_whole(k)))
    n_edits = len(M.edits)
    again = pull("FRONT", "hem", -20, share=0.8)
    check(again == k and len(M.edits) == n_edits and abs(fin("length, back neck to hem") - long0 - 40) < 1.5,
          "taken hold of again elsewhere along the hem, the same move goes on (%+.0f mm)" % (fin("length, back neck to hem") - long0))
    k = pull("FRONT", "side", 15, "fit")
    check(abs(fin("chest") - wide0 - 60) < 2 and M.say_whole(k) == "side seam 15 mm let out", "the side seam let out 15 mm: the chest is %+.0f mm (%s)" % (fin("chest") - wide0, M.say_whole(k)))
    M.set_out(k, -10)
    check(abs(fin("chest") - wide0 + 40) < 2, "a number typed for it: %s" % M.say_whole(k))
    k = pull("FRONT", "side", -400, "line")
    why, far = M.stay_in_shape(k), float(np.array(M.edits[k]["d"]) @ M.across(k))
    check(why in ("fold", "room") and -350 < far < -100 and not M.folds(), "pulled 400 mm across the front, the side seam stops where it still works (%.0f mm)" % far)
    while M.undo:
        M.step()
    k = pull("NECKBAND", "cb end", 20)
    why = M.stay_in_shape(k)
    check(why == "held" and "neckline" in M._why and M.edits[k]["d"] == [0.0, 0.0] and M.tidy() and not M.edits, "the end of the neckband stays: %s" % M._why)
    M.build()
    pc = M.piece("FRONT")
    i = next(i for i in M.rim("FRONT").corners if {pc.edges[i], pc.edges[i - 1]} == {"hem", "side"})
    c0, b0 = np.array(pc.seam[i]), np.asarray(M.piece("BACK").seam, float)
    k = M.grab_edge(M.edge_under("FRONT", c0[0] - 2, c0[1] - 2, 9.0, 9.0), "fit")
    M.start_drag(k, *(c0 + M.pos["FRONT"]))
    M.drag_to(k, *(c0 + [20, 30] + M.pos["FRONT"]))
    c1 = np.array(M.piece("FRONT").seam[i]) if len(M.piece("FRONT").seam) == len(pc.seam) else min(np.asarray(M.piece("FRONT").seam, float), key=lambda q: math.hypot(*(q - c0 - [20, 30])))
    check(M.edits[k]["grab"] == "corner" and math.hypot(*(c1 - c0 - [20, 30])) < 1.0 and np.asarray(M.piece("BACK").seam, float)[:, 1].max() > b0[:, 1].max() + 25,
          "the corner of hem and side seam pulled out and down: both pieces swing there (%s)" % M.say_whole(k))
    hit = M.edge_under("FRONT", 1.0, 400.0, 9.0)
    check(hit is not None and hit["kind"] == "fold", "the centre front is the fold: it cannot be pulled")
    M = Model(copy.deepcopy(raw), m, "tee")
    now, note = M.set_finished("length, back neck to hem", 1100)
    check(abs(now - 1100) <= 1 and "pulled hem" in note and len(M.edits) == 1, "a length of 1100 mm typed for the tee, past what the correction allows: %.0f mm, %s" % (now, note))
    pos0 = dict(M.pos)
    room = any([M.make_room(n) for n in ("FRONT", "BACK")])
    box = lambda n: np.array(M.piece(n).bbox) + np.repeat(M.pos[n], 2)
    lap = [(a, b) for a in M.pos for b in M.pos if a < b and min(box(a)[1], box(b)[1]) > max(box(a)[0], box(b)[0]) + 2 and min(box(a)[3], box(b)[3]) > max(box(a)[2], box(b)[2]) + 2]
    check(room and not lap and any(not np.allclose(M.pos[n], pos0[n]) for n in pos0), "a piece that grew pushes its neighbours aside on the board")
    check(Model(copy.deepcopy(raw), m, "vest").compare("buttons")[1] == [],
          "compare the vest's button count: no outline changes (only marks)")
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main(argv=None):
    import wardrobe as W
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--garment", default="vest")
    ap.add_argument("--measurements", default=W.default_measurements())
    ap.add_argument("--dark", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--shot", help=argparse.SUPPRESS)        # test hook: save a screenshot and quit
    ap.add_argument("--demo", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    import tkinter as tk
    from tkinter import ttk
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk()
    root.withdraw()
    kdpi = max(1.0, root.winfo_fpixels("1i") / 96.0)
    try:
        import sv_ttk
        sv_ttk.set_theme("dark" if args.dark else "light")
    except Exception:
        pass
    path = args.measurements
    if args.shot:                                            # never touch the real file in a test
        tmp = os.path.join(tempfile.mkdtemp(), "person.json")
        with open(path) as f, open(tmp, "w") as g:
            g.write(f.read())
        path = tmp
    win = open_designer(root, path, args.garment, dark=args.dark, scale=kdpi)
    win.bind("<Destroy>", lambda e: e.widget is win and root.quit())
    if args.shot:
        def demo():
            M = win.model
            if args.demo:
                M.set_option("closure", "buttons")
                M.set_option("collar", "point")
                fr = M.piece("FRONT")
                run = fr.edge_runs("side")[0]
                t = (run[0] + run[-1]) / 2 + M.pos["FRONT"]
                hit = M.nearest(t[0], t[1])
                k = M.add_point(hit[1], hit[2], hit[3])
                M.start_drag(k)
                M.drag_to(k, t[0] + 30, t[1] + 10)
                fr_ = M.piece("FRONT")
                g_ = next((g for g in M.marks_of(fr_) if g["name"] == "CHEST POCKET"), None)
                if g_ is not None:                       # and a pocket dragged down and in
                    c_ = design.mark_points(fr_, g_, with_texts=False).mean(axis=0) + M.pos["FRONT"]
                    M.set_d(M.mark_edit(*M.mark_at(*c_)), -15, 25)
            win.geometry("1500x900+0+0")
            win.attributes("-topmost", True)
            win.update()
            win.build_options()
            win.fit()
            win.update_all()
            win.after(600, shoot)

        def shoot():
            from PIL import ImageGrab
            win.lift()
            win.update()
            x, y = win.winfo_rootx(), win.winfo_rooty()
            ImageGrab.grab(bbox=(x, y, x + win.winfo_width(), y + win.winfo_height())).save(args.shot)
            root.quit()
        win.after(700, demo)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
