"""The map widget: dynmap's own web page, embedded and proxied.

dynmap serves its map on its own port, usually plain http and often only
reachable inside the server's network. The website fetches it on the
visitor's behalf under /map/<key>/<server>/…, so the map works inside the
HTTPS page and the dynmap port need not be public.

The embedded page runs dynmap's scripts (and whatever add-ons such as
Dynmap-Residence put into marker labels), so it is isolated: it is served
with a CSP ``sandbox`` (a unique origin: no cookies, no access to this site's
API or to the parent page) and the browser embeds it in a sandboxed iframe.
Its own requests therefore cannot carry the login cookie; <key> is a
per-session secret that stands in for it, and dies with the session.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import re
import secrets
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web

from ..core.http import LOGGER, ApiError
from ..core.records import Session

MAP_CSP = (
    "default-src 'self' 'unsafe-inline' 'unsafe-eval' data: blob:; img-src * data: blob:; "
    "connect-src *; style-src 'self' 'unsafe-inline' https:; font-src * data:; "
    "frame-ancestors 'self'; sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox"
)
MAX_MAP_BYTES = 32 * 1024 * 1024
_KEY = re.compile(r"[0-9a-f]{32}")
_SERVER = re.compile(r"[A-Za-z0-9_.-]{1,64}")
PASS_HEADERS = ("Content-Type", "Cache-Control", "Last-Modified", "ETag", "Expires")
# The sandboxed page may not touch cookies or localStorage (it has no origin);
# dynmap reads both while starting, so it gets in-memory stand-ins first.
SANDBOX_SHIM = (
    b"<script>(function(){var c='';try{Object.defineProperty(document,'cookie',{get:function(){return c},"
    b"set:function(v){c=String(v).split(';')[0]},configurable:true})}catch(e){}"
    b"function M(){var d={};return{getItem:function(k){return k in d?d[k]:null},setItem:function(k,v){d[k]=String(v)},"
    b"removeItem:function(k){delete d[k]},clear:function(){d={}},key:function(i){return Object.keys(d)[i]||null},"
    b"get length(){return Object.keys(d).length}}}"
    b"['localStorage','sessionStorage'].forEach(function(n){try{window[n].length}catch(e){"
    b"try{Object.defineProperty(window,n,{value:M(),configurable:true})}catch(f){}}})})();</script>"
)


class MapRoutes:
    """/map/<key>/<server>/… (dynmap proxy) and the map widget data."""

    _map_secret = secrets.token_bytes(32)

    def _map_key(self, session: Session) -> str:
        key = hmac.new(self._map_secret, session.token_hash.encode(), hashlib.sha256).hexdigest()[:32]
        self._map_keys[key] = session.token_hash
        return key

    def _session_for_map_key(self, key: str) -> Session | None:
        """2.12.0-beta.1 (website RouteCall.session_by_key): the signed-in session of a key."""
        token_hash = self._map_keys.get(key)
        return self.store.session_by_hash(token_hash) if token_hash else None

    def dynmap_targets(self) -> dict[str, str]:
        """serverId → dynmap base URL the backend can reach."""
        targets: dict[str, str] = {}
        servers = self.data_servers("dynmap")
        for index, server in enumerate(servers):
            if index == 0 and self.options.dynmap_url:
                targets[server["serverId"]] = self.options.dynmap_url.rstrip("/")
                continue
            info = (self._plugin_reports.get(server["serverId"]) or (0, {}))[1].get("dynmap") or {}
            address = str(server.get("address") or "")
            if not info.get("webServer", True) or not info.get("port") or not address:
                continue
            bind = str(info.get("bind") or "0.0.0.0")
            host = address if bind in {"0.0.0.0", "::", ""} else bind
            try:
                if ipaddress.ip_address(host).version == 6:
                    host = f"[{host}]"
            except ValueError:
                pass
            targets[server["serverId"]] = f"http://{host}:{int(info['port'])}"
        return targets

    def map_available(self) -> bool:
        return bool(self._integrations().get("dynmap")) and (
            bool(self.options.dynmap_url) or any(s.get("address") for s in self.data_servers("dynmap")))

    async def _widget_map(self, session: Session) -> dict[str, Any]:
        info = await self.dynmap_info()  # also refreshes the plugin reports the targets use
        targets = self.dynmap_targets()
        key = self._map_key(session)
        residence_servers = {s["serverId"] for s in self.data_servers("Residence")}
        servers = []
        for entry in info["servers"]:
            dynmap = entry["dynmap"]
            target = targets.get(entry["id"])
            problem = ""
            if dynmap and not dynmap.get("enabled", True):
                problem = "dynmap 已安装但没有启用"
            elif dynmap and not dynmap.get("webServer", True):
                problem = "dynmap 关闭了内置网页服务器（disable-webserver: true），请在 dynmap.url 填写外部网页地址"
            elif target is None:
                problem = "不知道 dynmap 的网页地址：请在 config_MCwebsite.yml 的 dynmap.url 填写"
            servers.append({
                "id": entry["id"], "name": entry["name"], "addons": entry["addons"],
                "residence": entry["id"] in residence_servers,
                "port": dynmap.get("port"), "problem": problem,
                "embed": f"/map/{key}/{entry['id']}/" if target and self.options.dynmap_embed else "",
                # 2.11.0-beta.5: the address the backend reaches dynmap at (usually a LAN one), for this
                # server's OPs only (owners: every server)
                "address": target if target and session.server_op(entry["id"]) else "",
            })
        link = self.options.dynmap_url if not self.options.dynmap_embed else ""
        # 2.8.0: the widget is there even when no server has dynmap; what is wrong with a server
        # is told only to its OPs (players just see that the map is not available)
        op_servers = {s["id"] for s in servers if session.server_op(s["id"])}
        for entry in servers:
            if entry["problem"] and entry["id"] not in op_servers:
                entry["problem"], entry["unavailable"] = "", True
        return {"servers": servers, "link": link, "opServers": sorted(op_servers),
                "opsHints": bool(self.op_server_list(session))}

    async def map_residences(self, request: web.Request) -> web.StreamResponse:
        """GET ?server=<id>: the Residence claims the player owns or is a member of on
        that server (OPs: all of them), for the list under the map."""
        session = await self._refresh_role(self._require(request, player=True))
        server_id = request.query.get("server", "")
        server = next((s for s in self.data_servers("Residence") if s["serverId"] == server_id), None)
        if server is None:
            raise ApiError(404, "这台服务器没有安装 Residence")
        is_op = session.server_op(server_id)   # all claims: OPs of this server only
        data = await self._request(server_id, "web.residences", {"player": session.name, "all": is_op})
        claims = []
        for raw in (data.get("residences") or [])[:500]:
            if not isinstance(raw, dict):
                continue
            claims.append({
                "name": str(raw.get("name", ""))[:64], "owner": str(raw.get("owner", ""))[:32],
                "members": [str(m)[:36] for m in (raw.get("members") or [])][:200],
                "flags": [str(f)[:32] for f in (raw.get("flags") or [])][:100],
                "denied": [str(f)[:32] for f in (raw.get("denied") or [])][:100],   # plugin 2.12.0-beta.3+
                "mine": bool(raw.get("mine")), "member": bool(raw.get("member")),
                "world": str(raw.get("world", ""))[:64], "dimension": str(raw.get("dimension", ""))[:16],
                "min": raw.get("min") if isinstance(raw.get("min"), dict) else None,
                "max": raw.get("max") if isinstance(raw.get("max"), dict) else None,
            })
        claims.sort(key=lambda c: (not c["mine"], not c["member"], c["name"].casefold()))
        return web.json_response({"residences": claims, "total": data.get("total", len(claims)), "all": is_op})

    async def map_preflight(self, request: web.Request) -> web.StreamResponse:
        """CORS preflight of the sandboxed page's XHRs (read-only: GET)."""
        return web.Response(status=204, headers={
            "Access-Control-Allow-Origin": "*", "Access-Control-Allow-Methods": "GET",
            "Access-Control-Allow-Headers": request.headers.get("Access-Control-Request-Headers", "")[:200],
            "Access-Control-Max-Age": "600",
        })

    async def map_proxy(self, request: web.Request) -> web.StreamResponse:
        key = request.match_info["key"]
        server_id = request.match_info["server"]
        if not _KEY.fullmatch(key) or not _SERVER.fullmatch(server_id):
            raise web.HTTPNotFound()
        token_hash = self._map_keys.get(key)
        session = self.store.session_by_hash(token_hash) if token_hash else None
        if session is None or session.guest:
            raise web.HTTPForbidden(text="地图链接已失效，请刷新网页")
        target = self.dynmap_targets().get(server_id)
        if target is None:
            raise web.HTTPNotFound(text="这台服务器没有可用的 dynmap")
        path = request.match_info["path"]
        if ".." in path.split("/") or path.startswith("/"):
            raise web.HTTPNotFound()
        url = f"{target}/{path}"
        if request.query_string:
            url += "?" + request.query_string
        if urlsplit(url).netloc != urlsplit(target).netloc:
            raise web.HTTPNotFound()
        if self._map_http is None or self._map_http.closed:
            self._map_http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30))
        try:
            async with self._map_http.get(url, allow_redirects=False,
                                          headers={"Accept": request.headers.get("Accept", "*/*")}) as upstream:
                if upstream.content_length and upstream.content_length > MAX_MAP_BYTES:
                    raise web.HTTPBadGateway(text="dynmap 回应过大")
                chunks, size = [], 0
                async for chunk in upstream.content.iter_chunked(65_536):
                    size += len(chunk)
                    if size > MAX_MAP_BYTES:
                        raise web.HTTPBadGateway(text="dynmap 回应过大")
                    chunks.append(chunk)
                body = b"".join(chunks)
                headers = {name: upstream.headers[name] for name in PASS_HEADERS if name in upstream.headers}
                status = upstream.status if upstream.status < 300 or upstream.status >= 400 else 502
        except aiohttp.ClientError as error:
            LOGGER.info("转发 dynmap %s 失败：%s", url, error)
            raise web.HTTPBadGateway(text=f"连接 dynmap 失败：{error}") from error
        if headers.get("Content-Type", "").startswith("text/html"):
            lower = body.lower()
            at = lower.find(b"<head>")
            at = at + len(b"<head>") if at >= 0 else 0
            body = body[:at] + SANDBOX_SHIM + body[at:]
        headers.update({
            "Content-Security-Policy": MAP_CSP,
            "X-Frame-Options": "SAMEORIGIN",
            # The sandboxed page has an opaque origin; its XHRs are cross-origin.
            "Access-Control-Allow-Origin": "*",
        })
        return web.Response(body=body, status=status, headers=headers)

    def purge_map_keys(self) -> None:
        for key, token_hash in list(self._map_keys.items()):
            if self.store.session_by_hash(token_hash) is None:
                del self._map_keys[key]

