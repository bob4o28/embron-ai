"""The shop calculator: its formulas against published examples, its reading of questions, and what it must leave alone.

    python3 tests/test_calc.py     Python 3 only (with CadQuery it also checks the spinning blanks against real solids)
"""
import copy, importlib.util, math, os, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "laptop"), os.path.join(ROOT, "desktop", "cadforge")]
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("calc", os.path.join(ROOT, "laptop", "segments", "calc", "segment.py"))
calc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(calc)
F = calc.F


def tables(**k):
    return {**copy.deepcopy(F.TABLES), **k}


class Bends(unittest.TestCase):
    def flat(self, legs, t, r, tab=None, **k):
        return F.bend({"legs": legs, "thickness": t, "radius": r, **k}, tab or tables())

    def test_published_examples(self):
        self.assertEqual(self.flat([50, 40], 2, 2)["flat"], 86.16)
        self.assertEqual(self.flat([100, 60], 3, 3)["flat"], 154.24)
        self.assertEqual(self.flat([40, 80, 40], 2, 3)["flat"], 151.74)
        self.assertEqual(self.flat([50, 40], 2, 2, angles=[60])["flat"], 88.16)
        self.assertEqual(self.flat([30, 60, 30], 2, 2, k=0.29)["flat"], 112.11)

    def test_din_table(self):
        for t, row in ((1, (1.92, 2.06, 2.23, 2.59, 3.36)), (2.5, (4.8, 5.16, 5.57, 6.47, 8.4)), (6, (11.51, 12.38, 13.38, 15.54, 20.17)), (10, (19.19, 20.64, 22.3, 25.9, 33.61))):
            for f, v in zip((1, 1.5, 2, 3, 5), row):
                self.assertAlmostEqual(F.deduction(90, f * t, t, F.din_k(f * t, t)), v, delta=0.006)
        for a, v in ((45, 1.23), (135, 1.76)):
            self.assertAlmostEqual(F.deduction(a, 2, 2, 0.325), v, delta=0.006)

    def test_ways_to_measure_agree(self):
        out = self.flat([50, 80, 40], 2, 3, angles=[90, 60])
        inside = self.flat([50 - 2, 80 - 2 - 2 * math.tan(math.radians(30)), 40 - 2 * math.tan(math.radians(30))], 2, 3, angles=[90, 60], dims="inside")
        self.assertAlmostEqual(out["flat"], inside["flat"], delta=0.011)
        self.assertEqual(out["flat"], self.flat([50, 80, 40], 2, 3, angles=[90, 60], dims="corner")["flat"])

    def test_own_table(self):
        got = F.test_bend({"thickness": 2, "radius": 2.6, "a": 52.1, "b": 51.8, "flat": 100})
        self.assertEqual((got["deduction"], round(got["k"], 3)), (3.9, 0.387))
        tab = F.clean_tables({**tables(), "bends": [{"material": "Steel S235", "thickness": "2", "v": "16", "radius": "2,6", "angle": 90, "deduction": 3.9}]})
        own = F.bend({"legs": [52.1, 51.8], "thickness": 2, "material": "Steel S235"}, tab)
        self.assertEqual((own["flat"], own["radius"], own["method"]), (100, 2.6, "your bend table"))
        for other in ({"material": "Aluminium 5754"}, {"thickness": 3}, {"v": 12}, {"radius": 5}):
            self.assertEqual(F.bend({"legs": [52, 52], "thickness": 2, "material": "Steel S235", **other}, tab)["method"], "DIN 6935", other)

    def test_what_cannot_be(self):
        for p in ({"legs": [50, 2]}, {"legs": [50]}, {"legs": [50, "x"]}, {"legs": [50, 40], "thickness": -1}, {"legs": [50, 40], "angles": [200]}, {"legs": [50, "nan"]}):
            with self.subTest(p), self.assertRaises(ValueError):
                F.bend({"thickness": 2, "radius": 2, **p}, tables())
        self.assertTrue(any("Leg 2" in w for w in self.flat([50, 8], 2, 2)["warn"]))


