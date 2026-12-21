#!/usr/bin/env bash
# Runs a hook script with Peek's own Python if it exists, else the system Python.
# Usage: run.sh <script.py>   (hook JSON arrives on stdin and is passed through)
here="$(cd "$(dirname "$0")" && pwd)"
root="$(cd "$here/../.." && pwd)"
for py in "$root/.venv/Scripts/python.exe" "$root/.venv/bin/python" python3 python; do
  if command -v "$py" >/dev/null 2>&1 || [ -x "$py" ]; then
    exec "$py" "$here/$1"
  fi
done
echo "Peek hook: no Python found, skipped $1" >&2
exit 0
