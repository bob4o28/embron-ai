"""about - what Embron knows about itself.

is_about(text)     is this message about Embron? "yes" (nothing else can be meant), "maybe" or None
facts(ctx, ...)    the facts for the model, read from the running system at that moment, so an update, a new segment,
                   another model or a changed setting is in the next answer without a change here

The model only gets the facts with a question about Embron. In every other answer they would cost time and small models
would steer the answer to them. The models themselves know nothing of this: the same model in another program is just that model.
"""
import re, time

NAME = r"(?:embron|емброн)"
CALLED = re.compile(rf"^\s*(?:(?:hey|hi|hello|ok|okay|здравей|хей|ей)[\s,]+)?{NAME}\s*[,:!.]\s*|\s*,\s*{NAME}\s*(?=[.!?]*\s*$)", re.I)      # spoken to, not about

# a question or a request to explain. "Make me a part" is an order, whatever else is in it
QUESTION = re.compile(r"^\W*(?:(?:and|so|but|then|ok|okay|please|а|и|но|добре|моля)[\s,]+)*(?:"
                      r"what|which|who|how|where|when|why|are|is|do|does|did|have|has|can you (?:tell|explain|describe|list)|could you (?:tell|explain|describe|list)|"
                      r"tell me|explain|describe|list|"
                      r"как|какв[аио]|какъв|кой|коя|кое|кои|къде|кога|защо|колко|на какв[ао]|на какъв|на кой|на коя|с какв[ао]|с какъв|с кой|с коя|от какво|от колко|"
                      r"разкажи|обясни|опиши|изброй|кажи|(?:можеш|може) ли да (?:ми )?(?:кажеш|обясниш|разкажеш|опишеш|изброиш)|\w+ ли)\b", re.I)

THING = (r"(?:system|structure|architecture|setup|design|versions?|updates?|features?|functions?|capabilit\w+|abilit\w+|skills?|tools?|segments?|modules?|parts|components|"
         r"(?:language |chat |ai |voice |speech )?models?|llms?|ai|brain|settings?|memory|notes|data|database|voices?|languages?|servers?|hardware|computers?|laptop|pc|gpu|graphics card|"
         r"worker|queue|backups?|status|name|limits?|limitations?|source code|code|privacy|security)")
SURE = re.compile(rf"\b(?:who|what) are you\b(?! (?:doing|making|waiting|working|talking|saying|trying|looking))|\bwho (?:made|built|created|wrote) you\b|\babout (?:yourself|{NAME})\b|"
                  r"\b(?:did|were|are) you (?:\w+ )?(?:cost|built|made|created|developed|programmed|trained)\b(?! (?:to|for|a|the)\b)|\bhow old are you\b|"
                  r"\bwhat (?:else |all )?(?:can|could|do) you (?:do|help|offer)\b|\bhow (?:can|could) you help\b|\bwhat can i (?:do|ask|use) (?:here|you|with you)\b|"
                  r"\bhow (?:do|does|are|is) (?:you|embron) (?:work|built|made|structured|organi[sz]ed|set up|put together|run|think|hear|listen|speak|talk|remember)\b(?! (?:out|with|on))|"
                  rf"\b(?:what|which) (?:\w+ ){{0,2}}{THING} (?:\w+ ){{0,3}}(?:are|do|does|is|can|have|has) (?:you|embron)\b|"
                  rf"\b(?:your|{NAME}(?:'s|s)?) (?:own |whole |current |main )?{THING}\b(?! (?:to|for) )|"
                  rf"\b(?:are you|do you|is embron|does embron) (?:\w+ ){{0,2}}(?:local|locally|offline|online|the internet|the cloud|open source|an? (?:\w+ )?(?:ai|robot|human|person|model|llm))\b|"
                  r"(?:какв[аио]|какъв|кой|коя|кое|кои) си(?: ти)?\b|разкажи (?:ми )?(?:повече )?за (?:себе си|теб|embron|емброн)|кой (?:те|го) е? ?(?:направи|създаде|направил|създал)|"
                  r"какво (?:друго |още |всичко )?(?:можеш|можете|умееш)\b(?! ли)|с какво (?:можеш да )?(?:ми )?помага\w*|как (?:работиш|си (?:направен|устроен|изграден|създаден)\w*|е (?:устроен|изграден|направен)\w* (?:embron|емброн)|(?:работи|функционира) (?:embron|емброн))|"
                  r"(?:твоят|твоя|твоята|твоето|твоите|тво[ий]) \w*(?:систем|структур|архитектур|верси|възможност|функци|умени|инструмент|сегмент|модул|модел|настройк|памет|бележк|данни|глас|език|сървър|хардуер|компютр|резервн|огранич|част|им[ее])\w*|"
                  r"(?:модел|верси|видеокарт|език|глас|сегмент|функци|инструмент|компютр|компютър|хардуер)\w* (?:\w+ ){0,2}(?:си|използваш|ползваш|имаш|говориш|работиш|върви[шт]е?)\b|"
                  r"(?:структурата|системата|архитектурата|версията|моделите|сегментите|настройките|възможностите|функциите) (?:ти\b|си\b|на (?:embron|емброн))", re.I)

