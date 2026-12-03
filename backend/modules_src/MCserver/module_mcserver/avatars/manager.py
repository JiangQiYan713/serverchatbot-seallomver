from __future__ import annotations

import asyncio
import base64
import io
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from datetime import time as datetime_time
from pathlib import Path
from urllib.parse import quote, urlparse

import aiohttp
from nio import AsyncClient, UploadResponse
from PIL import Image, ImageDraw

from app.database import Database, PlayerAvatar
from app.network import RouteSessions, read_limited

LOGGER = logging.getLogger("matrix_bridge.avatars")
PLAYER_ID_PATTERN = re.compile(r"[A-Za-z0-9_]{1,16}")
TEXTURE_PATH_PATTERN = re.compile(r"/texture/([0-9a-fA-F]{32,128})")
BEIJING = timezone(timedelta(hours=8), name="Asia/Shanghai")
MAX_SKIN_BYTES = 1_048_576
AVATAR_SIZE = 32
# A name Mojang does not know (offline-mode player) is not asked again sooner.
FAILURE_RETRY = timedelta(hours=6)


def texture_hash_from_url(url: object) -> str | None:
    """The texture hash of a textures.minecraft.net skin URL, else None."""
    if not isinstance(url, str) or len(url) > 300:
        return None
    parsed = urlparse(url)
    match = TEXTURE_PATH_PATTERN.fullmatch(parsed.path)
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname != "textures.minecraft.net"
        or match is None
        or parsed.query
        or parsed.fragment
    ):
        return None
    return match.group(1).casefold()


def _retry_due(record: PlayerAvatar, now: datetime | None = None) -> bool:
    if not record.last_attempt:
        return True
    try:
        attempted = datetime.fromisoformat(record.last_attempt)
    except ValueError:
        return True
    return (now or datetime.now(timezone.utc)) - attempted >= FAILURE_RETRY


