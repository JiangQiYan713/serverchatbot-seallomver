"""ResourcePackModule: options and lifecycle."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from app.modapi import BridgeModule, ModuleContext, ModuleError

from .store import PackStore


@dataclass(frozen=True, slots=True)
class PackOptions:
    max_file_mb: int = 250
    public_url: str = ""

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> PackOptions:
        size = raw.get("max_file_mb", 250)
        if not isinstance(size, int) or isinstance(size, bool) or not 1 <= size <= 2048:
            raise ValueError("max_file_mb 必须是 1–2048 的整数")
        url = str(raw.get("public_url", "") or "").strip().rstrip("/")
        if url:
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.netloc or parts.path or parts.query:
                raise ValueError("public_url 必须是 https://域名[:端口]，不带路径")
        return cls(max_file_mb=size, public_url=url)


class ResourcePackModule(BridgeModule):
    def __init__(self, context: ModuleContext, options: PackOptions):
        super().__init__(context)
        self.options = options
        self.store: PackStore | None = None
        self.web: Any = None

    @property
    def pack_dir(self):
        return self.context.data_dir / "packs"

    async def start(self) -> None:
        website = self.context.service("website")
        if website is None:
            raise ModuleError("需要前置模组 module_MCwebsite（网页）：请先安装并启用它")
        if not hasattr(website, "PublicFile"):
            raise ModuleError("需要 module_MCwebsite 2.11.0-beta.12+（免登录下载地址、大文件上传）：请先更新它")
        self.pack_dir.mkdir(parents=True, exist_ok=True)
        self.store = PackStore(self.context.data_dir / "resourcepack.db")
        from .web import PackWeb
        self.web = PackWeb(self)
        self._register()

    async def stop(self) -> None:
        website = self.context.service("website")
        if website is not None and self.web is not None:
            website.unregister(self.web)
        if self.store is not None:
            self.store.close()
            self.store = None

    def _register(self) -> None:
        """(Again) after module_MCwebsite was reloaded: its service is then a new object."""
        website = self.context.service("website")
        if website is not None and self.web is not None and not website.registered(self.web):
            website.register(self.web)


def setup(context: ModuleContext) -> ResourcePackModule:
    try:
        options = PackOptions.from_config(context.config or {})
    except (ValueError, TypeError) as error:
        raise ModuleError(f"config_resourcepack.yml：{error}") from error
    return ResourcePackModule(context, options)
