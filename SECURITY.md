# Security

Embron is made for one household, inside a private Tailscale network. It is not made to face the internet.

## What is protected, and how

**The app on the laptop (port 8095)**
- Answers only your tailnet and the laptop itself. `ALLOW_LAN=1` adds the home network; leave it off unless you need it.
- Refuses requests that come through Tailscale Funnel or from an address outside the tailnet, also when `tailscale serve` passes them on.
- Refuses requests from other web pages (origin, host name and content type are checked).
- Result files are shown in a sandbox, so a file can't act as the app.
- Runs as its own user without rights, and can write only to `/srv/embron`. Settings that run commands or hold tokens can't be read or changed in the app.

**The voice on the laptop**
- Speech is made and understood on the laptop. The browser's own speech recognition is never used, because that can send your voice to a company.
- The voice program has no network port. The app starts it as the same user without rights and talks to it directly.
- What you say is turned into text in memory and the recording is thrown away. The text goes into the chat like a typed message.
- The microphone is on only while the screen shows that it is listening. The browser asks you first, and other sites can't use Embron to reach it.
- The installer checks every download against a checksum written in this repository, and stops if one is different.

**The worker on the PC (port 6710)**
- Needs a token for every request, and does not start without one. The installer makes a random one.
- The Windows firewall rule lets in only the home network and the tailnet.
- Photo jobs may only read the folders in `photo_roots`, and never network folders.

**CAD scripts written by the model** run in a separate process with three layers: the source is checked first, the script gets only stand-ins with geometry functions, and Python itself refuses files, programs and the network while it runs. `tests/test_runner.py` tries to break each layer.

**Phone messages**: Embron only takes orders from ntfy when a token is set.

## What is not protected

- **There is no login.** Everyone in your tailnet, and every program on the laptop, can use the app. If you share your tailnet, limit port 8095 and the HTTPS port in Tailscale's access rules.
- **The CAD layers are not a virtual machine.** They stop mistakes and known tricks. Don't let people you don't trust send jobs.
- **The token crosses the home network unencrypted** between laptop and PC. To encrypt it, set `CADFORGE_URL` in `/etc/embron.conf` to the PC's Tailscale name, for example `http://my-pc:6710`.
- **Anyone who can talk to your phone can talk to Embron.** It does not recognise voices.
- **Segments and runners are programs.** Only add ones you wrote or read.

## Keep your own details out of Git

Your addresses, tokens and folders belong in `my-setup.conf`, `/etc/embron.conf` and `cadforge.json`. `.gitignore` covers these names. Never commit them, also not in a screenshot or a log.

## Report a problem

Use **Report a vulnerability** on this repository's Security tab if it is there. Otherwise open an issue that says you found a problem, without the details.
