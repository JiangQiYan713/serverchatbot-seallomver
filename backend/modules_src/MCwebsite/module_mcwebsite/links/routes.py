"""其他功能 (2.11.0): buttons that open a panel inside the server's LAN (a UPS panel, a router …)
through the website, in a new tab.

Owners set each button's LAN address (http / https, IP, port, optional path) and who may use it.
The address never reaches the browser: a button opens /lan/<key>/<slug>/…, where <slug> is a random
name of the button and <key> the visitor's per-session key (the one the map uses; it dies with the
session). The website forwards each request to the panel and the answer back.

* Only addresses inside the LAN are accepted (private, loopback and link-local IPs), so the website
  never becomes a proxy to the internet. https panels with self-signed certificates are accepted
  without checking the certificate (LAN only).
* ``isolate`` (default on): the panel runs like the map, with a CSP ``sandbox`` (its own origin: its
  scripts cannot read this site's cookies or call its API). A panel that needs its own login cookies
  may not work that way; turning ``isolate`` off runs it as part of this site — only for panels
  the owner trusts, because their scripts could then act as the visitor on this website.
* The login cookie of this site is never forwarded; cookies the panel sets are kept under
  /lan/<key>/<slug>/; redirects to the panel's own address are rewritten.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import re
from typing import Any, AsyncIterator
from urllib.parse import urlsplit

import aiohttp
from aiohttp import web

from ..core.http import COOKIE, LOGGER, ApiError
from ..core.records import Session, rank
from ..map.routes import SANDBOX_SHIM

ACCESS = ("player", "op", "owner")
ACCESS_NAMES = {"player": "玩家", "op": "OP", "owner": "owner"}
MAX_LINKS = 30
MAX_REQUEST_BYTES = 16 * 1024 * 1024
MAX_HTML_BYTES = 8 * 1024 * 1024
# 2.11.0-beta.3: the CSP is there for its sandbox only; any source (a panel may load its scripts or
# styles from anywhere, and 'self' does not reliably match inside a sandbox)
LAN_CSP = (
    "default-src * data: blob: 'unsafe-inline' 'unsafe-eval'; frame-ancestors 'self'; "
    "sandbox allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox allow-modals allow-downloads"
)
MAX_CSS_BYTES = 4 * 1024 * 1024
# 2.11.0-beta.3: absolute paths of the panel ("/static/app.css") point at this website's root, so they
# are moved under the button's prefix: in its HTML and CSS here, and in what its scripts request by
# PATH_SHIM (fetch, XHR, WebSocket, EventSource, window.open, history, element URLs)
_HTML_URL = re.compile(rb"""(\s(?:src|href|action|poster|formaction|background|data)\s*=\s*["']?)/(?![/\\])""",
                       re.IGNORECASE)
_CSS_URL = re.compile(rb"""(url\(\s*["']?|@import\s+["'])/(?![/\\])""", re.IGNORECASE)
_HEAD_TAGS = tuple(re.compile(tag, re.IGNORECASE) for tag in
                   (rb"<head(?:\s[^>]*)?>", rb"<html(?:\s[^>]*)?>", rb"<!doctype[^>]*>"))
PATH_SHIM = """<script>(function(){var P=%(prefix)s,I=%(isolate)s,H=location.protocol+'//'+location.host,
WH=(location.protocol==='https:'?'wss:':'ws:')+'//'+location.host;
function f(u){if(u instanceof URL)u=u.href;if(typeof u!=='string')return u;
if(u.charAt(0)==='/'&&u.charAt(1)!=='/'&&u.charCodeAt(1)!==92)return u.indexOf(P)===0?u:P+u.slice(1);
for(var b of[H,WH]){if(u.indexOf(b+'/')===0){var r=u.slice(b.length);return r.indexOf(P)===0?u:b+P+r.slice(1)}}return u}
function same(u){try{return new URL(u,location.href).host===location.host}catch(e){return false}}
var F=window.fetch;if(F)window.fetch=function(i,o){if(typeof i==='string'||i instanceof URL)i=f(i);
else if(i&&i.url){var n=f(i.url);if(n!==i.url)i=new Request(n,i)}
if(I&&same(typeof i==='string'?i:i.url)){o=Object.assign({},o||{});if(!o.credentials)o.credentials='include'}
return F.call(this,i,o)};
var O=XMLHttpRequest.prototype.open;XMLHttpRequest.prototype.open=function(m,u){var a=[].slice.call(arguments);a[1]=f(String(u));
var r=O.apply(this,a);if(I&&same(a[1]))try{this.withCredentials=true}catch(e){}return r};
function wrap(N,opt){var C=window[N];if(!C)return;var W=function(u,p){var x=f(String(u));
if(opt&&I&&same(x))p=Object.assign({withCredentials:true},p||{});return p===undefined?new C(x):new C(x,p)};
W.prototype=C.prototype;['CONNECTING','OPEN','CLOSING','CLOSED'].forEach(function(k){if(k in C)W[k]=C[k]});window[N]=W}
wrap('WebSocket',false);wrap('EventSource',true);
var WO=window.open;window.open=function(){var a=[].slice.call(arguments);if(a.length)a[0]=f(a[0]);return WO.apply(this,a)};
['pushState','replaceState'].forEach(function(k){var h=history[k];history[k]=function(s,t,u){
return u==null?h.call(this,s,t):h.call(this,s,t,f(String(u)))}});
var A={src:1,href:1,action:1,poster:1,formaction:1,data:1,background:1},SA=Element.prototype.setAttribute;
Element.prototype.setAttribute=function(n,v){if(A[String(n).toLowerCase()]&&typeof v==='string')v=f(v);return SA.call(this,n,v)};
[['HTMLImageElement','src'],['HTMLScriptElement','src'],['HTMLLinkElement','href'],['HTMLAnchorElement','href'],
['HTMLFormElement','action'],['HTMLIFrameElement','src'],['HTMLSourceElement','src'],['HTMLMediaElement','src'],
['HTMLAreaElement','href'],['HTMLInputElement','src'],['HTMLButtonElement','formAction'],['HTMLEmbedElement','src'],
['HTMLObjectElement','data']].forEach(function(x){try{var p=window[x[0]].prototype,d=Object.getOwnPropertyDescriptor(p,x[1]);
if(d&&d.set)Object.defineProperty(p,x[1],{get:d.get,set:function(v){d.set.call(this,f(String(v)))},configurable:true,enumerable:d.enumerable})}catch(e){}});
function fix(e){if(!e.getAttribute)return;for(var n in A){var v=e.getAttribute(n);if(v){var w=f(v);if(w!==v)SA.call(e,n,w)}}}
new MutationObserver(function(l){l.forEach(function(m){m.addedNodes.forEach(function(e){if(e.nodeType!==1)return;fix(e);
e.querySelectorAll('[src],[href],[action],[poster],[formaction],[data]').forEach(fix)})})})
.observe(document.documentElement,{childList:true,subtree:true});})();</script>"""
_KEY = re.compile(r"[0-9a-f]{32}")
_SLUG = re.compile(r"[A-Za-z0-9_-]{8,24}")
_PATH = re.compile(r"/[A-Za-z0-9._~!$&'()*+,;=:@%/-]{0,200}")
HOP_BY_HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "trailers",
              "transfer-encoding", "upgrade", "host", "content-length"}
