"""module_game: #game mini-games shared by the Matrix room and (with
module_MCserver) every Minecraft server in the same relay group."""
from __future__ import annotations

from typing import Any

from app.mentions import multiline_text_content
from app.modapi import BridgeModule, CommandRequest, ModuleContext, ModuleError

from .games import GameManager, GameOptions


class GameModule(BridgeModule):
    def __init__(self, context: ModuleContext, options: GameOptions, assistant: str, ingame: bool):
        super().__init__(context)
        self.games = GameManager(options)
        self.assistant = assistant
        self.ingame = ingame
        self.minecraft: Any | None = None
        context.command("game", self._on_command)

    async def start(self) -> None:
        self.minecraft = self.context.service("minecraft")
        if self.minecraft is not None and self.ingame:
            self.minecraft.register_ingame_command("game", self._on_ingame)
            self.context.logger.info("游戏内 #game 已接入 module_MCserver")

    async def stop(self) -> None:
        if self.minecraft is not None:
            self.minecraft.unregister_ingame_command("game")

    def help_lines(self, role: str | None) -> list[str]:
        return ["#game help  查看跨聊天室和游戏内的小游戏玩法"]

    async def _on_command(self, request: CommandRequest) -> None:
        sender = request.sender
        name = self.minecraft.player_name_for(sender) if self.minecraft is not None else None
        if name is None:
            name = request.room.user_name(sender) or sender.split(":", 1)[0].lstrip("@")
        await self._play(self.context.relay_group, f"matrix:{sender}", name, request.text,
                         requester=sender)

    async def _on_ingame(self, group: str, server_id: str, player: str, text: str) -> None:
        await self._play(group, f"minecraft:{server_id}:{player}", player, text,
                         source_server=server_id)

    async def _play(
        self, group: str, actor_id: str, actor_name: str, text: str,
        requester: str | None = None, source_server: str | None = None,
    ) -> None:
        response, broadcast = self.games.play(group, actor_id, actor_name, text)
        if broadcast:
            if group == self.context.relay_group:
                await self.context.send_room_content(
                    multiline_text_content(response), use_command_thread=False
                )
            if self.minecraft is not None:
                await self.minecraft.broadcast(group, self.assistant, response)
        elif requester is not None:
            await self.context.send_user_notice(requester, response)
        elif source_server is not None and self.minecraft is not None:
            await self.minecraft.tell_server(source_server, self.assistant, response)


def setup(context: ModuleContext) -> GameModule:
    config = context.config
    try:
        options = GameOptions.from_config(config)
    except ValueError as error:
        raise ModuleError(f"config_game.yml：{error}") from error
    assistant = str(config.get("assistant_name", "游戏助手") or "游戏助手")[:32]
    ingame = config.get("ingame", True)
    if not isinstance(ingame, bool):
        raise ModuleError("config_game.yml：ingame 必须是 true 或 false")
    return GameModule(context, options, assistant, ingame)
