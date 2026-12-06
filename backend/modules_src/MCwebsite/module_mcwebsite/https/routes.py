"""/api/admin/https: the owner changes how the site gets its certificate."""
from __future__ import annotations

from aiohttp import web

from ..core.http import LOGGER, ApiError
from .editor import HttpsEditError


class HttpsRoutes:
    https_admin = None  # the module: https_settings() / apply_https(data)

    async def _https_owner(self, request: web.Request):
        session = await self._refresh_role(self._require(request, player=True))
        if session.role != "owner":
            raise ApiError(403, "只有 owner 可以修改 HTTPS 证书设置")
        if self.https_admin is None:
            raise ApiError(503, "HTTPS 设置暂不可用")
        return session

    async def get_https(self, request: web.Request) -> web.StreamResponse:
        await self._https_owner(request)
        return web.json_response(self.https_admin.https_settings())

    async def put_https(self, request: web.Request) -> web.StreamResponse:
        session = await self._https_owner(request)
        data = await self._json(request)
        try:
            result = await self.https_admin.apply_https(data)
        except HttpsEditError as error:
            raise ApiError(400, str(error)) from error
        self.store.audit(session.name, session.role, "https.change", ip=self.client_ip(request),
                         detail={"mode": result["mode"], "hostnames": result["hostnames"]})
        LOGGER.info("%s 在网页修改了 HTTPS 证书设置：%s", session.name, result["mode"])
        return web.json_response(result)
