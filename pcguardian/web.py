"""FastAPI app: login, dashboard API, PWA files."""

import base64
import logging
import math
import os
import socket
import secrets
import threading
import re
import time
from urllib.parse import urlparse

import psutil
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from . import __version__, actionnotice, auth, config, evidence, tamperlog, db, events, examguard, intruder, monitor, push, shotcrypt, tunnel
from .platforms import current as platform

log = logging.getLogger(__name__)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


class TextGZip:
    """Compress pages and data, but not images (already compact or encrypted)."""

    def __init__(self, inner):
        self.inner = inner
        self.gzip = GZipMiddleware(inner, minimum_size=800)

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        skip = path.startswith(("/api/screenshot", "/api/camera", "/api/intruders")) or path.endswith(".png")
        await (self.inner if scope["type"] != "http" or skip else self.gzip)(scope, receive, send)


app.add_middleware(TextGZip)
app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")

CSP = ("default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; "
       "style-src 'self' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
       "img-src 'self' blob: data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")


def _blocked_api_write(request: Request):
    """Stop other websites from posting to this API (for example to trigger a login lockout)."""
    if request.method != "POST" or not request.url.path.startswith("/api/"):
        return False
    if request.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
        return True
    if request.headers.get("Sec-Fetch-Site", "").lower() == "cross-site":
        return True
    origin = request.headers.get("Origin")
    if not origin:
        return False
    allowed = {h.strip().lower() for h in (request.headers.get("Host", ""),
                                           request.headers.get("X-Forwarded-Host", "")) if h.strip()}
    return urlparse(origin).netloc.lower() not in allowed


@app.middleware("http")
async def security_headers(request: Request, call_next):
    if _blocked_api_write(request):
        response = JSONResponse({"error": "Request blocked."}, status_code=403)
    else:
        response = await call_next(request)
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Peek"] = "1"          # lets the app tell Peek apart from ngrok's own pages
    if request.url.path.startswith("/api/") or request.url.path == "/static/sw.js":
        response.headers["Cache-Control"] = "no-store"
    elif request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    else:
        response.headers["Cache-Control"] = "no-store"
    return response


def client_ip(request: Request):
    """Real visitor IP. ngrok and tailscale serve connect from 127.0.0.1 and pass it in X-Forwarded-For."""
    peer = request.client.host if request.client else ""
    fwd = request.headers.get("X-Forwarded-For", "")
    if peer in ("127.0.0.1", "::1") and fwd:
        return fwd.split(",")[-1].strip()      # the last hop is added by our proxy; earlier ones can be faked
    return peer or "unknown"


def _device(ua):
    for pat, name in ((r"iPhone", "iPhone"), (r"iPad", "iPad"), (r"Android", "Android phone"),
                      (r"Windows", "Windows PC"), (r"Macintosh", "Mac"), (r"Linux", "Linux PC")):
        if re.search(pat, ua):
            break
    else:
        name = "unknown device"
    browser = next((b for b in ("Edg", "OPR", "Chrome", "Firefox", "Safari") if b in ua), "")
    browser = {"Edg": "Edge", "OPR": "Opera"}.get(browser, browser)
    return f"{name}{' / ' + browser if browser else ''}"


NGROK_HOSTS = (".ngrok-free.app", ".ngrok.app", ".ngrok.dev", ".ngrok-free.dev")


def _via_ngrok(request: Request):
    hosts = (request.headers.get("Host", ""), request.headers.get("X-Forwarded-Host", ""))
    return any(h.split(":")[0].strip().lower().endswith(NGROK_HOSTS) for h in hosts)


def who(request: Request):
    """Who is connecting: Tailscale identity if present, else IP + device."""
    via_ngrok = _via_ngrok(request)
    login = None if via_ngrok else request.headers.get("Tailscale-User-Login")   # can be faked through ngrok
    ua = request.headers.get("User-Agent", "")
    if login:
        name = request.headers.get("Tailscale-User-Name")
        return f"{name or login} ({login}) on {_device(ua)}"
    via = " via ngrok" if via_ngrok else ""
    return f"IP {client_ip(request)} on {_device(ua)}{via}"


_seen_ips = {}   # ip -> last time we alerted about an unknown visitor