# Never sent on to the panel: this site's own headers, and ones a panel might wrongly trust
DROP_REQUEST = HOP_BY_HOP | {"cookie", "origin", "referer", "accept-encoding", "x-requested-with", "forwarded",
                             "x-real-ip", "cf-connecting-ip", "cf-ipcountry", "cf-ray", "cf-visitor", "true-client-ip"}
DROP_RESPONSE = HOP_BY_HOP | {"set-cookie", "location", "content-security-policy", "x-frame-options",
                              "content-encoding", "strict-transport-security", "access-control-allow-origin",
                              "access-control-allow-credentials"}
_COOKIE_PATH = re.compile(r";\s*path=[^;]*", re.IGNORECASE)
_COOKIE_DOMAIN = re.compile(r";\s*domain=[^;]*", re.IGNORECASE)
_COOKIE_SAMESITE = re.compile(r";\s*(?:samesite=[^;]*|secure)\s*(?=;|$)", re.IGNORECASE)


def lan_address(host: str) -> str:
    """The IP if it is inside a LAN (private / loopback / link-local), else ValueError."""
    try:
        address = ipaddress.ip_address(host.strip().strip("[]"))
    except ValueError:
        raise ValueError("请填写局域网 IP 地址（例如 192.168.1.20），不支持域名") from None
    if getattr(address, "ipv4_mapped", None):
        address = address.ipv4_mapped
    if address.is_unspecified or address.is_multicast or not (
            address.is_private or address.is_loopback or address.is_link_local):
        raise ValueError(f"{address} 不是局域网地址（只能转发到 10.x、172.16–31.x、192.168.x、127.x 等内网地址）")
    return str(address)


def target_origin(link: dict[str, Any]) -> str:
    host = link["host"]
    if ":" in host:
        host = f"[{host}]"
    return f"{link['scheme']}://{host}:{int(link['port'])}"


