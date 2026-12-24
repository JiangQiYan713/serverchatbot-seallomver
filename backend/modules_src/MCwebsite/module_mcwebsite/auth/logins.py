"""Login attempts (rate limits, recent logins)."""
from __future__ import annotations

import time
from typing import Any


class LoginStore:
    """Login attempts (rate limits, recent logins)."""

    def record_login(self, ip: str, account: str, ok: bool) -> None:
        with self._connection:
            self._connection.execute(
                "INSERT INTO login_events VALUES (?, ?, ?, ?)",
                (time.time(), ip, account.casefold(), 1 if ok else 0),
            )

    def failures(self, *, ip: str | None = None, account: str | None = None, since: float) -> int:
        """Failed logins since then: from the IP, for the account, or (both given) for the account from the IP."""
        where, values = [], []
        if ip is not None:
            where.append("ip = ?")
            values.append(ip)
        if account is not None:
            where.append("account = ?")
            values.append(account.casefold())
        row = self._connection.execute(
            f"SELECT COUNT(*) FROM login_events WHERE ok = 0 AND at >= ? AND {' AND '.join(where) or '1'}", (since, *values)
        ).fetchone()
        return int(row[0])

    def recent_logins(self, limit: int = 10, offset: int = 0) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            "SELECT at, ip, account, ok FROM login_events ORDER BY at DESC LIMIT ? OFFSET ?", (limit, offset)
        ).fetchall()
        return [dict(row) for row in rows]

    def login_count(self) -> int:
        return int(self._connection.execute("SELECT COUNT(*) FROM login_events").fetchone()[0])

    def logins_of(self, account: str, limit: int = 500) -> list[dict[str, Any]]:
        rows = self._connection.execute(
            "SELECT at, ip, ok FROM login_events WHERE account = ? ORDER BY at DESC LIMIT ?",
            (account.casefold(), limit),
        ).fetchall()
        return [dict(row) for row in rows]
