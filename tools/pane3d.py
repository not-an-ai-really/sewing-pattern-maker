#!/usr/bin/env python3
"""
pane3d.py - the garment on the body inside a window (IMPROVEMENTS.md, 30).

    Cloth    a drape as live.py sends it, and the way between a place on the cloth and the same
             place on the flat, drafted piece: at(), to_draft(), from_draft(), on_body()
    GL       draws off screen with the graphics card (moderngl); Soft does the same with numpy
             alone, slower, where there is no OpenGL 3.3
    Pane     a tkinter widget: turn, zoom, move, colours for the pieces, the room to the body and
             the stretch, and what is painted on the cloth (seams, pockets, buttons, handles)

The picture is copied into a tkinter canvas, so nothing else of the window has to know about 3D.

    python tools\\pane3d.py --selftest
"""
import argparse
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

# one colour a piece, the same on the drawing board (as a tint) and on the body
PALETTE = [(0.36, 0.53, 0.70), (0.80, 0.62, 0.38), (0.47, 0.65, 0.52), (0.62, 0.70, 0.48), (0.70, 0.47, 0.49),
           (0.55, 0.50, 0.70), (0.74, 0.70, 0.42), (0.44, 0.65, 0.69), (0.72, 0.56, 0.62), (0.52, 0.58, 0.50)]
SKIN_RGB = (0.80, 0.76, 0.71)
KNOB_OFF = 45.0            # mm: a knob stands off the cloth, so it shows even where the cloth beside it is a little nearer
VIEWS = {"Front": (0.0, 0.05), "Side": (math.pi / 2, 0.05), "Back": (math.pi, 0.05)}
MODES = {"Pieces": "fabric", "Inside": "inside", "Room": "gap", "Stretch": "stretch"}
PULLS = 0.14                                               # in a pose, the stretch drawn as "pulls hard" (poses.HARD); no percentage is said there
PALE = (0.90, 0.90, 0.92)                                  # the cloth while what lies behind it is shown


def ramp(t, stops):
    """Colours of t (0..1) along [(place, (r, g, b))]."""
    x = [s for s, _ in stops]
    return np.stack([np.interp(t, x, [c[k] for _, c in stops]) for k in range(3)], 1)


ROOM = [(0.0, (0.93, 0.88, 0.76)), (0.4, (0.45, 0.70, 0.72)), (1.0, (0.14, 0.27, 0.50))]          # 0 .. 60 mm from the body
TIGHT = [(0.0, (0.24, 0.45, 0.72)), (0.4, (0.42, 0.66, 0.42)), (0.67, (0.93, 0.80, 0.42)), (1.0, (0.78, 0.20, 0.16))]


class Camera:
    F = 2.6

    def __init__(self):
        self.yaw, self.pitch, self.dist, self.mid, self.pan = 0.35, 0.06, 2600.0, 1150.0, [0.0, 0.0]

    def axes(self):
        cy, sy, cp, sp = math.cos(self.yaw), math.sin(self.yaw), math.cos(self.pitch), math.sin(self.pitch)
        return (np.array([cy, 0.0, -sy]), np.array([-sy * sp, cp, -cy * sp]), np.array([sy * cp, sp, cy * cp]))

    def eye(self):
        R, T, B = self.axes()
        return np.array([0.0, self.mid, 0.0]) + R * self.pan[0] + T * self.pan[1] + B * self.dist

    def matrix(self, w, h, near=100.0, far=9000.0):
        R, T, B = self.axes()
        E = self.eye()
        V = np.eye(4)
        V[0, :3], V[1, :3], V[2, :3] = R, T, B
        V[:3, 3] = -V[:3, :3] @ E
        P = np.zeros((4, 4))
        P[0, 0], P[1, 1] = self.F * h / w, self.F
        P[2, 2], P[2, 3], P[3, 2] = (far + near) / (near - far), 2 * far * near / (near - far), -1.0
        return P @ V

    def project(self, X, w, h):
        """Pixels and depth (mm from the eye) of points X (N x 3)."""
        R, T, B = self.axes()
        d = np.asarray(X, float).reshape(-1, 3) - self.eye()
        z = np.maximum(-(d @ B), 1.0)
        k = self.F * h / 2 / z
        return np.c_[w / 2 + (d @ R) * k, h / 2 - (d @ T) * k], z

    def shift(self, X, dx, dy, h):
        """How far (mm, a vector) something at X moves when the mouse moves dx, dy pixels."""
        R, T, B = self.axes()
        z = max(1.0, -float((np.asarray(X, float) - self.eye()) @ B))
        k = z / (self.F * h / 2)
        return (R * dx - T * dy) * k