def _alert_unknown_visitor(request: Request):
    """Push once per IP per 6h when someone without a session opens the login page from outside this PC."""
    ip = client_ip(request)
    if ip in ("127.0.0.1", "::1", "unknown"):
        return
    now = time.time()
    if now - _seen_ips.get(ip, 0) < 6 * 3600:
        return
    _seen_ips[ip] = now
    events.add("visitor", "Someone opened the login page", f"From {who(request)}.")


async def _json_obj(request: Request):
    """The JSON body as a dict; anything else (bad JSON, a list, a number) counts as an empty form."""
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def require_session(request: Request):
    if not auth.valid_session(request.cookies.get(auth.COOKIE_NAME)):
        raise HTTPException(status_code=401, detail="Not logged in")


# ---------------------------------------------------------------- pages

_STYLE_TAG = re.compile(r'<link rel="stylesheet" href="/static/style\.css">')
_SCRIPT_TAG = re.compile(r'<script src="/static/([\w-]+\.js)(?:\?[^"]*)?"></script>')
_LOGO_SRC = 'src="/static/icons/peek.svg"'


def _page(name):
    # CSS/JS/logo go inside the HTML: a <script src> can't send ngrok-skip-browser-warning, so once
    # ngrok's 7-day cookie lapses (never renewed inside the installed app) it gets ngrok's warning page.
    static = config.STATIC_DIR
    html = (static / name).read_text(encoding="utf-8")
    nonce = secrets.token_urlsafe(16)

    def script(m):
        code = (static / m.group(1)).read_text(encoding="utf-8").replace("</script", "<\\/script")
        return f'<script nonce="{nonce}">{code}</script>'

    html = _STYLE_TAG.sub(lambda m: f'<style nonce="{nonce}">{(static / "style.css").read_text(encoding="utf-8")}</style>', html)
    html = _SCRIPT_TAG.sub(script, html)
    html = html.replace("<script>", f'<script nonce="{nonce}">')
    logo = base64.b64encode((static / "icons" / "peek.svg").read_bytes()).decode()
    html = html.replace(_LOGO_SRC, f'src="data:image/svg+xml;base64,{logo}"')
    csp = CSP.replace("script-src 'self'", f"script-src 'self' 'nonce-{nonce}'") \
             .replace("style-src 'self'", f"style-src 'self' 'nonce-{nonce}'")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache", "Content-Security-Policy": csp})


@app.get("/ngrok/callback/error")
def ngrok_oauth_error():
    return RedirectResponse("/", status_code=303)


@app.get("/")
def index(request: Request):
    if not auth.valid_session(request.cookies.get(auth.COOKIE_NAME)):
        return RedirectResponse("/login", status_code=303)
    return _page("index.html")


@app.get("/login")
def login_page(request: Request):
    if auth.valid_session(request.cookies.get(auth.COOKIE_NAME)):
        return RedirectResponse("/", status_code=303)
    _alert_unknown_visitor(request)
    return _page("login.html")


