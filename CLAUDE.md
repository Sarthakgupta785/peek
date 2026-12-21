# Peek

Self-hosted dashboard + phone push alerts for a Windows/macOS/Linux computer, reached via ngrok with Google sign-in. Beta testers: see TESTING.md.

- **Installing, updating, checking or uninstalling for a user:** follow
  [skills/install-peek/SKILL.md](skills/install-peek/SKILL.md) exactly. Never ask for or
  type the dashboard password - the user runs `set-password.bat` / `./set-password.sh` themselves.

## Commands

- Tests (52, about 10 s, safe - temp data folder, never restarts/locks/photographs the PC):
  `.venv\Scripts\python -m pytest tests -q -p no:cacheprovider` (first time: `pip install -r requirements-dev.txt`)
- JS syntax check after editing `static/*.js`: `node -e "new Function(require('fs').readFileSync('static/app.js','utf8'))"`
- Run in a console for development: `python guardian.py` (logs to the console and `guardian.log`).
- Live install runs as the Windows task "Peek" (`pythonw guardian.py`, 127.0.0.1:8765 + ngrok).
  Restart: `schtasks /end /tn Peek` then `schtasks /run /tn Peek`.
- Windows scripts must be called as `.\name.bat` (Claude Code sets NoDefaultCurrentDirectoryInExePath).

## Layout

- Entry point: `guardian.py` (also CLI: `--verify-log`, `--remote-actions`, `--set-pin`, ...).
- `pcguardian/`: `web.py` FastAPI + all API routes, `monitor.py` background loops, `events.py` timeline,
  `auth.py` scrypt + sessions + TOTP, `push.py` Web Push, `secretbox.py` DPAPI/Keychain,
  `shotcrypt.py` E2E screenshots, `intruder.py` wrong-password photos, `examguard.py`,
  `actionnotice.py` (US30), `tamperlog.py` + `evidence.py` + `verify_evidence.py` (US31),
  `platforms/` per-OS code with one shared interface.
- Frontend: `static/` - plain HTML/CSS/JS PWA, no build step. CSP forbids inline scripts/styles
  (`_page()` inlines them with a nonce). After changing static files bump `app.js?v=` in
  `index.html` and `SHELL_CACHE` in `sw.js`, or phones keep the old version.

## Rules that must never be broken

<important>
- Never change the crypto labels "PC Guardian" (secretbox.py, shotcrypt.py, the HKDF salt in
  app.js) or the log/evidence formats (`peek-log-checkpoint-v1`, `peek-evidence-v1`): existing
  keys, photos, checkpoints on phones and exported files would stop verifying.
- Never commit `config.json`, `data/`, `*.pem`, `guardian.log`, the ngrok URL, or any key/token.
  Scan the diff for secrets before every push.
- Remote-action notices (US30) have no off switch: no setting, API or phone option may disable
  them, and capture/control actions must fail closed if the notice can't be shown.
- Exam Guard: never show anything on screen, touch the camera, or start ngrok while an exam app runs.
- Every event goes through `events.add()` (it seals the event into the tamper-evident chain).
  Never write to the `events` table directly; clean-up goes through `tamperlog.prune()`.
- Text from the phone (User-Agent, inputs) is untrusted: never interpolate it into PowerShell,
  shell commands or XML - pass it via environment variables / arguments and escape it.
- Tests must never send a correct PIN/code to lock, camera, power or turn-off.
- Commits are authored `Sarthakgupta785 <Sarthakgupta785@users.noreply.github.com>`, no co-author lines.
</important>
