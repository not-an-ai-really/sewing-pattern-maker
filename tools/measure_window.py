#!/usr/bin/env python3
"""
measure_window.py - the window that takes a person's measurements from a file of another program (measures.py): which column
or size, in which unit, and which of the file's measurements goes where, before anything is filled in (IMPROVEMENTS.md, 60).

    win = MeasureWindow(parent, path, on_ok, look, unit="cm")
    on_ok({this app's name: mm})
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fit  # noqa: E402
import lengths  # noqa: E402
import measures  # noqa: E402

NONE = "(leave as it is)"
ROWS = tuple(k for k in measures.MEASURES if k != "bust")          # the bust is the chest's number in this app


class MeasureWindow:
    def __init__(self, parent, path, on_ok, look, unit="cm"):
        """look: dict(C=colours, S=pixels at this screen's scale, F=font of a size, button=, accent= the ttk styles)."""
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk, self.C, self.S, self.F = tk, ttk, look["C"], look["S"], look["F"]
        self.path, self.on_ok, self.unit = path, on_ok, unit
        self.M, self.error, self.pick, self.at = None, "", {}, {}
        C, S = self.C, self.S
        w = self.win = tk.Toplevel(parent)
        w.title("Measurements from %s" % os.path.basename(path))
        w.configure(bg=C["bg"])
        w.transient(parent)
        w.bind("<Escape>", lambda e: self.close())
        self.lab(w, os.path.basename(path), 13, "bold").pack(anchor="w", padx=S(14), pady=(S(10), 0))
        self.head = self.lab(w, "", 10, colour=C["sub"], wraplength=S(620))
        self.head.pack(anchor="w", padx=S(14))
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(side="bottom", fill="x", padx=S(14), pady=S(10))
        self.b_ok = ttk.Button(foot, text="Fill in", style=look["accent"], command=self.ok, state="disabled")
        self.b_ok.pack(side="right")
        ttk.Button(foot, text="Cancel", style=look["button"], command=self.close).pack(side="right", padx=S(8))
        self.note = self.lab(w, "", 9, colour=C["sub"], wraplength=S(620))
        self.note.pack(side="bottom", anchor="w", padx=S(14), pady=(S(6), 0))
        self.bar = tk.Frame(w, bg=C["bg"])
        self.bar.pack(fill="x", padx=S(14), pady=(S(6), 0))
        self.table = tk.Frame(w, bg=C["bg"])
        self.table.pack(fill="both", expand=True, padx=S(14), pady=(S(6), 0))
        self.vunit, self.vcolumn, self.vat = tk.StringVar(), tk.StringVar(), {}
        self.read()

    def close(self):
        self.win.destroy()

    def lab(self, parent, text, size=10, weight="normal", colour=None, **kw):
        return self.tk.Label(parent, text=text, bg=self.C["bg"], fg=colour or self.C["text"], font=self.F(size, weight), justify="left", anchor="w", **kw)

    def read(self):
        """The file, with the unit, column and size that are chosen."""
        for f in (self.bar, self.table):
            for ch in f.winfo_children():
                ch.destroy()
        self.pick, self.M, self.error = {}, None, ""
        ask = None
        try:
            self.M = measures.read(self.path, self.vunit.get() or None, self.vcolumn.get() or None, self.at)
        except measures.NeedsUnit as ex:
            self.error, ask = str(ex), ex
        except (measures.MeasureError, OSError) as ex:
            self.error = str(ex)
        M, S, C, ttk = self.M, self.S, self.C, self.ttk
        self.head.configure(text=(self.error if ask else "This file cannot be used: " + self.error)[:1].upper() + (
            self.error if ask else "This file cannot be used: " + self.error)[1:] + "." if M is None else M.words()[:1].upper() + M.words()[1:] + (
                " (judged by the numbers: check it)" if getattr(M, "guessed", False) else "") + ".")

        def choose(words, var, values, width):
            self.lab(self.bar, words, 10).pack(side="left", padx=(0, S(6)))
            box = ttk.Combobox(self.bar, textvariable=var, state="readonly", values=values, width=width, font=self.F(10))
            box.pack(side="left", padx=(0, S(14)))
            box.bind("<<ComboboxSelected>>", lambda e: self.read())
        table = not self.path.lower().endswith(measures.ONE + measures.SIZES)
        if table and (M is not None or ask):
            if M is not None:
                self.vunit.set({"inch": "in", "inches": "in", '"': "in"}.get(M.unit, M.unit))
            choose("Unit", self.vunit, ("cm", "mm", "in"), 5)
        if M is not None and len(M.columns) > 1:
            self.vcolumn.set(M.column)
            choose("Column", self.vcolumn, M.columns, 18)
        self.vat = {}
        for n in M.dims if M is not None else ():
            self.vat[n] = self.tk.StringVar(value=lengths.show(M.at[n], self.unit))
            self.lab(self.bar, "%s, %s" % (n[:1].upper() + n[1:], self.unit), 10).pack(side="left", padx=(0, S(6)))
            e = ttk.Entry(self.bar, textvariable=self.vat[n], width=8, font=self.F(10))
            e.pack(side="left", padx=(0, S(14)))
            for ev in ("<Return>", "<FocusOut>"):
                e.bind(ev, lambda _e: self.resize())
        self.win.minsize(S(560), S(220))
        if M is None:
            self.note.configure(text="")
            self.count()
            return
        _p, taken, left = measures.person(M)
        got = {k: (name, near) for k, name, v, near in taken if v is not None}
        bad = [(k, near) for k, _n, v, near in taken if v is None]
        # a wide table of measurements: two columns of rows
        shown = lambda n: "%s   %s" % (n, "%g deg" % M.values[n] if measures.is_angle(n) else lengths.show(M.values[n], self.unit) + " " + self.unit)
        self.names = {NONE: None}
        self.names.update({shown(n): n for n in M.values})
        half = (len(ROWS) + 1) // 2
        for i, k in enumerate(ROWS):
            r, c = i % half, 3 * (i // half)
            self.lab(self.table, fit.LABEL[k], 10).grid(row=r, column=c, sticky="w", padx=(S(16) if c else 0, S(6)))
            v = self.pick[k] = self.tk.StringVar(value=shown(got[k][0]) if k in got else NONE)
            box = ttk.Combobox(self.table, textvariable=v, state="readonly", values=list(self.names), width=34, font=self.F(9))
            box.grid(row=r, column=c + 1, sticky="w", pady=1)
            box.bind("<<ComboboxSelected>>", lambda e: self.count())
        lines = ["%s: %s." % (fit.LABEL[k], near) for k, (_n, near) in got.items() if near and k != "bust"]
        lines += ["%s: %s." % (fit.LABEL[k], why) for k, why in bad if k != "bust"]
        lines += ["%s could not be read: %s." % q for q in M.wrong[:4]]
        if left:
            lines.append("Not used by itself: %s%s. Any of them can be chosen above." % (", ".join(left[:8]), " and %d more" % (len(left) - 8) if len(left) > 8 else ""))
        self.note.configure(text="\n".join(lines))
        self.count()

    def resize(self):
        try:
            at = {n: lengths.parse(v.get(), self.unit) for n, v in self.vat.items() if v.get().strip()}
        except ValueError as ex:
            self.note.configure(text=str(ex))
            return
        if self.M is not None and any(abs(at.get(n, b) - self.M.at[n]) > 0.05 for n, (b, _s) in self.M.dims.items()):
            self.at = at
            self.read()

    def values(self):
        """{this app's name: mm} as chosen."""
        out = {}
        for k, v in self.pick.items():
            n = self.names.get(v.get())
            if n is not None:
                out[k] = round(self.M.values[n], 1)
        return out

    def count(self):
        n = len(self.values()) if self.M is not None else 0
        self.b_ok.configure(text="Fill in %d measurement%s" % (n, "" if n == 1 else "s") if n else "Fill in", state="normal" if n else "disabled")

    def ok(self):
        v = self.values()
        if v:
            self.win.destroy()
            self.on_ok(v)
