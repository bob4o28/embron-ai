"""home - how the home lab is doing, and alerts when something needs you.

  home        laptop (battery, power, temperature, disk), the AI desktop and your services

Watches in the background (switch it off in Settings):
  - the laptop loses mains power (it runs on battery, so: power cut or unplugged)
  - the battery gets hot (watch for swelling) or low
  - the disk is nearly full
Services checked: HOME_CHECKS (Settings), "Name|url;Name|url" (any HTTP answer below 500 = up).
"""
import glob, os, re, shutil, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

def _read(path, default=None):
    try:
        return open(path).read().strip()
    except OSError:
        return default


def battery():
    for b in glob.glob("/sys/class/power_supply/BAT*"):
        cap = _read(f"{b}/capacity")
        st = _read(f"{b}/status", "?")
        temp = _read(f"{b}/temp")
        return {"capacity": int(cap) if cap and cap.isdigit() else None, "status": st,
                "temp_c": int(temp) / 10 if temp and temp.lstrip("-").isdigit() else None}
    return None


def on_mains():
    vals = [_read(f"{p}/online") for p in glob.glob("/sys/class/power_supply/*")
            if _read(f"{p}/type") == "Mains"]
    return None if not vals else any(v == "1" for v in vals)


def cpu_temp():
    temps = []
    for z in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
        v = _read(z)
        if v and v.isdigit():
            temps.append(int(v) / 1000)
    return max(temps) if temps else None


def http_up(url):
    try:
        with urllib.request.urlopen(url, timeout=4) as r:
            return r.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except Exception:
        return False


def checks(ctx):
    """[(name, up)] for the services in HOME_CHECKS, asked at the same time."""
    items = [i.split("|", 1) for i in (ctx.conf.get("HOME_CHECKS") or "").split(";") if "|" in i]
    if ctx.conf["NTFY_URL"]:
        items.append(["Phone messages (ntfy)", ctx.conf["NTFY_URL"].rstrip("/") + "/v1/health"])
    with ThreadPoolExecutor(8) as ex:
        return list(zip([n.strip() for n, _ in items], ex.map(lambda i: http_up(i[1].strip()), items)))


def snapshot(ctx):
    """Everything about the home lab as data; the screen and the text report are made from it."""
    du = shutil.disk_usage("/")
    mem = dict(re.findall(r"(\w+):\s+(\d+)", _read("/proc/meminfo", "") or ""))
    total, free = int(mem.get("MemTotal", 0)), int(mem.get("MemAvailable", 0))
    return {"laptop": {"up_days": float((_read("/proc/uptime", "0") or "0").split()[0]) / 86400, "load": (os.getloadavg()[0] if hasattr(os, "getloadavg") else 0.0),
                       "cores": os.cpu_count(), "disk": du.used / du.total, "disk_free_gb": du.free / 1e9,
                       "memory": 1 - free / total if total else None, "cpu_c": cpu_temp(), "battery": battery(), "mains": on_mains()},
            "desktop": ctx.desktop_health(), "services": checks(ctx)}


def report(ctx):
    s = snapshot(ctx)
    lap, b, h = s["laptop"], s["laptop"]["battery"], s["desktop"]
    lines = [f"Laptop: up {lap['up_days']:.1f} d, load {lap['load']:.2f}, disk {lap['disk'] * 100:.0f}% used" +
             (f", CPU {lap['cpu_c']:.0f}°C" if lap["cpu_c"] else "")]
    if b:
        lines.append(f"Battery: {b['capacity']}% {b['status'].lower()}" +
                     (f", {b['temp_c']:.0f}°C" if b["temp_c"] is not None else "") +
                     ("" if lap["mains"] is None else (", on mains" if lap["mains"] else ", ON BATTERY")))
    lines.append("Desktop: not answering (asleep or off)" if not h else
                 "Desktop: on, LM Studio " + ("up" if h.get("lmstudio") else "down") +
                 (f", idle {h['idle_s'] / 60:.0f} min" if h.get("idle_s") is not None else "") +
                 (f", {h['vram_free_mb'] / 1024:.1f} GB VRAM free" if h.get("vram_free_mb") is not None else ""))
    if s["services"]:
        lines.append("Services: " + ", ".join(f"{n} {'ok' if up else 'DOWN'}" for n, up in s["services"]))
    return "\n".join(lines)