@app.get("/sw.js")
def service_worker():
    return FileResponse(config.STATIC_DIR / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(config.STATIC_DIR / "manifest.webmanifest",
                        media_type="application/manifest+json")


@app.get("/about")
def about_page():
    """Public: Google's sign-in screen links here as the app's homepage."""
    return _page("about.html")


@app.get("/privacy")
def privacy_page():
    """Public: Google's sign-in screen links here as the app's privacy policy."""
    return _page("privacy.html")


@app.get("/welcome")
def welcome_page():
    """Public: Peek's branded step before Google sign-in."""
    return _page("welcome.html")


@app.get("/offline")
def offline_page():
    """Public: Peek's own screen, saved on the phone for when the PC can't be reached."""
    return _page("offline.html")


@app.get("/favicon.ico")
def favicon():
    return FileResponse(config.STATIC_DIR / "icons" / "icon-192.png", media_type="image/png")


# ---------------------------------------------------------------- login

@app.get("/api/login-info")
def login_info():
    return {"totp": auth.totp_enabled()}


@app.post("/api/login")
async def login(request: Request):
    remaining = auth.lockout_remaining()
    if remaining:
        return JSONResponse({"error": f"Too many wrong tries. Try again in {remaining // 60 + 1} min."},
                            status_code=429)
    data = await _json_obj(request)
    password = str(data.get("password", ""))
    if not auth.password_is_set():
        return JSONResponse({"error": "No password set. Run: python guardian.py --set-password"},
                            status_code=503)
    pw_ok = bool(password) and auth.check_password(password)
    code_ok = pw_ok and auth.check_totp(data.get("code"))   # only consume a code if the password matched
    if not (pw_ok and code_ok):
        count, lock_s = auth.record_failure()
        what = "password" if not pw_ok else "2FA code"
        body = f"Wrong {what}. Attempt {count} of {auth.MAX_FAILURES}, from {who(request)}."
        if lock_s:
            body += f" Logins are now locked for {lock_s // 60} minutes."
        title = ("Someone typed the wrong dashboard password" if not pw_ok
                 else "Correct password but WRONG 2FA code - change your password")
        events.add("login_failed", title, body)
        msg = "Wrong password or code." if auth.totp_enabled() else "Wrong password."
        if lock_s:
            msg += f" Locked for {lock_s // 60} minutes."
        return JSONResponse({"error": msg}, status_code=401)

    auth.record_success()
    token = auth.create_session(request.headers.get("User-Agent", ""))
    events.add("login", "New login to the dashboard",
               f"From {who(request)}. If this wasn't you, change the password.")
    resp = JSONResponse({"ok": True})
    resp.set_cookie(auth.COOKIE_NAME, token, max_age=auth.session_days() * 86400,
                    httponly=True, secure=True, samesite="lax", path="/")  # lax: survives the return from Google
    _set_device_pass(resp)
    return resp


def _set_device_pass(response: Response):
    """Only called after a full login or for a valid session, which already passed Google."""
    response.set_cookie(auth.DEVICE_COOKIE, auth.device_pass(), max_age=auth.device_pass_seconds_left(),
                        httponly=True, secure=True, samesite="lax", path="/")


@app.post("/api/logout")
def logout(request: Request):
    auth.delete_session(request.cookies.get(auth.COOKIE_NAME))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE_NAME, path="/")
    resp.delete_cookie(auth.DEVICE_COOKIE, path="/")
    return resp


@app.post("/api/logout-all", dependencies=[Depends(require_session)])
def logout_all(request: Request):
    _announce(request, "all phones were logged out of Peek")
    auth.delete_all_sessions()
    push.remove_all_subscriptions()     # a device that got in must not keep receiving alerts
    events.add("logout_all", "All dashboard sessions were logged out",
               "Notifications were turned off on every device too. Turn them on again on each phone.",
               notify=False)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE_NAME, path="/")
    resp.delete_cookie(auth.DEVICE_COOKIE, path="/")
    return resp


# ---------------------------------------------------------------- dashboard data

@app.get("/api/overview", dependencies=[Depends(require_session)])
def overview(request: Request, response: Response):
    if request.cookies.get(auth.DEVICE_COOKIE) != auth.device_pass():
        _set_device_pass(response)
    now = time.time()
    boot = psutil.boot_time()
    idle = platform.idle_seconds()
    vm = psutil.virtual_memory()
    try:
        du = psutil.disk_usage(monitor.SYSTEM_DRIVE)
        disk_total, disk_free = du.total, du.free
    except Exception:
        disk_total = disk_free = None
    return {
        "hostname": socket.gethostname(),
        "os": platform.NAME,
        "features": platform.FEATURES,
        "pin": auth.pin_is_set(),
        "totp": auth.totp_enabled(),
        "tunnel": tunnel.status(),
        "intruder": intruder.status(),
        "exam": examguard.exam_app(),
        "version": __version__,
        "now": int(now),
        "boot": int(boot),
        "uptime": int(now - boot),
        "idle": None if idle is None else int(idle),
        "active": idle is not None and idle < 60,
        "locked": platform.is_locked(),
        "live": monitor.live,
        "ram_total": vm.total,
        "ram_used": vm.total - vm.available,
        "disk_total": disk_total,
        "disk_free": disk_free,
        "disk_drive": monitor.SYSTEM_DRIVE,
        "top_apps": monitor.top_apps_cached(),
        "watched_open": monitor.watched_open_now(),
        "watched": config.get("watched_apps"),
    }


