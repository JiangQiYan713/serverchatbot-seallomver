"""WebsiteModule: start / stop the HTTPS site, background loops, console command; setup()."""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import replace
from typing import Any

from aiohttp import web

from app.modapi import BridgeModule, ModuleContext, ModuleError

from .bundled.sync import BUNDLED, sync_bundled
from .config.options import WebsiteOptions
from .core.app import WebApp
from .core.store import WebStore
from .ext.registry import WebsiteAPI
from .https.certs import CertificateError, CertManager, HttpsOptions
from .https.editor import (
    HttpsEditError,
    current_settings,
    plan_update,
    save_token,
    write_config,
)
from .inventory.icons.download import ItemAssets
from .perf.backend import BackendSampler


class WebsiteModule(BridgeModule):
    def __init__(self, context: ModuleContext, options: WebsiteOptions):
        super().__init__(context)
        self.options = options
        self.store: WebStore | None = None
        self.certs = CertManager(options.https, context.data_dir, context.http)
        self.runner: web.AppRunner | None = None
        self.app: WebApp | None = None
        self.error = ""
        self._https_lock = asyncio.Lock()
        # other modules (jcoin…) add widgets and API routes through this service
        self.website_api = WebsiteAPI()
        context.provide("website", self.website_api)
        context.console_command("website", self._console, "website [status|renew]  网页模块状态 / 立即续期证书")
        context.console_command(
            "owner", self._owner_console,
            "owner token get|list  /  owner id list|add <游戏名>|remove <游戏名>  网页 owner 提权 token 与 owner 列表")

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
            lambda: ItemAssets(
                data_dir / "assets", self.context.http,
                vanilla=self.options.vanilla_textures,
                pack_max_bytes=self.options.resource_pack_max_bytes,
            ),
            self._minecraft, self.context.http, self.certs.info, self.context.version,
            self.website_api,
        )
        store = self.store
        self._import_owners()
        self.website_api.bind(lambda *args, **kwargs: store.audit(*args, **kwargs), store.owner_keys,
                              self.app)
        self.app.https_admin = self
        self.app.service = self.context.service     # other modules' services (jcoin: paid downloads)
        self.app.loaded_modules = getattr(self.context, "modules", None)
        self.app.disabled_modules = getattr(self.context, "disabled_modules", None)   # shell 2.9.0+
        self.app.module_catalog = getattr(self.context, "module_catalog", None)       # shell 2.12.0-beta.9+
        # 服务器性能历史 of the bot backend itself (2.11.0-beta.3); shells before 2.12.0-beta.3 have no layout
        self.app.route_monitor = lambda: getattr(self.context, "route_monitor", None)
        try:
            self.app.backend_sampler = BackendSampler.from_layout(getattr(self.context, "layout", None),
                                                                  self.context.config_base)
        except Exception:  # noqa: BLE001 - the widget then has no backend tab
            self.context.logger.warning("读取后台目录失败，服务器性能历史里不显示机器人后台", exc_info=True)
        self.app.lang_override_dir = self.context.config_base / "lang"   # DataAndConfig/lang/<code>.json
        self.runner = web.AppRunner(self.app.build(), access_log=None, handle_signals=False)
        await self.runner.setup()
        site = web.TCPSite(self.runner, self.options.host, self.options.port, ssl_context=ssl_context)
        try:
            await site.start()
        except OSError as error:
            await self.runner.cleanup()
            self.store.close()
            raise ModuleError(f"无法监听 {self.options.host}:{self.options.port}：{error}") from error
        self.app.exports.start()
        self.context.spawn(self.certs.renew_loop())
        self.context.spawn(self._purge_loop())
        self.context.spawn(self.app.library_import_loop())
        self.context.spawn(self.app.birthday_loop())
        self.context.spawn(self.app.perf_loop())
        self.context.spawn(self._auth_watch_loop())
        if self._minecraft() is None:
            self.context.logger.warning("没有加载 module_MCserver：网页只能以游客身份进入。")
        self.context.logger.info(
            "网页已启动：https://%s:%d/（证书：%s）",
            "localhost" if self.options.host in {"0.0.0.0", "::"} else self.options.host,
            self.options.port, self.options.https.mode,
        )

    async def stop(self) -> None:
        if self.app is not None:
            await self.app.exports.stop()
            await self.app.close()
        if self.runner is not None:
            await self.runner.cleanup()
            self.runner = None
        if self.store is not None:
            self.store.close()
            self.store = None

    # ------------------------------------------------------- owners

    def _import_owners(self) -> None:
        """2.1.0: the owner list moved from config_MCwebsite.yml (owners) into
        website.db, managed with ``owner id add/remove``; imported once."""
        store = self.store
        assert store is not None
        if store.site_flag("owners_imported"):
            return
        for name in sorted(self.options.owners):
            store.add_owner_id(name, "config")
        store.set_site_flag("owners_imported", "1")
        if self.options.owners:
            self.context.logger.info("已把 config_MCwebsite.yml 的 owners（%s）导入 owner 列表；"
                                     "之后用后台命令 owner id add/remove 管理。", "、".join(sorted(self.options.owners)))

    async def _owner_console(self, args: str) -> None:
        log = self.context.logger
        store = self.store
        if store is None:
            log.warning("网页模块没有运行")
            return
        words = args.split()
        if words[:2] == ["token", "get"]:
            token, expires = store.create_owner_token()
            log.warning("owner 提权 token（%s 前有效，只能激活一个会话一次）：%s",
                        time.strftime("%H:%M:%S", time.localtime(expires)), token)
            log.info("在网页“会话管理”组件里输入它。后台只保存它的哈希，10 分钟后自动删除。")
            store.audit("后台控制台", "console", "owner.token")
            return
        if words[:2] == ["token", "list"]:
            tokens = store.owner_tokens()
            if not tokens:
                log.info("没有有效的提权 token")
            for item in tokens:
                state = (f"已被 {item['used_by']} 于 {time.strftime('%H:%M:%S', time.localtime(item['used_at']))} 使用"
                         if item["used_by"] else "未使用")
                log.info("token %s…  创建 %s，%s 过期，%s", item["token_hash"][:8],
                         time.strftime("%H:%M:%S", time.localtime(item["created"])),
                         time.strftime("%H:%M:%S", time.localtime(item["expires"])), state)
            return
        if words[:2] == ["id", "list"]:
            owners = store.owner_ids()
            log.info("owner 列表（%d）：%s", len(owners), "、".join(o["name"] for o in owners) or "空")
            return
        if len(words) == 3 and words[:2] in (["id", "add"], ["id", "remove"]):
            name = words[2]
            if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,32}", name):
                log.warning("游戏名无效：%s", name)
                return
            if words[1] == "add":
                added = store.add_owner_id(name, "console")
                log.info("%s %s owner 列表", name, "已加入" if added else "已经在")
            else:
                removed = store.remove_owner_id(name)
                dropped = store.drop_elevation(name)
                log.info("%s %s owner 列表%s", name, "已移出" if removed else "不在",
                         f"，{dropped} 个已提权的会话失去 owner 权限" if dropped else "")
            store.audit("后台控制台", "console", f"owner.id.{words[1]}", target=name)
            return
        log.info("用法：owner token get | owner token list | owner id list | owner id add <游戏名> | owner id remove <游戏名>")

    # ------------------------------------------------------- HTTPS from the website

    def https_settings(self) -> dict[str, Any]:
        return {**current_settings(self.context.config.get("https"), self.options.https, self.options.port),
                **self.certs.info()}

    async def apply_https(self, data: dict[str, Any]) -> dict[str, Any]:
        """Obtains / checks the certificate for the new settings first; only
        then rewrites config_MCwebsite.yml and switches the running site."""
        async with self._https_lock:
            raw_https = self.context.config.get("https")
            new_raw, token = plan_update(data, raw_https, self.options.https)
            trial_raw = {**new_raw, "cloudflare": dict(new_raw.get("cloudflare") or {})}
            if token:
                trial_raw["cloudflare"]["api_token"] = token
            try:
                options = HttpsOptions.from_config(trial_raw, self.context.data_dir, self.context.config_base)
            except ValueError as error:
                raise HttpsEditError(str(error)) from error
            if self.context.config_path is None:
                raise HttpsEditError("找不到 config_MCwebsite.yml，无法保存")
            old = self.options.https
            trial = CertManager(options, self.context.data_dir, self.context.http)
            changed = (options.mode != old.mode or options.hostnames != old.hostnames or bool(token)
                       or options.cloudflare_validity_days != old.cloudflare_validity_days)
            if changed and options.mode != "files":
                trial.meta_path.unlink(missing_ok=True)  # issue a new certificate for the new settings
            try:
                await trial.ensure()
            except CertificateError as error:
                raise HttpsEditError(f"证书没有生效，设置未保存：{error}") from error
            if trial.last_error:  # renewal failed but an older certificate was still there
                raise HttpsEditError(f"证书没有生效，设置未保存：{trial.last_error}")
            if token:
                path = save_token(self.context.data_dir, self.context.config_base, token)
                new_raw["cloudflare"]["api_token"] = ""
                new_raw["cloudflare"]["api_token_file"] = path
            write_config(self.context.config_path, self.context.config_base / "config-backups", new_raw)
            self.context.config["https"] = new_raw
            self.options = replace(self.options, https=options)
            if self.app is not None:
                self.app.options = replace(self.app.options, https=options)
            self.certs.reconfigure(options)
            self.certs.last_error = ""
            self.certs.reload()
            self.context.logger.info("HTTPS 证书已改为 %s（%s），新连接立即使用", options.mode, "、".join(options.hostnames))
            return self.https_settings()

    async def _purge_loop(self) -> None:
        """Expired sessions and login records; data packages past export.keep_hours."""
        while True:
            await asyncio.sleep(600)
            if self.store is not None:
                self.store.purge()
            if self.app is not None and self.store is not None:
                self.app.purge_map_keys()
            if self.app is not None:
                removed = self.app.exports.purge()
                if removed:
                    self.context.logger.info("已删除 %d 个过期的数据导出包", removed)

    async def _auth_watch_loop(self) -> None:
        """Logs which server website logins use whenever that changes (servers connect one by one)."""
        last: tuple[str, str] | None = None
        while True:
            await asyncio.sleep(5)
            if self.app is None:
                continue
            try:
                server = self.app.auth_server()
                possible, reason = self.app.login_state()
            except Exception:   # noqa: BLE001 - only a log line
                continue
            current = (server["serverId"] if server else "", "" if possible else reason)
            if current != last:
                if server and possible:
                    self.context.logger.info("网页登录使用认证服务器 %s（%s）", server["displayName"], server["serverId"])
                else:
                    self.context.logger.info("网页登录暂时不可用：%s", reason)
                last = current

    def status_lines(self) -> list[str]:
        info = self.certs.info()
        lines = [
            f"网页：https://{self.options.host}:{self.options.port}/ "
            f"证书 {info['mode']}，剩余 {info['daysLeft']} 天" if info["daysLeft"] is not None
            else f"网页：证书不可用 {self.error}",
        ]
        if self.app is not None:
            possible, reason = self.app.login_state()
            server = self.app.auth_server()
            lines.append("网页登录：" + (f"游戏账号 + AuthMe 密码（认证服务器 {server['displayName']}）"
                                        if possible and server else reason))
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
    if options.export_enabled:
        try:
            import pyzipper  # noqa: F401
        except ImportError as error:
            raise ModuleError(
                "缺少 Python 依赖 pyzipper（数据导出的加密 zip）；请更新后台（requirements.txt）后重启，"
                "或在 config_MCwebsite.yml 设置 export.enabled: false"
            ) from error
    return WebsiteModule(context, options)
