"""The demo (demo.py) must show only made-up data. It runs as its own program, like a visitor would start it.

It never presses Lock, Camera or Screenshot: if a fake ever broke, the test must not touch the real PC.
"""
import http.cookiejar
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_demo_shows_only_made_up_data(tmp_path):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    demo = subprocess.Popen([sys.executable, str(ROOT / "demo.py"), "--no-browser", "--port", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env={**os.environ, "TEMP": str(tmp_path), "TMP": str(tmp_path), "TMPDIR": str(tmp_path)})
    try:
        browser = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        for _ in range(120):
            try:
                browser.open(base + "/demo", timeout=5)
                break
            except urllib.error.URLError:
                time.sleep(0.25)
        overview = json.load(browser.open(base + "/api/overview", timeout=10))
        events = json.load(browser.open(base + "/api/events", timeout=10))["events"]
        photos = json.load(browser.open(base + "/api/intruders", timeout=10))["photos"]
    finally:
        demo.terminate()
        demo.wait(10)
    assert overview["hostname"] == "STUDY-PC" and overview["tunnel"]["url"] == "https://peek.example"
    assert any(e["kind"] == "intruder" for e in events) and len(photos) == 1
    assert socket.gethostname().lower() not in json.dumps([overview, events, photos]).lower()
