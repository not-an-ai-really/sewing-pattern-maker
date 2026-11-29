#!/usr/bin/env python3
"""
designer.py — see a garment's pattern pieces and change the design with the mouse.

    python tools\\designer.py                          # the vest, models\\measurements.json
    python tools\\designer.py --garment jacket --measurements "C:\\...\\people\\Jeff.json"
    python tools\\designer.py --selftest               # the editing model, no window

The window shows every piece 1:1 in mm on a grid (cut line solid, stitching line dashed,
pocket placements, buttons, grain). On the right: the details that can be switched for
this garment (collar style, zip or buttons and how many, each pocket) and the point that
is selected.

    click the stitching line      add a point there; drag it to reshape the outline. The edge it
                                  is sewn to on another piece moves with it (diamond marks), and
                                  a sleeve, collar, hood or waistband sewn to a changed edge is
                                  re-drafted to fit; untick "Move the matching seams too" to
                                  move one side only
    drag a point                  move it (1 mm steps; arrow keys nudge, Shift = 5 mm)
    drag a pocket or buttons      move a pocket placement (with its words) inside the piece; a row
                                  of buttons moves along itself, and dragging its top or bottom
                                  button respaces the row. Marks you have not moved follow the
                                  outline when it is reshaped near them.
    Reach                         how far along the seam the outline follows the point
    Delete                        remove the selected point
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
import json
import math
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import design
import fit
import preview
from drafting import plen

GAP = 45.0            # mm between pieces on the drawing board
PICK_PX = 9           # px: how close a click must be to a point or to the stitching line
DEFAULT_REACH = 120.0
MAC = sys.platform == "darwin"
UIF = "Helvetica Neue" if MAC else "Segoe UI"   # the window's text
ALT = 0x10 if MAC else 0x20000                  # Option on a Mac, Alt on Windows (event.state)


class Model:
    """Everything the window edits, without the window: options + outline points of one
    garment for one person, redrafted on every change."""

    def __init__(self, raw, m, key, name=None, printed=None):
        self.raw, self.m, self.name = raw, m, name
        self.printed = printed          # (garment, person data) -> manifest of the print, or None
        self.pos = {}
        self.load(key)
        self.saved_own = self.state()[3]      # set_finished's corrections as in the file

    # ---- state
    def load(self, key, version=design.CURRENT):
        """Open a garment's design: its selected version (or the named one; None = the
        standard design)."""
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
        live = [e for e in self.edits if math.hypot(*e["d"]) >= 0.05]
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
        it goes into the person's "adjust_garment". Undoable. Returns (mm now, note)."""
        import wardrobe as W
        self.push()
        cfg = copy.deepcopy(self.live_cfg())
        now, _key, _val, note = W.set_finished(cfg, self.m, self.key, label, float(target))
        self._set_own(((cfg.get("adjust_garment") or {}).get(self.key)) or {})
        self.build()
        return now, note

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
        for label, a, b, tol in self.G.checks:
            if not ((a >= b) if tol is None else abs(a - b) <= tol):
                self.notes.append("Seam check failed: %s (%.0f vs %.0f mm)." % (label, a, b))
        if relayout or {pc.name for pc in self.G.pieces} != set(self.pos):
            self.layout()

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
    def add_point(self, pc, i, t, reach=DEFAULT_REACH):
        n = len(pc.seam0)
        at = np.asarray(pc.seam0[i]) + (np.asarray(pc.seam0[(i + 1) % n]) - np.asarray(pc.seam0[i])) * t
        self.push()
        self.edits.append({"piece": pc.name, "at": [float(at[0]), float(at[1])], "d": [0.0, 0.0],
                           "r": float(reach)})
        self.sel = len(self.edits) - 1
        self.build()
        return self.sel

    def start_drag(self, k, wx=None, wy=None):
        e = self.edits[k]
        hp = self.handle_pos(k)
        if design.is_mark(e):
            # a mark follows the mouse from where it was grabbed
            self._grab = (np.array(e["d"], float), np.array([wx, wy], float) if wx is not None else hp)
            self._pushed = getattr(self, "_just_made", False)
            self._just_made = False
            return
        pc = self.piece(e["piece"])
        local = hp - self.pos[pc.name]
        # what the OTHER points add at this spot stays as it is while this one moves
        self._others = local - np.array(e["at"]) - np.array(e["d"])
        self._pushed = False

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
        pc = self.piece(e["piece"])
        d = np.array([wx, wy]) - self.pos[pc.name] - np.array(e["at"]) - self._others
        if snap:
            d = np.round(d / snap) * snap
        self.set_d(k, d[0], d[1], undoable=not getattr(self, "_pushed", True))
        self._pushed = True

    def set_d(self, k, dx, dy, undoable=True):
        n = math.hypot(dx, dy)
        if n > design.MAX_MOVE:
            dx, dy = dx * design.MAX_MOVE / n, dy * design.MAX_MOVE / n
        if [dx, dy] == self.edits[k]["d"]:
            return
        if undoable:
            self.push()
        self.edits[k]["d"] = [float(dx), float(dy)]
        self.build()

    def set_reach(self, k, r, undoable=True):
        if design.is_mark(self.edits[k]):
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
        if self.edits:
            self.push()
            self.edits = []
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
                          any(math.hypot(*e["d"]) >= 0.05 for e in self.edits)):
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


def write_json(path, data):
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".design-", suffix=".json", dir=folder)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


