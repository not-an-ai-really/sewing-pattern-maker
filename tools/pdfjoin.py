#!/usr/bin/env python3
"""
pdfjoin.py - a print-at-home PDF pattern (many Letter or A4 pages to tape together) joined into one sheet, to project or
to print in a copy shop (IMPROVEMENTS.md, 60).

Every designer tiles in another way: pages that meet at a printed border, pages that repeat a strip of their neighbour,
pages with a blank margin, rows first or columns first, empty pages left out, a cover before them. propose() works out how
the pages lie, from what is on them:

- page names such as A1, B2 or 3C, when the file has them as text;
- the border, or the edge of what is printed, that is the same on every page: where the pages could meet;
- strips that two pages have in common;
- the lines: at a true join a line that leaves one page goes on on the next. Each line that does counts for a layout, each
  that stops at the join against it, by how likely that is by chance.

It is a proposal. Plan.words() says how sure it is and how many lines meet; the window (join_window.py) shows the sheet, and
the pages, the columns, the order and the step can be corrected.

    P = propose("pattern.pdf")                       a Plan, or JoinError with the reason
    P = P.changed(cols=5, pages="3-32")              corrected by hand
    write_pdf(P, "joined.pdf")                       one page, lines and layers as they were (nothing is redrawn)
    items(P, show=["Size 12"])                       for keystone.LiveModel

    python tools\\pdfjoin.py pattern.pdf [--out joined.pdf] [--pages 3-32] [--cols 5] [--by columns] [--step 190x254]
    python tools\\pdfjoin.py --selftest

Sizes are mm from the top left of a page. A page is never scaled.
"""
import argparse
import math
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import lengths  # noqa: E402
import pdfpattern  # noqa: E402

MM = pdfpattern.MM_PER_PT
RES = 4.0                   # px per mm the pages are looked at
INK = 70                    # of 255: darker than this is a line
MAX_PAGES = 400
MAX_SHEET = 5080.0          # mm: a PDF page is 200 in at most without a unit of its own
MAX_PIXELS = 120e6          # of a joined sheet on the projector
HIT, STOP = 0.93, 0.07      # how often a line that reaches a true join goes on, and how often it does not
LABEL = re.compile(r"^(?:([A-Za-z]{1,2})[ \-]?(\d{1,2})|(\d{1,2})[ \-]?([A-Za-z]{1,2}))$")


class JoinError(ValueError):
    """These pages cannot be joined; the reason is in words."""


# ------------------------------------------------------------------ the pages, looked at

class Look:
    """The pages of a PDF of one size, as pictures: ink[page] is uint8 (0 white, 255 black), h x w px at RES."""

    def __init__(self, path, show=None):
        import pypdfium2 as pdfium
        self.path = path
        try:
            self.src = pdfpattern.with_layers(path, show) if show is not None and pdfpattern.layers(path) else path
            pdf = pdfium.PdfDocument(self.src)
        except Exception as ex:                                      # noqa: BLE001 - a damaged or locked file
            raise JoinError("this PDF cannot be read (%s)" % ex)
        try:
            if len(pdf) > MAX_PAGES:
                raise JoinError("this PDF has %d pages; %d can be joined" % (len(pdf), MAX_PAGES))
            if any(abs(u - 1) > 1e-6 for u in pdfpattern._units(self.src)):
                raise JoinError("its pages count in a unit of their own, as very large sheets do; pages to tape together do not")
            self.sizes = [tuple(v * MM for v in pdf[i].get_size()) for i in range(len(pdf))]
            groups = {}
            for i, (w, h) in enumerate(self.sizes):
                groups.setdefault((round(w), round(h)), []).append(i)
            self.pages = max(groups.values(), key=len)               # the pattern pages: the size that most pages have
            self.w, self.h = self.sizes[self.pages[0]]
            if len(self.pages) < 2:
                raise JoinError("there are no pages of the same size to join in this PDF")
            if self.w * self.h > 500 * 700:
                raise JoinError("its pages are %.0f x %.0f mm: that is a copy shop or projector file already, not one to tape together" % (self.w, self.h))
            self.ink, self.words, self.shapes, self.clips, self.scan = {}, {}, {}, {}, 0
            left = 60000                                             # shapes looked at in all: a page of hatching does not take minutes
            for i in self.pages:
                page = pdf[i]
                img = page.render(scale=RES * MM, fill_color=(255, 255, 255, 255)).to_pil().convert("L")
                self.ink[i] = 255 - np.asarray(img)
                self.words[i] = _page_words(page)
                self.shapes[i], kinds, self.clips[i] = _page_shapes(page, left)
                left -= len(self.shapes[i])
                self.scan += bool(kinds) and all(k in (3, 5) for k in kinds) and 3 in kinds      # only pictures (and the forms they are in)
                page.close()
        finally:
            pdf.close()
        q = self.ink[self.pages[0]].shape
        self.px = q[1] / self.w, q[0] / self.h                       # px per mm across and down: a picture has whole pixels, a page has not
        shape = min(a.shape[0] for a in self.ink.values()), min(a.shape[1] for a in self.ink.values())
        self.stack = np.stack([self.ink[i][:shape[0], :shape[1]] for i in self.pages])
        self.on = self.stack > INK
        self.grey = self.stack.mean(axis=0)
        self.often = self.on.mean(axis=0)                            # on how many of the pages each spot is dark
        # what every page has: borders, "glue here", a name of the pattern. (With two or three pages, nothing can be said to be on all)
        self.same = _grow(self.often >= 0.65, 1) if len(self.pages) > 3 else np.zeros(shape, bool)
        self.own = self.on & ~self.same


def _grow(m, r):
    """A True / False picture grown by r px each way."""
    from keystone import _square
    return _square(m, 2 * r + 1, True)


def _page_words(page):
    """[(word, x, y, height) mm] of a page's text, from its top left."""
    out = []
    try:
        tp = page.get_textpage()
        h = page.get_size()[1]
        for q in range(min(tp.count_rects(), 400)):
            x0, y0, x1, y1 = tp.get_rect(q)
            text = tp.get_text_bounded(x0, y0, x1, y1).strip()
            if text:
                out.append((text, x0 * MM, (h - y1) * MM, (y1 - y0) * MM))
        tp.close()
    except Exception:                                                # noqa: BLE001 - text that cannot be read is no text
        pass
    return out


def _page_shapes(page, limit):
    """([(number of points, its first points)] of every path on a page, [the kind of every object], [(x0, y0, x1, y1) of what it is
    clipped to]); mm from the page's top left as it is read."""
    import ctypes
    import pypdfium2.raw as raw
    out, kinds, clips = [], [], {}
    w, h = page.get_size()
    turn = page.get_rotation() % 360
    x, y = ctypes.c_float(), ctypes.c_float()

    def read(P):
        X, Y = P[:, 0] - box[0], P[:, 1] - box[1]
        X, Y = {0: (X, h - Y), 90: (Y, X), 180: (w - X, Y), 270: (w - Y, h - X)}[turn]
        return np.column_stack([X, Y]) * MM
    try:
        box = page.get_cropbox()
        for ob in page.get_objects(max_depth=5):
            kinds.append(ob.type)
            if ob.type != raw.FPDF_PAGEOBJ_PATH or len(out) >= limit:
                continue
            n = raw.FPDFPath_CountSegments(ob)
            if n < 2:
                continue
            pts = np.empty((min(n, 24), 2))
            for q in range(len(pts)):
                raw.FPDFPathSegment_GetPoint(raw.FPDFPath_GetPathSegment(ob, q), x, y)
                pts[q] = x.value, y.value
            if len(kinds) < 300 and ob.container is None:
                clip = raw.FPDFPageObj_GetClipPath(ob)
                for q in range(min(max(raw.FPDFClipPath_CountPaths(clip), 0), 4) if clip else 0):
                    k = raw.FPDFClipPath_CountPathSegments(clip, q)
                    if 4 <= k <= 6:
                        C = np.empty((k, 2))
                        for u in range(k):
                            raw.FPDFPathSegment_GetPoint(raw.FPDFClipPath_GetPathSegment(clip, q, u), x, y)
                            C[u] = x.value, y.value
                        C = read(C)
                        clips[tuple(np.round(np.concatenate([C.min(axis=0), C.max(axis=0)]), 2))] = 1
            up = ob
            while up is not None:                                    # (a path in a form is placed by the form too)
                a, b, c, d, e, f = up.get_matrix().get()
                pts = np.column_stack([a * pts[:, 0] + c * pts[:, 1] + e, b * pts[:, 0] + d * pts[:, 1] + f])
                up = up.container
            out.append((n, read(pts)))
    except Exception:                                                # noqa: BLE001 - shapes that cannot be read are not used
        pass
    return out, kinds, list(clips)


