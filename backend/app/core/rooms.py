"""Matrix login, main room, room aliases, sync start and callbacks."""
from __future__ import annotations

from typing import Any

from nio import (
    LoginResponse,
    MatrixRoom,
    RoomMessageText,
    SyncResponse,
    WhoamiResponse,
)

from .commands import LOGGER, MEDIA_LABELS

# errcodes that mean the saved access token is gone (anything else: the server is in trouble)
TOKEN_INVALID = {"M_UNKNOWN_TOKEN", "M_MISSING_TOKEN", "M_FORBIDDEN"}


class MatrixSession:
    """Matrix login, main room, room aliases, sync start and callbacks."""

    async def _authenticate_matrix(self) -> None:
        saved_token = self.database.get_setting("matrix_access_token")
        saved_device = self.database.get_setting("matrix_device_id")
        if saved_token:
            self.matrix_client.access_token = saved_token
            self.matrix_client.user_id = self.settings.matrix_id
            self.matrix_client.device_id = saved_device or ""
            whoami = await self.matrix_client.whoami()
            if isinstance(whoami, WhoamiResponse) and whoami.user_id == self.settings.matrix_id:
                LOGGER.info("已恢复 Matrix 登录会话，设备 ID: %s", saved_device or "unknown")
                return
            if not isinstance(whoami, WhoamiResponse) and getattr(whoami, "status_code", None) not in TOKEN_INVALID:
                # 2.12.0-beta.23: the homeserver (or a proxy in front of it) failed; the token may be
                # fine, so keep it and let the connection loop retry later.
                raise RuntimeError(f"无法验证保存的 Matrix 登录会话（服务器错误，登录会话保留）: {whoami}")
            LOGGER.warning("保存的 Matrix access token 已失效，将重新登录")
            self.database.delete_setting("matrix_access_token")
            self.database.delete_setting("matrix_device_id")
            self.matrix_client.access_token = ""

        if not self.settings.matrix_password:
            raise RuntimeError("Matrix 密码未配置，且没有可恢复的登录会话")
        response = await self.matrix_client.login(
            self.settings.matrix_password,
            device_name="Minecraft Matrix Bridge",
        )
        if not isinstance(response, LoginResponse):
            raise RuntimeError(f"Matrix 登录失败: {response}")
        self.database.set_setting("matrix_access_token", response.access_token)
        self.database.set_setting("matrix_device_id", response.device_id)
        LOGGER.info("Matrix 登录成功，设备 ID: %s", response.device_id)

    async def _join_main_room(self) -> None:
        main = await self.ensure_room(self.settings.room_id)
        if main is None:
            if self.settings.room_id.startswith("#"):
                raise RuntimeError(
                    f"无法解析主房间别名 {self.settings.room_id}；请确认别名存在且已邀请机器人"
                )
            LOGGER.warning("无法加入主房间 %s，请确认已邀请机器人", self.settings.room_id)
        else:
            self.main_room_id = main

    async def ensure_room(self, reference: str) -> str | None:
        """Resolves an alias (#name:server) or ID (!id:server) to a joined
        room ID, joining it if needed. Returns None when that fails."""
        cached = self.room_references.get(reference)
        if cached is not None:
            return cached
        if not self.matrix_ready.is_set() and self.matrix_state["state"] != "connecting":
            # 2.12.0-beta.23: not connected (waiting to retry): answer at once instead of hanging
            LOGGER.warning("Matrix 未连接，暂时无法加入房间 %s", reference)
            return None
        joined = getattr(self.matrix_client, "rooms", {})
        room_id = reference if reference.startswith("!") else None
        if reference.startswith("#"):
            try:
                response = await self.matrix_client.room_resolve_alias(reference)
            except Exception as error:
                LOGGER.warning("解析房间别名 %s 失败: %s", reference, error)
                response = None
            resolved = getattr(response, "room_id", None)
            if isinstance(resolved, str) and resolved.startswith("!"):
                room_id = resolved
                LOGGER.info("房间别名 %s → %s", reference, resolved)
        if room_id is not None and room_id in joined:
            self.room_references[reference] = room_id
            return room_id
        try:
            # Joining by alias also works for rooms we were not invited to
            # but which allow joining.
            response = await self.matrix_client.join(reference)
        except Exception as error:
            LOGGER.warning("加入房间 %s 失败: %s", reference, error)
            return None
        joined_id = getattr(response, "room_id", None)
        if isinstance(joined_id, str) and joined_id.startswith("!"):
            LOGGER.info("已加入房间 %s (%s)", reference, joined_id)
            self.room_references[reference] = joined_id
            return joined_id
        LOGGER.warning("加入房间 %s 失败（请先邀请机器人）: %s", reference, response)
        return None

    async def _prepare_sync(self) -> str | None:
        saved_token = self.database.get_setting("matrix_sync_token")
        if saved_token:
            return saved_token
        # Bootstrap room state without replaying old timeline messages.
        response = await self.matrix_client.sync(timeout=0, full_state=True)
        if not isinstance(response, SyncResponse):
            raise RuntimeError(f"Matrix 初始同步失败: {response}")
        self.database.set_setting("matrix_sync_token", response.next_batch)
        LOGGER.info("首次同步完成；已有历史消息不会被重新转发")
        return response.next_batch

    def _register_callbacks(self) -> None:
        self.matrix_client.add_event_callback(self._on_matrix_text, RoomMessageText)
        for event_type in MEDIA_LABELS:
            self.matrix_client.add_event_callback(self._on_matrix_media, event_type)
        self.matrix_client.add_response_callback(self._on_sync_response, SyncResponse)

    async def _on_sync_response(self, response: SyncResponse) -> None:
        self.database.set_setting("matrix_sync_token", response.next_batch)

    def _accept_matrix_event(self, room: MatrixRoom, event: Any) -> bool:
        return (
            room.room_id == self.main_room_id
            and event.sender != self.settings.matrix_id
            and bool(getattr(event, "event_id", ""))
            and not self.database.is_processed("matrix", event.event_id)
        )
