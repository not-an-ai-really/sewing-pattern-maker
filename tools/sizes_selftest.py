"""sizes_selftest.py - the size layers, rendered one by one and compared with each size's own pieces (python tools\\sizes.py --selftest)."""
import io
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import fit
import pdfpattern
import sizes

bad = []
count = 0


def check(ok, words):
    global count
    count += 1
    print("  [%s] %s" % ("PASS" if ok else "FAIL", words))
    if not ok:
        bad.append(words)


def lit(path, show, page=0, px=2.0):
    """The page with only these layers on: (lit pixels, mm per pixel)."""
    arr, mpp = pdfpattern.render(pdfpattern.with_layers(path, show) if show is not None else path, page, px)
    return arr[:, :, 0] > 90, mpp


def on_line(img, mpp, P, at):
    """The share of a closed line's points that are lit within 0.7 mm."""
    P = np.asarray(P, float) + at
    D = np.roll(P, -1, axis=0) - P
    pts = np.vstack([p + d * np.linspace(0, 1, max(2, int(np.hypot(*d) / 2)), endpoint=False)[:, None] for p, d in zip(P, D)])
    r = max(1, int(round(0.7 / mpp)))
    c = (pts / mpp).astype(int)
    hit = np.zeros(len(c), bool)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            x, y = np.clip(c[:, 0] + dx, 0, img.shape[1] - 1), np.clip(c[:, 1] + dy, 0, img.shape[0] - 1)
            hit |= img[y, x]
    return float(hit.mean())


