"""WebStore: the website.db connection; each feature's tables are a mixin next to that feature."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from ..audit.store import AuditStore
from ..birthdays.store import BirthdayStore
from ..auth.logins import LoginStore
from ..auth.sessions import SessionStore
from ..css.store import CssStore
from ..export.store import ExportStore
from ..heads.store import HeadStore
from ..leaderboards.combo import ComboStore
from ..leaderboards.store import LeaderboardStore
from ..links.store import LinkStore
from ..perf.store import PerfStore
from ..servers.addresses import AddressStore
from ..settings.accounts import AccountStore
from ..share.store import ShareStore
from ..skins.store import SkinStore
from .records import SCHEMA


class WebStore(SessionStore, LoginStore, AccountStore, SkinStore, AuditStore, ExportStore,
               ShareStore, CssStore, LeaderboardStore, ComboStore, PerfStore, LinkStore,
               BirthdayStore, HeadStore, AddressStore):
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(path)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA journal_mode=WAL")
        self._connection.executescript(SCHEMA)
        for table_owner in type(self).__mro__:  # each feature store declares its own tables
            tables = table_owner.__dict__.get("TABLES")
            if tables:
                self._connection.executescript(tables)
        for table_owner in type(self).__mro__:  # columns added to existing tables
            for table, column, ddl in table_owner.__dict__.get("COLUMNS", ()):
                present = {row[1] for row in self._connection.execute(f"PRAGMA table_info({table})")}
                if column not in present:
                    self._connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        # 1.2 kept the last placeholder values of every player who visited the
        # site; values now come from PlaceholderAPI directly (see web.player).
        self._connection.execute("DROP TABLE IF EXISTS player_cache")
        self._connection.commit()

    def close(self) -> None:
        self._connection.close()
