"""Sensitive operations (password changes, viewing others' inventories,
exports, shared files). Players read the entries about themselves, OPs read
all, only owners delete."""
from __future__ import annotations

import json
import time
from typing import Any

# action → what the page shows
ACTIONS = {
    "account.register": "网页注册游戏账号",
    "password.self": "修改自己的 AuthMe 密码",
    "password.admin": "管理员修改 AuthMe 密码",
    "inventory.view": "查看他人背包",
    "export.create": "创建数据导出",
    "export.download": "下载数据包",
    "export.delete": "删除数据包",
    "share.upload": "上传分享文件",
    "share.edit": "修改分享文件",
    "share.delete": "删除分享文件",
    "share.tag": "管理分享标签",
    "share.settings": "修改文件分享的下载价格和限速",
    "audit.delete": "删除敏感操作记录",
    "css.publish": "发布公共 CSS",
    "css.delete": "删除公共 CSS",
    "css.approve": "审核通过公共 CSS",
    "css.reject": "驳回公共 CSS",
    "leaderboard.rename": "修改排行榜显示名称",
    "leaderboard.combo.create": "新建多服运算排行榜",
    "leaderboard.combo.update": "修改多服运算排行榜",
    "leaderboard.combo.delete": "删除多服运算排行榜",
    "links.create": "新建“其他功能”按钮",
    "servers.address": "修改服务器连接地址",
    "links.update": "修改“其他功能”按钮",
    "links.delete": "删除“其他功能”按钮",
    "links.open": "打开局域网面板",
    "birthday.set": "设置生日",
    "birthday.gift": "设置 / 试发生日礼物",
    "skin.library.add": "上传皮肤到皮肤库",
    "skin.library.request": "申请删除皮肤库里的皮肤",
    "skin.library.delete": "删除皮肤库里的皮肤",
    "skin.library.reject": "驳回删除皮肤申请",
    "skin.library.import": "从游戏服务器导入皮肤库",
    "https.change": "修改 HTTPS 证书设置",
    "session.revoke": "退出其它设备的登录",
    "owner.elevate": "owner 提权",
    "owner.drop": "放弃 owner 提权",
    "owner.token": "生成 owner 提权 token（后台）",
    "owner.id.add": "加入 owner 列表（后台）",
    "owner.id.remove": "移出 owner 列表（后台）",
    # module_jcoin
    "jcoin.balance": "修改玩家的代币",
    "jcoin.settings": "修改代币设置（名称、税率）",
    "jcoin.task": "管理代币任务和标签",
    # module_social
    "social.moderator": "设置 / 取消频道协管",
    "social.mute": "频道禁言 / 解除禁言",
    "social.ban": "频道拉黑 / 解除拉黑",
    "social.hide": "隐藏他人的频道消息",
    "social.bridge": "修改公共频道的服务器桥接",
    "social.group": "修改互通组名称",
    "social.team": "管理团队（解散、贡献库记录）",
    # module_FAWE
    "fawe.upload": "上传结构文件（FAWE）",
    "fawe.delete": "删除结构文件（FAWE）",
    "fawe.download": "下载其他玩家的结构文件（FAWE）",
    "fawe.quota": "修改结构文件上传限额",
    "fawe.alert": "删除结构文件安全提醒",
    "fawe.unlock": "解除结构文件上传锁定",
    # module_coreprotect
    "coreprotect.rollback": "CoreProtect 回滚",
    "coreprotect.restore": "CoreProtect 恢复",
    # module_resourcepack
    "resourcepack.upload": "上传材质包",
    "resourcepack.edit": "修改 / 移动材质包",
    "resourcepack.delete": "删除材质包",
    # 2.11.0-beta.11: silent security alerts (actor SECURITY_ACTOR, no target: the player concerned is in the
    # detail, so it is not among "与我相关的敏感操作" of that player)
    "security.xss": "安全提醒：尝试发送脚本 / 危险 HTML",
    "security.link": "安全提醒：个人主页含可疑链接",
    "security.other": "安全提醒",
}
SECURITY_ACTOR = "安全提醒"


