#!/usr/bin/env python3
"""
library_window.py - the window of the pattern library (library.py): the patterns from elsewhere, what is known of each, and how it is set up.

    win = LibraryWindow(parent, L, look, unit="cm", show=fn, setup=fn, board=fn, open_file=fn, open_web=fn)
    show(path, setup, title)      on the projector, as it was set up
    setup(path, kept, done)       the window that asks; done(setup) when it was shown or saved from there
    board(path, kept)             its pieces on the drawing board
    open_file(path), open_web(address)

Tests: win.pick(entry id), win.words[...], win.keep(), win.hidden().
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import library  # noqa: E402

FIELDS = (("title", "Name"), ("designer", "Designer"), ("source", "Where it is from"), ("licence", "Licence"), ("fabric", "Fabric"), ("tags", "Tags"))
HINTS = {"source": "a web address", "licence": "what you may do with it, e.g. for my own use only", "tags": "with commas: summer, knit"}


class LibraryWindow:
    def __init__(self, parent, L, look, unit="mm", show=None, setup=None, board=None, open_file=None, open_web=None):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk, self.L, self.unit = tk, ttk, L, unit
        self.C, self.S, self.F = look["C"], look["S"], look["F"]
        self.do = dict(show=show, setup=setup, board=board, open_file=open_file, open_web=open_web)
        C, S, F = self.C, self.S, self.F
        self.id, self.shown = None, []
        w = self.win = tk.Toplevel(parent)
        w.title("My pattern library")
        w.configure(bg=C["bg"])
        w.transient(parent)
        w.geometry("%dx%d" % (S(980), min(S(720), w.winfo_screenheight() - S(90))))
        w.bind("<Escape>", lambda e: self.close())
        w.protocol("WM_DELETE_WINDOW", self.close)
        self.lab(w, "Patterns from elsewhere", 13, "bold").pack(anchor="w", padx=S(14), pady=(S(10), 0))
        self.lab(w, "Every pattern file you show or add is listed here with its sizes, pages or scale, so it opens the next time as you left it. "
                    "The list stays on this computer.", 10, colour=C["sub"], wraplength=S(940)).pack(anchor="w", padx=S(14))
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(side="bottom", fill="x", padx=S(14), pady=S(10))
        self.b_add = ttk.Button(foot, text="Add a pattern file...", style=look["button"], command=self.add)
        self.b_add.pack(side="left")
        self.vcopy = tk.BooleanVar(value=False)
        tk.Checkbutton(foot, text="and keep a copy of it here", variable=self.vcopy, bg=C["bg"], fg=C["text"], selectcolor=C["card"], activebackground=C["bg"],
                       activeforeground=C["text"], font=F(10)).pack(side="left", padx=S(6))
        ttk.Button(foot, text="Close", style=look["button"], command=self.close).pack(side="right")
        self.msg = self.lab(w, "", 10, colour=C["sub"], wraplength=S(940))
        self.msg.pack(side="bottom", anchor="w", padx=S(14))
        body = tk.Frame(w, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=S(14), pady=(S(8), 0))
        left = tk.Frame(body, bg=C["bg"])
        left.pack(side="left", fill="both", expand=True, padx=(0, S(14)))
        row = tk.Frame(left, bg=C["bg"])
        row.pack(fill="x", pady=(0, S(6)))
        self.lab(row, "Find").pack(side="left")
        self.vfind = tk.StringVar()
        self.e_find = ttk.Entry(row, textvariable=self.vfind, font=F(10))
        self.e_find.pack(side="left", fill="x", expand=True, padx=(S(6), 0))
        self.vfind.trace_add("write", lambda *_: self.fill())
        hold = tk.Frame(left, bg=C["bg"])
        hold.pack(fill="both", expand=True)
        self.box = tk.Listbox(hold, font=F(11), bg=C["card"], fg=C["text"], selectbackground=C["accent"], selectforeground=C["on_accent"], highlightthickness=1,
                              highlightbackground=C["border"], relief="flat", activestyle="none", exportselection=False)
        bar = ttk.Scrollbar(hold, orient="vertical", command=self.box.yview)
        self.box.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.box.pack(side="left", fill="both", expand=True)
        self.box.bind("<<ListboxSelect>>", lambda e: self.box.curselection() and self.pick(self.shown[self.box.curselection()[0]]["id"]))
        self.box.bind("<Double-Button-1>", lambda e: self.act("show"))
        self.box.bind("<Return>", lambda e: self.act("show"))
        side = self.side = tk.Frame(body, bg=C["bg"], width=S(440))
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        self.words, self.entries = {}, {}
        does = tk.Frame(side, bg=C["bg"])                      # (first, at the bottom: on a low screen the notes get smaller, not the buttons)
        does.pack(side="bottom", fill="x")
        self.facts = self.lab(does, "", 9, colour=C["sub"], wraplength=S(430))
        self.facts.pack(anchor="w", pady=(S(8), S(4)))
        grid = tk.Frame(side, bg=C["bg"])
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        for r, (k, title) in enumerate(FIELDS):
            self.words[k] = tk.StringVar()
            self.lab(grid, title).grid(row=2 * r, column=0, sticky="w", pady=(S(4), 0))
            e = self.entries[k] = ttk.Entry(grid, textvariable=self.words[k], font=F(10))
            e.grid(row=2 * r, column=1, sticky="ew", padx=(S(8), 0), pady=(S(4), 0))
            e.bind("<FocusOut>", lambda _e: self.keep())
            e.bind("<Return>", lambda _e: self.keep())
            if k in HINTS:
                self.lab(grid, HINTS[k], 8, colour=C["sub"]).grid(row=2 * r + 1, column=1, sticky="w", padx=(S(8), 0))
        self.lab(side, "Notes").pack(anchor="w", pady=(S(4), 0))
        self.notes = tk.Text(side, height=3, wrap="word", bg=C["card"], fg=C["text"], insertbackground=C["text"], relief="flat", font=F(10), padx=S(6), pady=S(4))
        self.notes.pack(fill="x")
        self.notes.bind("<FocusOut>", lambda _e: self.keep())
        self.buttons = {}
        for names in ((("show", "Show it on the fabric", "accent"), ("setup", "Sizes and pages...", "button")),
                      (("board", "On the drawing board...", "button"), ("open_file", "Open the file (to print)", "button")),
                      (("open_web", "Its web page", "button"), ("find", "Find the file...", "button"), ("remove", "Take it out", "button"))):
            row = tk.Frame(does, bg=C["bg"])
            row.pack(fill="x", pady=(S(4), 0))
            for key, title, style in names:
                b = self.buttons[key] = ttk.Button(row, text=title, style=look[style], command=lambda k=key: self.act(k))
                b.pack(side="left", padx=(0, S(6)))
        self.fill()
        self.pick(self.shown[0]["id"] if self.shown else None)

    def lab(self, parent, text, size=10, weight="normal", colour=None, **kw):
        return self.tk.Label(parent, text=text, bg=self.C["bg"], fg=colour or self.C["text"], font=self.F(size, weight), justify="left", anchor="w", **kw)

    def say(self, text, warn=False):
        self.msg.configure(text=text, fg=self.C.get("warn", "#b3261e") if warn else self.C["sub"])

    def close(self):
        self.keep()
        self.win.destroy()

    def hidden(self):
        """For tests: the buttons, and what is said of the file, that are not wholly inside the window."""
        w = self.win
        w.update()
        inside = lambda b: b.winfo_viewable() and b.winfo_height() >= b.winfo_reqheight() and all(
            q.winfo_rootx() <= b.winfo_rootx() and b.winfo_rootx() + b.winfo_width() <= q.winfo_rootx() + q.winfo_width() and
            q.winfo_rooty() <= b.winfo_rooty() and b.winfo_rooty() + b.winfo_height() <= q.winfo_rooty() + q.winfo_height() for q in (w, self.side))
        return [k for k, b in list(self.buttons.items()) + [("facts", self.facts)] if not inside(b)]

    # ---- the list
    def fill(self):
        try:
            self.shown = self.L.entries(self.vfind.get())
        except library.LibraryError as ex:
            self.shown = []
            self.say("%s." % str(ex).rstrip("."), warn=True)
        if self.L.said:
            self.say(self.L.said, warn=True)
        self.box.delete(0, "end")
        for e in self.shown:
            self.box.insert("end", "  %s%s%s" % (e["title"], "  -  %s" % e["designer"] if e.get("designer") else "", "" if e.get("setup") else "   (not set up yet)"))
            if e["id"] == self.id:
                self.box.selection_set("end")
        if not self.shown and not self.msg.cget("text"):
            self.say("Nothing found." if self.vfind.get().strip() else "Nothing here yet. Add a pattern file, or show one on the Projector page.")

    def entry(self):
        return self.L.get(self.id) if self.id else None

    def pick(self, id):
        """Another pattern: what was typed for the one before is kept first."""
        self.keep()
        self.id = id
        e = self.entry()
        for k, v in self.words.items():
            v.set("" if e is None else ", ".join(e.get("tags") or []) if k == "tags" else e.get(k) or "")
        self.notes.delete("1.0", "end")
        self.notes.insert("1.0", (e or {}).get("notes") or "")
        for i, q in enumerate(self.shown):
            if q["id"] == id and self.box.curselection() != (i,):
                self.box.selection_clear(0, "end")
                self.box.selection_set(i)
                self.box.see(i)
        self.paint()

    def paint(self):
        e = self.entry()
        state = self.L.state(e) if e else "gone"
        path = self.L.path(e) if e else ""
        pieces = path.lower().endswith((".svg", ".dxf", ".val", ".sm2d"))
        self.facts.configure(text="" if e is None else "%s\n%s%s\nAs you left it: %s." % (
            {"": "A copy of the file is in the library." if e.get("copied") else path, "gone": "THE FILE IS NOT THERE ANY MORE: %s" % path,
             "changed": "THE FILE IS ANOTHER ONE THAN BEFORE. Look at its sizes and pages again."}[state], "Added %s" % str(e.get("added", ""))[:10],
            ", last shown %s" % str(e["used"])[:10] if e.get("setup") else "", library.words(e.get("setup"), self.unit)))
        there = e is not None and state != "gone"
        on = dict(show=there, setup=there, board=there and pieces, open_file=there, open_web=e is not None and bool(library.web(e.get("source"))), find=e is not None and state != "", remove=e is not None)
        for k, b in self.buttons.items():
            b.configure(state="normal" if on[k] else "disabled")
        self.buttons["setup"].configure(text="Scale and layers..." if pieces else "Sizes and pages...")
        for x in list(self.entries.values()) + [self.notes]:
            x.configure(state="normal" if e is not None else "disabled")

    def keep(self):
        """What is typed, into the library."""
        e = self.entry()
        if e is None:
            return
        new = {k: v.get().strip() for k, v in self.words.items()}
        new["tags"] = [q.strip() for q in new["tags"].replace(";", ",").split(",") if q.strip()]
        new["notes"] = self.notes.get("1.0", "end").strip()
        if any((e.get(k) or ([] if k == "tags" else "")) != v for k, v in new.items()):
            try:
                self.L.change(e["id"], **new)
            except (OSError, library.LibraryError) as ex:
                return self.say("Not kept: %s." % ex, warn=True)
            self.fill()
            self.paint()

    # ---- what can be done with one
    def add(self, path=None):
        if path is None:
            from tkinter import filedialog
            path = filedialog.askopenfilename(parent=self.win, title="A pattern file", filetypes=[("Patterns", " ".join("*" + k for k in library.KINDS))])
            if not path:
                return
        try:
            e, new = self.L.add(path, copy=self.vcopy.get())
        except (OSError, library.LibraryError) as ex:
            return self.say("Not added: %s." % ex, warn=True)
        self.vfind.set("")
        self.fill()
        self.pick(e["id"])
        self.say("Added. Set up its sizes and pages, or show it." if new else "This pattern was in the library already.")

    def remember(self, id, setup):
        """The pattern was set up and shown: that is how it opens the next time."""
        try:
            self.L.change(id, setup=setup, used=True)
        except (OSError, library.LibraryError):
            return
        if self.win.winfo_exists():
            self.fill()
            self.paint()

    def act(self, what):
        self.keep()
        e = self.entry()
        if e is None or str(self.buttons[what].cget("state")) == "disabled":
            return
        path, state = self.L.path(e), self.L.state(e)
        if what == "remove":
            from tkinter import messagebox
            if messagebox.askyesno("My pattern library", "Take \"%s\" out of the library? %s" % (
                    e["title"], "The copy in the library goes to the recycle bin." if e.get("copied") else "Its file stays where it is."), parent=self.win):
                self.L.remove(e["id"])
                self.id = None
                self.fill()
                self.pick(self.shown[0]["id"] if self.shown else None)
        elif what == "find":
            self.find()
        elif what == "open_web":
            self.do["open_web"](library.web(e.get("source")))
        elif what == "open_file":
            self.do["open_file"](path)
        elif what == "board":
            self.do["board"](path, e.get("setup"))
        elif what == "show" and e.get("setup") and state == "":
            self.L.change(e["id"], used=True)
            self.do["show"](path, e["setup"], e["title"])
        else:                                                # not set up yet, or another file than before
            self.do["setup"](path, e.get("setup"), lambda s, id=e["id"]: self.remember(id, s))

    def find(self, path=None):
        """The file was moved, or there is a new one."""
        e = self.entry()
        if path is None:
            from tkinter import filedialog
            ext = os.path.splitext(e["file"])[1]
            path = filedialog.askopenfilename(parent=self.win, title="Where is %s now?" % os.path.basename(e["file"]), filetypes=[("Pattern", "*" + ext)])
            if not path:
                return
        try:
            _e, same = self.L.moved(e["id"], path)
        except (OSError, library.LibraryError) as ex:
            return self.say("Not taken: %s." % ex, warn=True)
        self.fill()
        self.paint()
        self.say("Found: the same file as before." if same else "This is another file than before: set up its sizes and pages again.")