class Cloth:
    """A drape as live.scene() sends it."""

    def __init__(self, s):
        self.key, self.title, self.panels, self.left_out = s["key"], s["title"], s["panels"], s["left_out"]
        self.alias = {}                                       # {lining or facing: the piece it lies behind, in the same coordinates}
        self.tri, self.piece, self.seams, self.knit, self.belt = s["tri"], s["piece"], s["seams"], s["knit"], s["belt"]
        self.bent = bool(s.get("bent"))                       # on a body in a pose (poses.py)
        self._tris = [np.where(self.piece[self.tri[:, 0]] == k)[0] for k in range(len(self.panels))]
        self.gap, self.problems = None, []
        self.move(s)

    def move(self, s):
        if getattr(self, "flat", None) is None or not np.array_equal(self.flat, s["flat"]):
            self.flat, self._grid, self.shape = s["flat"], {}, getattr(self, "shape", 0) + 1      # (shape: counts its flat shapes)
        self.pos, self.nor, self.stretch, self.state = s["pos"], s["nor"], s["stretch"], s["state"]
        self.id = s.get("id")                                 # the request it answers (live.Worker.show)
        if "gap" in s:
            self.gap, self.problems = s["gap"], s["problems"]
        elif self.state != "settled":
            self.gap = None

    # ---- the flat piece and the cloth
    def _half_b(self, p, q):
        """True for points q on the mirrored half of a whole piece."""
        (ax, ay), (bx, by) = p["fold"]
        side = (bx - ax) * (q[:, 1] - ay) - (by - ay) * (q[:, 0] - ax)
        own = p.get("own")
        if own is None:                                       # the drafted half lies where most of x > 0 is
            f = self.flat[p["a"]:p["b"]]
            s = (bx - ax) * (f[:, 1] - ay) - (by - ay) * (f[:, 0] - ax)
            own = p["own"] = 1.0 if np.abs(f[s > 0][:, 0]).sum() and f[s > 0][:, 0].mean() > f[s <= 0][:, 0].mean() else -1.0
        return side * own < 0

    @staticmethod
    def _over_fold(p, q):
        a, b = (np.asarray(v, float) for v in p["fold"])
        d = (b - a) / max(math.hypot(*(b - a)), 1e-9)
        v = q - a
        return a + 2 * np.outer(v @ d, d) - v

    def to_draft(self, k, q):
        """Points q (N x 2) of panel k on the drafted piece."""
        p, q = self.panels[k], np.array(q, float).reshape(-1, 2)
        if p["mirrored"]:
            q[:, 0] = p["lo"] + p["hi"] - q[:, 0]
        elif p["whole"]:
            b = self._half_b(p, q)
            if b.any():
                q[b] = self._over_fold(p, q[b])
        return q

    def from_draft(self, name, q, worn=None):
        """[(panel, points on it)] of drafted points q on every copy of the piece (both halves of a
        whole one); worn: only the wearer's "left" or "right"."""
        q, out = np.asarray(q, float).reshape(-1, 2), []
        name = self.alias.get(name, name)
        for k, p in enumerate(self.panels):
            if p["name"] != name:
                continue
            if p["whole"]:
                halves = [(q, 1), (self._over_fold(p, q), -1)]
                if worn:                                      # the drafted half is the one at x > 0, the wearer's left
                    halves = halves[:1] if (worn == "left") == (self._side_of(k, q) > 0) else halves[1:]
                out += [(k, h) for h, _ in halves]
            elif worn in (None, p["worn"]):
                h = q.copy()
                if p["mirrored"]:
                    h[:, 0] = p["lo"] + p["hi"] - h[:, 0]
                out.append((k, h))
        return out

    def _side_of(self, k, q):
        P, _ = self.on_body(k, q)
        return float(P[:, 0].mean())

    CELL = 40.0

    def _cells(self, k):
        """Which triangles lie near each cell of a grid over panel k: (origin, columns, rows, table)."""
        if k not in self._grid:
            T = self.tri[self._tris[k]]
            V = self.flat[T].astype(float)
            lo, hi = V.min((0, 1)) - self.CELL, V.max((0, 1)) + self.CELL
            nx, ny = (np.ceil((hi - lo) / self.CELL)).astype(int) + 1
            a = ((V.min(1) - lo) / self.CELL).astype(int)
            b = ((V.max(1) - lo) / self.CELL).astype(int)
            cell, who = [], []
            for dx in range(int((b - a)[:, 0].max()) + 1):
                for dy in range(int((b - a)[:, 1].max()) + 1):
                    m = np.where((a[:, 0] + dx <= b[:, 0]) & (a[:, 1] + dy <= b[:, 1]))[0]
                    cell.append((a[m, 1] + dy) * nx + a[m, 0] + dx)
                    who.append(m)
            cell, who = np.concatenate(cell), np.concatenate(who)
            o = np.argsort(cell, kind="stable")
            cell, who = cell[o], who[o]
            n = np.bincount(cell, minlength=nx * ny)
            table = np.full((nx * ny, max(1, int(n.max()))), -1)
            table[cell, np.arange(len(cell)) - np.repeat(np.cumsum(n) - n, n)] = who
            self._grid[k] = (lo, nx, ny, table, T, V)
        return self._grid[k]

    def weights(self, k, q):
        """(points of the mesh, their shares) for places q on panel k: the triangle each lies in, or
        the nearest one, carried on a little past its edge."""
        q = np.asarray(q, float).reshape(-1, 2)
        lo, nx, ny, table, T, V = self._cells(k)
        c = ((q - lo) / self.CELL).astype(int)
        inside = (c >= 0).all(1) & (c[:, 0] < nx) & (c[:, 1] < ny)
        near = np.where(inside[:, None], table[np.clip(c[:, 1], 0, ny - 1) * nx + np.clip(c[:, 0], 0, nx - 1)], -1)
        A, v0, v1 = V[near, 0], V[near, 1] - V[near, 0], V[near, 2] - V[near, 0]
        den = v0[..., 0] * v1[..., 1] - v0[..., 1] * v1[..., 0]
        den = np.where(np.abs(den) < 1e-9, 1e-9, den)
        w = q[:, None] - A
        b = (w[..., 0] * v1[..., 1] - w[..., 1] * v1[..., 0]) / den
        g = (v0[..., 0] * w[..., 1] - v0[..., 1] * w[..., 0]) / den
        a = 1 - b - g
        low = np.where(near >= 0, np.minimum(np.minimum(a, b), g), -np.inf)
        t, r = low.argmax(1), np.arange(len(q))
        sh, idx = np.stack([a[r, t], b[r, t], g[r, t]], 1), T[near[r, t]]
        far = low[r, t] < -1e-6                               # beside the piece: the nearest triangle of all
        if far.any():
            idx[far], sh[far] = self._nearest(k, q[far])
        return idx, sh

    def _nearest(self, k, q):
        T = self.tri[self._tris[k]]
        A, B, C = (self.flat[T[:, c]].astype(float) for c in range(3))
        v0, v1 = B - A, C - A
        den = v0[:, 0] * v1[:, 1] - v0[:, 1] * v1[:, 0]
        den = np.where(np.abs(den) < 1e-9, 1e-9, den)
        out, idx = np.zeros((len(q), 3)), np.zeros((len(q), 3), int)
        for s in range(0, len(q), 256):
            w = q[s:s + 256, None] - A
            b = (w[..., 0] * v1[:, 1] - w[..., 1] * v1[:, 0]) / den
            c = (v0[:, 0] * w[..., 1] - v0[:, 1] * w[..., 0]) / den
            a = 1 - b - c
            t = np.minimum(np.minimum(a, b), c).argmax(1)
            r = np.arange(len(t))
            sh = np.stack([a[r, t], b[r, t], c[r, t]], 1)
            sh = np.clip(sh, -0.25, 1.25)
            out[s:s + 256], idx[s:s + 256] = sh / sh.sum(1, keepdims=True), T[t]
        return idx, out

    def on_body(self, k, q, at=None):
        """(places, outward directions) in 3D of places q on panel k. at: weights() kept from before."""
        idx, w = at or self.weights(k, q)
        P = (self.pos[idx] * w[..., None]).sum(1)
        N = (self.nor[idx] * w[..., None]).sum(1)
        return P, N / np.maximum(np.linalg.norm(N, axis=1), 1e-9)[:, None]

    def pull(self, k, q, move):
        """A move on the body (a vector, mm) at place q of panel k, taken apart: (the same move on the flat
        piece, on this panel, and how much of it goes away from the body)."""
        idx, w = self.weights(k, q)
        T = idx[0]
        A = np.stack([self.flat[T[1]] - self.flat[T[0]], self.flat[T[2]] - self.flat[T[0]]], 1).astype(float)
        D = np.stack([self.pos[T[1]] - self.pos[T[0]], self.pos[T[2]] - self.pos[T[0]]], 1).astype(float)
        n = self.on_body(k, q, (idx, w))[1][0]
        out = float(np.dot(move, n))
        along = np.asarray(move, float) - out * n
        return A @ np.linalg.lstsq(D, along, rcond=None)[0], out


# ------------------------------------------------------------------ drawing

def _here(f):
    """A method of GL with its own context current: there are two views when the design window is open beside the Outfit page."""
    def with_context(self, *a, **kw):
        with self.ctx:
            return f(self, *a, **kw)
    return with_context