def _shifts(L):
    """Where pages lie to each other, from the same shape drawn on both (programs that cut a sheet into pages mostly put the whole
    line on each page it touches, and clip it): {page: (x, y) mm of its top left on the sheet}, for the largest group."""
    kept = {}
    for i in L.pages:
        here = {}
        for n, P in L.shapes[i]:
            w, h = np.ptp(P, axis=0)
            if max(w, h) >= 15.0:                                    # (letters and notches are alike by chance)
                here.setdefault((n, round(w * 2), round(h * 2)), []).append(P)
        for key, got in here.items():
            if len(got) == 1:                                        # (a notch or a letter is on a page many times)
                kept.setdefault(key, []).append((i, got[0]))
    votes = {}
    for key in sorted(kept, key=lambda q: -(q[1] + q[2])):
        got = kept[key]
        for a in range(len(got)):
            for b in range(a + 1, len(got)):
                (i, P), (j, Q) = got[a], got[b]
                v = votes.setdefault((i, j), [])
                if len(v) >= 12:
                    continue
                d = P[0] - Q[0]
                if np.abs(d).max() > 5.0 and np.allclose(P - P[0], Q - Q[0], atol=0.06):      # (at the same place on both: it is on every page)
                    v.append((d, float(sum(key[1:])) * (0.2 if key[0] < 4 else 1.0)))      # (straight lines are easily of one length)
    links = []
    for (i, j), v in votes.items():
        if not v:
            continue
        D, W = np.array([d for d, _w in v]), np.array([w for _d, w in v])
        near = (np.abs(D[:, None] - D[None]).max(axis=2) < 0.15) @ W
        q = int(np.argmax(near))
        if near[q] >= 0.6 * W.sum():
            links.append((near[q], i, j, np.median(D[np.abs(D - D[q]).max(axis=1) < 0.15], axis=0)))
    links.sort(key=lambda q: -q[0])
    at, of, group = {i: np.zeros(2) for i in L.pages}, {i: i for i in L.pages}, {i: [i] for i in L.pages}
    for _w, i, j, d in links:                                        # O_j - O_i = d
        gi, gj = of[i], of[j]
        if gi == gj:
            continue
        move = at[i] + d - at[j]
        for k in group[gj]:
            at[k], of[k] = at[k] + move, gi
        group[gi] += group.pop(gj)
    big = max(group.values(), key=len)
    said = [(w, np.abs(at[j] - at[i] - d).max() < 0.3) for w, i, j, d in links if of[i] == of[j] == of[big[0]]]
    if len(big) < 3 or len(big) < 0.4 * len(L.pages) or sum(w for w, ok in said if ok) < 0.85 * sum(w for w, _ok in said):
        return {}                                                    # they contradict each other: alike by chance
    return {k: at[k] for k in big}


def _raster_of(v, full):
    """Positions along one axis -> ([number of the step of each], step) when they lie on a regular grid, else None. step None: all are the same."""
    v = np.asarray(v, float)
    u = np.sort(v)
    groups = [g.mean() for g in np.split(u, np.where(np.diff(u) > 0.5)[0] + 1)]
    if len(groups) == 1:
        return [0] * len(v), None
    step = min(np.diff(groups))
    for _ in range(3):
        n = np.round((v - v.min()) / step)
        step = float((n * (v - v.min())).sum() / (n * n).sum())
    if np.abs(v - v.min() - n * step).max() > 0.5 or not 0.3 * full < step <= full + 2:
        return None
    return [int(q) for q in n], step


def page_names(L):
    """{page: (letter number, number, was the letter first)} when the pages are called A1, B2 ... at one place on every page."""
    spots = {}
    for i in L.pages:
        for text, x, y, _h in L.words[i]:
            m = LABEL.match(text.split("\n")[0].strip())
            if m:
                a, n = (m.group(1), m.group(2)) if m.group(1) else (m.group(4), m.group(3))
                v = 0
                for ch in a.upper():
                    v = v * 26 + ord(ch) - 64
                spots.setdefault((round(x / 4), round(y / 4)), {}).setdefault(i, (v - 1, int(n), bool(m.group(1))))
    near = {}
    for (x, y), found in spots.items():                              # (A1 and B12 do not begin at the same tenth of a mm)
        for dx in (0, 1):
            for dy in (0, 1):
                near.setdefault((x + dx, y + dy), {}).update(found)
    best = max(near.values(), key=lambda f: (len(set(f.values())), len(f)), default={})
    if len(best) >= max(2, 0.5 * len(L.pages)) and len(set(best.values())) == len(best) and len({v[2] for v in best.values()}) == 1:
        return best
    return {}


# ------------------------------------------------------------------ where the pages could meet

def _peaks(line, least):
    """Middles (px, fractions) of the runs of a profile above `least`, weighted by their darkness."""
    out = []
    on = np.flatnonzero(line >= least)
    for g in np.split(on, np.where(np.diff(on) > 1)[0] + 1) if len(on) else []:
        out.append((float((line[g] * (g + 0.5)).sum() / line[g].sum()), float(line[g].max()), len(g)))
    return out


def _exact_edges(L, axis):
    """Places (mm) along x or y where what is drawn ends on many pages to the hundredth: what it is clipped to, or where lines stop."""
    ends = []
    for i in L.pages:
        v = {round(c[axis + q], 2) for c in L.clips[i] for q in (0, 2)}
        if L.shapes[i]:
            P = np.vstack([p for _n, p in L.shapes[i]])[:, axis]
            v |= {round(float(P.min()), 2), round(float(P.max()), 2)}
        ends += sorted(v)
    ends = np.sort([v for v in ends if 0 < v < (L.w, L.h)[axis]])
    out = []
    for g in np.split(ends, np.where(np.diff(ends) > 0.03)[0] + 1) if len(ends) else []:
        if len(g) >= max(2, 0.25 * len(L.pages)):
            out.append(float(np.median(g)) * L.px[axis])
    return out


