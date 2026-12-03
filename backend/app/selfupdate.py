"""Compatibility: modules written for shell 1.0–1.2 import app.selfupdate; the code lives in app/updates/shell.py."""
from .updates.shell import (  # noqa: F401
                            LAUNCHER_ENV,
                            RESTART_EXIT_CODE,
                            SelfUpdater,
                            UpdateError,
                            backend_root,
                            install,
                            plugin_jar_url,
                            read_release_zip,
)
