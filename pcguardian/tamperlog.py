"""US31: tamper-evident event log.

Every event is sealed with  mac_i = HMAC-SHA256(key, mac_(i-1) || event_i),  so editing,
deleting, reordering or inserting an event breaks the chain from that point on. The 256-bit
key is random and stored with secretbox (DPAPI on Windows, Keychain on macOS).

Every hour, and right after every security alert, the newest seal (the "chain head") is
signed with an Ed25519 key. The phone pins the PC's public key the first time it sees it and
keeps every checkpoint it receives. Later, "Verify log" checks:
  1. on the PC: every seal, from the oldest kept event to the newest;
  2. on the phone: each saved checkpoint's signature (pinned key) and that the PC's log still
     holds exactly the same seal at that event.

Honest limit: someone with full control of the owner's Windows account can read the key and
stop new logging, or rewrite events after the newest checkpoint the phone has. They cannot
change anything before that checkpoint without "Verify log" on the phone noticing.
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import threading
import time

from . import db

log = logging.getLogger(__name__)

VERSION = b"peek tamper-evident log v1"
CP_PREFIX = "peek-log-checkpoint-v1"
ALERT_KINDS = ("intruder", "login_failed", "pin_failed", "code_failed", "notice_failed", "visitor")
CHECKPOINT_EVERY = 3600

_ready = False
_init_lock = threading.Lock()
_key = None
_signer = None


# ---------------------------------------------------------------- keys and schema

def _secret(name, make):
    from . import secretbox
    stored = db.kv_get(name)
    if stored:
        return secretbox.unprotect(stored)
    value = make()
    db.kv_set(name, secretbox.protect(value))
    return value


def _init():
    """Create keys and columns once, and seal any events written before this feature existed."""
    global _ready, _key, _signer
    if _ready:
        return
    with _init_lock:
        if _ready:
            return
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        conn = db.connect()
        with db._lock:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(events)")}
            if "mac" not in cols:
                conn.execute("ALTER TABLE events ADD COLUMN mac TEXT")
            conn.execute("""CREATE TABLE IF NOT EXISTS checkpoints (
                id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER NOT NULL,
                mac TEXT NOT NULL, ts INTEGER NOT NULL, reason TEXT NOT NULL DEFAULT '', sig TEXT NOT NULL)""")
            conn.commit()
        _key = _secret("log_key", lambda: secrets.token_bytes(32))
        _signer = Ed25519PrivateKey.from_private_bytes(_secret("log_sign_key", lambda: secrets.token_bytes(32)))
        _ready = True
        _seal_unsealed()


def _canon(row):
    return json.dumps([row["id"], row["ts"], row["kind"], row["title"], row["body"]],
                      ensure_ascii=False, separators=(",", ":")).encode()


def _mac(prev_hex, row):
    return hmac.new(_key, bytes.fromhex(prev_hex) + _canon(row), hashlib.sha256).hexdigest()


def _genesis():
    return hmac.new(_key, VERSION, hashlib.sha256).hexdigest()


def _anchor():
    """(id, mac) of the newest event removed by the retention clean-up, or the start of the log."""
    raw = db.kv_get("log_anchor")
    if raw:
        a = json.loads(raw)
        return a["id"], a["mac"]
    return 0, _genesis()


def _seal_unsealed():
    with db._lock:
        conn = db.connect()
        last = conn.execute("SELECT id, mac FROM events WHERE mac IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
        prev = last["mac"] if last else _anchor()[1]
        rows = conn.execute("SELECT id, ts, kind, title, body FROM events WHERE mac IS NULL "
                            "AND id > ? ORDER BY id", (last["id"] if last else 0,)).fetchall()
        for r in rows:
            prev = _mac(prev, r)
            conn.execute("UPDATE events SET mac = ? WHERE id = ?", (prev, r["id"]))
        conn.commit()
    if rows:
        log.info("Tamper-evident log: sealed %d earlier events", len(rows))


# ---------------------------------------------------------------- writing

def append(ts, kind, title, body, pushed):
    """Insert one event and seal it, atomically. Returns its id."""
    _init()
    with db._lock:
        conn = db.connect()
        last = conn.execute("SELECT mac FROM events WHERE mac IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
        prev = last["mac"] if last else _anchor()[1]
        cur = conn.execute("INSERT INTO events(ts, kind, title, body, pushed) VALUES(?,?,?,?,?)",
                           (ts, kind, title, body, pushed))
        row = {"id": cur.lastrowid, "ts": ts, "kind": kind, "title": title, "body": body}
        conn.execute("UPDATE events SET mac = ? WHERE id = ?", (_mac(prev, row), row["id"]))
        conn.commit()
        return row["id"]


def prune(before_ts):
    """Retention clean-up that keeps the chain verifiable: remember the seal of the last removed event."""
    _init()
    with db._lock:
        conn = db.connect()
        last = conn.execute("SELECT id, mac FROM events WHERE ts < ? AND mac IS NOT NULL ORDER BY id DESC LIMIT 1",
                            (before_ts,)).fetchone()
        if not last:
            return 0
        n = conn.execute("DELETE FROM events WHERE id <= ?", (last["id"],)).rowcount
        db.kv_set("log_anchor", json.dumps({"id": last["id"], "mac": last["mac"]}))
        conn.execute("DELETE FROM checkpoints WHERE event_id <= ?", (last["id"],))
        conn.commit()
    return n


# ---------------------------------------------------------------- checkpoints

def public_key_b64():
    _init()
    from cryptography.hazmat.primitives import serialization
    raw = _signer.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode()


def fingerprint():
    """Short, human-checkable form of the public key (same on PC and phone)."""
    digest = hashlib.sha256(base64.b64decode(public_key_b64())).hexdigest()[:16].upper()
    return " ".join(digest[i:i + 4] for i in range(0, 16, 4))


def message(cp):
    return f"{CP_PREFIX}|{cp['event_id']}|{cp['mac']}|{cp['ts']}".encode()


def checkpoint(reason="hourly"):
    """Sign the current chain head. Returns the checkpoint dict (or None if the log is empty)."""
    _init()
    head = db.query_one("SELECT id, mac FROM events WHERE mac IS NOT NULL ORDER BY id DESC LIMIT 1")
    if not head:
        return None
    last = db.query_one("SELECT event_id FROM checkpoints ORDER BY id DESC LIMIT 1")
    if last and last["event_id"] == head["id"] and reason == "hourly":
        return None                                    # nothing new since the last one
    cp = {"event_id": head["id"], "mac": head["mac"], "ts": int(time.time())}
    cp["sig"] = base64.b64encode(_signer.sign(message(cp))).decode()
    cp["id"] = db.execute("INSERT INTO checkpoints(event_id, mac, ts, reason, sig) VALUES(?,?,?,?,?)",
                          (cp["event_id"], cp["mac"], cp["ts"], reason, cp["sig"])).lastrowid
    return cp


def sign(data: bytes) -> bytes:
    """Ed25519 signature with the log key (used for evidence exports)."""
    _init()
    return _signer.sign(data)


def checkpoints(after=0, limit=500):
    _init()
    return db.query("SELECT id, event_id, mac, ts, sig FROM checkpoints WHERE id > ? ORDER BY id LIMIT ?",
                    (after, limit))


def verify_signature(cp, public_b64=None):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    key = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_b64 or public_key_b64()))
    try:
        key.verify(base64.b64decode(cp["sig"]), message(cp))
        return True
    except (InvalidSignature, ValueError):
        return False


def _hourly():
    while True:
        time.sleep(CHECKPOINT_EVERY)
        try:
            checkpoint("hourly")
        except Exception:
            log.exception("checkpoint failed")


def start():
    _init()
    checkpoint("start")
    threading.Thread(target=_hourly, name="log-checkpoints", daemon=True).start()


# ---------------------------------------------------------------- verifying

def verify(ids=()):
    """Check every seal on this PC. Also returns the seal at each event id in `ids`
    (the phone compares those with the checkpoints it saved)."""
    _init()
    anchor_id, prev = _anchor()
    rows = db.query("SELECT id, ts, kind, title, body, mac FROM events WHERE id > ? ORDER BY id", (anchor_id,))
    problems = []
    expected_id = None
    for r in rows:
        if expected_id is not None and r["id"] != expected_id:
            problems.append({"id": expected_id, "what": f"{r['id'] - expected_id} event(s) missing before #{r['id']}"})
        good = _mac(prev, r)
        if r["mac"] is None:
            problems.append({"id": r["id"], "what": "event has no seal (added outside Peek)"})
        elif not hmac.compare_digest(good, r["mac"]):
            problems.append({"id": r["id"], "what": "event was changed, inserted or moved"})
        prev = r["mac"] or good
        expected_id = r["id"] + 1
    first_id = rows[0]["id"] if rows else None
    if first_id is not None and first_id != anchor_id + 1:
        problems.append({"id": anchor_id + 1, "what": f"{first_id - anchor_id - 1} oldest event(s) missing"})

    # PC-side copies of the checkpoints: signature valid and seal still the same?
    seals = {r["id"]: r["mac"] for r in rows}
    bad_cp = 0
    for cp in db.query("SELECT id, event_id, mac, ts, sig FROM checkpoints WHERE event_id > ?", (anchor_id,)):
        if not verify_signature(cp) or seals.get(cp["event_id"]) != cp["mac"]:
            bad_cp += 1
    if bad_cp:
        problems.append({"id": None, "what": f"{bad_cp} saved checkpoint(s) no longer match the log"})

    wanted = {}
    for i in ids:
        try:
            i = int(i)
        except (TypeError, ValueError):
            continue
        wanted[str(i)] = seals.get(i) if i > anchor_id else "expired"
    return {"ok": not problems, "checked": len(rows), "first_id": first_id,
            "last_id": rows[-1]["id"] if rows else None, "oldest_kept": anchor_id,
            "problems": problems[:50], "seals": wanted, "fingerprint": fingerprint()}


def print_report():
    r = verify()
    print(f"\nPeek tamper-evident log  (key fingerprint {r['fingerprint']})")
    print(f"Checked {r['checked']} events, #{r['first_id']} to #{r['last_id']}.")
    if r["ok"]:
        print("\n  OK - no event was changed, deleted, inserted or reordered.\n")
    else:
        print(f"\n  WARNING - {len(r['problems'])} problem(s) found:")
        for p in r["problems"]:
            print(f"    {'#' + str(p['id']) if p['id'] else '  '}  {p['what']}")
        print()
    return 0 if r["ok"] else 1
