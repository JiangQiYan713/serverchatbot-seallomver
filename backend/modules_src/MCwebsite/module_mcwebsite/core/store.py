"""WebStore: the website.db connection; each feature's tables are a mixin next to that feature."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from ..auth.logins import LoginStore
from ..auth.sessions import SessionStore
from ..players.cache import PlayerCacheStore
from ..settings.accounts import AccountStore
from ..skins.store import SkinStore
from .records import SCHEMA


class WebStore(SessionStore, LoginStore, AccountStore, SkinStore, PlayerCacheStore):
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.executescript(SCHEMA)
        self._connection.commit()

    def close(self) -> None:
        self._connection.close()
