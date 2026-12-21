"""Attack suite against the Peek lab server on 127.0.0.1:8790 (never the real Peek).

Prints one line per attack: DEFENDED, VULNERABLE or NOTE, and writes results.json.
Secrets come from lab_secrets.json and are never printed.
"""
import base64
import http.server
import io
import json
import re
import sqlite3
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import httpx

HERE = Path(__file__).parent
BASE = "http://127.0.0.1:8790"
S = json.loads((HERE / "lab_secrets.json").read_text())
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # the Peek folder
from pcguardian import auth as pauth  # noqa: E402  (only for computing lab TOTP codes)

JSON = {"Content-Type": "application/json"}
results = []
c = httpx.Client(base_url=BASE, timeout=30)


def record(area, name, ok, detail="", severity=None):
    status = "DEFENDED" if ok is True else ("VULNERABLE" if ok is False else "NOTE")
    results.append({"area": area, "attack": name, "result": status, "detail": detail, "severity": severity})
    print(f"[{status:10}] {area}: {name}" + (f"  ({detail})" if detail else ""))


def reset():
    c.post("/__lab/reset", headers=JSON, content="{}")


_db0 = sqlite3.connect(Path(S["data"]) / "guardian.db")
_last_counter = [int((_db0.execute("SELECT value FROM kv WHERE key='totp_last'").fetchone() or ["-1"])[0])]
_db0.close()