YOU = re.compile(rf"\b(?:you|your|yours|yourself|{NAME}|ти|теб|тебе|те|твой|твоя|твоят|твоята|твоето|твоите|\w{{2,}}(?:аш|еш|иш|яш))\b", re.I)
SYSTEM = re.compile(rf"\b{THING}\b|\b(?:segment\w*|lm studio|comfyui|lightrag|lightcraft|tailscale|ntfy|cad mode|internet|online|offline|cloud|local(?:ly)?|asleep|sleeps?|wake|remember|stored?|kept|"
                    r"open webui|cadforge|flux)\b|"
                    r"систем|структур|верси|модел|сегмент|функци|възможност|настройк|памет|помниш|запомня|глас|сървър|видеокарт|лаптоп|компют|интернет|облак|локал|резервн|"
                    r"съхраня|пази[шт]|данни|cad режим|режим cad", re.I)

# "What happens when the PC is asleep?" and "Is CAD mode on?" are about this home, with or without "you"
THE_PC = re.compile(r"\b(?:the|my) (?:pc|computer|desktop|laptop) (?:\w+ )?(?:sleeps?|asleep|sleeping|off|awake|wakes?)\b|(?:компютърът|компютъра|лаптопът|лаптопа|pc-то) (?:\w+ )?(?:спи|заспи|изключен|буден|събуди)|"
                    r"\b(?:cad|game) mode\b|cad режим|режим(?:ът|а)? cad|\b(?:graphics|video) (?:card|memory) (?:\w+ ){0,2}(?:used|free|full|in use)\b|видео ?(?:картата|паметта)", re.I)

# "How do I save a note?" is about Embron's own notes
HOW_TO = re.compile(r"\bhow (?:do|can|should) i (?:\w+ ){0,3}(?:notes?|reminders?|timers?|backups?|briefing|segments?|voice|cad parts?|step files?)\b|"
                    r"как (?:да|мога да) (?:\w+ ){1,3}(?:бележк|напомня|таймер|резервн|бекъп|брифинг|сегмент|глас|step)", re.I)


def is_about(text):
    t = CALLED.sub("", text.strip())
    if not t:
        return None
    if SURE.search(t):
        return "yes" if QUESTION.search(t) and len(t) < 300 else "maybe"
    if re.search(NAME, t, re.I) or QUESTION.search(t) and (THE_PC.search(t) or HOW_TO.search(t)) or len(t) < 300 and QUESTION.search(t) and YOU.search(t) and SYSTEM.search(t):
        return "maybe"
    return None


def wanted(text, past):
    """Does this message need the facts? A short question right after one about Embron usually goes on about it ("and which one is faster?")."""
    if is_about(text):
        return True
    before = next((m["content"] for m in reversed(past) if m["role"] == "user"), "")
    return len(text.split()) <= 12 and bool(QUESTION.search(text)) and is_about(before) is not None


def gb(mb):
    return f"{mb / 1024:.0f} GB"


def roles(text):
    """The setting "What each model is for": "model = what for; other model = what for" -> {model: what for}."""
    return {k.strip().lower(): v.strip() for k, _, v in (x.partition("=") for x in re.split(r"[;\n]", text or "")) if k.strip() and v.strip()}


def model_lines(s, using):
    given = roles(s["conf"].get("MODEL_ROLES"))
    out = [f"- This answer is written by {using}, the model picked for this chat."]
    for m in s["models"]:
        what = next((v for k, v in given.items() if k in (m["id"].lower(), m["name"].lower())), None)
        fit = {"gpu": "fits on the graphics card", "mixed": "partly in normal memory, so slower", "big": "much bigger than the graphics card, so most of it runs in normal memory"}.get(m.get("fit"))
        out.append(f"- {m['name']} ({m['id']}): " + "; ".join(x for x in (
            f"for {what}" if what else "no purpose written down" if given else None, "the standard chat model" if m["id"] == s["conf"]["CHAT_MODEL"] else None,
            f"{m['params']} parameters" if m.get("params") else None, f"{m['size_gb']} GB" if m.get("size_gb") else None, fit) if x) + ".")
    known = {m["id"].lower() for m in s["models"]} | {m["name"].lower() for m in s["models"]}
    out += [f"- {k}: for {v}." for k, v in given.items() if k not in known]
    uses = (s["desktop"] or {}).get("uses") or {}
    out += [f"- {what}: {uses[k]}." for k, what in (("cad", "CAD parts are written by"), ("vision", "Drawings and part pictures are read by"), ("image", "Pictures are made and edited by")) if uses.get(k)]
    if s["models"]:
        out.append(f"- Embron does not switch chat models by itself: {s['owner']} picks one with the button above the message box, per chat.")
    return out


