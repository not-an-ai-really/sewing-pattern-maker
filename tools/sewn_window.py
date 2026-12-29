#!/usr/bin/env python3
"""
sewn_window.py — "I sewed this": how a garment turned out, and what the next one changes (IMPROVEMENTS.md, 44).

open_window() shows, for one person and one garment, what was made of it before, a form for this one (date, fabric, photo, notes) and
"How does it fit?": pictures of what one can see, by place. A click on a picture proposes the correction and an amount to start from;
what is saved goes into the person's file through sewn.py. `kit` is the app's own look (colours, fonts, cards, pictures).
"""
import datetime
import os
import shutil

import fit
import lengths
import sewn

COLUMNS = 6
PHOTOS = [("Photos", "*.jpg *.jpeg *.png *.webp *.bmp *.gif")]


def open_window(kit, who, garment, title, load, save, folder, unit="in", code=lambda data: "", design=lambda data: ""):
    """load() -> the person's data now; save(data, scope) writes it; folder: where the person's patterns are (the photos go to
    folder\\sewn). Returns the window; its .form is the Form (the tests use it)."""
    win = kit.tk.Toplevel(kit.root)
    win.title("%s: sewn for %s" % (title, who))
    win.configure(bg=kit.C["bg"])
    S = kit.S
    win.geometry("%dx%d" % (min(S(1040), win.winfo_screenwidth() - 40), min(S(860), win.winfo_screenheight() - 90)))
    win.form = Form(kit, win, who, garment, title, load, save, folder, unit, code, design)
    return win