class AvatarManager:
    def __init__(
        self,
        database: Database,
        matrix_client: AsyncClient,
        avatar_directory: Path,
        lookup_timeout_seconds: int,
        sessions: RouteSessions | None = None,
    ) -> None:
        self.database = database
        self.matrix_client = matrix_client
        self.avatar_directory = avatar_directory
        self.lookup_timeout_seconds = lookup_timeout_seconds
        self.default_mxc_uri = database.get_setting("avatar_default_mxc")
        # Mojang / texture requests follow the route chosen by the route
        # monitor (direct or a local proxy) and fall back to the others.
        self._sessions = sessions or RouteSessions(
            None, timeout_seconds=lookup_timeout_seconds, user_agent="MatrixChatBridge"
        )
        self._started = False
        self._refresh_tasks: dict[str, asyncio.Task[None]] = {}
        self._weekly_task: asyncio.Task[None] | None = None
        self._default_upload_task: asyncio.Task[None] | None = None
        self._refresh_semaphore = asyncio.Semaphore(4)

    async def start(self) -> None:
        self.avatar_directory.mkdir(parents=True, exist_ok=True)
        self._started = True
        await self._ensure_default_avatar()
        self._weekly_task = asyncio.create_task(
            self._weekly_refresh_loop(), name="weekly-player-avatar-refresh"
        )

    async def close(self) -> None:
        if self._weekly_task is not None:
            self._weekly_task.cancel()
        if self._default_upload_task is not None:
            self._default_upload_task.cancel()
        for task in self._refresh_tasks.values():
            task.cancel()
        tasks = [
            task
            for task in [
                self._weekly_task,
                self._default_upload_task,
                *self._refresh_tasks.values(),
            ]
            if task is not None
        ]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._refresh_tasks.clear()
        self._started = False
        await self._sessions.close()

    def avatar_for(self, player_id: str, skin_url: str | None = None) -> str | None:
        """Avatar for a player, in this order of preference:

        1. the skin texture the server reports (SkinsRestorer, or the
           profile of an online-mode server),
        2. the premium (Mojang) skin of the same name,
        3. the default Steve head.

        Returns what is cached now; a missing or changed skin is fetched in
        the background and used from the next message on.
        """
        if not self.default_mxc_uri and (
            self._default_upload_task is None or self._default_upload_task.done()
        ):
            self._default_upload_task = asyncio.create_task(
                self._ensure_default_avatar(), name="default-player-avatar-upload"
            )
        record = self.database.get_player_avatar(player_id)
        cached = record.mxc_uri if record and record.mxc_uri else None
        texture_hash = texture_hash_from_url(skin_url)
        if texture_hash is not None:
            if record is not None and record.texture_hash == texture_hash and cached:
                return cached
            reused = self.database.find_avatar_by_texture(texture_hash)
            if reused is not None and reused.mxc_uri:
                self.database.save_player_avatar(
                    player_id, (record.mojang_uuid or "") if record else "",
                    texture_hash, reused.local_path or "", reused.mxc_uri, source="server",
                )
                return reused.mxc_uri
            self.schedule_refresh(player_id, texture_hash)
            return cached or self.default_mxc_uri
        if record is not None and record.source == "server" and cached:
            return cached  # the server's skin is known; Mojang is not asked
        if record is None or (
            _retry_due(record) if record.refresh_failed else not cached
        ):
            self.schedule_refresh(player_id)
        return cached or self.default_mxc_uri

    def schedule_refresh(self, player_id: str, texture_hash: str | None = None) -> None:
        normalized = player_id.casefold()
        key = f"{normalized}:{texture_hash or 'mojang'}"
        current = self._refresh_tasks.get(key)
        if current is not None and not current.done():
            return
        coroutine = (
            self._refresh_from_texture(player_id, texture_hash)
            if texture_hash is not None
            else self._refresh_player(player_id)
        )
        task = asyncio.create_task(coroutine, name=f"player-avatar-{key}")
        self._refresh_tasks[key] = task
        task.add_done_callback(
            lambda completed, key=key: self._forget_refresh_task(key, completed)
        )

    async def _ensure_default_avatar(self) -> None:
        path = self.avatar_directory / "default-steve.png"
        if not path.is_file():
            png = await asyncio.to_thread(default_steve_head_png)
            await asyncio.to_thread(path.write_bytes, png)
        else:
            png = await asyncio.to_thread(path.read_bytes)
        if self.default_mxc_uri:
            return
        try:
            self.default_mxc_uri = await self._upload_png(png, path.name)
        except Exception:
            LOGGER.exception("上传默认 Steve 头像失败；稍后玩家事件会继续尝试")
            return
        self.database.set_setting("avatar_default_mxc", self.default_mxc_uri)
        LOGGER.info("默认 Steve 头像已上传到 Matrix 媒体库")

    def _forget_refresh_task(
        self, key: str, completed: asyncio.Task[None]
    ) -> None:
        if self._refresh_tasks.get(key) is completed:
            self._refresh_tasks.pop(key, None)

    async def _refresh_from_texture(self, player_id: str, texture_hash: str) -> None:
        """Builds the avatar from the skin texture the server reported."""
        if not self._started:
            return
        async with self._refresh_semaphore:
            try:
                skin_png = await self._get_bytes(
                    f"https://textures.minecraft.net/texture/{texture_hash}"
                )
                avatar_png = await asyncio.to_thread(render_head_png, skin_png)
                path = self.avatar_directory / f"{texture_hash}.png"
                await asyncio.to_thread(_atomic_write, path, avatar_png)
                mxc_uri = await self._upload_png(avatar_png, f"minecraft-{player_id}.png")
                previous = self.database.get_player_avatar(player_id)
                self.database.save_player_avatar(
                    player_id,
                    (previous.mojang_uuid or "") if previous else "",
                    texture_hash,
                    str(path),
                    mxc_uri,
                    source="server",
                )
                LOGGER.info("玩家 %s 的头像已按服务器皮肤更新", player_id)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                LOGGER.warning("下载玩家 %s 的服务器皮肤失败：%s", player_id, error)

    async def _refresh_player(self, player_id: str) -> None:
        if not self._started:
            return
        async with self._refresh_semaphore:
            try:
                mojang_uuid, texture_hash, skin_png = await self._fetch_skin(player_id)
                avatar_png = await asyncio.to_thread(render_head_png, skin_png)
                path = self.avatar_directory / f"{texture_hash.casefold()}.png"
                await asyncio.to_thread(_atomic_write, path, avatar_png)

                previous = self.database.get_player_avatar(player_id)
                if (
                    previous is not None
                    and previous.texture_hash == texture_hash
                    and previous.mxc_uri
                ):
                    mxc_uri = previous.mxc_uri
                else:
                    mxc_uri = await self._upload_png(
                        avatar_png, f"minecraft-{player_id}.png"
                    )
                self.database.save_player_avatar(
                    player_id,
                    mojang_uuid,
                    texture_hash,
                    str(path),
                    mxc_uri,
                )
                LOGGER.info("玩家 %s 的头像已按正版皮肤更新", player_id)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                self.database.mark_player_avatar_failure(player_id)
                LOGGER.warning(
                    "获取玩家 %s 的正版皮肤失败（%s），使用默认 Steve 头像", player_id, error
                )

    async def _fetch_skin(self, player_id: str) -> tuple[str, str, bytes]:
        if not PLAYER_ID_PATTERN.fullmatch(player_id):
            raise ValueError("玩家 ID 不是可查询的正版用户名格式")

        profile_url = (
            "https://api.mojang.com/users/profiles/minecraft/"
            + quote(player_id, safe="")
        )
        profile = await self._get_json(profile_url)
        mojang_uuid = str(profile.get("id", ""))
        if not re.fullmatch(r"[0-9a-fA-F]{32}", mojang_uuid):
            raise ValueError("Mojang 没有返回有效 UUID")

        session_url = (
            "https://sessionserver.mojang.com/session/minecraft/profile/"
            f"{mojang_uuid}?unsigned=true"
        )
        session_profile = await self._get_json(session_url)
        properties = session_profile.get("properties", [])
        encoded_texture = next(
            (
                item.get("value")
                for item in properties
                if isinstance(item, dict)
                and item.get("name") == "textures"
                and isinstance(item.get("value"), str)
            ),
            None,
        )
        if not encoded_texture:
            raise ValueError("Mojang profile 没有皮肤纹理")
        try:
            texture_data = json.loads(base64.b64decode(encoded_texture))
            skin_url = texture_data["textures"]["SKIN"]["url"]
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            raise ValueError("Mojang 皮肤纹理数据无效") from error

        texture_hash = texture_hash_from_url(skin_url)
        if texture_hash is None:
            raise ValueError("Mojang 返回了不受信任的皮肤地址")
        trusted_skin_url = f"https://textures.minecraft.net/texture/{texture_hash}"
        skin_png = await self._get_bytes(trusted_skin_url)
        return mojang_uuid.casefold(), texture_hash, skin_png

    async def _get_json(self, url: str) -> dict[str, object]:
        async def fetch(session: aiohttp.ClientSession) -> dict[str, object]:
            async with session.get(url, allow_redirects=False) as response:
                if response.status in {204, 404}:
                    raise RuntimeError("没有这个正版账号")
                if response.status != 200:
                    raise RuntimeError(f"HTTP {response.status}")
                if response.content_length and response.content_length > 131_072:
                    raise ValueError("Mojang JSON 响应过大")
                data = await response.json(content_type=None)
                if not isinstance(data, dict):
                    raise ValueError("Mojang JSON 响应格式无效")
                return data

        return await self._sessions.request(fetch)

    async def _get_bytes(self, url: str) -> bytes:
        async def fetch(session: aiohttp.ClientSession) -> bytes:
            async with session.get(url, allow_redirects=False) as response:
                if response.status != 200:
                    raise RuntimeError(f"皮肤下载 HTTP {response.status}")
                if response.content_length and response.content_length > MAX_SKIN_BYTES:
                    raise ValueError("皮肤文件过大")
                data = await read_limited(response, MAX_SKIN_BYTES)
                if data is None:
                    raise ValueError("皮肤文件过大")
                return data

        return await self._sessions.request(fetch)

    async def _upload_png(self, png: bytes, filename: str) -> str:
        response, _ = await asyncio.wait_for(
            self.matrix_client.upload(
                io.BytesIO(png),
                content_type="image/png",
                filename=filename,
                filesize=len(png),
            ),
            timeout=self.lookup_timeout_seconds,
        )
        if not isinstance(response, UploadResponse):
            raise RuntimeError(f"Matrix 头像上传失败: {response}")
        return response.content_uri

    async def _weekly_refresh_loop(self) -> None:
        try:
            while True:
                delay = seconds_until_next_sunday_midnight()
                LOGGER.info("下一次玩家头像库刷新将在 %.0f 秒后开始", delay)
                await asyncio.sleep(delay)
                await self._refresh_all_cached_players()
        except asyncio.CancelledError:
            raise

    async def _refresh_all_cached_players(self) -> None:
        records = self.database.all_player_avatars()
        LOGGER.info("开始每周玩家头像库刷新，共 %d 名玩家", len(records))
        for record in records:
            # Skins reported by the server refresh whenever the plugin sends
            # a different texture; only name lookups are repeated here.
            if record.source != "server":
                await self._refresh_player(record.player_id)
        self.database.set_setting(
            "avatar_last_weekly_refresh",
            datetime.now(BEIJING).isoformat(),
        )
        LOGGER.info("每周玩家头像库刷新完成")


