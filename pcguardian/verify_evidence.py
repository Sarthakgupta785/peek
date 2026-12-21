#!/usr/bin/env python3
"""Check a Peek evidence export, offline. Plain Python 3.8+, nothing to install.

    python verify_evidence.py peek-evidence.zip
    python verify_evidence.py peek-evidence.zip --decrypt [--out folder]

Checks:
  1. manifest.sig is a valid Ed25519 signature of manifest.json by the key inside it;
  2. every file's SHA-256 matches the manifest, and no file was added or removed;
  3. every log checkpoint is signed by the same key, and the event at that checkpoint
     carries exactly the signed seal;
  4. event numbers have no gaps; and reports the tamper check the PC ran at export time.

Then compare the printed key fingerprint with the one in the owner's Peek app.
--decrypt also decrypts the intruder photos (asks for the passphrase; needs `cryptography`).

Exit code: 0 = everything checks out, 1 = a problem was found, 2 = could not read the file.
"""

import base64
import getpass
import hashlib
import json
import sys
import zipfile
from pathlib import Path

# ---------------------------------------------------------------- Ed25519 verify (RFC 8032, section 6)
# Pure Python, so this script runs anywhere. Only verification is needed; it uses no secrets.

_p = 2 ** 255 - 19
_q = 2 ** 252 + 27742317777372353535851937790883648493
_d = -121665 * pow(121666, _p - 2, _p) % _p
_I = pow(2, (_p - 1) // 4, _p)


def _add(P, Q):
    A = (P[1] - P[0]) * (Q[1] - Q[0]) % _p
    B = (P[1] + P[0]) * (Q[1] + Q[0]) % _p
    C = 2 * P[3] * Q[3] * _d % _p
    D = 2 * P[2] * Q[2] % _p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _p, G * H % _p, F * G % _p, E * H % _p)


def _mul(s, P):
    Q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            Q = _add(Q, P)
        P = _add(P, P)
        s >>= 1
    return Q


def _equal(P, Q):
    return (P[0] * Q[2] - Q[0] * P[2]) % _p == 0 and (P[1] * Q[2] - Q[1] * P[2]) % _p == 0


def _recover_x(y, sign):
    if y >= _p:
        return None
    x2 = (y * y - 1) * pow(_d * y * y + 1, _p - 2, _p)
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_p + 3) // 8, _p)
    if (x * x - x2) % _p:
        x = x * _I % _p
    if (x * x - x2) % _p:
        return None
    if (x & 1) != sign:
        x = _p - x
    return x


_gy = 4 * pow(5, _p - 2, _p) % _p
_gx = _recover_x(_gy, 0)
_G = (_gx, _gy, 1, _gx * _gy % _p)


def _decompress(s):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _p)


def ed25519_verify(public, message, signature):
    if len(public) != 32 or len(signature) != 64:
        return False
    A, R = _decompress(public), _decompress(signature[:32])
    if A is None or R is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _q:
        return False
    h = int.from_bytes(hashlib.sha512(signature[:32] + public + message).digest(), "little") % _q
    return _equal(_mul(s, _G), _add(R, _mul(h, A)))


# ---------------------------------------------------------------- checks

CP_PREFIX = "peek-log-checkpoint-v1"
PHOTO_AAD = b"peek-evidence-photo-v1|"