def _edges_of(L, axis):
    """Places along x (axis 0) or y (axis 1) where a page could begin and end: [(px, what)] low, [(px, what)] high."""
    n = float(L.on.shape[2 - axis])
    lines = L.often.mean(axis=axis)                                  # of each column (row): how much of it is dark on every page
    grey = L.grey.mean(axis=axis)
    found = []
    for x, _v, w in _peaks(lines, 0.3):
        if w <= 2.0 * RES:                                           # its middle, by how dark each pixel is
            a, b = max(int(x) - w // 2 - 2, 0), min(int(x) + w // 2 + 3, len(grey))
            g = np.clip(grey[a:b] - np.median(grey[max(a - 8, 0):b + 8]), 0, None)
            found.append((float((g * (np.arange(a, b) + 0.5)).sum() / g.sum()) if g.sum() > 0 else x, "border"))
    count = L.own.any(axis=1 + axis).sum(axis=0)                     # pages with something of their own in this column (row)
    some = np.flatnonzero(count)
    out = [(0.0, "paper"), (n, "paper")] + found
    if len(some):
        out += [(float(some[0]), "print"), (float(some[-1] + 1), "print")]
        many = np.flatnonzero(count >= max(2, 0.3 * np.median(count[some])))
        if len(many):
            out += [(float(many[0]), "print"), (float(many[-1] + 1), "print")]
    exact = _exact_edges(L, axis)
    out = [(min(exact, key=lambda q: abs(q - x)) if what == "print" and exact and min(abs(q - x) for q in exact) < 3 else x, what) for x, what in out]
    out += [(x, "print") for x in exact]
    lo, hi = [], []
    for x, what in sorted(out, key=lambda q: ("border", "print", "paper").index(q[1])):
        side = lo if x < 0.35 * n else hi if x > 0.65 * n else None
        if side is not None and all(abs(x - a) > 0.5 for a, _w in side):
            side.append((x, what))
    return lo, hi


def _common(L, axis, tries=170):
    """Steps (px) at which neighbours have a strip in common: [(step, weight)], the best first."""
    q = 2                                                            # looked at half as sharp
    own = L.own if axis == 0 else L.own.transpose(0, 2, 1)
    m, H, W = own.shape
    small = own[:, :H // q * q, :W // q * q].reshape(m, H // q, q, W // q, q).any(axis=(2, 4))
    W = small.shape[2]
    cols = np.flatnonzero(small.any(axis=1).sum(axis=0) >= 2)
    if not len(cols):
        return []
    left, right = int(cols[0]), int(cols[-1]) + 1
    fat = np.stack([_grow(a, 1) for a in small])
    weigh = small.reshape(m, -1).sum(axis=1)
    pairs = [(i, i + d) for d in range(1, min(m, 14)) for i in range(m - d)]
    pairs.sort(key=lambda p: (p[1] - p[0] > 1, -min(weigh[p[0]], weigh[p[1]])))
    lo, hi = max(int(0.55 * (right - left)), 1), right - left - int(3 * RES / q)       # a strip of 3 mm at least, of half the page at most
    if hi <= lo:
        return []
    votes = np.zeros(hi)
    ink = small[:, :, left:right].sum(axis=1).astype(np.int64)
    upto = np.concatenate([np.zeros((m, 1), np.int64), np.cumsum(ink, axis=1)], axis=1)
    S_ = np.arange(lo, hi)
    for i, j in pairs[:tries]:
        a, b, fa, fb = small[i], small[j], fat[i], fat[j]
        Na, Nb = upto[i][-1] - upto[i][S_], upto[j][right - left - S_]
        for s in S_[(np.minimum(Na, Nb) >= 40) & (np.minimum(Na, Nb) >= 0.6 * np.maximum(Na, Nb))]:
            o = right - left - s                                     # what lies on both, from left + s on this page and left on the next
            na, nb = upto[i][-1] - upto[i][s], upto[j][o]
            both = (a[:, left + s:right] & fb[:, left:left + o]).sum() + (b[:, left:left + o] & fa[:, left + s:right]).sum()
            good = both / (na + nb)
            if good > 0.8:
                votes[s] += (good - 0.8) * min(na + nb, 2000) ** 0.5
    out = []
    for _ in range(3):
        s = int(np.argmax(votes))
        if votes[s] <= 0:
            break
        near = slice(max(s - 1, 0), s + 2)
        out.append((float((votes[near] * np.arange(near.start, near.start + len(votes[near]))).sum() / votes[near].sum()) * q, float(votes[s])))
        votes[max(s - 3, 0):s + 4] = 0
    return out


class Meet:
    """One way the pages could meet along an axis: the next page's `k` lies on this page's `j` (px); gap: px between what is printed."""

    def __init__(self, k, j, why, first=None, last=None):
        self.k, self.j, self.why = float(k), float(j), why
        self.first, self.last = first if first is not None else self.k, last if last is not None else self.j    # where the two are read
        self.step = self.j - self.k
        self.gap = max(0.0, (self.j - self.last) + (self.first - self.k))


def _meets(L, axis):
    lo, hi = _edges_of(L, axis)
    prints_lo = [x for x, w in lo if w != "paper"]
    prints_hi = [x for x, w in hi if w != "paper"]
    first, last = min(prints_lo, default=0.0), max(prints_hi, default=float(L.on.shape[2 - axis]))
    out = []
    for k, a in lo:
        for j, b in hi:
            out.append(Meet(k, j, a if a == b else "%s on %s" % (a, b), max(k, first), min(j, last)))
    for step, _v in _common(L, axis):
        over = last - first - step
        if over > 0:
            out.append(Meet(first + over / 2, first + over / 2 + step, "strip in common"))
    bordered = [m.step for m in out if m.why == "border"]
    out = [m for m in out if m.why in ("border", "strip in common") or all(abs(m.step - s) > 1.2 * RES for s in bordered)]
    keep = []
    for m in out:
        if m.step > 0.3 * L.on.shape[2 - axis] and m.gap < 14 * RES and all(abs(m.step - o.step) > 0.4 or abs(m.k - o.k) > 1.5 * RES for o in keep):
            keep.append(m)
    return keep


# ------------------------------------------------------------------ do the lines go on?

def _crossings(L, axis, at, side):
    """The lines that reach `at` (px) from inside the page: side -1 for its end, read before it, +1 for its beginning, read after
    it, past a border drawn there. [(page index, where it would cross `at` px, slope)], each followed for 3 mm so that a line on the
    slant is met where it goes on, not where it stopped being seen."""
    own = L.own if axis == 0 else L.own.transpose(0, 2, 1)
    dark = L.stack if axis == 0 else L.stack.transpose(0, 2, 1)
    same = L.same if axis == 0 else L.same.T
    W = own.shape[2]
    x = int(math.floor(at)) if side > 0 else int(math.ceil(at)) - 1
    full = same.mean(axis=0) > 0.3
    n = 0
    while 0 <= x < W and full[x] and n < 2.5 * RES:
        x, n = x + side, n + 1
    x += side                                                        # (the soft edge of the line itself, or of the clipping)
    xs = [x + side * q for q in range(int(3 * RES) + 1) if 0 <= x + side * q < W]
    out = []
    if len(xs) < 4:
        return out
    for i in range(len(own)):
        a = own[i][:, xs]                                            # (length x columns, the nearest to the join first)
        if not a[:, 0].any():
            continue
        g = dark[i][:, xs].astype(float)
        runs = []
        for q in range(len(xs)):
            e = np.flatnonzero(np.diff(np.concatenate(([0], a[:, q].astype(np.int8), [0]))))
            runs.append((e[0::2], e[1::2]))
        for lo, hi in zip(*runs[0]):
            if hi - lo > 3 * RES or same[max(lo - 1, 0):hi + 1, xs[0]].any():
                continue                                             # a surface or a line along the join; or a mark that every page has
            ys, a0, b0 = [], lo, hi
            for q in range(len(xs)):
                if q:
                    l_, h_ = runs[q]
                    k = np.flatnonzero((l_ <= b0) & (h_ >= a0))
                    if not len(k):
                        break
                    k = k[np.argmin(np.abs(l_[k] + h_[k] - a0 - b0))]
                    a0, b0 = l_[k], h_[k]
                    if b0 - a0 > 4 * RES:
                        break
                w = g[a0:b0, q]
                ys.append((w * (np.arange(a0, b0) + 0.5)).sum() / w.sum())
            if len(ys) < 3:
                continue                                             # a dot, or the tip of a letter
            t = np.array(xs[:len(ys)]) + 0.5 - at
            m, y = np.polyfit(t, ys, 1)
            if np.abs(np.polyval((m, y), t) - ys).max() < 0.4 * RES:
                out.append((i, float(y), float(m)))
    return out


def _meet_of(A, B, tol=0.55 * RES):
    """Which crossings of the page ends (A) and of the page beginnings (B) are one line going on: True / False, len(A) x len(B)."""
    ya, ma = np.array([q[1] for q in A]), np.arctan([q[2] for q in A])
    yb, mb = np.array([q[1] for q in B]), np.arctan([q[2] for q in B])
    slant = 1 + 0.5 * np.minimum(np.abs(np.tan(ma))[:, None], 2)
    return (np.abs(ya[:, None] - yb[None]) <= tol * slant) & (np.abs(ma[:, None] - mb[None]) < 0.3)


def _evidence(L, axis, M):
    """llr[i, j]: how much what crosses the join speaks for page j coming after page i (log of the odds); and how many lines
    reach the end and the beginning of each page there."""
    n = len(L.pages)
    A, B = _crossings(L, axis, M.j, -1) if M.gap == 0 else _crossings(L, axis, M.last, -1), _crossings(L, axis, M.first, +1)
    if M.gap:                                                        # on over what is not printed, to the join itself
        A = [(i, y + m * (M.j - M.last), m) for i, y, m in A]
        B = [(i, y - m * (M.first - M.k), m) for i, y, m in B]
    na, nb = np.bincount([q[0] for q in A], minlength=n), np.bincount([q[0] for q in B], minlength=n)
    llr = np.zeros((n, n))
    if A and B:
        hit = _meet_of(A, B, (0.55 + 0.06 * M.gap / RES) * RES)
        length = L.on.shape[1 + axis]
        ia, ib = np.array([q[0] for q in A]), np.array([q[0] for q in B])
        Ma, Mb = np.zeros((n, len(A))), np.zeros((n, len(B)))
        Ma[ia, np.arange(len(A))], Mb[ib, np.arange(len(B))] = 1, 1
        go = Ma @ (hit @ Mb.T > 0)                                   # lines of page i's end that go on on page j
        come = (Ma @ hit > 0) @ Mb.T                                 # lines of page j's beginning that come from page i
        dens = lambda k: np.clip(2.6 * k * RES * 0.55 / length, 0.01, 0.6)
        for got, of, other in ((go, na[:, None], nb[None]), (come, nb[None], na[:, None])):
            d = dens(other)
            each = got * np.log(HIT / d) + (of - got) * np.log(STOP / (1 - d))
            llr += each * np.minimum(1.0, 12.0 / np.maximum(of, 1)) / 2       # (a page full of words does not outvote the others)
    else:
        for of in (na[:, None], nb[None]):
            llr = llr + np.minimum(of, 12) * math.log(STOP) / 2
    np.fill_diagonal(llr, -20.0)
    return llr, na, nb


def _tune(L, axis, M, pairs):
    """The step, corrected (px): lines on the slant would not quite meet if it were wrong. pairs: [(i, j)] of pages that meet."""
    A, B = _crossings(L, axis, M.last, -1), _crossings(L, axis, M.first, +1)
    d, w = [], []
    for i, j in pairs:
        a, b = [q for q in A if q[0] == i], [q for q in B if q[0] == j]
        if not a or not b:
            continue
        for p, q in zip(*np.nonzero(_meet_of([(x, y + m * (M.j - M.last), m) for x, y, m in a], [(x, y - m * (M.first - M.k), m) for x, y, m in b]))):
            m = (a[p][2] + b[q][2]) / 2
            if abs(m) > 0.25:                                        # at the join: y_a + m (j - last) = y_b - m (first - k), with j larger by e
                e = ((b[q][1] - m * (M.first - M.k)) - (a[p][1] + m * (M.j - M.last))) / m
                d.append(e)
                w.append(min(abs(m), 2.0))
    if len(d) < 4:
        return 0.0
    d, w = np.array(d), np.array(w)
    keep = np.abs(d - np.median(d)) < 1.0 * RES
    return float((d[keep] * w[keep]).sum() / w[keep].sum())


def _tune_strip(L, axis, M, pairs):
    """The same for pages that repeat a strip: the shift at which the two strips lie on each other best."""
    dark = L.stack if axis == 0 else L.stack.transpose(0, 2, 1)
    same = L.same if axis == 0 else L.same.T
    W, reach = dark.shape[2], 8
    s = int(round(M.step))
    if W - s < 3 * RES:
        return 0.0
    t = np.zeros(2 * reach + 1)
    for i, j in pairs:
        a, b = np.where(same, 0, dark[i]).astype(np.float32), np.where(same, 0, dark[j]).astype(np.float32)
        for q in range(-reach, reach + 1):
            n = W - s - q
            if n > 2:
                x, y = a[:, s + q:s + q + n], b[:, :n]
                t[q + reach] += (x * y).sum() / (1 + (x.sum() * y.sum()) ** 0.5)
    q = int(np.argmax(t))
    if not 0 < q < 2 * reach or t[q] <= 0:
        return 0.0
    l_, m_, r_ = t[q - 1:q + 2]
    return q - reach + (0.5 * (l_ - r_) / (l_ - 2 * m_ + r_) if l_ - 2 * m_ + r_ else 0.0) + s - M.step


def _best_pairs(llr):
    """How good a way of meeting is, before anything is known of the rows: pages that choose each other, added up."""
    r, c = llr.argmax(axis=1), llr.argmax(axis=0)
    i = np.arange(len(llr))
    mutual = c[r] == i
    return float(np.clip(llr[i, r], 0, None)[mutual].sum())


# ------------------------------------------------------------------ the layout

def _score(cells, right, below, out):
    """The evidence for a layout {(column, row): index}: every join in it, and lines that run off its edge against it."""
    (er, sr), (eb, sb) = out
    t = 0.0
    for (c, r), i in cells.items():
        for d, llr, ends, starts in (((1, 0), right, er, sr), ((0, 1), below, eb, sb)):
            j = cells.get((c + d[0], r + d[1]))
            t += llr[i, j] if j is not None else -0.6 * min(ends[i], 5)
            if (c - d[0], r - d[1]) not in cells:
                t -= 0.6 * min(starts[i], 5)
    return t


def _grid(idx, cols, by):
    """Pages in rows of `cols` (by rows) or in columns of `cols` (by columns); None keeps a place empty."""
    return {((q % cols, q // cols) if by == "rows" else (q // cols, q % cols)): i for q, i in enumerate(idx) if i is not None}


def _grids(n, right, below, out, few=3):
    """The best regular layouts: [(score, first, last + 1, cols, by)]."""
    got = []
    for first in range(0, max(1, min(n - 1, 12))):
        for last in range(n, max(first + 1, n - 4), -1):
            m = last - first
            for cols in range(1, m + 1):
                for by in ("rows", "columns"):
                    if (cols == 1 or cols == m) and by == "columns":
                        continue                                     # (one row, one column: the other name for the same)
                    got.append((_quick(first, last, cols, by, right, below, out), first, last, cols, by))
    got.sort(key=lambda g: -g[0])
    return got[:few]


def _quick(first, last, cols, by, right, below, out):
    """_score of a regular layout, without the dictionary."""
    (er, sr), (eb, sb) = out
    if by == "columns":
        right, below, er, sr, eb, sb = below, right, eb, sb, er, sr
    i = np.arange(first, last)
    q = i - first
    end, start = q % cols == cols - 1, q % cols == 0
    end = end | (i == last - 1)
    low, top = i + cols >= last, q < cols
    t = right[i[~end], i[~end] + 1].sum() + below[i[~low], i[~low] + cols].sum()
    return float(t - 0.6 * (np.minimum(er[i[end]], 5).sum() + np.minimum(sr[i[start]], 5).sum() +
                            np.minimum(eb[i[low]], 5).sum() + np.minimum(sb[i[top]], 5).sum()))


def _by_links(right, below):
    """A layout grown from the joins that speak for themselves, the surest first: for files that leave out empty pages."""
    n = len(right)
    links = [(right[i, j], i, j, (1, 0)) for i in range(n) for j in np.flatnonzero(right[i] > 1.5)]
    links += [(below[i, j], i, j, (0, 1)) for i in range(n) for j in np.flatnonzero(below[i] > 1.5)]
    links.sort(key=lambda q: -q[0])
    at, group = {i: (0, 0) for i in range(n)}, {i: [i] for i in range(n)}
    of = list(range(n))
    for _v, i, j, d in links:
        gi, gj = of[i], of[j]
        if gi == gj:
            continue
        dx, dy = at[i][0] + d[0] - at[j][0], at[i][1] + d[1] - at[j][1]
        new = {k: (at[k][0] + dx, at[k][1] + dy) for k in group[gj]}
        here = {at[k]: k for k in group[gi]}
        if set(new.values()) & set(here):
            continue
        t = 0.0
        for k, (c, r) in new.items():                                # every join the two groups would have, not only this one
            for e, llr in (((1, 0), right), ((0, 1), below)):
                a, b = here.get((c + e[0], r + e[1])), here.get((c - e[0], r - e[1]))
                t += (llr[k, a] if a is not None else 0.0) + (llr[b, k] if b is not None else 0.0)
        if t <= 1.0:
            continue
        for k, p in new.items():
            at[k], of[k] = p, gi
        group[gi] += group.pop(gj)
    big = max(group.values(), key=len)
    c0, r0 = min(at[k][0] for k in big), min(at[k][1] for k in big)
    return {(at[k][0] - c0, at[k][1] - r0): k for k in big}


def _in_order(right, below, out, first, last, cols, by, width=50):
    """The best layout of pages first..last - 1 in their order, `cols` to a row, with places left empty wherever that is better
    (files that leave out empty pages): (score, cells). A search that keeps the best `width` beginnings."""
    (er, sr), (eb, sb) = out
    if by == "columns":
        right, below, er, sr, eb, sb = below, right, eb, sb, er, sr
    off = 0.6
    er, sr, eb, sb = (off * np.minimum(v, 5) for v in (er, sr, eb, sb))
    beam = {}
    for t in range(cols if cols > 1 else 1):                         # (the first row may begin with empty places)
        beam[(t, (first,))] = (-0.4 * t - (sr[first] if True else 0) - sb[first], {t: first})
    for j in range(first + 1, last):
        new = {}
        for (t, _key), (v, at) in beam.items():
            i = at[t]
            u, w = v, t
            for t2 in range(t + 1, t + cols + 2):
                # places t + 1 .. t2 - 1 stay empty: what would have gone on there stops
                while w < t2 - 1:
                    w += 1
                    if w == t + 1 and w % cols:
                        u -= er[i]
                    if w - cols in at:
                        u -= eb[at[w - cols]]
                    u -= 0.5
                z = u
                if t2 == t + 1:
                    z += right[i, j] if t2 % cols else -er[i] - sr[j]
                else:
                    z -= sr[j] + (er[i] if (t + 1) % cols == 0 else 0)
                up = at.get(t2 - cols)
                z += below[up, j] if up is not None else -sb[j]
                a2 = dict(at)
                a2[t2] = j
                key = (t2, tuple(a2.get(q) for q in range(t2 - cols + 1, t2 + 1)))
                if key not in new or new[key][0] < z:
                    new[key] = (z, a2)
        beam = dict(sorted(new.items(), key=lambda q: -q[1][0])[:width])
    best = None
    for (t, _key), (v, at) in beam.items():
        v -= er[at[t]] + sum(eb[i] for q, i in at.items() if q + cols not in at and q + cols > t)
        if best is None or v > best[0]:
            best = (v, at)
    v, at = best
    cells = {((q % cols, q // cols) if by == "rows" else (q // cols, q % cols)): i for q, i in at.items()}
    c0, r0 = min(c for c, _r in cells), min(r for _c, r in cells)
    return float(v), {(c - c0, r - r0): i for (c, r), i in cells.items()}


class Plan:
    """How the pages lie. cells {(column, row): page (0-based)}; step, start (mm): each page's window begins at `start` on it
    and is `step` long, but for the outer pages, which show all they have."""

    def __init__(self, look, cells, step, start, how, order=None, lines=None, sure=False, notes=()):
        self.look, self.cells, self.step, self.start, self.how = look, dict(cells), tuple(step), tuple(start), how
        self.order = order                                           # (pages as typed, cols, by) of a regular layout
        self.lines, self.sure, self.notes, self.alone, self.off, self.exact, self.parts, self.named = lines, sure, list(notes), [], None, False, 1, False

    @property
    def cols(self):
        return 1 + max(c for c, _r in self.cells)

    @property
    def rows(self):
        return 1 + max(r for _c, r in self.cells)

    def size(self):
        """(width, height) mm of the sheet."""
        return ((self.cols - 1) * self.step[0] + self.look.w, (self.rows - 1) * self.step[1] + self.look.h)

    def window(self, c, r):
        """(x0, y0, x1, y1) mm of what is shown of the page in this place, on the page itself."""
        out = []
        for q, n, s, k, full in ((c, self.cols, self.step[0], self.start[0], self.look.w), (r, self.rows, self.step[1], self.start[1], self.look.h)):
            out.append((0.0 if q == 0 else k, full if q == n - 1 else min(k + s, full)))
        # beside an empty place a page shows all it has there: something may stand in its margin
        return out[0][0], out[1][0], out[0][1], out[1][1]

    def changed(self, pages=None, cols=None, by=None, step=None, start=None):
        """The plan with something put right by hand; what is not said stays. pages: "3-32", 0 for an empty place."""
        L = self.look
        was = self.order or (_say_pages([p for p in L.pages]), self.cols, "rows")
        regular = pages is not None or cols is not None or by is not None
        cells, order = self.cells, self.order
        if regular:
            order = (pages if pages is not None else was[0], int(cols if cols is not None else was[1]), by or was[2])
            idx = _parse_pages(order[0], L)
            if order[1] < 1:
                raise JoinError("there must be one page at least in a row")
            if len([p for p in idx if p is not None]) < 1:
                raise JoinError("no page is named")
            cells = _grid(idx, order[1], order[2])
        step_, start_ = tuple(step or self.step), tuple(start or self.start)
        for s, full, k, what in zip(step_, (L.w, L.h), start_, ("across", "down")):
            if not 10 <= s <= full + 60:
                raise JoinError("a page is %.0f mm long %s: it cannot add %.0f mm" % (full, what, s))
            if not 0 <= k <= full / 2:
                raise JoinError("a page cannot begin %.0f mm from its edge" % k)
        P = Plan(L, cells, step_, start_, "by hand", order)
        P.measure()
        return P

    # ---- how good it is
    def measure(self):
        """Lines that go on across the joins, of those that reach one: self.lines = (that go on, all); self.off: mm they miss each
        other by there, half of them less (None: nothing to measure)."""
        L = self.look
        at = {p: i for i, p in enumerate(L.pages)}
        good = all_ = 0
        off, touched, group = [], set(), {i: i for i in at.values()}
        for axis in (0, 1):
            M = self._meet(axis)
            pairs = [(at[p], at[q]) for (c, r), p in self.cells.items() for q in [self.cells.get((c + 1, r) if axis == 0 else (c, r + 1))] if q is not None]
            A, B = _crossings(L, axis, M.last, -1), _crossings(L, axis, M.first, +1)
            A = [(i, y + m * (M.j - M.last), m) for i, y, m in A]
            B = [(i, y - m * (M.first - M.k), m) for i, y, m in B]
            for i, j in pairs:
                a, b = [q for q in A if q[0] == i], [q for q in B if q[0] == j]
                all_ += len(a) + len(b)
                if a and b:
                    hit = _meet_of(a, b, (0.55 + 0.06 * M.gap / RES) * RES)
                    if hit.any():
                        touched |= {i, j}
                        a_, b_ = group[i], group[j]
                        group = {k: a_ if v == b_ else v for k, v in group.items()}
                    good += int(hit.any(axis=1).sum() + hit.any(axis=0).sum())
                    off += [abs(a[p][1] - b[q][1]) / RES for p, q in zip(*np.nonzero(hit))]
        self.lines = (good / 2.0, all_ / 2.0)
        self.parts = len({group[i] for i in touched})                # groups of pages that lines hold together
        self.alone = [p for p in self.cells.values() if at[p] not in touched and L.own[at[p]].any()]
        self.off = float(np.median(off)) if off else None
        return self.lines

    def _meet(self, axis):
        """Where the pages meet, as _crossings wants it: at the step, or before a blank margin."""
        L = self.look
        k, s = self.start[axis] * L.px[axis], self.step[axis] * L.px[axis]
        lo, hi = _edges_of(L, axis)
        first = min([x for x, w in lo if w != "paper"], default=0.0)
        last = max([x for x, w in hi if w != "paper"], default=float(L.on.shape[2 - axis]))
        return Meet(k, k + s, "", max(k, first), min(k + s, last))

    def share(self):
        return self.lines[0] / self.lines[1] if self.lines and self.lines[1] else None

    def words(self, unit="mm"):
        """What is proposed, and how sure it is, in lines to show."""
        w, h = self.size()
        two = lambda a, b, n: ("%.*f x %.*f mm" % (n, a, n, b)) if unit == "mm" else "%s x %s %s" % (lengths.show(a, unit), lengths.show(b, unit), unit)
        n = len(self.cells)
        out = ["%d pages in %d column%s and %d row%s: a sheet of %s." % (
            n, self.cols, "" if self.cols == 1 else "s", self.rows, "" if self.rows == 1 else "s", two(w, h, 0))]
        out.append("Each page adds %s (%s)." % (two(self.step[0], self.step[1], 1), self.how))
        q = self.share()
        if q is None:
            out.append("CHECK: nothing crosses from one page to the next, so nothing shows whether this is right.")
        else:
            out.append("%s%.0f of %.0f lines that reach a join go on on the next page%s." % (
                "" if q >= 0.8 else "CHECK: only ", self.lines[0], self.lines[1], ", %.1f mm beside each other at most for half of them" % self.off if self.off and self.off >= 0.15 else ""))
        if self.order is None and self.parts > 1 and not self.named:
            out.append("CHECK: the pages are in %d groups that no line holds together. Where one group lies beside another is a guess." % self.parts)
        if self.alone:
            out.append("Page%s %s: no line goes on to another page. Check that %s." % (
                "" if len(self.alone) == 1 else "s", _say_pages(sorted(self.alone)), "it belongs here" if len(self.alone) == 1 else "they belong here"))
        gone = [p for p in range(len(self.look.sizes)) if p not in self.cells.values()]
        if gone:
            out.append("Not used: page%s %s." % ("" if len(gone) == 1 else "s", _say_pages(gone)))
        return out + self.notes


def _say_pages(pages):
    """[2, 3, 4, 8] -> "3-5, 9" (as they are counted by people)."""
    out = []
    for p in pages:
        if out and p == out[-1][1] + 1:
            out[-1][1] = p
        else:
            out.append([p, p])
    return ", ".join("%d" % (a + 1) if a == b else "%d-%d" % (a + 1, b + 1) for a, b in out)


def _parse_pages(text, L):
    """ "3-32", "1-4, 0, 5-9" -> pages (0-based), None for an empty place (0). JoinError for one that is not there."""
    out = []
    for part in re.split(r"[,;\s]+", re.sub(r"\s*-\s*", "-", (text or "").strip())):
        if not part:
            continue
        m = re.match(r"^(\d+)(?:-(\d+))?$", part)
        if not m:
            raise JoinError("'%s' is not a page: write 3-32, or 1-4, 0, 5-9 with 0 for an empty place" % part)
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if b - a > MAX_PAGES or a - b > MAX_PAGES:
            raise JoinError("there are not so many pages")
        for p in range(a, b + (1 if b >= a else -1), 1 if b >= a else -1):
            if p == 0:
                out.append(None)
            elif p > len(L.sizes):
                raise JoinError("there is no page %d: the file has %d" % (p, len(L.sizes)))
            elif p - 1 not in L.ink:
                raise JoinError("page %d has another size than the others and cannot be joined to them" % p)
            else:
                out.append(p - 1)
    twice = {p for p in out if p is not None and out.count(p) > 1}
    if twice:
        raise JoinError("page %d is named twice" % (min(twice) + 1))
    return out


def _by_names(L, names, right, below, out):
    """The layout the page names give: letters for the columns or for the rows, whichever the lines agree with."""
    at = {p: i for i, p in enumerate(L.pages)}
    best = None
    for letters_across in (True, False):
        cells = {}
        for p, (a, n, _f) in names.items():
            cells[(a, n) if letters_across else (n, a)] = at[p]
        c0, r0 = min(c for c, _r in cells), min(r for _c, r in cells)
        cells = {(c - c0, r - r0): i for (c, r), i in cells.items()}
        if max(max(c, r) for c, r in cells) > 60:
            continue
        s = _score(cells, right, below, out)
        if best is None or s > best[0]:
            best = (s, cells)
    return best


def propose(path, show=None):
    """How the pages of a print-at-home PDF lie: a Plan. show: the layers looked at (None: as the file has them)."""
    L = path if isinstance(path, Look) else Look(path, show)
    if not L.on.any():
        raise JoinError("its pages are empty")
    n = len(L.pages)
    index = {p: i for i, p in enumerate(L.pages)}
    # what the shapes say that two pages have in common: exact, but not every file has any
    lie = _shifts(L)
    known = {}
    if lie:
        gx, gy = (_raster_of([lie[p][a] for p in lie], (L.w, L.h)[a]) for a in (0, 1))
        if gx and gy and len(set(zip(gx[0], gy[0]))) == len(lie):
            known = {index[p]: (c, r) for p, c, r in zip(lie, gx[0], gy[0])}
    ways = []
    for axis in (0, 1):
        meets = _meets(L, axis)
        exact = (gx, gy)[axis][1] if known else None
        px = L.px[axis]
        if exact:
            near = [M for M in meets if abs(M.step - exact * px) < 0.5 * RES]
            lo, hi = _edges_of(L, axis)
            first = min([x for x, w in lo if w != "paper"], default=0.0)
            last = max([x for x, w in hi if w != "paper"], default=float(L.on.shape[2 - axis]))
            over = max(0.0, last - first - exact * px)
            M = min(near, key=lambda q: (q.why != "border", abs(q.step - exact * px))) if near else None
            k = M.k if M else first + over / 2
            why = M.why if M else "strip in common" if over > RES else "print"
            meets = [Meet(k, k + exact * px, why, max(k, first), min(k + exact * px, last))]
        got = []
        for M in meets:
            llr, ends, starts = _evidence(L, axis, M)
            for i, a in known.items():                               # pages whose places are known: beside each other, or not
                for j, b in known.items():
                    if i != j:
                        d = b[0] - a[0], b[1] - a[1]
                        llr[i, j] = max(llr[i, j], 0) + 20.0 if d == ((1, 0), (0, 1))[axis] else -20.0
            v = _best_pairs(llr) * {"border": 1.0, "strip in common": 0.97, "print": 0.97, "paper": 0.97}.get(M.why, 0.85)
            got.append((v, M, llr, ends, starts))
        if not got:
            raise JoinError("nothing was found where its pages could meet")
        got.sort(key=lambda g: -g[0])
        ways.append(got[:4])
    names = page_names(L)
    best = None
    for vx, Mx, right, er, sr in ways[0]:
        for vy, My, below, eb, sb in ways[1]:
            out = ((er, sr), (eb, sb))
            grids = _grids(n, right, below, out, 6)
            tried = [(g[0] + 8.0, _grid(range(g[1], g[2]), g[3], g[4]), (g[1], g[2], g[3], g[4])) for g in grids[:1]]
            if names:
                got = _by_names(L, names, right, below, out)
                if got is not None:
                    tried.append((got[0] + 6.0 + 0.3 * len(names), got[1], "names"))        # names are strong evidence, but lines are stronger
            linked = _by_links(right, below)
            if len(linked) > 1:
                tried.append((_score(linked, right, below, out) - 4.0 - 1.5 * (n - len(linked)), linked, None))
            tried.sort(key=lambda t: -t[0])
            # as good as pages that lie as they like could be? If not, some may have been left out
            most = np.clip(right.max(axis=1), 0, None).sum() + np.clip(below.max(axis=1), 0, None).sum()
            if tried[0][0] < 0.9 * most or tried[0][2] is None:
                strong = np.flatnonzero((np.maximum(right.max(axis=1), right.max(axis=0)) > 2.5) | (np.maximum(below.max(axis=1), below.max(axis=0)) > 2.5))
                a, b = (int(strong[0]), int(strong[-1]) + 1) if len(strong) else (0, n)
                wide = {(g[3], g[4]) for g in grids}
                if known:
                    wide |= {(1 + max(c for c, _r in known.values()), "rows"), (1 + max(r for _c, r in known.values()), "columns")}
                cs = 1 + max(c for c, _r in linked) if linked else 1
                rs = 1 + max(r for _c, r in linked) if linked else 1
                wide |= {(cs, "rows"), (cs + 1, "rows"), (rs, "columns"), (rs + 1, "columns")}
                for cols, by in wide:
                    if b - a > 1 and 1 <= cols <= 30:
                        z, cells = _in_order(right, below, out, a, b, cols, by)
                        tried.append((z - 1.0, cells, None))
            if os.environ.get("PDFJOIN_SAY"):
                print("  %-28s %-28s %s" % (Mx.why + " %.1f" % (Mx.step / L.px[0]), My.why + " %.1f" % (My.step / L.px[1]),
                                            [(round(t[0], 1), len(t[1]), 1 + max(c for c, _r in t[1]), t[2]) for t in sorted(tried, key=lambda t: -t[0])[:4]]))
            for z, cells, order in tried:
                full = (1 + max(c for c, _r in cells)) * (1 + max(r for _c, r in cells))
                z -= 0.4 * (full - len(cells))                       # (nothing says where a part lies that touches no other: then close to it)
                z += 0.02 * (vx + vy)
                if Mx.why not in ("border", "strip in common", "print", "paper"):
                    z -= 3.0
                if My.why not in ("border", "strip in common", "print", "paper"):
                    z -= 3.0
                if best is None or z > best[0]:
                    best = (z, cells, order, Mx, My)
    z, cells, order, Mx, My = best
    named = order == "names"
    if named:                                                        # (rows or columns in order can be corrected by hand; pages that lie by name cannot)
        order = next(((a, a + n_, c, by) for by in ("rows", "columns") for a, n_ in [(min(cells.values()), len(cells))]
                      for c in [1 + max(q[0 if by == "rows" else 1] for q in cells)] if _grid(range(a, a + n_), c, by) == cells), None)
    if order is not None:
        first, last, cols, by = order
        order = (_say_pages(L.pages[first:last]), cols, by)
    # the step to a tenth of a mm: a printed border says it, else the lines on the slant do
    steps = []
    for axis, M in enumerate((Mx, My)):
        if not (known and (gx, gy)[axis][1]) and M.why not in ("border", "paper"):
            pairs = [(i, j) for (c, r), i in cells.items() for j in [cells.get((c + 1, r) if axis == 0 else (c, r + 1))] if j is not None]
            for _ in range(2):
                e = (_tune_strip if M.why == "strip in common" else _tune)(L, axis, M, pairs)
                if abs(e) < 1.5 * RES:
                    M = Meet(M.k, M.j + e, M.why, M.first, min(M.last, M.j + e))
        steps.append(M)
    Mx, My = steps
    how = Mx.why if Mx.why == My.why else "%s across, %s down" % (Mx.why, My.why)
    how = {"border": "to the border printed on each", "strip in common": "they repeat a strip of each other", "print": "to the edge of what is printed",
           "paper": "whole pages, edge to edge"}.get(how, how)
    P = Plan(L, {q: L.pages[i] for q, i in cells.items()}, (Mx.step / L.px[0], My.step / L.px[1]), (Mx.k / L.px[0], My.k / L.px[1]), how, order)
    P.measure()
    q = P.share()
    P.exact, P.named = bool(known), named
    if named:
        P.how += "; the pages lie by their names, A1, B2 ..."
    P.sure = bool(q is not None and q >= 0.8 and P.lines[1] >= 3 and z > 5 and (order is not None or named or P.parts < 2))
    if L.scan > len(L.pages) / 2:
        P.notes.append("The pages are pictures (scans): they can be shown and printed, but have no lines to edit.")
    P.notes += ["CHECK: " + q for q in check_square(L)]
    return P


def saved(P):
    """The plan as plain data, to be kept (library.py)."""
    return dict(cells=[[int(c), int(r), int(p)] for (c, r), p in sorted(P.cells.items())], step=[float(v) for v in P.step], start=[float(v) for v in P.start],
                order=list(P.order) if P.order else None)


def restore(path, kept, show=None):
    """The plan that saved() kept, on the same file. JoinError when its pages are others now."""
    L = Look(path, show)
    try:
        cells = {(int(c), int(r)): int(p) for c, r, p in kept["cells"]}
        step, start = [float(v) for v in kept["step"]], [float(v) for v in kept["start"]]
        order = (str(kept["order"][0]), int(kept["order"][1]), str(kept["order"][2])) if kept.get("order") else None
    except (KeyError, TypeError, ValueError, IndexError):
        raise JoinError("how it was joined cannot be read; join it again")
    if not cells or any(p not in L.pages for p in cells.values()) or len(step) != 2 or len(start) != 2:
        raise JoinError("this file has other pages than when it was joined; join it again")
    P = Plan(L, cells, step, start, "by hand", order).changed(step=step, start=start)
    P.how = "as you joined them before"
    return P


# ------------------------------------------------------------------ is it the right size?

SAID = re.compile(r"(\d+(?:[.,]\d+)?|\d+\s*/\s*\d+)\s*(cm|mm|in\b|inch(?:es)?|\"|\u201d|\u2033)", re.I)


def squares(path, pages=None, limit=400000):
    """[(page, x, y, side)] mm: the squares drawn with lines on the pages (a test square is one)."""
    import ctypes
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    pdf = pdfium.PdfDocument(path)
    out, seen = [], 0
    try:
        for i in range(len(pdf)) if pages is None else pages:
            page = pdf[i]
            h = page.get_size()[1]
            for ob in page.get_objects(filter=[raw.FPDF_PAGEOBJ_PATH], max_depth=4):
                n = raw.FPDFPath_CountSegments(ob)
                seen += 1
                if seen > limit:
                    return out
                if not 4 <= n <= 6:
                    continue
                pts = []
                x, y = ctypes.c_float(), ctypes.c_float()
                for q in range(n):
                    seg = raw.FPDFPath_GetPathSegment(ob, q)
                    if raw.FPDFPathSegment_GetType(seg) == raw.FPDF_SEGMENT_BEZIERTO:
                        pts = []
                        break
                    raw.FPDFPathSegment_GetPoint(seg, x, y)
                    pts.append((x.value, y.value))
                if len(pts) < 4:
                    continue
                m = ob.get_matrix()
                A = np.array([m.on_point(*p) for p in pts])
                up = getattr(ob, "container", None)
                while up is not None:                                # (a path in a form is placed by the form too)
                    m = up.get_matrix()
                    A = np.array([m.on_point(*p) for p in A])
                    up = getattr(up, "container", None)
                A *= MM
                a, b = np.ptp(A, axis=0)
                corners = {tuple(np.round((p - A.min(axis=0)) / max(a, b, 1e-6), 2)) for p in A}
                if min(a, b) >= 9.0 and abs(a - b) < 0.02 * a and corners <= {(0, 0), (1, 0), (0, 1), (1, 1)} and len(corners) == 4:
                    out.append((i, float(A[:, 0].min()), float(h * MM - A[:, 1].max()), float((a + b) / 2)))
            page.close()
    finally:
        pdf.close()
    return out


def check_square(L):
    """What is wrong with the size, in words: a square with its size written in it or beside it that is not so large. []: nothing is."""
    try:
        found = squares(L.src)
    except Exception:                                                # noqa: BLE001 - then nothing is said of it
        return []
    out = []
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(L.src)
    try:
        words = {}
        for i, x, y, side in found:
            if i not in words:
                words[i] = _page_words(pdf[i])
            said = []
            for text, tx, ty, th in words[i]:
                if x - 12 <= tx <= x + side + 12 and y - 12 <= ty <= y + side + 12:
                    for v, u in SAID.findall(text):
                        v = float(v.split("/")[0]) / float(v.split("/")[1]) if "/" in v else float(v.replace(",", "."))
                        said.append((v * {"cm": 10.0, "mm": 1.0}.get(u.lower(), 25.4), text))
            near = [q for q in said if 0.6 < q[0] / side < 1.67]
            if near and all(abs(q[0] / side - 1) > 0.006 for q in near):
                v, text = min(near, key=lambda q: abs(q[0] / side - 1))
                out.append('the square on page %d says "%s" but is %.1f mm: the file is %.1f %% %s than it should be' % (
                    i + 1, text[:40], side, abs(100 * side / v - 100), "smaller" if side < v else "larger"))
    finally:
        pdf.close()
    return out[:2]


# ------------------------------------------------------------------ the sheet

def write_pdf(P, out=None):
    """The joined sheet as a PDF of one page (bytes, or written to `out`): each page is put in place as it is, clipped to its
    window. Lines stay lines, layers stay layers."""
    import io
    from pypdf import PdfWriter
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject)
    w = PdfWriter(clone_from=P.look.src if isinstance(P.look.src, str) else io.BytesIO(P.look.src))
    W_, H_ = P.size()
    unit = max(1.0, math.ceil(10 * max(W_, H_) / MAX_SHEET) / 10)    # (a page may count in larger units than points)
    k = 1 / MM / unit
    names = DictionaryObject()
    body = ["q %.8f 0 0 %.8f 0 0 cm" % (1 / unit, 1 / unit)]
    for (c, r), p in sorted(P.cells.items(), key=lambda q: (q[0][1], q[0][0])):
        page = w.pages[p]
        box = [float(v) for v in page.cropbox]
        bx0, by0, bx1, by1 = min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])
        pw, ph = bx1 - bx0, by1 - by0
        turn = int(page.get("/Rotate", 0) or 0) % 360
        # the page's own coordinates -> as it is read, from its lower left (points)
        M = {0: (1, 0, 0, 1, -bx0, -by0), 90: (0, -1, 1, 0, -by0, bx1), 180: (-1, 0, 0, -1, bx1, by1), 270: (0, 1, -1, 0, by1, -bx0)}[turn]
        rh = pw if turn in (90, 270) else ph
        x0, y0, x1, y1 = P.window(c, r)
        at = c * P.step[0] / MM, (H_ - r * P.step[1]) / MM - rh      # where the page's lower left comes on the sheet
        form = DecodedStreamObject()
        content = page.get_contents()
        form.set_data(content.get_data() if content is not None else b"")
        form.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Form"),
                     NameObject("/BBox"): ArrayObject([FloatObject(v) for v in (bx0, by0, bx1, by1)]),
                     NameObject("/Matrix"): ArrayObject([FloatObject("%.6f" % v) for v in M]),
                     NameObject("/Resources"): page.get("/Resources", DictionaryObject())})
        name = "/P%d" % (p + 1)
        names[NameObject(name)] = w._add_object(form.flate_encode())
        body.append("q %.4f %.4f %.4f %.4f re W n 1 0 0 1 %.4f %.4f cm %s Do Q" % (
            at[0] + x0 / MM, at[1] + rh - y1 / MM, (x1 - x0) / MM, (y1 - y0) / MM, at[0], at[1], name))
    body.append("Q")
    sheet = w.add_blank_page(W_ * k, H_ * k)
    if unit > 1:
        sheet[NameObject("/UserUnit")] = FloatObject(unit)
    s = DecodedStreamObject()
    s.set_data("\n".join(body).encode())
    sheet[NameObject("/Contents")] = w._add_object(s)
    sheet[NameObject("/Resources")] = DictionaryObject({NameObject("/XObject"): names})
    for _ in range(len(w.pages) - 1):
        w.remove_page(0)
    root = w._root_object
    for key in ("/Outlines", "/PageLabels", "/AcroForm", "/Names", "/OpenAction", "/Dests"):       # (they speak of pages that are gone)
        if key in root:
            del root[key]
    root[NameObject("/PageLayout")] = NameObject("/SinglePage")
    root[NameObject("/ViewerPreferences")] = DictionaryObject({NameObject("/PrintScaling"): NameObject("/None")})
    w.compress_identical_objects(remove_unreferenced=True)
    buf = io.BytesIO()
    w.write(buf)
    data = buf.getvalue()
    if out is None:
        return data
    tmp = out + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return out


def picture(P, px_per_mm=1.0):
    """The sheet as the pages were looked at (uint8, 0 white, h x w), for the window: quick, not for tracing."""
    from PIL import Image
    W_, H_ = P.size()
    out = Image.new("L", (max(1, int(W_ * px_per_mm)), max(1, int(H_ * px_per_mm))), 0)
    for (c, r), p in P.cells.items():
        x0, y0, x1, y1 = P.window(c, r)
        a = P.look.ink[p]
        fx, fy = P.look.px
        part = Image.fromarray(a[int(round(y0 * fy)):int(round(y1 * fy)), int(round(x0 * fx)):int(round(x1 * fx))])
        ax, ay = (c * P.step[0] + x0) * px_per_mm, (r * P.step[1] + y0) * px_per_mm
        bx, by = (c * P.step[0] + x1) * px_per_mm, (r * P.step[1] + y1) * px_per_mm
        size = max(1, int(round(bx)) - int(round(ax))), max(1, int(round(by)) - int(round(ay)))
        out.paste(part.resize(size, Image.BOX), (int(round(ax)), int(round(ay))))
    return np.asarray(out)


def items(P, show=None, name=None):
    """[the sheet] for keystone.LiveModel. show: the layers to show (None: as they were when it was looked at)."""
    data = write_pdf(P)
    W_, H_ = P.size()
    res = min(pdfpattern.PX_PER_MM, (MAX_PIXELS / (W_ * H_)) ** 0.5)
    if show is not None:
        import io
        found = pdfpattern.layers(io.BytesIO(data))
        if found:
            data = pdfpattern.with_layers(io.BytesIO(data), show)
    arr, mpp = pdfpattern.render(data, 0, res)
    label = "%s, %d pages joined%s" % (name or os.path.splitext(os.path.basename(str(P.look.path)))[0], len(P.cells),
                                       (" (%s)" % ", ".join(show)) if show else "")
    return [(arr, mpp, (0, 0, arr.shape[1], arr.shape[0]), label)]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "--selftest":
        import pdfjoin_selftest
        return pdfjoin_selftest.main()
    ap = argparse.ArgumentParser(description="Join the pages of a print-at-home PDF pattern into one sheet.")
    ap.add_argument("pdf")
    ap.add_argument("--out", help="write the sheet to this PDF")
    ap.add_argument("--pages", help="the pattern pages in their order, e.g. 3-32; 0 for an empty place (default: worked out)")
    ap.add_argument("--cols", type=int, help="pages in a row (with --by columns: in a column)")
    ap.add_argument("--by", choices=("rows", "columns"), help="how the pages are counted")
    ap.add_argument("--step", help="mm that each page adds, WxH")
    ap.add_argument("--start", help="mm from the page's left and top edge to where it is used, X,Y")
    ap.add_argument("--layer", action="append", help="show only this layer (again for more)")
    args = ap.parse_args(argv)
    two = lambda t, by: tuple(float(v) for v in re.split("[%s]" % by, t)) if t else None
    try:
        P = propose(args.pdf, args.layer)
        if args.pages or args.cols or args.by or args.step or args.start:
            P = P.changed(args.pages, args.cols, args.by, two(args.step, "xX"), two(args.start, ","))
        for line in P.words():
            print(line)
        for r in range(P.rows):
            print("  " + " ".join("%4s" % (P.cells[c, r] + 1 if (c, r) in P.cells else ".") for c in range(P.cols)))
        if args.out:
            write_pdf(P, args.out)
            print("wrote %s" % args.out)
    except (JoinError, OSError, ValueError) as ex:
        print("ERROR: %s" % ex)
        return 1
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