@app.get("/api/metrics", dependencies=[Depends(require_session)])
def metrics(hours: float = 24):
    if not math.isfinite(hours):
        hours = 24
    hours = min(max(hours, 1), 24 * 30)
    since = int(time.time() - hours * 3600)
    bucket = max(60, int(hours * 3600 / 300))
    rows = db.query(
        "SELECT (ts / ?) * ? AS t, AVG(cpu) AS cpu, AVG(ram) AS ram, AVG(net_up) AS up, "
        "AVG(net_down) AS down, AVG(battery) AS battery FROM metrics WHERE ts >= ? "
        "GROUP BY t ORDER BY t", (bucket, bucket, since))
    return {"bucket": bucket, "rows": rows}


@app.get("/api/events", dependencies=[Depends(require_session)])
def list_events(limit: int = 50, before: int | None = None):
    return {"events": events.recent(min(max(limit, 1), 200), before)}


# ---------------------------------------------------------------- actions

def notice_gate():
    """US30: refuse the action (fail closed) if the PC can't show that it is happening."""
    try:
        actionnotice.ensure_ready()
    except actionnotice.NoticeUnavailable as exc:
        raise HTTPException(503, str(exc))


def _announce(request: Request, action: str):
    return actionnotice.announce(action, _device(request.headers.get("User-Agent", "")))


async def require_pin(request: Request):
    """Risky actions need the PIN (if one is set). Wrong PINs count toward the login lockout.
    Also refused outright while an exam app is running (exam guard)."""
    if examguard.active():
        raise HTTPException(423, f"Exam mode: {examguard.exam_app()} is running, so screenshots, "
                                 "camera and lock are off until it closes.")
    if not auth.pin_is_set():
        return
    try:
        pin = (await _json_obj(request)).get("pin")
    except Exception:
        pin = None
    if auth.lockout_remaining():
        raise HTTPException(429, "Too many wrong tries. Wait and try again.")
    if not auth.check_pin(pin):
        count, lock_s = auth.record_failure()
        body = f"Attempt {count} of {auth.MAX_FAILURES}, from {who(request)}."
        if lock_s:
            auth.delete_session(request.cookies.get(auth.COOKIE_NAME))
            body += " That device was logged out."
        events.add("pin_failed", "Wrong PIN for a dashboard action", body)
        raise HTTPException(403, "Wrong PIN.")


@app.post("/api/screenshot", dependencies=[Depends(require_session), Depends(require_pin), Depends(notice_gate)])
def screenshot(request: Request):
    if not platform.FEATURES["screenshot"]:
        raise HTTPException(501, f"Screenshots aren't available on {platform.NAME}")
    if platform.is_locked():
        # Windows never lets apps capture the lock/sign-in screen (it protects passwords).
        # What matters then is who is at the PC, so send a camera photo instead.
        note = "the PC is locked, and Windows doesn't let any app capture the lock screen"
        photos = intruder.take_photos(count=1) if intruder.status()["supported"] else []
        if not photos:
            raise HTTPException(409, f"Can't take a screenshot: {note}. A camera photo also failed: "
                                     f"{intruder.status().get('camera')}.")
        events.add("screenshot", "Screenshot asked while locked - sent a camera photo", notify=False)
        _announce(request, "camera photo taken (screen was locked)")
        resp = _image_response(photos[0], "image/jpeg")
        resp.headers["X-PCG-Fallback"] = note + " - here is a camera photo instead"
        return resp
    try:
        image, media_type = _fast_screenshot()
    except Exception:
        try:
            image, media_type = _compact_screenshot(platform.screenshot_png())
        except Exception as exc:
            log.warning("Screenshot failed: %s", exc)
            raise HTTPException(500, "Screenshot failed. On macOS allow Screen Recording for Python.")
    _announce(request, "screenshot taken")
    events.add("screenshot", "Screenshot taken from the dashboard",
               "Sent end-to-end encrypted." if shotcrypt.enabled() else "", notify=False)
    return _image_response(image, media_type)


