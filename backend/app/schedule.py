"""Compatibility: modules written for shell 1.0–1.2 import app.schedule; the code lives in app/util/schedule.py."""
from .util.schedule import QuietWindow, QuietWindows, resolve_timezone  # noqa: F401
