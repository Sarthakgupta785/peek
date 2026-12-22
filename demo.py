"""Try Peek with made-up data, before you set anything up:   python demo.py

It runs the real Peek web app, but nothing in it is real:
- The PC name, the stats, the timeline and the photo are invented.
- Its data goes into a new temporary folder that is deleted when you stop the demo. Your own
  config.json and data/ folder are never opened.
- Lock, screenshot, camera and turn-off are harmless fakes. Shut down and restart are off.
- It listens only on 127.0.0.1, so only this computer can open it, and it never starts ngrok.

The demo signs you in without a password so you can look around. The real Peek never does that.
Stop it with Ctrl+C.
"""
import argparse
import atexit
import base64
import math
import os
import random
import secrets
import shutil
import sys
import tempfile
import threading
import time
import webbrowser
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent
MEDIA = ROOT / "docs" / "media"
DATA = Path(tempfile.mkdtemp(prefix="peek-demo-"))
os.environ["PCG_DATA_DIR"] = str(DATA)              # must be set before Peek is imported
sys.path.insert(0, str(ROOT))

import uvicorn  # noqa: E402
from fastapi.responses import RedirectResponse  # noqa: E402

from pcguardian import actionnotice, auth, config, db, events, intruder, monitor, push, secretbox, web  # noqa: E402
from pcguardian.util import clock  # noqa: E402

if config.DATA_DIR != DATA:
    sys.exit("The demo didn't get its own data folder, so it stopped without doing anything.")

PIN = "2468"
GB = 1024 ** 3
NOW = int(time.time())
BOOT = NOW - (9 * 3600 + 12 * 60)
state = {"locked": False}


# ---------------------------------------------------------------- nothing here can touch this PC

def fake_lock():
    state["locked"] = True
    threading.Timer(20, lambda: state.update(locked=False)).start()   # "unlocked" again after 20 s
    return True


def fake_photos(*_args, **_kwargs):
    return [(MEDIA / "demo-intruder.jpg").read_bytes()]


secretbox.protect = lambda data: "plain:" + base64.b64encode(data).decode()   # throwaway data: leave the Keychain alone
web.platform.lock_screen = fake_lock
web.platform.is_locked = lambda: state["locked"]
web.platform.idle_seconds = lambda: 12
web.platform.power = lambda *a, **k: False
web.platform.disable_autostart = lambda *a, **k: True
web.platform.screenshot_png = lambda: (MEDIA / "demo-desktop.jpg").read_bytes()
web.platform.FEATURES = {k: True for k in web.platform.FEATURES}
web._fast_screenshot = lambda *a, **k: ((MEDIA / "demo-desktop.jpg").read_bytes(), "image/jpeg")
web.intruder.take_photos = fake_photos
web.tunnel.pause = lambda *a, **k: True
web.os = SimpleNamespace(**{**vars(os), "_exit": lambda *_: None})
actionnotice._check_backend = lambda: (True, "")
actionnotice._show_backend = lambda *a, **k: True

# ---------------------------------------------------------------- made-up values instead of this PC's own

web.socket = SimpleNamespace(gethostname=lambda: "STUDY-PC")
web.psutil = SimpleNamespace(boot_time=lambda: BOOT,
                             virtual_memory=lambda: SimpleNamespace(total=16 * GB, available=int(8.6 * GB)),
                             disk_usage=lambda _: SimpleNamespace(total=512 * GB, free=199 * GB))
web.tunnel.status = lambda: {"enabled": True, "running": True, "url": "https://peek.example", "error": None,
                             "google_signin": True}
intruder._state.update(supported=True, watching=True, error=None, camera=None)
APPS = [("Google Chrome", 1.9, 31), ("Visual Studio Code", 0.86, 12), ("WhatsApp", 0.62, 6),
        ("Spotify", 0.31, 5), ("Peek", 0.05, 2)]
monitor._top_cache.update(at=float("inf"), items=[{"name": n, "mem": int(g * GB), "count": c} for n, g, c in APPS])
monitor.watched_open_now = lambda: ["WhatsApp"]
monitor.find_processes = lambda q="": [{"name": n, "count": c} for n, _, c in APPS if q.lower() in n.lower()]