class GL:
    """The graphics card, off screen. Raises when there is no OpenGL 3.3."""
    name = "OpenGL"
    VERT = """#version 330
in vec3 p; in vec3 n; in vec3 c; in vec2 f; in float k; uniform mat4 M; uniform float lift;
out vec3 N, C, W; out vec2 F; flat out float K;
void main(){N=n;C=c;F=f;K=k;W=p;gl_Position=M*vec4(p+n*lift,1.);}"""
    FRAG = """#version 330
in vec3 N, C, W; in vec2 F; flat in float K; uniform vec3 eye; uniform bool grid, cloth; uniform float hot; out vec4 o;
void main(){vec3 n=normalize(N),e=normalize(eye-W);bool back=dot(n,e)<0.;if(back)n=-n;vec3 c=C;
if(cloth&&back)c*=.72;if(cloth&&hot>=0.&&abs(K-hot)<.5)c=mix(c,vec3(1.),.22);
if(cloth&&grid){vec2 g=abs(fract(F/50.-.5)-.5)*50.,w=max(fwidth(F),vec2(.01));float l=1.-min(smoothstep(.6,.6+1.5*w.x,g.x),smoothstep(.6,.6+1.5*w.y,g.y));c=mix(c,c*.62,l*.7);}
float d=max(dot(n,normalize(e+vec3(.35,.75,.2))),0.),b=max(dot(n,normalize(vec3(-.7,.2,.3)+.4*e)),0.),r=pow(1.-max(dot(n,e),0.),3.);
o=vec4(c*(.40+.62*d+.20*b)+.05*r,1.);}"""
    PICK = """#version 330
in vec3 N, C, W; in vec2 F; flat in float K; uniform vec3 eye; uniform vec3 look; out vec4 o;
void main(){o=vec4(K+1.,F,dot(eye-W,look));}"""

    def __init__(self):
        import moderngl
        self.gl = moderngl
        self.ctx = moderngl.create_context(standalone=True, require=330)
        with self.ctx:
            self._programs()

    def _programs(self):
        self.prog = self.ctx.program(vertex_shader=self.VERT, fragment_shader=self.FRAG)
        self.pick_prog = self.ctx.program(vertex_shader=self.VERT, fragment_shader=self.PICK)
        self.parts, self.size, self.stale = {}, None, True

    def close(self):
        self.ctx.release()

    @_here
    def set(self, name, pos=None, nor=None, rgb=None, idx=None, flat=None, piece=None, lines=False):
        """One thing to draw: points, outward directions, colours, and triangles (or line ends)."""
        old = self.parts.get(name)
        if pos is None or not len(idx):
            if old:
                for x in old[:4]:
                    x.release()
                del self.parts[name]
            self.stale = True
            return
        n = len(pos)
        a = np.zeros((n, 12), "f4")
        a[:, :3], a[:, 3:6], a[:, 6:9] = pos, nor, rgb
        a[:, 9:11] = 0.0 if flat is None else flat
        a[:, 11] = -1.0 if piece is None else piece
        idx = np.asarray(idx, "i4")
        self.stale = True
        if old and old[4] == n and old[5] == idx.size and old[6] == lines:
            old[2].write(a.tobytes())
            old[3].write(idx.tobytes())
            return
        if old:
            for x in old[:4]:
                x.release()
        vb, ib = self.ctx.buffer(a.tobytes(), dynamic=True), self.ctx.buffer(idx.tobytes())
        names, fmt = ("p", "n", "c", "f", "k"), ("3f", "3f", "3f", "2f", "1f")

        def vao(prog):
            use = [k in prog for k in names]
            pad = {"3f": "3x4", "2f": "2x4", "1f": "1x4"}
            return self.ctx.vertex_array(prog, [(vb, " ".join(f if u else pad[f] for f, u in zip(fmt, use)),
                                                 *[k for k, u in zip(names, use) if u])], ib)
        self.parts[name] = (vao(self.prog), vao(self.pick_prog), vb, ib, n, idx.size, lines)

    def _frames(self, w, h):
        if self.size == (w, h):
            return
        if self.size:
            for x in (self.ms, self.out, self.pk):
                x.release()
        c = self.ctx
        many = min(4, c.max_samples)
        self.ms = c.framebuffer([c.renderbuffer((w, h), 3, samples=many)], c.depth_renderbuffer((w, h), samples=many))
        self.out = c.framebuffer([c.renderbuffer((w, h), 3)])
        self.pk = c.framebuffer([c.texture((w, h), 4, dtype="f4")], c.depth_renderbuffer((w, h)))
        self.size, self.stale = (w, h), True

    @staticmethod
    def _uni(prog, **kw):
        for k, v in kw.items():
            if k in prog:
                if k == "M":
                    prog[k].write(v)
                else:
                    prog[k].value = v

    @_here
    def draw(self, cam, w, h, back, hide=(), grid=True, hot=None, fast=False):
        """The picture: (width, height, RGB rows from the bottom up)."""
        from PIL import Image
        self._frames(w, h)
        self.cam = (cam.matrix(w, h).T.astype("f4").tobytes(), tuple(cam.eye()), tuple(cam.axes()[2]))
        c = self.ctx
        self.ms.use()
        c.enable(self.gl.DEPTH_TEST)
        c.clear(*back)
        M, eye, _ = self.cam
        for name, part in self.parts.items():
            if name in hide:
                continue
            lines = part[6]
            self._uni(self.prog, M=M, eye=eye, grid=grid, cloth=name == "cloth", hot=-1.0 if hot is None else float(hot),
                      lift=1.5 if lines else 0.0)
            part[0].render(self.gl.LINES if lines else self.gl.TRIANGLES)
        c.copy_framebuffer(self.out, self.ms)
        self.stale, self.hidden = True, hide
        return Image.frombuffer("RGB", (w, h), self.out.read(components=3, alignment=1), "raw", "RGB", 0, -1)

    def _pickable(self):
        if self.stale:
            self.pk.use()
            self.ctx.enable(self.gl.DEPTH_TEST)
            self.ctx.clear(0.0, 0.0, 0.0, 1e9)
            M, eye, look = self.cam
            self._uni(self.pick_prog, M=M, eye=eye, look=look, lift=0.0)
            for name in ("body", "cloth"):
                if name in self.parts and name not in self.hidden:
                    self.parts[name][1].render()
            self.stale = False

    @_here
    def under(self, x, y, r=0):
        """(piece, flat x, flat y, depth) for the pixels within r of (x, y): an array (2r+1, 2r+1, 4)."""
        w, h = self.size
        self._pickable()
        out = np.zeros((2 * r + 1, 2 * r + 1, 4), np.float32)
        out[..., 3] = 1e9
        x0, y0 = max(0, x - r), max(0, y - r)
        x1, y1 = min(w, x + r + 1), min(h, y + r + 1)
        if x1 > x0 and y1 > y0:
            a = np.frombuffer(self.pk.read(viewport=(x0, h - y1, x1 - x0, y1 - y0), components=4, dtype="f4"), "f4")
            out[y0 - y + r:y1 - y + r, x0 - x + r:x1 - x + r] = a.reshape(y1 - y0, x1 - x0, 4)[::-1]
        return out


