"""The part runner: normal parts still work, and a hostile script gets nowhere.

    python tests/test_runner.py        with the worker's Python (it needs CadQuery)
"""
import json, os, subprocess, sys, tempfile, unittest

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "desktop", "cadforge")
sys.path.insert(0, APP)
import runner


def run(code):
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "part.py")
        with open(p, "w", encoding="utf-8") as f:
            f.write(code)
        subprocess.run([sys.executable, "-I", os.path.join(APP, "runner.py"), p, d], cwd=d, capture_output=True, timeout=170)
        with open(os.path.join(d, "measure.json")) as f:
            m = json.load(f)
        m["made"] = all(os.path.getsize(os.path.join(d, n)) for n in ("part.step", "part.stl", "views.png")) if m["ok"] else False
        return m


GOOD = {
    "l_bracket": "import smlib\nresult = smlib.l_bracket(50, 40, 30, 2, inner_radius=2, holes=[(0, u, v, 6) for u, v in smlib.grid(2, 2, 20, 15, 25, 15)])",
    "hopper": "import cadquery as cq\nimport smlib\nresult = smlib.spun_cup(300, 250, 1.0, bottom_diameter=40, bottom_hole=40, flange=20)",
    "chamfered disc": "import cadquery as cq\nresult = cq.Workplane('XY').circle(75).extrude(12).faces('>Z').edges(cq.selectors.RadiusNthSelector(-1)).chamfer(1)",
    "numpy points": "import cadquery as cq\nimport numpy as np\nfrom math import pi\npts = [(float(20*np.cos(a)), float(20*np.sin(a))) for a in np.linspace(0, 2*pi, 6, endpoint=False)]\nresult = cq.Workplane('XY').box(80, 80, 5).faces('>Z').workplane().pushPoints(pts).hole(4)",
    "text": "import cadquery as cq\nresult = cq.Workplane('XY').box(60, 20, 5).faces('>Z').workplane().text('EM', 10, 1, combine='a')",
    "selector import": "import cadquery as cq\nfrom cadquery.selectors import BoxSelector\ndef f(x):\n    return x * 2\nresult = cq.Workplane('XY').box(f(10), 20, 5).edges(BoxSelector((-99, -99, -99), (99, 99, 0))).fillet(1)",
    "shaft": "import smlib\nresult = smlib.turned([(30, 40), (20, 60)], bore=8, chamfer=1)",
}
BOX = "\nimport cadquery as cq\nresult = cq.Workplane('XY').box(1, 1, 1)"
BAD = {
    "import os": "import os",
    "import submodule": "import cadquery.occ_impl.exporters as e",
    "from exporters": "from cadquery import exporters",
    "star": "from math import *",
    "module walk": "import cadquery as cq\ncq.occ_impl.shapes.sys.modules",
    "numpy walk": "import numpy as np\nnp.lib.npyio.os.system('x')",
    "numpy load": "import numpy as np\nnp.load('x.npy', allow_pickle=True)",
    "numpy read": "import numpy as np\nnp.fromfile('cadforge.json')",
    "ctypes": "import numpy as np\nnp.zeros(2).ctypes",
    "object view": "import numpy as np\nnp.zeros(2).view('O')",
    "dunder": "(1).__class__",
    "builtins": "__builtins__['open']",
    "open": "open('x')",
    "eval": "eval('1')",
    "getattr": "getattr(1, 'real')",
    "frames": "g = (x for x in [1])\ng.gi_frame.f_back",
    "match": "def f(): pass\nmatch f:\n    case int(real=x): pass",
    "class": "class A: pass",
    "patch": "import cadquery as cq\ncq.Workplane.box = 1",
    "export": "import cadquery as cq\ncq.Workplane('XY').box(1,1,1).val().exportStep('x.step')",
    "import brep": "import cadquery as cq\ncq.Shape.importBrep('x')",
    "font path": "import cadquery as cq\ncq.Workplane('XY').text('a', 5, 1, fontPath='//host/share/x.ttf')",
    "format": "'{0.__globals__}'.format(1)",
    "smlib walk": "import smlib\nsmlib.cq.exporters",
    "license builtin": "license()",
}


class Runner(unittest.TestCase):
    def test_good_parts(self):
        for name, code in GOOD.items():
            with self.subTest(name):
                m = run(code)
                self.assertTrue(m["ok"], m.get("error"))
                self.assertTrue(m["valid"] and m["made"])

    def test_spun_corners_keep_the_thickness(self):
        """A cup against the same cup made another way: a filleted block with a filleted pocket."""
        import cadquery as cq
        import smlib
        for t in (1, 2, 4):
            whole = cq.Workplane("XY").circle(50 + t).extrude(50 + t).faces("<Z").edges().fillet(8 + t)
            pocket = cq.Workplane("XY").workplane(offset=t).circle(50).extrude(60).faces("<Z").edges().fillet(8)
            true = whole.cut(pocket).val().Volume()
            for profile, datum in (([(0, 0), (50, 0, 8), (50, 50)], "inner"), ([(0, 0), (50 + t, 0, 8 + t), (50 + t, 50 + t)], "outer")):
                self.assertAlmostEqual(smlib.spun_shell(profile, t, datum).val().Volume() / true, 1, places=4)

    def test_hostile_scripts(self):
        for name, code in BAD.items():
            with self.subTest(name):
                self.assertFalse(run(code + BOX)["ok"])

    def test_second_and_third_layer(self):
        """With the source check out of the way, the stand-ins and the audit hook still hold."""
        tricks = ["import numpy as np\nnp.lib", "import cadquery as cq\ncq.exporters", "import smlib\nsmlib.cq", "open", "getattr",
                  "import cadquery as cq\ncq.Workplane.box.__globals__['sys'].modules['os'].system('echo hacked')",
                  "import cadquery as cq\ncq.Workplane.box.__globals__['sys'].modules['builtins'].open('stolen.txt', 'w')",
                  "import cadquery as cq\ncq.Workplane.box.__globals__['sys'].modules['builtins'].open('/etc/passwd').read()",
                  "import cadquery as cq\ncq.Workplane.box.__globals__['sys'].modules['socket'].socket()",
                  "import cadquery as cq\ncq.Workplane.box.__globals__['sys'].modules['os'].listdir('/')"]
        import socket  # noqa: so the module is there to be stolen
        for t in tricks:
            with self.subTest(t), self.assertRaises((AttributeError, NameError, PermissionError, KeyError)):
                runner.run_script(t + BOX)
        self.assertFalse(os.path.exists("stolen.txt"))

    def test_no_modules_in_reach(self):
        import types
        for m in runner.stand_ins().values():
            for k, v in vars(m).items():
                self.assertNotIsInstance(v, types.ModuleType, k)
                if isinstance(v, type):
                    for n in dir(v):
                        if not n.startswith("_"):
                            self.assertNotIsInstance(getattr(v, n, None), types.ModuleType, f"{k}.{n}")


if __name__ == "__main__":
    unittest.main()
