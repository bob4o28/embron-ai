# Embron: setup guide

![The whole system](docs/system.png)

Embron is your home AI platform. It runs on an always-on Linux laptop and you open it in a browser on the phone, the PC or any device in your tailnet. When a job needs the graphics card, it wakes the Windows PC, gives it the job and shows you the result.

![The app on a phone](docs/app.png)

**You do four things:** install the worker on the PC, get two answers from the laptop, double-click one file on the PC, and open the app on the phone.

## What you need

- A Linux laptop or small computer that stays on (Debian, Ubuntu or similar; Python 3 is all it needs), with [Tailscale](https://tailscale.com) on it.
- A Windows PC with an NVIDIA graphics card (12 GB is comfortable), [LM Studio](https://lmstudio.ai) with the model `qwen/qwen3.5-9b`, and [Python 3.12](https://www.python.org/downloads/).
- Tailscale on your phone.
- Optional: ComfyUI with FLUX.2 Klein for pictures, LightRAG for books, your own ntfy server for phone messages.

**Get the files on the PC:** on the GitHub page press **Code**, then **Download ZIP**. Right-click the file, **Extract All**. The folder with this guide in it is called "the kit" below.

**Your own addresses (optional):** copy `my-setup.conf.example`, name the copy `my-setup.conf` and fill in what you want, such as your laptop's name. Both installers read it, and Git ignores it, so it stays on your PC.

---

## Step 1. On the Windows PC: the worker

1. In LM Studio, download `qwen/qwen3.5-9b`, set its context length to **8192** and leave "Just-in-time model loading" on.
2. Right-click Start, open **Terminal (Admin)**, go to the `desktop` folder of the kit and run:

```
powershell -ExecutionPolicy Bypass -File .\install-cadforge.ps1
```

It installs into `%USERPROFILE%\CadForge`, makes a secret token, opens port 6710 for your home network and tailnet only, and starts by itself when you sign in. It starts LM Studio's server if it is not running.

## Step 2. On the laptop: get ready

Open a terminal and type these two lines, one at a time:

```
whoami
sudo systemctl enable --now ssh
```

- The first line prints your **user name** on the laptop. Write it down.
- The second one lets the PC connect to the laptop. It asks for your password. Nothing shows while you type it; that is normal.

## Step 3. On the Windows PC: copy and install

1. Open the kit folder in File Explorer.
2. Double-click **`install-on-laptop.cmd`**. If Windows shows a blue "protected your PC" box, click **More info**, then **Run anyway**.
3. A black window opens. It asks:

| It asks | You type |
|---|---|
| `The laptop's Tailscale name or its address` (first time only) | for example `my-laptop` |
| `Your user name on the laptop` | the name from step 2 |
| `Are you sure you want to continue connecting` (first time only) | `yes` |
| `password:` | your laptop password, then Enter |
| `password:` again | the same one (the second connection) |
| `[sudo] password for ...` | the same one (to install) |
| `Give Embron a voice ... [Y/n]` (first time only) | Enter for yes. It downloads 620 MB and needs 1.3 GB of free space while it installs |

4. When it is done it prints the address of your app, for example `https://my-laptop.your-tailnet.ts.net:8443`.

That one file copies Embron to the laptop, gives it the PC's token and network address (from the network card that leads to your router), installs it, starts it, and sets up the safe https address. Run it again any time to update. Your settings, notes and results stay.

You can add the voice later with `sudo bash /opt/embron/voice-setup.sh` on the laptop, and take it off with `sudo bash /opt/embron/voice-setup.sh remove`.

## Step 4. On the phone: make it an app

1. Check that Tailscale is on.
2. Open the address from step 3 in **Chrome**.
3. Tap the **three dots**, then **Add to Home screen**, then **Install**.

Embron now opens full-screen from its own icon. On other devices, just open the same address in a browser.

4. Tap **Talk** once. When the phone asks, **allow the microphone**. The voice needs the `https://` address.

**For messages on the phone** (part ready, reminders, power cut): run your own [ntfy](https://ntfy.sh) server with a login, put its address and token in `NTFY_URL` and `NTFY_TOKEN` in `/etc/embron.conf`, and in the ntfy app tap **+**, topic `embron`, **Use another server**. Don't use a public ntfy topic: whoever can write to it gives Embron orders.

## Step 5. Try it

Type these in the box on the home screen:

- `L bracket 2 mm, legs 50 and 40, 30 wide, four 6 mm holes in the 50 leg on a 20 x 15 pattern`
- then, in the same chat: `make the holes 8 mm`
- `draw a polished spun copper lamp shade on a workbench`
- `remind me in 10 min to check the lathe`
- `напомни ми утре в 8 да купя листове`
- `remember the big press brake takes 3 mm minimum inner radius`

Then tap **Briefing** on the home screen, and try **Talk**: tap the core, say what you need, and it answers aloud.

---

## Other ways to copy the files to the laptop

Only if the double-click in step 3 does not work.

**With one command.** On the PC, open the kit folder, click in the address bar, type `powershell` and press Enter. Then type this, with your laptop user name in place of `NAME`:

```
scp -r laptop NAME@my-laptop:embron-kit
```

`scp` means "copy over SSH". `-r laptop` is the folder to copy, `NAME@my-laptop` is who and where, and `embron-kit` is the folder name it gets in your home folder on the laptop.

**With a USB stick.** Copy the `laptop` folder to the stick, plug it into the laptop, open the stick in the file manager, and drag the folder to your Home folder. Rename it to `embron-kit`.

**Then install.** On the laptop:

```
cd ~/embron-kit
sudo bash embron-setup.sh
```

After a copy by hand Embron doesn't have the PC's token yet. On the PC, open `%USERPROFILE%\CadForge\app\cadforge.json` in Notepad and copy the text after `"token"`. On the laptop, run `sudo nano /etc/embron.conf`, paste it between the quotes of `CADFORGE_TOKEN=""` and fill in `DESKTOP_IP` and `DESKTOP_MAC` (on the PC: `ipconfig /all`). Press Ctrl+O, Enter, Ctrl+X, then run `sudo systemctl restart embron`.

---

## What is in the app

| Screen | What you do there |
|---|---|
| **Home** | See if the PC sleeps, is ready or is working. The rings show how busy the laptop and the graphics card are, and the dots are today's reminders. Ask anything, or tap **Briefing**. Wake it or put it to sleep |
| **Talk** | Speak with it. A part you ask for appears as a hologram you can turn. "Keep listening after an answer" makes it a conversation |
| **Chat** | Write normally, in English or Bulgarian. The button above the message box picks the model for that chat and turns "think before answering" on or off. Parts and pictures appear in the chat, and "make the holes 8 mm" changes the last part |
| **Jobs** | Everything that was made, live progress, Cancel, Run again |
| **Tools** | The segments: CAD parts, Pictures, Photo editing, Books, Notes, Reminders, Home lab. Also links to Open WebUI and your other apps |
| **Settings** | Voice, its speed and the briefing's language. Sleep time, model, "think before answering", services to watch, connection check |

Good to know:

- **Let the PC sleep, don't shut it down.** From sleep it wakes with everything running. After a shutdown Windows waits at the login screen and nothing starts.
- Embron puts the PC to sleep only if Embron woke it and nobody has used it for 20 minutes. Change that in Settings.
- Give every dimension in mm and say what it is measured to: "outside", "inner diameter at the rim".
- Flat blanks and spinning blanks are estimates. Check them against your own tables.
- The chat uses a small local model and gets sums wrong. For a flat blank, ask for the part instead (`cad L bracket ...`): that one is calculated.

## If something goes wrong

| You see | Do this |
|---|---|
| "The laptop did not answer on SSH" | Laptop on and on the Wi-Fi? Run `sudo systemctl enable --now ssh` on it |
| "Permission denied" when copying | Wrong user name or password. Double-click the file again |
| The app does not open on the phone | Turn on Tailscale on the phone |
| "Tailscale HTTPS did not start" | Open https://login.tailscale.com/admin/dns, turn on **HTTPS Certificates**, run step 3 again. Until then use `http://my-laptop:8095` |
| "The desktop is not answering", but the PC is on | On the PC, in PowerShell: `Start-ScheduledTask "CadForge worker"` |
| The PC does not wake | Embron needs the PC on a cable, and Wake-on-LAN on in Windows and the BIOS. |
| "LM Studio on the PC is not answering" in the chat | Open LM Studio on the PC, go to **Developer** and start the server, then tap **Try again** |
| The microphone does nothing | Open the `https://` address, not `http://`. In Chrome tap the icon left of the address, **Permissions**, and allow the microphone |
| "The voice is not installed on the laptop yet" | On the laptop: `sudo bash /opt/embron/voice-setup.sh` |
| The voice starts slowly | The first sentence after a quiet time takes a few seconds, because it loads the voice again |
| Embron itself does not run | On the laptop: `sudo journalctl -u embron -n 30` shows why |

---

## Add a new segment later

A segment is one folder on the laptop. It gets its own page, form, jobs and place in the menu, and the rest stays as it is. Start one with:

```
sudo -u embron python3 /opt/embron/embron.py --new laser "Laser cutter"
```

The folder appears in `/srv/embron/segments/laser`, and updates never touch it. `laptop/segments/README.md` explains every part, including work that runs on the PC's graphics card.

## Optional extras

**Pictures.** Install the portable ComfyUI with the FLUX.2 Klein 4B files, and put its folder in `COMFY_DIR` in `my-setup.conf` (or `comfy_dir` in `cadforge.json`).

**Photo editing.** This segment drives a script of your own: a folder with `lightcraft_ai.py`, `Inbox` and `Out`, set as `lightcraft_dir` in `cadforge.json`. The script is not part of this project. Photo jobs may only read folders listed in `photo_roots` (your Pictures folder if you set nothing). If you don't have one, set `SEGMENTS_OFF="photos"`.

**Books.** Install LightRAG in `%USERPROFILE%\LightRAG`. In its `.env` set `LLM_MODEL=qwen/qwen3.5-9b`, start it, and upload the chapters at http://localhost:9621/webui. It takes many hours, so start it before bed.

**Open WebUI (optional).** Workspace, Tools, **+**, paste `openwebui/embron_tool.py`, Save. In its Valves set `EMBRON_URL` to `http://my-laptop:8095`. Only turn it on for your own models: whoever can use the tool can wake the PC.

## Where things are

| What | Where |
|---|---|
| Embron | laptop: `/opt/embron` (app), `/etc/embron.conf` (settings), `/srv/embron` (results, notes, your segments), `/opt/embron-voice` (the voice) |
| Worker | PC: `%USERPROFILE%\CadForge\app`, its settings and token in `cadforge.json`, its log in `%USERPROFILE%\CadForge\cadforge.log` |
| Finished parts | in the app, and on the PC in `Documents\CadForge Inbox` |

## Safety

- The app answers only your tailnet and the laptop itself. It has no password of its own, so everyone you let into your tailnet can use it. Never turn on Tailscale Funnel for its port (it refuses those visitors, but don't rely on that alone).
- The worker on the PC answers only private networks and the tailnet, and only with the token. Keep port 6710 off the internet.
- [SECURITY.md](SECURITY.md) says what is protected, how, and what is not.
- Your original photos are never changed. Embron edits copies.

## Remove it

- Laptop: `sudo systemctl disable --now embron && sudo tailscale serve --https=8443 off && sudo rm -rf /opt/embron /opt/embron-voice /etc/embron.conf /etc/systemd/system/embron.service`. Results and notes stay in `/srv/embron`.
- PC: in PowerShell (Admin): `Unregister-ScheduledTask "CadForge worker"` and `Remove-NetFirewallRule -DisplayName "CadForge worker"`, then delete `%USERPROFILE%\CadForge`.
