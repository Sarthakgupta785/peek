"""US31 part 2: signed evidence export.

Builds a ZIP that the owner can hand to the police, a lawyer or a college panel:

  README.txt          what this is and how to check it
  manifest.json       SHA-256 of every other file, plus the PC's Ed25519 public key
  manifest.sig        Ed25519 signature of manifest.json (same key as the log checkpoints)
  events.json         every kept event, with its tamper-evident seal
  checkpoints.json    the signed checkpoints of the log
  log-check.json      result of the full seal check, done on the PC at export time
  photos/             intruder photos, re-encrypted with a one-time passphrase
  verify_evidence.py  standalone checker (plain Python 3, nothing to install)

The intruder photos are encrypted with AES-256-GCM under a key derived (scrypt) from a random
passphrase. The passphrase is returned once, to the owner's screen, and never stored, so the ZIP
can be shared or stored without exposing the photos.
"""

import base64
import hashlib
import io
import json
import os
import secrets
import socket
import time
import zipfile
from pathlib import Path

from . import __version__, events, intruder, tamperlog

FORMAT = "peek-evidence-v1"
PHOTO_AAD = b"peek-evidence-photo-v1|"
SCRYPT = {"n": 2 ** 15, "r": 8, "p": 1}
_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"        # no 0/O, 1/I/L: easy to read out and type
VERIFIER = Path(__file__).with_name("verify_evidence.py")


def new_passphrase(groups=6):
    """About 119 bits of randomness, shown as e.g. 7KQ2-MZ4H-..."""
    return "-".join("".join(secrets.choice(_ALPHABET) for _ in range(4)) for _ in range(groups))


def photo_key(passphrase, salt):
    clean = passphrase.upper().replace("-", "").replace(" ", "").encode()
    return hashlib.scrypt(clean, salt=salt, dklen=32, maxmem=64 * 1024 * 1024, **SCRYPT)


def encrypt_photo(jpg, pid, passphrase):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt, nonce = os.urandom(16), os.urandom(12)
    ct = AESGCM(photo_key(passphrase, salt)).encrypt(nonce, jpg, PHOTO_AAD + pid.encode())
    return b"PEEKEV1" + salt + nonce + ct


def _iso(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(ts))


README = """PEEK EVIDENCE EXPORT
====================

Exported from the PC "{host}" by its owner on {created}.
Peek version {version}. Format {fmt}.

WHAT IS INSIDE
  events.json        {n_events} events recorded by Peek on that PC, oldest first.
  photos/            {n_photos} intruder photo(s), encrypted. The passphrase was shown
                     once to the owner when this file was made. It is not in this ZIP.
  checkpoints.json   signed checkpoints of the event log.
  log-check.json     the full tamper check, run on the PC when this file was made.
  manifest.json/.sig a SHA-256 hash of every file, signed with the PC's Ed25519 key.

HOW TO CHECK IT (no internet, nothing to install, any computer with Python 3)
  python verify_evidence.py  peek-evidence.zip
  python verify_evidence.py  peek-evidence.zip --decrypt  (asks for the passphrase;
                                                          needs: pip install cryptography)

  It checks the signature, every file hash and every checkpoint, and prints the PC's key
  fingerprint. Compare that fingerprint with the one in the Peek app on the owner's phone
  (Settings > Tamper-evident log): if they match, this file came from that PC.
  For extra certainty, use a copy of verify_evidence.py from the Peek source code instead
  of the one inside this ZIP.

PC key fingerprint: {fp}
"""


def build(device="", passphrase=None):
    """Returns (zip_bytes, passphrase, summary). The passphrase is NOT stored anywhere."""
    passphrase = passphrase or new_passphrase()
    created = int(time.time())
    check = tamperlog.verify()
    anchor_id = check["oldest_kept"]
    from . import db
    rows = db.query("SELECT id, ts, kind, title, body, mac FROM events WHERE id > ? ORDER BY id", (anchor_id,))
    ev = [{"id": r["id"], "ts": r["ts"], "time": _iso(r["ts"]), "kind": r["kind"], "title": r["title"],
           "body": r["body"], "seal": r["mac"]} for r in rows]
    cps = tamperlog.checkpoints(limit=100000)

    files = {}
    files["events.json"] = json.dumps(ev, ensure_ascii=False, indent=1).encode()
    files["checkpoints.json"] = json.dumps(cps, indent=1).encode()
    files["log-check.json"] = json.dumps({k: check[k] for k in ("ok", "checked", "first_id", "last_id",
                                                                "oldest_kept", "problems")}, indent=1).encode()
    photos = intruder.list_photos(limit=10000)
    n_photos = 0
    for p in photos:
        jpg = intruder.load_photo(p["id"])
        if not jpg:
            continue
        files[f"photos/{p['id']}.jpg.enc"] = encrypt_photo(jpg, p["id"], passphrase)
        files[f"photos/{p['id']}.json"] = json.dumps({"id": p["id"], "time": _iso(p["ts"]), "ts": p["ts"],
                                                      "sha256_of_photo": hashlib.sha256(jpg).hexdigest(),
                                                      "note": p["who"]}, ensure_ascii=False, indent=1).encode()
        n_photos += 1
    host = socket.gethostname()
    fp = tamperlog.fingerprint()
    files["README.txt"] = README.format(host=host, created=_iso(created), version=__version__, fmt=FORMAT,
                                        n_events=len(ev), n_photos=n_photos, fp=fp).encode()
    files["verify_evidence.py"] = VERIFIER.read_bytes()

    manifest = {"format": FORMAT, "created": created, "created_time": _iso(created), "host": host,
                "peek_version": __version__, "exported_from": device,
                "public_key": tamperlog.public_key_b64(), "fingerprint": fp,
                "photo_encryption": {"cipher": "AES-256-GCM", "kdf": "scrypt", **SCRYPT,
                                     "aad": PHOTO_AAD.decode() + "<photo id>",
                                     "layout": "PEEKEV1 | salt(16) | nonce(12) | ciphertext+tag"},
                "files": {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}}
    manifest_bytes = json.dumps(manifest, indent=1, sort_keys=True).encode()
    files["manifest.json"] = manifest_bytes
    files["manifest.sig"] = base64.b64encode(tamperlog.sign(manifest_bytes)) + b"\n"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    summary = {"events": len(ev), "photos": n_photos, "log_ok": check["ok"], "fingerprint": fp,
               "sha256": hashlib.sha256(buf.getvalue()).hexdigest()}
    events.add("evidence", "Evidence file exported",
               f"{len(ev)} events, {n_photos} photo(s), log check {'OK' if check['ok'] else 'FAILED'}. "
               f"Downloaded on {device or 'a dashboard device'}.", notify=True)
    return buf.getvalue(), passphrase, summary
