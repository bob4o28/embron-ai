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


if __name__ == "__main__":
    unittest.main()