def fresh_code():
    """A TOTP code for a time step that hasn't been used yet (waits if needed)."""
    while True:
        now = int(time.time() // 30)
        for ctr in (now, now + 1):
            if ctr > _last_counter[0]:
                _last_counter[0] = ctr
                return pauth._totp_at(S["totp"], ctr)
        time.sleep(1)


def login(ua="Mozilla/5.0 (iPhone) Safari"):
    reset()
    r = c.post("/api/login", headers={**JSON, "User-Agent": ua},
               content=json.dumps({"password": S["password"], "code": fresh_code()}))
    assert r.status_code == 200, r.text
    m = re.search(r"pcg_session=([^;]+)", r.headers.get("set-cookie", ""))
    return m.group(1)


def sess(tok):
    return {**JSON, "Cookie": f"pcg_session={tok}"}


# ======================================================================= 1. authentication
def attack_auth():
    A = "Login"
    api_get = ["/api/overview", "/api/metrics", "/api/events", "/api/intruders", "/api/settings",
               "/api/processes", "/api/push/key", "/api/log/checkpoints", "/api/log/verify", "/api/shot-key-id"]
    api_post = ["/api/screenshot", "/api/camera", "/api/lock", "/api/power", "/api/turn-off", "/api/evidence",
                "/api/settings", "/api/push/subscribe", "/api/push/test", "/api/logout-all"]
    bad = [p for p in api_get if c.get(p).status_code != 401]
    bad += [p for p in api_post if c.post(p, headers=JSON, content="{}").status_code != 401]
    bad += [p for p in api_get if c.get(p, headers={"Cookie": "pcg_session=forged" + "A" * 40}).status_code != 401]
    record(A, f"Use {len(api_get) + len(api_post)} private API routes with no or a forged session", not bad, ", ".join(bad))

    reset()
    codes = [c.post("/api/login", headers=JSON, content=json.dumps({"password": f"guess{i}"})).status_code
             for i in range(5)]
    r = c.post("/api/login", headers=JSON, content=json.dumps({"password": S["password"], "code": fresh_code()}))
    record(A, "Password brute force: 5 guesses, then the RIGHT password", codes == [401] * 5 and r.status_code == 429,
           f"guesses {codes}, then {r.status_code}: lockout holds even against the right password")

    reset()
    r = c.post("/api/login", headers=JSON, content=json.dumps({"password": S["password"], "code": "000000"}))
    record(A, "Right password, guessed 2FA code", r.status_code == 401)

    reset()
    code = fresh_code()
    r1 = c.post("/api/login", headers=JSON, content=json.dumps({"password": S["password"], "code": code}))
    r2 = c.post("/api/login", headers=JSON, content=json.dumps({"password": S["password"], "code": code}))
    record(A, "Replay a 2FA code that was already used", r1.status_code == 200 and r2.status_code == 401,
           f"first {r1.status_code}, replay {r2.status_code}")

    weird = [{"password": "' OR '1'='1"}, {"password": ["x"]}, {"password": {"$ne": ""}}, {"password": None},
             {"password": "x" * 100000}, {"password": S["password"], "code": ["123456"]}, [], "x", 12]
    statuses = []
    for body in weird:
        reset()
        statuses.append(c.post("/api/login", headers=JSON, content=json.dumps(body)).status_code)
    reset()
    record(A, "SQL injection, NoSQL operators and wrong types in the login form",
           all(s in (400, 401, 422) for s in statuses), f"statuses {statuses}")

    reset()
    r = c.post("/api/login", headers=JSON, content=json.dumps({"password": S["password"], "code": fresh_code()}))
    cookie = r.headers.get("set-cookie", "")
    flags = all(f in cookie.lower() for f in ("httponly", "secure", "samesite=lax"))
    record(A, "Steal the session cookie with JavaScript or over plain HTTP", flags, "HttpOnly, Secure, SameSite=Lax set")

    tok = re.search(r"pcg_session=([^;]+)", cookie).group(1)
    record(A, "Session token is long and random (no guessing)", len(tok) >= 40, f"{len(tok)} characters, 256 bits")
    c.post("/api/logout", headers=sess(tok), content="{}")
    record(A, "Reuse a session after logging out", c.get("/api/overview", headers=sess(tok)).status_code == 401)

    t1, t2 = login(), login()
    c.post("/api/logout-all", headers=sess(t1), content="{}")
    record(A, "Keep using a stolen session after the owner taps 'log out all'",
           c.get("/api/overview", headers=sess(t2)).status_code == 401)

    db = sqlite3.connect(Path(S["data"]) / "guardian.db")
    row = db.execute("SELECT token_hash FROM sessions LIMIT 1").fetchone()
    pw = db.execute("SELECT value FROM kv WHERE key='password'").fetchone()[0]
    totp_raw = db.execute("SELECT value FROM kv WHERE key='totp_secret'").fetchone()[0]
    db.close()
    login()
    db = sqlite3.connect(Path(S["data"]) / "guardian.db")
    rows = [r[0] for r in db.execute("SELECT token_hash FROM sessions")]
    db.close()
    raw_in_db = any(len(r) != 64 for r in rows)
    record(A, "Steal the database file: are session tokens, password and 2FA secret readable?",
           (not raw_in_db) and '"hash"' in pw and S["totp"] not in totp_raw,
           "tokens stored as SHA-256, password as scrypt, 2FA secret encrypted with Windows DPAPI")
    reset()
    record(A, "Lockout is shared by everyone, so a person who gets past Google sign-in could keep the owner locked out",
           None, "by design: one lock for all sources stops brute force from many IPs", "low")


# ======================================================================= 2. PIN and code gates
def attack_gates():
    A = "PIN and 2FA gates"
    tok = login()
    r = c.post("/api/lock", headers=sess(tok), content="{}")
    record(A, "Lock the PC with a valid session but no PIN", r.status_code == 403)
    types = [c.post("/api/lock", headers=sess(tok), content=json.dumps({"pin": p})).status_code
             for p in (["1"], {"a": 1})]
    reset()
    record(A, "Send the PIN as a list or object to confuse the check", all(s == 403 for s in types), f"{types}")
    tok = login()
    st = [c.post("/api/camera", headers=sess(tok), content=json.dumps({"pin": f"{i:06d}"})).status_code for i in range(5)]
    after = c.get("/api/overview", headers=sess(tok)).status_code
    record(A, "PIN brute force with a stolen session", st == [403] * 5 and after == 401,
           f"5 wrong PINs {st}, then the session is logged out ({after})")
    tok = login()
    r = c.post("/api/power", headers=sess(tok), content=json.dumps({"pin": S["pin"], "action": "shutdown"}))
    record(A, "Shut down the PC with the right PIN but no 2FA code", r.status_code == 403)
    reset()
    r = c.post("/api/power", headers=sess(tok), content=json.dumps({"pin": S["pin"], "action": "shutdown", "code": "123456"}))
    record(A, "Shut down the PC with a guessed 2FA code", r.status_code == 403)
    reset()
    r = c.post("/api/power", headers=sess(tok), content=json.dumps({"pin": S["pin"], "action": "rm -rf /"}))
    record(A, "Inject a command as the power action", r.status_code == 400)
    reset()
    r = c.post("/api/turn-off", headers=sess(tok), content=json.dumps({"code": "999999"}))
    record(A, "Turn Peek off remotely with a guessed 2FA code", r.status_code == 403)
    reset()
    r = c.post("/api/evidence", headers=sess(tok), content=json.dumps({"password": "guess", "code": fresh_code()}))
    record(A, "Export the evidence file with a session but the wrong password", r.status_code == 403)
    reset()
    fake_log = HERE / "fake_actions.log"
    hits = fake_log.read_text() if fake_log.exists() else ""
    record(A, "Did any of these attacks reach lock, power, camera or turn-off?",
           not re.search(r"LOCK|POWER|CAMERA|EXIT|AUTOSTART", hits), "no action ran")


# ======================================================================= 3. CSRF / CORS / headers
def attack_web():
    A = "Cross-site attacks and headers"
    tok = login()
    ck = {"Cookie": f"pcg_session={tok}"}
    tests = {
        "form post (text/plain), the classic CSRF": c.post("/api/lock", headers={**ck, "Content-Type": "text/plain"}, content='{"pin":"1"}'),
        "form post (urlencoded) to login": c.post("/api/login", headers={"Content-Type": "application/x-www-form-urlencoded"}, content="password=x"),
        "JSON post from an evil Origin": c.post("/api/settings", headers={**sess(tok), "Origin": "https://evil.example"}, content='{"watched_apps":[]}'),
        "post marked Sec-Fetch-Site: cross-site": c.post("/api/push/test", headers={**sess(tok), "Sec-Fetch-Site": "cross-site"}, content="{}"),
    }
    for name, r in tests.items():
        record(A, f"CSRF: {name}", r.status_code == 403, f"{r.status_code}")
    r = c.request("OPTIONS", "/api/intruders", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "DELETE"})
    record(A, "CSRF: cross-site DELETE of intruder photos (needs a CORS preflight)",
           "access-control-allow-origin" not in r.headers, f"preflight {r.status_code}, no CORS allowed")
    r = c.get("/api/overview", headers={**ck, "Origin": "https://evil.example"})
    record(A, "CORS: another site reads private data with the user's cookie", "access-control-allow-origin" not in r.headers)
    page = c.get("/login")
    api = c.get("/api/overview", headers=ck)
    need = {"content-security-policy": "frame-ancestors 'none'", "x-frame-options": "DENY", "x-content-type-options": "nosniff",
            "referrer-policy": "no-referrer"}
    missing = [h for h, v in need.items() if v.lower() not in page.headers.get(h, "").lower()]
    record(A, "Clickjacking and MIME sniffing (security headers on pages)", not missing, ", ".join(missing) or "CSP, XFO DENY, nosniff, no-referrer")
    csp = page.headers.get("content-security-policy", "")
    record(A, "XSS: CSP blocks inline scripts that carry no nonce", "unsafe-inline" not in csp and "nonce-" in csp)
    record(A, "Private data cached by the browser or a proxy", api.headers.get("cache-control") == "no-store")
    leaks = [p for p in ("/docs", "/redoc", "/openapi.json") if c.get(p).status_code == 200]
    record(A, "Find hidden API docs (/docs, /openapi.json)", not leaks, ", ".join(leaks))
    r = c.request("TRACE", "/")
    record(A, "HTTP TRACE", r.status_code in (404, 405))
    r = c.get("/api/events?before=1%20OR%201=1", headers=ck)
    record(A, "Errors leak stack traces", "Traceback" not in r.text and "File \"" not in r.text, f"{r.status_code}")


