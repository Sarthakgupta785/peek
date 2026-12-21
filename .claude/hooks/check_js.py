"""Claude Code hook (PostToolUse on Edit/Write): syntax-check a JavaScript file in static/ right after it changes.

A syntax error in app.js or sw.js breaks the whole phone app, and nothing else would notice until a
phone loads it. Exit code 2 sends the error back to Claude so it fixes the file at once.
Needs Node.js; if Node is missing the check is skipped with a note.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    tool_input = data.get("tool_input") or {}
    path = tool_input.get("file_path") or (data.get("tool_response") or {}).get("filePath")
    if not path:
        return 0
    p = Path(path).resolve()
    try:
        rel = p.relative_to(ROOT / "static")
    except ValueError:
        return 0
    if p.suffix != ".js" or not p.exists():
        return 0
    node = shutil.which("node")
    if not node:
        print(f"Peek hook: Node.js not found, skipped the syntax check of static/{rel.as_posix()}", file=sys.stderr)
        return 0
    r = subprocess.run([node, "--check", str(p)], capture_output=True, text=True)
    if r.returncode != 0:
        msg = (r.stderr or r.stdout).strip()
        print(f"JavaScript syntax error in static/{rel.as_posix()}. Fix it before doing anything else:\n{msg}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