def check(zip_path, out=print):
    """Returns (ok, details). Never raises for a tampered file; raises only if it can't be read."""
    problems = []
    with zipfile.ZipFile(zip_path) as z:
        names = set(z.namelist())
        files = {n: z.read(n) for n in names}
    manifest_bytes = files.get("manifest.json")
    sig_text = files.get("manifest.sig")
    if manifest_bytes is None or sig_text is None:
        return False, {"problems": ["manifest.json or manifest.sig is missing"]}
    manifest = json.loads(manifest_bytes)
    public = base64.b64decode(manifest["public_key"])
    fp = hashlib.sha256(public).hexdigest()[:16].upper()
    fp = " ".join(fp[i:i + 4] for i in range(0, 16, 4))

    sig_ok = ed25519_verify(public, manifest_bytes, base64.b64decode(sig_text.strip()))
    if not sig_ok:
        problems.append("the manifest signature is NOT valid (manifest.json was changed or re-signed)")

    listed = manifest.get("files", {})
    for name, digest in listed.items():
        if name not in files:
            problems.append(f"{name}: missing")
        elif hashlib.sha256(files[name]).hexdigest() != digest:
            problems.append(f"{name}: content was changed")
    for name in sorted(names - set(listed) - {"manifest.json", "manifest.sig"}):
        if not name.endswith("/"):
            problems.append(f"{name}: extra file that is not in the manifest")

    events = json.loads(files.get("events.json", b"[]"))
    seals = {e["id"]: e.get("seal") for e in events}
    ids = [e["id"] for e in events]
    gaps = [(a, b) for a, b in zip(ids, ids[1:]) if b != a + 1]
    for a, b in gaps[:10]:
        problems.append(f"events.json: {b - a - 1} event(s) missing between #{a} and #{b}")

    cps = json.loads(files.get("checkpoints.json", b"[]"))
    cp_good = cp_outside = 0
    for cp in cps:
        msg = f"{CP_PREFIX}|{cp['event_id']}|{cp['mac']}|{cp['ts']}".encode()
        if not ed25519_verify(public, msg, base64.b64decode(cp["sig"])):
            problems.append(f"checkpoint {cp['id']}: bad signature")
        elif cp["event_id"] not in seals:
            cp_outside += 1
        elif seals[cp["event_id"]] != cp["mac"]:
            problems.append(f"checkpoint {cp['id']}: event #{cp['event_id']} does not carry the signed seal")
        else:
            cp_good += 1

    pc_check = json.loads(files.get("log-check.json", b"{}"))
    if not pc_check.get("ok", False):
        problems.append("the PC's own tamper check failed at export time (see log-check.json)")

    details = {"fingerprint": fp, "host": manifest.get("host"), "created": manifest.get("created_time"),
               "events": len(events), "first": ids[0] if ids else None, "last": ids[-1] if ids else None,
               "photos": sum(1 for n in names if n.endswith(".jpg.enc")), "checkpoints_ok": cp_good,
               "checkpoints_total": len(cps), "signature_ok": sig_ok, "problems": problems}
    return not problems, details


def decrypt_photos(zip_path, passphrase, out_dir):
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    except ImportError:
        raise SystemExit("Decrypting photos needs the 'cryptography' package:  pip install cryptography")
    with zipfile.ZipFile(zip_path) as z:
        manifest = json.loads(z.read("manifest.json"))
        enc = manifest["photo_encryption"]
        clean = passphrase.upper().replace("-", "").replace(" ", "").encode()
        out_dir.mkdir(parents=True, exist_ok=True)
        done = 0
        for name in sorted(z.namelist()):
            if not name.endswith(".jpg.enc"):
                continue
            blob = z.read(name)
            if blob[:7] != b"PEEKEV1":
                raise SystemExit(f"{name}: not a Peek encrypted photo")
            salt, nonce, ct = blob[7:23], blob[23:35], blob[35:]
            pid = Path(name).name[:-len(".jpg.enc")]
            key = hashlib.scrypt(clean, salt=salt, n=enc["n"], r=enc["r"], p=enc["p"], dklen=32,
                                 maxmem=64 * 1024 * 1024)
            try:
                jpg = AESGCM(key).decrypt(nonce, ct, PHOTO_AAD + pid.encode())
            except Exception:
                raise SystemExit("Wrong passphrase (or the photo was changed).")
            (out_dir / f"{pid}.jpg").write_bytes(jpg)
            done += 1
    return done


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Check a Peek evidence export offline.")
    ap.add_argument("zip")
    ap.add_argument("--decrypt", action="store_true", help="also decrypt the intruder photos")
    ap.add_argument("--out", default=None, help="folder for decrypted photos")
    a = ap.parse_args(argv)
    try:
        ok, d = check(a.zip)
    except (OSError, zipfile.BadZipFile, ValueError, KeyError) as exc:
        print(f"Could not read {a.zip}: {exc}")
        return 2
    print(f"\nPeek evidence from PC '{d.get('host')}', exported {d.get('created')}")
    print(f"PC key fingerprint: {d.get('fingerprint')}   <- compare with the owner's Peek app")
    if "events" in d:
        print(f"{d['events']} events (#{d['first']} to #{d['last']}), {d['photos']} encrypted photo(s), "
              f"{d['checkpoints_ok']} of {d['checkpoints_total']} checkpoints matched.")
    if ok:
        print("\nRESULT: OK - signature valid, every file intact, every checkpoint matches.\n")
    else:
        print(f"\nRESULT: NOT TRUSTWORTHY - {len(d['problems'])} problem(s):")
        for p in d["problems"][:30]:
            print("  - " + p)
        print()
    if a.decrypt and ok:
        out = Path(a.out or (Path(a.zip).stem + "-photos"))
        n = decrypt_photos(a.zip, getpass.getpass("Photo passphrase: "), out)
        print(f"Decrypted {n} photo(s) into {out}\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