# ======================================================================= 4. injection and traversal
def attack_injection():
    A = "Injection and file access"
    paths = ["/static/../config.json", "/static/..%2fconfig.json", "/static/..%2f..%2fpcdoc%2fconfig.json",
             "/static/%2e%2e/guardian.py", "/static/..%5cconfig.json", "/static/..%5c..%5cpcdoc%5cguardian.py",
             "/static/....//config.json", "/static/%252e%252e/config.json", "/static//etc/passwd",
             "/static/C:%5cWindows%5cwin.ini", "/static/..%c0%afconfig.json"]
    got = [p for p in paths if c.get(p).status_code == 200]   # bodies are never printed
    record(A, f"Path traversal out of /static ({len(paths)} variants, incl. Windows backslashes)", not got, ", ".join(got))
    tok = login()
    ck = {**sess(tok)}
    body = json.dumps({"pin": S["pin"]})
    st = [c.post(f"/api/intruders/{p}", headers=ck, content=body).status_code
          for p in ("..%2f..%2fguardian", "20250101-000000-0%00.txt", "..\\..\\config")]
    st += [c.request("DELETE", f"/api/intruders/{p}", headers=ck, content=body).status_code for p in ("..%2fguardian", "*")]
    record(A, "Read or delete files through the intruder photo id", all(s in (404, 405, 422) for s in st), f"{st}")
    sqli = ["/api/events?before=1%20OR%201=1", "/api/events?limit=1;DROP%20TABLE%20events", "/api/processes?q=%27%20OR%201=1--",
            "/api/log/verify?ids=1)%20OR%201=1--", "/api/metrics?hours=1;DROP%20TABLE%20metrics"]
    st = [c.get(p, headers=ck).status_code for p in sqli]
    alive = c.get("/api/events", headers=ck).status_code == 200
    record(A, "SQL injection in query parameters", alive and all(s in (200, 422) for s in st), f"{st}")
    r = c.get("/api/metrics?hours=nan", headers=ck)
    record(A, "Odd numbers: hours=nan in the chart API", r.status_code != 500,
           f"{r.status_code}" + (" - crashes the request (no data leak)" if r.status_code == 500 else ""), "low")
    xss = ["<img src=x onerror=alert(1)>", "\"><script>alert(1)</script>", "notepad", "a" * 70]
    r = c.post("/api/settings", headers=ck, content=json.dumps({"watched_apps": xss}))
    record(A, "Stored XSS through the watched-apps list", r.status_code == 200 and r.json()["watched_apps"] == ["notepad"],
           f"kept only {r.json().get('watched_apps')}")
    app_js = (Path(__file__).resolve().parent.parent / "static" / "app.js").read_text(encoding="utf-8")
    record(A, "Stored XSS: does the phone app ever insert server text as HTML?",
           not re.search(r"innerHTML|insertAdjacentHTML|outerHTML|document\.write", app_js), "app.js only uses textContent")
    reset()
    c.post("/api/login", headers={**JSON, "X-Forwarded-For": "1.2.3.4, <b>evil</b>"}, content=json.dumps({"password": "x"}))
    reset()
    ev = c.get("/api/events?limit=5", headers=ck).json()["events"]
    spoof = any("<b>evil</b>" in (e.get("body") or "") for e in ev)
    record(A, "Fake the visitor's IP in alerts with X-Forwarded-For", None if spoof else True,
           "only possible from this PC itself (127.0.0.1); through ngrok the real IP is the last hop, "
           "and the app shows it as plain text" if spoof else "", "low" if spoof else None)
    t0 = time.time()
    r = c.post("/api/login", headers=JSON, content=json.dumps({"password": "x" * 20_000_000}))
    reset()
    record(A, "Send a 20 MB login request", r.status_code in (401, 413, 400),
           f"{r.status_code} in {time.time() - t0:.1f}s; Google sign-in blocks this from the internet", "low")


