"""Security headers, CSRF checks, the visitor's IP behind trusted proxies.

Reverse proxies work without settings: requests from this machine (Caddy /
nginx on the same host) and from Cloudflare are trusted to forward the
visitor's host and IP; other proxies are listed in ``server.trusted_proxies``.
"""
from __future__ import annotations

import ipaddress
import re

from aiohttp import web

from .http import (
    LOGGER,
    CSP,
    CSRF_HEADER,
    CSRF_VALUE,
    ApiError,
    Handler,
)


# https://www.cloudflare.com/ips/ (checked 2026-12-10)
CLOUDFLARE = tuple(ipaddress.ip_network(net) for net in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18",
    "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17",
    "162.158.0.0/15", "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32",
    "2a06:98c0::/29", "2c0f:f248::/32",
))
LOOPBACK = (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128"))
_HOST = re.compile(r"[A-Za-z0-9.\-]{1,253}(:\d{1,5})?|\[[0-9A-Fa-f:.]{2,45}\](:\d{1,5})?")
_FORWARDED_HOST = re.compile(r'(?:^|[;,\s])host="?([^";,\s]+)"?', re.IGNORECASE)


def _address(value: str | None):
    try:
        return ipaddress.ip_address(str(value or "").strip())
    except ValueError:
        return None


def _in(address, networks) -> bool:
    if address is None:
        return False
    if getattr(address, "ipv4_mapped", None):
        address = address.ipv4_mapped
    return any(address in network for network in networks)


class WebSecurity:
    """Security headers, CSRF checks, the visitor's IP behind trusted proxies."""

    @web.middleware
    async def _security_middleware(self, request: web.Request, handler: Handler) -> web.StreamResponse:
        # /lan/…: a LAN panel forwarded as it is (links/routes.py), with its own forms and headers;
        # it is reached with a per-session key in the URL, and this site's cookie is SameSite=Strict
        panel = request.path.startswith("/lan/")
        try:
            if request.method not in {"GET", "HEAD", "OPTIONS"} and not panel:
                self._check_csrf(request)
            response = await handler(request)
        except ApiError as error:
            response = web.json_response({"error": error.message}, status=error.status)
        except web.HTTPException as error:
            response = error
        headers = response.headers
        if panel:   # 2.11.0-beta.3: no nosniff: embedded panels often send scripts and styles as text/plain
            headers.setdefault("Referrer-Policy", "no-referrer")
            return response
        headers.setdefault("Content-Security-Policy", self._csp())
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("Referrer-Policy", "no-referrer")
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        if request.path.startswith("/api/"):
            headers.setdefault("Cache-Control", "no-store")
        return response

    def _csp(self) -> str:
        """CSP; 2.11.0-beta.12: with login.external_captcha, the provider's script and frame are allowed."""
        provider = getattr(self.options, "external_captcha", "")
        if not provider:
            return CSP
        from ..auth.captcha import SOURCES
        sources = SOURCES[provider]
        return (CSP.replace("script-src 'self'", "script-src 'self' " + " ".join(sources["script"]))
                + "; frame-src " + " ".join(sources["frame"]))

    def _trusted_proxy(self, address) -> bool:
        """This machine (a local Caddy / nginx) or a proxy listed in server.trusted_proxies."""
        return _in(address, LOOPBACK) or _in(address, self.options.trusted_proxies)

    def _allowed_origins(self, request: web.Request) -> set[str]:
        allowed = {f"https://{request.host}"}
        if self.options.public_origin:
            allowed.add(self.options.public_origin)
        remote = _address(request.remote)
        if self._trusted_proxy(remote) or _in(remote, CLOUDFLARE):
            # the host the visitor typed, as the reverse proxy forwards it (Caddy, nginx, Cloudflare)
            candidates = [request.headers.get("X-Forwarded-Host", "").split(",")[0].strip()]
            candidates += _FORWARDED_HOST.findall(request.headers.get("Forwarded", ""))[:1]
            for host in candidates:
                if host and _HOST.fullmatch(host):
                    allowed.add(f"https://{host}")
                    if host.endswith(":443"):
                        allowed.add(f"https://{host[:-4]}")
        return allowed

    def _check_csrf(self, request: web.Request) -> None:
        # Cross-site forms cannot set custom headers, and the cookie is
        # SameSite=Strict; the Origin check covers older browsers.
        if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            raise ApiError(403, "请求来源无效（缺少网页请求标记，可能被代理删掉了请求头）")
        origin = request.headers.get("Origin")
        if origin is None:
            return
        allowed = self._allowed_origins(request)
        if origin not in allowed:
            warned = self.__dict__.setdefault("_origin_warned", set())
            if origin not in warned and len(warned) < 100:   # each origin logged once
                warned.add(origin)
                LOGGER.warning("拒绝来源 %s 的网页请求（允许：%s，来自 %s）。经反向代理访问时请让代理保留 Host 或带上 "
                               "X-Forwarded-Host；代理不在本机时把它的 IP 填进 server.trusted_proxies，或填写 server.public_url",
                               origin, "、".join(sorted(allowed)), request.remote)
            raise ApiError(403, f"请求来源无效：浏览器地址是 {origin}，网页只接受 {'、'.join(sorted(allowed))}"
                                "（请联系服主检查反向代理设置）")

    def client_ip(self, request: web.Request) -> str:
        """The visitor's IP: X-Forwarded-For is read from the right, skipping trusted proxies (so a
        visitor cannot forge it); CF-Connecting-IP only when the request really came from Cloudflare."""
        remote = _address(request.remote)
        if remote is None:
            return request.remote or ""
        current = remote
        if self._trusted_proxy(remote):
            hops = [_address(part) for part in request.headers.get("X-Forwarded-For", "").split(",")]
            for hop in reversed([h for h in hops if h is not None]):
                current = hop
                if not self._trusted_proxy(hop):
                    break
        if _in(current, CLOUDFLARE):
            visitor = _address(request.headers.get("CF-Connecting-IP"))
            if visitor is not None:
                return str(visitor)
        return str(current)
