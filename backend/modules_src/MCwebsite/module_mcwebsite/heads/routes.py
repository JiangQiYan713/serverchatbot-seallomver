"""GET /api/head/{name}: a player's head (64×64 PNG) from their skin.

Where the skin comes from, in order: the texture the player's server last
reported (chat events, web.player of an online player), the skin the player
uses on this website, a Mojang lookup by name, else a default Steve head.
Heads are cached for a day (an hour for the default one)."""
from __future__ import annotations

import base64
import io
import json
import re
import time
from urllib.parse import quote

from aiohttp import web

from ..core.http import LOGGER, PLAYER_NAME, ApiError

_TEXTURE = re.compile(r"^https?://textures\.minecraft\.net/texture/([0-9a-fA-F]{16,128})$")
SIZE = 64
FRESH_SECONDS = 86400
DEFAULT_FRESH_SECONDS = 3600


def render_head(skin_png: bytes) -> bytes:
    from PIL import Image

    with Image.open(io.BytesIO(skin_png)) as source:
        if source.width < 48 or source.height < 16 or source.width > 1024 or source.height > 1024:
            raise ValueError("皮肤图片尺寸无效")
        rgba = source.convert("RGBA")
    face = rgba.crop((8, 8, 16, 16))
    face.alpha_composite(rgba.crop((40, 8, 48, 16)))
    out = io.BytesIO()
    face.resize((SIZE, SIZE), Image.Resampling.NEAREST).save(out, "PNG", optimize=True)
    return out.getvalue()


def render_body(skin_png: bytes) -> bytes:
    """The front of the whole skin (16×32 pixels → 128×256), for profiles."""
    from PIL import Image

    with Image.open(io.BytesIO(skin_png)) as source:
        if source.width != 64 or source.height not in (32, 64):
            raise ValueError("皮肤图片尺寸无效")
        skin = source.convert("RGBA")
    modern = skin.height == 64
    out = Image.new("RGBA", (16, 32), (0, 0, 0, 0))

    def part(box, at, overlay=None, mirror=False):
        piece = skin.crop(box)
        if overlay and modern:
            piece.alpha_composite(skin.crop(overlay))
        if mirror:
            piece = piece.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        out.alpha_composite(piece, at)

    part((8, 8, 16, 16), (4, 0), (40, 8, 48, 16))                          # head + hat
    part((20, 20, 28, 32), (4, 8), (20, 36, 28, 48))                       # body + jacket
    part((44, 20, 48, 32), (0, 8), (44, 36, 48, 48))                       # right arm
    if modern:
        part((36, 52, 40, 64), (12, 8), (52, 52, 56, 64))                  # left arm
        part((20, 52, 24, 64), (8, 20), (4, 52, 8, 64))                    # left leg
    else:
        part((44, 20, 48, 32), (12, 8), mirror=True)
        part((4, 20, 8, 32), (8, 20), mirror=True)
    part((4, 20, 8, 32), (4, 20), (4, 36, 8, 48))                          # right leg
    data = io.BytesIO()
    out.resize((128, 256), Image.Resampling.NEAREST).save(data, "PNG", optimize=True)
    return data.getvalue()


def default_head() -> bytes:
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (8, 8), (176, 128, 96, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 7, 1), fill=(62, 39, 28, 255))
    draw.point((0, 2), fill=(62, 39, 28, 255))
    draw.point((7, 2), fill=(62, 39, 28, 255))
    draw.rectangle((1, 3, 2, 3), fill=(255, 255, 255, 255))
    draw.rectangle((5, 3, 6, 3), fill=(255, 255, 255, 255))
    draw.point((2, 3), fill=(55, 78, 173, 255))
    draw.point((5, 3), fill=(55, 78, 173, 255))
    draw.rectangle((3, 4, 4, 5), fill=(139, 91, 70, 255))
    draw.rectangle((2, 6, 5, 6), fill=(77, 45, 35, 255))
    out = io.BytesIO()
    image.resize((SIZE, SIZE), Image.Resampling.NEAREST).save(out, "PNG", optimize=True)
    return out.getvalue()


def texture_hash(url: str) -> str:
    match = _TEXTURE.match(url.strip()) if isinstance(url, str) else None
    return match.group(1).lower() if match else ""


