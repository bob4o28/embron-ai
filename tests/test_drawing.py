"""Drawing to part: confirmed sizes become exactly that part, and what does not fit is refused in plain words.

    python tests/test_drawing.py       with the worker's Python for the parts themselves; without CadQuery only the rest runs
"""
import importlib.util, os, sys, tempfile, unittest
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "desktop", "cadforge"))
import cadforge
import drawing

spec = importlib.util.spec_from_file_location("seg", os.path.join(ROOT, "laptop", "segments", "drawing", "segment.py"))
seg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seg)

PARTS = {      # name: (kind, sizes, box, holes)
    "disc": ("disc", dict(diameter=150, thickness=12, bore=60, hole_count=8, hole_d=11, pcd=120, chamfer=1), [150, 150, 12], {11: 8, 60: 1}),
    "shaft": ("turned", dict(d1=30, l1=40, d2=20, overall_length=100, bore=8, chamfer=1), [30, 30, 100], {8: 1}),
    "bushing": ("turned", dict(d1=70, l1=8, d2=45, overall_length=60, bore=30), [70, 70, 60], {30: 1}),
    "plate": ("plate", dict(length=120, width=80, thickness=8, corner_radius=10, bore=35, hole_count=4, hole_d=9, pitch_l=96, pitch_w=56), [120, 80, 8], {9: 4, 35: 1}),
    "plate edge": ("plate", dict(length=200, width=100, thickness=8, hole_count=6, hole_d=8.5, pitch_l=80, edge=15), [200, 100, 8], {8.5: 6}),
    "block": ("block", dict(length=80, width=50, height=30, pocket_l=60, pocket_w=30, pocket_depth=15, hole_count=4, hole_d=4.2, pitch_l=64, pitch_w=40), [80, 50, 30], {4.2: 4}),
    "bearing": ("block", dict(length=90, width=60, height=40, bore=25, seat_d=42, seat_depth=12, hole_count=4, hole_d=6.6, edge=10), [90, 60, 40], {25: 1, 42: 1, 6.6: 4}),
    "L": ("bent", dict(shape="L", leg_1=50, leg_2=40, width=30, thickness=2, radius=2, hole_count=4, hole_d=6, pitch_leg=20, pitch_width=15, from_end=15, hole_leg="Leg 1"), [50, 40, 30], {6: 4}),
    "U": ("bent", dict(shape="U", leg_1=30, leg_2=50, leg_3=30, width=120, thickness=3, hole_count=2, hole_d=9, pitch_width=80, hole_leg="Leg 2"), [30, 50, 120], {9: 2}),
    "Z": ("bent", dict(shape="Z", leg_1=25, leg_2=60, leg_3=25, width=40, thickness=3, hole_count=1, hole_d=9, hole_leg="Leg 3"), [47, 60, 40], {9: 1}),
    "spun": ("spun", dict(rim_d=200, depth=80, thickness=1.5, bottom_d=90, radius=12, flange_d=230, bottom_hole=28, datum="Inside", hole_count=6, hole_d=5), [230, 230, 81.5], {5: 6, 28: 1}),
}


def made(kind, values, **more):
    return {"part": kind, "values": values, "name": "x", "extra": "", **more}


