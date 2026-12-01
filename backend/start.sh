#!/usr/bin/env bash
# MatrixChatBridge backend launcher for Linux/macOS (no Docker).
# Runs in the foreground; type "stop" to exit.
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

if [[ ! -x .venv/bin/python ]]; then
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
    || { echo "[ERROR] Python 3.11+ is required." >&2; exit 1; }
  echo "[INFO] Creating virtual environment in .venv ..."
  python3 -m venv .venv
fi
if ! cmp -s requirements.txt .venv/requirements.installed; then
  echo "[INFO] Installing dependencies into .venv ..."
  .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt
  cp requirements.txt .venv/requirements.installed
fi
if [[ ! -f config.yml ]]; then
  cp config.example.yml config.yml
  chmod 600 config.yml
  echo "[INFO] Created config.yml; fill it in and start again."
  exit 1
fi
exec .venv/bin/python -m app --config "$PWD/config.yml" "$@"
