#!/usr/bin/env bash
# voice-setup.sh - give Embron a voice and ears on this laptop. embron-setup.sh offers it; you can also run it yourself:
#   sudo bash voice-setup.sh          speaking and listening (620 MB to download, 1.3 GB on the disk while it installs)
#   sudo bash voice-setup.sh speak    only speaking (130 MB)
#   sudo bash voice-setup.sh remove   take it off again
# The downloads are checked against the checksums below. After that no sound and no text leaves your network.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run with sudo:  sudo bash voice-setup.sh"; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd)
V=/opt/embron-voice
ok(){ echo "  [ok] $*"; }; stop(){ echo "  [!!] $*"; exit 1; }
restart(){ systemctl try-restart embron 2>/dev/null || true; }
WHAT=${1:-all}
case $WHAT in
  remove) rm -rf "$V"; restart; ok "the voice is removed"; exit 0 ;;
  all|speak) ;;
  *) stop "use: voice-setup.sh [speak|remove]" ;;
esac

echo "== Voice"
[[ $(uname -m) == x86_64 ]] || stop "the voice needs a 64-bit Intel or AMD processor"
MISS=""
command -v curl >/dev/null || MISS+=" curl"
command -v bzip2 >/dev/null || MISS+=" bzip2"
python3 -c 'import ensurepip, venv' 2>/dev/null || MISS+=" python3-venv"
if [[ -n $MISS ]]; then
  echo "  installing$MISS"
  apt-get install -y $MISS >/dev/null || stop "could not install$MISS. Try: sudo apt update, then run this again"
fi
install -d -m 755 "$V"
NEED=1300; [[ $WHAT == speak ]] && NEED=400
(( $(df -Pm "$V" | awk 'NR==2 {print $4}') > NEED )) || stop "not enough space: $NEED MB must be free on $V"

# the engine, in its own Python. Made new when the version or the system's Python changed
WANT="$(sha256sum < "$HERE/voice-requirements.txt" | cut -c1-16) $(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
if [[ $(cat "$V/venv/READY" 2>/dev/null) != "$WANT" ]]; then
  rm -rf "$V/venv"; python3 -m venv "$V/venv"
  "$V/venv/bin/python" -m pip install -q --disable-pip-version-check --no-cache-dir --only-binary=:all: --require-hashes -r "$HERE/voice-requirements.txt" \
    || stop "the speech engine did not install (see above)"
  echo "$WANT" > "$V/venv/READY"
fi
ok "speech engine"

URL=https://github.com/k2-fsa/sherpa-onnx/releases/download
get(){ # folder, release, name, checksum, size, files
  local dir=$V/$1 rel=$2 name=$3 sum=$4 size=$5; shift 5
  if [[ $(cat "$dir/READY" 2>/dev/null) == "$sum" ]]; then ok "${dir##*/} model is there"; return; fi
  echo "  downloading the ${dir##*/} model ($size)"
  local f="$V/$name.tar.bz2"
  curl -fL --retry 5 --retry-delay 3 -C - --progress-bar -o "$f" "$URL/$rel/$name.tar.bz2" || stop "the download broke off. Run this again to go on where it stopped"
  echo "$sum  $f" | sha256sum -c --quiet || { rm -f "$f"; stop "the download is not the file that was expected, so it was deleted"; }
  rm -rf "$dir" "$dir.new"; mkdir "$dir.new"
  tar -xjf "$f" -C "$dir.new" --no-same-owner --strip-components=1 "${@/#/$name/}"
  echo "$sum" > "$dir.new/READY"; mv "$dir.new" "$dir"; rm -f "$f"
  ok "${dir##*/} model"
}
get speak tts-models sherpa-onnx-supertonic-3-tts-int8-2026-05-11 82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427 "130 MB" \
  LICENSE duration_predictor.int8.onnx text_encoder.int8.onnx vector_estimator.int8.onnx vocoder.int8.onnx tts.json unicode_indexer.bin voice.bin
[[ $WHAT == speak ]] || get hear asr-models sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8 a2bc508667e1016024d4a335627c1f3d866a0b9e70a2279fed299b18e756e3d1 "490 MB" \
  README.md encoder.int8.onnx decoder.int8.onnx joiner.int8.onnx tokens.txt
chown -R root:root "$V"; chmod -R u=rwX,go=rX "$V"

T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
EMBRON_VOICE=$V "$V/venv/bin/python" -I "$HERE/voice.py" --say "Good evening. Everything is ready." "$T/try.wav" 2>"$T/log" && [[ -s $T/try.wav ]] \
  || { tail -n 4 "$T/log"; stop "the voice is installed but did not speak (see above)"; }
ok "the voice works"
restart