class HeadRoutes:
    def remember_skin_texture(self, name: str, url: str) -> None:
        """A server told us the skin texture a player uses (chat event, web.player)."""
        hashed = texture_hash(url)
        if hashed and PLAYER_NAME.fullmatch(name or ""):
            self.store.remember_texture(name, hashed)

    async def player_head(self, request: web.Request) -> web.StreamResponse:
        self._require(request)
        name = request.match_info["name"].removesuffix(".png")
        if not PLAYER_NAME.fullmatch(name):
            raise ApiError(400, "玩家名无效")
        if request.query.get("skin") == "1":     # the skin texture itself (for 3D views such as {{skin_3D}})
            png = await self.skin_texture(name)
            if png is None:
                raise ApiError(404, "这个玩家没有可用的皮肤")
            return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "private, max-age=3600"})
        png = await (self.body_png(name) if request.query.get("body") == "1" else self.head_png(name))
        return web.Response(body=png, content_type="image/png", headers={"Cache-Control": "private, max-age=3600"})

    async def head_png(self, name: str) -> bytes:
        cached = self.store.head(name)
        wanted = self.store.known_texture(name)
        if cached is not None:
            png, texture, fetched = cached
            age = time.time() - fetched
            if (texture == wanted or not wanted) and age < (FRESH_SECONDS if texture else DEFAULT_FRESH_SECONDS):
                return png
        png, texture = await self._fetch_head(name, wanted)
        self.store.save_head(name, png, texture)
        return png

    async def body_png(self, name: str) -> bytes:
        """The front of the player's whole skin (``?body=1``), cached like heads."""
        key = name + "#body"
        cached = self.store.head(key)
        wanted = self.store.known_texture(name)
        if cached is not None and (cached[1] == wanted or not wanted) and time.time() - cached[2] < FRESH_SECONDS:
            return cached[0]
        skin, texture = await self._skin_of(name, wanted)
        try:
            png = render_body(skin) if skin else default_head()
        except ValueError:
            png, texture = default_head(), ""
        self.store.save_head(key, png, texture)
        return png

    async def skin_texture(self, name: str) -> bytes | None:
        """The player's skin PNG (64×64 or legacy 64×32), cached like heads; None: none found."""
        key = name + "#skin"
        cached = self.store.head(key)
        wanted = self.store.known_texture(name)
        if cached is not None and (cached[1] == wanted or not wanted) and time.time() - cached[2] < FRESH_SECONDS:
            return cached[0] or None
        skin, texture = await self._skin_of(name, wanted)
        self.store.save_head(key, skin or b"", texture)
        return skin

    async def _skin_of(self, name: str, texture: str) -> tuple[bytes | None, str]:
        if texture:
            skin = await self._download(f"https://textures.minecraft.net/texture/{texture}")
            if skin is not None:
                return skin, texture
        active = self.store.active_skin(name)
        if active is not None:
            return active[1], "site:" + str(active[0])
        mojang = await self._mojang_texture(name)
        if mojang:
            skin = await self._download(f"https://textures.minecraft.net/texture/{mojang}")
            if skin is not None:
                return skin, mojang
        return None, ""

    async def _fetch_head(self, name: str, texture: str) -> tuple[bytes, str]:
        if texture:
            skin = await self._download(f"https://textures.minecraft.net/texture/{texture}")
            if skin is not None:
                try:
                    return render_head(skin), texture
                except ValueError:
                    pass
        active = self.store.active_skin(name)
        if active is not None:
            try:
                return render_head(active[1]), "site:" + str(active[0])
            except ValueError:
                pass
        mojang = await self._mojang_texture(name)
        if mojang:
            skin = await self._download(f"https://textures.minecraft.net/texture/{mojang}")
            if skin is not None:
                try:
                    return render_head(skin), mojang
                except ValueError:
                    pass
        return default_head(), ""

    async def _download(self, url: str, limit: int = 65_536) -> bytes | None:
        async def fetch(session):
            async with session.get(url) as response:
                if response.status != 200:
                    return None
                data = await response.content.read(limit + 1)
                return data if len(data) <= limit else None

        try:
            return await self.http.request(fetch)
        except Exception as error:   # noqa: BLE001 - network
            LOGGER.debug("下载 %s 失败：%s", url, error)
            return None

    async def _mojang_texture(self, name: str) -> str:
        raw = await self._download("https://api.mojang.com/users/profiles/minecraft/" + quote(name, safe=""), 4096)
        try:
            uuid = str(json.loads(raw or b"{}").get("id", ""))
        except ValueError:
            return ""
        if not re.fullmatch(r"[0-9a-fA-F]{32}", uuid):
            return ""
        raw = await self._download(f"https://sessionserver.mojang.com/session/minecraft/profile/{uuid}?unsigned=true",
                                   16384)
        try:
            for item in json.loads(raw or b"{}").get("properties", []):
                if item.get("name") == "textures":
                    data = json.loads(base64.b64decode(item["value"]))
                    return texture_hash(data["textures"]["SKIN"]["url"])
        except (ValueError, KeyError, TypeError):
            return ""
        return ""