class Spinning(unittest.TestCase):
    def test_by_hand(self):
        s = lambda **p: F.spin({"thickness": 1, **p}, tables())
        self.assertAlmostEqual(s(shape="dome", rim=200)["blank"], math.sqrt(8) * 100.5, delta=0.06)                       # half a sphere: 2 pi r2
        cup = s(shape="cup", rim=99, depth=49.5, radius=0, steps="")                                                      # d2 + 4 d h on the middle layer, corner of r = 0.5
        self.assertLess(cup["blank"], math.sqrt(100 ** 2 + 4 * 100 * 50))
        self.assertAlmostEqual(cup["blank"], math.sqrt(100 ** 2 + 4 * 100 * 50), delta=0.3)
        self.assertEqual(s(shape="cup", rim=99, depth=49.5, radius=5)["cut"] + 10, s(shape="cup", rim=99, depth=49.5, radius=5, trim=5)["cut"])
        cone = s(shape="cone", rim=200, depth=100 * math.sqrt(3), datum="outer")
        self.assertEqual((cone["shear"]["half"], cone["shear"]["sheet"], cone["shear"]["blank"]), (30, 2, 200))             # sine law

    def test_what_cannot_be(self):
        for p in ({"shape": "dome", "rim": 100, "depth": 80}, {"shape": "cup", "rim": 100, "depth": 20, "radius": 60}, {"shape": "cone", "rim": 50, "bottom": 60, "depth": 20},
                  {"shape": "steps", "steps": "a b"}, {"shape": "steps", "steps": "60 0\n60 0"}, {"shape": "cup", "rim": 100, "depth": 50, "flange": 90}, {"shape": "cup", "rim": 100, "depth": 50, "wall": 2}):
            with self.subTest(p), self.assertRaises(ValueError):
                F.spin({"thickness": 1, **p}, tables())

    def test_against_cad(self):
        try:
            import smlib
        except ImportError:
            self.skipTest("needs CadQuery")
        for t in (1, 3):
            for datum in ("inner", "outer"):
                o = 0 if datum == "inner" else t
                for p, profile in (({"shape": "cup", "rim": 100, "depth": 50}, [(0, 0), (50, 0, 8 + o), (50, 50)]), ({"shape": "cone", "rim": 200, "depth": 90, "bottom": 60}, [(0, 0), (30, 0, 8 + o), (100, 90)]),
                                   ({"shape": "cup", "rim": 100, "depth": 50, "flange": 160, "flange_radius": 5}, [(0, 0), (50, 0, 8 + o), (50, 50, 5 + t - o), (80, 50)])):
                    true = math.sqrt(4 * smlib.spun_shell(profile, t, datum).val().Volume() / math.pi / t)
                    self.assertAlmostEqual(F.spin({"thickness": t, "datum": datum, "radius": 8, **p}, tables())["blank"], true, delta=0.06)


class WeightAndCost(unittest.TestCase):
    def test_weight(self):
        for p, kilos in (({"shape": "plate", "a": 1000, "b": 1000, "t": 1}, 7.85), ({"shape": "round", "d": 20, "l": 1000}, 2.466), ({"shape": "tube", "d": 60, "t": 2, "l": 1000}, 2.861), ({"shape": "hex", "a": 10, "l": 1000}, 0.680),
                         ({"shape": "square", "a": 10, "l": 1000}, 0.785), ({"shape": "volume", "volume": 1000}, 7.85), ({"shape": "plate", "a": 100, "b": 100, "t": 10, "holes": 4, "hole_d": 10}, 0.785 * (1 - math.pi / 100))):
            self.assertAlmostEqual(F.weigh(p, tables())["kg"], kilos, delta=0.001, msg=p)

    def test_cost(self):
        tab = tables(rates=[{"name": "Laser", "rate": 60.0}])
        p = {"cut": "rect", "a": 100, "b": 100, "thickness": 1, "sheet_w": 1000, "sheet_l": 2000, "price": 2, "ops": [{"name": "Laser", "setup": 30, "run": 1}], "overhead": 10, "markup": 20, "qty": "1, 10"}
        out = F.cost(p, tab)
        one, ten = out["rows"]                             # 200 on a sheet of 15.7 kg: 0.157 each. 1 per part, 30 to set up
        self.assertEqual((one["Material"], one["Work"], one["Set-up"]), (0.16, 1, 30))
        self.assertAlmostEqual(one["Price each"], (0.157 + 1 + 30) * 1.1 * 1.2, delta=0.006)
        self.assertAlmostEqual(ten["Price each"], (0.157 + 1 + 3) * 1.1 * 1.2, delta=0.006)
        self.assertAlmostEqual(ten["Total"], ten["Price each"] * 10, places=2)

    def test_no_price_is_made_up(self):
        p = {"cut": "weight", "gross": 1}
        with self.assertRaisesRegex(ValueError, "no price for Steel S235"):
            F.cost(p, tables())
        with self.assertRaisesRegex(ValueError, "Laser has no hourly rate"):
            F.cost({**p, "price": 1, "ops": [{"name": "Laser", "run": 1}]}, tables())
        self.assertTrue(all("price" not in m for m in F.TABLES["materials"]) and not F.TABLES["rates"] and not F.TABLES["bends"])

    def test_sheets(self):
        n = lambda **p: F.per_sheet({"sheet_w": 1000, "sheet_l": 2000, **p})[0]
        self.assertEqual((n(a=300, b=700), n(cut="disc", d=500)), (6, 8))
        self.assertEqual(n(cut="disc", d=100), 6 * 20 + 5 * 19)                                                              # 11 staggered rows beat the 10 x 20 grid
        with self.assertRaises(ValueError):
            n(a=3000, b=10)


