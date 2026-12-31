"""Incoming Matrix messages and outgoing notices / room content."""
from __future__ import annotations

from contextvars import Token
from typing import Any

from nio import (
    MatrixRoom,
    RoomMessageText,
    RoomSendResponse,
)

from ..matrix.mentions import user_notice_content
from ..modapi import (
    CommandRequest,
    ThreadTarget,
)
from .commands import LOGGER, MEDIA_LABELS, SHELL_COMMANDS, parse_command


class MatrixMessages:
    """Incoming Matrix messages and outgoing notices / room content."""

    async def _on_matrix_text(self, room: MatrixRoom, event: RoomMessageText) -> None:
        if not self._accept_matrix_event(room, event):
            return
        thread_token: Token[ThreadTarget | None] | None = None
        try:
            text = event.body.strip()
            if not text:
                return
            parsed = parse_command(text)
            command, args = parsed if parsed is not None else ("", "")
            spec = self.commands.get(command) if command else None
            if command in SHELL_COMMANDS or spec is not None:
                thread_token = self.command_thread.set(self._thread_target_for_command(event))
                if command in {"help", "帮助"}:
                    await self._send_command_help(room, event.sender)
                elif command == "admin":
                    await self._handle_admin_command(room, event, text)
                elif command == "module":
                    await self._handle_module_command(room, event.sender)
                else:
                    await spec.handler(CommandRequest(
                        room, event, event.sender, text, command, args
                    ))
            else:
                for hook in list(self.message_hooks):
                    try:
                        await hook(room, event, text)
                    except Exception:
                        LOGGER.exception("模块处理 Matrix 消息失败: %s", event.event_id)
        except Exception:
            LOGGER.exception("处理 Matrix 文本事件失败: %s", event.event_id)
            return
        finally:
            if thread_token is not None:
                self.command_thread.reset(thread_token)
        self.database.mark_processed("matrix", event.event_id)

    async def _on_matrix_media(self, room: MatrixRoom, event: Any) -> None:
        if not self._accept_matrix_event(room, event):
            return
        label = next(
            (name for event_type, name in MEDIA_LABELS.items() if isinstance(event, event_type)),
            "[媒体]",
        )
        for hook in list(self.media_hooks):
            try:
                await hook(room, event, label)
            except Exception:
                LOGGER.exception("模块处理 Matrix 媒体事件失败: %s", event.event_id)
        self.database.mark_processed("matrix", event.event_id)

    async def send_user_notice(
        self,
        matrix_id: str,
        text: str,
        thread_root_event_id: str | None = None,
        use_command_thread: bool = True,
    ) -> None:
        await self.send_room_content(
            user_notice_content(matrix_id, text),
            thread_root_event_id=thread_root_event_id,
            use_command_thread=use_command_thread,
        )

    async def send_room_content(
        self,
        content: dict[str, object],
        transaction_id: str | None = None,
        thread_root_event_id: str | None = None,
        reply_to_event_id: str | None = None,
        use_command_thread: bool = True,
        room_id: str | None = None,
    ) -> None:
        target = self.command_thread.get() if use_command_thread else None
        root_event_id = thread_root_event_id or (
            target.root_event_id if target is not None else None
        )
        reply_event_id = reply_to_event_id or (
            target.reply_to_event_id if target is not None else root_event_id
        )
        if root_event_id:
            content = dict(content)
            content["m.relates_to"] = {
                "rel_type": "m.thread",
                "event_id": root_event_id,
                "is_falling_back": True,
                "m.in_reply_to": {"event_id": reply_event_id or root_event_id},
            }
        if not self.matrix_ready.is_set():
            # 2.12.0-beta.23: fail at once while Matrix is down instead of hanging in nio's retries
            raise RuntimeError("Matrix 未连接，消息未发送")
        response = await self.matrix_client.room_send(
            room_id=room_id or self.main_room_id,
            message_type="m.room.message",
            content=content,
            tx_id=transaction_id,
        )
        if not isinstance(response, RoomSendResponse):
            raise RuntimeError(f"Matrix 发送失败: {response}")

    @staticmethod
    def _thread_target_for_command(event: Any) -> ThreadTarget:
        source = getattr(event, "source", {})
        content = source.get("content", {}) if isinstance(source, dict) else {}
        relation = content.get("m.relates_to", {}) if isinstance(content, dict) else {}
        existing_root = (
            relation.get("event_id")
            if isinstance(relation, dict) and relation.get("rel_type") == "m.thread"
            else None
        )
        return ThreadTarget(
            root_event_id=existing_root if isinstance(existing_root, str) else event.event_id,
            reply_to_event_id=event.event_id,
        )