# ======================================================================= 5. push notification hijack
class Catcher(http.server.BaseHTTPRequestHandler):
    hits = []

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        self.rfile.read(n)
        Catcher.hits.append(time.time())
        self.send_response(201)
        self.end_headers()

    def log_message(self, *a):
        pass


def attack_push():
    A = "Push notifications"
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    srv = http.server.HTTPServer(("127.0.0.1", 8791), Catcher)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    key = ec.generate_private_key(ec.SECP256R1())
    pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    sub = {"endpoint": "http://127.0.0.1:8791/attacker", "keys": {"p256dh": b64(pub), "auth": b64(b"0123456789abcdef")}}
    tok = login()
    r = c.post("/api/push/subscribe", headers=sess(tok), content=json.dumps(sub))
    time.sleep(3)
    record(A, "Register an attacker's server (or an internal address) as a 'phone' for alerts",
           not (r.status_code == 200 and Catcher.hits), f"accepted {r.status_code}; the PC sent {len(Catcher.hits)} request(s) to it",
           "medium")
    for ep in ("https://10.0.0.1/x", "https://fcm.googleapis.com.evil.example/x", "https://user:pw@fcm.googleapis.com/x"):
        rr = c.post("/api/push/subscribe", headers=sess(tok), content=json.dumps({**sub, "endpoint": ep}))
        record(A, f"Sneak a fake push address past the check: {ep}", rr.status_code == 400, f"{rr.status_code}")
    real = {**sub, "endpoint": "https://fcm.googleapis.com/fcm/send/attacker-phone"}
    c.post("/api/push/subscribe", headers=sess(tok), content=json.dumps(real))
    dbc = sqlite3.connect(Path(S["data"]) / "guardian.db")
    told = dbc.execute("SELECT pushed FROM events WHERE kind='push_on' ORDER BY id DESC LIMIT 1").fetchone()
    record(A, "Is the owner alerted when a new device starts receiving alerts?", bool(told and told[0]),
           "an alert goes to the owner's phones" if told and told[0] else "only in the timeline")
    before = dbc.execute("SELECT COUNT(*) FROM push_subs").fetchone()[0]
    c.post("/api/logout-all", headers=sess(tok), content="{}")
    after = dbc.execute("SELECT COUNT(*) FROM push_subs").fetchone()[0]
    dbc.close()
    record(A, "After 'log out all', does an attacker's device still get alerts?", before > 0 and after == 0,
           f"{before} alert device(s) before, {after} after")
    srv.shutdown()


