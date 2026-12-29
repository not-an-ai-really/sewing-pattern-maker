#!/usr/bin/env python3
"""
sew_window.py - sewing with the computer beside the machine, and the shelf (projects.py).

    SewWindow(parent, shelf, project_id, look, sewn=fn, booklet=fn)      one step at a time, large; it opens where you stopped
    ShelfWindow(parent, shelf, look, unit, sew=fn, booklet=fn, folder=fn, sewn=fn)      what is being sewn, and the fabric there is

Keys while sewing: Space or Enter = done, next; Right / Left = look at the next or last one; + / - = larger or smaller letters; Escape closes.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import lengths  # noqa: E402
import projects  # noqa: E402


class _Window:
    def __init__(self, parent, look, title, wide, high):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk, self.look = tk, ttk, look
        self.C, self.S, self.F = C, S, _ = look["C"], look["S"], look["F"]
        dark = sum(int(C["bg"][k:k + 2], 16) for k in (1, 3, 5)) < 384
        self.red = "#ff8a80" if dark else "#b3261e"
        w = self.win = tk.Toplevel(parent)
        w.title(title)
        w.configure(bg=C["bg"])
        w.geometry("%dx%d" % (min(S(wide), w.winfo_screenwidth() - S(20)), min(S(high), w.winfo_screenheight() - S(90))))
        w.bind("<Escape>", lambda e: self.close())
        w.protocol("WM_DELETE_WINDOW", self.close)

    def lab(self, parent, text, size=10, weight="normal", colour=None, **kw):
        return self.tk.Label(parent, text=text, bg=self.C["bg"], fg=colour or self.C["text"], font=self.F(size, weight), justify="left", anchor="w", **kw)

    def list(self, parent):
        C, F = self.C, self.F
        hold = self.tk.Frame(parent, bg=C["bg"])
        box = self.tk.Listbox(hold, font=F(11), bg=C["card"], fg=C["text"], selectbackground=C["accent"], selectforeground=C["on_accent"], highlightthickness=1,
                              highlightbackground=C["border"], highlightcolor=C["accent"], relief="flat", activestyle="none", exportselection=False)
        bar = self.ttk.Scrollbar(hold, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        return hold, box

    def close(self):
        self.win.destroy()


class SewWindow(_Window):
    def __init__(self, parent, shelf, project, look, sewn=None, booklet=None):
        self.shelf, self.id = shelf, project
        self.p = shelf.project(project)
        self.data = projects.sheet_of(self.p["folder"]) if self.p else None
        if self.data is None:
            raise projects.ShelfError("the pattern's steps are not there: make the pattern again")
        super().__init__(parent, look, "Sewing: %s" % self.p["title"], 1180, 800)
        tk, ttk, C, S, w = self.tk, self.ttk, self.C, self.S, self.win
        self.sewn, self.booklet, self.size, self.photo, self.due = sewn, booklet, 15, None, None
        self.steps = [dict(id="", title="Before you sew", body=self.data.get("before") or [], picture="")] + self.data["steps"]
        try:                                                   # the screen stays on: nobody touches the computer for a while
            import keystone
            keystone.awake_while(w)
        except Exception:                                      # noqa: BLE001 - it is a comfort only
            pass
        head = tk.Frame(w, bg=C["bg"])
        head.pack(fill="x", padx=S(20), pady=(S(14), S(6)))
        self.where = self.lab(head, "", 12, colour=C["sub"])
        self.where.pack(side="left")
        self.bar = tk.Canvas(head, height=S(10), bg=C["border"], highlightthickness=0)
        self.bar.pack(side="left", fill="x", expand=True, padx=S(14))
        self.bar.bind("<Configure>", lambda e: self.progress())
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(side="bottom", fill="x", padx=S(20), pady=S(14))
        self.b_next = ttk.Button(foot, text="Done, next", style=look["accent"], command=self.done)
        self.b_next.pack(side="right")
        self.b_un = ttk.Button(foot, text="Not done yet", style=look["button"], command=self.undo)
        self.b_un.pack(side="right", padx=S(8))
        self.b_back = ttk.Button(foot, text="Back", style=look["button"], command=lambda: self.go(self.k - 1))
        self.b_back.pack(side="right")
        ttk.Button(foot, text="Close", style=look["button"], command=self.close).pack(side="left")
        if booklet:
            ttk.Button(foot, text="The whole booklet", style=look["button"], command=lambda: booklet(self.p)).pack(side="left", padx=S(8))
        for words, d in (("A \u2212", -1), ("A +", 1)):
            ttk.Button(foot, text=words, width=4, style=look["button"], command=lambda d=d: self.letters(d)).pack(side="left", padx=(0, S(4)))
        self.note = self.lab(w, "", 11, colour=self.red, wraplength=S(1120))
        body = tk.Frame(w, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=S(20))
        self.body = body
        hold, self.box = self.list(body)
        hold.pack(side="left", fill="y", padx=(0, S(18)))
        self.box.configure(width=34)
        self.box.bind("<<ListboxSelect>>", lambda e: self.box.curselection() and self.go(self.box.curselection()[0]))
        right = self.right = tk.Frame(body, bg=C["bg"])
        right.pack(side="left", fill="both", expand=True)
        self.title = self.lab(right, "", 20, "bold", wraplength=S(760))
        self.title.pack(anchor="w", fill="x")
        self.text = tk.Text(right, wrap="word", bg=C["bg"], fg=C["text"], relief="flat", height=6, highlightthickness=0, padx=0, pady=S(6), takefocus=0, cursor="arrow")
        self.text.pack(fill="x")
        self.sews = self.lab(right, "", 11, colour=C["sub"], wraplength=S(760))
        self.sews.pack(anchor="w")
        self.pic = tk.Label(right, bg="#ffffff", bd=0)
        right.bind("<Configure>", lambda e: self.later())
        for key, fn in (("<space>", self.done), ("<Return>", self.done), ("<Right>", lambda: self.go(self.k + 1)), ("<Left>", lambda: self.go(self.k - 1)), ("<BackSpace>", lambda: self.go(self.k - 1)),
                        ("<plus>", lambda: self.letters(1)), ("<equal>", lambda: self.letters(1)), ("<KP_Add>", lambda: self.letters(1)), ("<minus>", lambda: self.letters(-1)),
                        ("<KP_Subtract>", lambda: self.letters(-1))):
            w.bind(key, lambda e, fn=fn: self.key(e, fn))
        now = projects.state(self.p, self.data)
        if now["changed"] or (self.p.get("mark") and self.p["mark"] != self.data.get("mark")):
            n = len(now["changed"])
            self.note.configure(text="The pattern was made again since you began. %s" % (
                "%d step%s you had done say%s something else now: %s." % (n, "s" * (n > 1), "s" * (n == 1), ", ".join(s["title"] for s in self.data["steps"] if s["id"] in now["changed"])) if n else
                "The steps you have done say the same as before; look whether the pieces you cut are still right."))
            self.note.pack(fill="x", padx=S(20), pady=(0, S(8)), before=body)
        self.k = 0
        self.go(0 if not now["done"] and not self.p.get("at") else now["at"] + 1)
        w.focus_set()

    def key(self, e, fn):
        if e.widget.winfo_class() == "TButton" and e.keysym in ("space", "Return"):
            return None                                        # (a button that has the focus does its own work)
        fn()
        return "break"

    def go(self, k):
        self.k = max(0, min(len(self.steps) - 1, k))
        s = self.steps[self.k]
        if self.p.get("at") != s["id"]:
            self.keep(at=s["id"])
        self.paint()

    def keep(self, **kw):
        try:
            self.p = self.shelf.change(self.id, **kw)
        except (OSError, projects.ShelfError) as ex:
            self.warn("Not kept: %s." % ex)

    def warn(self, words):
        self.note.configure(text=words)
        self.note.pack(fill="x", padx=self.S(20), pady=(0, self.S(8)), before=self.body)

    def done(self):
        s = self.steps[self.k]
        if s["id"] and s["id"] not in projects.state(self.p, self.data)["done"]:
            try:
                self.p = self.shelf.tick(self.id, s["id"])
            except (OSError, projects.ShelfError) as ex:
                return self.warn("Not kept: %s." % ex)
            if self.p["stage"] == "done":
                self.paint()
                if self.sewn:
                    self.sewn(self.p)
                return None
        self.go(self.k + 1)
        return None

    def undo(self):
        s = self.steps[self.k]
        if s["id"]:
            try:
                self.p = self.shelf.tick(self.id, s["id"], False)
            except (OSError, projects.ShelfError) as ex:
                return self.warn("Not kept: %s." % ex)
        self.paint()
        return None

    def letters(self, d):
        self.size = max(10, min(30, self.size + 2 * d))
        self.paint()

    def later(self):
        if self.due is None:
            self.due = self.win.after(80, self.picture)

    def progress(self):
        now, n = projects.state(self.p, self.data), len(self.data["steps"])
        w, h = self.bar.winfo_width(), self.bar.winfo_height()
        self.bar.delete("all")
        self.bar.create_rectangle(0, 0, w * len(now["done"]) / max(1, n), h, fill=self.C["accent"], width=0)

    def paint(self):
        now, s, n = projects.state(self.p, self.data), self.steps[self.k], len(self.data["steps"])
        self.where.configure(text=("Step %d of %d" % (self.k, n) if self.k else "Before you sew") + ",  %d done" % len(now["done"]))
        top = self.box.yview()[0]
        self.box.delete(0, "end")
        for i, q in enumerate(self.steps):
            mark = "\u2713" if q["id"] in now["done"] else "!" if q["id"] in now["changed"] else " "
            self.box.insert("end", " %s  %s%s" % (mark, "%d  " % i if i else "", q["title"]))
        self.box.yview_moveto(top)
        self.box.selection_set(self.k)
        self.box.see(self.k)
        self.title.configure(text=("%d  " % self.k if self.k else "") + s["title"])
        t = self.text
        t.configure(state="normal", font=self.F(self.size))
        t.delete("1.0", "end")
        many = len(s["body"]) > 1
        t.insert("1.0", "\n".join(("%s.  " % "abcdefghijklmnopqrstuvwxyz"[i % 26] if many else "") + q for i, q in enumerate(s["body"])) or "Nothing to set up.")
        t.tag_add("all", "1.0", "end")
        t.tag_configure("all", spacing3=self.S(6), lmargin2=self.S(26) if many else 0)
        t.configure(state="disabled")
        self.sews.configure(text="   ".join(" to ".join(g) for g in s.get("sew") or [] if len(g) > 1))
        last = now["done"] >= {q["id"] for q in self.data["steps"]}
        self.b_next.configure(text="It is finished" if self.k == len(self.steps) - 1 and now["left"] <= 1 and s["id"] not in now["done"] else "Next" if s["id"] in now["done"] or not self.k else "Done, next",
                              state="disabled" if last and self.k == len(self.steps) - 1 else "normal")
        self.b_un.configure(state="normal" if s["id"] in now["done"] else "disabled")
        self.b_back.configure(state="normal" if self.k else "disabled")
        self.progress()
        self.picture()

    def picture(self):
        """The words as high as they need, the picture in what is left."""
        self.due = None
        if not self.win.winfo_exists():
            return
        w = max(self.S(200), self.right.winfo_width())
        self.title.configure(wraplength=w)
        self.sews.configure(wraplength=w)
        self.right.update_idletasks()
        try:
            lines = self.text.count("1.0", "end", "displaylines")
            lines = lines[0] if isinstance(lines, tuple) else lines or 1
        except self.tk.TclError:
            lines = 6
        self.text.configure(height=max(1, min(lines, 16)))
        s = self.steps[self.k]
        path = os.path.normpath(os.path.join(self.p["folder"], s.get("picture") or ""))
        inside = os.path.normcase(path).startswith(os.path.normcase(os.path.join(self.p["folder"], "")))
        self.right.update_idletasks()
        room = self.right.winfo_height() - self.title.winfo_reqheight() - self.text.winfo_reqheight() - self.sews.winfo_reqheight() - self.S(12)
        if not s.get("picture") or not inside or not os.path.exists(path) or room < self.S(80):
            self.pic.pack_forget()
            return
        from PIL import Image, ImageTk
        try:
            with Image.open(path) as im:
                im = im.convert("RGB")
            f = min(w / im.width, room / im.height, 1.5)
            self.photo = ImageTk.PhotoImage(im.resize((max(1, int(im.width * f)), max(1, int(im.height * f))), Image.LANCZOS), master=self.win)
        except OSError:
            self.pic.pack_forget()
            return
        self.pic.configure(image=self.photo)
        self.pic.pack(anchor="w", pady=(self.S(8), 0))


class ShelfWindow(_Window):
    def __init__(self, parent, shelf, look, unit="mm", sew=None, booklet=None, folder=None, sewn=None):
        super().__init__(parent, look, "My sewing", 940, 640)
        self.shelf, self.unit = shelf, unit
        self.big = "yd" if unit == "in" else "m"               # fabric is bought in these
        self.per = 914.4 if unit == "in" else 1000.0
        shelf.length = lambda mm: "%s %s" % (self.long(mm), self.big)
        self.do = dict(sew=sew, booklet=booklet, folder=folder, sewn=sewn)
        tk, ttk, C, S, w = self.tk, self.ttk, self.C, self.S, self.win
        w.transient(parent)
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(side="bottom", fill="x", padx=S(14), pady=S(10))
        ttk.Button(foot, text="Close", style=look["button"], command=self.close).pack(side="right")
        self.msg = self.lab(foot, "", 10, colour=C["sub"], wraplength=S(760))
        self.msg.pack(side="left")
        self.tabs = ttk.Notebook(w)
        self.tabs.pack(fill="both", expand=True, padx=S(14), pady=(S(12), 0))
        self.p_id = self.f_id = None
        self._projects()
        self._fabrics()
        self.fill()

    def say(self, words, warn=False):
        self.msg.configure(text=words, fg=self.red if warn else self.C["sub"])

    def _try(self, fn, *a, **kw):
        """Something with the shelf; why it did not go is said below."""
        try:
            got = fn(*a, **kw)
        except (OSError, projects.ShelfError) as ex:
            self.say("Not kept: %s." % ex, warn=True)
            return None
        self.say("")
        return got

    # ---- projects
    def _projects(self):
        tk, ttk, C, S = self.tk, self.ttk, self.C, self.S
        page = tk.Frame(self.tabs, bg=C["bg"])
        self.tabs.add(page, text="  What I am sewing  ")
        hold, self.pbox = self.list(page)
        hold.pack(side="left", fill="both", expand=True, padx=(0, S(14)), pady=S(10))
        self.pbox.bind("<<ListboxSelect>>", lambda e: self.pbox.curselection() and self.pick_project(self.plist[self.pbox.curselection()[0]]["id"]))
        self.pbox.bind("<Double-Button-1>", lambda e: self.act("sew"))
        self.pbox.bind("<Return>", lambda e: self.act("sew"))
        side = tk.Frame(page, bg=C["bg"], width=S(440))
        side.pack(side="left", fill="y", pady=S(10))
        side.pack_propagate(False)
        does = tk.Frame(side, bg=C["bg"])
        does.pack(side="bottom", fill="x")
        self.buttons = {}
        for names in ((("sew", "Sew on, step by step", "accent"), ("booklet", "Booklet", "button"), ("folder", "Folder", "button")), (("sewn", "I sewed this...", "button"), ("remove", "Take it off the list", "button"))):
            r = tk.Frame(does, bg=C["bg"])
            r.pack(fill="x", pady=(S(4), 0))
            for key, title, style in names:
                b = self.buttons[key] = ttk.Button(r, text=title, style=self.look[style], command=lambda k=key: self.act(k))
                b.pack(side="left", padx=(0, S(6)))
        self.facts = self.lab(side, "", 11, wraplength=S(430))
        self.facts.pack(anchor="w")
        r = tk.Frame(side, bg=C["bg"])
        r.pack(fill="x", pady=(S(10), 0))
        self.lab(r, "How far").pack(side="left")
        self.stage = tk.StringVar()
        self.b_stage = ttk.Combobox(r, textvariable=self.stage, values=list(projects.STAGES), state="readonly", width=12)
        self.b_stage.pack(side="left", padx=S(8))
        self.b_stage.bind("<<ComboboxSelected>>", lambda e: self.p_id and (self._try(self.shelf.change, self.p_id, stage=self.stage.get()), self.fill()))
        r = tk.Frame(side, bg=C["bg"])
        r.pack(fill="x", pady=(S(10), 0))
        self.lab(r, "Cut").pack(side="left")
        self.cut = tk.StringVar()
        ttk.Entry(r, textvariable=self.cut, width=6).pack(side="left", padx=(S(8), S(4)))
        self.lab(r, "%s of" % self.big).pack(side="left")
        self.which = tk.StringVar()
        self.b_which = ttk.Combobox(r, textvariable=self.which, state="readonly", width=16)
        self.b_which.pack(side="left", padx=S(6))
        self.b_cut = ttk.Button(side, text="Take it off the shelf", style=self.look["button"], command=self.take)
        self.b_cut.pack(anchor="w", pady=(S(4), 0))
        self.lab(side, "Notes").pack(anchor="w", pady=(S(10), 0))
        self.notes = tk.Text(side, height=4, wrap="word", bg=C["card"], fg=C["text"], insertbackground=C["text"], relief="flat", font=self.F(10), padx=S(6), pady=S(4))
        self.notes.pack(fill="both", expand=True, pady=(0, S(8)))
        self.notes.bind("<FocusOut>", lambda e: self.keep_notes())

    def pick_project(self, id):
        self.keep_notes()
        self.p_id = id
        self.paint_project()

    def keep_notes(self):
        p = self.p_id and self.shelf.project(self.p_id)
        new = self.notes.get("1.0", "end").strip()
        if p and new != p.get("notes", ""):
            self._try(self.shelf.change, self.p_id, notes=new[:5000])

    def paint_project(self):
        p = self.p_id and self.shelf.project(self.p_id)
        for k, b in self.buttons.items():
            b.configure(state="normal" if p else "disabled")
        self.notes.delete("1.0", "end")
        if not p:
            self.facts.configure(text="Nothing yet. Make a pattern; the button \"Sew it step by step\" beside it puts it here.")
            self.stage.set("")
            return
        data = projects.sheet_of(p["folder"])
        now = data and projects.state(p, data)
        need = ", ".join("%s %s of %s" % (self.long(q["length"]), self.big, q["name"]) for q in (data or {}).get("fabric") or [])
        cut = ", ".join("%s %s of %s" % (self.long(q["mm"]), self.big, q["name"]) for q in (p.get("fabric") or {}).values())
        self.facts.configure(text="%s, for %s\nBegun %s\n%s%s%s" % (
            p["title"], p["who"], p["begun"][:10], "%d of %d steps done." % (len(now["done"]), len(data["steps"])) if now else "ITS FOLDER OR ITS STEPS ARE NOT THERE: make the pattern again.",
            "\nIt takes %s." % need if need else "", "\nCut: %s." % cut if cut else ""))
        if not now:
            self.buttons["sew"].configure(state="disabled")
        self.stage.set(p.get("stage", ""))
        self.notes.insert("1.0", p.get("notes", ""))
        if (data or {}).get("fabric"):
            self.cut.set(self.long(data["fabric"][0]["length"]))

    def long(self, mm):
        return ("%.2f" % (float(mm) / self.per)).rstrip("0").rstrip(".")

    def read(self, words, what):
        try:
            return float(words.strip().replace(",", ".")) * self.per
        except ValueError:
            raise projects.ShelfError("%s is no number" % what) from None

    def take(self):
        f = next((f for f in self.flist if f["name"] == self.which.get()), None)
        if self.p_id and f:
            self._try(lambda: self.shelf.use(self.p_id, f["id"], self.read(self.cut.get(), "what was cut")))
            self.fill(quiet=True)
        else:
            self.say("Put the fabric on the shelf first (My fabrics).", warn=True)

    def act(self, key):
        p = self.p_id and self.shelf.project(self.p_id)
        if not p:
            return
        self.keep_notes()
        if key == "remove":
            self._try(self.shelf.remove, self.p_id)
            self.p_id = None
            self.fill()
        elif self.do.get(key):
            self.do[key](p)

    # ---- fabrics
    def _fabrics(self):
        tk, ttk, C, S = self.tk, self.ttk, self.C, self.S
        page = tk.Frame(self.tabs, bg=C["bg"])
        self.tabs.add(page, text="  My fabrics  ")
        hold, self.fbox = self.list(page)
        hold.pack(side="left", fill="both", expand=True, padx=(0, S(14)), pady=S(10))
        self.fbox.bind("<<ListboxSelect>>", lambda e: self.fbox.curselection() and self.pick_fabric(self.flist[self.fbox.curselection()[0]]["id"]))
        side = tk.Frame(page, bg=C["bg"], width=S(440))
        side.pack(side="left", fill="y", pady=S(10))
        side.pack_propagate(False)
        does = tk.Frame(side, bg=C["bg"])
        does.pack(side="bottom", fill="x")
        for title, fn, style in (("Save", self.keep_fabric, "accent"), ("New", lambda: self.pick_fabric(None), "button"), ("Photo...", self.add_photo, "button"), ("Take it off the shelf", self.drop_fabric, "button")):
            ttk.Button(does, text=title, style=self.look[style], command=fn).pack(side="left", padx=(0, S(6)))
        grid = tk.Frame(side, bg=C["bg"])
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        self.words = {}
        for r, (k, title) in enumerate((("name", "Name"), ("fibre", "Fibre"), ("have", "How much, %s" % self.big), ("width", "Width, %s" % ("in" if self.unit == "in" else "cm")), ("cost", "Cost"), ("care", "Care"),
                                        ("note", "Note"))):
            self.words[k] = tk.StringVar()
            self.lab(grid, title).grid(row=r, column=0, sticky="w", pady=(S(4), 0))
            e = ttk.Entry(grid, textvariable=self.words[k], font=self.F(10))
            e.grid(row=r, column=1, sticky="ew", padx=(S(8), 0), pady=(S(4), 0))
            e.bind("<Return>", lambda _e: self.keep_fabric())
        self.pic = tk.Label(side, bg=C["bg"], bd=0)
        self.pic.pack(anchor="w", pady=S(8))

    def pick_fabric(self, id):
        self.f_id = id
        f = next((f for f in self.flist if f["id"] == id), {})
        for k, v in self.words.items():
            v.set(self.long(f[k]) if k == "have" and f.get(k) else lengths.show(f[k], "in" if self.unit == "in" else "cm") if k == "width" and f.get(k) else str(f.get(k) or ""))
        self.photo = None
        if f.get("photo"):
            from PIL import Image, ImageTk
            try:
                with Image.open(os.path.join(self.shelf.folder, os.path.basename(f["photo"]))) as im:
                    im = im.convert("RGB")
                im.thumbnail((self.S(300), self.S(200)))
                self.photo = ImageTk.PhotoImage(im, master=self.win)
            except OSError:
                pass
        self.pic.configure(image=self.photo or "")
        if id is None:
            self.fbox.selection_clear(0, "end")

    def keep_fabric(self):
        def go():
            new = {k: v.get() for k, v in self.words.items()}
            new["have"] = self.read(new["have"] or "0", "how much there is")
            try:
                new["width"] = lengths.parse(new["width"], "in" if self.unit == "in" else "cm") if new["width"].strip() else 0.0
            except ValueError as ex:
                raise projects.ShelfError("the width: %s" % ex) from None
            return self.shelf.change_fabric(self.f_id, **new) if self.f_id else self.shelf.add_fabric(**new)
        f = self._try(go)
        if f:
            self.f_id = f["id"]
            self.fill(quiet=True)
            self.pick_fabric(f["id"])
            self.say("Kept.")

    def drop_fabric(self):
        if self.f_id:
            self._try(self.shelf.remove_fabric, self.f_id)
            self.f_id = None
            self.fill()
            self.pick_fabric(None)

    def add_photo(self, path=None):
        if not self.f_id:
            return self.say("Save the fabric first.", warn=True)
        if path is None:
            from tkinter import filedialog
            path = filedialog.askopenfilename(parent=self.win, title="A photo of the fabric", filetypes=[("Pictures", "*.jpg *.jpeg *.png *.webp *.bmp")])
        if path and self._try(self.shelf.photo, self.f_id, path):
            self.fill()
            self.pick_fabric(self.f_id)
        return None

    # ---- both lists
    def fill(self, quiet=False):
        """quiet: what is said below stays."""
        try:
            self.plist, self.flist = self.shelf.projects(), self.shelf.fabrics()
        except (OSError, projects.ShelfError) as ex:
            self.plist, self.flist = [], []
            self.say("%s." % ex, warn=True)
        if self.shelf.said and not quiet:
            self.say(self.shelf.said, warn=True)
        self.pbox.delete(0, "end")
        for p in self.plist:
            self.pbox.insert("end", "  %s  -  %s, %s" % (p["title"], p["who"], p.get("stage", "")))
        self.fbox.delete(0, "end")
        for f in self.flist:
            self.fbox.insert("end", "  %s  -  %s %s" % (f["name"], self.long(f.get("have") or 0), self.big))
        if self.p_id not in [p["id"] for p in self.plist]:
            self.p_id = self.plist[0]["id"] if self.plist else None
        for box, all_, id in ((self.pbox, self.plist, self.p_id), (self.fbox, self.flist, self.f_id)):
            for i, e in enumerate(all_):
                if e["id"] == id:
                    box.selection_set(i)
        names = [f["name"] for f in self.flist]
        self.b_which.configure(values=names)
        if self.which.get() not in names:
            self.which.set(names[0] if names else "")
        self.paint_project()

    def close(self):
        self.keep_notes()
        self.win.destroy()