def load_at(ts):
    """A believable day: quiet at night, busier in the morning and the evening."""
    t = time.localtime(ts)
    h = t.tm_hour + t.tm_min / 60
    return (9 + 24 * math.exp(-((h - 21) / 2.1) ** 2) + 17 * math.exp(-((h - 11) / 1.9) ** 2)
            + random.random() * 7)


def set_live():
    cpu = load_at(time.time())
    monitor.live.update(cpu=round(cpu, 1), ram=46.0, disk=61.0, battery=82, plugged=True, ts=int(time.time()),
                        net_up=int(24_000 + cpu * 900), net_down=int(120_000 + cpu * 9_000))


def keep_moving():
    while True:
        set_live()
        time.sleep(4)


def fill():
    random.seed(7)                                  # the same demo day every time
    db.connect()
    auth.set_password(secrets.token_urlsafe(24))    # nobody knows it: the demo signs you in by itself
    auth.set_pin(PIN)
    push.ensure_vapid_keys()
    config.update(watched_apps=["whatsapp", "chrome"])
    for ts in range(NOW - 24 * 3600, NOW, 300):
        cpu = load_at(ts)
        db.execute("INSERT INTO metrics(ts, cpu, ram, disk, net_up, net_down, battery, plugged) "
                   "VALUES(?,?,?,?,?,?,?,?)",
                   (ts, cpu, 34 + cpu * 0.5, 61, 18_000 + cpu * 2_200, 60_000 + cpu * 13_000, 82, 1))
    wrong = NOW - 9 * 60
    story = [
        (BOOT, "boot", "PC turned on", "Last time it was shut down normally."),
        (BOOT + 25, "guardian_start", "Peek started", "PC has been up for 25s."),
        (NOW - 3 * 3600, "app_opened", "WhatsApp opened", f"At {clock(NOW - 3 * 3600)}."),
        (NOW - 48 * 60, "wake", "PC woke up", f"Asleep for 1h 40m (since {clock(NOW - 148 * 60)})."),
        (wrong, "intruder", "Someone typed a wrong Windows password at your PC",
         f"Wrong password/PIN on the Windows unlock screen at {clock(wrong)}. Capturing photo..."),
        (wrong + 3, "intruder_photo", "Intruder photo captured",
         "1 image(s) saved - open Peek > Actions to see them."),
        (NOW - 7 * 60, "login", "New login to the dashboard",
         "From your phone (Android). If this wasn't you, change the password."),
    ]
    for ts, kind, title, body in story:
        events.time = SimpleNamespace(time=lambda ts=ts: ts)
        events.add(kind, title, body, notify=False)
    events.time = time
    for pid in intruder.save_photos(fake_photos(), "Wrong password/PIN on the Windows unlock screen"):
        os.utime(intruder.PHOTO_DIR / f"{pid}.bin", (wrong + 3, wrong + 3))
    set_live()


@web.app.get("/demo")
def demo_login():
    """Demo only: signs this browser in to the made-up data without a password."""
    resp = RedirectResponse("/")
    for name, value in ((auth.COOKIE_NAME, auth.create_session("demo")), (auth.DEVICE_COOKIE, auth.device_pass())):
        resp.set_cookie(name, value, httponly=True, samesite="lax", path="/")
    return resp


def clean_up():
    if db._conn is not None:
        db._conn.close()                            # Windows can't delete a file that is still open
    shutil.rmtree(DATA, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description="Try Peek with made-up data.")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--no-browser", action="store_true", help="don't open the browser")
    args = ap.parse_args()
    atexit.register(clean_up)
    fill()
    threading.Thread(target=keep_moving, daemon=True).start()
    url = f"http://127.0.0.1:{args.port}/demo"
    print(f"\n  Peek demo:  {url}\n  Demo PIN:   {PIN}   (for Lock, Screenshot, Camera and Intruder photos)\n"
          "  Everything you see is made up. Press Ctrl+C to stop.\n", flush=True)
    if not args.no_browser:
        threading.Timer(1.2, webbrowser.open, (url,)).start()
    uvicorn.run(web.app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
