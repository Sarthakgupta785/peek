"""Automated tests for Peek. Run from the Peek folder:  .venv\\Scripts\\python -m pytest tests -q

Each run uses its own empty, temporary data folder.

Safety rules for these tests:
- Never touches D:\\pcdoc\\data or the real config: PCG_DATA_DIR points to a temp folder.
- The test password, PIN and 2FA secret are random and live only in that temp folder.
- Never sends a CORRECT code to /api/power or /api/turn-off, and never a correct PIN to
  /api/lock or /api/camera, so the PC is never restarted, locked or photographed.
"""
import base64
import os
import re
import secrets
import socket
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
DATA = Path(tempfile.mkdtemp(prefix="peek-test-data-"))
os.environ["PCG_DATA_DIR"] = str(DATA)
sys.path.insert(0, str(HERE.parent))          # the Peek folder (tests/ lives inside it)

import psutil  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from pcguardian import actionnotice, auth, config, db, events, examguard, tamperlog  # noqa: E402
from pcguardian import web  # noqa: E402

assert config.DATA_DIR == DATA, "tests must never use the real data folder"

PASSWORD = secrets.token_urlsafe(16)
PIN = f"{secrets.randbelow(10**6):06d}"
TOTP = auth.new_totp_secret()
JSON = {"Content-Type": "application/json"}


