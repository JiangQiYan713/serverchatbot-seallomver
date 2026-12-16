"""Relay groups (互通组, 1.9.0): the relay_group servers are registered with is the group's id and
never changes; the owner can give it a display name (website, console ``server group``)."""
from __future__ import annotations

from typing import Any

MAX_GROUP_NAME = 32


class RelayGroups:
    def _group_ids(self) -> list[str]:
        ids = {self.context.relay_group}
        ids.update(s.relay_group for s in self.database.all_servers())
        return [self.context.relay_group, *sorted(ids - {self.context.relay_group}, key=str.casefold)]

    def relay_group_name(self, group_id: str) -> str:
        return self.database.get_setting(f"group_name:{group_id}") or group_id

    def relay_groups(self) -> list[dict[str, Any]]:
        servers = self.database.all_servers()
        return [{"id": gid, "name": self.relay_group_name(gid), "matrix": gid == self.context.relay_group,
                 "servers": [s.server_id for s in servers if s.relay_group == gid]}
                for gid in self._group_ids()]

    def rename_relay_group(self, group_id: str, name: str) -> None:
        if group_id not in self._group_ids():
            raise ValueError(f"没有互通组 {group_id}")
        name = " ".join(str(name).split())
        if len(name) > MAX_GROUP_NAME:
            raise ValueError(f"互通组名称最多 {MAX_GROUP_NAME} 个字")
        taken = {g["name"].casefold(): g["id"] for g in self.relay_groups() if g["id"] != group_id}
        if name and name.casefold() in taken:
            raise ValueError(f"名称“{name}”已被互通组 {taken[name.casefold()]} 使用")
        self.database.set_setting(f"group_name:{group_id}", "" if name == group_id else name)
