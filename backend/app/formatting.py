"""Compatibility: modules written for shell 1.0–1.2 import app.formatting; the code lives in app/matrix/formatting.py."""
from .matrix.formatting import (  # noqa: F401
    has_markup,
    matrix_event_html,
    plugin_html,
    plugin_layout,
    sanitize_html,
)