def seconds_until_next_sunday_midnight(now: datetime | None = None) -> float:
    current = now.astimezone(BEIJING) if now else datetime.now(BEIJING)
    days_ahead = (6 - current.weekday()) % 7
    target_date = current.date() + timedelta(days=days_ahead)
    target = datetime.combine(target_date, datetime_time.min, tzinfo=BEIJING)
    if target <= current:
        target += timedelta(days=7)
    return max(1.0, (target - current).total_seconds())


def render_head_png(skin_png: bytes) -> bytes:
    with Image.open(io.BytesIO(skin_png)) as source:
        if source.width < 48 or source.height < 16:
            raise ValueError("皮肤图片尺寸无效")
        if source.width > 1024 or source.height > 1024:
            raise ValueError("皮肤图片尺寸过大")
        source.load()
        rgba = source.convert("RGBA")
        face = rgba.crop((8, 8, 16, 16))
        outer = rgba.crop((40, 8, 48, 16))
        face.alpha_composite(outer)
        head = face.resize((AVATAR_SIZE, AVATAR_SIZE), Image.Resampling.NEAREST)
        output = io.BytesIO()
        head.save(output, format="PNG", optimize=True)
        return output.getvalue()


def default_steve_head_png() -> bytes:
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
    image = image.resize((AVATAR_SIZE, AVATAR_SIZE), Image.Resampling.NEAREST)
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def _atomic_write(path: Path, data: bytes) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(path)
