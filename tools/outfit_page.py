#!/usr/bin/env python3
"""
outfit_page.py - the Outfit page (IMPROVEMENTS.md, 50): the person's body, a rail of garments to put on it, and what is worn. The rules (what goes over
what, how layers are pressed under each other, the shopping list) are in outfits.py; the garments are draped by live.py's processes, a few at a
time, and kept, so putting a jacket on or off sews nothing twice.

`kit` is the app's own look (colours, fonts, cards, pictures), as in sewn_window.py.
"""
import os
import queue
import threading
import time

import cloth
import design
import fit
import outfits
import sewn

AS_DRAFTED = "as drafted"
USUAL = "in its usual cloth"


class Dresser:
    """Garments draped in processes of their own, a few at once; what is done is kept."""

    MOST = max(1, min(3, (os.cpu_count() or 4) // 4))
    REST = 25.0                                               # s without work after which the processes are let go

    def __init__(self):
        self.done, self.failed, self.queue, self.hands, self.plain, self.m = {}, {}, [], [], None, None

    def person(self, m):
        """Another body: nothing that was draped fits it."""
        if m != self.m:
            self.close()
            self.done, self.failed, self.queue, self.plain, self.m = {}, {}, [], None, dict(m)
            self._hand()                                      # (it sends the body first)

    def want(self, jobs):
        """jobs: [(id, garment, the person's data)]. Anything asked for before and not here is dropped."""
        busy = {h["job"] for h in self.hands if h["job"]}
        self.queue = [j for j in jobs if j[0] not in self.done and j[0] not in self.failed and j[0] not in busy]
        self._give()

    def _hand(self):
        import live
        self.hands.append(dict(worker=live.Worker(self.m), job=None, body=None, since=time.time()))
        return self.hands[-1]

    def _give(self):
        while self.queue:
            h = next((h for h in self.hands if h["job"] is None), None) or (self._hand() if len(self.hands) < self.MOST else None)
            if h is None:
                return
            job, key, cfg = self.queue.pop(0)
            h.update(job=job, asked=h["worker"].show(key, cfg), since=time.time())

    def working(self):
        return [h["job"] for h in self.hands if h["job"]] + [j[0] for j in self.queue]

    def poll(self):
        """What has come since: True when something was finished (or cannot be done)."""
        news = False
        for h in list(self.hands):
            for s in h["worker"].poll():
                if s["what"] == "body":
                    h["body"] = s
                    if self.plain is None:
                        self.plain, news = s, True
                elif s["what"] == "failed":
                    news = True
                    if h["job"]:
                        self.failed[h["job"]] = s["why"]
                    elif self.plain is None:                  # no body can be made of these measurements
                        self.failed[""] = s["why"]
                    h.update(job=None, since=time.time())
                    if h["worker"].closed:
                        self.hands.remove(h)
                        break
                elif s["what"] == "scene" and s.get("state") == "settled" and s.get("id") == h.get("asked") and h["job"]:
                    self.done[h["job"]] = (s, h["body"])
                    h.update(job=None, since=time.time())
                    news = True
        self._give()
        if self.hands and not self.queue and all(h["job"] is None and time.time() - h["since"] > self.REST for h in self.hands) and self.plain is not None:
            self.close()
        return news

    def close(self):
        for h in self.hands:
            h["worker"].close()
        self.hands = []


class Page:
    """In frame. garments: [(key, title)] for the rail; load() -> the person's data; save(data) writes its outfits; details(key, design) opens a garment;
    make(worn) and listing(worn): the patterns, the shopping list."""

    def __init__(self, kit, frame, garments, load, save, details, make, listing, folder, cloths=dict):
        """cloths() -> {name: a saved fabric that was tested (cloth.py)}."""
        import pane3d
        self.cloths = cloths
        self.kit, self.frame, self.names, self.load, self.save_data, self.details, self.folder = kit, frame, dict(garments), load, save, details, folder
        self.dresser, self.trims, self.colours, self.news, self.asked, self.shown, self.last, self.grab, self.ids, self.latest = Dresser(), {}, {}, queue.Queue(), 0, None, None, None, {}, {}
        self.worn, self.saved, self.cfg, self._after, self.open_ = [], {}, None, None, False
        tk, ttk, C, S, F, lab = kit.tk, kit.ttk, kit.C, kit.S, kit.F, kit.lab
        body = tk.Frame(frame, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=S(32), pady=(0, S(20)))

        rail = kit.Scroll(body, C["bg"])
        rail.configure(width=S(256))
        rail.pack_propagate(False)
        rail.pack(side="left", fill="y")
        self.tiles = {}
        for i, (k, title) in enumerate(garments):
            f = tk.Frame(rail.inner, bg=C["card"], highlightthickness=1, highlightbackground=C["border"], highlightcolor=C["accent"], cursor="hand2", takefocus=True)
            f.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0, S(6)), pady=(0, S(6)))
            pic = kit.asset("thumbs/%s%s.png" % (k, "_dark" if kit.dark else ""), 0.42)
            ws = [tk.Label(f, image=pic, bg=C["card"]) if pic else tk.Label(f, bg=C["card"]), lab(f, title, 10, wraplength=S(104), justify="center", bg=C["card"])]
            ws[0].pack(padx=S(4), pady=(S(6), 0))
            ws[1].pack(padx=S(4), pady=(0, S(6)))
            self.tiles[k] = (f, ws, pic)
            for w in [f] + ws:
                w.bind("<ButtonPress-1>", lambda e, k=k: self.take(e, k, None))
                w.bind("<B1-Motion>", self.carry)
                w.bind("<ButtonRelease-1>", self.drop)
            for ev in ("<Return>", "<space>"):
                f.bind(ev, lambda e, k=k: self.toggle(k))
        for c in (0, 1):
            rail.inner.columnconfigure(c, weight=1, uniform="g")

        side = tk.Frame(body, bg=C["bg"], width=S(286))
        side.pack(side="right", fill="y")
        side.pack_propagate(False)
        lab(side, "Outfit", 14, "bold", display=True).pack(anchor="w")
        row = tk.Frame(side, bg=C["bg"])
        row.pack(fill="x", pady=(S(4), S(2)))
        self.pick = ttk.Combobox(row, state="readonly", font=F(11), width=14)
        self.pick.pack(side="left", fill="x", expand=True)
        self.pick.bind("<<ComboboxSelected>>", lambda e: self.choose())
        row = tk.Frame(side, bg=C["bg"])
        row.pack(fill="x", pady=(S(2), 0))
        ttk.Button(row, text="Save this outfit...", command=self.keep).pack(side="left", fill="x", expand=True)
        self.gone = ttk.Button(row, text="Delete", width=7, command=self.delete)
        self.gone.pack(side="left", padx=(S(6), 0))
        self.list = tk.Frame(side, bg=C["bg"])
        self.list.pack(fill="x", pady=(S(8), 0))
        self.about = lab(side, "", 10, colour=C["sub"], wraplength=S(280), justify="left")
        self.about.pack(anchor="w", pady=(S(8), 0))
        self.glb = ttk.Button(side, text="Save as a 3D file...", command=self.save_glb)
        self.glb.pack(side="bottom", fill="x", pady=(S(6), 0))
        self.listing = ttk.Button(side, text="Only the shopping list", command=lambda: listing([list(q) for q in self.worn]))
        self.listing.pack(side="bottom", fill="x", pady=(S(6), 0))
        self.make = ttk.Button(side, text="Make all the patterns", style="Accent.TButton", command=lambda: make([list(q) for q in self.worn]))
        self.make.pack(side="bottom", fill="x")

        mid = tk.Frame(body, bg=C["bg"])
        mid.pack(side="left", fill="both", expand=True, padx=S(14))
        self.said = lab(mid, "", 11, colour=C["sub"], wraplength=S(520), justify="left", anchor="w")
        self.said.pack(side="bottom", fill="x", pady=(S(6), 0))
        mid.bind("<Configure>", lambda e: self.said.configure(wraplength=max(S(200), e.width - S(6))))
        edge = tk.Frame(mid, bg=C["border"], padx=1, pady=1)
        edge.pack(side="top", fill="both", expand=True)
        self.pane = p = pane3d.Pane(edge, dict(C, board=C["card"], piece=C["card"], warn="#d93025"), S, F(10)[0], dark=kit.dark, plain=True)
        p.frame.pack(fill="both", expand=True)
        p.on_press, p.on_drag, p.on_release = lambda hit, e: hit is not None and self.take(e, self.under(hit), hit), self.carry, self.drop
        p.on_hover = lambda hit, e: self.hover(self.under(hit) if hit else None)
        p.on_double = lambda hit, e: hit is not None and self.open_details(self.under(hit))
        self.ghost = tk.Label(kit.root, bg=C["accent"], fg=C["on_accent"], font=F(11, "bold"), padx=S(10), pady=S(4))
        self.hover(None)

    # ---- on and off the page
    def show(self):
        """The page is looked at: what is not draped yet is draped."""
        self.open_ = True
        self.refresh()
        if self._after is None:
            self.poll()

    def hide(self):
        self.open_ = False

    def close(self):
        if self._after is not None:
            self.kit.root.after_cancel(self._after)
            self._after = None
        self.dresser.close()
        self.pane.close()

    def refresh(self):
        """The person's data may have changed: measurements, corrections, a design."""
        if not self.open_:
            return
        data = self.load()
        try:
            self.cfg, guessed = outfits.measured(data)
            self.dresser.person(fit.numeric(self.cfg))
        except (ValueError, KeyError):
            self.cfg = None
        self.worn, self.saved = outfits.read(data)
        if self.cfg is None:
            self.dresser.failed[""] = "the body needs at least the chest, the waist or the hips"
            guessed = []
        words = [fit.LABEL[k].lower() for k in guessed]
        self.about.configure(text=("Worked out from the other measurements: %s. Measure them before you cut." % ", ".join(words) if words else
                                   "Every measurement of the body is there.") + "\nA preview: how deep the body is for its girth is an estimate, and only a sewn muslin tells how it fits." +
                             "".join("\n%s: %s" % (self.names[k], sewn.checked(data, k)) for k, _ in self.worn if not sewn.checked(data, k).startswith("3D not")))
        self.paint_list()
        self.dress()

    # ---- what is worn
    def set_worn(self, worn):
        self.worn = worn
        self.store()

    def store(self, saved=None):
        if saved is not None:
            self.saved = saved
        self.save_data(outfits.write(self.load(), self.worn, self.saved))
        self.refresh()

    def put_on(self, key, name=None):
        data = self.load()
        worn, off = outfits.put_on(self.worn, key, design.current_version(data, key) or "" if name is None else name)
        self.set_worn(worn)
        self.say("%s on%s." % (self.names[key], ", instead of the %s" % " and the ".join(self.names[g].lower() for g in off) if off else ""))

    def take_off(self, key):
        self.set_worn(outfits.take_off(self.worn, key))
        self.say("%s off." % self.names[key])

    def toggle(self, key):
        self.take_off(key) if key in dict(map(tuple, self.worn)) else self.put_on(key)

    def open_details(self, key):
        self.details(key, dict(map(tuple, self.worn)).get(key, ""))

    def redesigned(self, key):
        """A design was saved in the design window: this outfit wears it."""
        if key in dict(map(tuple, self.worn)):
            now = design.current_version(self.load(), key) or ""
            self.set_worn([[g, now if g == key else d] for g, d in self.worn])

    def sew_from(self, key, name):
        """What a garment is sewn from: a saved fabric that was tested, or its usual cloth. It hangs accordingly."""
        data, f = dict(self.load()), self.cloths().get(name)
        has = {g: c for g, c in (data.get("cloth") or {}).items() if g != key}
        data["cloth"] = dict(has, **{key: dict({k: f[k] for k in cloth.FIELDS}, name=name)}) if f else has
        self.save_data(data, "cloth")
        self.refresh()
        self.say("%s in %s." % (self.names[key], name if f else "its usual cloth"))

    # ---- saved outfits
    def name_now(self):
        return next((n for n, w in self.saved.items() if w == self.worn), None)

    def choose(self, name=None):
        name = name or self.pick.get()
        if name in self.saved:
            self.set_worn([list(q) for q in self.saved[name]])
            self.say("%s: %s." % (name, ", ".join(self.names[g].lower() for g, _ in self.worn) or "nothing on"))

    def keep(self, name=None):
        from tkinter import simpledialog
        name = name or simpledialog.askstring("Outfit", "A name for this outfit:", initialvalue=self.name_now() or "", parent=self.kit.root)
        if name and name.strip():
            self.store(dict(self.saved, **{name.strip(): [list(q) for q in self.worn]}))
            self.say("%s is saved." % name.strip())

    def delete(self):
        name = self.name_now()
        if name:
            self.store({n: w for n, w in self.saved.items() if n != name})
            self.say("%s is no longer in the list; its garments stay on." % name)

    # ---- the list at the right
    def paint_list(self):
        kit, tk, ttk, C, S = self.kit, self.kit.tk, self.kit.ttk, self.kit.C, self.kit.S
        import pane3d
        on = dict(map(tuple, self.worn))
        for k in [k for k in self.colours if k not in on]:
            del self.colours[k]
        for k in on:
            if k not in self.colours:                         # a garment keeps its colour while it is worn
                self.colours[k] = next((c for c in pane3d.PALETTE if c not in self.colours.values()), pane3d.PALETTE[len(self.colours) % len(pane3d.PALETTE)])
        name = self.name_now()
        self.pick.configure(values=list(self.saved))
        self.pick.set(name or ("(not saved)" if on else "(nothing on)"))
        self.gone.state(["!disabled" if name else "disabled"])
        for b in (self.make, self.listing, self.glb):
            b.state(["!disabled" if on else "disabled"])
        for k, (f, ws, _) in self.tiles.items():
            bg = C["accent_soft"] if k in on else C["card"]
            f.configure(bg=bg, highlightbackground=C["accent"] if k in on else C["border"])
            for w in ws:
                w.configure(bg=bg)
        for w in self.list.winfo_children():
            w.destroy()
        self.rows = {}
        if not on:
            kit.lab(self.list, "Drag garments from the left onto the body, or click them.", 11, colour=C["sub"], wraplength=S(276), justify="left").pack(anchor="w")
        for key, d in reversed(self.worn):                    # the outermost on top
            r = tk.Frame(self.list, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
            r.pack(fill="x", pady=(0, S(6)))
            top = tk.Frame(r, bg=C["card"])
            top.pack(fill="x", padx=S(8), pady=(S(6), S(2)))
            tk.Frame(top, bg="#%02x%02x%02x" % tuple(int(255 * v) for v in self.colours[key]), width=S(12), height=S(12)).pack(side="left")
            kit.lab(top, " " + self.names[key], 11, "bold").pack(side="left")
            ttk.Button(top, text="✕", width=3, command=lambda k=key: self.take_off(k)).pack(side="right")
            ttk.Button(top, text="Details", width=7, command=lambda k=key: self.open_details(k)).pack(side="right", padx=S(4))
            names, shelf, now = design.versions(self.cfg or {}, key), self.cloths(), cloth.of(self.cfg, key)[0]
            box = made = None
            if shelf or now:
                made = ttk.Combobox(r, state="readonly", values=[USUAL] + sorted(shelf, key=str.lower), font=kit.F(10))
                made.set("in %s" % now if now else USUAL)
                made.pack(side="bottom", fill="x", padx=S(8), pady=(0, S(6)))
                made.bind("<<ComboboxSelected>>", lambda e, k=key, b=made: self.sew_from(k, b.get()))
            if names:
                box = ttk.Combobox(r, state="readonly", values=[AS_DRAFTED] + names, font=kit.F(10))
                box.set(d or AS_DRAFTED)
                box.pack(fill="x", padx=S(8), pady=(0, S(6)))
                box.bind("<<ComboboxSelected>>", lambda e, k=key, b=box: self.put_on(k, "" if b.get() == AS_DRAFTED else b.get()))
            else:
                tk.Frame(r, bg=C["card"], height=S(4)).pack()
            self.rows[key] = (r, box, made)

    # ---- on the body
    def dress(self):
        """Have what is worn draped, and show what there is."""
        if self.cfg is None:
            self.pane.say("No body yet: %s." % self.dresser.failed.get("", ""), warn=True)
            return
        cfg = outfits.dressed(self.cfg, self.worn)
        shape = {k: v for k, v in cfg.items() if k != "pattern"}      # (seam allowances do not change how it hangs)
        self.ids = {k: "%s:%s:%s" % (k, fit.measurement_code(design.stamp_cfg(shape, k)), sorted(cloth.of(cfg, k)[1].items())) for k, _ in self.worn}
        self.dresser.want([(self.ids[k], k, cfg) for k, _ in self.worn])
        self.compose()

    def compose(self):
        """What is ready, worn together: worked out beside the window, which stays quick."""
        d = self.dresser
        for k, _ in self.worn:
            if self.ids.get(k) in d.done:
                self.latest[k] = self.ids[k]
        ids = {k: self.latest[k] for k, _ in self.worn if self.latest.get(k) in d.done}      # (a garment that is sewn anew is seen as it was until then)
        ready = [k for k, _ in self.worn if k in ids]
        wait = [self.names[k].lower() for k, _ in self.worn if self.ids.get(k) in d.working()]
        bad = [self.names[k].lower() for k, _ in self.worn if self.ids.get(k) in d.failed]
        self.pane.say(("Sewing the %s…" % " and the ".join(wait)) if wait else "The %s cannot be shown on the body: %s." % (
            " and the ".join(bad), next(d.failed[self.ids[k]] for k, _ in self.worn if self.ids.get(k) in d.failed)) if bad else "", warn=bool(bad and not wait))
        what = tuple(ids[k] for k in ready), tuple(self.colours.get(k) for k in ready), d.plain is not None
        if d.plain is None or what == self.shown:
            return
        self.shown, self.asked = what, self.asked + 1
        got = [d.done[ids[k]] for k in ready]
        body = next((b for s, b in got if any(p["name"] == "HOOD" for p in s["panels"])), None) or d.plain      # (a hood is worn on a head)
        cfg, colours, trims, number = outfits.dressed(self.cfg, self.worn), dict(self.colours), self.trims, self.asked
        wanted = lambda: number == self.asked                 # (another picture was asked for since: this one stops, or they would slow each other down)

        def work():
            try:
                import pane3d
                import trim3d
                import wardrobe as W
                whole, worn, skin = outfits.together([s for s, _ in got], body, wanted=wanted)
                items = []
                for k, s in zip(ready, worn):
                    if not wanted():
                        return
                    if ids[k] not in trims:
                        trims[ids[k]] = trim3d.Trim(W.build_garment(k, cfg, fit.numeric(cfg)))
                    cloth = pane3d.Cloth(s)
                    items += outfits.shown_items(cloth, s["shown"], trims[ids[k]].items(cloth, lambda name, k=k: colours[k]))
                self.news.put((number, whole, items, skin, dict(colours)))
            except outfits.Late:
                pass
            except Exception as ex:                           # noqa: BLE001 - shown in the view
                self.news.put((number, ex, None, None, None))
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        """While the window lives: finished garments and finished pictures."""
        self._after = self.kit.root.after(120 if self.open_ or self.dresser.hands else 1000, self.poll)
        if self.dresser.poll() and self.open_ and self.cfg is not None:
            self.compose()
        try:
            while True:
                number, whole, items, skin, colours = self.news.get_nowait()
                if number != self.asked:
                    continue
                if isinstance(whole, Exception):
                    self.pane.say("This cannot be shown together: %s" % whole, warn=True)
                    continue
                self.last = whole, items, skin
                self.pane.palette = colours
                self.pane.set_body(skin)
                if whole is None:
                    self.pane.clear()
                else:
                    self.pane.show(whole)
                    self.pane.paint(items)
        except queue.Empty:
            pass

    # ---- by hand
    def under(self, hit):
        return self.pane.cloth.panels[hit["panel"]]["name"]

    def say(self, words):
        self.said.configure(text=words)

    def hover(self, key):
        self.say("%s: double-click for its details, drag it off the body to take it off." % self.names[key] if key else
                 "Drag beside the body to turn it. Wheel: closer. Right-drag: move.")

    def take(self, e, key, hit):
        """A garment is taken hold of, on the rail (hit None) or on the body."""
        self.grab = dict(key=key, on=hit is not None, x=e.x_root, y=e.y_root, moved=False)
        if hit is None:
            self.tiles[key][0].focus_set()
        return True

    def carry(self, e):
        g = self.grab
        if g is None:
            return
        if not g["moved"] and abs(e.x_root - g["x"]) + abs(e.y_root - g["y"]) > self.kit.S(8):
            g["moved"] = True
            self.ghost.configure(text=self.names[g["key"]])
        if g["moved"]:
            root = self.kit.root
            self.ghost.place(x=e.x_root - root.winfo_rootx() + self.kit.S(10), y=e.y_root - root.winfo_rooty() + self.kit.S(10))
            self.ghost.lift()
            over = self.over(e)
            self.say(("Let go: %s on." if over else "Drag the %s onto the body.") % (self.names[g["key"]].lower()) if not g["on"] else
                     "Let go: it stays on." if over else "Let go: %s off." % self.names[g["key"]].lower())

    def over(self, e):
        """The mouse is over the view (a garment lifted off the body: still over what is worn)."""
        cv = self.pane.cv
        x, y = e.x_root - cv.winfo_rootx(), e.y_root - cv.winfo_rooty()
        if not (0 <= x < cv.winfo_width() and 0 <= y < cv.winfo_height()):
            return False
        return not self.grab["on"] or self.pane.at(x, y) is not None

    def drop(self, e):
        g, over = self.grab, self.grab is not None and self.over(e)
        self.grab = None
        self.ghost.place_forget()
        if g is None:
            return
        if not g["on"] and not g["moved"]:
            self.toggle(g["key"])
        elif not g["on"] and over:
            self.put_on(g["key"])
        elif g["on"] and g["moved"] and not over:
            self.take_off(g["key"])
        else:
            self.hover(g["key"] if g["on"] else None)

    # ---- to other programs
    def save_glb(self, path=None):
        """What is shown as a .glb file (opens in 3D Viewer, Blender and others), or as an .obj."""
        import pane3d
        import view3d
        from tkinter import filedialog, messagebox
        if self.last is None or self.last[0] is None:
            return None
        path = path or filedialog.asksaveasfilename(parent=self.kit.root, title="Save the outfit as a 3D file", initialdir=self.folder() if os.path.isdir(self.folder()) else None,
                                                    initialfile=(self.name_now() or "outfit") + ".glb", defaultextension=".glb", filetypes=[("3D model", "*.glb"), ("Wavefront OBJ, for older programs", "*.obj")])
        if not path:
            return None
        whole, items, skin = self.last
        at = whole["piece"][whole["tri"][:, 0]]
        parts = [("body", skin["pos"], skin["nor"], skin["tri"], pane3d.SKIN_RGB)]
        for key, _ in self.worn:
            mine = [i for i, p in enumerate(whole["panels"]) if p["name"] == key]
            t = whole["tri"][[a in mine for a in at]] if len(at) else at
            if len(t):
                parts.append((self.names[key], whole["pos"], whole["nor"], t, self.pane.palette[key]))
        parts += [("details %d" % i, V, N, T, rgb) for i, (V, N, T, rgb) in enumerate(view3d.by_colour(items))]
        try:
            view3d.save(path, parts)
        except OSError as ex:
            messagebox.showerror("Outfit", "Could not save it: %s" % ex)
            return None
        self.say("Saved: %s" % os.path.basename(path))
        return path