class Soft:
    """The same picture with numpy alone: every triangle's pixels, the nearest kept."""
    name = "no graphics card"

    def __init__(self):
        self.parts, self.scale, self.ids = {}, 1, None

    def close(self):
        pass

    def set(self, name, pos=None, nor=None, rgb=None, idx=None, flat=None, piece=None, lines=False):
        if pos is None or not len(idx):
            self.parts.pop(name, None)
            return
        n = len(pos)
        self.parts[name] = dict(pos=np.asarray(pos, float), nor=np.asarray(nor, float), rgb=np.broadcast_to(np.asarray(rgb, float), (n, 3)),
                                idx=np.asarray(idx), flat=np.zeros((n, 2)) if flat is None else np.asarray(flat, float),
                                piece=np.full(n, -1.0) if piece is None else np.asarray(piece, float), lines=lines)

    def draw(self, cam, w, h, back, hide=(), grid=True, hot=None, fast=False):
        from PIL import Image
        self.scale = s = 2 if fast else 1
        W, H = max(1, w // s), max(1, h // s)
        use = [(n, p) for n, p in self.parts.items() if n not in hide and not p["lines"]]
        off = np.cumsum([0] + [len(p["pos"]) for _, p in use])
        cat = lambda k: np.concatenate([p[k] for _, p in use]) if use else np.zeros((0, 3))
        img = np.tile(np.asarray(back, float), (W * H, 1))
        ids = np.zeros((W * H, 4), np.float32)
        ids[:, 3] = 1e9
        if use:
            X, N, C, F, K = cat("pos"), cat("nor"), cat("rgb"), cat("flat"), cat("piece")
            T = np.concatenate([p["idx"] + o for (_, p), o in zip(use, off)])
            kind = np.concatenate([np.full(len(p["idx"]), n == "cloth") for n, p in use])
            solid = np.concatenate([np.full(len(p["idx"]), n in ("cloth", "body")) for n, p in use])
            xy, z = cam.project(X, W, H)
            pix, dep, who, bc = self._fill(xy, z, T, W, H)
            o = np.lexsort((dep, pix))
            pix, dep, who, bc = pix[o], dep[o], who[o], bc[o]
            first = np.r_[True, pix[1:] != pix[:-1]] if len(pix) else np.zeros(0, bool)
            p1, t1, b1 = pix[first], who[first], bc[first]
            v = T[t1]
            mix = lambda A: (A[v] * b1[..., None]).sum(1)
            n = mix(N)
            n /= np.maximum(np.linalg.norm(n, axis=1), 1e-9)[:, None]
            e = cam.eye() - mix(X)
            e /= np.linalg.norm(e, axis=1)[:, None]
            c = mix(C)
            behind = (n * e).sum(1) < 0
            n[behind] = -n[behind]
            cl = kind[t1]
            c[cl & behind] *= 0.72
            if hot is not None:
                m = cl & (K[v[:, 0]] == hot)
                c[m] = c[m] * 0.78 + 0.22
            if grid:
                f = mix(F)
                g = np.abs((f / 50 - 0.5) % 1 - 0.5) * 50
                near = 1 - np.clip((g.min(1) - 0.6) / max(1.5 * cam.dist / (cam.F * H / 2), 0.5), 0, 1)
                c = np.where(cl[:, None], c * (1 - 0.27 * near[:, None]), c)
            unit = lambda q: q / np.linalg.norm(q, axis=-1, keepdims=True)
            d = np.maximum((n * unit(e + [0.35, 0.75, 0.2])).sum(1), 0)
            b = np.maximum((n * unit(np.array([-0.7, 0.2, 0.3]) + 0.4 * e)).sum(1), 0)
            r = (1 - np.maximum((n * e).sum(1), 0)) ** 3
            img[p1] = c * (0.40 + 0.62 * d + 0.20 * b)[:, None] + 0.05 * r[:, None]
            m = solid[who]                                    # what is painted on the cloth is not picked
            pix, dep, who, bc = pix[m], dep[m], who[m], bc[m]
            first = np.r_[True, pix[1:] != pix[:-1]] if len(pix) else np.zeros(0, bool)
            v, b1 = T[who[first]], bc[first]
            ids[pix[first]] = np.c_[K[v[:, 0]] + 1, (F[v] * b1[..., None]).sum(1), dep[first]]
        self.ids = ids.reshape(H, W, 4)
        for n, p in self.parts.items():
            if p["lines"] and n not in hide:
                self._lines(img, p, cam, W, H)
        im = Image.fromarray((np.clip(img, 0, 1).reshape(H, W, 3) * 255).astype(np.uint8))
        return im if s == 1 else im.resize((w, h))

    def _lines(self, img, p, cam, W, H):
        X = p["pos"] + p["nor"] * 1.5
        xy, z = cam.project(X, W, H)
        a, b = p["idx"][:, 0], p["idx"][:, 1]
        for f in np.linspace(0, 1, 7):
            q, d = xy[a] * (1 - f) + xy[b] * f, z[a] * (1 - f) + z[b] * f
            i, j = q[:, 0].astype(int), q[:, 1].astype(int)
            ok = (i >= 0) & (j >= 0) & (i < W) & (j < H)
            ok[ok] = d[ok] < self.ids[j[ok], i[ok], 3] + 3.0
            img[j[ok] * W + i[ok]] = p["rgb"][a[ok]]

    @staticmethod
    def _fill(xy, z, T, W, H):
        tx, ty, tz = xy[T, 0], xy[T, 1], z[T]
        ar = (tx[:, 1] - tx[:, 0]) * (ty[:, 2] - ty[:, 0]) - (ty[:, 1] - ty[:, 0]) * (tx[:, 2] - tx[:, 0])
        x0, y0 = np.floor(tx.min(1)).astype(int), np.floor(ty.min(1)).astype(int)
        big = np.maximum(np.ceil(tx.max(1)).astype(int) - x0, np.ceil(ty.max(1)).astype(int) - y0) + 1
        seen = (np.abs(ar) > 1e-9) & (tx.max(1) > 0) & (tx.min(1) < W) & (ty.max(1) > 0) & (ty.min(1) < H)
        out = [[], [], [], []]
        lo = 0
        for size in (3, 6, 12, 24, 48, 96, 192, 384):
            t = np.where(seen & (big > lo) & (big <= size))[0]
            lo = size
            for part in np.array_split(t, max(1, len(t) * size * size // 4_000_000)):
                if not len(part):
                    continue
                g = np.arange(size)
                gx, gy = (q.ravel() for q in np.meshgrid(g, g))
                px, py = x0[part][:, None] + gx, y0[part][:, None] + gy
                cx, cy, A = px + 0.5, py + 0.5, ar[part][:, None]
                a = ((tx[part, 1:2] - cx) * (ty[part, 2:3] - cy) - (ty[part, 1:2] - cy) * (tx[part, 2:3] - cx)) / A
                b = ((tx[part, 2:3] - cx) * (ty[part, 0:1] - cy) - (ty[part, 2:3] - cy) * (tx[part, 0:1] - cx)) / A
                c = 1 - a - b
                ok = (a >= -1e-6) & (b >= -1e-6) & (c >= -1e-6) & (px >= 0) & (py >= 0) & (px < W) & (py < H)
                out[0].append((py * W + px)[ok])
                out[1].append((a * tz[part, 0:1] + b * tz[part, 1:2] + c * tz[part, 2:3])[ok])
                out[2].append(np.broadcast_to(part[:, None], ok.shape)[ok])
                out[3].append(np.stack([a[ok], b[ok], c[ok]], 1))
        if not out[0]:
            return np.zeros(0, int), np.zeros(0), np.zeros(0, int), np.zeros((0, 3))
        return tuple(np.concatenate(q) for q in out)

    def under(self, x, y, r=0):
        s, (H, W, _) = self.scale, self.ids.shape
        j, i = np.meshgrid(np.arange(y - r, y + r + 1) // s, np.arange(x - r, x + r + 1) // s, indexing="ij")
        ok = (i >= 0) & (j >= 0) & (i < W) & (j < H)
        out = np.zeros(i.shape + (4,), np.float32)
        out[..., 3] = 1e9
        out[ok] = self.ids[j[ok], i[ok]]
        return out


def renderer(which=None):
    """The graphics card when there is one, else numpy. which (or SPM_3D): "gl" or "soft"."""
    which = which or os.environ.get("SPM_3D")
    if which != "soft":
        try:
            return GL()
        except Exception:                                     # noqa: BLE001 - no driver, no module: either way
            if which == "gl":
                raise
    return Soft()


# ------------------------------------------------------------------ what is painted on the cloth

def ribbon(P, N, wide, lift=1.4, closed=False):
    """A band wide mm across along points P on the cloth: (points, directions, triangles)."""
    P, N = np.asarray(P, float), np.asarray(N, float)
    if closed:
        P, N = np.vstack([P, P[:1]]), np.vstack([N, N[:1]])
    if len(P) < 2:
        return np.zeros((0, 3)), np.zeros((0, 3)), np.zeros((0, 3), int)
    t = np.gradient(P, axis=0)
    s = np.cross(N, t)
    s /= np.maximum(np.linalg.norm(s, axis=1), 1e-9)[:, None]
    V = np.vstack([P + s * wide / 2 + N * lift, P - s * wide / 2 + N * lift])
    n = len(P)
    i = np.arange(n - 1)
    return V, np.vstack([N, N]), np.vstack([np.c_[i, i + 1, i + n], np.c_[i + 1, i + n + 1, i + n]])


def dense(pts, step=8.0, closed=False):
    """A polyline with a point at least every step mm."""
    q = np.asarray(pts, float)
    if closed:
        q = np.vstack([q, q[:1]])
    out = [q[:1]]
    for a, b in zip(q, q[1:]):
        n = max(1, int(math.ceil(math.hypot(*(b - a)) / step)))
        out.append(a + (b - a) * (np.arange(1, n + 1) / n)[:, None])
    r = np.vstack(out)
    return r[:-1] if closed else r


def filled(poly, step=11.0):
    """A flat polygon as (points, triangles), fine enough to bend with the cloth."""
    from matplotlib.path import Path
    from matplotlib.tri import Triangulation
    B = dense(poly, step, closed=True)
    keep = np.r_[True, np.hypot(*(B[1:] - B[:-1]).T) > 0.5]
    B = B[keep]
    path = Path(np.vstack([B, B[:1]]))
    lo, hi = B.min(0), B.max(0)
    x, y = np.meshgrid(np.arange(lo[0] + step / 2, hi[0], step), np.arange(lo[1] + step / 2, hi[1], step))
    Q = np.c_[x.ravel(), y.ravel()]
    if len(Q):
        d = np.sqrt(((Q[:, None] - B) ** 2).sum(2)).min(1)
        Q = Q[path.contains_points(Q) & (d > 0.45 * step)]
    V = np.vstack([B, Q])
    T = Triangulation(V[:, 0], V[:, 1]).triangles
    return V, T[path.contains_points(V[T].mean(1))]


# ------------------------------------------------------------------ the widget

class Pane:
    """The view in a window. C: the window's colours (bg, card, text, sub, accent, ...); S: pixels for
    a design pixel. The window may set on_press(hit, event) (True: it takes the drag), on_drag,
    on_release, on_hover(hit, event), on_double and on_wheel(up, event) (True: it was meant for what is held);
    hit is at()'s answer."""

    def __init__(self, parent, C, S=int, font="Segoe UI", dark=False, which=None, plain=False):
        """plain: the whole body in view and only the buttons that turn it (the Outfit page); palette then names the colours."""
        import tkinter as tk
        self.plain, self.palette = plain, {}
        self.tk, self.C, self.S, self.font, self.dark = tk, C, S, font, dark
        self.frame = tk.Frame(parent, bg=C["card"])
        self.bar = tk.Frame(self.frame, bg=C["card"])
        self.bar.pack(side="bottom", fill="x")
        self.cv = tk.Canvas(self.frame, bg=C["board"], highlightthickness=0, takefocus=1)
        self.cv.pack(side="top", fill="both", expand=True)
        self.back = tuple(int(C["board"][k:k + 2], 16) / 255 for k in (1, 3, 5))
        self.r = renderer(which)
        self.cam, self.cloth, self.order, self.tall = Camera(), None, {}, 700.0
        self.mode, self.grid, self.hot, self.arms, self.body = "fabric", False, None, True, None
        self.left_out = None                                  # words for what is not shown, else the cloth's own
        self.trust = ""                                       # and for how far it was compared with a sewn one (sewn.checked)
        self.handles, self.words = [], ("", False)
        self.on_press = self.on_drag = self.on_release = self.on_hover = self.on_double = self.on_wheel = None
        self.photo, self.item, self._due, self._calm, self._grip = None, self.cv.create_image(0, 0, anchor="nw"), None, None, None
        self.chips = {}
        for k in VIEWS:
            self._chip("view", k, lambda k=k: self.look(k))
        if not plain:
            self._gap()
            for k, v in MODES.items():
                self._chip("mode", k, lambda v=v: self.set_mode(v))
            self._gap()
            self._chip("arms", "Arms", lambda: self.set_arms(not self.arms))
            self._chip("grid", "Grid", lambda: self.set_grid(not self.grid))
        self._mark()
        cv = self.cv
        cv.bind("<Configure>", lambda e: (self._frame_garment(only_new=True), self.touch()))
        cv.bind("<ButtonPress-1>", self._press)
        cv.bind("<B1-Motion>", self._drag)
        cv.bind("<ButtonRelease-1>", self._release)
        cv.bind("<Double-Button-1>", lambda e: self.on_double and self.on_double(self.at(e.x, e.y), e))
        for b in (2, 3):
            cv.bind("<ButtonPress-%d>" % b, lambda e: setattr(self, "_grip", ("pan", e.x, e.y)))
            cv.bind("<B%d-Motion>" % b, self._drag)
            cv.bind("<ButtonRelease-%d>" % b, self._release)
        cv.bind("<Motion>", lambda e: self.on_hover and self._grip is None and self.on_hover(self.at(e.x, e.y), e))
        cv.bind("<Leave>", lambda e: self.on_hover and self._grip is None and self.on_hover(None, e))
        for w in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            cv.bind(w, self._wheel)

    # ---- the strip of buttons under the view
    def _chip(self, group, text, do):
        w = self.tk.Label(self.bar, text=text, bg=self.C["card"], fg=self.C["text"], font=(self.font, 9), padx=self.S(7), pady=self.S(3),
                          cursor="hand2", takefocus=1, highlightthickness=1, highlightbackground=self.C["card"], highlightcolor=self.C["accent"])
        w.pack(side="left", padx=self.S(1), pady=self.S(4))
        for ev in ("<Button-1>", "<Return>", "<space>"):
            w.bind(ev, lambda e: do())
        self.chips[(group, text)] = w

    def add_poses(self, names, choose):
        """A button that lists the poses: names {key: words}, choose(key)."""
        self._gap()
        self._chip("pose", "Pose", lambda: None)
        chip, var = self.chips["pose", "Pose"], self.tk.StringVar(master=self.frame, value="stand")
        menu = self.pose_menu = self.tk.Menu(chip, tearoff=False, font=(self.font, 9))

        def picked():
            chip.configure(text="Pose" if var.get() == "stand" else names[var.get()])
            choose(var.get())
        for k, words in names.items():
            menu.add_radiobutton(label=words, value=k, variable=var, command=picked)
        for ev in ("<Button-1>", "<Return>", "<space>"):
            chip.bind(ev, lambda e: menu.tk_popup(chip.winfo_rootx(), chip.winfo_rooty() - menu.winfo_reqheight()))

    def _gap(self):
        self.tk.Frame(self.bar, bg=self.C["border"], width=1).pack(side="left", fill="y", padx=self.S(6), pady=self.S(6))

    def _mark(self):
        for (group, text), w in self.chips.items():
            on = (group == "mode" and MODES[text] == self.mode) or (group == "grid" and self.grid) or (group == "arms" and self.arms)
            w.configure(bg=self.C["accent"] if on else self.C["card"], fg=self.C["on_accent"] if on else self.C["text"])

    def look(self, name):
        self.cam.yaw, self.cam.pitch = VIEWS[name]
        self.cam.pan = [0.0, 0.0]
        self._frame_garment()
        self.touch()

    def set_mode(self, mode):
        self.mode = mode
        self._mark()
        self._dress()

    def set_grid(self, on):
        self.grid = bool(on)
        self._mark()
        self.touch()

    def set_arms(self, on):
        """The arms, and the sleeves on them: left off, the side seams can be seen and pulled."""
        self.arms = bool(on)
        self._mark()
        self._limbs()
        self._dress()

    def sleeves(self):
        """The panels that are on the arms."""
        return [k for k, p in enumerate(self.cloth.panels) if any(w in p["name"] for w in ("SLEEVE", "CUFF"))] if self.cloth else []

    # ---- what is shown
    def set_body(self, s):
        first, self.body = self.body is None, s
        self._limbs()
        if self.plain and first:
            self._frame_garment()
        self.touch()

    def _limbs(self):
        s = self.body
        if s is not None:
            pos, tri, nor = (s["pos"], s["tri"], s["nor"]) if self.arms or "bare" not in s else s["bare"]
            self.r.set("body", pos, nor, np.broadcast_to(SKIN_RGB, pos.shape), tri)

    def show(self, s):
        """A message of live.py's worker: a scene, or where its cloth is now."""
        if s["what"] == "scene":
            new = self.cloth is None or self.cloth.key != s["key"]
            self.cloth = Cloth(s)
            if new and not self.plain:
                self.arms = bool(self.sleeves())              # a garment without sleeves is seen on a form without arms
                self._mark()
                self._limbs()
                self._frame_garment()
        elif self.cloth is not None and len(s["pos"]) == len(self.cloth.pos):
            self.cloth.move(s)
        else:
            return
        if s.get("state") == "settled" and not self.plain:
            self._keep_in_view()
        self._dress()

    def clear(self):
        self.cloth = None
        for k in ("cloth", "seams", "paint"):
            self.r.set(k)
        self.handles = []
        self.touch()

    def colour_of(self, name):
        if name in self.palette:
            return self.palette[name]
        i = self.order.get(name)
        if i is None:
            i = self.order[name] = len(self.order)
        return PALETTE[i % len(PALETTE)]

    def _dress(self):
        c = self.cloth
        if c is None:
            return self.touch()
        if self.mode == "inside":
            rgb = np.broadcast_to(np.array(PALE), c.pos.shape)
        elif self.mode == "fabric" or (self.mode == "gap" and c.gap is None):
            rgb = np.array([self.colour_of(p["name"]) for p in c.panels])[c.piece]
        elif self.mode == "gap":
            rgb = ramp(np.clip(c.gap / 60.0, 0, 1), ROOM)
        else:
            rgb = ramp(np.clip(c.stretch / ((0.20 if c.knit else 0.03) if not c.bent else PULLS * (2.5 if c.knit else 1.0)), 0, 1), TIGHT)
        if self.mode in ("gap", "stretch") and c.state != "settled":      # its numbers are still changing
            rgb = 0.45 * rgb + 0.55 * 0.72
        tri, seams = c.tri, c.seams
        if not self.arms and self.sleeves():
            off = np.isin(c.piece, self.sleeves())
            tri, seams = tri[~off[tri[:, 0]]], seams[~off[seams].any(1)]
        self.r.set("cloth", c.pos, c.nor, rgb, tri, c.flat, c.piece)
        self.r.set("seams", c.pos, c.nor, np.broadcast_to((0.10, 0.10, 0.13), c.pos.shape), seams, lines=True)
        self.touch()

    def paint(self, items):
        """Paint on the cloth. items: [(points, directions, triangles, colour)] (ribbon(), filled())."""
        items = [i for i in items if len(i[2])]
        if not items:
            self.r.set("paint")
        else:
            off = np.cumsum([0] + [len(i[0]) for i in items])
            self.r.set("paint", np.vstack([i[0] for i in items]), np.vstack([i[1] for i in items]),
                       np.vstack([np.broadcast_to(i[3], (len(i[0]), 3)) for i in items]), np.vstack([i[2] + o for i, o in zip(items, off)]))
        self.touch()

    def _frame_garment(self, only_new=False):
        """The camera so the garment fills the view."""
        c = self.cloth
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        what = "body" if self.plain and self.body is not None else c.key if c is not None else None
        if what is None or w < 20 or h < 20 or (only_new and getattr(self, "_framed", None) == what and not self.plain):
            return
        P = self.body["pos"] if self.plain else c.pos
        lo, hi = P.min(0), P.max(0)
        self.cam.mid, self.cam.pan = float(lo[1] + hi[1]) / 2, [0.0, 0.0]
        wide = 1.8 * float(np.abs(P[:, [0, 2]]).max())           # (the last of the sleeves may leave the view)
        self.cam.dist = float(np.clip(1.12 * self.cam.F / 2 * max(hi[1] - lo[1] + 60, (wide + 60) * h / w), 700, 7000))
        self._framed = what
        self._view = (self.cam.mid, self.cam.dist, tuple(self.cam.pan))

    def _keep_in_view(self):
        """A garment that grew out of the view (a longer hem) is framed anew, unless the view was moved or zoomed by hand."""
        if getattr(self, "_view", None) != (self.cam.mid, self.cam.dist, tuple(self.cam.pan)):
            return
        old = self.cam.mid, self.cam.dist, list(self.cam.pan)
        self._frame_garment()
        if self.cam.dist < 1.04 * old[1]:
            self.cam.mid, self.cam.dist, self.cam.pan = old
            self._view = (old[0], old[1], tuple(old[2]))

    # ---- drawing
    def touch(self, fast=False):
        """Draw soon; many calls make one picture."""
        self._fast = fast
        if self._due is None and self.cv.winfo_exists():
            self._due = self.cv.after_idle(self.draw)

    def draw(self):
        self._due = None
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        if w < 8 or h < 8:
            return
        from PIL import ImageTk
        fast = getattr(self, "_fast", False) and self.r.name != "OpenGL"
        im = self.r.draw(self.cam, w, h, self.back, grid=self.grid, hot=self.hot, fast=fast)
        if self.photo is None or (self.photo.width(), self.photo.height()) != (w, h):
            self.photo = ImageTk.PhotoImage(im, master=self.cv)
            self.cv.itemconfigure(self.item, image=self.photo)
        else:
            self.photo.paste(im)
        if fast:                                              # the full picture once the mouse rests
            if self._calm:
                self.cv.after_cancel(self._calm)
            self._calm = self.cv.after(220, self._calmed)
        self._over()

    def _calmed(self):
        self._calm = None
        self.touch()

    def say(self, words, warn=False):
        """A line at the top of the view."""
        if (words, warn) != self.words:
            self.words = (words, warn)
            self._over()

    def _over(self):
        """What is drawn over the picture: words, the colours' key, the handles."""
        cv, C, S = self.cv, self.C, self.S
        cv.delete("over")
        w, h = cv.winfo_width(), cv.winfo_height()

        def words(x, y, **kw):                                # on a slip of the background, so it reads over the body too
            t = cv.create_text(x, y, tags="over", **kw)
            b = cv.bbox(t)
            cv.tag_lower(cv.create_rectangle(b[0] - S(4), b[1] - S(2), b[2] + S(4), b[3] + S(2), fill=C["board"], width=0, tags="over"), t)
            return b
        if self.words[0]:
            words(S(12), S(10), anchor="nw", text=self.words[0], width=max(80, w - S(24)), fill=C["warn"] if self.words[1] else C["sub"], font=(self.font, 10))
        c = self.cloth
        y = h - S(10)
        left = [] if c is None else c.left_out if self.left_out is None else self.left_out
        if c is not None and self.trust:
            y = words(S(12), y, anchor="sw", text=self.trust, width=max(80, w - S(24)), fill=C["sub"], font=(self.font, 9))[1] - S(4)
        if left:
            y = words(S(12), y, anchor="sw", text="Not shown: " + ", ".join(left) + ".", width=max(80, w - S(24)), fill=C["sub"], font=(self.font, 9))[1] - S(6)
        if c is not None and self.mode in ("gap", "stretch"):
            stops, ends = (ROOM, ("touching", "60 mm of room")) if self.mode == "gap" else (
                TIGHT, ("relaxed", "pulls hard" if c.bent else "20% stretched" if c.knit else "3% stretched"))
            n, bw = 24, S(170)
            col = ramp(np.linspace(0, 1, n), stops)
            cv.create_rectangle(S(8), y - S(32), S(16) + bw, y + S(2), fill=C["board"], width=0, tags="over")
            for k in range(n):
                cv.create_rectangle(S(12) + bw * k / n, y - S(28), S(12) + bw * (k + 1) / n + 1, y - S(18), width=0,
                                    fill="#%02x%02x%02x" % tuple(int(255 * v) for v in col[k]), tags="over")
            cv.create_text(S(12), y, anchor="sw", text=ends[0], fill=C["sub"], font=(self.font, 8), tags="over")
            cv.create_text(S(12) + bw, y, anchor="se", text=ends[1], fill=C["sub"], font=(self.font, 8), tags="over")
        told, late = [], []
        for m in self.handles:
            xy, z = self.cam.project(m["at"], w, h)
            x_, y_ = xy[0]
            if not (0 <= x_ < w and 0 <= y_ < h) or not self.seen(x_, y_, z[0], KNOB_OFF if m["kind"] == "knob" else 14.0):
                continue
            r = S(7) if m.get("chosen") else S(5)
            fill = C["accent"] if m["kind"] != "linked" else C["piece"]
            if m["kind"] == "text":                           # words under what they are about
                if m["text"] not in told:
                    told.append(m["text"])
                    late.append((x_, y_ + S(10), m["text"], "n"))
            elif m["kind"] in ("grip", "knob"):               # what a size or a turn is pulled by
                if m.get("stem") is not None:
                    a = self.cam.project(m["stem"], w, h)[0][0]
                    cv.create_line(a[0], a[1], x_, y_, fill=C["accent"], width=2, tags="over")
                make = cv.create_oval if m["kind"] == "knob" else cv.create_rectangle
                make(x_ - S(6), y_ - S(6), x_ + S(6), y_ + S(6), fill=C["piece"], outline=C["accent"], width=2, tags="over")
            elif m["kind"] == "linked":
                cv.create_polygon(x_, y_ - S(6), x_ + S(6), y_, x_, y_ + S(6), x_ - S(6), y_, fill=fill, outline=C["accent"], width=2, tags="over")
            else:
                make = cv.create_rectangle if m["kind"] == "mark" else cv.create_oval
                make(x_ - r, y_ - r, x_ + r, y_ + r, fill=fill, outline=C["piece"], width=2, tags="over")
            if m.get("text") and m["text"] not in told:       # (once, not at both sides of the body)
                told.append(m["text"])
                late.append((x_ + S(12), y_ - S(12), m["text"], "sw"))
        for x_, y_, t, a in late:                             # (over the handles, and never past the edge)
            b = words(x_, y_, anchor=a, text=t, fill=C["accent"], font=(self.font, 10, "bold"))
            off = min(0, w - S(6) - b[2]) or max(0, S(6) - b[0])
            for i in cv.find_all()[-2:] if off else ():
                cv.move(i, off, 0)

    def seen(self, x, y, z, slack=14.0):
        """True when nothing nearer than depth z (mm) hides pixel x, y."""
        return z <= float(self.r.under(int(x), int(y))[0, 0, 3]) + slack

    # ---- the mouse
    def at(self, x, y):
        """What is under pixel x, y: {"panel", "flat", "depth", "mm" (a pixel's size there)} or None."""
        if self.cloth is None or self.photo is None:
            return None
        v = self.r.under(int(x), int(y))[0, 0]
        if v[0] < 0.5:
            return None
        return dict(panel=int(round(float(v[0]))) - 1, flat=np.array([float(v[1]), float(v[2])]), depth=float(v[3]), mm=self.mm(float(v[3])))

    def mm(self, depth):
        return depth / (self.cam.F * max(1, self.cv.winfo_height()) / 2)

    def _press(self, e):
        self.cv.focus_set()
        taken = bool(self.on_press and self.on_press(self.at(e.x, e.y), e))
        self._grip = ("edit" if taken else "turn", e.x, e.y)

    def _drag(self, e):
        if self._grip is None:
            return
        what, x, y = self._grip
        if what == "edit":
            if self.on_drag:
                self.on_drag(e)
            return
        self._grip = (what, e.x, e.y)
        if what == "turn":
            self.cam.yaw -= (e.x - x) * 0.008
            self.cam.pitch = max(-1.4, min(1.4, self.cam.pitch + (e.y - y) * 0.008))
        else:
            k = self.mm(self.cam.dist)
            self.cam.pan[0] -= (e.x - x) * k
            self.cam.pan[1] += (e.y - y) * k
        self.touch(fast=True)

    def _release(self, e):
        what = self._grip and self._grip[0]
        self._grip = None
        if what == "edit" and self.on_release:
            self.on_release(e)

    def _wheel(self, e):
        up = getattr(e, "delta", 0) > 0 or getattr(e, "num", 0) == 4
        if self.on_wheel and self.on_wheel(up, e):
            return
        self.cam.dist = float(np.clip(self.cam.dist * (0.88 if up else 1 / 0.88), 350, 7000))
        self.touch(fast=True)

    def close(self):
        for t in (self._due, self._calm):
            if t:
                self.cv.after_cancel(t)
        self.r.close()


# ------------------------------------------------------------------ selftest

def selftest():
    import drape
    import live
    import wardrobe as W
    from body3d import Form
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    raw, m = W.load_measurements(os.path.join(drape.MODELS, "mens_sample.json"))
    G = W.build_garment("vest", raw, m)
    D = drape.Drape(G, Form(m)).run(sew_time=0.6, hang_time=0.5)
    c = Cloth(live.scene(D, 1, "settled"))
    V, T, N = D.form.mesh()
    rng = np.random.default_rng(1)
    worst = 0.0
    for k, p in enumerate(c.panels):                          # flat -> draft -> flat, and the draft is the drafted piece
        q = c.flat[p["a"]:p["b"]].astype(float)
        d = c.to_draft(k, q)
        back = min((np.abs(h - q).max(1) for j, h in c.from_draft(p["name"], d) if j == k), key=lambda e: e.max()) if not p["whole"] else \
            np.min([np.abs(h - q).max(1) for j, h in c.from_draft(p["name"], d) if j == k], axis=0)
        S = np.array(next(x for x in G.pieces if x.name == p["name"]).seam)
        out = max(0.0, (S.min(0) - d.min(0)).max(), (d.max(0) - S.max(0)).max())
        worst = max(worst, back.max(), out)
    check(worst < 0.02, "a place on the cloth and the same place on the drafted piece: there and back within %.3f mm, both halves" % worst)
    left = c.from_draft("FRONT", [[60.0, 300.0]], worn="left")
    check(len(left) == 1 and c._side_of(*left[0]) > 0 and len(c.from_draft("BACK", [[60.0, 300.0]])) == 2,
          "the wearer's left front is found; a point of the back is on both halves")
    cam = Camera()
    cam.yaw, cam.mid, cam.dist = 0.4, float(c.pos[:, 1].mean()), 1900.0
    w, h = 620, 700
    pics = {}
    for r in ([Soft()] + ([renderer("gl")] if _has_gl() else [])):
        r.set("body", V, N, np.broadcast_to(SKIN_RGB, V.shape), T)
        r.set("cloth", c.pos, c.nor, np.array([PALETTE[p % len(PALETTE)] for p in c.piece]), c.tri, c.flat, c.piece)
        r.set("seams", c.pos, c.nor, np.zeros_like(c.pos), c.seams, lines=True)
        pics[r.name] = np.asarray(r.draw(cam, w, h, (0.98, 0.98, 0.98), grid=False), float)
        off, n = [], 0
        for k, p in enumerate(c.panels):
            q = c.flat[p["a"]:p["b"]][rng.integers(0, p["b"] - p["a"], 60)].astype(float)
            q = q * 0.96 + q.mean(0) * 0.04
            P, D_ = c.on_body(k, q)
            xy, z = cam.project(P, w, h)
            for (x, y), d, a in zip(xy, z, q):
                if 0 <= x < w and 0 <= y < h:
                    u = r.under(int(x), int(y))[0, 0]
                    if u[0] - 1 == k and abs(u[3] - d) < 6:
                        n += 1
                        off.append(float(np.hypot(*(u[1:3] - a))))
        check(n > 60 and np.percentile(off, 95) < 6.0, "%s: the pixel where a place of the flat piece is drawn gives that place back "
              "(%d places, 95%% within %.1f mm; a pixel is %.1f mm)" % (r.name, n, np.percentile(off, 95), cam.dist / (cam.F * h / 2)))
        r.close()
    if _has_gl():                                             # two windows open at once: neither shows, or gives back, what is in the other
        two, got = [GL(), GL()], []
        cam2 = Camera()
        cam2.yaw = cam2.pitch = 0.0
        for r, x, rgb, k in zip(two, (-300.0, 300.0), ((1, 0, 0), (0, 1, 0)), (0, 4)):
            r.set("cloth", np.array([[x - 300, 900, 0], [x + 300, 900, 0], [x, 1500, 0]]), np.tile((0.0, 0.0, 1.0), (3, 1)), np.tile(rgb, (3, 1)), np.array([[0, 1, 2]]),
                  np.array([[0, 0], [1, 0], [0, 1.0]]), np.array([k] * 3))
        for r in two + two[:1]:
            got.append(tuple(np.asarray(r.draw(cam2, 300, 300, (0, 0, 0), grid=False).convert("RGB"), int).sum((0, 1)) > 0))
        ids = [{float(r.under(x, y)[0, 0, 0]) for x in range(0, 300, 10) for y in range(0, 300, 10)} for r in two]
        two[1].close()
        ids.append({float(two[0].under(x, y)[0, 0, 0]) for x in range(0, 300, 10) for y in range(0, 300, 10)})
        two[0].close()
        check(got == [(True, False, False), (False, True, False), (True, False, False)] and ids == [{0.0, 1.0}, {0.0, 5.0}, {0.0, 1.0}],
              "two views at once: each draws and finds its own garment, also after the other is closed")
    if len(pics) == 2:
        a, b = pics.values()
        check(np.abs(a - b).mean() < 6.0, "the two ways of drawing agree (%.1f of 255 apart on average)" % np.abs(a - b).mean())
    # a pull along the cloth is the same length on the flat piece; one away from the body is not along it
    k = next(i for i, p in enumerate(c.panels) if p["name"] == "FRONT" and not p["mirrored"])
    q = np.array([[120.0, 420.0]])
    P, n_ = c.on_body(k, q)
    t = np.cross(n_[0], [0.0, 1.0, 0.0])
    t /= np.linalg.norm(t)
    f, out = c.pull(k, q, 20.0 * t)
    f2, out2 = c.pull(k, q, 20.0 * n_[0])
    check(abs(np.hypot(*f) - 20) < 2.5 and abs(out) < 1 and np.hypot(*f2) < 1 and abs(out2 - 20) < 1,
          "a pull of 20 mm along the cloth moves the flat piece's point %.1f mm; one off the body is %.1f mm off it" % (np.hypot(*f), out2))
    V_, T_ = filled([(0, 0), (120, 0), (120, 140), (0, 140)])
    e1, e2 = V_[T_[:, 1]] - V_[T_[:, 0]], V_[T_[:, 2]] - V_[T_[:, 0]]
    area = np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]).sum() / 2
    check(abs(area - 120 * 140) < 1.0, "a pocket's outline is filled whole (%.0f of %.0f mm2)" % (area, 120 * 140))
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


def _has_gl():
    try:
        GL().close()
        return True
    except Exception:                                         # noqa: BLE001
        print("  (no OpenGL 3.3 here: only the numpy drawing is tested)")
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