class Sizes(unittest.TestCase):
    def test_numbers(self):
        for text, want in {"8 x Ø11": [8, 11], "Ø35 H7": [35], "Ø45 g6": [45], "4 отв. Ø9,5": [4, 9.5], "t=2": [2], "R10 (4x)": [10, 4], "50±0.1": [50], "1x45°": [1]}.items():
            self.assertEqual(drawing.numbers(text), want, text)

    def test_overall_length_read_as_a_step(self):
        seen = {"sizes": [{"text": t, "measures": "", "clear": True} for t in ("Ø70", "Ø45", "8", "60")]}
        v = drawing.tidy("turned", {"sections": [{"diameter": 70, "length": 8}, {"diameter": 45, "length": 60}], "overall_length": 60}, seen)
        self.assertIsNone(v["sections"][1]["length"])
        v = drawing.tidy("turned", {"sections": [{"diameter": 70, "length": 8}, {"diameter": 45, "length": 60}], "overall_length": 68}, seen)
        self.assertNotIn("overall_length", v)
        self.assertIn("add up to 68", " ".join(drawing.questions("turned", v, [])))

    def test_invented_and_forgotten_sizes_are_pointed_out(self):
        seen = {"sizes": [{"text": t, "measures": "m", "clear": c} for t, c in (("120", True), ("80", False), ("17", True))]}
        notes, left = drawing.compare("plate", {"length": 120.0, "width": 80.0, "thickness": 5.0}, seen)
        self.assertEqual(sorted(notes), ["thickness", "width"])
        self.assertEqual(left, ["17 (m)"])

    def test_wrong_sizes_are_refused(self):
        for why, kind, v in (("pitch circle", "disc", dict(diameter=100, thickness=5, hole_count=4, hole_d=9)), ("do not fit", "disc", dict(diameter=100, thickness=5, hole_count=4, hole_d=9, pcd=98)),
                             ("missing", "plate", dict(length=100, width=50)), ("add up", "turned", dict(d1=30, l1=40, d2=20, l2=50, overall_length=100)),
                             ("does not fit", "plate", dict(length=100, width=50, thickness=5, hole_count=4, hole_d=9, pitch_l=96, pitch_w=30)),
                             ("three legs", "bent", dict(shape="U", leg_1=30, leg_2=40, width=30, thickness=2)), ("do not fit on leg", "bent", dict(shape="L", leg_1=20, leg_2=40, width=30, thickness=2, hole_count=2, hole_d=6, pitch_leg=20, hole_leg="Leg 1"))):
            with self.assertRaisesRegex(ValueError, why):
                drawing.build(made(kind, v))

    def test_only_plain_sizes_get_into_a_script(self):
        ok = made("disc", dict(diameter=100, thickness=5))
        self.assertTrue(drawing.is_spec(ok))
        for bad in (None, [], {**ok, "part": "other"}, {**ok, "name": "../x"}, {**ok, "extra": 5}, {**ok, "values": {"diameter": "100); import os"}}, {**ok, "values": {"evil": 5}},
                    {**ok, "values": {"diameter": float("nan")}}, {**ok, "values": {"diameter": True}}, made("bent", {"shape": "X'"})):
            self.assertFalse(drawing.is_spec(bad), bad)

    def test_the_sentence_has_every_size(self):
        for name, (kind, v, _, _) in PARTS.items():
            text = seg.words(kind, v)
            for k, x in v.items():
                if isinstance(x, (int, float)):
                    self.assertRegex(text, rf"(?<![\d.]){x:g}(?![\d.]*\d)", f"{name}: {k}")


@unittest.skipUnless(importlib.util.find_spec("PIL"), "needs Pillow")
class Pictures(unittest.TestCase):
    def test_only_the_named_kinds_are_opened(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            Image.new("RGB", (40, 30), "white").save(os.path.join(d, "a.png"))
            self.assertEqual([i.size for i in drawing.open_pictures(d)], [(40, 30)])
            Image.new("P", (40, 30)).save(os.path.join(d, "b.png"), format="GIF")        # another kind under a .png name
            with self.assertRaises(OSError):
                drawing.open_pictures(d)


@unittest.skipUnless(importlib.util.find_spec("cadquery"), "needs CadQuery")
class Parts(unittest.TestCase):
    def test_parts_measure_as_confirmed(self):
        conf = dict(cadforge.DEFAULTS, inbox_dir="", lmstudio_url="http://127.0.0.1:9/v1")      # no model: it must not be needed

        def one(item):
            name, (kind, v, box, holes) = item
            with tempfile.TemporaryDirectory() as d:
                return name, box, holes, cadforge.Job(seg.words(kind, v), d, conf, log=lambda m: None, spec=made(kind, v)).run()
        with ThreadPoolExecutor(4) as pool:
            for name, box, holes, r in pool.map(one, PARTS.items()):
                with self.subTest(name):
                    self.assertEqual(r["status"], "done", r)
                    for a, b in zip(sorted(r["measured"]["bbox_mm"]), sorted(box)):
                        self.assertAlmostEqual(a, b, delta=0.02)
                    self.assertEqual({h["diameter"]: h["count"] for h in r["measured"]["holes"]}, holes)


if __name__ == "__main__":
    unittest.main(warnings="ignore")