def _fast_screenshot(max_width=2560, quality=82):
    """Capture straight to JPEG, skipping the slow PNG step."""
    import cv2
    import mss
    import numpy as np
    with getattr(mss, "MSS", mss.mss)() as sct:
        frame = np.asarray(sct.grab(sct.monitors[0]))[:, :, :3]
    h, w = frame.shape[:2]
    if w > max_width:
        frame = cv2.resize(frame, (max_width, int(h * max_width / w)), interpolation=cv2.INTER_AREA)
    ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise RuntimeError("JPEG encoding failed")
    return jpg.tobytes(), "image/jpeg"


def _compact_screenshot(png: bytes, max_width=2560, quality=82):
    """Much smaller over the internet, still sharp on a phone. Falls back to the original PNG."""
    try:
        import cv2
        import numpy as np
        img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
        h, w = img.shape[:2]
        if w > max_width:
            img = cv2.resize(img, (max_width, int(h * max_width / w)), interpolation=cv2.INTER_AREA)
        ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if ok and len(jpg) < len(png):
            return jpg.tobytes(), "image/jpeg"
    except Exception as exc:
        log.info("Screenshot compression skipped: %s", exc)
    return png, "image/png"


def _image_response(data: bytes, media_type: str):
    """Send an image, end-to-end encrypted when a screenshot key is set (phone decrypts it)."""
    if shotcrypt.enabled():
        return Response(shotcrypt.encrypt(data), media_type="application/octet-stream",
                        headers={"Cache-Control": "no-store", "X-PCG-Encrypted": "aes-256-gcm",
                                 "X-PCG-Key-Id": shotcrypt.key_id(), "X-PCG-Type": media_type})
    return Response(data, media_type=media_type, headers={"Cache-Control": "no-store"})


@app.post("/api/camera", dependencies=[Depends(require_session), Depends(require_pin), Depends(notice_gate)])
def camera_photo(request: Request):
    """Take one webcam photo right now (the camera light turns on)."""
    if not intruder.status()["supported"]:
        raise HTTPException(501, f"Camera photos aren't available on {platform.NAME} yet")
    photos = intruder.take_photos(count=1)
    if photos:
        _announce(request, "camera photo taken")
        events.add("camera", "Camera photo taken from the dashboard", notify=False)
        return _image_response(photos[0], "image/jpeg")
    # Camera busy (another app has it) or covered: send a screenshot so you still see what's going on.
    reason = str(intruder.status().get("camera"))
    events.add("camera", "Camera photo failed - sent a screenshot instead", reason, notify=False)
    try:
        png = platform.screenshot_png()
    except Exception:
        raise HTTPException(503, "Couldn't take a photo: " + reason)
    _announce(request, "screenshot taken (camera was busy)")
    resp = _image_response(*_compact_screenshot(png))
    resp.headers["X-PCG-Fallback"] = reason[:200]
    return resp


@app.get("/api/intruders", dependencies=[Depends(require_session)])
def intruder_list():
    return {"status": intruder.status(), "photos": intruder.list_photos()}


@app.post("/api/intruders/{pid}", dependencies=[Depends(require_session), Depends(require_pin)])
def intruder_photo(pid: str):
    jpg = intruder.load_photo(pid)
    if jpg is None:
        raise HTTPException(404, "Photo not found")
    return _image_response(jpg, "image/png" if jpg[1:4] == b"PNG" else "image/jpeg")


@app.delete("/api/intruders/{pid}", dependencies=[Depends(require_session), Depends(require_pin)])
def intruder_delete(pid: str):
    if not intruder.delete_photo(pid):
        raise HTTPException(404, "Photo not found")
    return {"ok": True}


@app.delete("/api/intruders", dependencies=[Depends(require_session), Depends(require_pin)])
def intruder_delete_all():
    count = intruder.delete_all_photos()
    return {"ok": True, "deleted": count}


@app.get("/api/shot-key-id", dependencies=[Depends(require_session)])
def shot_key_id():
    """Lets a phone check it typed the right screenshot key (only a hash-derived ID, not the key)."""
    return {"enabled": shotcrypt.enabled(), "key_id": shotcrypt.key_id()}


@app.post("/api/lock", dependencies=[Depends(require_session), Depends(require_pin), Depends(notice_gate)])
def lock(request: Request):
    if not platform.FEATURES["lock"]:
        raise HTTPException(501, f"Locking isn't available on {platform.NAME}")
    _announce(request, "screen locked")
    ok = platform.lock_screen()
    events.add("lock", "Screen locked from the dashboard" if ok else "Locking the screen failed", notify=False)
    if not ok:
        raise HTTPException(500, "Locking the screen failed")
    return {"ok": True}


