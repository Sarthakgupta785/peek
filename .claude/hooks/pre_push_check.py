"""Check before every `git push` of Peek: no secrets in what is being pushed, and all tests pass.

Two ways to run it:
- As a Claude Code hook (PreToolUse on Bash/PowerShell). It reads the hook JSON on stdin, does
  nothing unless the command is a `git push`, and blocks the push with exit code 2 if a check fails.
- By hand, before you push without Claude:  python .claude/hooks/pre_push_check.py
  (exit code 0 = safe to push, 1 = something failed).

What it checks:
1. No private file is in the commits being pushed (config.json, data/, *.pem, guardian.log).
2. No line added by those commits looks like a secret: private keys, ngrok tokens, Google client
   secrets, GitHub tokens, a real ngrok address or a real Gmail address.
3. The automated tests pass (python -m pytest tests).
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PUSH_RE = re.compile(r"(^|[\s;&|(])git(\s+-C\s+\S+)?\s+push\b")

PRIVATE_FILES = [
    re.compile(r"(^|/)config\.json$"),
    re.compile(r"^data/"),
    re.compile(r"\.pem$"),
    re.compile(r"(^|/)guardian\.log"),
]

SECRET_PATTERNS = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Google client secret", re.compile(r"GOCSPX-[A-Za-z0-9_-]{10,}")),
    ("GitHub token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})")),
    ("ngrok token", re.compile(r"\b[0-9A-Za-z]{20,}_[0-9A-Za-z]{15,}\b")),
    ("real ngrok address", re.compile(r"\b[a-z0-9]+(-[a-z0-9]+)+\.ngrok-free\.(dev|app)\b")),
    ("Gmail address", re.compile(r"\b[A-Za-z0-9._%+-]+@gmail\.com\b")),
]
# Placeholder values the docs are allowed to show.
ALLOWED = re.compile(r"(you|your[._-]?name|name|someone|example|user)@gmail\.com|your-[a-z-]+\.ngrok-free", re.I)


def git(*args: str) -> str:
    r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return r.stdout


def push_range() -> str:
    for base in ("@{u}", "origin/main"):
        try:
            git("rev-parse", "--verify", "--quiet", base)
            return f"{base}..HEAD"
        except RuntimeError:
            continue
    return ""  # nothing pushed yet: scan every commit


def check_secrets() -> list[str]:
    problems = []
    rng = push_range()
    if rng:
        names = git("diff", "--name-only", rng).split()
        diff = git("diff", "-U0", rng)
    else:
        names = git("ls-files").split()
        diff = git("log", "-p", "-U0", "--format=", "HEAD")
    for name in names:
        if any(p.search(name) for p in PRIVATE_FILES):
            problems.append(f"private file in the push: {name}")
    current = "?"
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else line[4:]
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        text = line[1:]
        for label, pat in SECRET_PATTERNS:
            for m in pat.finditer(text):
                if ALLOWED.search(m.group(0)):
                    continue
                problems.append(f"possible {label} in {current}: {text.strip()[:120]}")
    return problems


def run_tests() -> list[str]:
    if not (ROOT / "tests").is_dir():
        return []
    r = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode == 0:
        return []
    if "No module named pytest" in (r.stderr + r.stdout):
        return ["pytest is not installed. Run: .venv\\Scripts\\python -m pip install -r requirements-dev.txt "
                "(Mac/Linux: .venv/bin/python -m pip install -r requirements-dev.txt)"]
    tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-15:])
    return [f"tests failed:\n{tail}"]


def main() -> int:
    from_hook = not sys.stdin.isatty()
    if from_hook:
        try:
            data = json.load(sys.stdin)
        except Exception:
            return 0
        cmd = (data.get("tool_input") or {}).get("command") or ""
        if not PUSH_RE.search(cmd):
            return 0
    try:
        problems = check_secrets()
    except RuntimeError as e:
        problems = [f"could not read git history: {e}"]
    if not problems:
        problems = run_tests()
    if problems:
        print("Push blocked by Peek's pre-push check:\n- " + "\n- ".join(problems)
              + "\nFix these (or remove the secret from the commit) and push again.", file=sys.stderr)
        return 2 if from_hook else 1
    if not from_hook:
        print("Pre-push check passed: no secrets found and all tests pass.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
