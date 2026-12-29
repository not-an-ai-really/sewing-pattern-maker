#!/usr/bin/env python3
"""Regression checks for vector edits and saved free-form replay."""

from pathlib import Path
import unittest

import numpy as np

import freeform as ff
import freeform_edit as edit
import pattern_doc as doc
import wardrobe


MODELS = Path(__file__).resolve().parents[1] / "models"
BODIES = ("womens_sample.json", "mens_sample.json")


def rectangle(name, x=0, width=200, height=100):
    return ff.new_piece(name, [[x, 0], [x + width, 0], [x + width, height], [x, height]],
                        edges=["top", "right", "hem", "left"])


def replay(state, measurements, kind="custom"):
    saved = doc.from_json(doc.to_json(state))
    return wardrobe.build_garment(kind, {"design": {kind: {"options": {}, "freeform": saved}}}, measurements)


class FreeformChecks(unittest.TestCase):
    def valid_piece(self, piece):
        self.assertEqual(doc.validate_piece(piece), [], piece["name"])

    def valid_garment(self, garment):
        common = doc.from_json(doc.to_json(doc.garment_to_doc(garment)))
        self.assertEqual(doc.validate_garment(common), [])

    def test_drawn_piece(self):
        original = rectangle("PANEL")
        state = ff.add_piece(ff.empty(), original)
        steps = (
            ("curve_segment", {"index": 0, "bend": 20}, 4),
            ("add_anchor", {"index": 0, "t": 0.5}, 5),
            ("delete_anchor", {"index": 1}, 4),
            ("smooth_anchor", {"index": 0}, 4),
            ("move_anchor", {"index": 0, "xy": [-10, -10]}, 4),
        )
        for action, params, count in steps:
            with self.subTest(action=action):
                state = ff.edit_piece(state, "PANEL", action, **params)
                piece = ff.piece(state, "PANEL")
                self.valid_piece(piece)
                self.assertEqual(len(edit.anchors(piece)), count)
                if action == "curve_segment":
                    self.assertEqual(piece["path"]["segments"][0]["kind"], "cubic")
                    top = [sa for edge, sa in zip(piece["edges"], piece["sa"]) if edge == "top"]
                    self.assertGreater(len(top), 1)
                    self.assertEqual(set(top), {10.0})

        self.assertEqual(edit.anchors(piece)[0], [-10, -10])
        for make, name in ((ff.mirror_piece, "PANEL MIRROR"), (ff.duplicate_piece, "PANEL COPY")):
            with self.subTest(copy=name):
                made = make(state, "PANEL")
                self.assertEqual([p["name"] for p in made["pieces"]], ["PANEL", name])
                self.assertEqual(ff.piece(made, "PANEL"), piece)
                created = ff.piece(made, name)
                self.valid_piece(created)
                self.assertNotEqual(created["id"], piece["id"])
                self.assertNotEqual(created["seam"], piece["seam"])

        left, right = edit.split_doc(piece, at=100)
        for half in (left, right):
            self.valid_piece(half)
            self.assertIn("split", half["edges"])
        joined = edit.join_docs(left, right, "split", "split")
        self.valid_piece(joined)
        self.assertNotIn("split", joined["edges"])
        # (a curve that is cut is drawn from other points of itself: the same line to the drawing tolerance)
        self.assertAlmostEqual(abs(doc.signed_area(joined["seam"])) / abs(doc.signed_area(piece["seam"])), 1, delta=5e-4)

    def test_imported_piece_operations(self):
        for body in BODIES:
            with self.subTest(body=body):
                raw, measurements = wardrobe.load_measurements(str(MODELS / body))
                blouse = wardrobe.build_garment("blouse", raw, measurements)
                front = next(piece for piece in blouse.pieces if piece.name == "FRONT")
                imported = doc.piece_to_doc(front)
                imported.update(id="I1", name="IMPORTED FRONT", custom=True)
                self.valid_piece(imported)
                name = imported["name"]
                state = ff.add_piece(ff.empty(), imported)
                self.assertEqual(len(replay(state, measurements).pieces[0].seam), len(front.seam))

                edits = (
                    ("add_anchor", {"index": 0, "t": 0.5}),
                    ("delete_anchor", {"index": 1}),
                    ("move_anchor", {"index": 1, "xy": imported["seam"][1]}),
                    ("smooth_anchor", {"index": 1}),
                    ("corner_anchor", {"index": 1}),
                    ("curve_segment", {"index": 0, "bend": 10}),
                    ("smooth_outline", {}),
                )
                for action, params in edits:
                    state = ff.edit_piece(state, name, action, **params)
                    piece = ff.piece(state, name)
                    self.assertEqual(doc.validate_piece(piece), [], action)
                self.assertTrue(all(s["kind"] == "cubic" for s in piece["path"]["segments"]))
                fold = piece["fold"][0]
                midpoint = np.mean([fold["a"], fold["b"]], axis=0)
                self.assertLess(doc.dist_to_closed(piece["seam"], midpoint), 0.01)
                edge = next(e for e in imported["edges"] if e)
                operations = (
                    (ff.slash_spread, {"axis": 0, "at": 0, "amount": 10, "width": 50}),
                    (ff.lengthen_shorten, {"at": 0, "amount": 10, "axis": 1, "width": 40}),
                    (ff.flare, {"edge": edge, "amount": 20}),
                    (ff.gather, {"edge": edge, "amount": 20}),
                )
                baseline = doc.piece_to_doc(replay(state, measurements).pieces[0])
                for operation, params in operations:
                    with self.subTest(operation=operation.__name__):
                        garment = replay(operation(state, name, **params), measurements)
                        self.assertEqual([p.name for p in garment.pieces], [name])
                        self.valid_garment(garment)
                        changed = doc.piece_to_doc(garment.pieces[0])
                        self.assertEqual(changed["id"], baseline["id"])
                        self.assertNotEqual(changed["seam"], baseline["seam"], garment.design_notes)

                x = np.asarray(piece["seam"])[:, 0]
                # A line through the armhole can intersect the outline four times.
                cut = x.min() + 0.4 * np.ptp(x)
                split_state = ff.split_piece(state, name, at=cut)
                split = replay(split_state, measurements)
                left, right = name + " A", name + " B"
                self.assertEqual([p.name for p in split.pieces], [left, right], split.design_notes)
                self.valid_garment(split)
                self.assertTrue(all(p.edge_len("split") > 0 for p in split.pieces))
                folded, separate = sorted(split.pieces, key=lambda p: not p.fold)
                self.assertEqual(len(folded.fold), 1)
                self.assertEqual(folded.cuts, [("self", 1, "fold")])
                self.assertFalse(separate.fold)
                self.assertEqual(separate.cuts, [("self", 2, "pair")])
                joined = replay(ff.join_pieces(split_state, left, "split", right, "split"), measurements)
                self.assertEqual([p.name for p in joined.pieces], [left + " + " + right], joined.design_notes)
                self.valid_garment(joined)
                self.assertNotIn("split", joined.pieces[0].edges)
                self.assertEqual(joined.pieces[0].cuts, front.cuts)

                if body == BODIES[0]:
                    through_armhole = (x.min() + x.max()) / 2
                    with self.assertRaises(ValueError):
                        edit.split_doc(piece, at=through_armhole)
                    rejected = replay(ff.split_piece(state, name, at=through_armhole), measurements)
                    self.assertEqual([p.name for p in rejected.pieces], [name])
                    self.assertEqual(doc.piece_to_doc(rejected.pieces[0])["seam"], baseline["seam"])

                drafted = replay(ff.slash_spread(ff.empty(), "FRONT", at=0, amount=20, width=100),
                                 measurements, kind="blouse")
                spread = next(p for p in drafted.pieces if p.name == "FRONT")
                self.assertNotEqual(doc.piece_to_doc(spread)["seam"], imported["seam"], drafted.design_notes)
                self.valid_piece(doc.piece_to_doc(spread))

                cut = (front.bbox[0] + front.bbox[1]) / 2
                state = ff.split_piece(ff.empty(), "FRONT", at=cut)
                drafted = replay(state, measurements, kind="blouse")
                names = {p.name for p in drafted.pieces}
                self.assertTrue({"FRONT A", "FRONT B", "FRONT FACING"} <= names, drafted.design_notes)
                self.assertNotIn("FRONT", names)

    @staticmethod
    def lengths(piece):
        out = {}
        P = np.asarray(piece["seam"], float)
        for p, q, edge in zip(P, np.roll(P, -1, axis=0), piece["edges"]):
            out[edge] = out.get(edge, 0.0) + float(np.hypot(*(q - p)))
        return out

    def test_point_added_on_a_curve(self):
        piece = edit.curve_segment(rectangle("PANEL"), 0, bend=30)
        for t in (0.2, 0.5, 0.85):
            with self.subTest(t=t):
                more = edit.add_anchor(piece, 0, t)
                want = edit._curve_at(piece["path"]["segments"][0], [0, 0], [200, 0], [t])[0]
                np.testing.assert_allclose(edit.anchors(more)[1], want, atol=1e-6)
                self.assertAlmostEqual(abs(doc.signed_area(more["seam"])), abs(doc.signed_area(piece["seam"])), delta=8)

    def test_hinge_by_hand(self):
        piece = rectangle("PANEL")                                   # 200 x 100: cut from the middle of the hem up to the top edge
        piece = dict(piece, notches=[dict(at=[180, 100], letter="A", double=False), dict(at=[20, 100], letter="B", double=False)],
                     lines=[dict(points=[[10, 60], [190, 60]], style="mark")], buttons=[dict(at=[150, 50], r=5)],
                     texts=[dict(at=[50, 50], text="here", size=10, rot=0)], grain=dict(a=[40, 20], b=[40, 80]))
        new = edit.hinge_doc(piece, [100, 100], [100, 0], 30)
        self.valid_piece(new)
        before, after = self.lengths(piece), self.lengths(new)
        for edge in ("top", "right", "left"):
            self.assertAlmostEqual(after[edge], before[edge], places=3, msg=edge)
        self.assertAlmostEqual(after["hem"], before["hem"] + 30, places=3)
        self.assertAlmostEqual(abs(doc.signed_area(new["seam"])) - 20000, 0.5 * 30 * np.sqrt(100 ** 2 - 15 ** 2), places=1)
        # the side with the grain stays where it was, the other one turns about the hinge with what is on it
        self.assertEqual(new["grain"], doc.normalize_piece(piece)["grain"])
        at = {q["letter"]: np.array(q["at"]) for q in new["notches"]}
        np.testing.assert_allclose(at["B"], [20, 100])
        self.assertAlmostEqual(float(np.hypot(*(at["A"] - [100, 0]))), float(np.hypot(80, 100)), places=4)
        self.assertGreater(at["A"][0], 180)
        self.assertLess(doc.dist_to_closed(new["seam"], at["A"]), 0.01)
        self.assertAlmostEqual(float(np.hypot(*(np.array(new["buttons"][0]["at"]) - [100, 0]))), float(np.hypot(50, 50)), places=4)
        self.assertEqual(len(new["lines"]), 1)
        self.assertEqual(len(new["lines"][0]["points"]), 4)               # it goes on across the opening
        # on the fold: the side on the fold stays
        fold = dict(piece, fold=[dict(a=[200, 0], b=[200, 100])], cuts=[dict(fabric="self", count=1, how="fold")])
        new = edit.hinge_doc(fold, [100, 100], [100, 0], 30)
        self.assertEqual(new["fold"], doc.normalize_piece(fold)["fold"])
        self.assertLess(np.asarray(new["seam"])[:, 0].min(), -10)
        for a, b, amount, words in (([100, 100], [100, 0], 0, "more than 0"), ([100, 100], [100, 0], -5, "dart"), ([100, 100], [100, 0], 150, "cannot open"),
                                    ([300, 0], [300, 50], 10, "does not cross"), ([0, 5], [5, 0], 2, "shorter than")):
            with self.subTest(words=words), self.assertRaisesRegex(ValueError, words):
                edit.hinge_doc(piece, a, b, amount)
        with self.assertRaisesRegex(ValueError, "fold"):
            edit.hinge_doc(fold, [0, 50], [200, 50], 10)
        dart = dict(piece, lines=[dict(points=[[80, 100], [100, 40], [120, 100]], style="dart")])
        with self.assertRaisesRegex(ValueError, "dart"):
            edit.hinge_doc(dart, [90, 100], [110, 0], 10)

    def test_split_keeps_marks(self):
        piece = edit.curve_segment(rectangle("PANEL"), 0, bend=30)
        piece = dict(piece, notches=[dict(at=[180, 100], letter="A", double=False), dict(at=[20, 100], letter="B", double=False)],
                     lines=[dict(points=[[10, 60], [190, 60]], style="mark"), dict(points=[[150, 100], [160, 70], [170, 100]], style="dart")],
                     buttons=[dict(at=[150, 50], r=5)], holes=[dict(a=[20, 40], b=[40, 40])], texts=[dict(at=[50, 50], text="here", size=10, rot=0)],
                     grain=dict(a=[40, 20], b=[40, 80]))
        said = []
        a, b = edit.split_doc(piece, line=[[60, 110], [140, -40]], said=said)      # slanted: from the hem up to the curved top
        for half in (a, b):
            self.valid_piece(half)
            self.assertTrue(any(s["kind"] == "cubic" for s in half["path"]["segments"]), "the curve stays one")
            self.assertGreater(min(edit._deep(half["seam"], half["grain"][k]) for k in "ab"), 1.0)
            self.assertGreater(edit._deep(half["seam"], half["label_at"]), 5)
            (new,) = [q["at"] for q in half["notches"] if q["letter"] is None]
            self.assertLess(doc.dist_to_closed(half["seam"], new), 0.01)
        self.assertEqual(said, [])
        self.assertAlmostEqual(self.lengths(a)["split"], self.lengths(b)["split"], places=4)
        self.assertEqual([[q["letter"] for q in h["notches"] if q["letter"]] for h in (a, b)], [["B"], ["A"]])
        self.assertEqual([len(h["buttons"]) for h in (a, b)], [0, 1])
        self.assertEqual([len(h["holes"]) for h in (a, b)], [1, 0])
        self.assertEqual([[q["style"] for q in h["lines"]] for h in (a, b)], [["mark"], ["mark", "dart"]])
        self.assertEqual([len(h["texts"]) for h in (a, b)], [1, 0])
        whole = edit.join_docs(a, b, "split", "split")
        self.valid_piece(whole)
        self.assertEqual(sorted(q["letter"] for q in whole["notches"]), ["A", "B"])       # those of the seam that is gone went with it
        self.assertEqual((len(whole["buttons"]), len(whole["holes"]), len(whole["texts"])), (1, 1, 1))
        for q, r in ((whole["buttons"][0]["at"], [150, 50]), (whole["holes"][0]["a"], [20, 40])):
            np.testing.assert_allclose(q, r, atol=0.05)
        said = []
        edit.split_doc(piece, line=[[160, 110], [160, -40]], said=said)
        self.assertTrue(any("dart" in s for s in said), said)

    def test_cut_lines_on_garments(self):
        """A slanted cut and a hinge on drafted pieces and an imported one, for both bodies, saved and replayed."""
        for body in BODIES:
            raw, m = wardrobe.load_measurements(str(MODELS / body))
            for kind, name, edge in (("skirt", "FRONT AND BACK", "hem"), ("tee", "BACK", "hem"), ("custom", "IMPORTED", "hem")):
                with self.subTest(body=body, piece=kind + " " + name):
                    if kind == "custom":
                        got = doc.piece_to_doc(next(p for p in wardrobe.build_garment("tee", raw, m).pieces if p.name == "SLEEVE"))
                        got.update(id="I1", name=name, custom=True)
                        base = ff.add_piece(ff.empty(), got)
                    else:
                        base = ff.empty()
                    pc = next(p for p in replay(base, m, kind).pieces if p.name == name)
                    old = doc.piece_to_doc(pc)
                    P = np.asarray(old["seam"])
                    (x0, y0), (x1, y1) = P.min(axis=0), P.max(axis=0)
                    line = [[x0 + 0.55 * (x1 - x0), y1 + 5], [x0 + 0.65 * (x1 - x0), y0 - 5]]
                    state = ff.hinge_spread(base, name, line, 40)
                    made = replay(state, m, kind)
                    new = doc.piece_to_doc(next(p for p in made.pieces if p.name == name))
                    self.valid_piece(new)
                    before, after = self.lengths(old), self.lengths(new)
                    grown = {k: after[k] - before[k] for k in before if abs(after[k] - before[k]) > 0.2}
                    self.assertEqual(list(grown), [edge], (grown, made.design_notes))
                    self.assertAlmostEqual(grown[edge], 40, delta=0.2)
                    self.assertEqual(len(new["notches"]), len(old["notches"]))
                    self.assertEqual(new["fold"], old["fold"])
                    state = ff.split_piece(base, name, line=line)
                    made = replay(state, m, kind)
                    halves = [doc.piece_to_doc(p) for p in made.pieces if p.name in (name + " A", name + " B")]
                    self.assertEqual(len(halves), 2, made.design_notes)
                    self.assertAlmostEqual(sum(abs(doc.signed_area(h["seam"])) for h in halves), abs(doc.signed_area(old["seam"])), delta=1.0)
                    letters = [sorted(str(q["letter"]) for q in h["notches"]) for h in halves]
                    new = (set(letters[0]) & set(letters[1])) - {str(q["letter"]) for q in old["notches"]}
                    self.assertEqual(len(new), 1, letters)                             # one letter of its own for the new seam
                    self.assertEqual(sorted(letters[0] + letters[1]), sorted([str(q["letter"]) for q in old["notches"]] + 2 * list(new)))
                    self.assertAlmostEqual(*(self.lengths(h)["split"] for h in halves), places=2)
                    # parallel, but at an angle: everything beyond the line moves by the amount, along its normal
                    tilt = [[x0 - 5, y0 + 0.5 * (y1 - y0)], [x1 + 5, y0 + 0.5 * (y1 - y0) + 0.0001]]
                    longer = next(p for p in replay(ff.lengthen_shorten(base, name, amount=25, width=10, line=tilt), m, kind).pieces if p.name == name)
                    self.assertAlmostEqual(np.asarray(longer.seam)[:, 1].max() - y1, 25, delta=0.1)

    def test_a_stretch_of_an_edge(self):
        """Only a part of an edge is sewn: a pocket's top on the middle of a wider piece."""
        import assemble3d
        for body in BODIES:
            _raw, m = wardrobe.load_measurements(str(MODELS / body))
            for bend in (0, 25):
                with self.subTest(body=body, bend=bend):
                    state = ff.add_piece(ff.add_piece(ff.empty(), dict(rectangle("WIDE", 0, 300, 200), place="front")), dict(rectangle("FLAP", 400, 120, 80), place="front"))
                    if bend:
                        state = ff.edit_piece(state, "WIDE", "curve_segment", index=2, bend=bend)
                    was = ff.piece(state, "WIDE")
                    length, P, before = edit.edge_run(was, "hem")
                    self.assertEqual(before, "right")
                    self.assertGreaterEqual(length, 299.9)
                    new = ff.add_seam(state, "WIDE", "hem", "FLAP", "top", a_stretch=(90, 210))
                    wide = ff.piece(new, "WIDE")
                    self.valid_piece(wide)
                    self.assertEqual(new["seams"][0]["a"]["edge"], "hem part")
                    self.assertAlmostEqual(edit.edge_run(wide, "hem part")[0], 120, delta=0.3)
                    self.assertAlmostEqual(abs(doc.signed_area(wide["seam"])), abs(doc.signed_area(was["seam"])), delta=0.05 * 300)     # the outline stays (a curve is drawn to 0.05 mm)
                    ends = edit.edge_run(was, "hem", 90, 210)[1]
                    for got, want in zip(edit.edge_run(wide, "hem part")[1][[0, -1]], ends[[0, -1]]):
                        self.assertLess(np.hypot(*(got - want)), 0.3)
                    made = replay(new, m)
                    self.assertEqual(made.design_notes, [])
                    g = assemble3d.seam_graph(made)
                    self.assertEqual(g.errors, [])
                    self.assertEqual(len(g.seams), 1)
                    self.assertAlmostEqual(max(u for u, _v in g.seams[0].points) - min(u for u, _v in g.seams[0].points), 120, delta=0.5)
                    self.assertTrue(any("hem part" in str(s) or "WIDE" in str(s).upper() for s in made.steps))
                    # the same part is refused twice, a part of a sewn edge too, and what is not on the edge
                    more = ff.add_piece(new, dict(rectangle("OTHER", 600, 60, 60), place="front"))
                    for a_edge, part, why in (("hem part", (10, 60), "sewn already"), ("left", (-20, 60), "must lie on"), ("left", (50, 55), "at least 10 mm"), ("left", (100, 400), "must lie on")):
                        with self.assertRaisesRegex(ValueError, why):
                            ff.add_seam(more, "WIDE", a_edge, "OTHER", "top", a_stretch=part)
                    again = ff.add_seam(more, "WIDE", "hem", "OTHER", "top", a_stretch=(5, 65))                                  # the rest can be sewn too
                    self.assertEqual(again["seams"][-1]["a"]["edge"], "hem part 2")
        with self.assertRaisesRegex(ValueError, "whole of it"):
            ff.name_stretch(ff.empty(), "FRONT", "side", 0, 50)

    def test_notches_and_layers_in_3d(self):
        import assemble3d
        raw, m = wardrobe.load_measurements(str(MODELS / BODIES[0]))
        both = [dict(fabric="self", count=1, how="single"), dict(fabric="lining", count=1, how="single")]

        def seams(a, b, cuts=both[:1], fixed=False, **kw):
            state = ff.empty()
            for name, notches, place in (("FRONT", a, "front"), ("BACK", b, "back")):
                state = ff.add_piece(state, dict(rectangle(name, 0, 300, 500), id=name[0] + "1", custom=True, cuts=cuts, place=place,
                                                 notches=[dict(at=[300 if name == "FRONT" else 0, y], letter=c, double=False) for y, c in notches]))
            state = ff.add_seam(state, "FRONT", "right", "BACK", "left", **kw)
            if fixed:
                state = ff.materialize_steps(replay(state, m), state, m)
                self.assertNotIn("Match", str(state["steps"]) if not kw.get("match") else "")
            made = replay(state, m)
            g = assemble3d.seam_graph(made)
            self.assertEqual(g.errors, [])
            return made, [(s.sides[0].run.inst.layer, [round(float(u)) for u, _v in s.points], [round(float(v)) for _u, v in s.points]) for s in g.seams]
        for fixed in (False, True):
            with self.subTest(steps="edited" if fixed else "made"):
                made, got = seams([(150, None), (320, None)], [(155, None), (325, None)], fixed=fixed)
                self.assertEqual(len(got), 1)                                          # notches without letters meet, each with its own
                self.assertEqual(sorted(abs(u - v) for u, v in zip(*got[0][1:])), [0, 0, 5, 5])
                self.assertEqual([[q[1] for q in pc.notches] for pc in made.pieces], [["A", "B"], ["A", "B"]])
                self.assertIn("A, B notches", " ".join(made.steps[0]["body"]))
                made, got = seams([(150, None)], [(300, None)], fixed=fixed)           # too far apart: nothing is guessed
                self.assertEqual(([q[1] for pc in made.pieces for q in pc.notches], len(got[0][1])), ([None, None], 2))
                self.assertEqual([q[0] for q in seams([], [], both, fixed)[1]], ["shell", "lining"])
                self.assertEqual([q[0] for q in seams([], [], both, fixed, role="lining")[1]], ["lining"])
                self.assertEqual([q[0] for q in seams([], [], both, fixed, role="shell")[1]], ["shell"])
                made, got = seams([(150, "A")], [(150, "B")], fixed=fixed, match=["A"], role="lining")
                self.assertTrue(any("Notch A" in n and "BACK" in n.upper() for n in made.design_notes), made.design_notes)
                self.assertTrue(any("not cut in it" in n for n in made.design_notes), made.design_notes)

    def test_remove_join_operand(self):
        _, measurements = wardrobe.load_measurements(str(MODELS / BODIES[0]))
        state = ff.add_piece(ff.empty(), rectangle("A"))
        state = ff.add_piece(state, rectangle("B", x=200))
        state = ff.join_pieces(state, "A", "right", "B", "left")
        joined = replay(state, measurements)
        self.assertEqual([p.name for p in joined.pieces], ["A + B"])
        self.valid_garment(joined)

        state = ff.remove_piece(state, "A")
        self.assertEqual(state["ops"], [])
        remaining = replay(state, measurements)
        self.assertEqual([p.name for p in remaining.pieces], ["B"])
        self.valid_garment(remaining)

    def test_materialized_step_replay(self):
        _, measurements = wardrobe.load_measurements(str(MODELS / BODIES[0]))
        state = ff.add_piece(ff.empty(), rectangle("FRONT"))
        state = ff.add_piece(state, rectangle("BACK"))
        state = ff.add_seam(state, "FRONT", "left", "BACK", "left", title="Side")
        garment = replay(state, measurements)
        side = doc.garment_to_doc(garment)["steps"][0]
        self.assertEqual(side["title"], "Side")
        state = ff.materialize_steps(garment, state, measurements)
        self.assertTrue(state["steps_complete"])
        self.assertEqual([step["title"] for step in state["steps"]], ["Side", "Hem"])
        state = ff.move_step(state, 0, 1)
        state = ff.edit_step(state, 0, title="Finish edges first", body=["Finish the edges now."])
        self.assertTrue(ff.clean(state)["steps_complete"])

        garment = replay(state, measurements)
        common = doc.garment_to_doc(garment)
        self.assertEqual(common["steps"][0]["title"], "Finish edges first")
        self.assertEqual(common["steps"][0]["body"], ["Finish the edges now."])
        self.assertEqual(common["steps"][1]["title"], side["title"])
        self.assertEqual(common["steps"][1]["body"], side["body"])
        self.assertEqual(common["steps"][1]["sew"], side["sew"])
        self.assertEqual(len(common["steps"]), 2)
        self.valid_garment(garment)

        state = ff.add_seam(state, "FRONT", "right", "BACK", "right", title="Other side")
        garment = replay(state, measurements)
        common = doc.garment_to_doc(garment)
        self.assertEqual([step["title"] for step in common["steps"]], ["Finish edges first", "Side", "Other side"])
        self.assertEqual([seam["a"]["edge"] for seam in common["seams"]], ["left", "right"])

        state = ff.remove_seam(state, 0)
        garment = replay(state, measurements)
        common = doc.garment_to_doc(garment)
        self.assertEqual([step["title"] for step in common["steps"]], ["Finish edges first", "Other side"])
        self.assertEqual(common["steps"][0]["body"], ["Finish the edges now."])
        self.assertEqual([seam["a"]["edge"] for seam in common["seams"]], ["right"])
        self.valid_garment(garment)


if __name__ == "__main__":
    unittest.main(verbosity=2)
