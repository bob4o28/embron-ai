"""How text is read aloud, how speech becomes a request, and reminders in two languages.

    python3 tests/test_words.py     Python 3 only
"""
import importlib.util, os, sys, unittest

LAPTOP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "laptop")
sys.path.insert(0, LAPTOP)
sys.dont_write_bytecode = True
import voice


def load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(LAPTOP, "segments", name, "segment.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Words(unittest.TestCase):
    def says(self, text, *said):
        self.assertEqual([s for _, s, _ in voice.spoken(text)], list(said))

    def test_english(self):
        self.says("It is 86.5 mm by 1 mm. It weighs 1.40 kg.", "It is eighty-six point five millimetres by one millimetre.", "It weighs one point four kilograms.")
        self.says("Size: 90 × 60 × 40 mm", "Size: ninety by sixty by forty millimetres.")
        self.says("Holes: 4 × Ø6.6", "Holes: four of diameter six point six.")
        self.says("At 18:30, 9:05 and 9:00", "At eighteen thirty, nine oh five and nine o'clock.")
        self.says("1,250 parts at -5 °C, 120 mm²", "one thousand two hundred and fifty parts at minus five degrees, one hundred and twenty square millimetres.")

    def test_bulgarian(self):
        self.says("Готови са 2 задачи и 1 файл.", "Готови са две задачи и един файл.")
        self.says("Дълга е 86,5 мм.", "Дълга е осемдесет и шест цяло и пет милиметра.")
        self.says("В 18:30 след 21 минути.", "В осемнайсет и трийсет след двайсет и една минути.")
        self.assertEqual(voice.spoken("Стомана S235 е добра.")[0][2], "bg")

    def test_first_words_before_the_sentence_ends(self):
        self.says("A lathe turns the part,", "A lathe turns the part,")
        self.says("Three parts:", "Three parts.")
        long = voice.spoken("This sentence goes on and on, " * 12 + "and ends.")
        self.assertTrue(all(s.endswith(",") for _, s, _ in long[:-1]) and long[-1][1].endswith("."))

    def test_silence_is_cut(self):
        import array
        x = array.array("h", [0] * 8000 + [5000, -5000] * 4000 + [3] * 9000)              # half a second of nothing, sound, nothing
        y = voice.trim(x, 16000, 0.1)
        self.assertEqual((y[800], y.count(0), len(y)), (5000, 800, 800 + 8000 + 1600))
        self.assertEqual(len(voice.trim(x[:8000], 16000, 0.1)), 8000)

    def test_only_what_can_be_read(self):
        self.says("**Yes.** See [this](https://a.example/x)\n```\ncode()\n```\n| a | b |\n- one", "Yes.", "See this.", "one.")
        self.assertEqual(voice.spoken("``` \nonly code"), [])
        self.assertTrue(all(len(s) <= 221 for s, _, _ in voice.spoken("word " * 400)))

    def test_heard(self):
        self.assertEqual(voice.heard("Remind me at 1830 to call."), "Remind me at 18:30 to call.")
        self.assertEqual(voice.heard("Напомни ми в 18.30 да се обадя."), "Напомни ми в 18:30 да се обадя.")
        self.assertEqual(voice.heard("Cut it at 2.50 mm"), "Cut it at 2.50 mm")

    def test_reminders(self):
        s = load("schedule")
        for text, same in (("Напомни ми в 18:30 да се обадя", "remind me at 18:30 да се обадя"), ("напомни ми след 20 минути да проверя", "remind me in 20 min да проверя"),
                           ("Напомни ми утре в 9 часа за офертата", "remind me tomorrow at 9 за офертата"), ("всяка сряда в 7:30 брифинг", "every wednesday at 7:30 брифинг"),
                           ("Напомни", None), ("remind me at 9", None)):
            self.assertEqual(s.english(text), same)

    def test_power(self):
        p = load("power")
        for t in ("wake", "wake up the PC", "turn on my computer", "събуди компютъра"):
            self.assertTrue(p.WAKE.fullmatch(t), t)
        for t in ("wake me at 7", "start the desktop fan project", "sleep well"):
            self.assertFalse(p.WAKE.fullmatch(t) or p.SLEEP.fullmatch(t), t)
        for t in ("free the graphics card", "Free up my VRAM", "unload the chat model", "освободи видеокартата"):
            self.assertTrue(p.FREE.fullmatch(t), t)
        self.assertFalse(p.FREE.fullmatch("free the graphics card of its cooler"))

    def test_cad_mode(self):
        order = lambda t: (load("power").order(t) or [None])[0]
        for t in ("CAD mode", "cat mode.", "CAD mode on", "Turn on CAD mode, please.", "turn cad mode on", "game mode", "Start gaming mode", "go to CAD mode",
                  "режим CAD", "Включи режим игра.", "CAD режим", "пусни кад режима", "режим за игри"):
            self.assertEqual(order(t), "mode-on", t)
        for t in ("CAD mode off", "Turn off CAD mode.", "turn game mode off", "exit CAD mode", "Bring Embron back", "Embron back", "Embron, come back!", "Come back, Embron.",
                  "изключи режим CAD", "Спри CAD режима", "върни Емброн", "Емброн, върни се!"):
            self.assertEqual(order(t), "mode-off", t)
        for t in ("cad mode bracket 2 mm", "what is CAD mode?", "make a game", "is game mode on?", "cad L bracket 2 mm", "върни снимката", "come back at 7", "the CAD model"):
            self.assertIsNone(order(t), t)


class Quick(unittest.TestCase):
    """What the laptop answers by itself, and what it must leave alone."""

    @classmethod
    def setUpClass(cls):
        cls.q, cls.sent = load("quick"), []

        class Ctx:
            conf, state = {"OWNER_NAME": "Ana"}, {"desktop": None}
            handle_text = staticmethod(lambda t, s: cls.sent.append(t))
            sql = staticmethod(lambda *a: [])
        cls.ctx = Ctx

    def gives(self, text, answer):
        self.assertEqual(self.q.instant(text, self.ctx, "web"), answer, text)

    def test_sums(self):
        for t, a in (("What is 15% of 80?", "12."), ("What is 15% of 80%?", "12."), ("12 times 7", "84."), ("what's 2 + 3 * 4", "14."), ("What is twelve divided by eight?", "1.5."),
                     ("Колко е 12 по 7?", "84."), ("колко е 10 делено на 4", "2,5."), ("колко е 20% от 90", "18."), ("What is 3 inches in mm?", "76.2 mm."),
                     ("how many mm is 0.5 inches", "12.7 mm."), ("25.4 mm in inches", "1 inches."), ("what is 5 minus 8", "-3."), ("17 / 4", "4.25.")):
            self.gives(t, a)

    def test_left_alone(self):
        for t in ("What is the difference between 5 and 6?", "0888-123-456", "24/12", "what is 5 / 0", "9:05", "make a plate 90 x 60 x 2", "What time does the shop open?",
                  "90 x 60 x 2 mm", "Is the computer good for gaming?", "3 inches", "hello world program in C", "What is a timer?", "What is 12?", "Hi, make me a flange"):
            self.gives(t, None)

    def test_other(self):
        self.assertRegex(self.q.instant("What time is it?", self.ctx, "web"), r"It is \d\d:\d\d\.")
        self.assertRegex(self.q.instant("Колко е часът?", self.ctx, "web"), r"Часът е \d\d:\d\d\.")
        self.assertRegex(self.q.instant("Embron, what day is it today?", self.ctx, "web"), r"It is \w+day, \d")
        self.gives("Hello!", "Hello, Ana. What can I do for you?")
        self.gives("Is the PC awake?", "The PC is asleep. Nothing is running.")
        self.gives("Set a timer for ten minutes.", "Timer set for 10 minutes.")
        self.gives("Пусни таймер за 1 час", "Готово, таймер за 1 час.")
        self.assertEqual(self.sent, ["remind me in 10 min The timer is done", "remind me in 1 h Таймерът свърши"])


class Sorting(unittest.TestCase):
    """Plain questions skip the step where the model picks a segment; anything that may be a job does not."""

    @classmethod
    def setUpClass(cls):
        import tempfile
        import embron
        cls.e, cls.tmp = embron, tempfile.TemporaryDirectory()
        embron.C.update(embron.load_conf("none"), DATA_DIR=cls.tmp.name)
        embron.db_init()
        embron.load_segments(start=False)

    @classmethod
    def tearDownClass(cls):
        for con in cls.e.DB_OPEN.values():                    # Windows does not delete an open file
            con.close()
        cls.e.DB_OPEN.clear()
        cls.tmp.cleanup()

    def test_plain(self):
        for t in ("What is the difference between a lathe and a milling machine?", "Why is the sky blue?", "Каква е разликата между струг и фреза?",
                  "Tell me a joke", "How long do I boil an egg?", "Преведи на английски: добро утро"):
            self.assertTrue(self.e.plain_question(t), t)

    def test_maybe_a_job(self):
        for t in ("I need a flange 150 wide", "A stepped shaft, 30 by 40", "Направи ми скоба 2 мм", "I want a picture of a red car", "Искам снимка на залез",
                  "Edit the photos from Sunday", "What does the handbook say about aluminium?", "Какво пише в книгата за алуминия?", "Трябва ми вал 30 на 40"):
            self.assertFalse(self.e.plain_question(t), t)
        self.assertFalse(self.e.plain_question("Bigger", {"kind": "cad"}))
        self.assertTrue(self.e.plain_question("And why?", {"kind": "ask"}))

    def test_a_segment_without_hints_is_asked_about(self):
        man = self.e.SEGMENTS["book"].man
        old = man.pop("hints")
        try:
            self.assertFalse(self.e.plain_question("Why is the sky blue?"))
        finally:
            man["hints"] = old


if __name__ == "__main__":
    unittest.main()