def briefing(ctx, lang):
    """For the spoken briefing: only what is not normal, else one sentence that all is well."""
    s, en, out = snapshot(ctx), lang == "en", []
    lap, b = s["laptop"], s["laptop"]["battery"]
    if lap["mains"] is False:
        out.append(f"The laptop is running on battery, at {b['capacity']}%." if en and b else f"Лаптопът работи на батерия, на {b['capacity']}%." if b else
                   "The laptop has no mains power." if en else "Лаптопът е без захранване.")
    if b and b["temp_c"] is not None and b["temp_c"] >= float(ctx.conf["BATTERY_HOT_C"]):
        out.append(f"Its battery is hot: {b['temp_c']:.0f}°C." if en else f"Батерията му е гореща: {b['temp_c']:.0f}°C.")
    if lap["disk"] > 0.9:
        out.append(f"The laptop's disk is {lap['disk'] * 100:.0f}% full." if en else f"Дискът на лаптопа е пълен на {lap['disk'] * 100:.0f}%.")
    for name, up in s["services"]:
        if not up:
            out.append(f"{name} is not answering." if en else f"{name} не отговаря.")
    return out or ["Everything at home is running normally." if en else "Вкъщи всичко работи нормално."]


def about(ctx):
    """For questions about Embron itself: this laptop, without asking the services (that can take seconds)."""
    du, b, c, mains = shutil.disk_usage("/"), battery(), cpu_temp(), on_mains()
    names = [i.split("|", 1)[0].strip() for i in (ctx.conf.get("HOME_CHECKS") or "").split(";") if "|" in i]
    return [f"The laptop's disk has {du.free / 1e9:.0f} of {du.total / 1e9:.0f} GB free" + (f", its processor is at {c:.0f} °C" if c else "") + "."] + \
           ([f"The laptop's battery is at {b['capacity']}%" + ("" if mains is None else ", on mains power" if mains else ", without mains power") + "."] if b and b["capacity"] is not None else []) + \
           ([f"Services the Home lab page checks: {', '.join(names)}."] if names else [])


def api(method, path, body, ctx):
    """The Home lab screen (ui.js): /api/s/home/x/now."""
    return snapshot(ctx) if path == "now" and method == "GET" else None


def instant(text, ctx, source):
    if text.strip().lower().rstrip(".!? ") in ("home", "home status", "homelab", "system status", "лаб", "дом", "състояние"):
        return report(ctx)
    return None


def background(ctx):
    sent = {}

    def alert(key, msg, tags="warning", every=3600):
        if time.time() - sent.get(key, 0) > every:
            sent[key] = time.time()
            ctx.notify(msg, title="Embron: home alert", tags=tags)

    was_mains = on_mains()
    while True:
        time.sleep(60)
        mains = on_mains()
        if ctx.conf["HOME_WATCH"] != "1":              # read every time: the switch in Settings works at once
            was_mains = mains
            continue
        hot = float(ctx.conf["BATTERY_HOT_C"])
        if was_mains and mains is False:
            b = battery() or {}
            alert("power", f"The laptop lost mains power (power cut or unplugged). Battery {b.get('capacity')}%.",
                  tags="electric_plug", every=0)
        if was_mains is False and mains:
            alert("power-back", "Mains power is back on the laptop.", tags="electric_plug", every=0)
        was_mains = mains
        b = battery()
        if b and b["temp_c"] is not None and b["temp_c"] >= hot:
            alert("hot", f"Laptop battery is {b['temp_c']:.0f}°C. Check that it isn't swelling.", tags="fire")
        if b and mains is False and b["capacity"] is not None and b["capacity"] <= 20:
            alert("low", f"Laptop battery at {b['capacity']}% and no mains power. It will shut down soon.")
        du = shutil.disk_usage("/")
        if du.used / du.total > 0.92:
            alert("disk", f"Laptop disk is {du.used / du.total * 100:.0f}% full.", every=86400)