def rewrite_cookie(value: str, prefix: str, isolate: bool = False) -> str:
    """A panel cookie kept under the button's prefix (never this site's root), without Domain. An
    isolated panel has an opaque origin, so its cookies are SameSite=None (else its requests and its
    login form would go without them)."""
    path = "/"
    match = re.search(r";\s*path=([^;]*)", value, re.IGNORECASE)
    if match and match.group(1).strip().startswith("/"):
        path = match.group(1).strip()
    value = _COOKIE_DOMAIN.sub("", _COOKIE_PATH.sub("", value))
    if isolate:
        value = _COOKIE_SAMESITE.sub("", value) + "; SameSite=None; Secure"
    return f"{value}; Path={prefix.rstrip('/')}{path}"


def rewrite_location(value: str, origin: str, prefix: str) -> str:
    """Redirects to the panel's own address (or an absolute path on it) stay inside the prefix
    (2.11.0-beta.3: /lan/<key>/<slug>/x is the panel's /x)."""
    if value.startswith(origin):
        value = value[len(origin):] or "/"
    elif re.match(r"^[a-z][a-z0-9+.-]*://", value, re.IGNORECASE) or value.startswith("//"):
        return value      # another site: leave it
    if not value.startswith("/"):
        return value      # relative: the browser resolves it inside the prefix already
    return prefix.rstrip("/") + value


def rewrite_html(body: bytes, prefix: str, isolate: bool) -> bytes:
    """Absolute paths in the panel's page moved under the prefix, and the scripts that do the same
    for what the page asks for later (plus, isolated, in-memory cookies and storage)."""
    body = _prefixed(_CSS_URL, _prefixed(_HTML_URL, body, prefix), prefix)
    shim = (PATH_SHIM % {"prefix": json.dumps(prefix), "isolate": "true" if isolate else "false"}).replace("\n", "")
    shim_bytes = shim.encode() + (SANDBOX_SHIM if isolate else b"")
    at = 0
    for tag in _HEAD_TAGS:     # after <head>, else after <html>, else after the doctype
        match = tag.search(body, 0, 4096)
        if match:
            at = match.end()
            break
    return body[:at] + shim_bytes + body[at:]


def rewrite_css(body: bytes, prefix: str) -> bytes:
    return _prefixed(_CSS_URL, body, prefix)


def _prefixed(pattern: re.Pattern[bytes], body: bytes, prefix: str) -> bytes:
    """Each absolute path the pattern finds, moved under the prefix (once)."""
    tail = prefix.encode()[1:]

    def move(match: re.Match[bytes]) -> bytes:
        if body.startswith(tail, match.end()):
            return match.group(0)
        return match.group(1) + prefix.encode()
    return pattern.sub(move, body)


