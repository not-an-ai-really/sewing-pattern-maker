#!/usr/bin/env python3
"""
import_window.py - the window that opens a pattern file made elsewhere (SVG, DXF, Seamly; pattern_io.py): how big it is, which
layers, for a Seamly or Valentina pattern the body measurements it is drafted from, what the outlines are, and the pieces that come of it, before anything is done with them (IMPROVEMENTS.md, 60).

The design window uses it to put the pieces on its board, the app's Projector page to show them on the fabric.

    win = ImportWindow(parent, path, on_ok, look, verb="Import", unit="cm")
    on_ok(result, pieces, extra)    result: pattern_io.Result; pieces: the documents of those left in
    win.done                        after ok: how it was set up, as library.py keeps it; kept=: such a setup to begin with

Reading and working out the pieces happen in a thread: a large file does not stop the window. Tests: win.wait().
"""
import os
import sys
import threading
import time
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import lengths  # noqa: E402
import pattern_io  # noqa: E402

KINDS = (("auto", "work it out from the file"), ("cut", "every outline is a cut line"), ("seam", "every outline is a stitching line"))
ROLES = (("", "by its name"), ("cut", "cut line"), ("seam", "stitching line"), ("notch", "notches"), ("grain", "grain line"),
         ("fold", "fold"), ("mark", "marks"))
OWN = "another scale: mm per unit"
ASK = "choose how big it is"


def rows(sizes, gap=30.0, shape=1.5):
    """[(x, y)] for boxes of these sizes, in rows that fill a space about `shape` times as wide as high."""
    if not len(sizes):
        return []
    wide = max(max(w for w, _h in sizes), (sum((w + gap) * (h + gap) for w, h in sizes) * shape) ** 0.5)
    out, x, y, tall = [], 0.0, 0.0, 0.0
    for w, h in sizes:
        if x and x + w > wide:
            x, y, tall = 0.0, y + tall + gap, 0.0
        out.append((x, y))
        x, tall = x + w + gap, max(tall, h)
    return out


class Working:
    """A window that works something out in a thread, one thing at a time, and only the last question counts (join_window.py too)."""

    def _setup(self, parent, look, title):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.C, self.S, self.F = look["C"], look["S"], look["F"]
        self._want = self._busy = self._got = None
        w = self.win = tk.Toplevel(parent)
        w.title(title)
        w.configure(bg=self.C["bg"])
        w.transient(parent)
        w.bind("<Escape>", lambda e: self.close())
        w.protocol("WM_DELETE_WINDOW", self.close)

    def close(self):
        self.win.destroy()

    def lab(self, parent, text, size=10, weight="normal", colour=None, **kw):
        return self.tk.Label(parent, text=text, bg=self.C["bg"], fg=colour or self.C["text"], font=self.F(size, weight), justify="left", anchor="w", **kw)

    def say(self, lines):
        self.notes.configure(state="normal")
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", "\n".join(lines) or "Everything in the file was understood.")
        self.notes.configure(state="disabled")

    # ---- the work, in a thread; one at a time, and only the last question counts
    def _start(self, job, then):
        def run():
            try:
                got = (job(), None)
            except Exception as ex:                      # noqa: BLE001 - whatever a strange file does, it is said in the window
                got = (None, ex)
            self._got = (then, got)
        self._busy = threading.Thread(target=run, daemon=True)
        self._busy.start()

    def _poll(self):
        if not self.win.winfo_exists():
            return
        if self._got is not None:
            (then, (value, ex)), self._got, self._busy = self._got, None, None
            then(value, ex)
        if self._busy is None and self._want is not None:
            (job, then), self._want = self._want, None
            self._start(job, then)
        self.win.after(30, self._poll)

    def wait(self, limit=60.0):
        """For tests: until nothing is being worked out. -> self"""
        t0 = time.time()
        while time.time() - t0 < limit:
            self.win.update()
            if self._busy is None and self._want is None and self._got is None:
                return self
            time.sleep(0.01)
        raise TimeoutError("the file was not read within %.0f s" % limit)


