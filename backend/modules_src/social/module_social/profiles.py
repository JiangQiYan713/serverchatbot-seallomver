"""个人主页: Markdown with variables, gender / status, attachments.

Variables are written ``{{名称 参数}}`` in the Markdown; the browser draws
them, this file supplies their values:

    {{name}} {{status}} {{gender}} {{birthday}}         the profile's own fields
    {{jcoin}} {{jcoin.top}} {{jcoin.name}}              balance, rank, coin name (module_jcoin)
    {{team}} {{team.level}}                             the player's team
    {{followers}} {{following}} {{friends}}             counts
    {{online}}                                          where the player is online now
    {{papi %player_level% server=ID}}                   a PlaceholderAPI value of the profile's player
    {{head}} {{skin}}                                   head / whole skin (front)
    {{skin_3D}}                                         the skin in 3D, with the owner's own viewer settings
                                                        (皮肤组件 → ⚙: background, pose, light…); 1.5: the
                                                        popup's side column shows it (showSkin), the variable
                                                        still works in older profiles
    {{image 文件名}} {{gif 文件名}} {{file 文件名}}        an attachment (picture, animated GIF, download)
    {{inventory server=ID}}                             the player's inventory (shared with whoever may see
                                                        the profile)
"""
from __future__ import annotations

import asyncio
import io
import lzma
import re
from typing import Any

from . import guard
from .profile_css import profile_css
from .store import GENDERS

VARIABLE = re.compile(r"\{\{\s*([A-Za-z0-9_.]+)((?:\s+[^{}\s]+){0,3})\s*\}\}")
PAPI = re.compile(r"%[A-Za-z0-9_]{1,60}%")
# 主页外观: 0 = the CSS my own website uses (the default), 1–3 = one of my slots, -1 = the visitor's own look
LOOKS = (-1, 0, 1, 2, 3)
MAX_PAPI = 10
GENDER_NAMES = {"secret": "不愿透露", "male": "男", "female": "女", "nonbinary": "非二元"}
IMAGE_TYPES = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp", "GIF": "image/gif"}
_FILENAME = re.compile(r"[^\w.\-()（）]+")   # \w covers CJK; no spaces: {{image 文件名}} is one word

TEMPLATE = """# 你好，我是 {{name}} 👋

> {{status}}

{{head}}

- 性别：{{gender}}
- 生日：{{birthday}}
- 代币：{{jcoin}} {{jcoin.name}}（排名第 {{jcoin.top}}）
- 团队：{{team}}（{{team.level}} 级）
- 关注 {{following}} · 粉丝 {{followers}} · 好友 {{friends}}
- 现在：{{online}}
- 等级：{{papi %player_level%}}

## 我的皮肤

{{skin}}

## 我的背包

{{inventory}}

## 图片

上传附件后这样引用（GIF 会动）：`{{image 截图.png}}`、`{{gif 跳舞.gif}}`、`{{file 存档.zip}}`

=== 分页：格式示例 ===

## 文字

**粗体**、*斜体*、__下划线__、~~删除线~~、||剧透（点一下才显示）||、`行内代码`、[链接](https://minecraft.wiki)

<span data-mx-color="#FF5555">文字颜色</span>、<span data-mx-bg-color="#FFF59D">文字底纹</span>、\
<font color="#FF5555">渐</font><font color="#C355AA">变</font><font color="#8855D4">颜</font><font color="#5555FF">色</font>\
（选中文字后用上方工具栏的“🎨 颜色”“🖍 底纹”生成）

H<sub>2</sub>O、x<sup>2</sup>；想原样显示 * _ ~ | 等符号时，在前面加 \\，例如 \\*不是斜体\\*

#### 小标题（# 到 ###### 六级）

## 列表与引用

- 列表
  - 行首多两个空格是下一级
- [x] 完成的待办
- [ ] 没完成的待办

1. 编号列表
2. 第二项

> 引用
> > 引用里还可以再引用

## 表格

| 物品 | 数量 | 说明 |
| :--- | :---: | ---: |
| 钻石 | 64 | 左对齐 / 居中 / 靠右 |
| 下界合金锭 | 4 | 第二行的 :--- 决定对齐 |

## 代码块

```mcfunction
give @s minecraft:diamond 64
```

## 可折叠区块

<details>
<summary>点开看更多</summary>

折叠里面也能用别的格式，例如 **粗体** 和列表：

- 第一项
- 第二项

</details>

---

上面一行 --- 是分隔线。单独一行写 `=== 分页：标题 ===` 开始新的一页，查看时上方有页面按钮，下方有“上一页 / 下一页”。
"""