class Ctx:
    saved = None
    get = classmethod(lambda c, k, d=None: c.saved)


class Questions(unittest.TestCase):
    def says(self, text, start):
        out = calc.instant(text, Ctx, "web")
        self.assertTrue(out and out.startswith(start), f"{text} -> {out}")

    def test_read(self):
        for t, a in (("What is the weight of a plate 200 x 100 x 2 stainless?", "It weighs 0.316 kg."), ("Weight of 10 pcs round bar 30 x 1000 steel", "Together they weigh 55.49 kg."),
                     ("Колко тежи лист 1000 х 2000 х 1,5 алуминий", "Теглото е 8,01 кг."), ("Flat length of 50 x 40, 2 mm steel, radius 2", "The flat length is 86.16 mm."),
                     ("Каква е развивката на 50 на 40, 2 мм стомана, радиус 2?", "Дължината на развивката е 86,16 мм."), ("blank for a cup diameter 100, depth 50, radius 8, 2 mm copper", "The blank is a disc of 172 mm"),
                     ("Заготовка за чаша диаметър 100, дълбочина 50, радиус 8, 2 мм мед", "Заготовката е диск с диаметър 172 мм."), ("press force for 2 mm stainless, 50 x 50, 1000 wide, V16", "The press force is about 266 kN"),
                     ("blank for a cup diameter 100, 1.5 mm copper", "How deep is it?"), ("flat length of 50 x 40", "How thick is the sheet?")):
            self.says(t, a)

    def test_numbers_in_words(self):
        for t, a in (("two point five mm", "2.5 mm"), ("one hundred and twenty by eighty-six by one and a half", "120 by 86 by 1.5"), ("a hundred twenty", "120"), ("twelve hundred fifty x 2 thousand", "1250 x 2 thousand"),
                     ("one side fifty and the other forty", "one side 50 and the other 40"), ("one mm", "1 mm"), ("half a mm", "0.5 mm"), ("zero point eight", "0.8"), ("V16, R2, 1.5 mm, someone often", "V16, R2, 1.5 mm, someone often"),
                     ("сто и двайсет на осемдесет", "120 на 80"), ("двадесет и пет милиметра", "25 милиметра"), ("едно цяло и пет мм", "1.5 мм"), ("два и половина мм", "2.5 мм"), ("една скоба", "една скоба"), ("половин милиметър", "0.5 милиметър")):
            self.assertEqual(calc.digits(t), a)
        for n in (7, 16, 42, 86, 101, 250, 999, 1250, 2500, 9999):
            for w in (calc.voice.en_int(n), calc.voice.bg_int(n)):
                self.assertEqual(calc.digits(w), str(n), w)
        for t, a in (("how long must the strip be, one side fifty and the other forty, two mm steel, I need the flat length", "The flat length is 86.16 mm."),
                     ("What is the flat length of fifty by forty, two millimetre steel, radius two?", "The flat length is 86.16 mm."), ("weight of a plate two hundred by one hundred by two stainless", "It weighs 0.316 kg."),
                     ("Каква е развивката, едната страна петдесет, другата четиридесет, два милиметра стомана", "Дължината на развивката е 86,16 мм."), ("колко тежи плоча двеста по сто по две неръждаема", "Теглото е 0,316 кг.")):
            self.says(t, a)
        for t in ("One of the parts is heavy, what weight can two people lift?", "The weight of the evidence is on one side"):
            self.assertIsNone(calc.instant(t, Ctx, "web"), t)

    def test_model_passes_over_a_size(self):
        text = "I have two mm steel, bent once, fifty here and forty there, flat length please"
        what, p = calc.from_model({"what": "bend", "legs": [], "side_a": 50, "side_b": 40, "thickness": None, "material": "steel"}, text, tables())
        self.assertEqual((p["legs"], p["thickness"]), ([50, 40], 2))

    def test_says_what_it_assumed(self):
        self.assertIn("No radius was given", calc.instant("flat length of 50 x 40, 2 mm steel", Ctx, "web"))
        self.assertIn("No material was given", calc.instant("weight of a plate 200 x 100 x 2", Ctx, "web"))

    def test_left_alone(self):
        for t in ("Make an L bracket 50 x 40, 2 mm steel, 30 wide", "cad L bracket 2 mm, legs 50 and 40, weight under 1 kg", "How heavy is a 2026 BMW 320?", "Weight of a plate 20 x 10 x 2 cm steel", "flat length of 50 x 40, 2 mm steel with 4 holes 6 mm",
                  "What is the density of steel S235?", "I lost 5 kg of weight in 3 months", "remind me at 18:30 to weigh the 2 parts", "Колко струват 5 листа 2 мм?", "blank page 1 of 2", "What is 15% of 80?"):
            self.assertIsNone(calc.instant(t, Ctx, "web"), t)

    def test_model_reads_but_never_invents(self):
        text = "how long must the strip be if I want one side fifty and the other 4 cm in two mm steel"
        got = {"what": "bend", "legs": [50, 40], "angles": [90], "thickness": 2, "radius": 3, "material": "Steel S235"}
        what, p = calc.from_model(got, text, tables())
        self.assertEqual((what, p["legs"], p["thickness"], p["radius"]), ("bend", [50, 40], 2, None))                   # nobody said a radius of 3
        self.assertEqual(calc.from_model({**got, "legs": [50, 45]}, text, tables())[1]["legs"], [])
        self.assertEqual(calc.from_model({"what": "weight", "shape": "cup", "diameter": 100, "depth": 50, "thickness": 2}, "weight of a 100 by 50 cup in 2 mm", tables())[0], "spin")

    def test_tables_are_checked(self):
        for bad in ({"materials": []}, {"materials": [{"name": "A", "density": 0}]}, {"materials": [{"name": "A", "density": 1}] * 2}, {"method": "guess"},
                    {"bends": [{"thickness": 2, "radius": 2, "deduction": 9}]}, {"rates": [{"name": "Laser", "rate": -1}]}, {"rates": "x"}):
            with self.subTest(bad), self.assertRaises(ValueError):
                F.clean_tables({**tables(), **bad})


