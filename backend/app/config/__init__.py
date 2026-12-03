"""Shell configuration.

Tree:
    settings.py   Settings: config_console.yml / legacy config.yml / environment
    upgrade.py    config_version upgrades (backup, then copy missing keys with comments)

``from app.config import Settings, …`` keeps working for modules.
"""
from .settings import (  # noqa: F401
                       ROOM_ID_PATTERN,
                       ROOM_KINDS,
                       Settings,
                       deep_merge,
                       default_config_path,
                       load_yaml,
                       parse_duration,
)
