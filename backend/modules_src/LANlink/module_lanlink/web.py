"""The website extension of module_LANlink: the 其他功能 widget (``links``), /api/links… (owners) and the
/lan/<key>/<slug>/… forwarder (the URLs module_MCwebsite used)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, AsyncIterator
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web

from .proxy import (ACCESS, ACCESS_NAMES, DROP_REQUEST, DROP_RESPONSE, LAN_CSP, LOGGER, MAX_CSS_BYTES, MAX_HTML_BYTES,
                    MAX_LINKS, MAX_REQUEST_BYTES, _KEY, _PATH, _SLUG, lan_address, rank, rewrite_cookie, rewrite_css,
                    rewrite_html, rewrite_location, target_origin)


class LinksWeb:
    name = "links"
    script = "links.js"
    static_dir = Path(__file__).resolve().parent / "web"
    widgets = [
        {"id": "links", "title": "其他功能", "tier": "player", "extras": ["owner"],
         "description": "打开服主设置的局域网面板（UPS 等），在新标签页里打开",
         "min_w": 3, "min_h": 2, "w": 4, "h": 3,
         "dependencies": {"modules": ["MCwebsite", "LANlink"]}},
    ]

    def __init__(self, module: Any):
        self.module = module
        self._lan_client: aiohttp.ClientSession | None = None
        self.routes = [
            ("POST", r"/api/links", self.links_create),
            ("PUT", r"/api/links/(?P<id>\d+)", self.links_update),
            ("DELETE", r"/api/links/(?P<id>\d+)", self.links_delete),
            ("*", r"/lan/(?P<key>[^/]+)/(?P<slug>[^/]+)", self.lan_redirect),
            ("*", r"/lan/(?P<key>[^/]+)/(?P<slug>[^/]+)/(?P<path>.*)", self.lan_proxy),
        ]

    @property
    def website(self) -> Any:
        return self.module.website()

    @property
    def store(self) -> Any:
        return self.module.store

    def _error(self, status: int, message: str) -> Exception:
        return self.website.Error(status, message)

    async def handle(self, method: str, path: str, viewer: Any, data: dict[str, Any], query: dict[str, str]) -> Any:
        raise self._error(404, "不支持")

    # ------------------------------------------------------------ settings

    @staticmethod
    def link_allowed(viewer: Any, link: dict[str, Any]) -> bool:
        if viewer.guest:
            return False
        return rank(viewer.role) >= rank(link["access"]) if link["access"] in ACCESS else viewer.is_owner

    def _link_values(self, data: dict[str, Any]) -> dict[str, Any]:
        label = " ".join(str(data.get("label", "")).split())[:30]
        if not label:
            raise self._error(400, "请填写按钮名称")
        scheme = str(data.get("scheme", "https")).lower()
        if scheme not in ("http", "https"):
            raise self._error(400, "协议只能是 http 或 https")
        try:
            host = lan_address(str(data.get("host", "")))
        except ValueError as error:
            raise self._error(400, str(error)) from error
        port = data.get("port")
        if isinstance(port, str) and port.strip().isdigit():
            port = int(port)
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise self._error(400, "端口是 1–65535 的数字")
        path = str(data.get("path") or "/").strip() or "/"
        if not path.startswith("/"):
            path = "/" + path
        if not _PATH.fullmatch(path) or ".." in path.split("/"):
            raise self._error(400, "路径只能包含网址里常用的字符，例如 /ups/")
        if not path.endswith("/"):
            path += "/"
        access = str(data.get("access", "player"))
        if access not in ACCESS:
            raise self._error(400, "谁可以使用：player / op / owner")
        sort = data.get("sort", 0)
        return {"label": label, "description": " ".join(str(data.get("description", "")).split())[:120],
                "scheme": scheme, "host": host, "port": port, "path": path, "access": access,
                "isolate": bool(data.get("isolate", True)),
                "sort": sort if isinstance(sort, int) and not isinstance(sort, bool) else 0}

    def _link_view(self, viewer: Any, link: dict[str, Any], key: str) -> dict[str, Any]:
        view = {"id": link["id"], "label": link["label"], "description": link["description"],
                "url": f"/lan/{key}/{link['slug']}{link['path']}", "access": link["access"],
                "accessName": ACCESS_NAMES.get(link["access"], link["access"])}
        if viewer.is_owner:   # the LAN address: owners only
            view.update(scheme=link["scheme"], host=link["host"], port=link["port"], path=link["path"],
                        isolate=link["isolate"], sort=link["sort"])
        return view

    async def widget(self, widget_id: str, viewer: Any) -> dict[str, Any]:
        key = viewer.session_key()
        links = [self._link_view(viewer, link, key) for link in self.store.lan_links()
                 if viewer.is_owner or self.link_allowed(viewer, link)]
        return {"links": links, "canEdit": viewer.is_owner, "max": MAX_LINKS}

    async def links_create(self, request: web.Request, call: Any) -> dict[str, Any]:
        viewer = self._require_owner(await call.viewer(player=True))
        if len(self.store.lan_links()) >= MAX_LINKS:
            raise self._error(400, f"最多 {MAX_LINKS} 个按钮")
        values = self._link_values(await call.json())
        link_id = self.store.save_lan_link(None, values, viewer.name)
        self.website.audit(viewer, "links.create",
                           detail={"id": link_id, "label": values["label"], "target": target_origin(values)})
        return {"ok": True, "id": link_id}

    def _existing_link(self, call: Any) -> dict[str, Any]:
        try:
            link = self.store.lan_link(int(call.match["id"]))
        except ValueError:
            link = None
        if link is None:
            raise self._error(404, "没有这个按钮")
        return link

    async def links_update(self, request: web.Request, call: Any) -> dict[str, Any]:
        viewer = self._require_owner(await call.viewer(player=True))
        link = self._existing_link(call)
        values = self._link_values(await call.json())
        self.store.save_lan_link(link["id"], values, viewer.name)
        self.website.audit(viewer, "links.update",
                           detail={"id": link["id"], "label": values["label"], "target": target_origin(values)})
        return {"ok": True, "id": link["id"]}

    async def links_delete(self, request: web.Request, call: Any) -> dict[str, Any]:
        viewer = self._require_owner(await call.viewer(player=True))
        link = self._existing_link(call)
        self.store.delete_lan_link(link["id"])
        self.website.audit(viewer, "links.delete",
                           detail={"id": link["id"], "label": link["label"], "target": target_origin(link)})
        return {"ok": True}

    def _require_owner(self, viewer: Any) -> Any:
        if not viewer.is_owner:
            raise self._error(403, "只有已提权的 owner 可以设置按钮")
        return viewer

    # ------------------------------------------------------------ forwarding

    def _lan_http(self) -> aiohttp.ClientSession:
        client = getattr(self, "_lan_client", None)
        if client is None or client.closed:
            # ssl=False: LAN panels usually have self-signed certificates
            client = self._lan_client = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=None, connect=10, sock_read=60),
                connector=aiohttp.TCPConnector(ssl=False, limit=50),
                cookie_jar=aiohttp.DummyCookieJar(), auto_decompress=False)
        return client

    async def close_lan(self) -> None:
        client = getattr(self, "_lan_client", None)
        if client is not None and not client.closed:
            await client.close()

    def _lan_target(self, call: Any) -> tuple[Any, dict[str, Any], str]:
        key, slug = call.match["key"], call.match["slug"]
        if not _KEY.fullmatch(key) or not _SLUG.fullmatch(slug):
            raise web.HTTPNotFound()
        session = call.session_by_key(key)
        if session is None:
            raise web.HTTPForbidden(text="链接已失效：请回到网页刷新后重新点按钮")
        link = self.store.lan_link_by_slug(slug)
        if link is None or not self.link_allowed(session, link):
            raise web.HTTPNotFound(text="没有这个按钮，或者你不能使用它")
        return session, link, f"/lan/{key}/{slug}/"

    async def lan_redirect(self, request: web.Request, call: Any) -> web.StreamResponse:
        """/lan/<key>/<slug> → …/ so the panel's relative links resolve under it."""
        _session, link, prefix = self._lan_target(call)
        raise web.HTTPFound(prefix.rstrip("/") + link["path"])

    async def lan_proxy(self, request: web.Request, call: Any) -> web.StreamResponse:
        session, link, prefix = self._lan_target(call)
        tail = call.match["path"]
        if ".." in tail.split("/"):
            raise web.HTTPNotFound()
        origin = target_origin(link)
        # 2.11.0-beta.3: /lan/<key>/<slug>/x is the panel's /x (the button's path is only where it opens),
        # so the panel's absolute paths work once moved under the prefix
        url = origin + "/" + tail + (("?" + request.query_string) if request.query_string else "")
        if urlsplit(url).netloc != urlsplit(origin).netloc:
            raise web.HTTPNotFound()
        if request.method == "GET" and "/" + tail == link["path"] and not request.query_string:
            self.website.audit(session, "links.open", detail={"id": link["id"], "label": link["label"]})
        headers = {name: value for name, value in request.headers.items() if name.lower() not in DROP_REQUEST
                   and not name.lower().startswith(("x-forwarded-", "sec-websocket-"))}
        headers["Accept-Encoding"] = "identity"
        cookies = [part.strip() for part in request.headers.get("Cookie", "").split(";")
                   if part.strip() and not part.strip().startswith(self.website.session_cookie + "=")]
        if cookies:
            headers["Cookie"] = "; ".join(cookies)
        if request.headers.get("Origin"):
            headers["Origin"] = origin
        referer = request.headers.get("Referer", "")
        at = referer.find(prefix)
        if at >= 0:
            headers["Referer"] = origin + "/" + referer[at + len(prefix):]   # some panels check it (CSRF)
        if link["isolate"] and request.method == "OPTIONS" and request.headers.get("Access-Control-Request-Method"):
            return self._lan_preflight(request)
        if request.headers.get("Upgrade", "").lower() == "websocket":
            return await self._lan_websocket(request, url, headers)
        body = await self._lan_body(request)
        try:
            upstream = await self._lan_http().request(request.method, url, headers=headers, data=body,
                                                      allow_redirects=False)
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            LOGGER.info("转发局域网面板 %s 失败：%s", link["label"], error)
            raise web.HTTPBadGateway(text=f"连接“{link['label']}”失败：{error or '超时'}") from error
        try:
            return await self._lan_response(request, upstream, link, origin, prefix)
        finally:
            upstream.release()

    @staticmethod
    def _cors(request: web.Request, headers: Any) -> None:
        """An isolated panel has an opaque origin ("null"): its own requests are cross-origin, with cookies."""
        requested = request.headers.get("Origin")
        headers["Access-Control-Allow-Origin"] = requested or "*"
        if requested:
            headers["Access-Control-Allow-Credentials"] = "true"
            headers["Vary"] = "Origin"

    def _lan_preflight(self, request: web.Request) -> web.StreamResponse:
        headers: dict[str, str] = {"Access-Control-Allow-Methods": request.headers["Access-Control-Request-Method"],
                                   "Access-Control-Max-Age": "600"}
        if request.headers.get("Access-Control-Request-Headers"):
            headers["Access-Control-Allow-Headers"] = request.headers["Access-Control-Request-Headers"]
        self._cors(request, headers)
        return web.Response(status=204, headers=headers)

    async def _lan_body(self, request: web.Request) -> bytes | None:
        if not request.body_exists:
            return None
        chunks, size = [], 0
        async for chunk in request.content.iter_chunked(65_536):
            size += len(chunk)
            if size > MAX_REQUEST_BYTES:
                raise web.HTTPRequestEntityTooLarge(max_size=MAX_REQUEST_BYTES, actual_size=size)
            chunks.append(chunk)
        return b"".join(chunks)

    async def _lan_response(self, request: web.Request, upstream: aiohttp.ClientResponse, link: dict[str, Any],
                            origin: str, prefix: str) -> web.StreamResponse:
        headers = {name: value for name, value in upstream.headers.items() if name.lower() not in DROP_RESPONSE}
        if "Location" in upstream.headers:
            headers["Location"] = rewrite_location(upstream.headers["Location"], origin, prefix)
        if link["isolate"]:
            headers["Content-Security-Policy"] = LAN_CSP
            self._cors(request, headers)
        else:
            for name in ("Content-Security-Policy", "X-Frame-Options"):
                if name in upstream.headers:
                    headers[name] = upstream.headers[name]
        headers["Referrer-Policy"] = "same-origin"   # the key in the URL never leaves this site
        kind = upstream.headers.get("Content-Type", "").split(";")[0].strip().lower()
        css = kind == "text/css" or (urlsplit(str(request.rel_url)).path.endswith(".css") and kind in ("", "text/plain"))
        html = kind in ("text/html", "application/xhtml+xml")
        response: web.StreamResponse
        if html or css:
            body = await self._lan_read(upstream, MAX_HTML_BYTES if html else MAX_CSS_BYTES)
            body = (rewrite_html(body, prefix, link["isolate"], self.website.sandbox_shim) if html
                    else rewrite_css(body, prefix))
            if css and kind != "text/css":
                headers["Content-Type"] = "text/css"
            response = web.Response(body=body, status=upstream.status, headers=headers)
        else:
            response = web.StreamResponse(status=upstream.status, headers=headers)
            if upstream.content_length is not None:
                response.content_length = upstream.content_length
        for value in upstream.headers.getall("Set-Cookie", []):
            response.headers.add("Set-Cookie", rewrite_cookie(value, prefix, link["isolate"]))
        if html or css:
            return response
        await response.prepare(request)
        async for chunk in upstream.content.iter_chunked(65_536):
            await response.write(chunk)
        await response.write_eof()
        return response

    @staticmethod
    async def _lan_read(upstream: aiohttp.ClientResponse, limit: int) -> bytes:
        chunks, size = [], 0
        async for chunk in upstream.content.iter_chunked(65_536):
            size += len(chunk)
            if size > limit:
                raise web.HTTPBadGateway(text="面板的网页过大")
            chunks.append(chunk)
        return b"".join(chunks)

    async def _lan_websocket(self, request: web.Request, url: str, headers: dict[str, str]) -> web.StreamResponse:
        protocols = [p.strip() for p in request.headers.get("Sec-WebSocket-Protocol", "").split(",") if p.strip()]
        ws_url = "ws" + url[len("http"):]   # http → ws, https → wss
        try:
            upstream = await self._lan_http().ws_connect(ws_url, headers=headers, protocols=protocols, heartbeat=30)
        except (aiohttp.ClientError, asyncio.TimeoutError) as error:
            raise web.HTTPBadGateway(text=f"连接面板的 WebSocket 失败：{error or '超时'}") from error
        client = web.WebSocketResponse(protocols=[upstream.protocol] if upstream.protocol else (), heartbeat=30)
        await client.prepare(request)

        async def pump(source: AsyncIterator[aiohttp.WSMessage], sink: Any) -> None:
            async for message in source:
                if message.type == aiohttp.WSMsgType.TEXT:
                    await sink.send_str(message.data)
                elif message.type == aiohttp.WSMsgType.BINARY:
                    await sink.send_bytes(message.data)
                else:
                    break

        tasks = [asyncio.ensure_future(pump(client, upstream)), asyncio.ensure_future(pump(upstream, client))]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await upstream.close()
            await client.close()
        return client
