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

It also offers to let the PC do the voice while it is awake. That is faster than the laptop, runs on the processor and takes no graphics memory. It downloads 800 MB once, into `CadForge\voice`.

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
| `Give Embron a voice ... [Y/n]` (first time only) | Enter for yes. It downloads 800 MB and needs 1.3 GB of free space while it installs |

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
| **Home** | See if the PC sleeps, is ready or is working. The rings show how busy the laptop and the graphics card are, and the dots are today's reminders. Ask anything, or tap **Briefing**. Wake it, put it to sleep, or turn on **CAD mode** |
| **Talk** | Speak with it. Opening this screen wakes the PC (you can turn that off in Settings). A part you ask for appears as a hologram you can turn. "Keep listening after an answer" makes it a conversation |
| **Chat** | Write normally, in English or Bulgarian. The button above the message box picks the model for that chat and turns "think before answering" on or off. Parts and pictures appear in the chat, and "make the holes 8 mm" changes the last part, "make the background darker" the last picture |
| **Jobs** | Everything that was made, live progress, Cancel, Run again |
| **Tools** | The segments: CAD parts, Drawing to part, Shop calculator, Pictures, Photo editing, Books, Notes, Reminders, Home lab, Backup and check. Also links to Open WebUI and your other apps |
| **Settings** | Voice, its speed and the briefing's language. Sleep time, model, "think before answering", services to watch, connection check |

## Ask Embron about itself

"What are you?", "How are you built?", "Which model are you using?", "What version are you?", "Is CAD mode on?", "Какво можеш да правиш?" Type it or say it. Embron looks at itself first (its version, segments, models, settings, backups and what is running) and gives those facts to the model together with your question, so the answer is right again after an update or a changed setting.

- Only Embron's own app and phone messages do this. The same model in LM Studio or Open WebUI knows nothing about it.
- Under Settings, **What each model is for**, write your own division, one line for each model: `qwen/qwen3.5-9b = everyday questions`. Embron tells you about it; it does not switch models by itself.
- The chat model needs the PC, so in CAD mode these questions are refused like any other chat question. "status" and "help" always work.

## CAD mode: the whole graphics card for you

Before you open a big assembly or a game, tap **CAD mode** on Home, or say "CAD mode" or "game mode" ("режим CAD", "режим игра"). To end it, tap **Bring Embron back** or say "Embron back" ("върни Емброн").

While it is on:

- The chat model and ComfyUI's models leave the graphics card, and Embron loads none until you end it. If a job or an answer is going on, it is finished first. Cancel the job if you don't want to wait.
- Parts, pictures and other jobs for the PC wait in line. They start when you bring Embron back.
- Chat questions are refused with a short message. Notes, reminders, sums, the shop calculator and the briefing go on, and the laptop does the voice.
- Embron does not put the PC to sleep, so a long calculation can run.

It ends by itself when the PC has slept or restarted, and after 12 hours. Jobs that waited start then, and they can wake the PC. CAD mode only holds back Embron: a model you load in LM Studio yourself, or through Open WebUI, still takes graphics memory. ComfyUI itself keeps a small part of the card while it is open.

## Edit a picture with words

Open **Pictures**, tap **Edit a picture**, choose up to 4 and write what should change. The result appears next to the picture you started from. **Edit this picture** on a finished job goes on from its result, and in a chat you can write "make the background darker" after a picture.

- Say what must stay: "Replace the background with light grey. Keep the part exactly as it is."
- The picture is painted again as a whole, so small text and fine detail can change. Don't use it to prove how a real part looks.
- The result has about 1 megapixel, or 2 with **large**. Your own file is not touched.
- JPG, PNG and WEBP work. For RAW files and whole shoots there is **Photo editing**.

## From a drawing or a photo to a part

1. Open **Drawing to part** and tap **Choose picture**. On a phone you can take the photo right there. A PDF works too.
2. Tap **Read the drawing**. It takes about 20 seconds when the PC is awake.
3. Compare the sizes with the picture and correct what is wrong. An orange box is a size it is not sure about. Above the form it lists numbers that are written on the drawing but have no place in the form.
4. Tap **The sizes are right, build it**. The part is made from exactly these numbers, measured, and shown next to your drawing.

| To get a good reading | Why |
|---|---|
| Send one part at a time | It mixes up the sizes of two parts |
| Hold the phone above the paper, with the text upright, and get the whole sheet in the picture | It then cuts out the sheet and pulls it straight |
| Say what the picture can't: "the sheet is 2 mm", "only the part on the left" | Write it under **Anything it should know** |
| Pick the **Kind of part** if it guessed wrong, with **Read it again** | Each kind has its own list of sizes |

It knows discs and flanges, turned parts, flat plates, blocks with a pocket or a bore, L, U and Z profiles, and spun parts. Other parts are built from a description, which it writes for you to correct. A slot, a thread or a second row of holes goes under **Anything else on the part**: the model adds that, so check it in the 3D view.

## The shop calculator

Open **Shop calculator** under Tools, or ask in the chat in English or Bulgarian. It runs on the laptop, so the PC can sleep.

| You ask | It answers |
|---|---|
| `flat length of 50 x 40, 2 mm steel, radius 2` | 86.16 mm, and where the bend line is |
| `заготовка за чаша диаметър 100, дълбочина 50, 1,5 мм мед` | the disc to cut for spinning |
| `weight of a plate 200 x 100 x 2 stainless` | 0.316 kg |

A clear question is answered at once. For a question in freer words the chat model picks out the sizes, and the formulas do the rest. The answer repeats the sizes it used and says what it assumed, so check that line.

**Make it yours, under My tables:**

