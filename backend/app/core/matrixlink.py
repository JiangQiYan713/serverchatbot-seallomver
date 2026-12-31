"""The Matrix connection loop (2.12.0-beta.23).

The backend no longer exits when the Matrix homeserver cannot be reached or refuses the
login: modules (the website, the Minecraft bridge's WebSocket port, …) start first and keep
running, and the Matrix connection is retried after 1, 2, 4, 8, 16 … minutes (doubling each
time, at most once a day; ``matrix retry`` in the console tries at once). Once connected, the
waiting time starts at 1 minute again.
"""
from __future__ import annotations

import asyncio
import dataclasses
import time
from typing import Any

from .commands import LOGGER

FIRST_RETRY_MINUTES = 1
MAX_RETRY_MINUTES = 24 * 60
# During the connection attempt a network error fails at once (nio would retry forever).
CONNECT_MAX_TIMEOUTS = 1


def next_retry_minutes(current: int) -> int:
    """1 → 2 → 4 → 8 → 16 …, at most once a day."""
    return min(current * 2, MAX_RETRY_MINUTES)


def _reason(error: BaseException) -> str:
    text = str(error).strip()
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


class MatrixLink:
    """Connects to Matrix in the background and keeps retrying; see the module docstring."""

    def _init_matrix_link(self) -> None:
        self.matrix_ready = asyncio.Event()
        self._matrix_retry_now = asyncio.Event()
        self.matrix_state: dict[str, Any] = {
            "state": "offline", "failures": 0, "error": "", "next_retry": None, "since": None,
        }
        self._matrix_callbacks_registered = False

    @property
    def matrix_connected(self) -> bool:
        return self.matrix_ready.is_set()

    def retry_matrix_now(self) -> bool:
        """``matrix retry``: skips the current wait. False when not waiting."""
        if self.matrix_state["state"] != "waiting":
            return False
        self._matrix_retry_now.set()
        return True

    def matrix_status_line(self) -> str:
        state = self.matrix_state
        if state["state"] == "online":
            return f"Matrix：已连接（{self.settings.matrix_url}）"
        if state["state"] == "waiting" and state["next_retry"]:
            at = time.strftime("%H:%M:%S", time.localtime(state["next_retry"]))
            return (f"Matrix：未连接，已失败 {state['failures']} 次，{at} 重试（输入 matrix retry 立即重试）；"
                    f"原因：{state['error']}")
        return "Matrix：正在连接……"

    async def _connect_matrix(self) -> str | None:
        """Login (or the saved session), first sync and the main room; returns the sync token."""
        self.matrix_state["state"] = "connecting"
        saved = self.matrix_client.config          # a frozen dataclass: swap in a copy
        self.matrix_client.config = dataclasses.replace(saved, max_timeouts=CONNECT_MAX_TIMEOUTS)
        try:
            await self._authenticate_matrix()
            sync_token = await self._prepare_sync()
            await self._join_main_room()
        finally:
            self.matrix_client.config = saved
        return sync_token

    async def _wait_matrix_retry(self, minutes: int) -> None:
        self._matrix_retry_now.clear()
        try:
            await asyncio.wait_for(self._matrix_retry_now.wait(), timeout=minutes * 60)
            LOGGER.info("正在立即重试连接 Matrix……")
        except asyncio.TimeoutError:
            pass

    async def _matrix_failed(self, error: BaseException, minutes: int, during: str) -> None:
        self.matrix_ready.clear()
        state = self.matrix_state
        state.update(state="waiting", failures=state["failures"] + 1, error=_reason(error),
                     next_retry=time.time() + minutes * 60)
        LOGGER.error(
            "%s：%s；%d 分钟后重试（第 %d 次失败，输入 matrix retry 立即重试）。网页等其它模块不受影响，继续运行。",
            during, _reason(error), minutes, state["failures"],
        )
        await self._wait_matrix_retry(minutes)
        state.update(state="offline", next_retry=None)

    async def _matrix_loop(self) -> None:
        minutes = FIRST_RETRY_MINUTES
        while True:
            try:
                sync_token = await self._connect_matrix()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                await self._matrix_failed(error, minutes, "连接 Matrix 失败")
                minutes = next_retry_minutes(minutes)
                continue
            if not self._matrix_callbacks_registered:
                self._register_callbacks()
                self._matrix_callbacks_registered = True
            if self.matrix_state["failures"]:
                LOGGER.info("Matrix 已连接（之前失败 %d 次）。", self.matrix_state["failures"])
            self.matrix_state.update(state="online", failures=0, error="", next_retry=None, since=time.time())
            self.matrix_ready.set()
            minutes = FIRST_RETRY_MINUTES
            try:
                # nio keeps retrying network errors inside the sync loop on its own.
                await self._sync_forever(sync_token)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                await self._matrix_failed(error, minutes, "Matrix 同步中断")
                minutes = next_retry_minutes(minutes)
            else:
                if self.shutting_down:
                    return
