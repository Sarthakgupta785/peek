"""Peek attack lab: a real Peek HTTP server on 127.0.0.1:8790 with throwaway secrets.

- Code is this Peek folder; data lives in a new temporary folder (never data/ or config.json).
- Lock, power, camera, screenshot and the on-screen notice are replaced by harmless fakes,
  so no attack can lock, restart or photograph the real PC even by mistake.
- The throwaway password/PIN/2FA secret are written to lab_secrets.json next to this file
  (for the attack scripts only).
"""
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
DATA = Path(tempfile.mkdtemp(prefix="peek-attack-lab-"))
os.environ["PCG_DATA_DIR"] = str(DATA)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # the Peek folder

from pcguardian import actionnotice, auth, config, db, push, web  # noqa: E402

assert config.DATA_DIR == DATA

FAKE_LOG = HERE / "fake_actions.log"


def fake(name, result=True):
    def f(*a, **k):
        with FAKE_LOG.open("a") as fh:
            fh.write(f"{name} {a}\n")
        return result
    return f


web.platform.lock_screen = fake("LOCK")
web.platform.power = fake("POWER")
web.platform.screenshot_png = lambda: (_ for _ in ()).throw(RuntimeError("lab: no screenshot"))
web._fast_screenshot = lambda *a, **k: (b"\xff\xd8fakejpeg", "image/jpeg")
web.intruder.take_photos = fake("CAMERA", [b"\xff\xd8fakejpeg"])
web.platform.disable_autostart = fake("AUTOSTART_OFF")
web.tunnel.pause = fake("TUNNEL_PAUSE")
web.os._exit = fake("EXIT")
actionnotice._check_backend = lambda: (True, "")
actionnotice._show_backend = fake("NOTICE")

db.connect()
secrets_out = {"password": secrets.token_urlsafe(16), "pin": f"{secrets.randbelow(10**6):06d}",
               "totp": auth.new_totp_secret(), "data": str(DATA)}
auth.set_password(secrets_out["password"])
auth.set_pin(secrets_out["pin"])
auth.enable_totp(secrets_out["totp"])
(HERE / "lab_secrets.json").write_text(json.dumps(secrets_out))
push.ensure_vapid_keys()
push.start_worker()

@web.app.post("/__lab/reset")
def _lab_reset():
    """Lab only: clear the lockout between attack scenarios."""
    auth._failures = auth._lockouts = 0
    auth._locked_until = 0
    return {"ok": True}


import uvicorn  # noqa: E402
uvicorn.run(web.app, host="127.0.0.1", port=8790, log_level="warning")
