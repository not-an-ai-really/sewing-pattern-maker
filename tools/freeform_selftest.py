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
        self.assertAlmostEqual(abs(doc.signed_area(joined["seam"])), abs(doc.signed_area(piece["seam"])), places=2)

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