class LinkRoutes:
    """/api/links… (owners), the 其他功能 widget and the /lan/<key>/<slug>/… forwarder."""

    # ------------------------------------------------------------ settings

    @staticmethod
    def link_allowed(session: Session, link: dict[str, Any]) -> bool:
        if session.guest:
            return False
        return rank(session.role) >= rank(link["access"]) if link["access"] in ACCESS else session.owner

    def _link_values(self, data: dict[str, Any]) -> dict[str, Any]:
        label = " ".join(str(data.get("label", "")).split())[:30]
        if not label:
            raise ApiError(400, "请填写按钮名称")
        scheme = str(data.get("scheme", "https")).lower()
        if scheme not in ("http", "https"):
            raise ApiError(400, "协议只能是 http 或 https")
        try:
            host = lan_address(str(data.get("host", "")))
        except ValueError as error:
            raise ApiError(400, str(error)) from error
        port = data.get("port")
        if isinstance(port, str) and port.strip().isdigit():
            port = int(port)
        if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
            raise ApiError(400, "端口是 1–65535 的数字")
        path = str(data.get("path") or "/").strip() or "/"
        if not path.startswith("/"):
            path = "/" + path
        if not _PATH.fullmatch(path) or ".." in path.split("/"):
            raise ApiError(400, "路径只能包含网址里常用的字符，例如 /ups/")
        if not path.endswith("/"):
            path += "/"
        access = str(data.get("access", "player"))
        if access not in ACCESS:
            raise ApiError(400, "谁可以使用：player / op / owner")
        sort = data.get("sort", 0)
        return {"label": label, "description": " ".join(str(data.get("description", "")).split())[:120],
                "scheme": scheme, "host": host, "port": port, "path": path, "access": access,
                "isolate": bool(data.get("isolate", True)),
                "sort": sort if isinstance(sort, int) and not isinstance(sort, bool) else 0}

    def _link_view(self, session: Session, link: dict[str, Any], key: str) -> dict[str, Any]:
        view = {"id": link["id"], "label": link["label"], "description": link["description"],
                "url": f"/lan/{key}/{link['slug']}{link['path']}", "access": link["access"],
                "accessName": ACCESS_NAMES.get(link["access"], link["access"])}
        if session.owner:   # the LAN address: owners only
            view.update(scheme=link["scheme"], host=link["host"], port=link["port"], path=link["path"],
                        isolate=link["isolate"], sort=link["sort"])
        return view

    async def _widget_links(self, session: Session) -> dict[str, Any]:
        key = self._map_key(session)
        links = [self._link_view(session, link, key) for link in self.store.lan_links()
                 if session.owner or self.link_allowed(session, link)]
        return {"links": links, "canEdit": session.owner, "max": MAX_LINKS}

    async def links_create(self, request: web.Request) -> web.StreamResponse:
        session = self._require_owner(await self._refresh_role(self._require(request, player=True)))
        if len(self.store.lan_links()) >= MAX_LINKS:
            raise ApiError(400, f"最多 {MAX_LINKS} 个按钮")
        values = self._link_values(await self._json(request))
        link_id = self.store.save_lan_link(None, values, session.name)
        self.store.audit(session.name, session.role, "links.create", ip=self.client_ip(request),
                         detail={"id": link_id, "label": values["label"], "target": target_origin(values)})
        return web.json_response({"ok": True, "id": link_id})

    def _existing_link(self, request: web.Request) -> dict[str, Any]:
        try:
            link = self.store.lan_link(int(request.match_info["id"]))
        except ValueError:
            link = None
        if link is None:
            raise ApiError(404, "没有这个按钮")
        return link

    async def links_update(self, request: web.Request) -> web.StreamResponse:
        session = self._require_owner(await self._refresh_role(self._require(request, player=True)))
        link = self._existing_link(request)
        values = self._link_values(await self._json(request))
        self.store.save_lan_link(link["id"], values, session.name)
        self.store.audit(session.name, session.role, "links.update", ip=self.client_ip(request),
                         detail={"id": link["id"], "label": values["label"], "target": target_origin(values)})
        return web.json_response({"ok": True, "id": link["id"]})

    async def links_delete(self, request: web.Request) -> web.StreamResponse:
        session = self._require_owner(await self._refresh_role(self._require(request, player=True)))
        link = self._existing_link(request)
        self.store.delete_lan_link(link["id"])
        self.store.audit(session.name, session.role, "links.delete", ip=self.client_ip(request),
                         detail={"id": link["id"], "label": link["label"], "target": target_origin(link)})
        return web.json_response({"ok": True})

    @staticmethod
    def _require_owner(session: Session) -> Session:
        if not session.owner:
            raise ApiError(403, "只有已提权的 owner 可以设置按钮")
        return session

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

    def _lan_target(self, request: web.Request) -> tuple[Session, dict[str, Any], str]:
        key, slug = request.match_info["key"], request.match_info["slug"]
        if not _KEY.fullmatch(key) or not _SLUG.fullmatch(slug):
            raise web.HTTPNotFound()
        token_hash = self._map_keys.get(key)
        session = self.store.session_by_hash(token_hash) if token_hash else None
        if session is None:
            raise web.HTTPForbidden(text="链接已失效：请回到网页刷新后重新点按钮")
        link = self.store.lan_link_by_slug(slug)
        if link is None or not self.link_allowed(session, link):
            raise web.HTTPNotFound(text="没有这个按钮，或者你不能使用它")
        return session, link, f"/lan/{key}/{slug}/"

    async def lan_redirect(self, request: web.Request) -> web.StreamResponse:
        """/lan/<key>/<slug> → …/ so the panel's relative links resolve under it."""
        _session, link, prefix = self._lan_target(request)
        raise web.HTTPFound(prefix.rstrip("/") + link["path"])

    async def lan_proxy(self, request: web.Request) -> web.StreamResponse:
        session, link, prefix = self._lan_target(request)
        tail = request.match_info["path"]
        if ".." in tail.split("/"):
            raise web.HTTPNotFound()
        origin = target_origin(link)
        # 2.11.0-beta.3: /lan/<key>/<slug>/x is the panel's /x (the button's path is only where it opens),
        # so the panel's absolute paths work once moved under the prefix
        url = origin + "/" + tail + (("?" + request.query_string) if request.query_string else "")
        if urlsplit(url).netloc != urlsplit(origin).netloc:
            raise web.HTTPNotFound()
        if request.method == "GET" and "/" + tail == link["path"] and not request.query_string:
            self.store.audit(session.name, session.role, "links.open", ip=self.client_ip(request),
                             detail={"id": link["id"], "label": link["label"]})
        headers = {name: value for name, value in request.headers.items() if name.lower() not in DROP_REQUEST
                   and not name.lower().startswith(("x-forwarded-", "sec-websocket-"))}
        headers["Accept-Encoding"] = "identity"
        cookies = [part.strip() for part in request.headers.get("Cookie", "").split(";")
                   if part.strip() and not part.strip().startswith(COOKIE + "=")]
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
            body = rewrite_html(body, prefix, link["isolate"]) if html else rewrite_css(body, prefix)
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
