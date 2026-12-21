#!/usr/bin/env bash
# Lists every remote action of the last 30 days. Works on this computer without the Peek password.
cd "$(dirname "$0")" && exec .venv/bin/python guardian.py --remote-actions