class InTheApp(unittest.TestCase):
    """Through the real core: chat, screen, a kept calculation, and the way through the model with a stand-in for it."""

    @classmethod
    def setUpClass(cls):
        import embron
        cls.e, cls.tmp = embron, tempfile.TemporaryDirectory()
        embron.C.update(embron.load_conf("none"), DATA_DIR=cls.tmp.name)
        embron.db_init()
        embron.load_segments(start=False)
        cls.seg = embron.SEGMENTS["calc"]

    @classmethod
    def tearDownClass(cls):
        for con in cls.e.DB_OPEN.values():                    # Windows does not delete an open file
            con.close()
        cls.e.DB_OPEN.clear()
        cls.tmp.cleanup()

    def job(self, text, params=None):
        jid = self.e.add_job("calc", text, "web", params)
        self.e.run_job(self.e.get_job(jid))
        return self.e.public_job(self.e.get_job(jid))

    def test_chat_and_sorting(self):
        self.assertTrue(self.e.handle("weight of a plate 200 x 100 x 2 stainless", "web")[0].startswith("It weighs 0.316 kg."))
        self.assertFalse(self.e.plain_question("How much would that bracket weigh?"))
        self.assertTrue(self.e.plain_question("Why is the sky blue?"))

    def test_screen(self):
        api = lambda path, body: self.seg.mod.api("POST", path, body, self.seg.ctx)
        self.assertEqual(api("work", {"what": "bend", "inputs": {"legs": ["50", "40"], "thickness": "2"}})["flat"], 86.16)
        for bad in ({}, {"what": "bend"}, {"what": "__class__", "inputs": {}}, {"what": "cost", "inputs": {"ops": [1]}}, {"what": "bend", "inputs": {"legs": "50"}}):
            with self.subTest(bad), self.assertRaises(ValueError):
                api("work", bad)
        got = api("row", {"inputs": {"thickness": "2", "radius": "2,6", "a": "52.1", "b": "51.8", "flat": "100"}})
        self.assertTrue(len(got["bends"]) == 1 and got["methods"] and got["shapes"])
        self.assertEqual(api("work", {"what": "bend", "inputs": {"legs": [52.1, 51.8], "thickness": 2}})["method"], "your bend table")
        j = self.job("x", {"what": "cost", "inputs": {"cut": "weight", "gross": 1, "price": 3, "qty": "2"}})
        self.assertEqual((j["status"], j["facts"][0]), ("done", ["Price each for 2", "3.00 EUR"]))

    def test_through_the_model(self):
        ctx, old = self.seg.mod, (type(self.seg.ctx).llm, type(self.seg.ctx).ensure_desktop)
        reply = {"what": "weight", "shape": "disc", "diameter": 300, "thickness": 3, "hole_diameter": 77}
        type(self.seg.ctx).llm, type(self.seg.ctx).ensure_desktop = staticmethod(lambda *a, **k: reply), staticmethod(lambda j: None)
        try:
            j = self.job("could you tell me roughly the kilos of a 300 disc, 3 mm, copper")
            self.assertTrue(j["result"].startswith("It weighs 1.896 kg."), j["result"])
            reply = {"what": "none"}
            self.assertIn("no formula", self.job("weight of happiness, 3 of 4")["result"])
        finally:
            type(self.seg.ctx).llm, type(self.seg.ctx).ensure_desktop = old


if __name__ == "__main__":
    unittest.main()
