#!/usr/bin/env python3
"""
scan_window.py - a body scan beside the measurements of the person who is open (mesh.py): to look at, nothing is taken over
(IMPROVEMENTS.md, 60).

    win = ScanWindow(parent, path, who, m, look, unit)       m: measurements in mm
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import lengths  # noqa: E402
import mesh  # noqa: E402

UNIT_WORDS = {"m": "metres", "cm": "centimetres", "mm": "millimetres", "in": "inches", "ft": "feet"}


class ScanWindow:
    def __init__(self, parent, path, who, m, look, unit="cm"):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk, self.C, self.S, self.F = tk, ttk, look["C"], look["S"], look["F"]
        self.path, self.who, self.m, self.unit = path, who, m, unit
        self.scan, self.rows, self.error = None, [], ""
        C, S = self.C, self.S
        w = self.win = tk.Toplevel(parent)
        w.title("A scan beside %s" % who)
        w.configure(bg=C["bg"])
        w.transient(parent)
        w.bind("<Escape>", lambda e: w.destroy())
        self.lab(w, os.path.basename(path), 13, "bold").pack(anchor="w", padx=S(14), pady=(S(10), 0))
        self.head = self.lab(w, "Reading the scan...", 10, colour=C["sub"], wraplength=S(520))
        self.head.pack(anchor="w", padx=S(14))
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(side="bottom", fill="x", padx=S(14), pady=S(10))
        ttk.Button(foot, text="Close", style=look["button"], command=w.destroy).pack(side="right")
        self.b_save = ttk.Button(foot, text="Save the dress form and the scan as a 3D file...", style=look["button"], command=self.save, state="disabled")
        self.b_save.pack(side="right", padx=S(8))
        self.note = self.lab(w, "", 10, wraplength=S(520))
        self.note.pack(side="bottom", anchor="w", padx=S(14), pady=(S(6), 0))
        self.table = tk.Frame(w, bg=C["bg"])
        self.table.pack(fill="both", expand=True, padx=S(14), pady=(S(8), 0))
        w.minsize(S(480), S(200))
        w.update_idletasks()
        self.read()

    def lab(self, parent, text, size=10, weight="normal", colour=None, **kw):
        return self.tk.Label(parent, text=text, bg=self.C["bg"], fg=colour or self.C["text"], font=self.F(size, weight), justify="left", anchor="w", **kw)

    def read(self):
        try:
            self.scan = mesh.Scan(self.path, self.m.get("height"))
            self.rows, notes = mesh.compare(self.scan, self.m)
        except (ValueError, OSError, MemoryError) as ex:
            self.error = str(ex) or type(ex).__name__
            self.head.configure(text="This file cannot be used: %s." % self.error, fg="#d93025")
            return
        show = lambda v: "%s %s" % (lengths.show(v, self.unit), self.unit) if v else "-"
        self.head.configure(text="Read in %s; %s tall%s. A scan is a reference only: nothing here changes %s's measurements or patterns." % (
            UNIT_WORDS[self.scan.unit], show(self.scan.H), "" if self.scan.sure else "; which side is the front is a guess", self.who))
        for c, t in enumerate(("", "Measured", "On the scan", "Difference")):
            self.lab(self.table, t, 10, "bold").grid(row=0, column=c, sticky="w", padx=(0, self.S(24)))
        for r, (name, want, got, _h, arms) in enumerate(self.rows, 1):
            diff = "%s%s" % ("+" if got > want else "-", show(abs(got - want))) if want and got and abs(got - want) >= 1 else "" if not (want and got) else "none"
            for c, t in enumerate((name, show(want), ("about " if arms else "") + show(got), diff)):
                self.lab(self.table, t, 11, "bold" if c == 0 else "normal").grid(row=r, column=c, sticky="w", padx=(0, self.S(24)), pady=1)
        self.note.configure(text="\n".join(n[:1].upper() + n[1:] + "." for n in notes))
        self.b_save.state(["!disabled"])

    def save(self, path=None):
        """The dress form drawn from the measurements, and the scan beside it."""
        import view3d
        from tkinter import filedialog, messagebox
        path = path or filedialog.asksaveasfilename(parent=self.win, title="Save as a 3D file", initialfile="%s and scan.glb" % self.who, defaultextension=".glb",
                                                    filetypes=[("3D model", "*.glb"), ("Wavefront OBJ, for older programs", "*.obj")])
        if not path:
            return None
        try:
            return view3d.save(path, mesh.parts_of(self.scan, self.m))
        except OSError as ex:
            messagebox.showerror("Scan", "Could not save it: %s" % ex, parent=self.win)
            return None