LIGHT = dict(bg="#f3f3f3", card="#ffffff", border="#d0d0d0", text="#1a1a1a", sub="#5f5f5f",
             accent="#0067c0", on_accent="#ffffff", board="#fbfbfb", grid="#e6e9ee", grid2="#d3d8e0",
             piece="#ffffff", seam="#6a6a6a", warn="#b3261e")
DARK = dict(bg="#202020", card="#2b2b2b", border="#3a3a3a", text="#f2f2f2", sub="#a8a8a8",
            accent="#57c8ff", on_accent="#000000", board="#181818", grid="#242628", grid2="#303338",
            piece="#262626", seam="#9a9a9a", warn="#ff8a80")
DASH = {"ref": (2, 4), "fold": (8, 4), "cf": (12, 3, 2, 3), "roll": (12, 3, 2, 3), "place": (5, 3),
        "crease": (14, 4), "balance": (16, 4, 3, 4)}


def open_designer(parent, path, key="vest", garments=None, dark=False, on_saved=None, name=None,
                  save=None, scale=1.0, printed=None):
    """The designer window (a Toplevel of `parent`). path: the person's JSON file.
    garments: [(key, title)] offered in the garment list. save(path, data) replaces the
    default atomic JSON write. Returns the window; win.model is the Model."""
    import tkinter as tk
    from tkinter import ttk, messagebox, simpledialog
    import wardrobe as W
    from garments import BUILDERS

    C = DARK if dark else LIGHT
    S = lambda px: int(px * scale)
    raw, m = W.load_measurements(path)
    garments = garments or [(k, k.replace("_", " ").capitalize()) for k in BUILDERS]
    titles = dict(garments)
    if key not in titles:
        key = garments[0][0]
    M = Model(raw, m, key, name, printed=printed)

    win = tk.Toplevel(parent)
    win.title("Design — %s" % titles[key])
    win.configure(bg=C["bg"])
    win.geometry("%dx%d" % (min(S(1500), win.winfo_screenwidth() - 80),
                            min(S(800), win.winfo_screenheight() - 120)))
    win.minsize(min(S(900), win.winfo_screenwidth() - 80), min(S(560), win.winfo_screenheight() - 120))
    FS = (UIF, 10)
    st = ttk.Style(win)
    st.configure("Design.TCheckbutton", font=FS, background=C["card"], foreground=C["text"])
    st.configure("Design.TButton", font=FS, padding=(10, 4))
    st.configure("Design.Accent.TButton", font=(UIF, 10, "bold"), padding=(12, 4))
    win.model = M
    view = dict(z=0.5, px=40.0, py=40.0, hover=None, hover_mark=None, drag=None, pan=None)

    side = tk.Frame(win, bg=C["card"], width=S(330), highlightthickness=1, highlightbackground=C["border"])
    side.pack(side="right", fill="y")
    side.pack_propagate(False)
    statusbar = tk.Label(win, text="", anchor="w", bg=C["bg"], fg=C["sub"], padx=S(10), pady=S(4))
    statusbar.pack(side="bottom", fill="x")
    pvf = tk.Frame(win, bg=C["card"], width=S(250), highlightthickness=1, highlightbackground=C["border"])
    pvf.pack(side="right", fill="y")
    pvf.pack_propagate(False)
    tk.Label(pvf, text="The garment", bg=C["card"], fg=C["text"], anchor="w",
             font=(UIF, 11, "bold")).pack(fill="x", padx=S(12), pady=(S(12), 0))
    tk.Label(pvf, text="a flat sketch built from the pieces as they are now", bg=C["card"], fg=C["sub"],
             anchor="w", justify="left", wraplength=S(225), font=(UIF, 9)).pack(fill="x", padx=S(12))
    # finished measurements: type the one you want (IMPROVEMENTS.md, 16)
    finf = tk.Frame(pvf, bg=C["card"])
    finf.pack(side="bottom", fill="x", padx=S(12), pady=(0, S(10)))
    pv = tk.Canvas(pvf, bg=C["card"], highlightthickness=0)
    pv.pack(fill="both", expand=True, padx=S(6), pady=S(6))
    fin_entries = {}
    win.fin_entries = fin_entries                    # (the app's window test types into these)

    def paint_finished():
        for ch in finf.winfo_children():
            ch.destroy()
        fin_entries.clear()
        tk.Label(finf, text="Finished", bg=C["card"], fg=C["text"], anchor="w",
                 font=(UIF, 11, "bold")).pack(fill="x")
        tk.Label(finf, text="mm; type a number and press Enter to change it for this garment only",
                 bg=C["card"], fg=C["sub"], anchor="w", justify="left", wraplength=S(225),
                 font=(UIF, 9)).pack(fill="x", pady=(0, S(4)))
        body = getattr(M.G, "body", None) or {}
        for label, mm, can in M.finished():
            row = tk.Frame(finf, bg=C["card"])
            row.pack(fill="x", pady=S(1))
            if can:
                e = ttk.Entry(row, width=6, justify="right", font=FS)
                e.insert(0, "%.0f" % mm)
                e.pack(side="right")
                e.bind("<Return>", lambda ev, l_=label, e=e: set_finished(l_, e))
                fin_entries[label] = e
            else:
                tk.Label(row, text="%.0f" % mm, bg=C["card"], fg=C["sub"], font=FS).pack(side="right")
            ref = body.get("bust", body.get("chest")) if label in ("chest", "top chest", "bust") else None
            tk.Label(row, text=label + (" (ease %+.0f)" % (mm - ref) if ref else ""), bg=C["card"],
                     fg=C["text"] if can else C["sub"], anchor="w", justify="left", wraplength=S(160),
                     font=(UIF, 9)).pack(side="left", fill="x", expand=True)

    def set_finished(label, e):
        try:
            v = float(e.get().replace(",", "."))
        except ValueError:
            statusbar.configure(text="'%s' is not a number of mm." % e.get(), fg=C["warn"])
            return "break"
        win.configure(cursor="watch")
        win.update_idletasks()
        try:
            now, note = M.set_finished(label, v)
        except Exception as ex:
            statusbar.configure(text=str(ex), fg=C["warn"])
            return "break"
        finally:
            win.configure(cursor="")
        statusbar.configure(text="%s is now %.0f mm (for this garment only)%s. Save to keep it." % (
            label, now, ("; " + note) if note else ""), fg=C["sub"])
        update()
        return "break"
    win.set_finished = set_finished                  # (the Enter key's handler, for the window test)
    cv = tk.Canvas(win, bg=C["board"], highlightthickness=0, cursor="crosshair")
    cv.pack(side="left", fill="both", expand=True)

    def L(master, text, bold=False, colour=None, **kw):
        return tk.Label(master, text=text, bg=C["card"], fg=colour or C["text"], anchor="w",
                        justify="left", font=(UIF, 10 if not bold else 11, "bold" if bold else "normal"),
                        **kw)

    pad = dict(padx=S(16))
    # bottom of the panel first, so it keeps its room when the window is short
    L(side, "Click the dashed stitching line to add a point, then drag it. Drag a pocket or the buttons to move them. Wheel: zoom. "
      "Right-drag: pan. F: fit. Del: remove the point.", colour=C["sub"],
      wraplength=S(295)).pack(side="bottom", fill="x", pady=(0, S(10)), **pad)
    foot = tk.Frame(side, bg=C["card"])
    foot.pack(side="bottom", fill="x", pady=S(10), **pad)
    L(side, "Garment", True).pack(fill="x", pady=(S(10), S(2)), **pad)
    gbox = ttk.Combobox(side, values=[t for _, t in garments], state="readonly", font=FS)
    gbox.set(titles[key])
    gbox.pack(fill="x", **pad)
    # versions of this garment's design: the one shown is the one that gets built
    STD = "Standard"
    vrow = tk.Frame(side, bg=C["card"])
    vrow.pack(fill="x", pady=(S(6), 0), **pad)
    b_vdel = ttk.Button(vrow, text="Delete", width=6, command=lambda: ver_delete())
    b_vren = ttk.Button(vrow, text="Rename", width=7, command=lambda: ver_rename())
    b_vnew = ttk.Button(vrow, text="New", width=4, command=lambda: ver_new())
    for b_ in (b_vdel, b_vren, b_vnew):                 # buttons first: they keep their size
        b_.pack(side="right", padx=(S(4), 0))
    vbox = ttk.Combobox(vrow, state="readonly", font=FS, width=12)
    vbox.pack(side="left", fill="x", expand=True)

    def paint_versions():
        vbox.configure(values=[STD] + M.versions())
        vbox.set(M.version or STD)
        for b_ in (b_vren, b_vdel):
            b_.state(["!disabled"] if M.version else ["disabled"])

    def edits_unsaved():
        live = [e for e in M.edits if math.hypot(*e["d"]) >= 0.05]
        return (M.options, live, M.link or not live) != (M.saved[0], M.saved[1], M.saved[2] or not M.saved[1])

    def after_version():
        vlink.set(M.link)
        build_options()
        fit()
        update()

    def on_version(*_):
        new = None if vbox.get() == STD else vbox.get()
        if new == M.version:
            return
        if edits_unsaved():
            ans = messagebox.askyesnocancel("Design", "Save the changes to %s first?" % (
                M.version or "the standard design"), parent=win)
            if ans is None:
                paint_versions()
                return
            if ans:
                do_save()
        M.select_version(new)
        after_version()

    def ver_new():
        name = simpledialog.askstring("New version", "A name for the new version (it starts as a copy of "
                                      "what is shown now), for example 'buttons, no collar':", parent=win)
        if name and name.strip():
            M.new_version(name)
            after_version()

    def ver_rename():
        if not M.version:
            return
        name = simpledialog.askstring("Rename version", "New name for '%s':" % M.version,
                                      initialvalue=M.version, parent=win)
        if name and name.strip() and name.strip() != M.version:
            M.rename_version(name)
            update()

    def ver_delete():
        if M.version and messagebox.askyesno("Design", "Delete the version '%s'? The standard design is "
                                             "shown instead." % M.version, parent=win):
            M.delete_version()
            after_version()
    vbox.bind("<<ComboboxSelected>>", on_version)
    drow = tk.Frame(side, bg=C["card"])
    drow.pack(fill="x", pady=(S(10), S(2)), **pad)
    b_compare = ttk.Button(drow, text="Compare…", style="Design.TButton", command=lambda: open_compare())
    b_compare.pack(side="right")
    L(drow, "Details", True).pack(side="left")
    optf = tk.Frame(side, bg=C["card"])
    optf.pack(fill="x", **pad)
    L(side, "Selected point", True).pack(fill="x", pady=(S(10), S(2)), **pad)
    selinfo = L(side, "", colour=C["sub"], wraplength=S(295))
    selinfo.pack(fill="x", **pad)
    selrow = tk.Frame(side, bg=C["card"])
    selrow.pack(fill="x", pady=(S(4), 0), **pad)
    vdx, vdy, vr = tk.StringVar(), tk.StringVar(), tk.DoubleVar(value=DEFAULT_REACH)
    L(selrow, "move  x").pack(side="left")
    edx = ttk.Entry(selrow, textvariable=vdx, width=6, justify="right", font=FS)
    edx.pack(side="left", padx=(S(4), S(8)))
    L(selrow, "y").pack(side="left")
    edy = ttk.Entry(selrow, textvariable=vdy, width=6, justify="right", font=FS)
    edy.pack(side="left", padx=(S(4), S(4)))
    L(selrow, "mm", colour=C["sub"]).pack(side="left")
    rrow = tk.Frame(side, bg=C["card"])
    rrow.pack(fill="x", pady=(S(4), 0), **pad)
    L(rrow, "reach").pack(side="left")
    rscale = ttk.Scale(rrow, from_=10, to=400, variable=vr, orient="horizontal")
    rscale.pack(side="left", fill="x", expand=True, padx=S(6))
    rlab = L(rrow, "120 mm", colour=C["sub"], width=7)
    rlab.pack(side="left")
    brow = tk.Frame(side, bg=C["card"])
    brow.pack(fill="x", pady=(S(8), 0), **pad)
    b_remove = ttk.Button(brow, text="Remove point", style="Design.TButton")
    b_remove.pack(side="left")
    b_reset = ttk.Button(brow, text="Reset outlines", style="Design.TButton")
    b_reset.pack(side="left", padx=S(6))
    vlink = tk.BooleanVar(value=M.link)
    c_link = ttk.Checkbutton(side, text="Move the matching seams too", variable=vlink,
                             style="Design.TCheckbutton")
    c_link.pack(fill="x", pady=(S(6), 0), **pad)
    L(side, "Notes", True).pack(fill="x", pady=(S(10), S(2)), **pad)
    notes = tk.Text(side, height=6, wrap="word", relief="flat", bg=C["bg"], fg=C["text"],
                    font=(UIF, 10), padx=S(8), pady=S(6))
    notes.tag_configure("warn", foreground=C["warn"])
    notes.pack(fill="both", expand=True, **pad)
    b_save = ttk.Button(foot, text="Save design", style="Design.Accent.TButton")
    b_save.pack(side="right")
    b_close = ttk.Button(foot, text="Close", style="Design.TButton")
    b_close.pack(side="right", padx=S(6))
    b_undo = ttk.Button(foot, text="Undo", style="Design.TButton")
    b_undo.pack(side="left")

    # ---------------------------------------------------------------- view
    SX = lambda x: x * view["z"] + view["px"]
    SY = lambda y: y * view["z"] + view["py"]
    WX = lambda sx: (sx - view["px"]) / view["z"]
    WY = lambda sy: (sy - view["py"]) / view["z"]

    def fit(*_):
        cv.update_idletasks()
        w, h = max(cv.winfo_width(), 200), max(cv.winfo_height(), 200)
        x0, y0, x1, y1 = M.extent()
        view["z"] = min((w - 80) / max(x1 - x0, 1), (h - 80) / max(y1 - y0, 1))
        view["px"] = (w - (x1 - x0) * view["z"]) / 2 - x0 * view["z"]
        view["py"] = (h - (y1 - y0) * view["z"]) / 2 - y0 * view["z"]
        redraw()

    def flat(pts, off):
        out = []
        for p in pts:
            out += [SX(p[0] + off[0]), SY(p[1] + off[1])]
        return out

    def redraw():
        cv.delete("all")
        w, h, z = cv.winfo_width(), cv.winfo_height(), view["z"]
        step = 10.0 if z > 1.4 else (50.0 if z > 0.25 else 100.0)
        x = math.floor(WX(0) / step) * step
        while SX(x) < w:
            major = abs(x / step) % (5 if step == 10 else 2) < 1e-6
            cv.create_line(SX(x), 0, SX(x), h, fill=C["grid2"] if major else C["grid"])
            x += step
        y = math.floor(WY(0) / step) * step
        while SY(y) < h:
            major = abs(y / step) % (5 if step == 10 else 2) < 1e-6
            cv.create_line(0, SY(y), w, SY(y), fill=C["grid2"] if major else C["grid"])
            y += step
        cv.create_text(8, h - 8, anchor="sw", fill=C["sub"], font=(UIF, 9),
                       text="grid %g mm" % step)
        ink = C["text"]
        for pc in M.G.pieces:
            off = M.pos[pc.name]
            cv.create_polygon(flat(pc.cutline, off), fill=C["piece"], outline=ink, width=2)
            if getattr(pc, "edited", False):       # the outline as drafted, for comparison
                cv.create_line(flat(list(pc.seam0) + [pc.seam0[0]], off), fill=C["grid2"], dash=(2, 3))
            cv.create_line(flat(list(pc.seam) + [pc.seam[0]], off), fill=C["seam"], dash=(5, 3))
            for pts, st in pc.lines:
                kw = dict(fill=ink if st != "ref" else C["seam"])
                if st in DASH:
                    kw["dash"] = DASH[st]
                cv.create_line(flat(pts, off), **kw)
            if pc.grain is not None:
                cv.create_line(flat(pc.grain, off), fill=C["seam"], arrow="both")
            for p, r in pc.buttons:
                cv.create_oval(SX(p[0] + off[0] - r), SY(p[1] + off[1] - r), SX(p[0] + off[0] + r),
                               SY(p[1] + off[1] + r), outline=ink)
            for a, b in pc.holes:
                cv.create_line(flat([a, b], off), fill=ink, width=2)
            for p, letter, double in pc.notches:
                cv.create_oval(SX(p[0] + off[0]) - 3, SY(p[1] + off[1]) - 3, SX(p[0] + off[0]) + 3,
                               SY(p[1] + off[1]) + 3, fill=ink, outline="")
                if letter and z > 0.3:
                    cv.create_text(SX(p[0] + off[0]) + 9, SY(p[1] + off[1]) - 9, text=letter, fill=ink,
                                   font=(UIF, 9, "bold"))
            for p, txt, size, rot in pc.texts:
                if z > 0.55:
                    cv.create_text(SX(p[0] + off[0]), SY(p[1] + off[1]), text=txt, anchor="sw",
                                   fill=C["sub"], font=(UIF, max(7, int(size * z * 0.75))),
                                   angle=rot)
            lab = pc.label_at if pc.label_at is not None else np.mean(np.array(pc.seam), axis=0)
            name = "%s  %s" % (pc.id, pc.name)
            if M.changed and pc.name in M.changed:     # differs from the print you have
                name = "● " + name
            bx0, bx1, by0, by1 = pc.bbox
            room = ((bx1 - bx0) if pc.label_rot == 0 else (by1 - by0)) * z      # px along the text
            cv.create_text(SX(lab[0] + off[0]), SY(lab[1] + off[1]), text=name, fill=ink,
                           font=(UIF, -max(9, min(int(17 * scale), int(room / (0.62 * len(name))))),
                                 "bold"), angle=pc.label_rot)
            for p in design.seam_points(pc):           # corners: good places to grab
                x_, y_ = SX(p[0] + off[0]), SY(p[1] + off[1])
                cv.create_rectangle(x_ - 3, y_ - 3, x_ + 3, y_ + 3, outline=C["seam"], fill=C["piece"])
        boxes = []
        if view["hover_mark"] is not None and view["drag"] is None:
            boxes.append(view["hover_mark"][:2])
        if M.sel is not None and M.sel < len(M.edits) and design.is_mark(M.edits[M.sel]):
            pc_ = M.piece(M.edits[M.sel]["piece"])
            if pc_ is not None:
                boxes.append((pc_, M.edits[M.sel]["mark"]))
        for pc_, name in boxes:
            bx = M.mark_box(pc_, name)
            if bx is not None:
                cv.create_rectangle(SX(bx[0]) - 4, SY(bx[1]) - 4, SX(bx[2]) + 4, SY(bx[3]) + 4,
                                    outline=C["accent"], dash=(4, 3), width=2)
        for k, e in enumerate(M.edits):
            hp = M.handle_pos(k)
            pc = M.piece(e["piece"])
            if hp is None or pc is None:
                continue
            if design.is_mark(e):                      # a moved mark: a square handle
                hx, hy = SX(hp[0]), SY(hp[1])
                r = 7 if k == M.sel else 5
                cv.create_rectangle(hx - r, hy - r, hx + r, hy + r, fill=C["accent"], outline=C["piece"], width=2)
                if k == M.sel:
                    cv.create_text(hx + 12, hy - 12, anchor="sw", fill=C["accent"], font=(UIF, 10, "bold"),
                                   text="%s %+.0f, %+.0f mm" % (e["mark"].lower(), e["d"][0], e["d"][1]))
                continue
            off = M.pos[pc.name]
            ax_, ay_ = SX(e["at"][0] + off[0]), SY(e["at"][1] + off[1])
            hx, hy = SX(hp[0]), SY(hp[1])
            col = C["accent"]
            cv.create_line(ax_, ay_, hx, hy, fill=col, dash=(3, 2))
            cv.create_oval(ax_ - 3, ay_ - 3, ax_ + 3, ay_ + 3, outline=col)
            r = 7 if k == M.sel else 5
            cv.create_oval(hx - r, hy - r, hx + r, hy + r, fill=col, outline=C["piece"], width=2)
            if k == M.sel:
                cv.create_text(hx + 12, hy - 12, anchor="sw", fill=col, font=(UIF, 10, "bold"),
                               text="%+.0f, %+.0f mm" % (e["d"][0], e["d"][1]))
        for hp in M.linked():                         # moved along: not draggable
            hx, hy = SX(hp[0]), SY(hp[1])
            cv.create_polygon(hx, hy - 6, hx + 6, hy, hx, hy + 6, hx - 6, hy, fill=C["piece"],
                              outline=C["accent"], width=2)
        hv = view["hover"]
        if hv is not None and view["drag"] is None:
            x_, y_ = SX(hv[4][0]), SY(hv[4][1])
            cv.create_oval(x_ - 6, y_ - 6, x_ + 6, y_ + 6, outline=C["accent"], width=2)

    def refresh_side():
        k = M.sel
        on = k is not None and k < len(M.edits)
        mk = on and design.is_mark(M.edits[k])
        for wdg in (edx, edy, rscale, b_remove):
            wdg.state(["!disabled"] if on and not (mk and wdg is rscale) else ["disabled"])
        if on:
            e = M.edits[k]
            pc = M.piece(e["piece"])
            where = pc.ref if pc else e["piece"]
            if mk:
                selinfo.configure(text="%s on %s%s" % (e["mark"].lower(), where, {
                    "first": " (first one: the row is respaced)", "last": " (last one: the row is respaced)"}.get(
                        e.get("end"), "")))
            else:
                selinfo.configure(text="on %s" % where)
            vdx.set("%g" % round(e["d"][0], 1))
            vdy.set("%g" % round(e["d"][1], 1))
            if not mk:
                vr.set(e["r"])
                rlab.configure(text="%.0f mm" % e["r"])
        else:
            selinfo.configure(text="none — click the dashed line of a piece to add a point, or drag a pocket")
            vdx.set("")
            vdy.set("")
            rlab.configure(text="%.0f mm" % vr.get())
        b_reset.state(["!disabled"] if M.edits else ["disabled"])
        b_undo.state(["!disabled"] if M.undo else ["disabled"])
        b_save.state(["!disabled"] if M.dirty else ["disabled"])
        notes.configure(state="normal")
        notes.delete("1.0", "end")
        own = design.describe(M.key, M.options)
        lines = []
        if own:
            lines.append("Design: " + "; ".join(own) + ".")
        lines.append("%d pieces, %d sewing steps." % (len(M.G.pieces), len(M.G.steps)))
        if M.changed:
            lines.append("● Changed since your print (reprint only these): %s." % ", ".join(
                pc.ref for pc in M.G.pieces if pc.name in M.changed))
        elif M.changed is not None:
            lines.append("Every piece still matches your print.")
        for n in M.notes:
            notes.insert("end", "• " + n + "\n\n", "warn")
        if M.G.design_info:
            lines.append("Changed edges: " + "; ".join(M.G.design_info) + ".")
        if M.G.notions:
            lines.append("Notions: " + "; ".join(M.G.notions) + ".")
        notes.insert("end", "\n\n".join(lines))
        notes.configure(state="disabled")
        win.title("Design — %s%s%s" % (titles[M.key], (" — " + M.version) if M.version else "",
                                         " *" if M.dirty else ""))
        paint_versions()

    PV_FILL = {"body": C["piece"], "sleeve": C["grid"], "collar": C["grid2"]}

    def draw_preview():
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
        cell = (h - 16) / 2
        z = min((w - 16) / gw, (cell - 30) / gh)
        for n_, key in enumerate(("front", "back")):
            x0, y0, x1, y1 = ext[n_]
            ox = w / 2 - (x0 + x1) / 2 * z
            oy = n_ * cell + 24 + (cell - 30 - (y1 - y0) * z) / 2 - y0 * z
            pv.create_text(8, n_ * cell + 10, anchor="w", text=key.upper(), fill=C["sub"],
                           font=(UIF, 9, "bold"))
            for kind, q, st in V[key]:
                if kind == "mark":                   # where the upper arm's ease goes, not a line
                    continue
                xy = []
                for p in q:
                    xy += [p[0] * z + ox, p[1] * z + oy]
                if kind == "fill":
                    pv.create_polygon(xy, fill=PV_FILL[st], outline="")
                elif kind == "dot":
                    r = max(1.5, st * z)
                    pv.create_oval(xy[0] - r, xy[1] - r, xy[0] + r, xy[1] + r, outline=C["text"])
                elif len(xy) >= 4:
                    pv.create_line(xy, fill=C["text"] if kind == "line" else C["seam"],
                                   **({"dash": (3, 2)} if kind == "dash" else {}))
            if key == "front":                       # ease at chest, waist, hip, upper arm, seat (preview.py)
                try:
                    bands = preview.ease_bands(M.G, V["front"])
                except Exception:
                    bands = []
                for b in bands:
                    yy = b["y"] * z + oy
                    for p0, p1 in b["segs"] or [((x0, b["y"]), (x1, b["y"]))]:
                        pv.create_line(p0[0] * z + ox, p0[1] * z + oy, p1[0] * z + ox, p1[1] * z + oy,
                                       fill=b["colour"], width=4)
                    left = b["what"] == "upper arm"      # beside the chest's words otherwise
                    pv.create_text((x0 * z + ox - 4) if left else (x1 * z + ox + 4), yy, anchor="e" if left else "w",
                                   fill=b["colour"], font=(UIF, 8, "bold"),
                                   text="%s %+.0f\n%s" % (b["what"], b["ease"], b["word"]))

    def update():
        redraw()
        draw_preview()
        refresh_side()
        paint_finished()

    # one option across its values, the pieces it changes overlaid (IMPROVEMENTS.md, 20)
    CMP_COLOURS = ["#0067c0", "#d93025", "#1e8e3e", "#e37400"]

    def open_compare():
        spec = design.OPTIONS.get(M.key, [])
        if not spec:
            return None
        labels = [o[1] for o in spec]
        cw = tk.Toplevel(win)
        cw.title("Compare — %s" % titles[M.key])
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
                          "are drawn, each at its top point.", bg=C["bg"], fg=C["sub"], anchor="w",
                 font=(UIF, 9)).pack(fill="x", padx=S(12))
        cc = tk.Canvas(cw, bg=C["board"], highlightthickness=0)
        cc.pack(fill="both", expand=True, padx=S(12), pady=(S(4), S(12)))
        data = {}

        def recompute(*_):
            key_ = spec[labels.index(box.get())][0]
            cw.configure(cursor="watch")
            cw.update_idletasks()
            try:
                data["labs"], data["rows"] = M.compare(key_)
            finally:
                cw.configure(cursor="")
            paint()

        def paint(*_):
            cc.delete("all")
            for ch in legend.winfo_children():
                ch.destroy()
            labs, rows = data.get("labs", []), data.get("rows", [])
            for i, lab in enumerate(labs):
                tk.Label(legend, text="■ " + lab, fg=CMP_COLOURS[i % 4], bg=C["bg"], font=FS).pack(
                    side="left", padx=(0, S(10)))
            w, h = max(cc.winfo_width(), 200), max(cc.winfo_height(), 150)
            if not rows:
                cc.create_text(w / 2, h / 2, fill=C["sub"], width=w - 40, font=FS,
                               text="No piece changes its outline with this option: it changes marks, buttons "
                                    "or the sewing steps only.")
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
                    if q is None:
                        continue
                    xy = [c for p in list(q) + [q[0]] for c in (p[0] * z + ox, p[1] * z + oy)]
                    cc.create_line(xy, fill=CMP_COLOURS[i % 4], width=2)
                x += (hi[0] - lo[0] + gap) * z
        box.bind("<<ComboboxSelected>>", recompute)
        cc.bind("<Configure>", paint)
        cw.compare_box, cw.compare_data, cw.compare_now = box, data, recompute
        cw.after_idle(recompute)
        return cw
    win.open_compare = open_compare

    opt_vars = {}

    def build_options():
        for ch in optf.winfo_children():
            ch.destroy()
        opt_vars.clear()
        spec = design.OPTIONS.get(M.key, [])
        if not spec:
            L(optf, "This garment has no switchable details yet. You can still reshape "
              "its outlines.", colour=C["sub"], wraplength=S(295)).pack(fill="x")
            return
        for k, label, kind, d, extra in spec:
            cond = design.WHEN.get(M.key, {}).get(k)
            off = cond is not None and M.options.get(cond[0]) != cond[1]
            row = tk.Frame(optf, bg=C["card"])
            row.pack(fill="x", pady=S(2))
            if kind == "bool":
                v = tk.BooleanVar(value=M.options[k])
                wdg = ttk.Checkbutton(row, text=label, variable=v, style="Design.TCheckbutton",
                                      command=lambda k=k, v=v: change(k, v.get()))
                wdg.pack(side="left")
            elif kind == "int":
                L(row, label).pack(side="left")
                v = tk.IntVar(value=M.options[k])
                wdg = ttk.Spinbox(row, from_=extra[0], to=extra[1], textvariable=v, width=4, font=FS,
                                  justify="right", command=lambda k=k, v=v: change(k, v.get()))
                wdg.bind("<Return>", lambda e, k=k, v=v: change(k, v.get()))
                wdg.bind("<FocusOut>", lambda e, k=k, v=v: change(k, v.get()))
                wdg.pack(side="right")
            else:
                L(row, label).pack(side="left")
                names = [t for _, t in extra]
                v = tk.StringVar(value=dict(extra)[M.options[k]])
                wdg = ttk.Combobox(row, values=names, textvariable=v, state="readonly", width=24,
                                   font=FS)
                wdg.bind("<<ComboboxSelected>>", lambda e, k=k, v=v, extra=extra: change(
                    k, next(c for c, t in extra if t == v.get())))
                wdg.pack(side="right")
            if off:
                wdg.state(["disabled"])
            opt_vars[k] = v

    def change(k, value):
        try:
            before = M.state()
            M.set_option(k, value)
        except Exception as ex:                     # a combination that does not draft
            M.options, M.edits, M.link = before
            M.build(relayout=True)
            messagebox.showerror("Design", "That combination could not be drafted:\n%s" % ex, parent=win)
        win.after_idle(lambda: (build_options(), fit(), update()))

    # ---------------------------------------------------------------- mouse + keys
    def tol():
        return PICK_PX / view["z"]

    def on_move(e):
        wx, wy = WX(e.x), WY(e.y)
        hv = M.nearest(wx, wy)
        txt = "x %.0f  y %.0f mm" % (wx, wy)
        if hv[0] <= tol():
            pc, i = hv[1], hv[2]
            en = pc.edges[i]
            view["hover"] = hv
            if en:
                Lm = pc.edge_len(en)
                txt += "     %s — %s: %.0f mm (%.1f in), seam allowance %.0f mm" % (
                    pc.ref, en, Lm, Lm / 25.4, pc.sa[i])
            else:
                txt += "     %s" % pc.ref
        else:
            view["hover"] = None
        view["hover_mark"] = None if view["hover"] is not None else M.mark_at(wx, wy)
        if view["hover_mark"] is not None:
            pc, name, end = view["hover_mark"]
            txt += "     %s on %s: drag to move it%s" % (name.lower(), pc.ref, {
                "first": " (the first button: respaces the row)", "last": " (the last button: respaces the row)",
            }.get(end, ""))
        statusbar.configure(text=txt)
        redraw()

    def on_press(e):
        cv.focus_set()
        wx, wy = WX(e.x), WY(e.y)
        k = M.pick(wx, wy, tol())
        if k is None:
            hit = M.mark_at(wx, wy)
            if hit is not None:
                k = M.mark_edit(*hit)
        if k is None:
            hv = M.nearest(wx, wy)
            if hv[0] <= tol():
                k = M.add_point(hv[1], hv[2], hv[3], vr.get())
        if k is None:
            hit = M.mark_at(wx, wy, tol())
            if hit is not None:
                k = M.mark_edit(*hit)
        if k is None:
            M.sel = None
            view["pan"] = (e.x, e.y, view["px"], view["py"])
            update()
            return
        M.sel = k
        M.start_drag(k, wx, wy)
        view["drag"] = k
        update()

    def on_drag(e):
        if view["drag"] is not None:
            M.drag_to(view["drag"], WX(e.x), WY(e.y), snap=0 if (e.state & ALT) else 1.0)
            d = M.edits[view["drag"]]["d"]
            statusbar.configure(text="moved %+.0f, %+.0f mm (%.0f mm)" % (d[0], d[1], math.hypot(*d)))
            update()
        elif view["pan"] is not None:
            x0, y0, px, py = view["pan"]
            view["px"], view["py"] = px + e.x - x0, py + e.y - y0
            redraw()

    def on_release(e):
        view["drag"] = view["pan"] = None
        update()

    def pan_start(e):
        view["pan"] = (e.x, e.y, view["px"], view["py"])

    def on_wheel(e):
        f = 1.15 if (getattr(e, "delta", 0) > 0 or getattr(e, "num", 0) == 4) else 1 / 1.15
        z = max(0.05, min(8.0, view["z"] * f))
        wx, wy = WX(e.x), WY(e.y)
        view["z"] = z
        view["px"], view["py"] = e.x - wx * z, e.y - wy * z
        redraw()

    def nudge(dx, dy):
        k = M.sel
        if k is not None:
            d = M.edits[k]["d"]
            M.set_d(k, d[0] + dx, d[1] + dy)
            update()

    def remove(*_):
        if M.sel is not None:
            M.remove(M.sel)
            update()

    def typed(*_):
        k = M.sel
        if k is None:
            return
        try:
            M.set_d(k, float(vdx.get().replace(",", ".")), float(vdy.get().replace(",", ".")))
        except ValueError:
            pass
        update()

    def reach_moved(*_):
        rlab.configure(text="%.0f mm" % vr.get())
        if M.sel is not None:
            M.set_reach(M.sel, round(vr.get() / 5) * 5, undoable=False)
            redraw()

    def undo(back=True):
        if M.step(back):
            vlink.set(M.link)
            build_options()
            update()

    def do_save(*_):
        M.commit()
        (save or write_json)(path, M.raw)
        update()
        statusbar.configure(text="Saved. The next 'Make my patterns' uses this design.")
        if on_saved:
            on_saved(M.key)

    def do_close(*_):
        if M.dirty:
            ans = messagebox.askyesnocancel("Design", "Save the changes to this design?", parent=win)
            if ans is None:
                return
            if ans:
                do_save()
        win.destroy()

    def on_garment(*_):
        new = next(k for k, t in garments if t == gbox.get())
        if new == M.key:
            return
        if M.dirty:
            ans = messagebox.askyesnocancel("Design", "Save the changes to the %s first?" % titles[M.key],
                                            parent=win)
            if ans is None:
                gbox.set(titles[M.key])
                return
            if ans:
                do_save()
        M.load(new)
        vlink.set(M.link)
        build_options()
        fit()
        update()

    cv.bind("<Motion>", on_move)
    cv.bind("<ButtonPress-1>", on_press)
    cv.bind("<B1-Motion>", on_drag)
    cv.bind("<ButtonRelease-1>", on_release)
    for b in (2, 3):
        cv.bind("<ButtonPress-%d>" % b, pan_start)
        cv.bind("<B%d-Motion>" % b, on_drag)
        cv.bind("<ButtonRelease-%d>" % b, on_release)
    cv.bind("<MouseWheel>", on_wheel)
    cv.bind("<Button-4>", on_wheel)
    cv.bind("<Button-5>", on_wheel)
    cv.bind("<Configure>", lambda e: redraw())
    cv.bind("<Delete>", remove)
    cv.bind("<BackSpace>", remove)
    cv.bind("<f>", fit)
    for key_, (dx, dy) in (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, -1)), ("Down", (0, 1))):
        cv.bind("<%s>" % key_, lambda e, dx=dx, dy=dy: nudge(dx, dy))
        cv.bind("<Shift-%s>" % key_, lambda e, dx=dx, dy=dy: nudge(5 * dx, 5 * dy))
    win.bind("<Control-z>", lambda e: undo(True))
    win.bind("<Control-y>", lambda e: undo(False))
    win.bind("<Control-s>", do_save)
    if MAC:                                  # and the Mac's own keys: Cmd+Z, Cmd+Shift+Z, Cmd+S
        win.bind("<Command-z>", lambda e: undo(True))
        win.bind("<Command-Z>", lambda e: undo(False))
        win.bind("<Command-y>", lambda e: undo(False))
        win.bind("<Command-s>", do_save)
    for ent in (edx, edy):
        ent.bind("<Return>", typed)
        ent.bind("<FocusOut>", typed)
    rscale.configure(command=reach_moved)
    rscale.bind("<ButtonPress-1>", lambda e: M.sel is not None and M.push(), add="+")
    rscale.bind("<ButtonRelease-1>", lambda e: update(), add="+")
    c_link.configure(command=lambda: (M.set_link(vlink.get()), update()))
    pv.bind("<Configure>", lambda e: draw_preview())
    b_remove.configure(command=remove)
    b_reset.configure(command=lambda: (M.reset_outlines(), update()))
    b_undo.configure(command=undo)
    b_save.configure(command=do_save)
    b_close.configure(command=do_close)
    gbox.bind("<<ComboboxSelected>>", on_garment)
    win.protocol("WM_DELETE_WINDOW", do_close)
    win.redraw, win.fit, win.update_all, win.build_options = redraw, fit, update, build_options

    build_options()
    refresh_side()
    paint_finished()
    win.after(60, fit)
    cv.focus_set()
    return win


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
    check(Model(copy.deepcopy(raw), m, "vest").compare("buttons")[1] == [],
          "compare the vest's button count: no outline changes (only marks)")
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--garment", default="vest")
    ap.add_argument("--measurements", default=os.path.join(HERE, "..", "models", "measurements.json"))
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