async def require_code(request: Request, what: str):
    """Big actions need a FRESH authenticator code, not just a logged-in session."""
    if not auth.totp_enabled():
        raise HTTPException(400, "Turn on 2FA first (setup-2fa on the PC).")
    if auth.lockout_remaining():
        raise HTTPException(429, "Too many wrong tries. Wait and try again.")
    try:
        code = (await _json_obj(request)).get("code")
    except Exception:
        code = None
    if not auth.check_totp(code):
        count, lock_s = auth.record_failure()
        events.add("code_failed", f"Wrong authenticator code to {what}",
                   f"Attempt {count} of {auth.MAX_FAILURES}, from {who(request)}.")
        raise HTTPException(403, "Wrong authenticator code.")
    auth.record_success()


POWER_DELAY = 30   # seconds of on-screen warning before the PC shuts down / restarts


@app.post("/api/power", dependencies=[Depends(require_session), Depends(require_pin)])
async def power(request: Request):
    """Shut down or restart the PC (PIN + authenticator code), or cancel a pending one."""
    data = await _json_obj(request)
    action = data.get("action")
    if action not in ("shutdown", "restart", "cancel"):
        raise HTTPException(400, "Unknown action")
    if action == "cancel":
        ok = platform.power("cancel")
        if ok:
            _announce(request, "shutdown/restart cancelled")
        events.add("power", "Shutdown/restart cancelled from the dashboard" if ok
                   else "Nothing to cancel", notify=False)
        return {"ok": ok}
    await require_code(request, action + " the PC")
    word = "shut down" if action == "shutdown" else "restart"
    notice_gate()
    if not platform.power(action, POWER_DELAY):
        raise HTTPException(500, f"Windows refused to {word}.")
    _announce(request, f"this PC will {word} in {POWER_DELAY} seconds")
    events.add("power", f"PC will {word} in {POWER_DELAY} seconds",
               f"Started from the dashboard by {who(request)}. Tap Cancel in Peek to stop it."
               + (" After the restart, remote access comes back once someone signs in to Windows."
                  if action == "restart" else ""))
    return {"ok": True, "delay": POWER_DELAY}


@app.post("/api/turn-off", dependencies=[Depends(require_session)])
async def turn_off(request: Request):
    """Stop Peek and ngrok completely, and keep them off after restarts, until resume-peek
    is run ON THE PC. Needs a fresh authenticator code (not just the login session)."""
    await require_code(request, "turn off Peek")
    shown = _announce(request, "Peek turned off")
    events.add("power", "Peek was turned off from the dashboard",
               f"By {who(request)}. It stays off, even after a restart, until you run "
               "resume-peek (.bat on Windows, .sh on Mac) on the PC.")
    threading.Thread(target=_turn_off_soon, args=(shown,), daemon=True).start()
    return {"ok": True}


def _turn_off_soon(shown=None):
    time.sleep(1)
    if shown is not None:
        shown.join(timeout=15)                # make sure the PC shows the notice before Peek exits
    push.wait_until_sent(timeout=15)          # let the "turned off" alert reach the phone first
    tunnel.pause()
    try:
        platform.disable_autostart()
    except Exception as exc:
        log.warning("Couldn't disable autostart: %s", exc)
    log.info("Turned off from the dashboard - exiting")
    logging.shutdown()
    os._exit(0)


# ---------------------------------------------------------------- tamper-evident log (US31)

@app.get("/api/log/checkpoints", dependencies=[Depends(require_session)])
def log_checkpoints(after: int = 0):
    """Signed checkpoints for the phone to keep. The phone pins public_key the first time."""
    return {"public_key": tamperlog.public_key_b64(), "fingerprint": tamperlog.fingerprint(),
            "retention_days": config.get("events_retention_days"),
            "checkpoints": tamperlog.checkpoints(after=max(0, after))}


@app.get("/api/log/verify", dependencies=[Depends(require_session)])
def log_verify(ids: str = ""):
    """Check every seal on the PC and return the seal at each event id the phone has a checkpoint for."""
    wanted = [i for i in ids.split(",") if i.strip().isdigit()][:2000]
    return tamperlog.verify(wanted)


