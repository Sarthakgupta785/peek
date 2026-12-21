"""US30: every remote action is shown on this PC's own screen at the moment it runs.

This is part of Peek's anti-stalkerware design: whoever is using the PC always learns that its
owner did something remotely. There is deliberately no setting, API call or phone switch to
turn it off.

- The notice appears when the action runs, never before, so nothing can be hidden first.
- Before an action starts, Peek checks that it can show a notice. If it can't (for example
  Peek's notifications are blocked in Windows Settings), the action is refused (fail closed)
  and the owner gets an alert saying why.
- While an exam app is running, notices are held back and shown once it closes, so Peek
  never pops up during an exam. Actions that touch the screen or camera are already refused
  during an exam (exam guard), so the only ones that can run then are ones that reduce access.
- Text from the phone (its browser name) is never put into a script. It is passed in an
  environment variable and escaped by PowerShell itself.
"""

import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time

from . import events, examguard

log = logging.getLogger(__name__)

# Event kinds that count as remote actions (used by the PC-side "remote actions" list).
KINDS = ("screenshot", "camera", "lock", "power", "settings", "logout_all", "notice_failed", "evidence")

_cache = {"t": 0.0, "ok": False, "why": ""}
_cache_lock = threading.Lock()
_held = []                     # notices held back during an exam
_held_lock = threading.Lock()


class NoticeUnavailable(Exception):
    """Peek can't show its on-screen notice, so the action must not run."""


def _clean(text, limit=180):
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(text))
    return text[:limit]


# ---------------------------------------------------------------- backends (replaced in tests)

def _win_env(title="", body=""):
    from .notice import APP_ID
    env = dict(os.environ)
    env.update(PEEK_APP=APP_ID, PEEK_TITLE=_clean(title, 80), PEEK_BODY=_clean(body))
    return env


_WIN_PRELUDE = """
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null
$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:PEEK_APP)
"""

_WIN_SHOW = _WIN_PRELUDE + """
$t = [Security.SecurityElement]::Escape($env:PEEK_TITLE)
$b = [Security.SecurityElement]::Escape($env:PEEK_BODY)
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml("<toast duration='long'><visual><binding template='ToastGeneric'><text>$t</text><text>$b</text></binding></visual></toast>")
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$toast.Tag = 'action'
$notifier.Show($toast)
Write-Output $notifier.Setting
"""


def _powershell(script, env):
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, timeout=20, env=env,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _check_backend():
    """Returns (ok, reason). Must not show anything on screen."""
    if sys.platform == "win32":
        from .notice import _register_windows_sender
        try:
            _register_windows_sender()
            r = _powershell(_WIN_PRELUDE + "Write-Output $notifier.Setting", _win_env())
        except Exception as exc:
            return False, f"Windows notifications could not be checked ({exc.__class__.__name__})"
        setting = (r.stdout or "").strip()
        if r.returncode != 0:
            return False, "Windows notifications could not be checked"
        if setting != "Enabled":
            return False, ("Peek's notifications are turned off on the PC "
                           f"({setting or 'unknown'}). Turn them on in Windows Settings > System > Notifications")
        return True, ""
    if sys.platform == "darwin":
        return (True, "") if shutil.which("osascript") else (False, "osascript is missing on this Mac")
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return True, "no screen"            # headless server: there is no screen to show it on
    if shutil.which("notify-send"):
        return True, ""
    return False, "notify-send is not installed, so Peek can't show notices on this PC"


def _show_backend(title, body):
    if sys.platform == "win32":
        r = _powershell(_WIN_SHOW, _win_env(title, body))
        if r.returncode != 0 or (r.stdout or "").strip() != "Enabled":
            raise RuntimeError((r.stderr or r.stdout or "toast failed").strip()[:200])
    elif sys.platform == "darwin":
        script = 'on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run'
        subprocess.run(["osascript", "-e", script, _clean(title, 80), _clean(body)], timeout=20,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        subprocess.run(["notify-send", "-u", "critical", "--", _clean(title, 80), _clean(body)], timeout=20,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------------------------------------------------------------- public API

def ensure_ready():
    """Raise NoticeUnavailable (and alert the owner) if the PC can't show a notice right now."""
    if examguard.active():
        return                                  # notices are held back and shown after the exam
    now = time.time()
    with _cache_lock:
        fresh = now - _cache["t"] < (60 if _cache["ok"] else 10)
        if not fresh:
            ok, why = _check_backend()
            _cache.update(t=now, ok=ok, why=why)
        ok, why = _cache["ok"], _cache["why"]
    if not ok:
        events.add("notice_failed", "A remote action was refused",
                   f"Peek couldn't show its notice on the PC: {why}. Remote actions stay off until it can.")
        raise NoticeUnavailable(f"Refused: Peek can't show its on-screen notice on the PC. {why}.")


def announce(action, device):
    """Show '<action>' on the PC's screen now (in the background, so the action isn't slowed)."""
    title = f"Peek: {action}"
    body = f"Done remotely by the owner from {device} at {time.strftime('%I:%M %p').lstrip('0')}. " \
           "Run remote-actions on this PC to see the full list."
    if examguard.active():
        with _held_lock:
            _held.append((title, body))
            first = len(_held) == 1
        if first:
            threading.Thread(target=_release_after_exam, name="notice-hold", daemon=True).start()
        return None
    th = threading.Thread(target=_show, args=(title, body), name="action-notice", daemon=True)
    th.start()
    return th


def _show(title, body):
    try:
        _show_backend(title, body)
    except Exception as exc:
        log.warning("Action notice failed: %s", exc)
        with _cache_lock:
            _cache.update(t=time.time(), ok=False, why="the last notice could not be shown")


def _release_after_exam():
    while examguard.active():
        time.sleep(5)
    time.sleep(3)
    with _held_lock:
        items, _held[:] = list(_held), []
    if not items:
        return
    if len(items) == 1:
        _show(*items[0])
    else:
        _show(f"Peek: {len(items)} remote actions during your exam",
              "; ".join(t.removeprefix("Peek: ") for t, _ in items) + ". Run remote-actions on this PC to see them.")


# ---------------------------------------------------------------- PC-side list (no password needed)

def print_list(days=30):
    """Print the remote actions of the last `days` days. Run on the PC itself (remote-actions.bat)."""
    from . import db
    since = int(time.time()) - days * 86400
    marks = ",".join("?" * len(KINDS))
    rows = db.query(f"SELECT ts, title, body FROM events WHERE ts >= ? AND kind IN ({marks}) ORDER BY id DESC",
                    (since, *KINDS))
    print(f"\nRemote actions on this PC in the last {days} days: {len(rows)}\n")
    day = None
    for r in rows:
        t = time.localtime(r["ts"])
        d = time.strftime("%a %d %b %Y", t)
        if d != day:
            print(f"\n  {d}")
            day = d
        print(f"    {time.strftime('%H:%M', t)}  {r['title']}")
        if r["body"]:
            print(f"           {r['body']}")
    if not rows:
        print("  None.")
    print()
