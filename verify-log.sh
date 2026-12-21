#!/usr/bin/env bash
# Checks that no Peek event was changed, deleted, inserted or reordered (tamper-evident log).
cd "$(dirname "$0")" && exec .venv/bin/python guardian.py --verify-log