@app.post("/api/evidence", dependencies=[Depends(require_session)])
async def evidence_export(request: Request):
    """Signed evidence ZIP (US31). Needs the password AND a fresh authenticator code.
    The photo passphrase is returned once in a header and never stored."""
    from starlette.concurrency import run_in_threadpool
    if auth.lockout_remaining():
        raise HTTPException(429, "Too many wrong tries. Wait and try again.")
    try:
        password = str((await _json_obj(request)).get("password", ""))
    except Exception:
        password = ""
    if not (password and auth.check_password(password)):
        count, lock_s = auth.record_failure()
        body = f"Attempt {count} of {auth.MAX_FAILURES}, from {who(request)}."
        if lock_s:
            auth.delete_session(request.cookies.get(auth.COOKIE_NAME))
            body += " That device was logged out."
        events.add("code_failed", "Wrong password to export evidence", body)
        raise HTTPException(403, "Wrong password.")
    await require_code(request, "export evidence")
    notice_gate()
    device = _device(request.headers.get("User-Agent", ""))
    data, phrase, summary = await run_in_threadpool(evidence.build, device)
    _announce(request, "evidence file exported")
    name = f"peek-evidence-{time.strftime('%Y%m%d-%H%M')}.zip"
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store",
        "X-Peek-Passphrase": phrase, "X-Peek-Fingerprint": summary["fingerprint"],
        "X-Peek-Summary": f"{summary['events']} events, {summary['photos']} photo(s), "
                          f"log check {'OK' if summary['log_ok'] else 'FAILED'}"})


# ---------------------------------------------------------------- settings

@app.get("/api/settings", dependencies=[Depends(require_session)])
def get_settings():
    return {"watched_apps": config.get("watched_apps")}


@app.post("/api/settings", dependencies=[Depends(require_session), Depends(notice_gate)])
async def save_settings(request: Request):
    data = await _json_obj(request)
    apps = data.get("watched_apps")
    if not isinstance(apps, list):
        raise HTTPException(400, "watched_apps must be a list")
    clean = []
    for a in apps:
        a = str(a).strip()
        if a.lower().endswith(".exe"):
            a = a[:-4]
        if a and re.fullmatch(r"[\w .\-()]{1,60}", a) and a.lower() not in [c.lower() for c in clean]:
            clean.append(a)
    config.update(watched_apps=clean[:50])
    _announce(request, "watched apps changed")
    events.add("settings", "Watched apps changed", ", ".join(clean) or "(none)", notify=False)
    return {"watched_apps": clean}


@app.get("/api/processes", dependencies=[Depends(require_session)])
def processes(q: str = ""):
    return {"processes": monitor.find_processes(q)}


# ---------------------------------------------------------------- push

@app.get("/api/push/key", dependencies=[Depends(require_session)])
def push_key():
    return {"key": push.public_key()}


@app.post("/api/push/subscribe", dependencies=[Depends(require_session)])
async def push_subscribe(request: Request):
    sub = await _json_obj(request)
    try:
        push.add_subscription(sub, request.headers.get("User-Agent", ""))
    except ValueError:
        raise HTTPException(400, "Bad subscription")
    events.add("push_on", "Notifications turned on for a new device",
               f"From {who(request)}. If this wasn't you, tap Log out all in Settings.")
    push.queue_push("Notifications are on", "This device will get Peek alerts.", tag="test")
    return {"ok": True}


@app.post("/api/push/unsubscribe", dependencies=[Depends(require_session)])
async def push_unsubscribe(request: Request):
    data = await _json_obj(request)
    push.remove_subscription(str(data.get("endpoint", "")))
    return {"ok": True}


@app.post("/api/push/status", dependencies=[Depends(require_session)])
async def push_status(request: Request):
    data = await _json_obj(request)
    count = db.query_one("SELECT COUNT(*) AS n FROM push_subs")["n"]
    return {"subscribed": push.has_subscription(str(data.get("endpoint", ""))), "devices": count}


@app.post("/api/push/test", dependencies=[Depends(require_session)])
def push_test():
    push.queue_push("Test notification", "Peek can reach this device.", tag="test")
    return {"ok": True}
