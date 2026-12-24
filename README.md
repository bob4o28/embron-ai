# Embron

A home AI platform that runs on your own computers. An always-on Linux laptop holds the app, the job queue and your notes. A Windows PC with a graphics card does the heavy work and sleeps the rest of the time. You use it from a browser on your phone or any other device in your [Tailscale](https://tailscale.com) network.

![The app on a phone](docs/app.png)

Embron needs no cloud service or subscription. The models run in [LM Studio](https://lmstudio.ai) on your PC.

## What it does

- **Chat** with a local model, and pick the model for each chat.
- **Talk to it** in English or Bulgarian. It listens and answers aloud with a voice that runs on the laptop. No sound leaves your network.
- **CAD parts** from a description: a STEP file, a 3D view, sizes, and an estimate of the flat or spinning blank. "Make the holes 8 mm" changes the last part.
- **Pictures** with FLUX.2 in ComfyUI.
- **Books**: questions answered from documents you loaded into LightRAG.
- **Briefing**: one tap, and it tells you what is running, what finished and what is next today.
- **Notes, reminders and a home lab view**, with messages to your phone through your own ntfy server.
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
| `laptop/` | The platform: `embron.py` (Python standard library only), the web app, the segments, the installer, and the optional voice (`voice.py`) |
| `desktop/` | The PC worker, with CadForge, the text-to-CAD loop built on [CadQuery](https://github.com/CadQuery/cadquery) |
| `openwebui/` | An optional tool for Open WebUI |
| `examples/` | Parts and a picture it made, as they came out |
| `tests/` | Tests for who gets in, what they can reach, and what a CAD script may do |

## Good to know

- Parts, sizes and blanks come from a small language model and simple formulas. CadForge measures every part against the request, but check it yourself before you cut metal.
- Embron has no password of its own. Your tailnet is the door. Read [SECURITY.md](SECURITY.md) before you install it.
- The voice is optional. It needs about 850 MB on the laptop's disk and about 1.2 GB of memory while it is in use, and it frees the memory after ten quiet minutes.
- It is a personal project, tested on one laptop and one PC.

## Tests

```
python3 tests/test_security.py      any Python 3
python3 tests/test_words.py         any Python 3
python tests/test_runner.py         a Python that has CadQuery
```

## License

[MIT](LICENSE). The bundled fonts, and the voice models the installer downloads, have their own licenses, see [THIRD-PARTY.md](THIRD-PARTY.md).