def now_lines(s):
    d, out = s["desktop"], []
    if d:
        g = d.get("gpu") or {}
        out.append("- The PC is awake. LM Studio " + ("answers." if d.get("lmstudio") else "does not answer.") +
                   (f" {g['used_mb'] / 1024:.1f} of {g['total_mb'] / 1024:.0f} GB graphics memory is in use." if g.get("total_mb") else "") +
                   (" CAD mode is on." if d.get("hold") else " CAD mode is off."))
    else:
        out.append("- The PC is asleep or off.")
    out.append(f"- Jobs waiting or running: {s['others']}. Embron has been running for {s['up']}.")
    return out + [f"- {x}" for x in s["live"]] + [f"- Segment with a problem: {k}: {v}" for k, v in s["errors"].items()]


def facts(ctx, using, how=False):
    """The facts as text for the model. using = the model that writes this answer, how = also the words that start things."""
    s = ctx.system()
    conf, d, who = s["conf"], s["desktop"] or {}, s["owner"]
    card = f" with {gb(d['gpu']['total_mb'])} of memory" if (d.get("gpu") or {}).get("total_mb") else ""
    can = {k: v for k, v in s["voice"].items() if v}
    voice = ("Voice: " + " and ".join([*(["speaks with Supertonic 3 (voice \"" + conf["VOICE"] + "\")"] if can.get("speak") else []),
                                      *(["listens with NVIDIA Parakeet"] if can.get("hear") else [])]) +
             ", in English and Bulgarian. It runs on the PC while that is awake and on the laptop otherwise.") if can else "Voice: not installed."
    desk = lambda x: "PC" if "desktop" in x["needs"] else "laptop"
    lines = [
        "\n\nFACTS ABOUT YOURSELF, read from the running system just now. In the question \"you\" can mean Embron as a whole. Speak as Embron, in the first person, "
        "and answer only what was asked, without a summary of the rest. Use only these facts about yourself, never guesses or your training: if exactly what was asked "
        "is not here, say in a few words that you don't know it. When asked what you can do, name the most useful segments, such as CAD parts and pictures, not only chatting. "
        "The language model is one part of you, not who you are. If the message is about something else, ignore the facts.",
        f"What you are: Embron, version {s['version']}, {who}'s private AI platform at home. Everything runs on {who}'s own computers, without a cloud service. Embron's code is open source (MIT).",
        "Structure:",
        "- An always-on Linux laptop runs the core: the web app, the chat, the job queue, the notes and reminders (SQLite database), the voice and the backups. It works while the PC sleeps.",
        f"- A Windows PC with a graphics card{card} does the heavy work. A program there, the CadForge worker, takes jobs from the laptop, one at a time. LM Studio on the PC runs the language models"
        + (", ComfyUI makes the pictures" if any(x["id"] == "image" for x in s["segments"]) else "") + (", LightRAG searches the books" if any(x["id"] == "book" for x in s["segments"]) else "") + ". "
        + ("The laptop wakes the PC when a job needs it." if s["can_wake"] else "The laptop can't wake the PC: that is not set up."),
        f"- {who} opens Embron in a browser on any device in the private Tailscale network" + (", and gets messages on the phone through ntfy." if s["phone"] else "."),
        "- The way of a message: the laptop answers simple things itself (time, sums, timers, notes). Other messages go to the segment that fits, else to the chat model on the PC.",
        f"- {voice}",
        "- CAD mode keeps Embron off the graphics card while a CAD program or a game needs it. Jobs wait until \"Embron back\".",
        "Segments (what you can do; each is a module of its own, and new ones can be added):",
        *(f"- {x['name']} [{desk(x)}]: {x['about']}" for x in s["segments"] if x["about"]),
        "Models:", *model_lines(s, using),
        f"Memory: {s['notes']} saved notes, of which the ones that match a message are used, and the last messages of the same chat. You don't learn from chats by yourself: \"remember ...\" saves a note.",
        "Limits: no internet search. This chat answer can't change settings or make files; the segments do the work. The chat model can be wrong with facts and sums.",
        "Settings now: " + "; ".join(f"{label}: {value}" for label, value in s["settings"]) + ".",
        *(["Words that start things:", *(f"- {x}" for x in s["help"])] if how else []),
        "Right now:", *now_lines(s)]
    return "\n".join(lines)


def how(text):
    """Is it a question about how to use something? Then the words that start things are worth their reading time."""
    return bool(re.search(r"\bhow (?:do|can|should|to)\b|\bcommands?\b|\bwhat (?:do|can|should) i (?:say|type|write|ask)\b|\bкак (?:да|мога|се)\b|команд|какво да (?:кажа|напиша|питам)", text, re.I))
