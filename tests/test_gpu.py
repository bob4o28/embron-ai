"""When the chat model leaves the graphics card, and when it must not. Needs only Python; nothing real is loaded."""
import os, sys, tempfile, threading, time, unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "desktop", "cadforge"))
import cadforge
import llm

CONF = {"model": "m", "lmstudio_url": "http://127.0.0.1:9/v1"}


class Card(unittest.TestCase):
    def setUp(self):
        self.real = {n: getattr(llm, n) for n in ("last_used", "make_room", "full_screen", "time")}
        self.free_mb, cadforge.gpu_free_mb = cadforge.gpu_free_mb, lambda: self.free
        self.now, self.free, self.screen, self.out = 10000.0, 3400, 0, []

        class Clock:
            time = staticmethod(lambda: self.now)
            sleep = staticmethod(lambda s: None)
        llm.time = Clock
        llm.last_used = lambda conf, model: self.used
        llm.make_room = lambda conf, **k: self.out.append(k["only"])
        llm.full_screen = lambda: self.screen
        self.used = self.now
        llm.ASKING[0] = 0
        llm.USED.update(model="m", at=self.now, keep=180, free=3400)

    def tearDown(self):
        for n, f in self.real.items():
            setattr(llm, n, f)
        cadforge.gpu_free_mb = self.free_mb
        llm.ASKING[0] = 0
        llm.USED.update(model=None, at=0.0, keep=180, free=None)

    def after(self, seconds, busy=False):
        self.now = 10000.0 + seconds
        return llm.look_after(CONF, lambda: busy)

    def test_stays_while_it_is_used(self):
        self.assertIsNone(self.after(170))
        self.assertEqual(self.out, [])

    def test_goes_when_nobody_asks(self):
        self.assertTrue(self.after(181))
        self.assertEqual(self.out, ["m"])
        self.assertIsNone(self.after(400))                    # and only once
        self.assertEqual(len(self.out), 1)

    def test_goes_at_once_for_another_program(self):
        self.free = 2300
        self.assertIsNone(self.after(5))                      # not in the middle of a conversation
        self.assertIn("another program", self.after(11))

    def test_a_little_less_memory_is_no_reason(self):
        self.free = 3000
        self.assertIsNone(self.after(60))

    def test_full_screen(self):
        self.screen = 3
        self.assertIsNone(self.after(30))
        self.assertIn("screen", self.after(46))

    def test_stays_during_a_job_and_an_answer(self):
        self.free = 100
        self.assertIsNone(self.after(1000, busy=True))
        llm.ASKING[0] = 1
        self.assertIsNone(self.after(2000))
        self.assertEqual(self.out, [])
        llm.ASKING[0] = 0
        self.free = 3400
        self.assertTrue(self.after(2181))                     # and goes a while after it

    def test_another_program_uses_the_same_model(self):
        self.used = 10170.0
        self.assertIsNone(self.after(181))
        self.assertTrue(self.after(400))

    def test_loaded_by_hand(self):
        self.used = None
        self.assertIsNone(self.after(500))
        self.assertEqual(self.out, [])

    def test_a_question_waits_until_the_model_is_out(self):
        order, real = [], llm.ask
        llm.ask = lambda *a: order.append("asked")
        try:
            with llm.GOING:
                t = threading.Thread(target=llm.chat, args=(CONF, {}, None))
                t.start()
                time.sleep(0.05)
                order.append("out")
            t.join(5)
        finally:
            llm.ask = real
        self.assertEqual((order, llm.ASKING[0]), (["out", "asked"], 0))


class Hold(unittest.TestCase):
    """CAD mode: no model goes into the card, and everything leaves it as soon as that is possible."""

    def setUp(self):
        self.real, self.out = llm.free_now, []
        llm.free_now = lambda conf: self.out.append(1) or 11000
        llm.HOLD.update(since=0.0, free=False)
        llm.ASKING[0] = 0

    tearDown = lambda self: (setattr(llm, "free_now", self.real), llm.HOLD.update(since=0.0, free=False), llm.ASKING.__setitem__(0, 0))

    def test_on_and_off(self):
        self.assertEqual(llm.hold(CONF, True, lambda: False), 11000)
        self.assertEqual(llm.chat(CONF, {}, None), (409, llm.KEPT))
        self.assertEqual(llm.chat(CONF, {"gentle": True}, None), (409, llm.KEPT))
        self.assertEqual(llm.ASKING[0], 0)
        self.assertIsNone(llm.clear(CONF, lambda: False))     # nothing left to do
        llm.hold(CONF, False, lambda: False)
        self.assertFalse(llm.held())
        self.assertEqual(len(self.out), 1)

    def test_what_goes_on_is_finished_first(self):
        busy = [True]
        llm.ASKING[0] = 1
        self.assertIsNone(llm.hold(CONF, True, lambda: busy[0]))
        busy[0] = False
        self.assertIsNone(llm.clear(CONF, lambda: busy[0]))   # an answer is still being written
        llm.ASKING[0] = 0
        self.assertEqual(llm.clear(CONF, lambda: busy[0]), 11000)

    def test_ends_by_itself(self):
        llm.hold(CONF, True, lambda: False)
        self.assertFalse(llm.end_hold(5))
        self.assertTrue(llm.end_hold(3600))                   # the PC slept
        llm.hold(CONF, True, lambda: False)
        llm.HOLD["since"] -= llm.HOLD_MAX + 1
        self.assertTrue(llm.end_hold(4))
        self.assertFalse(llm.held() or llm.end_hold(4))


class Files(unittest.TestCase):
    def test_found_by_size(self):
        with tempfile.TemporaryDirectory() as d:
            for name, n in (("a/x/model-Q4.gguf", 50000), ("a/x/model-Q8.gguf", 90000), ("a/x/mmproj-model.gguf", 7000), ("b/y/other.gguf", 12340)):
                os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
                with open(os.path.join(d, name), "wb") as f:
                    f.write(b"x" * n)
            found = lambda size: sorted(os.path.basename(p) for p in llm.model_files(size, d, {}))
            self.assertEqual(found(57090), ["mmproj-model.gguf", "model-Q4.gguf"])
            self.assertEqual(found(90000), ["model-Q8.gguf"])
            self.assertEqual(found(12341), ["other.gguf"])
            self.assertEqual(found(56000), [])


if __name__ == "__main__":
    unittest.main()