def _arguments(raw: str) -> tuple[list[str], dict[str, str]]:
    words, named = [], {}
    for word in raw.split():
        if "=" in word:
            key, _, value = word.partition("=")
            named[key] = value
        else:
            words.append(word)
    return words, named


class ProfileRoutes:
    """Profiles and attachments (mixed into SocialWeb)."""

    @property
    def upload_max_bytes(self) -> int:
        return max(self.module.options.quota_bytes + 5 * 1024 * 1024, 1024 * 1024)

    def inventory_servers(self, markdown: str) -> set[str]:
        """Servers whose inventory the profile shows ({{inventory}} = the first data server)."""
        result = set()
        for match in VARIABLE.finditer(markdown or ""):
            if match.group(1) != "inventory":
                continue
            _words, named = _arguments(match.group(2))
            server = named.get("server") or self._default_server()
            if server:
                result.add(server)
        return result

    def _default_server(self) -> str:
        website = self.module.website()
        servers = website.servers() if website is not None and hasattr(website, "servers") else []
        return servers[0]["serverId"] if servers else ""

    # ------------------------------------------------------------ the widget (my profile)

    async def profile_widget(self, viewer: Any) -> dict[str, Any]:
        store = self.store
        profile = store.profile(viewer.name)
        return {
            "name": viewer.name, "avatar": self.avatar(viewer.name),
            "markdown": profile["markdown"], "gender": profile["gender"], "status": profile["status"],
            "genders": [{"id": g, "name": GENDER_NAMES[g]} for g in GENDERS],
            "template": TEMPLATE, "maxMarkdown": self.options.max_markdown,
            "attachments": self._attachment_list(viewer.name),
            "quota": {"used": store.used_bytes(viewer.name), "total": self.options.quota_bytes},
            "privacy": self.store.privacy(viewer.name),
            "cssSlot": int(profile.get("css_slot") or 0), "cssSlots": self._css_slots(viewer.name),
            "showSkin": bool(profile.get("show_skin", 1)),
        }

    def _css_slots(self, name: str) -> list[dict[str, Any]]:
        """My CSS slots to choose the profile's look from (module_MCwebsite 2.4.0+)."""
        website = self.module.website()
        return website.css_slots(name) if website is not None and hasattr(website, "css_slots") else []

    def _attachment_list(self, name: str) -> list[dict[str, Any]]:
        return [{"id": a["id"], "filename": a["filename"], "kind": a["kind"], "mime": a["mime"],
                 "originalSize": a["original_size"], "storedSize": a["stored_size"], "width": a["width"],
                 "height": a["height"], "url": f"/api/ext/social/file/{a['id']}"} for a in self.store.attachments(name)]

    # ------------------------------------------------------------ /profile

    async def handle_profile(self, method, parts, viewer, data, query):
        store = self.store
        if parts == ["profile"] and method == "PUT":
            markdown = str(data.get("markdown", ""))
            if len(markdown) > self.options.max_markdown:
                raise self.error(400, f"个人主页最多 {self.options.max_markdown} 个字")
            gender = data.get("gender", "secret")
            if gender not in GENDERS:
                raise self.error(400, "性别选项无效")
            status = " ".join(str(data.get("status", "")).split())[:60]
            css_slot = data.get("cssSlot", store.profile(viewer.name).get("css_slot") or 0)
            if css_slot not in LOOKS:
                raise self.error(400, "主页外观只能是 0（我网页正在用的外观）、-1（查看者自己的外观）或 CSS 槽位 1–3")
            show_skin = bool(data.get("showSkin", store.profile(viewer.name).get("show_skin", 1)))
            before = store.profile(viewer.name)["markdown"] or ""
            store.save_profile(viewer.name, markdown, gender, status, css_slot, show_skin)
            self._audit_profile(viewer, before, markdown, status)
            return {"ok": True}
        if parts == ["profile", "template"]:
            return {"markdown": TEMPLATE}
        if len(parts) >= 2 and method == "GET":
            name = self.player_name(parts[1])
            if len(parts) == 3 and parts[2] == "markdown":      # 调用他人的 Markdown
                if not self.allowed(name, viewer.name, "profile_reuse") and not self.is_owner(viewer):
                    raise self.error(403, f"{name} 不允许你调用 TA 的个人主页")
                return {"markdown": store.profile(name)["markdown"], "from": name}
            return await self.profile_view(name, viewer)
        raise self.error(405, "不支持")

    def _audit_profile(self, viewer: Any, before: str, markdown: str, status: str) -> None:
        """1.9: silent alerts for links that could harm visitors' accounts (new ones only) and script attempts.
        The profile is saved as written; its author still sees the links (profile_view)."""
        website = self.module.website()
        if website is None or not hasattr(website, "security_alert"):
            return
        hosts = getattr(viewer, "hosts", frozenset())
        new = {url: why for url, why in guard.link_problems(markdown, hosts).items()
               if url not in guard.link_problems(before, hosts)}
        if new:
            website.security_alert("link", viewer.name, {"where": "个人主页", "links": [
                {"url": url[:300], "reason": why} for url, why in list(new.items())[:20]]}, ip=getattr(viewer, "ip", ""))
        tried = guard.script_attempt(markdown + "\n" + status)
        if tried and tried != guard.script_attempt(before):
            website.security_alert("xss", viewer.name, {"where": "个人主页", "found": tried,
                                                        "text": guard.snippet(markdown)}, ip=getattr(viewer, "ip", ""))

    async def profile_view(self, name: str, viewer: Any) -> dict[str, Any]:
        """What the profile popup shows."""
        store = self.store
        profile = store.profile(name)
        me = viewer.name
        can_view = self.allowed(name, me, "profile_view") or self.is_owner(viewer)
        relation = {"following": store.follows(me, name), "followedBy": store.follows(name, me),
                    "blocked": store.blocked(me, name)}
        relation["friend"] = relation["following"] and relation["followedBy"]
        result: dict[str, Any] = {
            "name": profile["name"] if profile["updated"] else name, "avatar": self.avatar(name),
            "self": name.casefold() == me.casefold(), "canView": can_view,
            "canReuse": self.allowed(name, me, "profile_reuse") or self.is_owner(viewer),
            "canFollow": not relation["following"] and not relation["blocked"] and self.allowed(name, me, "follow")
            and name.casefold() != me.casefold(),
            "canDm": relation["friend"] and self.allowed(name, me, "dm"),
            "relation": relation, "status": profile["status"],
            "showSkin": bool(profile.get("show_skin", 1)),
        }
        if not can_view:
            return result
        result["markdown"] = profile["markdown"] or ""
        if not result["self"]:
            # 1.9: suspicious links only work for their author; others get their text (see guard.py)
            result["blockedLinks"] = sorted(guard.link_problems(result["markdown"], getattr(viewer, "hosts", frozenset())))
        result["vars"] = await self._variables(name, profile, viewer)
        result["attachments"] = {a["filename"].casefold(): a for a in self._attachment_list(name)}
        result["inventoryServers"] = sorted(self.inventory_servers(profile["markdown"]))
        result.update(self._appearance(name, profile))
        return result

    def _appearance(self, name: str, profile: dict[str, Any]) -> dict[str, Any]:
        """The owner's look for visitors: their 3D viewer settings (the side column's skin, {{skin_3D}}) and the
        CSS chosen in 主页外观 (cleaned, see profile_css): by default the CSS their own website
        uses, or one of their slots; "" (the owner uses the default look, chose -1, or the
        slot is empty) = the visitor's own look."""
        website = self.module.website()
        result: dict[str, Any] = {"skin3d": {}, "css": ""}
        if website is None:
            return result
        if hasattr(website, "viewer_settings") and (profile.get("show_skin", 1) or any(
                m.group(1).casefold() == "skin_3d" for m in VARIABLE.finditer(profile["markdown"] or ""))):
            result["skin3d"] = website.viewer_settings(name)
        slot = int(profile.get("css_slot") or 0)
        if slot == 0 and hasattr(website, "css_active"):
            result["css"] = profile_css(website.css_active(name))
        elif slot > 0 and hasattr(website, "css_slot"):
            result["css"] = profile_css(website.css_slot(name, slot))
        return result

    def _birthday_for(self, name: str, viewer: Any) -> str:
        """The birthday as 隐私设置 → 谁可以看到我的生日 allows this viewer (owners see it)."""
        website = self.module.website()
        if website is None or not hasattr(website, "birthday"):
            return ""
        if not hasattr(website, "birthday_public"):     # module_MCwebsite before 2.3.0
            return website.birthday(name)
        public = website.birthday_public(name)
        if public is None:
            return ""
        if not (self.is_owner(viewer) or self.birthday_visible(name, viewer.name, public)):
            return ""
        return website.birthday(name, any_visibility=True)

    async def _variables(self, name: str, profile: dict[str, Any], viewer: Any) -> dict[str, Any]:
        store = self.store
        values: dict[str, Any] = {
            "name": profile["name"] if profile["updated"] else name, "status": profile["status"] or "（没有状态）",
            "gender": GENDER_NAMES.get(profile["gender"], "不愿透露"),
            "birthday": self._birthday_for(name, viewer) or "（未公开）",
            "followers": len(store.followers(name)), "following": len(store.following(name)),
            "friends": len(store.friend_keys(name)),
        }
        jcoin = self.module.jcoin()
        if jcoin is not None:
            players, _top = jcoin.ranking()
            entry = players.get(name.casefold())
            values["jcoin"] = jcoin.balance(name)
            values["jcoin.name"] = jcoin.coin_name
            values["jcoin.top"] = (entry[2] or "—") if entry else "—"
        else:
            values.update({"jcoin": "—", "jcoin.name": "", "jcoin.top": "—"})
        membership = store.team_of(name)
        team = store.team(membership["team_id"]) if membership else None
        values["team"] = team["name"] if team else "（没有团队）"
        values["team.level"] = team["level"] if team else "—"
        values["papi"] = await self._placeholders(name, profile["markdown"])
        values["online"] = await self._online(name)
        return values

    async def _online(self, name: str) -> str:
        minecraft = self.module.minecraft()
        if minecraft is None:
            return "离线"
        website = self.module.website()
        for server in (website.servers() if website is not None and hasattr(website, "servers") else []):
            try:
                info = await website.request(server["serverId"], "web.player", {"player": name}, timeout=5)
            except Exception:   # noqa: BLE001 - a server not answering
                continue
            if info.get("online"):
                return f"在 {server['displayName']} 在线"
        return "离线"

    async def _placeholders(self, name: str, markdown: str) -> dict[str, str]:
        """{{papi %x% server=ID}} → "%x%@ID" → the value (of the profile's own player only)."""
        website = self.module.website()
        if website is None or not hasattr(website, "request"):
            return {}
        wanted: dict[str, set[str]] = {}
        for match in VARIABLE.finditer(markdown or ""):
            if match.group(1) != "papi":
                continue
            words, named = _arguments(match.group(2))
            if not words or not PAPI.fullmatch(words[0]) or "parseother" in words[0].lower():
                continue
            server = named.get("server") or self._default_server()
            if server and sum(len(v) for v in wanted.values()) < MAX_PAPI:
                wanted.setdefault(server, set()).add(words[0])
        result: dict[str, str] = {}

        async def one(server: str, placeholders: set[str]) -> None:
            keys = sorted(placeholders)
            try:
                info = await website.request(server, "web.player", {
                    "player": name, "placeholders": {str(i): p for i, p in enumerate(keys)}}, timeout=8)
            except Exception:   # noqa: BLE001
                return
            values = info.get("placeholders") or {}
            for index, placeholder in enumerate(keys):
                value = re.sub(r"[§&][0-9a-fk-orx]", "", str(values.get(str(index), "")))[:200]
                result[f"{placeholder}@{server}"] = value if value and value != placeholder else "—"

        await asyncio.gather(*(one(server, ph) for server, ph in wanted.items()))
        default = self._default_server()
        for key in list(result):
            placeholder, _, server = key.partition("@")
            if server == default:
                result.setdefault(placeholder, result[key])
        return result

    # ------------------------------------------------------------ attachments

    async def handle_attachments(self, method, parts, viewer, data, query):
        store = self.store
        if method == "GET":
            return {"attachments": self._attachment_list(viewer.name),
                    "quota": {"used": store.used_bytes(viewer.name), "total": self.options.quota_bytes}}
        if method == "POST":
            body = data.get("_body")
            if not isinstance(body, (bytes, bytearray)) or not body:
                raise self.error(400, "请选择要上传的文件")
            filename = self._filename(str(data.get("_name", "")) or "附件")
            if store.attachment_named(viewer.name, filename) is not None:
                raise self.error(409, f"已经有一个叫“{filename}”的附件，先删除它或换个名字")
            stored, encoding, mime, kind, width, height = await asyncio.to_thread(self._pack, bytes(body), filename)
            used = store.used_bytes(viewer.name)
            if used + len(stored) > self.options.quota_bytes:
                raise self.error(413, f"附件额度不够：压缩后需要 {len(stored) / 1048576:.2f} MB，"
                                      f"还剩 {(self.options.quota_bytes - used) / 1048576:.2f} MB")
            store.add_attachment(viewer.name, filename, mime, kind, len(body), stored, encoding, width, height)
            return {"ok": True, "attachments": self._attachment_list(viewer.name),
                    "quota": {"used": store.used_bytes(viewer.name), "total": self.options.quota_bytes}}
        if method == "DELETE" and len(parts) == 2 and parts[1].isdigit():
            if not store.delete_attachment(viewer.name, int(parts[1])):
                raise self.error(404, "没有这个附件")
            return {"ok": True, "attachments": self._attachment_list(viewer.name),
                    "quota": {"used": store.used_bytes(viewer.name), "total": self.options.quota_bytes}}
        raise self.error(405, "不支持")

    @staticmethod
    def _filename(raw: str) -> str:
        name = raw.replace("\\", "/").rsplit("/", 1)[-1]
        name = _FILENAME.sub("_", name.strip()).strip("._") or "附件"
        return name[:80]

    @staticmethod
    def _pack(data: bytes, filename: str) -> tuple[bytes, str, str, str, int, int]:
        """(stored bytes, encoding, mime, kind, width, height): pictures are checked and
        re-encoded when that is smaller; everything is then kept raw or LZMA (preset 9e),
        whichever is smaller."""
        from PIL import Image

        mime, kind, width, height = "application/octet-stream", "file", 0, 0
        best = data
        try:
            with Image.open(io.BytesIO(data)) as image:
                image_format = image.format
                if image_format in IMAGE_TYPES:
                    width, height = image.size
                    if width > 8192 or height > 8192:
                        raise ValueError("图片太大")
                    mime = IMAGE_TYPES[image_format]
                    animated = getattr(image, "is_animated", False)
                    kind = "gif" if image_format == "GIF" else "image"
                    if not animated and image_format in ("PNG", "JPEG", "WEBP"):
                        out = io.BytesIO()
                        if image_format == "PNG":
                            image.save(out, "PNG", optimize=True, compress_level=9)
                        elif image_format == "JPEG":
                            image.save(out, "JPEG", optimize=True, progressive=True, quality="keep")
                        else:
                            image.save(out, "WEBP", lossless=True, method=6)
                        if 0 < len(out.getvalue()) < len(best):
                            best = out.getvalue()
        except ValueError as error:
            if str(error) == "图片太大":
                raise
        except Exception:   # noqa: BLE001 - not a picture: a plain file
            pass
        if kind == "file" and filename.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
            mime = "application/octet-stream"
        packed = lzma.compress(best, preset=9 | lzma.PRESET_EXTREME)
        if len(packed) < len(best):
            return packed, "lzma", mime, kind, width, height
        return best, "raw", mime, kind, width, height

    async def handle_file(self, method, parts, viewer, data, query):
        """GET file/<id>: an attachment, for whoever may see its owner's profile."""
        if method != "GET" or len(parts) != 2 or not parts[1].isdigit():
            raise self.error(404, "没有这个附件")
        item = self.store.attachment(int(parts[1]))
        if item is None:
            raise self.error(404, "没有这个附件")
        owner = item["name_key"]
        if owner != viewer.name.casefold() and not self.allowed(owner, viewer.name, "profile_view") \
                and not self.is_owner(viewer):
            raise self.error(403, "你不能查看这个附件")
        body = bytes(item["data"])
        if item["encoding"] == "lzma":
            body = lzma.decompress(body)
        website = self.module.website()
        is_picture = item["kind"] in ("image", "gif")
        return website.File(body, item["mime"] if is_picture else "application/octet-stream",
                            filename="" if is_picture else item["filename"], cache_seconds=600)
