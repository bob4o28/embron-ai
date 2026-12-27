# Embron

A home AI platform that runs on your own computers. An always-on Linux laptop holds the app, the job queue and your notes. A Windows PC with a graphics card does the heavy work and sleeps the rest of the time. You use it from a browser on your phone or any other device in your [Tailscale](https://tailscale.com) network.

![The app on a phone](docs/app.png)

Embron needs no cloud service or subscription. The models run in [LM Studio](https://lmstudio.ai) on your PC.

## What it does

- **Chat** with a local model, and pick the model for each chat.
- **Talk to it** in English or Bulgarian. It listens and answers aloud with a voice that runs on the PC while it is awake, and on the laptop while it sleeps. No sound leaves your network.
- **CAD parts** from a description: a STEP file, a 3D view, sizes, and an estimate of the flat or spinning blank. "Make the holes 8 mm" changes the last part.
- **Drawing to part**: photograph a drawing or a hand sketch. It reads the sizes, you check them next to the picture, and it builds the STEP file from the numbers you confirmed.
- **Shop calculator**: flat lengths (DIN 6935 or your own bend table), spinning blanks, weight, press force and cost. The numbers come from formulas, not from the model, and it works while the PC sleeps.
- **CAD mode**: one tap keeps Embron off the PC's graphics card while you work in CAD or play a game. Jobs wait in line, and another tap brings Embron back.
- **Pictures** with FLUX.2 in ComfyUI: made from a description, or a picture of yours changed with words ("put it on a dark background").
- **Books**: questions answered from documents you loaded into LightRAG.
- **It knows itself**: ask what it is, how it is built, which models it uses, how it is set or what is running. The facts come from the running system at that moment, and only Embron has them, not the same model in another program.
- **Quick answers**: the time, sums, timers and what is running, at once and without waking the PC.
- **Briefing**: one tap, and it tells you what is running, what finished and what is next today.
- **Notes, reminders and a home lab view**, with messages to your phone through your own ntfy server.
- **Backups and a self-check**: a copy of your notes, chats and settings every night, on the laptop and on the PC, and a message when something stops or a disk fills up.
- **Photo editing** with a script of your own (not included).

It wakes the PC when a job needs it and puts it back to sleep afterwards.

![How the parts fit together](docs/system.png)

## Install

[GUIDE.md](GUIDE.md) goes through it step by step: one script on the PC, one double-click that sets up the laptop, and the address to open on your phone.

## Add your own segment

Everything Embron can do is a **segment**: one folder with a `segment.json`, and if needed a `segment.py` and a `ui.js`. A new one gets its own page, form, jobs and place in the menu without changes to the rest. [laptop/segments/README.md](laptop/segments/README.md) explains how.

## What is where

| Folder | What is in it |
|---|---|
| `laptop/` | The platform: `embron.py` (Python standard library only), the web app, the segments, the installer, the backups (`backup.py`), and the optional voice (`voice.py`) |
| `desktop/` | The PC worker, with CadForge, the text-to-CAD loop built on [CadQuery](https://github.com/CadQuery/cadquery) |
| `openwebui/` | An optional tool for Open WebUI |
| `examples/` | Parts and a picture it made, as they came out |
| `tests/` | Tests for who gets in, what they can reach, whether a backup comes back, what a CAD script may do, and whether confirmed sizes become exactly that part |

## Good to know

- Parts, sizes and blanks come from a small language model and simple formulas. CadForge measures every part against the request, but check it yourself before you cut metal.
- Sizes read from a drawing are a proposal. Nothing is built until you confirm them.
- Embron has no password of its own. Your tailnet is the door. Read [SECURITY.md](SECURITY.md) before you install it.
- The voice is optional. It needs about 850 MB on the laptop's disk and about 1.2 GB of memory while it is in use, and it frees the memory after fifteen quiet minutes.
- It is a personal project, tested on one laptop and one PC.

## Tests

```
python3 tests/test_security.py      any Python 3
python3 tests/test_words.py         any Python 3
python3 tests/test_about.py         any Python 3
python3 tests/test_gpu.py           any Python 3
python3 tests/test_mode.py          any Python 3
python3 tests/test_edit.py          needs Pillow
python3 tests/test_backup.py        any Python 3, on Linux
python3 tests/test_calc.py          any Python 3
python tests/test_runner.py         a Python that has CadQuery
python tests/test_drawing.py        a Python that has CadQuery
```

## License

[MIT](LICENSE). The bundled fonts, and the voice models the installer downloads, have their own licenses, see [THIRD-PARTY.md](THIRD-PARTY.md).