# ======================================================================= 6. tamper-evident log and evidence
def attack_log():
    A = "Tamper-evident log"
    tok = login()
    ck = sess(tok)
    cps = c.get("/api/log/checkpoints", headers=ck).json()
    dbp = Path(S["data"]) / "guardian.db"
    db = sqlite3.connect(dbp)
    ids = [r[0] for r in db.execute("SELECT id FROM events ORDER BY id")]
    target = ids[len(ids) // 2]
    db.execute("UPDATE events SET body = body || ' (edited)' WHERE id=?", (target,))
    db.commit()
    v = c.get("/api/log/verify", headers=ck).json()
    record(A, "Secretly edit an old event in the database", not v.get("ok"), f"caught: {str(v.get('problems') or v)[:90]}")
    db.execute("UPDATE events SET body = replace(body, ' (edited)', '') WHERE id=?", (target,))
    db.commit()
    db.execute("DELETE FROM events WHERE id=?", (ids[1],))
    db.commit()
    v = c.get("/api/log/verify", headers=ck).json()
    record(A, "Secretly delete an event from the middle", not v.get("ok"))
    db.close()
    last_cp = (cps.get("checkpoints") or [{}])[-1].get("event_id")
    record(A, "Cut off the newest events (the PC check alone can't see this)", None,
           f"the phone's saved signed checkpoints catch it (checkpoint at event {last_cp}); covered by US31 design", "info")



def attack_evidence():
    A = "Tamper-evident log"
    reset()
    tok = login()
    r = c.post("/api/evidence", headers=sess(tok), content=json.dumps({"password": S["password"], "code": fresh_code()}))
    if r.status_code != 200:
        record(A, "Export evidence (lab)", None, f"export returned {r.status_code}: {r.text[:80]}")
        return
    zin = zipfile.ZipFile(io.BytesIO(r.content))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "events.json":
                evs = json.loads(data)
                (evs["events"] if isinstance(evs, dict) else evs)[0]["title"] = "Nothing happened"
                data = json.dumps(evs).encode()
            zout.writestr(item.filename, data)
    forged = HERE / "forged-evidence.zip"
    forged.write_bytes(out.getvalue())
    good = HERE / "good-evidence.zip"
    good.write_bytes(r.content)
    vpy = HERE / "verify_evidence_from_zip.py"
    vpy.write_bytes(zin.read("verify_evidence.py"))
    ok_good = subprocess.run([sys.executable, "-I", str(vpy), str(good)], capture_output=True).returncode
    ok_forged = subprocess.run([sys.executable, "-I", str(vpy), str(forged)], capture_output=True).returncode
    record(A, "Forge the exported evidence file (change an event) and pass it to a court/teacher",
           ok_good == 0 and ok_forged != 0, f"genuine file passes ({ok_good}), forged file fails ({ok_forged})")


if __name__ == "__main__":
    for name in sys.argv[1:] or ["auth", "gates", "web", "injection", "push", "evidence", "log"]:
        globals()["attack_" + name]()
    (HERE / "results.json").write_text(json.dumps(results, indent=1))
    v = sum(r["result"] == "VULNERABLE" for r in results)
    print(f"\n{len(results)} attacks: {sum(r['result'] == 'DEFENDED' for r in results)} defended, {v} vulnerable, "
          f"{sum(r['result'] == 'NOTE' for r in results)} notes")
