"""Security headers, CSRF checks, the visitor's IP behind trusted proxies."""
from __future__ import annotations

import ipaddress

from aiohttp import web

from .http import (
    CSP,
    CSRF_HEADER,
    CSRF_VALUE,
    ApiError,
    Handler,
)


class WebSecurity:
    """Security headers, CSRF checks, the visitor's IP behind trusted proxies."""

    @web.middleware
    async def _security_middleware(self, request: web.Request, handler: Handler) -> web.StreamResponse:
        try:
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                self._check_csrf(request)
            response = await handler(request)
        except ApiError as error:
            response = web.json_response({"error": error.message}, status=error.status)
        except web.HTTPException as error:
            response = error
        headers = response.headers
        headers.setdefault("Content-Security-Policy", CSP)
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("Referrer-Policy", "no-referrer")
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        if request.path.startswith("/api/"):
            headers.setdefault("Cache-Control", "no-store")
        return response

    def _check_csrf(self, request: web.Request) -> None:
        # Cross-site forms cannot set custom headers, and the cookie is
        # SameSite=Strict; the Origin check covers older browsers.
        if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            raise ApiError(403, "请求来源无效")
        origin = request.headers.get("Origin")
        if origin is None:
            return
        allowed_origins = {f"https://{request.host}"}
        if self.options.public_origin:
            allowed_origins.add(self.options.public_origin)
        if origin not in allowed_origins:
            raise ApiError(403, "请求来源无效")

    def client_ip(self, request: web.Request) -> str:
        remote = request.remote or ""
        try:
            address = ipaddress.ip_address(remote)
        except ValueError:
            return remote
        if any(address in network for network in self.options.trusted_proxies):
            forwarded = request.headers.get("CF-Connecting-IP") or (
                request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            )
            try:
                return str(ipaddress.ip_address(forwarded))
            except ValueError:
                pass
        return remote
