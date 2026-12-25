r"""voice_setup.py - let the PC speak and listen for Embron while it is awake (faster than the laptop, which stays the reserve).
install-cadforge.ps1 offers it. By hand, in PowerShell:

    & "$env:USERPROFILE\CadForge\venv\Scripts\python.exe" desktop\voice_setup.py [remove]

It downloads 800 MB into CadForge\voice and checks every file. It runs on the processor and uses no graphics memory."""
import hashlib, os, shutil, subprocess, sys, tarfile, tempfile, time, urllib.request, venv

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("EMBRON_VOICE") or os.path.join(os.path.expanduser("~"), "CadForge", "voice")
SPEAK = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11.tar.bz2",
         "82fa96f91c4ef8abaae3a14a3f4153facf88bed821d1f7331cec2700f432c427",
         ("LICENSE", "duration_predictor.int8.onnx", "text_encoder.int8.onnx", "vector_estimator.int8.onnx", "vocoder.int8.onnx", "tts.json",
          "unicode_indexer.bin", "voice.bin"))
# one fixed revision, so the files can't change under us (the archive on GitHub is packed again now and then)
HEAR = "https://huggingface.co/csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8/resolve/47ae16ffe8296c615b38407145d645adf5f9e8c0/"
HEAR_FILES = {"encoder.int8.onnx": "269c3819b33395c9a85b68afa6378d76cb52ccb2f38cb9e657285c23e0a1ebe8",
              "decoder.int8.onnx": "0222a86147299d4dee90edf95b6d13827edb42ad8b7c9cf0b2582f030937c0b5",
              "joiner.int8.onnx": "cbd02f3696e9944970111fb439d9c3fd365a80374565f13f2b9c7007d253fc98",
              "tokens.txt": "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d",
              "README.md": "701a3375e3fe77308d280c673d34146162d2f1602b44f97d99086e3f537a1119"}


def download(url, to, checksum):
    """Goes on where it stopped when the connection breaks."""
    for tries in range(6):
        have = os.path.getsize(to) if os.path.exists(to) else 0
        try:
            req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
            with urllib.request.urlopen(req, timeout=60) as r, open(to, "ab" if r.status == 206 else "wb") as f:
                shutil.copyfileobj(r, f, 1 << 20)
            break
        except OSError as e:
            if getattr(e, "code", None) == 416:              # it was complete already
                break
            if tries == 5:
                raise SystemExit(f"  [!!] the download broke off ({e}). Run this again to go on")
            time.sleep(3)
    h = hashlib.sha256()
    with open(to, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    if h.hexdigest() != checksum:
        os.remove(to)
        raise SystemExit("  [!!] a download is not the file that was expected, so it was deleted")


def ready(d):
    return os.path.exists(os.path.join(ROOT, d, "READY"))


def done(d, new):
    shutil.rmtree(os.path.join(ROOT, d), ignore_errors=True)
    open(os.path.join(new, "READY"), "w").close()
    os.rename(new, os.path.join(ROOT, d))
    print(f"  [ok] {d} model", flush=True)


def main():
    if "remove" in sys.argv:
        shutil.rmtree(ROOT, ignore_errors=True)
        return print("  [ok] the voice is removed from this PC")
    os.makedirs(ROOT, exist_ok=True)
    if shutil.disk_usage(ROOT).free < 1500 << 20:
        raise SystemExit("  [!!] not enough space: 1.5 GB must be free")
    env = os.path.join(ROOT, "venv")
    python = os.path.join(env, *(("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")))
    if not ready("venv"):
        print("  installing the speech engine", flush=True)
        shutil.rmtree(env, ignore_errors=True)
        venv.create(env, with_pip=True)
        wants = os.path.join(HERE, "voice-requirements.txt") if os.name == "nt" else os.path.join(HERE, "..", "laptop", "voice-requirements.txt")
        if subprocess.run([python, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--no-cache-dir", "--only-binary=:all:", "--require-hashes", "-r", wants]).returncode:
            raise SystemExit("  [!!] the speech engine did not install (see above)")
        open(os.path.join(env, "READY"), "w").close()
    print("  [ok] speech engine", flush=True)
    if not ready("speak"):
        print("  downloading the speak model (130 MB)", flush=True)
        url, checksum, files = SPEAK
        pack, new = os.path.join(ROOT, "speak.tar.bz2"), os.path.join(ROOT, "speak.new")
        download(url, pack, checksum)
        shutil.rmtree(new, ignore_errors=True)
        os.makedirs(new)
        with tarfile.open(pack) as t:
            for m in t:
                name = os.path.basename(m.name)
                if m.isfile() and name in files:             # only the files we know, by name: nothing in the archive picks a path
                    with t.extractfile(m) as a, open(os.path.join(new, name), "wb") as b:
                        shutil.copyfileobj(a, b)
        os.remove(pack)
        done("speak", new)
    if not ready("hear"):
        print("  downloading the hear model (670 MB)", flush=True)
        new = os.path.join(ROOT, "hear.new")
        os.makedirs(new, exist_ok=True)
        for name, checksum in HEAR_FILES.items():
            download(HEAR + name, os.path.join(new, name), checksum)
        done("hear", new)
    script = next(p for p in (os.path.join(HERE, "voice.py"), os.path.join(HERE, "..", "laptop", "voice.py")) if os.path.exists(p))
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "try.wav")
        r = subprocess.run([python, "-I", script, "--say", "Good evening. Everything is ready.", out], env={**os.environ, "EMBRON_VOICE": ROOT})
        if r.returncode or not os.path.getsize(out):
            raise SystemExit("  [!!] the voice is installed but did not speak (see above)")
    print("  [ok] the voice works on this PC")


if __name__ == "__main__":
    main()
