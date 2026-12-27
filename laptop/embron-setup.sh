#!/usr/bin/env bash
# embron-setup.sh - install or update Embron on the laptop. install-on-laptop.cmd runs this for you.
# By hand, from this folder:  sudo bash embron-setup.sh
# Re-running is safe: it keeps /etc/embron.conf, your own segments, and everything in /srv/embron.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo:  sudo bash embron-setup.sh"; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
CONF=/etc/embron.conf
ok(){ echo "  [ok] $*"; }; warn(){ echo "  [!!] $*"; }
getc(){ sed -nE "s/^$1=\"?([^\"#]*)\"?.*/\1/p" "$CONF" | head -1 | sed 's/ *$//'; }
setc(){ python3 - "$CONF" "$1" "$2" <<'PY'
import re, sys
path, key, value = sys.argv[1:]
text, line = open(path, encoding="utf-8").read(), f'{key}="{value}"'
new, n = re.subn(rf"(?m)^{key}=.*$", lambda m: line, text)
open(path, "w", encoding="utf-8").write(new if n else text.rstrip("\n") + "\n" + line + "\n")
PY
}
NEW=""
command -v python3 >/dev/null || { warn "python3 is missing: sudo apt install python3"; exit 1; }

echo "== Files"
id embron >/dev/null 2>&1 || useradd --system --home /srv/embron --shell /usr/sbin/nologin embron
install -d -o embron -g embron -m 750 /srv/embron /srv/embron/jobs /srv/embron/segments
[[ $(stat -c %U /srv/embron/jobs) == embron && -z $(find /srv/embron -maxdepth 2 ! -user embron -print -quit) ]] || chown -R embron:embron /srv/embron
install -d /opt/embron
rm -rf /opt/embron/segments /opt/embron/web /opt/embron/skills      # the kit's own copies; yours are in /srv/embron/segments
install -m 755 "$HERE/embron.py" /opt/embron/embron.py
install -m 644 "$HERE/voice.py" "$HERE/backup.py" "$HERE/voice-requirements.txt" /opt/embron/
install -m 755 "$HERE/voice-setup.sh" /opt/embron/voice-setup.sh
cp -r "$HERE/segments" "$HERE/web" /opt/embron/
find /opt/embron -name __pycache__ -prune -exec rm -rf {} +
chown -R root:root /opt/embron; chmod -R u=rwX,go=rX /opt/embron
ok "app and $(find /opt/embron/segments -mindepth 2 -name segment.json ! -path '*/_*' | wc -l) segments in /opt/embron"

echo "== Settings ($CONF)"
if [[ ! -f $CONF ]]; then
  install -m 640 "$HERE/embron.conf" $CONF; NEW=1
  ok "created"
else
  ok "kept yours"
fi
# what install-on-laptop.cmd brought from the PC: the worker's token, the PC's addresses, and my-setup.conf
if [[ -f $HERE/from-desktop.txt ]]; then
  while IFS='=' read -r k v || [[ -n $k ]]; do
    v=${v%$'\r'}
    [[ -n $v && $v != *'"'* ]] || continue
    case $k in
      CADFORGE_TOKEN) [[ $v =~ ^[A-Za-z0-9_-]{16,}$ ]] && setc CADFORGE_TOKEN "$v" && ok "desktop token saved" ;;
      DESKTOP_IP|DESKTOP_MAC|WOL_BROADCAST|CADFORGE_URL|OWNER_NAME|CHAT_MODEL|MODEL_ROLES|NTFY_URL|NTFY_TOKEN|NTFY_TOPIC|LINKS|HOME_CHECKS|SEGMENTS_OFF)
        # settings you already have are never changed here
        if [[ -n $NEW || -z $(getc "$k") ]]; then setc "$k" "$v" && ok "$k saved"; fi ;;
    esac || true
  done < "$HERE/from-desktop.txt"
  rm -f "$HERE/from-desktop.txt"
fi
chown root:embron $CONF; chmod 640 $CONF