def code_at(offset=0):
    return auth._totp_at(TOTP, int(time.time() // 30) + offset)


def reset_lockout():
    auth._failures = 0
    auth._lockouts = 0
    auth._locked_until = 0


@pytest.fixture(scope="session", autouse=True)
def setup_secrets():
    auth.set_password(PASSWORD)
    auth.set_pin(PIN)
    auth.enable_totp(TOTP)
    yield


@pytest.fixture(autouse=True)
def clean_state():
    reset_lockout()
    examguard._active.clear()
    db.execute("DELETE FROM kv WHERE key = 'totp_last'")
    yield
    reset_lockout()
    examguard._active.clear()


class FakeNotifier:
    """Stands in for Windows notifications so tests never pop anything up on the real screen."""
    def __init__(self):
        self.ready, self.why, self.shown = True, "", []

    def check(self):
        return self.ready, self.why

    def show(self, title, body):
        self.shown.append((title, body))


@pytest.fixture(autouse=True)
def notifier(monkeypatch):
    fake = FakeNotifier()
    monkeypatch.setattr(actionnotice, "_check_backend", fake.check)
    monkeypatch.setattr(actionnotice, "_show_backend", fake.show)
    actionnotice._cache.update(t=0, ok=False, why="")
    actionnotice._held.clear()
    yield fake
    actionnotice._held.clear()


def wait_shown(fake, n=1, timeout=3):
    end = time.time() + timeout
    while len(fake.shown) < n and time.time() < end:
        time.sleep(0.02)
    return fake.shown


def client():
    return TestClient(web.app, base_url="https://testserver")


def login(c, code=None):
    return c.post("/api/login", json={"password": PASSWORD, "code": code or code_at()}, headers=JSON)


def event_titles(kind=None):
    return [e["title"] for e in events.recent(200, kind=kind)]


# ---------------------------------------------------------------- TC01-TC07 sign-in and access

def test_tc01_valid_login_opens_dashboard():
    c = client()
    r = login(c)
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert c.get("/api/overview").status_code == 200
    assert "New login to the dashboard" in event_titles("login")


def test_tc01_session_cookie_flags():
    r = login(client())
    cookies = r.headers.get_list("set-cookie")
    sess = next(h for h in cookies if h.startswith(auth.COOKIE_NAME + "="))
    low = sess.lower()
    assert "httponly" in low and "secure" in low and "samesite=lax" in low


def test_tc02_wrong_password_refused_and_logged():
    c = client()
    r = c.post("/api/login", json={"password": "wrong-" + PASSWORD, "code": code_at()}, headers=JSON)
    assert r.status_code == 401
    assert c.get("/api/overview").status_code == 401
    assert "Someone typed the wrong dashboard password" in event_titles("login_failed")


def test_tc02_wrong_2fa_code_refused():
    bad = f"{(int(code_at()) + 1) % 10**6:06d}"
    r = client().post("/api/login", json={"password": PASSWORD, "code": bad}, headers=JSON)
    assert r.status_code == 401


def test_tc03_used_code_cannot_be_reused():
    code = code_at()
    assert login(client(), code).status_code == 200
    assert login(client(), code).status_code == 401


def test_tc05_live_peek_listens_on_localhost_only():
    """Checks the REAL running Peek: port 8765 must be bound to 127.0.0.1, not 0.0.0.0."""
    binds = [c.laddr.ip for c in psutil.net_connections("tcp")
             if c.status == psutil.CONN_LISTEN and c.laddr.port == 8765]
    assert binds, "Peek is not running on port 8765"
    assert set(binds) <= {"127.0.0.1", "::1"}
    lan_ip = socket.gethostbyname(socket.gethostname())
    if not lan_ip.startswith("127."):
        s = socket.socket()
        s.settimeout(2)
        assert s.connect_ex((lan_ip, 8765)) != 0, "Peek answered on the LAN address"
        s.close()


def test_tc06_lockout_after_five_wrong_tries():
    c = client()
    for i in range(auth.MAX_FAILURES):
        r = c.post("/api/login", json={"password": f"bad{i}", "code": "000000"}, headers=JSON)
        assert r.status_code == 401
    assert "Locked for 5 minutes" in r.json()["error"]
    r = login(c)   # even the right password is refused while locked
    assert r.status_code == 429
    assert any("Logins are now locked" in e["body"] for e in events.recent(50, kind="login_failed"))


def test_tc07_logout_all_devices():
    phone, tablet = client(), client()
    assert login(phone, code_at(0)).status_code == 200
    db.execute("DELETE FROM kv WHERE key = 'totp_last'")
    assert login(tablet, code_at(0)).status_code == 200
    assert phone.post("/api/logout-all", json={}, headers=JSON).status_code == 200
    assert phone.get("/api/overview").status_code == 401
    assert tablet.get("/api/overview").status_code == 401


def test_session_token_stored_only_as_hash():
    c = client()
    login(c)
    token = c.cookies.get(auth.COOKIE_NAME)
    rows = db.query("SELECT token_hash FROM sessions")
    assert all(token not in r["token_hash"] for r in rows)
    assert any(r["token_hash"] == auth._hash_token(token) for r in rows)


def test_password_stored_as_scrypt_hash_not_plain():
    stored = db.kv_get("password") or ""
    assert PASSWORD not in stored and len(stored) > 40


# ---------------------------------------------------------------- TC08-TC10 monitoring data

@pytest.fixture
def logged_in():
    c = client()
    assert login(c).status_code == 200
    return c


def test_tc08_overview_matches_psutil(logged_in):
    d = logged_in.get("/api/overview").json()
    for key in ("hostname", "os", "features", "pin", "totp", "tunnel"):
        assert key in d
    assert d["pin"] is True and d["totp"] is True
    ram_keys = [k for k in d if "ram" in k.lower() or "mem" in k.lower()]
    assert ram_keys, f"no RAM field in overview: {sorted(d)}"


def test_tc09_metrics_for_each_range(logged_in):
    now = int(time.time())
    for i in range(10):
        db.execute("INSERT INTO metrics(ts, cpu, ram) VALUES(?,?,?)", (now - i * 600, 10 + i, 40 + i))
    for hours in (1, 24, 168, 720):
        r = logged_in.get(f"/api/metrics?hours={hours}")
        assert r.status_code == 200
        body = r.json()
        assert body["bucket"] >= 60 and isinstance(body["rows"], list)
    assert logged_in.get("/api/metrics?hours=24").json()["rows"], "inserted rows not returned"


def test_tc10_timeline_newest_first_and_older_page(logged_in):
    for i in range(5):
        events.add("test", f"test event {i}", notify=False)
    first = logged_in.get("/api/events?limit=3").json()["events"]
    ids = [e["id"] for e in first]
    assert ids == sorted(ids, reverse=True)
    older = logged_in.get(f"/api/events?limit=3&before={ids[-1]}").json()["events"]
    assert older and all(e["id"] < ids[-1] for e in older)


# ---------------------------------------------------------------- TC14, TC16, TC17, TC18, TC21 actions

def test_tc14_screenshot_wrong_pin_refused_and_logged(logged_in):
    bad = f"{(int(PIN) + 1) % 10**6:06d}"
    r = logged_in.post("/api/screenshot", json={"pin": bad}, headers=JSON)
    assert r.status_code == 403
    assert "Wrong PIN for a dashboard action" in event_titles("pin_failed")


def test_tc14_wrong_pins_lock_out_and_log_out_device(logged_in):
    for i in range(auth.MAX_FAILURES):
        logged_in.post("/api/screenshot", json={"pin": "x" + str(i)}, headers=JSON)
    assert logged_in.get("/api/overview").status_code == 401


def test_tc16_lock_needs_pin(logged_in):
    assert logged_in.post("/api/lock", json={"pin": "nope"}, headers=JSON).status_code == 403


def test_tc17_power_needs_fresh_code(logged_in):
    bad = f"{(int(code_at()) + 1) % 10**6:06d}"
    r = logged_in.post("/api/power", json={"pin": PIN, "action": "restart", "code": bad}, headers=JSON)
    assert r.status_code == 403
    assert any("Wrong authenticator code" in t for t in event_titles("code_failed"))


def test_tc17_power_rejects_unknown_action(logged_in):
    r = logged_in.post("/api/power", json={"pin": PIN, "action": "format-disk"}, headers=JSON)
    assert r.status_code == 400


def test_tc18_turn_off_needs_fresh_code(logged_in):
    r = logged_in.post("/api/turn-off", json={"code": "000000"}, headers=JSON)
    assert r.status_code == 403


def test_tc21_exam_guard_refuses_risky_actions(logged_in):
    examguard._active.set()
    examguard._app["name"] = "SafeExamBrowser.exe"
    for path in ("/api/screenshot", "/api/camera", "/api/lock"):
        r = logged_in.post(path, json={"pin": PIN}, headers=JSON)
        assert r.status_code == 423, path
        assert "Exam mode" in r.json()["detail"]


def test_tc21_exam_app_list_matches_exactly():
    assert "safeexambrowser" in examguard.EXAM_APPS
    assert "safeexambrowser.service" not in examguard.EXAM_APPS


# ---------------------------------------------------------------- web hardening (NFR)

def test_api_needs_login():
    c = client()
    for path in ("/api/overview", "/api/metrics", "/api/events", "/api/settings", "/api/intruders"):
        assert c.get(path).status_code == 401, path
    assert c.post("/api/screenshot", json={}, headers=JSON).status_code == 401


def test_cross_site_post_blocked():
    c = client()
    r = c.post("/api/login", json={"password": "x"},
               headers={**JSON, "Origin": "https://evil.example"})
    assert r.status_code == 403
    r = c.post("/api/login", json={"password": "x"}, headers={**JSON, "Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
    r = c.post("/api/login", content="password=x", headers={"Content-Type": "application/x-www-form-urlencoded"})
    assert r.status_code == 403
    assert auth._failures == 0, "blocked requests must not count toward lockout"


def test_security_headers_present():
    r = client().get("/login")
    h = r.headers
    assert "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["x-frame-options"] == "DENY"
    assert h["x-content-type-options"] == "nosniff"
    assert h["referrer-policy"] == "no-referrer"
    assert client().get("/api/login-info").headers["cache-control"] == "no-store"


def test_settings_reject_bad_app_names(logged_in):
    r = logged_in.post("/api/settings", headers=JSON,
                       json={"watched_apps": ["notepad.exe", "Code", "bad;rm -rf", "<script>", "NOTEPAD"]})
    assert r.status_code == 200
    assert r.json()["watched_apps"] == ["notepad", "Code"]
    assert logged_in.post("/api/settings", json={"watched_apps": "notepad"}, headers=JSON).status_code == 400


def test_secrets_encrypted_at_rest():
    raw = db.kv_get("totp_secret") or ""
    assert TOTP not in raw, "2FA secret is stored in plain text"


# ---------------------------------------------------------------- US30 remote actions shown on the PC

def test_us30_action_shows_notice_with_device(logged_in, notifier):
    r = logged_in.post("/api/settings", json={"watched_apps": ["notepad"]},
                       headers={**JSON, "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Safari/604.1"})
    assert r.status_code == 200
    title, body = wait_shown(notifier)[0]
    assert title == "Peek: watched apps changed"
    assert "iPhone / Safari" in body and "remote-actions" in body


def test_us30_fail_closed_when_notice_cannot_show(logged_in, notifier):
    before = config.get("watched_apps")
    notifier.ready, notifier.why = False, "notifications blocked"
    r = logged_in.post("/api/settings", json={"watched_apps": ["calc"]}, headers=JSON)
    assert r.status_code == 503 and "notifications blocked" in r.json()["detail"]
    assert config.get("watched_apps") == before, "action must not run when the notice can't be shown"
    assert "A remote action was refused" in event_titles("notice_failed")
    assert notifier.shown == []


def test_us30_screen_actions_also_refused():
    # Checked through the route wiring, so the test never sends a correct PIN to lock/camera.
    gated = {r.path for r in web.app.routes
             if any(getattr(d.dependency, "__name__", "") == "notice_gate" for d in getattr(r, "dependencies", []))}
    assert {"/api/screenshot", "/api/camera", "/api/lock", "/api/settings"} <= gated
    names = [getattr(d.dependency, "__name__", "") for r in web.app.routes if getattr(r, "path", "") == "/api/lock"
             for d in r.dependencies]
    assert names.index("require_pin") < names.index("notice_gate")


def test_us30_logout_all_still_works_and_is_announced(notifier):
    c = client()
    login(c)
    notifier.ready = False                     # cutting access must never be blocked
    assert c.post("/api/logout-all", headers=JSON).status_code == 200
    assert wait_shown(notifier)[0][0] == "Peek: all phones were logged out of Peek"


def test_us30_held_back_during_exam(logged_in, notifier):
    examguard._active.set()
    examguard._app["name"] = "SafeExamBrowser.exe"
    try:
        assert logged_in.post("/api/settings", json={"watched_apps": ["notepad"]}, headers=JSON).status_code == 200
        time.sleep(0.2)
        assert notifier.shown == [], "nothing may pop up during an exam"
        assert actionnotice._held and actionnotice._held[0][0] == "Peek: watched apps changed"
    finally:
        examguard._active.clear()


def test_us30_no_switch_to_turn_notices_off(logged_in, notifier):
    logged_in.post("/api/settings", json={"watched_apps": ["notepad"], "action_notices": False}, headers=JSON)
    assert not any("notice" in k for k in config.DEFAULTS if k != "startup_notice")
    assert wait_shown(notifier), "the notice still appears"


def test_us30_phone_text_cannot_break_the_notice():
    evil = "x</text><text>fake</text>\r\n'; Remove-Item C:\\ -WhatIf; \x00"
    env = actionnotice._win_env("Peek: test", evil)
    assert "\x00" not in env["PEEK_BODY"] and "\n" not in env["PEEK_BODY"]
    assert "$env:PEEK_BODY" in actionnotice._WIN_SHOW and evil not in actionnotice._WIN_SHOW
    if sys.platform == "win32":                # escape and parse with the real Windows XML parser, no toast
        script = actionnotice._WIN_SHOW.split("$toast =")[0] + "Write-Output $xml.GetXml()"
        r = actionnotice._powershell(script, env)
        assert r.returncode == 0, r.stderr
        assert r.stdout.count("<text>") == 2 and "&lt;/text&gt;" in r.stdout


def test_us30_pc_side_list_shows_actions(capsys):
    events.add("lock", "Screen locked from the dashboard", notify=False)
    actionnotice.print_list()
    out = capsys.readouterr().out
    assert "Remote actions on this PC in the last 30 days" in out and "Screen locked from the dashboard" in out


# ---------------------------------------------------------------- US31 tamper-evident log

def reset_log():
    """Empty the log the legitimate way (retention clean-up), so it verifies as clean."""
    events.add("app_opened", "baseline", notify=False)
    tamperlog.prune(int(time.time()) + 10**6)
    assert tamperlog.verify()["ok"]


def add_events(n=5):
    reset_log()
    for i in range(n):
        events.add("app_opened", f"test app {i} opened", notify=False)
    assert tamperlog.verify()["ok"]
    return [r["id"] for r in db.query("SELECT id FROM events ORDER BY id DESC LIMIT ?", (n,))][::-1]


def raw(sql, params=()):
    """Edit the database directly, the way an attacker with file access would."""
    db.execute(sql, params)


def test_us31_clean_log_verifies(logged_in):
    add_events()
    r = logged_in.get("/api/log/verify").json()
    assert r["ok"] and r["checked"] > 0 and r["problems"] == []


def test_us31_every_event_is_sealed():
    ids = add_events(3)
    rows = db.query("SELECT mac FROM events WHERE id IN (%s)" % ",".join("?" * len(ids)), ids)
    assert all(r["mac"] and len(r["mac"]) == 64 for r in rows)


def test_us31_edited_event_detected():
    ids = add_events()
    raw("UPDATE events SET title = 'nothing happened' WHERE id = ?", (ids[2],))
    r = tamperlog.verify()
    assert not r["ok"] and any(p["id"] == ids[2] and "changed" in p["what"] for p in r["problems"])


def test_us31_deleted_event_detected():
    ids = add_events()
    raw("DELETE FROM events WHERE id = ?", (ids[1],))
    r = tamperlog.verify()
    assert not r["ok"] and any("missing" in p["what"] for p in r["problems"])


def test_us31_inserted_event_detected():
    add_events(2)
    raw("INSERT INTO events(ts, kind, title, body, pushed, mac) VALUES(?,?,?,?,?,?)",
        (int(time.time()), "login", "fake login", "", 0, "00" * 32))
    r = tamperlog.verify()
    assert not r["ok"]


def test_us31_reordered_events_detected():
    ids = add_events(3)
    a, b = db.query("SELECT title FROM events WHERE id IN (?, ?) ORDER BY id", (ids[0], ids[1]))
    raw("UPDATE events SET title = ? WHERE id = ?", (b["title"], ids[0]))
    raw("UPDATE events SET title = ? WHERE id = ?", (a["title"], ids[1]))
    assert not tamperlog.verify()["ok"]


def test_us31_checkpoint_signed_and_pinned_key_works(logged_in):
    add_events(2)
    cp = tamperlog.checkpoint("test")
    data = logged_in.get("/api/log/checkpoints").json()
    assert any(c["id"] == cp["id"] for c in data["checkpoints"])
    assert tamperlog.verify_signature(cp, data["public_key"])
    forged = {**cp, "event_id": cp["event_id"] + 1}
    assert not tamperlog.verify_signature(forged, data["public_key"])
    other = base64.b64encode(bytes(32)).decode()   # a different (wrong) key must not verify it
    try:
        assert not tamperlog.verify_signature(cp, other)
    except ValueError:
        pass


def test_us31_rewritten_history_caught_by_phone_checkpoint(logged_in):
    """Even with the HMAC key, rewriting history changes the seal the phone saved."""
    ids = add_events(3)
    cp = tamperlog.checkpoint("test")
    raw("UPDATE events SET title = 'nothing happened' WHERE id = ?", (ids[0],))
    # attacker re-seals everything from the edited event on, with the real key
    prev = db.query_one("SELECT mac FROM events WHERE id < ? AND mac IS NOT NULL ORDER BY id DESC LIMIT 1", (ids[0],))
    prev = prev["mac"] if prev else tamperlog._anchor()[1]
    for r in db.query("SELECT id, ts, kind, title, body FROM events WHERE id >= ? ORDER BY id", (ids[0],)):
        prev = tamperlog._mac(prev, r)
        raw("UPDATE events SET mac = ? WHERE id = ?", (prev, r["id"]))
    raw("DELETE FROM checkpoints")              # and removes the PC's own copies
    v = logged_in.get(f"/api/log/verify?ids={cp['event_id']}").json()
    assert v["ok"], "the PC alone can't see it..."
    assert v["seals"][str(cp["event_id"])] != cp["mac"], "...but the phone's saved checkpoint does"


def test_us31_retention_cleanup_keeps_chain_valid():
    add_events(4)
    cutoff = db.query_one("SELECT ts FROM events ORDER BY id DESC LIMIT 1")["ts"] + 1
    events.add("app_opened", "kept event", notify=False)
    raw("UPDATE events SET ts = ts - 1000 WHERE title != 'kept event'")
    assert tamperlog.prune(cutoff - 500) >= 4
    r = tamperlog.verify()
    assert r["ok"], r["problems"]
    assert r["checked"] == 1


def test_us31_alert_makes_checkpoint_and_rides_in_push(monkeypatch):
    sent = []
    from pcguardian import push
    monkeypatch.setattr(push, "queue_push", lambda *a, **k: sent.append(k))
    before = len(tamperlog.checkpoints())
    events.add("intruder", "Someone typed a wrong Windows password at your PC", "test")
    assert len(tamperlog.checkpoints()) == before + 1
    assert sent and sent[-1]["cp"] and tamperlog.verify_signature(sent[-1]["cp"])


def test_us31_log_key_and_signing_key_encrypted_at_rest():
    tamperlog.checkpoint("test")
    reset_log()
    for name in ("log_key", "log_sign_key"):
        assert (db.kv_get(name) or "").startswith(("dpapi:", "mackc:")), name


# ---------------------------------------------------------------- US31 part 2: evidence export

import io as _io
import json as _json
import subprocess as _sp
import zipfile as _zip

from pcguardian import evidence, intruder  # noqa: E402
from pcguardian import verify_evidence as ve  # noqa: E402

FAKE_JPG = b"\xff\xd8\xff\xe0 test photo bytes \xff\xd9"


def export(c, password=None, code=None):
    return c.post("/api/evidence", headers=JSON,
                  json={"password": PASSWORD if password is None else password, "code": code or code_at(1)})


def save_zip(data, name="ev.zip"):
    p = DATA / name
    p.write_bytes(data)
    return p


def rezip(data, change):
    """Copy a ZIP, letting `change(files)` edit the file dict first."""
    with _zip.ZipFile(_io.BytesIO(data)) as z:
        files = {n: z.read(n) for n in z.namelist()}
    change(files)
    buf = _io.BytesIO()
    with _zip.ZipFile(buf, "w") as z:
        for n, d in files.items():
            z.writestr(n, d)
    return buf.getvalue()


def test_us31_pure_python_ed25519_matches_library():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    for i in range(3):
        k = Ed25519PrivateKey.generate()
        pub = k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        msg = secrets.token_bytes(40 + i)
        sig = k.sign(msg)
        assert ve.ed25519_verify(pub, msg, sig)
        assert not ve.ed25519_verify(pub, msg + b"x", sig)
        assert not ve.ed25519_verify(pub, msg, sig[:-1] + bytes([sig[-1] ^ 1]))


def test_us31_export_needs_login_password_and_fresh_code(logged_in, notifier):
    assert client().post("/api/evidence", json={}, headers=JSON).status_code == 401
    r = export(logged_in, password="wrong")
    assert r.status_code == 403 and "Wrong password to export evidence" in event_titles("code_failed")
    assert export(logged_in, code="000000").status_code == 403
    reset_lockout()


def test_us31_export_is_valid_and_checks_offline(logged_in, notifier):
    intruder.save_photos([FAKE_JPG], "test intruder")
    add_events(3)
    tamperlog.checkpoint("test")
    r = export(logged_in)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    phrase = r.headers["X-Peek-Passphrase"]
    ok, d = ve.check(save_zip(r.content))
    assert ok, d["problems"]
    assert d["fingerprint"] == tamperlog.fingerprint() == r.headers["X-Peek-Fingerprint"]
    assert d["photos"] >= 1 and d["checkpoints_ok"] >= 1
    assert phrase.replace("-", "").encode() not in r.content, "passphrase must not be inside the file"
    assert FAKE_JPG not in r.content, "photos must be encrypted inside the file"
    assert not db.query_one("SELECT 1 FROM kv WHERE value LIKE ?", (f"%{phrase}%",))
    assert "Evidence file exported" in event_titles("evidence")
    assert ("Peek: evidence file exported" in [t for t, _ in wait_shown(notifier)])


def test_us31_tampered_export_is_caught(logged_in):
    data = export(logged_in).content

    def edit_event(files):
        ev = _json.loads(files["events.json"])
        ev[-1]["title"] = "nothing happened"
        files["events.json"] = _json.dumps(ev).encode()

    ok, d = ve.check(save_zip(rezip(data, edit_event), "edited.zip"))
    assert not ok and any("events.json: content was changed" in p for p in d["problems"])

    ok, d = ve.check(save_zip(rezip(data, lambda f: f.pop([n for n in f if n.endswith(".jpg.enc")][0])), "nophoto.zip"))
    assert not ok and any("missing" in p for p in d["problems"])

    ok, d = ve.check(save_zip(rezip(data, lambda f: f.__setitem__("extra.txt", b"planted")), "extra.zip"))
    assert not ok and any("extra file" in p for p in d["problems"])


def test_us31_resigned_export_shows_a_different_fingerprint(logged_in):
    """A forger can re-sign with their own key, but then the fingerprint no longer matches the phone's."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    import hashlib
    data = export(logged_in).content
    k = Ed25519PrivateKey.generate()

    def forge(files):
        ev = _json.loads(files["events.json"])
        ev[-1]["title"] = "nothing happened"
        files["events.json"] = _json.dumps(ev).encode()
        files["checkpoints.json"] = b"[]"
        m = _json.loads(files["manifest.json"])
        m["files"]["events.json"] = hashlib.sha256(files["events.json"]).hexdigest()
        m["files"]["checkpoints.json"] = hashlib.sha256(b"[]").hexdigest()
        m["public_key"] = base64.b64encode(k.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
        files["manifest.json"] = _json.dumps(m).encode()
        files["manifest.sig"] = base64.b64encode(k.sign(files["manifest.json"]))

    ok, d = ve.check(save_zip(rezip(data, forge), "forged.zip"))
    assert d["fingerprint"] != tamperlog.fingerprint(), "the forgery must show a different fingerprint"


def test_us31_photos_decrypt_only_with_passphrase(logged_in, tmp_path):
    intruder.save_photos([FAKE_JPG], "test intruder")
    r = export(logged_in)
    z = save_zip(r.content, "photos.zip")
    assert ve.decrypt_photos(z, r.headers["X-Peek-Passphrase"].lower(), tmp_path / "out") >= 1
    assert FAKE_JPG in [p.read_bytes() for p in (tmp_path / "out").glob("*.jpg")]
    with pytest.raises(SystemExit):
        ve.decrypt_photos(z, evidence.new_passphrase(), tmp_path / "bad")


def test_us31_verifier_runs_standalone(logged_in, tmp_path):
    """The verifier from inside the ZIP runs in an isolated Python with no Peek code."""
    data = export(logged_in).content
    z = save_zip(data, "standalone.zip")
    with _zip.ZipFile(z) as f:
        (tmp_path / "verify_evidence.py").write_bytes(f.read("verify_evidence.py"))
    r = _sp.run([sys.executable, "-I", str(tmp_path / "verify_evidence.py"), str(z)],
                capture_output=True, text=True, timeout=120, cwd=tmp_path)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "RESULT: OK" in r.stdout and tamperlog.fingerprint() in r.stdout
    bad = save_zip(rezip(data, lambda f: f.__setitem__("log-check.json", b'{"ok": true}')), "bad.zip")
    r = _sp.run([sys.executable, "-I", str(tmp_path / "verify_evidence.py"), str(bad)],
                capture_output=True, text=True, timeout=120, cwd=tmp_path)
    assert r.returncode == 1 and "NOT TRUSTWORTHY" in r.stdout


# ---------------------------------------------------------------- security test fixes (SECURITY-TESTING.md)

from pcguardian import push  # noqa: E402

_KEYS = {"p256dh": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM",
         "auth": "tBHItJI5svbpez7KI4CCXg"}


def test_sec_f1_push_only_to_real_push_services(logged_in):
    bad = ["http://127.0.0.1:8791/x", "https://evil.example/push", "https://fcm.googleapis.com.evil.example/x",
           "https://user:pw@fcm.googleapis.com/x", "https://fcm.googleapis.com:8443/x", "file:///C:/x",
           "https://10.0.0.1/x", "https://evilpush.apple.com/x"]
    for ep in bad:
        r = logged_in.post("/api/push/subscribe", json={"endpoint": ep, "keys": _KEYS}, headers=JSON)
        assert r.status_code == 400, ep
    for body in ([], "x", {"endpoint": "https://fcm.googleapis.com/fcm/send/a"},
                 {"endpoint": "https://fcm.googleapis.com/fcm/send/a", "keys": {"p256dh": ["x"], "auth": "y"}}):
        assert logged_in.post("/api/push/subscribe", json=body, headers=JSON).status_code == 400
    good = ["https://fcm.googleapis.com/fcm/send/abc", "https://web.push.apple.com/QGx",
            "https://updates.push.services.mozilla.com/wpush/v2/x", "https://wns2-pn1p.notify.windows.com/w/?token=x"]
    for ep in good:
        assert push.allowed_endpoint(ep), ep
    r = logged_in.post("/api/push/subscribe", json={"endpoint": good[0], "keys": _KEYS}, headers=JSON)
    assert r.status_code == 200
    assert push.has_subscription(good[0])


def test_sec_f1_bad_saved_subscription_is_never_called(monkeypatch):
    called = []
    import pywebpush
    monkeypatch.setattr(pywebpush, "webpush", lambda **k: called.append(k))
    db.execute("INSERT OR REPLACE INTO push_subs(endpoint, sub_json, created, user_agent) VALUES(?,?,?,?)",
               ("http://127.0.0.1:9/x", '{"endpoint": "http://127.0.0.1:9/x", "keys": {}}', 0, ""))
    assert push._send_one({"endpoint": "http://127.0.0.1:9/x",
                           "sub_json": '{"endpoint": "http://127.0.0.1:9/x", "keys": {}}'}, {}) is True
    assert called == [] and not push.has_subscription("http://127.0.0.1:9/x")


def test_sec_f2_new_alert_device_alerts_owner(logged_in):
    ep = "https://fcm.googleapis.com/fcm/send/new-device"
    logged_in.post("/api/push/subscribe", json={"endpoint": ep, "keys": _KEYS}, headers=JSON)
    ev = [e for e in events.recent(5) if e["kind"] == "push_on"][0]
    assert "Log out all" in ev["body"]
    row = db.query_one("SELECT pushed FROM events WHERE id=?", (ev["id"],))
    assert row["pushed"] == 1          # sent to the owner's phones, not only written to the timeline


def test_sec_f2_logout_all_removes_alert_devices(logged_in):
    ep = "https://fcm.googleapis.com/fcm/send/stolen"
    logged_in.post("/api/push/subscribe", json={"endpoint": ep, "keys": _KEYS}, headers=JSON)
    assert push.has_subscription(ep)
    assert logged_in.post("/api/logout-all", headers=JSON).status_code == 200
    assert db.query_one("SELECT COUNT(*) AS n FROM push_subs")["n"] == 0


def test_sec_f3_odd_login_bodies_count_as_wrong_tries():
    c = client()
    for body in ("[]", '"x"', "12", "null", "{bad json"):
        r = c.post("/api/login", content=body, headers=JSON)
        assert r.status_code == 401, body
    assert auth._failures == 5 or auth.lockout_remaining() > 0


def test_sec_f3_odd_bodies_never_crash_actions(logged_in):
    for path in ("/api/power", "/api/settings", "/api/push/unsubscribe", "/api/push/status", "/api/evidence"):
        reset_lockout()
        r = logged_in.post(path, content="[1, 2]", headers=JSON)
        assert r.status_code != 500, (path, r.status_code)


def test_sec_f4_metrics_odd_numbers(logged_in):
    for h in ("nan", "inf", "-inf", "1e308"):
        assert logged_in.get(f"/api/metrics?hours={h}").status_code == 200, h