class ImportWindow(Working):
    def __init__(self, parent, path, on_ok, look, verb="Import", unit="mm", extra=None, person=None, kept=None):
        """look: dict(C=colours, S=pixels at this screen's scale, F=font of a size, button=, accent= the ttk styles).
        extra: (words, on) of one more thing to choose, given back to on_ok.
        person: (name, measurements) of whom a pattern drafted from measurements can be drafted for."""
        import tkinter as tk
        from tkinter import ttk
        self._setup(parent, look, "%s %s" % (verb, os.path.basename(path)))
        self.look = look
        self.path, self.on_ok, self.verb, self.unit = path, on_ok, verb, unit
        self.D = self.R = None
        self.error, self.off, self.boxes = "", set(), []
        self.person, self.source, self.at, self.typed = person, None, {}, {}          # the measurements: from where, size and height, by hand
        self.drafted = os.path.splitext(path)[1].lower() in (".val", ".sm2d")
        self.done, self.kept = None, kept if kept and kept.get("kind") == "pieces" else None
        if self.kept and self.drafted:
            was = self.kept.get("source")
            self.source = dict(person[1], _size=person[0]) if was == "person" and person else was if was != "person" else None
            self.at, self.typed = dict(self.kept.get("at") or {}), dict(self.kept.get("typed") or {})
        C, S, w = self.C, self.S, self.win
        self.lab(w, os.path.basename(path), 13, "bold").pack(anchor="w", padx=S(14), pady=(S(10), 0))
        self.head = self.lab(w, "Reading...", 10, colour=C["sub"])
        self.head.pack(anchor="w", padx=S(14))
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(side="bottom", fill="x", padx=S(14), pady=S(10))
        self.b_ok = ttk.Button(foot, text=verb, style=look["accent"], command=self.ok, state="disabled")
        self.b_ok.pack(side="right")
        ttk.Button(foot, text="Cancel", style=look["button"], command=self.close).pack(side="right", padx=S(8))
        self.extra = tk.BooleanVar(value=bool(extra and extra[1]))
        if extra:
            tk.Checkbutton(foot, text=extra[0], variable=self.extra, bg=C["bg"], fg=C["text"], selectcolor=C["card"],
                           activebackground=C["bg"], activeforeground=C["text"], font=self.F(10)).pack(side="left")
        body = tk.Frame(w, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=S(14), pady=(S(6), 0))
        self.side = tk.Frame(body, bg=C["bg"], width=S(300))
        self.side.pack(side="left", fill="y", padx=(0, S(12)))
        right = tk.Frame(body, bg=C["bg"])
        right.pack(side="left", fill="both", expand=True)
        self.notes = tk.Text(right, height=7, wrap="word", bg=C["card"], fg=C["text"], relief="flat", font=self.F(9), padx=S(8), pady=S(6))
        self.notes.pack(side="bottom", fill="x", pady=(S(8), 0))
        self.cv = tk.Canvas(right, width=S(520), height=S(320), bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
        self.cv.pack(fill="both", expand=True)
        self.cv.bind("<Configure>", lambda e: self.draw())
        self.cv.bind("<Button-1>", self.click)
        self.vscale, self.vown, self.vkind, self.vsa = tk.StringVar(), tk.StringVar(), tk.StringVar(value=KINDS[0][1]), tk.StringVar()
        self.vlayer, self.vrole, self.scales = {}, {}, []
        self._start(self._reading(), self._opened)
        w.after(30, self._poll)

    def _reading(self):
        path, kw = self.path, dict(source=self.source, at=dict(self.at), more=dict(self.typed)) if self.drafted else {}
        return lambda: pattern_io.read(path, **kw)

    # ---- a pattern drafted from measurements (seamly.py)
    def again(self):
        """Read once more, with other measurements."""
        self.head.configure(text="Drafting...")
        self._asked = None
        self._want = (self._reading(), self._opened)

    def from_file(self, path=None):
        import measures
        if path is None:
            from tkinter import filedialog
            path = filedialog.askopenfilename(parent=self.win, title="Body measurements", initialdir=os.path.dirname(self.path),
                                              filetypes=[("Measurements", " ".join("*" + x for x in measures.EXTENSIONS))])
            if not path:
                return
        self.source, self.at, self.typed = path, {}, {}
        self.again()

    def from_person(self):
        self.source, self.at, self.typed = dict(self.person[1], _size=self.person[0]), {}, {}
        self.again()

    def _measures(self, P, missing, source):
        """The part of the window that says from which measurements the pattern is drafted, and asks for those that are missing."""
        import measures
        tk, ttk, S, C, side = self.tk, self.ttk, self.S, self.C, self.side
        self.lab(side, "Body measurements", 10, "bold").pack(anchor="w")
        if not P.needs:
            self.lab(side, "This pattern needs none: every size is in the file.", 9, colour=C["sub"], wraplength=S(300)).pack(anchor="w")
            return
        whose = "nothing chosen yet" if source is None else self.person[0] if isinstance(source, dict) and self.person else os.path.basename(str(source))
        self.lab(side, "It is drafted from %d measurement%s. Taken from: %s." % (len(P.needs), "" if len(P.needs) == 1 else "s", whose), 9, colour=C["sub"], wraplength=S(300)).pack(anchor="w")
        row = tk.Frame(side, bg=C["bg"])
        row.pack(fill="x", pady=(S(4), 0))
        self.b_file = ttk.Button(row, text="From a file...", style=self.look["button"], command=self.from_file)
        self.b_file.pack(side="left")
        if self.person:
            self.b_person = ttk.Button(row, text="From %s" % self.person[0][:18], style=self.look["button"], command=self.from_person)
            self.b_person.pack(side="left", padx=S(6))
        self.vat, self.vmore = {}, {}

        def boxes(names, values, value):
            hold = tk.Frame(side, bg=C["bg"])
            hold.pack(fill="x", pady=(S(4), 0))
            for i, (name, words, unit) in enumerate(names):
                values[name] = tk.StringVar(value=value(name))
                self.lab(hold, words, 9, wraplength=S(180)).grid(row=i, column=0, sticky="w")
                e = ttk.Entry(hold, textvariable=values[name], width=8, font=self.F(10))
                e.grid(row=i, column=1, padx=S(6), pady=1)
                e.bind("<Return>", lambda ev: self.redraft())
                self.lab(hold, unit, 9).grid(row=i, column=2, sticky="w")
        if isinstance(source, str):
            try:
                M = measures.read(source, at=self.at)
            except (measures.MeasureError, OSError):
                M = None
            if M is not None and M.dims:
                boxes([(n, n[:1].upper() + n[1:], self.unit) for n in M.dims], self.vat, lambda n: lengths.show(M.at[n], self.unit))
        ask = list(OrderedDict.fromkeys(list(missing) + list(self.typed)))
        if missing and source is not None:
            self.lab(side, "%d of them %s not there. Type %s:" % (len(missing), "is" if len(missing) == 1 else "are", "it" if len(missing) == 1 else "them"),
                     9, colour=C.get("warn", "#b3261e"), wraplength=S(300)).pack(anchor="w", pady=(S(4), 0))
        if ask and (source is not None or self.typed or not self.person):
            def shown(n):
                v = self.typed.get(n)
                return "" if v is None else "%g" % v if measures.is_angle(n) else lengths.show(v, self.unit)
            boxes([(n, n.replace("_", " ").strip("@ "), "degrees" if measures.is_angle(n) else self.unit) for n in ask[:14]], self.vmore, shown)
            if len(ask) > 14:
                self.lab(side, "and %d more: a measurement file is the shorter way" % (len(ask) - 14), 9, colour=C["sub"]).pack(anchor="w")
        if self.vat or self.vmore:
            ttk.Button(side, text="Draft it", style=self.look["button"], command=self.redraft).pack(anchor="w", pady=(S(4), 0))

    def redraft(self):
        """The boxes of measurements read, and the pattern drafted from them."""
        import measures
        at, more = {}, {}
        try:
            for box, out in ((self.vat, at), (self.vmore, more)):
                for n, v in box.items():
                    t = v.get().strip()
                    if t:
                        out[n] = float(t.replace(",", ".")) if measures.is_angle(n) else lengths.parse(t, self.unit)
        except ValueError as ex:
            self.say(["%s: %s" % (n.replace("_", " "), ex)])
            return
        self.at, self.typed = at, more
        self.again()

    # ---- the questions
    def _opened(self, D, ex):
        for ch in self.side.winfo_children():
            ch.destroy()
        self.vlayer, self.vrole = {}, {}
        needs = getattr(ex, "names", None) if self.drafted else None
        if ex is not None:
            self.D = self.R = None
            self.count()
            self.draw()
            self.head.configure(text="It is drafted from body measurements." if needs else "This file cannot be used.")
            self.error = str(ex)
            self.say([self.error[:1].upper() + self.error[1:] + "."])
            if needs:
                self._measures(ex.pattern, needs, ex.source)
            return
        self.D = D
        if self.drafted:
            self._measures(D.pattern, [], D.source)
        tk, ttk, S, C = self.tk, self.ttk, self.S, self.C
        side = self.side
        shown = [s for s in D.shapes if not s.hidden] or D.shapes
        self.scales = [(words, k) for words, k, _w, _h in pattern_io._choices(D, shown)]
        size = {words: "%s x %s %s" % (lengths.show(a, self.unit), lengths.show(b, self.unit), self.unit)
                for words, _k, a, b in pattern_io._choices(D, shown)}
        if not self.drafted:
            self.lab(side, "How big it is", 10, "bold").pack(anchor="w")
        self.scale_names = {}
        if D.mm:
            self.scale_names["as the file says"] = None
        for words, k in self.scales:
            self.scale_names["%s: %s" % (words, size[words])] = k
        self.scale_names[OWN] = "own"
        self.vscale.set("as the file says" if D.mm else ASK)
        box = ttk.Combobox(side, textvariable=self.vscale, state="readonly", values=list(self.scale_names), width=40, font=self.F(10))
        if not self.drafted:
            box.pack(anchor="w", fill="x")
        box.bind("<<ComboboxSelected>>", lambda e: self.changed())
        self.own = ttk.Entry(side, textvariable=self.vown, width=10, font=self.F(10))
        self.own.bind("<Return>", lambda e: self.changed())
        self.own.bind("<FocusOut>", lambda e: self.changed())
        if not self.drafted:
            self.lab(side, D.scale_words[:1].upper() + D.scale_words[1:] + "." if D.mm else D.why_no_scale, 9,
                     colour=C["sub"] if D.mm else C.get("warn", "#b3261e"), wraplength=S(300)).pack(anchor="w")
        found = D.layers()
        if len(found) > 1 or found[0][0]:
            self.lab(side, "Its parts" if self.drafted else "Layers (a size is often one layer)", 10, "bold").pack(anchor="w", pady=(S(8), 0))
            box = tk.Frame(side, bg=C["bg"])
            box.pack(fill="x")
            cv = tk.Canvas(box, bg=C["bg"], highlightthickness=0)
            inner = tk.Frame(cv, bg=C["bg"])
            cv.create_window(0, 0, window=inner, anchor="nw")
            inner.bind("<Configure>", lambda e: cv.configure(scrollregion=(0, 0, e.width, e.height)))
            cv.pack(side="left")
            if len(found) > 7:
                bar = ttk.Scrollbar(box, orient="vertical", command=cv.yview)
                bar.pack(side="left", fill="y")
                cv.configure(yscrollcommand=bar.set)
            for name, on, n in found:
                self.vlayer[name], self.vrole[name] = tk.BooleanVar(value=on), tk.StringVar(value=ROLES[0][1])
                row = tk.Frame(inner, bg=C["bg"])
                row.pack(fill="x")
                role = ttk.Combobox(row, textvariable=self.vrole[name], state="readonly", width=12, font=self.F(9), values=[t for _k, t in ROLES])
                role.pack(side="right")
                role.bind("<<ComboboxSelected>>", lambda e: self.changed())
                tk.Checkbutton(row, text="%s (%d)" % ((name or "no name")[:24], n), variable=self.vlayer[name], command=self.changed, width=22, anchor="w",
                               bg=C["bg"], fg=C["text"], selectcolor=C["card"], activebackground=C["bg"], activeforeground=C["text"],
                               font=self.F(9)).pack(side="left")
            inner.update_idletasks()
            cv.configure(width=inner.winfo_reqwidth(), height=inner.winfo_reqheight() * min(len(found), 7) // len(found))
        if not self.drafted:
            self.lab(side, "The outlines", 10, "bold").pack(anchor="w", pady=(S(8), 0))
        box = ttk.Combobox(side, textvariable=self.vkind, state="readonly", values=[t for _k, t in KINDS], width=36, font=self.F(10))
        if not self.drafted:
            box.pack(anchor="w", fill="x")
        box.bind("<<ComboboxSelected>>", lambda e: self.changed())
        row = tk.Frame(side, bg=C["bg"])
        row.pack(fill="x", pady=(S(8), 0))
        self.lab(row, "Seam allowance", 10, "bold").pack(side="left")
        e = ttk.Entry(row, textvariable=self.vsa, width=7, font=self.F(10))
        e.pack(side="left", padx=S(6))
        e.bind("<Return>", lambda e: self.changed())
        e.bind("<FocusOut>", lambda e: self.changed())
        self.lab(row, self.unit, 10).pack(side="left")
        self.lab(side, "Empty: as the pattern says, edge by edge. A number here is taken for every edge instead." if self.drafted else
                 "Only for a piece with one outline: what its cut line has in it already, or what to add to its stitching line. "
                 "Empty: not known.", 9, colour=C["sub"], wraplength=S(300)).pack(anchor="w")
        if self.kept:
            self._put_back(self.kept)
            self.kept = None
        self.changed()

    def _put_back(self, kept):
        """The choices of the last time."""
        o = kept.get("options") or {}
        if o.get("mm") is not None:
            same = next((t for t, k in self.scale_names.items() if isinstance(k, float) and abs(k - o["mm"]) < 1e-9), None)
            self.vscale.set(same or OWN)
            self.vown.set("" if same else repr(float(o["mm"])))
        for name, v in self.vlayer.items():
            if o.get("layers") is not None:
                v.set(name in o["layers"])
            self.vrole[name].set(dict(ROLES).get((o.get("roles") or {}).get(name, ""), ROLES[0][1]))
        self.vkind.set(dict(KINDS).get(o.get("lines"), KINDS[0][1]))
        self.vsa.set("" if o.get("allowance") is None else lengths.show(o["allowance"], self.unit))
        self.off = set(kept.get("off") or ())

    def setup(self):
        """How it is set up now, as plain data. A person's measurements are not in it: only that they were used."""
        out = dict(kind="pieces", options=self.options(), off=sorted(self.off))
        if self.drafted:
            out.update(source="person" if isinstance(self.source, dict) else self.source, at=dict(self.at), typed=dict(self.typed))
        return out

    def options(self):
        """What is chosen, as pattern_io.build takes it. ValueError in words when a box cannot be read."""
        k = self.scale_names.get(self.vscale.get())
        if k == "own":
            try:
                k = float(self.vown.get().replace(",", "."))
            except ValueError:
                raise ValueError("Type how many mm one unit of the file is.")
        elif self.vscale.get() == ASK:
            raise ValueError(self.D.why_no_scale + " Choose a size on the left: the picture shows what comes of it.")
        text = self.vsa.get().strip()
        sa = lengths.parse(text, self.unit) if text else None
        roles = {t: r for r, t in ROLES}
        return dict(mm=k, layers=[n for n, v in self.vlayer.items() if v.get()] if self.vlayer else None,
                    roles={n: roles[v.get()] for n, v in self.vrole.items() if roles[v.get()]},
                    lines={t: q for q, t in KINDS}[self.vkind.get()], allowance=sa)

    def changed(self):
        if self.D is None:
            return
        if self.scale_names.get(self.vscale.get()) == "own":
            self.own.pack(anchor="w", after=self.side.winfo_children()[1])
        else:
            self.own.pack_forget()
        try:
            kw = self.options()
        except ValueError as ex:
            self._show(None, ex)
            return
        if kw == getattr(self, "_asked", None):
            return
        self._asked = kw
        D = self.D
        self._want = (lambda: pattern_io.build(D, **kw), self._show)

    # ---- the answer
    def _show(self, R, ex):
        self.R, self.error = R, str(ex) if ex is not None else ""
        if R is None:
            self._asked = None
            self.head.configure(text="%s file. Nothing to %s yet." % (self.D.kind, self.verb.lower()))
            self.say([self.error])
        else:
            self.off &= {d["name"] for d in R.pieces}
            words = R.words()
            self.head.configure(text=words[0])
            why = ["%s cannot be used: %s." % (name, w) for name, w, _p in R.refused]
            self.say(why + ["Check: %s." % n.rstrip(".") for n in R.notes] + [q.replace("LEFT OUT", "Left out:") for q in words if q.startswith("LEFT OUT")])
        self.count()
        self.draw()

    def chosen(self):
        return [d for d in self.R.pieces if d["name"] not in self.off] if self.R else []

    def count(self):
        n = len(self.chosen())
        self.b_ok.configure(text="%s %d piece%s" % (self.verb, n, "" if n == 1 else "s") if n else self.verb, state="normal" if n else "disabled")

    def draw(self):
        cv, C = self.cv, self.C
        cv.delete("all")
        self.boxes = []
        w, h = cv.winfo_width(), cv.winfo_height()
        if self.R is None or w < 40:
            return
        todo = [(d["name"], [np.asarray(d.get("cut") or d["seam"], float)], np.asarray(d["seam"], float), d, None) for d in self.R.pieces]
        for d in range(len(todo)):                       # the cut line as it will be: a document holds it only when the file had its own
            name, _c, S_, doc, _ = todo[d]
            if not doc.get("cut"):
                import pattern_doc
                todo[d] = (name, [np.asarray(pattern_doc.piece_from_doc(doc).cutline, float)], S_, doc, None)
        todo += [(name, [np.asarray(q, float) for q in polys], None, None, why) for name, why, polys in self.R.refused if polys]
        lo = [np.vstack(c).min(axis=0) for _n, c, *_ in todo]
        size = [np.ptp(np.vstack(c), axis=0) for _n, c, *_ in todo]
        at = rows([tuple(q) for q in size], gap=0.06 * max(float(np.max(size)), 1.0))
        far = np.max([np.array(a) + q for a, q in zip(at, size)], axis=0)
        k = min((w - 24) / far[0], (h - 24) / far[1])
        for (name, cuts, seam, doc, why), l_, a, q in zip(todo, lo, at, size):
            T = lambda P_: [float(v) for p in (np.asarray(P_, float) - l_ + a) * k + 12 for v in p]
            off = name in self.off
            ink = C.get("warn", "#b3261e") if why else C["border"] if off else C["text"]
            for c in cuts:
                cv.create_polygon(T(c), fill="" if why or off else C["bg"], outline=ink, width=1 if off else 2)
            if doc is not None and not off:
                if any(doc["sa"]):
                    cv.create_polygon(T(seam), fill="", outline=C["sub"], dash=(4, 3))
                for ln in doc.get("lines") or []:
                    cv.create_line(T(ln["points"]), fill=C["sub"])
                g = doc.get("grain")
                if g:
                    cv.create_line(T([g["a"], g["b"]]), fill=C["sub"], arrow="both")
                for f in doc.get("fold") or []:
                    cv.create_line(T([f["a"], f["b"]]), fill=C["accent"], width=3)
                for n in doc.get("notches") or []:
                    x, y = T([n["at"]])
                    cv.create_oval(x - 3, y - 3, x + 3, y + 3, fill=C["accent"], outline="")
            x, y = ((np.asarray(a) + q / 2) * k + 12).tolist()
            words = "%s\n%s x %s %s" % (name, lengths.show(q[0], self.unit), lengths.show(q[1], self.unit), self.unit)
            if min(q[0] * k / 70.0, q[1] * k / 48.0) < 1.0:         # no room in it for the words: its name alone, small, under it
                cv.create_text(x, float((a[1] + q[1]) * k + 12), text=name + (": left out" if off else ": cannot be used" if why else ""), fill=ink, font=self.F(7), anchor="n")
            else:
                cv.create_text(x, y, text=words + ("\nleft out" if off else "\ncannot be used" if why else ""), fill=ink, font=self.F(9), justify="center",
                               width=max(60, q[0] * k))
            if not why:
                self.boxes.append((name, (np.asarray(a) * k + 12).tolist() + ((np.asarray(a) + q) * k + 12).tolist()))

    def click(self, e):
        """A piece clicked is left out, and in again."""
        name = next((n for n, (x0, y0, x1, y1) in self.boxes if x0 <= e.x <= x1 and y0 <= e.y <= y1), None)
        if name is not None:
            self.off ^= {name}
            self.count()
            self.draw()

    def ok(self):
        docs = self.chosen()
        if not docs or self._want is not None or self._busy is not None:
            return
        R, extra, self.done = self.R, self.extra.get(), self.setup()
        self.win.destroy()
        self.on_ok(R, docs, extra)