if [[ -f /srv/embron/embron.db ]]; then
  echo "== Backup before the update"
  runuser -u embron -- python3 -B /opt/embron/backup.py make before-update || warn "no backup was made. Your notes and chats are not touched by the update"
fi

echo "== Phone app address (Tailscale HTTPS)"
NAME=$(tailscale status --json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))' 2>/dev/null || true)
URL=""
if [[ -n $NAME ]]; then
  # use the port Embron already has, else the first free one. Port 443 is left alone: other things often use it.
  PORT=$(tailscale serve status --json 2>/dev/null | python3 -c '
import json, sys
try: s = json.load(sys.stdin) or {}
except Exception: s = {}
used = {int(p) for p in (s.get("TCP") or {})}
mine = [int(h.rsplit(":", 1)[1]) for h, w in (s.get("Web") or {}).items()
        if any(str(x.get("Proxy", "")).rstrip("/").endswith(":8095") for x in (w.get("Handlers") or {}).values())]
print(mine[0] if mine else next((p for p in (8443, 8445, 8446, 10443) if p not in used), ""))' || true)
  LOG=$(mktemp)
  if [[ -n $PORT ]] && timeout 25 tailscale serve --bg --https="$PORT" http://127.0.0.1:8095 >"$LOG" 2>&1 </dev/null; then
    URL="https://$NAME:$PORT"; ok "$URL"
  else
    warn "Tailscale HTTPS did not start: $(tail -n 2 "$LOG" | tr '\n' ' ')"
    warn "Embron still works on http://$NAME:8095. Turn on HTTPS certificates at https://login.tailscale.com/admin/dns and run this again."
    URL="http://$NAME:8095"
  fi
  rm -f "$LOG"
  setc PUBLIC_URL "$URL"
else
  warn "Tailscale is not answering. Embron works on this laptop only until it does."
fi

echo "== Start"
install -m 644 "$HERE/embron.service" /etc/systemd/system/embron.service
systemctl daemon-reload
systemctl enable embron >/dev/null 2>&1
systemctl restart embron
if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  ufw allow in on tailscale0 to any port 8095 proto tcp >/dev/null && ok "firewall: 8095 open for Tailscale"
fi
UP=""
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if python3 -c 'import urllib.request as u; u.urlopen("http://127.0.0.1:8095/api/app", timeout=3)' 2>/dev/null; then UP=1; break; fi
  sleep 1
done
[[ -n $UP ]] && ok "Embron is running" || warn "Embron did not start. See why:  sudo journalctl -u embron -n 30"
[[ -n $(getc CADFORGE_TOKEN) ]] || warn "no desktop token yet: run install-on-laptop.cmd on the Windows PC, or put it in CADFORGE_TOKEN in $CONF"
[[ -n $(getc DESKTOP_MAC) ]] || warn "DESKTOP_MAC is empty in $CONF, so Embron can't wake the PC"

# the voice: asked once, brought up to date afterwards
VOICE=/opt/embron-voice
if [[ -d $VOICE/speak && ! -d $VOICE/hear ]]; then bash /opt/embron/voice-setup.sh speak || true
elif [[ -d $VOICE/speak ]]; then bash /opt/embron/voice-setup.sh || true
elif [[ -t 0 && ! -f /srv/embron/no-voice ]]; then
  echo
  read -rp "Give Embron a voice, so you can talk with it? It downloads 800 MB once and then works offline. [Y/n] " A || A=n
  if [[ $A =~ ^[Nn] ]]; then runuser -u embron -- touch /srv/embron/no-voice; echo "  Later:  sudo bash /opt/embron/voice-setup.sh"
  else bash /opt/embron/voice-setup.sh || warn "Embron works without the voice. Try it again with:  sudo bash /opt/embron/voice-setup.sh"; fi
fi

echo
echo "Open this on any device in your tailnet:   ${URL:-http://127.0.0.1:8095}"
echo "On the phone in Chrome: the three dots, Add to Home screen, Install."
