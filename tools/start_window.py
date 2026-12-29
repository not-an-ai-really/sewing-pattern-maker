#!/usr/bin/env python3
"""
start_window.py - the first garment, one thing after the other (IMPROVEMENTS.md 63): a small window beside the app that says what comes next.

    StartWindow(parent, look, steps, done, on_close)
        steps: [(key, title, words, [(what the button says, what it does)])]      done(key): was it done already (looked at again and again)

It opens by itself the first time the app is started, and again from Help. Nothing in it is a lesson: every button does the real thing in the app.
Tests: win.boxes, win.press(key, n), win.now.
"""


class StartWindow:
    def __init__(self, parent, look, steps, done, on_close=None):
        import tkinter as tk
        from tkinter import ttk
        self.steps, self.is_done, self.on_close = steps, done, on_close
        C, S, F = self.C, self.S, self.F = look["C"], look["S"], look["F"]
        w = self.win = tk.Toplevel(parent)
        w.title("Your first garment")
        w.configure(bg=C["bg"])
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.bind("<Escape>", lambda e: self.close())
        lab = lambda p, text, size=10, weight="normal", colour=None, **kw: tk.Label(p, text=text, bg=p.cget("bg"), fg=colour or C["text"], font=F(size, weight), justify="left", anchor="w", **kw)
        lab(w, "Your first garment", 16, "bold").pack(anchor="w", padx=S(16), pady=(S(12), 0))
        lab(w, "From nothing to a sewn piece. Leave this window open beside the app; each button does the next thing there.", 10, colour=C["sub"], wraplength=S(400)).pack(
            anchor="w", padx=S(16), pady=(0, S(8)))
        self.boxes, self.now = {}, None
        for n, (key, title, words, buttons) in enumerate(steps, 1):
            box = tk.Frame(w, bg=C["card"], highlightthickness=1, highlightbackground=C["border"])
            box.pack(fill="x", padx=S(16), pady=(0, S(6)))
            head = lab(box, title, 12, "bold")
            head.pack(anchor="w", padx=S(10), pady=(S(6), S(6)))
            inner = tk.Frame(box, bg=C["card"])
            lab(inner, words, 10, colour=C["sub"], wraplength=S(380)).pack(anchor="w")
            row = tk.Frame(inner, bg=C["card"])
            row.pack(anchor="w", pady=(S(6), S(8)))
            bs = []
            for k, (text, do) in enumerate(buttons):
                b = ttk.Button(row, text=text, style=look["accent"] if k == 0 else look["button"], command=lambda key=key, do=do: self.do(key, do))
                b.pack(side="left", padx=(0, S(6)))
                bs.append(b)
            self.boxes[key] = dict(n=n, title=title, box=box, head=head, inner=inner, buttons=bs)
            box.configure(takefocus=1, highlightcolor=C["text"])
            for q, evs in ((box, ("<Button-1>", "<Return>", "<space>")), (head, ("<Button-1>",))):
                q.configure(cursor="hand2")
                for ev in evs:
                    q.bind(ev, lambda e, key=key: self.open(key))
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(fill="x", padx=S(16), pady=S(10))
        ttk.Button(foot, text="Close", style=look["button"], command=self.close).pack(side="right")
        lab(foot, "Help opens it again.", 9, colour=C["sub"]).pack(side="left")
        self.look_again()

    def do(self, key, fn):
        fn()
        if self.win.winfo_exists():
            self.paint()

    def press(self, key, n=0):
        self.boxes[key]["buttons"][n].invoke()

    def open(self, key):
        """A step that is not the next one, to look at."""
        self.now = key
        self.paint(keep=True)

    def paint(self, keep=False):
        done = {k for k in self.boxes if self.is_done(k)}
        if not keep or self.now is None:
            self.now = next((k for k in self.boxes if k not in done), None)
        for k, b in self.boxes.items():
            b["head"].configure(text="%s  %s" % ("\u2713" if k in done else "%d " % b["n"], b["title"]), fg=self.C["accent"] if k == self.now else self.C["sub"] if k in done else self.C["text"])
            b["box"].configure(highlightbackground=self.C["accent"] if k == self.now else self.C["border"])
            if k == self.now and not b["inner"].winfo_manager():
                b["inner"].pack(fill="x", padx=self.S(10))
            elif k != self.now:
                b["inner"].pack_forget()
        self.done = done

    def look_again(self):
        """Things are done in the app itself too: the marks follow."""
        if not self.win.winfo_exists():
            return
        done = {k for k in self.boxes if self.is_done(k)}
        if done != getattr(self, "done", None):
            self.paint()
        self.win.after(1500, self.look_again)

    def close(self):
        self.win.destroy()
        if self.on_close:
            self.on_close()
