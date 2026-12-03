"""module_MCwebsite: an HTTPS page for players.

Players log in with their Minecraft name and AuthMe password (checked by the
MC plugin through module_MCserver), or enter as guests. Widgets are split
into player / op / owner tiers; OP comes from the server's ops.json, owner
additionally needs the name in config ``owners``. Skins go through
SkinsRestorer, inventories through the plugin (OpenInv for offline players),
item icons from the vanilla client plus the server's resource pack.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from aiohttp import web

from app.modapi import BridgeModule, ModuleContext, ModuleError

from .assets import ItemAssets
from .certs import CertificateError, CertManager
from .options import WebsiteOptions
from .store import WebStore
from .webapp import WebApp

PACKAGE_DIR = Path(__file__).resolve().parent
BUNDLED = {"web": PACKAGE_DIR / "web", "scripts": PACKAGE_DIR / "scripts"}
MANIFEST = ".bundled.json"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sync_bundled(source: Path, target: Path, logger: Any) -> None:
    """Copies the bundled files to ``target``. A file is replaced by a newer
    bundled version only while it is still the copy we shipped last time, so
    the owner's own edits are never overwritten."""
    manifest_path = target / MANIFEST
    try:
        shipped = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        shipped = {}
    new_manifest: dict[str, str] = {}
    for file in sorted(p for p in source.rglob("*") if p.is_file()):
        relative = file.relative_to(source).as_posix()
        if "__pycache__" in relative:
            continue
        bundled_hash = _digest(file)
        destination = target / relative
        if not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, destination)
        else:
            current = _digest(destination)
            if current != bundled_hash:
                if shipped.get(relative) == current:
                    shutil.copyfile(file, destination)
                else:
                    logger.info("保留你修改过的 %s（新版模块自带的版本未覆盖它）", destination)
                    new_manifest[relative] = shipped.get(relative, "")
                    continue
        new_manifest[relative] = bundled_hash
    target.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(new_manifest, indent=1, sort_keys=True), encoding="utf-8")


class WebsiteModule(BridgeModule):
    def __init__(self, context: ModuleContext, options: WebsiteOptions):
        super().__init__(context)
        self.options = options
        self.store: WebStore | None = None
        self.certs = CertManager(options.https, context.data_dir, context.http)
        self.runner: web.AppRunner | None = None
        self.app: WebApp | None = None
        self.error = ""
        context.console_command("website", self._console, "website [status|renew]  网页模块状态 / 立即续期证书")

    def _minecraft(self) -> Any | None:
        return self.context.service("minecraft")

    async def start(self) -> None:
        data_dir = self.context.data_dir
        for name, source in BUNDLED.items():
            sync_bundled(source, data_dir / name, self.context.logger)
        try:
            ssl_context = await self.certs.ensure()
        except CertificateError as error:
            self.error = str(error)
            raise ModuleError(f"HTTPS 证书不可用：{error}") from error
        self.store = WebStore(data_dir / "website.db")
        self.app = WebApp(
            self.options, self.store, data_dir / "web",
            ItemAssets(
                data_dir / "assets", self.context.http,
                vanilla=self.options.vanilla_textures,
                pack_max_bytes=self.options.resource_pack_max_bytes,
            ),
            self._minecraft, self.context.http, self.certs.info, self.context.version,
        )
        self.runner = web.AppRunner(self.app.build(), access_log=None, handle_signals=False)
        await self.runner.setup()
        site = web.TCPSite(self.runner, self.options.host, self.options.port, ssl_context=ssl_context)
        try:
            await site.start()
        except OSError as error:
            await self.runner.cleanup()
            self.store.close()
            raise ModuleError(f"无法监听 {self.options.host}:{self.options.port}：{error}") from error
        self.context.spawn(self.certs.renew_loop())
        self.context.spawn(self._purge_loop())
        if self._minecraft() is None:
            self.context.logger.warning("没有加载 module_MCserver：网页只能以游客身份进入。")
        self.context.logger.info(
            "网页已启动：https://%s:%d/（证书：%s）",
            "localhost" if self.options.host in {"0.0.0.0", "::"} else self.options.host,
            self.options.port, self.options.https.mode,
        )

    async def stop(self) -> None:
        if self.runner is not None:
            await self.runner.cleanup()
            self.runner = None
        if self.store is not None:
            self.store.close()
            self.store = None

    async def _purge_loop(self) -> None:
        while True:
            await asyncio.sleep(3600)
            if self.store is not None:
                self.store.purge()

    def status_lines(self) -> list[str]:
        info = self.certs.info()
        lines = [
            f"网页：https://{self.options.host}:{self.options.port}/ "
            f"证书 {info['mode']}，剩余 {info['daysLeft']} 天" if info["daysLeft"] is not None
            else f"网页：证书不可用 {self.error}",
        ]
        if self.app is not None:
            possible, reason = self.app.login_state()
            lines.append("网页登录：" + ("游戏账号 + AuthMe 密码" if possible else reason))
        if info["lastError"]:
            lines.append(f"证书续期错误：{info['lastError']}")
        return lines

    async def _console(self, args: str) -> None:
        logger = self.context.logger
        if args.strip() == "renew":
            try:
                await self.certs.renew()
                self.certs.reload()
                logger.info("证书已续期，到期时间 %s", self.certs.expires)
            except Exception as error:
                logger.error("证书续期失败：%s", error)
            return
        for line in self.status_lines():
            logger.info("%s", line)
        if self.store is not None:
            logger.info("在线会话：%s", self.store.session_counts() or "无")


def setup(context: ModuleContext) -> WebsiteModule:
    try:
        options = WebsiteOptions.from_config(context.config, context.data_dir, context.config_base)
    except (ValueError, TypeError) as error:
        raise ModuleError(f"config_MCwebsite.yml：{error}") from error
    try:
        import cryptography  # noqa: F401
    except ImportError as error:
        raise ModuleError("缺少 Python 依赖 cryptography；请更新后台（requirements.txt）后重启") from error
    return WebsiteModule(context, options)
