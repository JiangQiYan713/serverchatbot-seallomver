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
install_requirements() {
  if ! cmp -s requirements.txt .venv/requirements.installed; then
    echo "[INFO] Installing dependencies into .venv ..."
    .venv/bin/python -m pip install --disable-pip-version-check -q -r requirements.txt
    cp requirements.txt .venv/requirements.installed
  fi
}
install_requirements
mkdir -p module
# The first run creates DataAndConfig/config_console.yml and exits; fill it
# in and start again. An old config.yml keeps working until
# "migrate dataandconfig confirm" is typed in the console.
export MATRIX_BRIDGE_LAUNCHER=start.sh
# Exit code 75 means "update installed, restart me". The loop is parsed as a
# whole before it runs, so replacing start.sh inside it is safe.
while true; do
  set +e
  .venv/bin/python -m app "$@"
  code=$?
  set -e
  [[ $code -eq 75 ]] || exit "$code"
  echo "[INFO] Restarting the backend after the update ..."
  if [[ -f start.sh.new ]]; then
    mv -f start.sh.new start.sh && chmod +x start.sh && exec ./start.sh "$@"
  fi
  install_requirements
done
