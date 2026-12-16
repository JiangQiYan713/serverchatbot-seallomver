"""Red packets (红包) in channels: sending (with the transfer tax), claiming,
details and refunds (mixed into SocialWeb). How amounts are split: redpackets.py."""
from __future__ import annotations

import time
from typing import Any

from . import rich
from .redpackets import split


class PacketRoutes:
    def packet_summary(self, packet_id: int, name: str) -> dict[str, Any] | None:
        packet = self.store.red_packet(packet_id)
        if packet is None:
            return None
        claimed = packet["claims"]
        mine = next((c for c in claimed if c["key"] == name.casefold()), None)
        return {"id": packet["id"], "total": packet["total"], "count": packet["count"], "claimed": len(claimed),
                "mode": packet["mode"], "mine": mine["amount"] if mine else None,
                "done": len(claimed) >= packet["count"] or bool(packet["refunded"]),
                "refunded": bool(packet["refunded"]), "sender": packet["sender"]}

    async def send_red_packet(self, channel: dict[str, Any], viewer: Any, data: dict[str, Any]) -> dict[str, Any]:
        jcoin = self.module.jcoin()
        if jcoin is None:
            raise self.error(404, "没有安装代币模块（module_jcoin），不能发红包")
        ok, why = self.can_send(channel, viewer)
        if not ok:
            raise self.error(403, why)
        count, total = data.get("count"), data.get("total")
        if any(isinstance(v, bool) or not isinstance(v, int) for v in (count, total)):
            raise self.error(400, "红包个数和总金额必须是整数")
        if not 1 <= count <= self.options.packet_max_count:
            raise self.error(400, f"红包个数是 1–{self.options.packet_max_count}")
        tax = jcoin.tax_for(total)          # like a transfer: the tax comes out of what is sent (rounded down)
        sent = total - tax
        if sent < count:
            raise self.error(400, f"每个红包至少 1：扣税 {tax} 后发出 {sent}，不能少于个数" if tax else "每个红包至少 1：总金额不能少于个数")
        mode = data.get("mode", "random")
        sigma_raw = data.get("sigma")
        mean = sent / count
        sigma = mean * self.options.packet_sigma_percent / 100 if sigma_raw in (None, "") else sigma_raw
        if isinstance(sigma, bool) or not isinstance(sigma, (int, float)) or sigma < 0:
            raise self.error(400, "标准差必须是不小于 0 的数")
        try:
            amounts = split(sent, count, str(mode), float(sigma))
        except ValueError as error:
            raise self.error(400, str(error)) from error
        try:
            text, _plain = rich.clean(str(data.get("text") or "恭喜发财，大吉大利"), 60, is_html=False)
        except rich.TextError as error:
            raise self.error(400, str(error)) from error
        try:
            jcoin.spend(viewer.name, total, "redpacket_send", note=self.channel_title(channel, viewer.name)
                        + (f" · 税 {tax}" if tax else ""))
        except jcoin.BalanceError as error:
            raise self.error(409, str(error)) from error
        store = self.store
        packet_id = store.add_red_packet(viewer.name.casefold(), sent, amounts, str(mode), float(sigma))
        group, _routes = self.public_group(channel, data)
        message_id = store.add_message(channel["id"], viewer.name, "redpacket", text, _plain,
                                       extra={"packet": packet_id}, route=group)
        store.set_packet_message(packet_id, message_id)
        if channel["kind"] == "public" and store.member(channel["id"], viewer.name) is None:
            store.join(channel["id"], viewer.name)
        return {"ok": True, "id": message_id, "packet": packet_id, "tax": tax, "sent": sent}

    async def handle_redpacket(self, method, parts, viewer, data, query):
        store = self.store
        if len(parts) < 2 or not parts[1].isdigit():
            raise self.error(404, "没有这个红包")
        packet = store.red_packet(int(parts[1]))
        if packet is None:
            raise self.error(404, "没有这个红包")
        message = store.message(packet["message_id"])
        channel = store.channel(message["channel_id"]) if message else None
        allowed = channel is not None and self.read_window(channel, viewer)[0]
        if not allowed:
            raise self.error(404, "没有这个红包")
        if method == "POST" and len(parts) == 3 and parts[2] == "claim":
            if message["deleted"]:
                raise self.error(409, "这个红包已被撤回")
            if channel["kind"] == "dm" and channel["a"] == channel["b"]:
                raise self.error(409, "发给自己的红包没有人会领取，到期后自动退还")
            jcoin = self.module.jcoin()
            if jcoin is None:
                raise self.error(503, "代币模块没有运行")
            amount = store.claim_packet(packet["id"], viewer.name)
            if amount is None:
                summary = self.packet_summary(packet["id"], viewer.name)
                raise self.error(409, "你已经领过了" if summary["mine"] is not None else
                                 "红包已经退还" if summary["refunded"] else "红包已经被领完了")
            try:
                jcoin.grant(viewer.name, amount, "redpacket_claim", other=store.name_of(packet["sender"]))
            except jcoin.BalanceError as error:
                store.unclaim_packet(packet["id"], viewer.name)
                raise self.error(409, str(error)) from error
            store.update_message(message["id"], viewer.name, "claim")
            return {"ok": True, "amount": amount, "packet": self.packet_detail(packet["id"], viewer.name)}
        if method == "GET":
            return {"packet": self.packet_detail(packet["id"], viewer.name)}
        raise self.error(405, "不支持")

    def packet_detail(self, packet_id: int, name: str) -> dict[str, Any]:
        packet = self.store.red_packet(packet_id)
        summary = self.packet_summary(packet_id, name)
        claims = [{"name": c["name"], "amount": c["amount"], "at": int(c["at"] * 1000)} for c in packet["claims"]]
        best = max(claims, key=lambda c: c["amount"])["name"] if summary["done"] and claims and packet["mode"] == "random" else ""
        left = packet["total"] - sum(c["amount"] for c in claims)
        return {**summary, "claims": claims, "best": best, "left": left, "senderName": self.store.name_of(packet["sender"]),
                "created": int(packet["created"] * 1000),
                "expires": int((packet["created"] + self.options.packet_refund_hours * 3600) * 1000),
                "coin": self.module.jcoin().coin_name if self.module.jcoin() is not None else ""}

    async def refund_packets(self) -> None:
        """Unclaimed coins go back to the sender after refund_hours."""
        jcoin = self.module.jcoin()
        store = self.module.store
        if jcoin is None or store is None:
            return
        for packet in store.expired_packets(time.time() - self.options.packet_refund_hours * 3600):
            left = packet["total"] - sum(c["amount"] for c in packet["claims"])
            if not store.mark_refunded(packet["id"]):
                continue
            if left > 0:
                try:
                    jcoin.grant(store.name_of(packet["sender"]), left, "redpacket_refund",
                                note=f"红包 #{packet['id']} 未领完")
                except Exception:   # noqa: BLE001 - logged; the packet is marked refunded
                    self.module.context.logger.exception("红包 #%s 退还失败", packet["id"])
            if packet["message_id"]:
                store.update_message(packet["message_id"], "系统", "refund")
