"""What Embron knows about itself: which messages get the facts, what is in them, and who gets them.

    python3 tests/test_about.py     Python 3 only
"""
import json, os, socket, sys, time, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_security import TOKEN
from test_mode import Mode, Studio
from test_words import load

A = load("ask").A

YES = """How much did you cost?|When were you made?|What are you?|Who are you?|What can you do?|Embron, what can you do?|How do you work?|How are you built?|Tell me about yourself|Explain your structure
What is your system and structure?|Which model are you using?|What models do you have?|What version are you?|What is your version?|Which version of Embron is this, what are your features?
What segments do you have?|Describe your architecture|What are your limits?|Do you work offline?|Are you a language model?|Who made you?|What graphics card do you use?|How do you remember things?
How does Embron work?|What are your settings?|What can I ask you?|Can you tell me about your tools?|Is Embron open source?|Does Embron use the cloud?|What languages do you speak?
Какво си ти?|Кой си ти?|Какво можеш да правиш?|Как работиш?|Как си направен?|Разкажи ми за себе си|Каква е твоята структура?|Кой модел използваш?|Какви модели имаш?|Коя версия си?
Каква е версията ти?|Какви са твоите функции?|Какви сегменти имаш?|Кой те е създал?|Как работи Емброн?|Опиши структурата си|Емброн, какви са твоите възможности?""".replace("\n", "|").split("|")
MAYBE = """How do I save a note?|Как да запазя бележка?|Is CAD mode on, and how much graphics memory is used?|Включен ли е CAD режимът?|What happens when the PC is asleep?|Какво става, когато компютърът спи?|Where are my notes kept, do you store them on the laptop?|Do you still work when the computer is asleep?|Which of your models is best for Bulgarian?|Did you make a backup?|Is Embron ok?
Работиш ли без интернет?|Къде пазиш данните ми?|Помниш ли какво ти казах вчера?""".replace("\n", "|").split("|")
NO = """What is the capital of France?|Embron, what is the capital of France?|Why is the sky blue, Embron?|Make me a flange 150 mm wide|Can you make a flange?|Translate good morning to Bulgarian|Tell me a joke
Use your tools to make a bracket 40 x 40|Draw a red car|How do I sharpen a drill?|What is a language model?|Which laptop is good for CAD?|How are you?|Каква е разликата между струг и фреза?|Преведи: добро утро
Емброн, колко е висок Еверест?|Направи ми скоба 2 мм|Кой е президент на Франция?|How does a lathe work?|What parts does a gearbox have?|Как се прави супа?""".replace("\n", "|").split("|")


class Asked(unittest.TestCase):
    def test_about_embron(self):
        for t in YES:
            self.assertEqual(A.is_about(t), "yes", t)
        for t in MAYBE:
            self.assertIsNotNone(A.is_about(t), t)

    def test_about_something_else(self):
        for t in NO:
            self.assertNotEqual(A.is_about(t), "yes", t)
        for t in set(NO) - {"Use your tools to make a bracket 40 x 40"}:
            self.assertIsNone(A.is_about(t), t)

    def test_the_next_question(self):
        past = [{"role": "user", "content": "What models do you have?"}, {"role": "assistant", "content": "Three."}]
        self.assertTrue(A.wanted("And which one is the fastest?", past))
        self.assertTrue(A.wanted("А коя е най-бърза?", past))
        self.assertFalse(A.wanted("Write a poem about spring", past))
        self.assertFalse(A.wanted("And which one is the fastest?", [{"role": "user", "content": "Compare a car and a train"}]))

    def test_roles(self):
        self.assertEqual(A.roles("a/b = daily work; Big = hard questions\n c=x=y;;broken"), {"a/b": "daily work", "big": "hard questions", "c": "x=y"})


class Told(Mode):
    """With the app, the worker and a stand-in for LM Studio, as in test_mode.py."""

    def last(self, text, **more):
        Studio.asked.clear()
        jid = self.api("POST", "jobs", {"kind": "auto", "text": text, **more})["id"]
        for _ in range(100):
            j = self.api("GET", f"jobs/{jid}")
            if j["status"] in ("done", "failed"):
                break
            time.sleep(0.1)
        self.assertEqual(j["status"], "done", j["result"])
        return Studio.asked

    def test_facts(self):
        self.api("POST", "settings", {"MODEL_ROLES": "m = everyday questions", "GPU_IDLE_MIN": "7"})
        asked = self.last("What models do you have?")
        self.assertEqual(len(asked), 1, "nothing has to sort this question")
        told = asked[0]["messages"][0]["content"]
        version = self.api("GET", "app")["version"]
        for x in (f"version {version}", "- m (m): for everyday questions", "Notes [laptop]", "Free the graphics card after: 7 idle minutes", "CAD parts are written by: m",
                  "Pictures are made and edited by: flux", "CAD mode is off", "There is no backup yet", "Jobs waiting or running: 0"):
            self.assertIn(x, told)
        for private in (TOKEN, "TOKEN", "127.0.0.1", socket.gethostname()):
            self.assertNotIn(private, told)
        self.assertLess(len(told), 9000)

    def test_only_when_asked(self):
        self.assertNotIn("FACTS ABOUT YOURSELF", json.dumps(self.last("Why is the sky blue?")))

    def test_only_in_embron(self):
        self.assertNotIn("FACTS ABOUT YOURSELF", json.dumps(self.last("What models do you have?", source="openwebui")))


for n in [n for n in dir(Mode) if n.startswith("test_")]:      # they run in test_mode.py
    setattr(Told, n, None)
del Mode

if __name__ == "__main__":
    unittest.main()
