# Security

Embron is made for one household, inside a private Tailscale network. It is not made to face the internet.

## What is protected, and how

**The app on the laptop (port 8095)**
- Answers only your tailnet and the laptop itself. `ALLOW_LAN=1` adds the home network; leave it off unless you need it.
- Refuses requests that come through Tailscale Funnel or from an address outside the tailnet, also when `tailscale serve` passes them on.
- Refuses requests from other web pages (origin, host name and content type are checked).
- Result files are shown in a sandbox, so a file can't act as the app.
- Runs as its own user without rights, and can write only to `/srv/embron`. Settings that run commands or hold tokens can't be read or changed in the app.

**The voice**
- Speech is made and understood on the laptop, or on your PC while it is awake. The browser's own speech recognition is never used, because that can send your voice to a company.
- The voice program has no network port. The app (on the PC: the worker) starts it and talks to it directly.
- When the PC does the voice, the sound goes from the laptop to the worker over your home network, with the token but not encrypted (see below). Turn it off with "Use the PC for the voice" in Settings, or set `CADFORGE_URL` to the PC's Tailscale name to encrypt it.
- What you say is turned into text in memory and the recording is thrown away. While you speak, each short pause is already worked out this way. The text goes into the chat like a typed message.
- The microphone is on only while the screen shows that it is listening. The browser asks you first, and other sites can't use Embron to reach it.
- The installer checks every download against a checksum written in this repository, and stops if one is different.

**The worker on the PC (port 6710)**
- Needs a token for every request, and does not start without one. The installer makes a random one.
- The Windows firewall rule lets in only the home network and the tailnet.
- Picture edits only use the files sent with the job. They are opened as JPG, PNG, WEBP, BMP or TIFF and nothing else.
- Photo jobs may only read the folders in `photo_roots`, and never network folders.

**Backups**
- They hold your notes and chats in plain text, so treat them as private. On the laptop only Embron's own user can read them. On the PC they are in your user folder.
- Passwords and tokens in `/etc/embron.conf` are left out: every setting with TOKEN, PASS, SECRET or KEY in its name, and passwords inside addresses. If you wrote one somewhere else, such as in a note or in your own segment, it is in the backup.
- The copy goes to the PC over your home network with the worker's token, not encrypted, like the chats themselves.
- Going back to a backup in the app only changes the database, and only after its checksum and the database were checked. Your own segments are programs, so only the command on the laptop puts those back.

**CAD scripts written by the model** run in a separate process with three layers: the source is checked first, the script gets only stand-ins with geometry functions, and Python itself refuses files, programs and the network while it runs. `tests/test_runner.py` tries to break each layer.

**What Embron says about itself** is read from the running system when you ask. It holds what the app shows anyway: segments, models, settings and the state of the two machines. Addresses, computer names and tokens are not in it, and `tests/test_about.py` checks that. A question from another program, such as Open WebUI, does not get it.

**Phone messages**: Embron only takes orders from ntfy when a token is set.

## What is not protected

- **There is no login.** Everyone in your tailnet, and every program on the laptop, can use the app. If you share your tailnet, limit port 8095 and the HTTPS port in Tailscale's access rules.
- **The CAD layers are not a virtual machine.** They stop mistakes and known tricks. Don't let people you don't trust send jobs.
- **The token, and the sound of your voice when the PC does the voice, cross the home network unencrypted** between laptop and PC. To encrypt it, set `CADFORGE_URL` in `/etc/embron.conf` to the PC's Tailscale name, for example `http://my-pc:6710`.
- **Anyone who can talk to your phone can talk to Embron.** It does not recognise voices.
- **Segments and runners are programs.** Only add ones you wrote or read.

## Keep your own details out of Git

Your addresses, tokens and folders belong in `my-setup.conf`, `/etc/embron.conf` and `cadforge.json`. `.gitignore` covers these names. Never commit them, also not in a screenshot or a log.

## Report a problem

Use **Report a vulnerability** on this repository's Security tab if it is there. Otherwise open an issue that says you found a problem, without the details.