1. **Test bend.** Bend one strip, measure both legs on the outside and fill in the sizes. From then on every bend in that sheet uses your own number.
2. **Materials.** Fill in your price per kg. Densities and strengths are textbook values; correct them if you have better ones.
3. **Hourly rates,** overhead and markup, for the cost page. There are no made-up prices: without yours it asks.

Without a row in your table a bend is worked out with DIN 6935. The CAD parts segment uses a fixed K-factor of 0.44, so its flat length can differ by a few tenths of a millimetre per bend. The calculator shows both. You can switch it to the fixed K-factor under My tables.

A spinning blank is counted with equal volume and no thinning, plus the trim allowance you give it. For a cone it also shows the sheet for shear spinning (sine law). The press force is the usual rule for air bending, not your press maker's chart.

Good to know:

- **Let the PC sleep, don't shut it down.** From sleep it wakes with everything running. After a shutdown Windows waits at the login screen and nothing starts.
- Embron puts the PC to sleep only if Embron woke it and nobody has used it for 20 minutes. Change that in Settings.
- Give every dimension in mm and say what it is measured to: "outside", "inner diameter at the rim".
- Flat blanks and spinning blanks are estimates. Check them against your own tables.
- The chat model gets sums wrong. Bends, spinning blanks, weights and press force go to the **Shop calculator** instead, also when you ask in the chat.

## Backups, and a warning when something stops

Both work by themselves after the install. You find them under **Tools**, **Backup and check**.

**Backups.** Every night at 3 Embron copies your notes, chats, reminders, job list, settings and your own segments. It keeps one on the laptop and puts a second one on the PC (`CadForge\backups`) the next time the PC is awake. It keeps two weeks of backups, then one a week for eight weeks. The installer also makes one before each update.

- **Go back to a backup:** tap **Go back** next to it, then **Go back to this**. What you have now is saved first, so you can undo it. Reminders whose time has passed and unfinished jobs don't start again.
- **A new or empty laptop:** install Embron as in step 3, wake the PC, open **Backup and check** and choose a copy that says "only on the PC". Run `sudo python3 /opt/embron/backup.py restore` instead if you also want your own segments and `/etc/embron.conf` back.
- **Embron does not start any more:** the same command works without the app. It shows the list, and you add the number: `sudo python3 /opt/embron/backup.py restore 1`.

Not in a backup: finished parts and pictures (the parts are also on the PC), the voice, and passwords and tokens. After a new install `install-on-laptop.cmd` brings the PC's token by itself. Put `NTFY_TOKEN` in `/etc/embron.conf` again by hand, or keep it in your `my-setup.conf`.

**The self-check** looks every ten minutes at Embron's own parts, the queue, the backups, the worker and LM Studio on the PC, and the free space on the disks. When something is wrong twice in a row you get one message on the phone, and one more when it works again. It sends nothing between 22:00 and 8:00. The PC can only be checked while it is awake. If Embron itself hangs, the laptop starts it again after five minutes.

If you use a monitor for your services, let it watch `http://127.0.0.1:8095/api/health` on the laptop. It is the one thing Embron can't tell you itself: that it is not running. For your other services leave "Also when one of the services to check stops" off, or you get every message twice.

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
| "The desktop doesn't know this kind of work yet" | The PC has an older version. Run `install-cadforge.ps1` from the newest kit there |
| The microphone does nothing | Open the `https://` address, not `http://`. In Chrome tap the icon left of the address, **Permissions**, and allow the microphone |
| "The voice is not installed on the laptop yet" | On the laptop: `sudo bash /opt/embron/voice-setup.sh` |
| The voice starts slowly | After a quiet time the voice and the chat model load again. Opening **Talk** starts that, so give it a moment. "Show how long each answer took" in Settings tells you where the time goes |
| It answers before you are done | Settings, This device, "Pause before it answers": Long |
| A game has too little graphics memory | The chat model leaves the card within 10 to 15 seconds when another program needs the memory, and 45 seconds after the last question when something fills the screen. To keep it free the whole time, turn on **CAD mode**. To free it once: **Free the graphics card** on Home, or say "free the graphics card" |
| Embron itself does not run | On the laptop: `sudo journalctl -u embron -n 30` shows why. If it says "file is not a database" or "malformed", go back to a backup: `sudo python3 /opt/embron/backup.py restore` |
| "The PC has an older version" next to Backup on the PC | Run `install-cadforge.ps1` from the newest kit on the PC |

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
| Embron | laptop: `/opt/embron` (app), `/etc/embron.conf` (settings), `/srv/embron` (results, notes, your segments, and `backups`), `/opt/embron-voice` (the voice) |
| Worker | PC: `%USERPROFILE%\CadForge\app`, its settings and token in `cadforge.json`, its log in `%USERPROFILE%\CadForge\cadforge.log`, the second backups in `CadForge\backups`, the voice in `CadForge\voice` |
| Finished parts | in the app, and on the PC in `Documents\CadForge Inbox` |

## Safety

- The app answers only your tailnet and the laptop itself. It has no password of its own, so everyone you let into your tailnet can use it. Never turn on Tailscale Funnel for its port (it refuses those visitors, but don't rely on that alone).
- The worker on the PC answers only private networks and the tailnet, and only with the token. Keep port 6710 off the internet.
- [SECURITY.md](SECURITY.md) says what is protected, how, and what is not.
- Your original photos are never changed. Embron edits copies.

## Remove it

- Laptop: `sudo systemctl disable --now embron && sudo tailscale serve --https=8443 off && sudo rm -rf /opt/embron /opt/embron-voice /etc/embron.conf /etc/systemd/system/embron.service`. Results and notes stay in `/srv/embron`.
- PC: in PowerShell (Admin): `Unregister-ScheduledTask "CadForge worker"` and `Remove-NetFirewallRule -DisplayName "CadForge worker"`, then delete `%USERPROFILE%\CadForge`.
