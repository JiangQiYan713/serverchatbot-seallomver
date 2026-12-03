"""Rows of the console database (servers, admins, bindings, avatars, mutes)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Server:
    server_id: str
    display_name: str
    configured_name: str
    display_name_override: str | None
    game_port: int | None
    configured_port: int | None
    game_port_override: int | None
    token_hash: str
    enabled: bool
    relay_group: str
    last_seen: str | None
    revision: int


@dataclass(frozen=True, slots=True)
class AuditEntry:
    actor_matrix_id: str
    server_id: str
    action: str
    old_value: str | None
    new_value: str | None
    created_at: str


@dataclass(frozen=True, slots=True)
class MatrixAdmin:
    matrix_id: str
    role: str
    added_by: str
    added_at: str
    updated_at: str


@dataclass(frozen=True, slots=True)
class Binding:
    matrix_id: str
    server_id: str
    scope_id: str
    player_id: str
    player_uuid: str | None


class BindingConflict(ValueError):
    """The Minecraft name is already bound to another Matrix account."""

    def __init__(self, existing: "Binding"):
        super().__init__(f"{existing.player_id} 已绑定 {existing.matrix_id}")
        self.existing = existing


@dataclass(frozen=True, slots=True)
class PlayerAvatar:
    player_id: str
    mojang_uuid: str | None
    texture_hash: str | None
    local_path: str | None
    mxc_uri: str | None
    refresh_failed: bool
    last_attempt: str | None
    last_success: str | None
    # "mojang": looked up by name; "server": texture reported by the plugin
    # (SkinsRestorer or an online-mode profile), never overwritten by Mojang.
    source: str = "mojang"


@dataclass(frozen=True, slots=True)
class ReconnectMute:
    server_id: str
    player_id: str
    muted_at: str
    last_event_at: str