class Form:
    def __init__(self, kit, win, who, garment, title, load, save, folder, unit, code, design):
        self.kit, self.win, self.who, self.garment, self.title = kit, win, who, garment, title
        self.load, self.save_data, self.folder, self.unit, self.code, self.design = load, save, folder, unit, code, design
        self.seen, self.tiles, self.rows, self.photo, self.still, self.wrote = [], {}, {}, None, {}, None
        tk, ttk, C, S, F, lab = kit.tk, kit.ttk, kit.C, kit.S, kit.F, kit.lab
        foot = tk.Frame(win, bg=C["bg"])
        foot.pack(side="bottom", fill="x", padx=S(24), pady=S(14))
        ttk.Button(foot, text="Save", style="Big.Accent.TButton", command=self.save).pack(side="right")
        ttk.Button(foot, text="Close", command=win.destroy).pack(side="right", padx=S(8))
        self.said = lab(foot, "", 11, colour=C["accent"], wraplength=S(700), justify="left")
        self.said.pack(side="left")
        sc = kit.Scroll(win, C["bg"])
        sc.pack(fill="both", expand=True, padx=(S(24), S(10)), pady=(S(14), 0))
        self.inner = sc.inner

        o, c = self.card()
        lab(c, title, 18, "bold", display=True).pack(anchor="w")
        lab(c, "What a sewn garment teaches is worth more than any drawing. Write down what you made, then say how it fits: "
            "the next one is drafted with it.", 11, colour=C["sub"], wraplength=S(900), justify="left").pack(anchor="w", pady=(S(2), S(8)))
        self.past = tk.Frame(c, bg=C["card"])
        self.past.pack(fill="x")

        o, c = self.card()
        lab(c, "This one", 14, "bold", display=True).pack(anchor="w", pady=(0, S(6)))
        self.date = tk.StringVar(value=datetime.date.today().isoformat())
        self.fabric, self.notes = tk.StringVar(), tk.StringVar()
        row = tk.Frame(c, bg=C["card"])
        row.pack(fill="x")
        for words, var, width in (("Sewn on", self.date, 12), ("Fabric", self.fabric, 34)):
            lab(row, words, 12, "bold").pack(side="left", padx=(0, S(6)))
            ttk.Entry(row, textvariable=var, width=width, font=F(12)).pack(side="left", padx=(0, S(18)))
        ttk.Button(row, text="Photo...", command=self.choose_photo).pack(side="left")
        self.photo_said = lab(row, "", 10, colour=C["sub"])
        self.photo_said.pack(side="left", padx=S(8))
        row = tk.Frame(c, bg=C["card"])
        row.pack(fill="x", pady=(S(8), 0))
        lab(row, "Notes", 12, "bold").pack(side="left", padx=(0, S(18)))
        ttk.Entry(row, textvariable=self.notes, font=F(12)).pack(side="left", fill="x", expand=True)

        o, c = self.card()
        lab(c, "How does it fit?", 14, "bold", display=True).pack(anchor="w", pady=(0, S(6)))
        self.fits = tk.StringVar(value="yes")
        kit.segmented(c, self.fits, (("yes", "It fits"), ("no", "Something to change"))).pack(anchor="w")
        self.pictures = tk.Frame(c, bg=C["card"])
        lab(self.pictures, "Click what you see: put it on, stand relaxed, look from the front, the side and the back. Start at the top "
            "of this list; the shoulders hold everything else up." if any(p == "Shoulders" for p, _ in sewn.signs(garment)) else
            "Click what you see: put it on, stand, then sit. Start at the top of this list.", 11, colour=C["sub"], wraplength=S(900),
            justify="left").pack(anchor="w", pady=(S(8), 0))
        for place, keys in sewn.signs(garment):
            lab(self.pictures, place, 12, "bold").pack(anchor="w", pady=(S(8), S(4)))
            grid = tk.Frame(self.pictures, bg=C["card"])
            grid.pack(anchor="w")
            for i, k in enumerate(keys):
                self.tile(grid, k).grid(row=i // COLUMNS, column=i % COLUMNS, sticky="nsew", padx=(0, S(8)), pady=(0, S(8)))

        self.view_card, c = self.card()
        lab(c, "Did the 3D view show the same?", 14, "bold", display=True).pack(anchor="w")
        lab(c, "Look at it on the body, from the front, the side and the back, in Room and in Stretch: is it tight, loose or in folds at the same places? "
            "Every 3D view of it says what you found here.", 11, colour=C["sub"], wraplength=S(900), justify="left").pack(anchor="w", pady=(S(2), S(6)))
        self.view = tk.StringVar(value="")
        kit.segmented(c, self.view, (("", "Not compared"), ("same", "The same"), ("other", "Something else"))).pack(anchor="w")

        self.change_card, c = self.card()
        lab(c, "What the next one changes", 14, "bold", display=True).pack(anchor="w")
        lab(c, "These are amounts to start from. If you pinned out a fold or let out a seam, type your own number.", 11, colour=C["sub"],
            wraplength=S(900), justify="left").pack(anchor="w", pady=(S(2), S(6)))
        self.table = tk.Frame(c, bg=C["card"])
        self.table.pack(fill="x")
        row = tk.Frame(c, bg=C["card"])
        row.pack(fill="x", pady=(S(8), 0))
        lab(row, "Use it for", 12, "bold").pack(side="left", padx=(0, S(10)))
        self.scope = tk.StringVar(value="all" if garment in sewn.MUSLINS else "this")
        kit.segmented(row, self.scope, (("all", "Every garment"), ("this", "Only this one"))).pack(side="left")
        self.scope.trace_add("write", lambda *_: self.paint())
        self.fits.trace_add("write", lambda *_: self.paint())
        self.paint_past()
        self.paint()

    def card(self):
        o, c = self.kit.card(self.inner)
        o.pack(fill="x", pady=(0, self.kit.S(12)), padx=(0, self.kit.S(10)))
        return o, c

    # ---- the pictures
    def tile(self, master, key):
        tk, C, S, F = self.kit.tk, self.kit.C, self.kit.S, self.kit.F
        fr = tk.Frame(master, bg=C["card"], highlightthickness=1, highlightbackground=C["border"], cursor="hand2", takefocus=True)
        name = "hips_tight_top" if key == "hips_tight" and "top" in sewn.parts(self.garment) else key
        img = self.kit.asset("signs/%s%s.png" % (name, "_dark" if self.kit.dark else ""), 0.9)
        ws = [tk.Label(fr, image=img, bg=C["card"], cursor="hand2")] if img else []
        ws.append(tk.Label(fr, text=sewn.SIGN[key][2], bg=C["card"], fg=C["text"], font=F(10), wraplength=S(130), justify="center", cursor="hand2"))
        for w in ws:
            w.pack(padx=S(6), pady=(S(4), S(2)))
        for w in [fr] + ws:
            w.bind("<Button-1>", lambda e: self.pick(key))
        for ev in ("<Return>", "<space>"):
            fr.bind(ev, lambda e: self.pick(key))
        self.tiles[key] = (fr, ws)
        return fr

    def pick(self, key):
        """A click on a picture: seen, or not after all. Its opposite cannot be seen at the same time."""
        if key in self.seen:
            self.seen.remove(key)
        else:
            self.seen = [k for k in self.seen if k not in sewn.against(key, self.garment)] + [key]
        self.paint()

    # ---- what it changes
    def idle(self, pair):
        if pair not in self.still:
            self.still[pair] = bool(sewn.idle(self.load(), self.garment, [pair]))
        return self.still[pair]

    def paint(self, *_):
        C, S = self.kit.C, self.kit.S
        for k, (fr, ws) in self.tiles.items():
            on = k in self.seen
            fr.configure(bg=C["accent_soft"] if on else C["card"], highlightbackground=C["accent"] if on else C["border"], highlightthickness=2 if on else 1)
            for w in ws:
                w.configure(bg=C["accent_soft"] if on else C["card"])
        if self.fits.get() == "yes":
            self.pictures.pack_forget()
            self.change_card.pack_forget()
            return
        self.pictures.pack(fill="x")
        typed = {k: e.get() for k, (e, _box, shown) in self.rows.items() if e.get().strip() != shown}
        for w in self.table.winfo_children():
            w.destroy()
        self.rows = {}
        if not self.seen:
            self.change_card.pack_forget()
            return
        self.change_card.pack(fill="x", pady=(0, S(12)), padx=(0, S(10)))
        now = fit.adjustments(self.load(), None if self.scope.get() == "all" else self.garment)
        shown = set()
        for key in [k for _, ks in sewn.signs(self.garment) for k in ks if k in self.seen]:
            c = sewn.correction(key, self.garment)
            if c is None or self.idle(c):
                self.tell(sewn.SIGN[key][2], sewn.how(key, self.garment) if c is None else
                          "%s does not change this garment as it is designed: pull its edge in Design a garment instead." % fit.ADJ[c[0]][1])
            elif c[0] not in shown:
                shown.add(c[0])
                self.ask(c[0], sewn.propose(self.seen, self.garment)[c[0]], sewn.how(key, self.garment), now.get(c[0], 0.0), typed.get(c[0]))

    def tell(self, what, words):
        C, S, lab = self.kit.C, self.kit.S, self.kit.lab
        row = self.kit.tk.Frame(self.table, bg=C["card"])
        row.pack(fill="x", pady=S(4))
        lab(row, what, 12, "bold").pack(anchor="w")
        lab(row, words, 11, colour="#a15c00", wraplength=S(880), justify="left").pack(anchor="w")

    def ask(self, key, mm, how, now, typed):
        C, S, F, lab, u = self.kit.C, self.kit.S, self.kit.F, self.kit.lab, self.unit
        row = self.kit.tk.Frame(self.table, bg=C["card"])
        row.pack(fill="x", pady=S(4))
        lab(row, u, 12, colour=C["sub"], width=3).pack(side="right")
        e = self.kit.ttk.Entry(row, width=8, font=F(13), justify="right")
        e.pack(side="right")
        box = lengths.Field(parts=16, signed=True)
        first = box.put(mm, u)
        e.insert(0, first)
        if typed is not None:
            e.delete(0, "end")
            e.insert(0, typed)
        text = self.kit.tk.Frame(row, bg=C["card"])
        text.pack(side="left", fill="x", expand=True)
        lab(text, "%s (%s)" % (fit.ADJ[key][1], fit.ADJ[key][3]), 12, "bold").pack(anchor="w")
        lab(text, how + (" It has %s %s already." % (lengths.show(now, u, 16, plus=True), u) if now else ""), 10, colour=C["sub"], wraplength=S(700),
            justify="left").pack(anchor="w")
        self.rows[key] = (e, box, first)

    def amounts(self):
        """{correction: mm} as typed (ValueError when one is no length)."""
        out = {}
        for k, (e, box, _shown) in self.rows.items():
            try:
                out[k] = box.read(e.get(), self.unit) or 0.0
            except ValueError as ex:
                raise ValueError("%s (%s)" % (ex, fit.ADJ[k][1]))
        return out

    # ---- photo, saving, what was made before
    def choose_photo(self, path=None):
        path = path or self.kit.filedialog.askopenfilename(parent=self.win, title="A photo of the garment", filetypes=PHOTOS)
        if path:
            self.photo = path
            self.photo_said.configure(text=os.path.basename(path))

    def keep_photo(self, date):
        """Copy the photo beside the person's patterns; the name goes into the record."""
        if not self.photo:
            return ""
        d = os.path.join(self.folder, "sewn")
        os.makedirs(d, exist_ok=True)
        name = sewn.photo_name(self.garment, date, os.listdir(d), os.path.splitext(self.photo)[1])
        shutil.copyfile(self.photo, os.path.join(d, name))
        return name

    def save(self):
        try:
            date = datetime.date.fromisoformat(self.date.get().strip()).isoformat()
        except ValueError:
            return self.say("'%s' is not a date: write it as 2026-12-28." % self.date.get().strip(), bad=True)
        fits = self.fits.get() == "yes"
        try:
            amounts = {} if fits else self.amounts()
        except ValueError as ex:
            return self.say(str(ex), bad=True)
        if not fits and not self.seen and not self.notes.get().strip():
            return self.say("Click what you see, or write it under Notes.", bad=True)
        data = self.load()
        if fits and self.wrote == (date, self.fabric.get()) and not self.photo and not self.notes.get().strip() and not self.view.get():
            return self.say("This one is written down already.")
        try:
            photo = self.keep_photo(date)
        except OSError as ex:
            return self.say("The photo could not be copied: %s" % ex, bad=True)
        entry = dict(date=date, fabric=self.fabric.get().strip(), notes=self.notes.get().strip(), photo=photo, code=self.code(data),
                     design=self.design(data), fits=fits, seen=[] if fits else list(self.seen), view=self.view.get())
        n = len(sewn.entries(data, self.garment))
        new = sewn.record(data, self.garment, entry, amounts, self.scope.get())
        self.save_data(new, self.scope.get())
        added = next((e.get("changed") or {} for e in sewn.entries(new, self.garment) if e not in sewn.entries(data, self.garment)), {})
        cut = [fit.ADJ[k][1] for k, mm in amounts.items() if abs(mm - added.get(k, 0)) > 0.6]
        self.seen, self.photo, self.wrote = [], None, (date, self.fabric.get())
        self.photo_said.configure(text="")
        self.notes.set("")
        self.view.set("")
        self.fits.set("yes")
        self.still = {}
        self.paint_past()
        self.paint()
        self.say("Saved. %s%s" % (
            "" if not added else "%s drafted with it from now on." % ("Every garment is" if self.scope.get() == "all" else "The next %s is" % self.title.lower()),
            " %s: at the limit of what the draft allows." % ", ".join(cut) if cut else ""))
        return len(sewn.entries(new, self.garment)) == n + 1

    def say(self, words, bad=False):
        self.said.configure(text=words, fg="#d93025" if bad else self.kit.C["accent"])
        return False

    def paint_past(self):
        kit, C, S, lab = self.kit, self.kit.C, self.kit.S, self.kit.lab
        for w in self.past.winfo_children():
            w.destroy()
        for n, e in reversed(list(enumerate(sewn.entries(self.load(), self.garment)))):
            row = kit.tk.Frame(self.past, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
            row.pack(fill="x", pady=S(3))
            path = os.path.join(self.folder, "sewn", os.path.basename(str(e.get("photo") or "")))
            if e.get("photo") and os.path.exists(path):
                img = kit.photo(path, S(84))
                if img:
                    pic = kit.tk.Label(row, image=img, bg=C["card"], cursor="hand2")
                    pic.pack(side="left", padx=S(6), pady=S(6))
                    pic.configure(takefocus=1, highlightthickness=2, highlightbackground=C["card"], highlightcolor=C["accent"])
                    for ev in ("<Button-1>", "<Return>", "<space>"):
                        pic.bind(ev, lambda e, p=path: kit.open_path(p))
            kit.ttk.Button(row, text="Remove", command=lambda n=n: self.remove(n)).pack(side="right", padx=S(8))
            text = kit.tk.Frame(row, bg=C["card"])
            text.pack(side="left", fill="x", expand=True, padx=S(8), pady=S(6))
            lab(text, "%s%s%s" % (e.get("date", "?"), ", " + str(e["fabric"]) if e.get("fabric") else "", ": fits" if e.get("fits") else ""), 12, "bold").pack(anchor="w")
            changed = ", ".join("%s %s %s" % (fit.ADJ[k][1].lower(), lengths.show(mm, self.unit, 16, plus=True), self.unit)
                                for k, mm in (e.get("changed") or {}).items() if k in fit.ADJ)
            words = [sewn.SIGN[s][2] for s in e.get("seen") or [] if s in sewn.SIGN] + ([str(e["notes"])] if e.get("notes") else [])
            if e.get("view") in ("same", "other"):
                words.append("The 3D view showed %s" % ("the same" if e["view"] == "same" else "something else"))
            if changed:
                words.append("Changed for %s: %s" % ("every garment" if e.get("for", "all") == "all" else "this garment", changed))
            words.append("Pattern #%s%s" % (e["code"], ", design \"%s\"" % e["design"] if e.get("design") else "") if e.get("code") else "")
            lab(text, ". ".join(w.rstrip(".") for w in words if w), 10, colour=C["sub"], wraplength=S(720), justify="left").pack(anchor="w")

    def remove(self, n):
        """Take one out of the list, and its corrections with it."""
        data = self.load()
        e = sewn.entries(data, self.garment)[n]
        self.save_data(sewn.take_back(data, self.garment, n), e.get("for", "all"))
        self.still, self.wrote = {}, None
        self.paint_past()
        self.paint()
        self.say("Removed%s." % (", and its corrections with it" if e.get("changed") else ""))