class AuditStore:
    """Sensitive-operation log."""

    TABLES = """
    CREATE TABLE IF NOT EXISTS audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        at REAL NOT NULL,
        actor TEXT NOT NULL,
        actor_role TEXT NOT NULL,
        action TEXT NOT NULL,
        target TEXT NOT NULL DEFAULT '',
        server TEXT NOT NULL DEFAULT '',
        ip TEXT NOT NULL DEFAULT '',
        ok INTEGER NOT NULL DEFAULT 1,
        detail TEXT NOT NULL DEFAULT '{}'
    );
    CREATE INDEX IF NOT EXISTS audit_actor ON audit_log(actor);
    CREATE INDEX IF NOT EXISTS audit_target ON audit_log(target);
    """

    def audit(self, actor: str, role: str, action: str, *, target: str = "", server: str = "",
              ip: str = "", ok: bool = True, detail: dict[str, Any] | None = None) -> int:
        assert action in ACTIONS, action
        with self._connection:
            cursor = self._connection.execute(
                "INSERT INTO audit_log (at, actor, actor_role, action, target, server, ip, ok, detail) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (time.time(), actor.casefold(), role, action, target.casefold(), server, ip, 1 if ok else 0,
                 json.dumps(detail or {}, ensure_ascii=False)),
            )
        return int(cursor.lastrowid or 0)

    def _audit_where(self, about: str | None, action: str, before: int = 0) -> tuple[str, list[Any]]:
        where, values = [], []
        if about is not None:
            where.append("(actor = ? OR target = ?)")
            values += [about.casefold(), about.casefold()]
        if action == "security":              # every security alert
            where.append("action LIKE 'security.%'")
        elif action:
            where.append("action = ?")
            values.append(action)
        if before:
            where.append("id < ?")
            values.append(before)
        return (" WHERE " + " AND ".join(where) if where else ""), values

    def audit_count(self, *, about: str | None = None, action: str = "") -> int:
        where, values = self._audit_where(about, action)
        return int(self._connection.execute("SELECT COUNT(*) FROM audit_log" + where, values).fetchone()[0])

    def audit_entries(self, *, about: str | None = None, action: str = "", before: int = 0,
                      limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """``about``: only entries where this account is the actor or the target."""
        where, values = [], []
        if about is not None:
            where.append("(actor = ? OR target = ?)")
            values += [about.casefold(), about.casefold()]
        if action == "security":              # every security alert
            where.append("action LIKE 'security.%'")
        elif action:
            where.append("action = ?")
            values.append(action)
        if before:
            where.append("id < ?")
            values.append(before)
        sql = "SELECT * FROM audit_log" + (" WHERE " + " AND ".join(where) if where else "")
        rows = self._connection.execute(sql + " ORDER BY id DESC LIMIT ? OFFSET ?", (*values, limit, offset)).fetchall()
        result = []
        for row in rows:
            entry = dict(row)
            entry["ok"] = bool(entry["ok"])
            try:
                entry["detail"] = json.loads(entry["detail"])
            except ValueError:
                entry["detail"] = {}
            entry["label"] = ACTIONS.get(entry["action"], entry["action"])
            result.append(entry)
        return result

    def security_count(self, since: float) -> int:
        return int(self._connection.execute(
            "SELECT COUNT(*) FROM audit_log WHERE action LIKE 'security.%' AND at >= ?", (since,)).fetchone()[0])

    def delete_audit(self, *, ids: list[int] | None = None, before: float | None = None) -> int:
        with self._connection:
            if ids:
                marks = ",".join("?" * len(ids))
                cursor = self._connection.execute(f"DELETE FROM audit_log WHERE id IN ({marks})", ids)
            elif before is not None:
                cursor = self._connection.execute("DELETE FROM audit_log WHERE at < ?", (before,))
            else:
                return 0
        return cursor.rowcount