def main():
    names = ["S", "M", "L", "XL"]
    made, left = sizes.draft("tee", sizes.bodies("men", names, 1780))
    check([n for n, _ in made] == names and not left, "the T-shirt is drafted in four sizes")
    N, notes = sizes.nests(made)
    fold = max(abs((np.asarray(pc.fold[0][0], float) + off)[0] - (np.asarray(t.sizes[0][1].fold[0][0], float) + t.sizes[0][2])[0])
               for t in N for _s, pc, off in t.sizes if pc.fold and "BACK" in t.name)
    wide = [[pc.bbox[1] - pc.bbox[0] for _s, pc, _o in t.sizes] for t in N if "SLEEVE" not in t.name]
    check(len(N) == len(made[0][1].pieces) and fold < 1e-6 and all(a < b for w in wide for a, b in zip(w, w[1:])),
          "each piece is there in every size, on one fold line, each size wider than the one before")
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "sheet.pdf")
        r = sizes.write(made, p)
        found = pdfpattern.layers(p)
        check(found == [q for n in names for q in ((sizes.layer_name(n), True), (sizes.stitch_name(n), False))],
              "the PDF has a layer for each size and one for its stitching line, that one hidden at first")
        w, h = pdfpattern.page_sizes(p)[0][:2]
        check(abs(w - r["sheet"][0]) < 0.1 and abs(h - r["sheet"][1]) < 0.1, "one page of the size of the sheet, %.0f x %.0f mm" % (w, h))
        low, other, stitched = [], [], []
        for n in ("S", "XL"):                                  # its own lines are there in full, another size's are not
            img, mpp = lit(p, [sizes.layer_name(n)])
            both, _m = lit(p, [sizes.layer_name(n), sizes.stitch_name(n)])
            for t, dx, dy in r["placed"]:
                if isinstance(t, sizes._Box):
                    continue
                for s, pc, off in t.sizes:
                    if s == n:
                        low.append(on_line(img, mpp, pc.cutline, off + [dx, dy]))
                        stitched.append(on_line(both, mpp, pc.seam, off + [dx, dy]) - on_line(img, mpp, pc.seam, off + [dx, dy]))
                    elif s == "L" and "SLEEVE" in t.name:
                        other.append(on_line(img, mpp, pc.cutline, off + [dx, dy]))
        # (the dashes of XL leave a quarter of its line open)
        check(min(low) > 0.6 and max(other) < 0.35 and min(stitched) > 0.25,
              "with one size shown: its cut lines are at true size (%.0f%% lit at least), another's are gone, its stitching line comes with its own layer" % (100 * min(low)))
        img, mpp = lit(p, [])
        box = next((dx, dy) for t, dx, dy in r["placed"] if isinstance(t, sizes._Box))
        sq = [(dx_, dy_) for dx_, dy_ in ((0, 0), (100, 0), (100, 100), (0, 100))]
        tops = [y for y in np.arange(box[1] + 15, box[1] + 60, 0.5) if on_line(img, mpp, sq, [box[0] + 4, y]) > 0.98]
        check(len(tops) >= 1, "the 100 mm square measures 100 mm, whatever is shown")

        # pages for home: joined again by pdfjoin they are the sheet
        import pdfjoin
        a4 = os.path.join(td, "a4.pdf")
        q = sizes.write(made, a4, "a4")
        cols, rows, full = q["grid"]
        pages = pdfpattern.page_sizes(a4)
        check(len(pages) == q["pages"] == len(full) + 1 and all(abs(g[0] - 210) < 0.1 and abs(g[1] - 297) < 0.1 for g in pages),
              "A4: a cover and %d pages, %d places without anything on them left out" % (len(full), cols * rows - len(full)))
        inked = sorted(full, key=lambda v: (v[1], v[0]))
        nr = {v: i + 2 for i, v in enumerate(inked)}
        order = [nr.get((c, r_), 0) for r_ in range(rows) for c in range(cols)]
        P = pdfjoin.propose(a4)
        if P.cells and (P.cols, P.rows) == (cols, rows):
            check(np.allclose(P.step, (190, 277), atol=0.1), "the projector page finds by itself how these pages go together")
        P = P.changed(",".join(map(str, order)), cols, "rows", (190.0, 277.0), (10.0, 10.0))
        data = pdfjoin.write_pdf(P)
        img, mpp = lit(io.BytesIO(data), [sizes.layer_name("S")])
        got = [on_line(img, mpp, pc.cutline, off + [dx + 10, dy + 10]) for t, dx, dy in q["placed"] for s, pc, off in t.sizes if s == "S"]
        check(min(got) > 0.98, "its pages joined again show size S whole, across every join (%.1f%% at least)" % (100 * min(got)))
        us = os.path.join(td, "us.pdf")
        q = sizes.write(made[:2], us, "letter")
        check(all(abs(g[0] - 215.9) < 0.1 and abs(g[1] - 279.4) < 0.1 for g in pdfpattern.page_sizes(us)), "Letter pages for two of them")

        # every garment, for both tables; and no words that a PDF cannot hold
        from garments import BUILDERS
        import wardrobe as W
        lost = []
        for g in BUILDERS:
            kind = "women" if W.has_womens([g]) else "men"
            who = sizes.bodies(kind, [["S", "L"], ["US 6", "US 12"]][kind == "women"], 1700)
            try:
                m2, b2 = sizes.draft(g, who)
                sizes.write(m2, os.path.join(td, "x.pdf"))
                lost += ["%s %s: %s" % ((g,) + b) for b in b2]
            except (ValueError, RuntimeError) as ex:
                lost.append("%s: %s" % (g, ex))
        check(not lost, "all %d garments in two sizes%s" % (len(BUILDERS), "" if not lost else ": " + "; ".join(lost)))
        long_ = os.path.join(td, "long.pdf")
        c2, _b = sizes.draft("work_coat", sizes.bodies("men", names, 1900))
        q = sizes.write(c2, long_, width=700)
        size = pdfpattern.page_sizes(long_)[0]
        check(abs(size[1] - q["sheet"][1]) < 1.0, "a long sheet (%.1f m) keeps its size" % (size[1] / 1000))

    # the design of a person, without their body or their corrections; people instead of sizes; what cannot be
    like = dict(fit.standard_body("men", "3XL", 1900), fit={"tee": "relaxed"}, adjust={"shoulder_slope": 12.0})
    loose, _b = sizes.draft("tee", sizes.bodies("men", ["M"], 1780), like)
    check(loose[0][1].fit_style == "relaxed" and loose[0][1].body["chest"] == 990 and not any((loose[0][1].adjust or {}).values()),
          "a person's fit style goes along, their body and corrections do not")
    for args, words in (((("men", ["US 8"], 1780)), "there is no size US 8 for men"),):
        try:
            sizes.bodies(*args)
            said = ""
        except sizes.SizeError as ex:
            said = str(ex)
        check(words in said, "refused with words: %s" % said)
    broken = [("M", sizes.bodies("men", ["M"], 1780)[0][1]), ("odd", dict(fit.standard_body("men", "M", 1780), chest=300.0))]
    some, left = sizes.draft("tee", broken)
    check(len(some) == 1 and left[0][0] == "odd" and left[0][1], "a size that cannot be drafted is left out and said (%s)" % left[0][1][:60])
    print("SIZE LAYERS %s (%d checks)" % ("FAIL: %d" % len(bad) if bad else "PASS", count))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
