// 基础组件：服务器概况、账号信息（每台服务器一栏）、地图、在线玩家、插件检测、网站状态。
"use strict";
import { TIER_NAMES, el, kv, time, yesNo } from "../core.js";

export function server(data) {
  const box = el("div");
  if (!data.servers.length) {
    box.append(el("p", { class: "muted", text: "服务器暂时没有连接。" }));
    return box;
  }
  box.append(el("div", { class: "big", text: String(data.total) }), el("p", { class: "muted", text: "全部服务器在线人数" }));
  const table = el("table", {}, el("tr", {}, el("th", { text: "服务器" }), el("th", { text: "在线" }), el("th", { text: "版本" })));
  for (const s of data.servers) {
    table.append(el("tr", {}, el("td", { text: s.name }),
      el("td", { text: s.reachable ? `${s.onlineCount} / ${s.maxPlayers}` : "无响应" }), el("td", { text: s.version })));
  }
  box.append(table);
  return box;
}

export function account(data) {
  const box = el("div", {}, kv([
    ["游戏名", data.name],
    ["UUID", data.uuid + (data.offlineAccount ? "（离线账号）" : "")],
    ["网页身份", data.role],
    ["认证服务器", data.authServer],
  ]));
  for (const s of data.servers) {
    const section = el("section", { class: "server-block" }, el("h3", { text: s.name }));
    if (s.error) {
      section.append(el("p", { class: "error", text: s.error }));
    } else if (!s.found) {
      section.append(el("p", { class: "muted", text: "还没有进入过这台服务器。" }));
    } else {
      const pairs = [
        ["Matrix", s.matrixId || "未绑定"],
        ["在线", yesNo(s.online, "在线" + (s.world ? `（${s.world}）` : ""), "离线")],
        ["首次进服", time(s.firstPlayed)],
        ["最近在线", s.online ? "现在" : time(s.lastPlayed)],
      ];
      for (const [key, value] of Object.entries(s.placeholders || {})) pairs.push([key, value]);
      section.append(kv(pairs));
      if (s.placeholdersCachedAt) {
        section.append(el("p", { class: "muted small", text: `你不在线：部分变量显示的是你 ${time(s.placeholdersCachedAt)} 在线时的值。` }));
      } else if (s.placeholderSource === "openinv") {
        section.append(el("p", { class: "muted small", text: "你不在线：变量由 OpenInv 读取存档后解析。" }));
      }
    }
    box.append(section);
  }
  return box;
}

export function map(data) {
  return el("p", {}, el("a", { href: data.url, target: "_blank", rel: "noopener noreferrer", text: "打开 dynmap 地图 ↗" }));
}

export function online(data) {
  const box = el("div");
  for (const s of data.servers) {
    box.append(el("h3", { text: s.name }));
    if (s.error) {
      box.append(el("p", { class: "error", text: s.error }));
      continue;
    }
    const tps = s.tps !== undefined ? `TPS ${Number(s.tps).toFixed(1)}` : "";
    const mspt = s.mspt !== undefined ? ` · MSPT ${Number(s.mspt).toFixed(1)}` : "";
    box.append(el("p", { class: "muted", text: `${s.onlineCount} / ${s.maxPlayers} 在线 ${tps}${mspt}` }));
    if (!s.players || !s.players.length) continue;
    const table = el("table", {}, el("tr", {}, el("th", { text: "玩家" }), el("th", { text: "世界" }), el("th", { text: "延迟" })));
    for (const player of s.players) {
      table.append(el("tr", {},
        el("td", {}, player.name, player.op ? el("span", { class: "badge op", text: "OP", style: "margin-left:6px" }) : null),
        el("td", { text: player.world }), el("td", { text: player.pingMs + " ms" })));
    }
    box.append(table);
  }
  return box;
}

export function plugins(data) {
  const box = el("div");
  if (!data.servers.length) box.append(el("p", { class: "muted", text: "没有已连接的服务器。" }));
  for (const s of data.servers) {
    const pairs = Object.entries(s.integrations).map(([name, version]) => [
      name + (s.required.includes(name) ? "（必选）" : ""), yesNo(Boolean(version), version || "", "未安装"),
    ]);
    box.append(el("h3", { text: `${s.name}（插件 ${s.plugin || "?"}，${s.platform || "?"}）` }), kv(pairs));
  }
  return box;
}

export function site(data) {
  const sessions = Object.entries(data.sessions).map(([role, n]) => `${TIER_NAMES[role] || role} ${n}`).join("，") || "无";
  const cert = data.https;
  const box = el("div", {}, kv([
    ["模块版本", data.version],
    ["运行时间", Math.floor(data.uptimeSeconds / 3600) + " 小时"],
    ["有效会话", sessions],
    ["证书", `${cert.mode}（${cert.hostnames.join("、")}）`],
    ["证书到期", cert.expires ? `${new Date(cert.expires).toLocaleDateString()}（剩 ${cert.daysLeft} 天）` : "—"],
    ["续期错误", cert.lastError],
  ]));
  const table = el("table", {}, el("tr", {}, el("th", { text: "时间" }), el("th", { text: "账号" }), el("th", { text: "IP" }), el("th", { text: "结果" })));
  for (const item of data.recentLogins) {
    const when = new Date(item.at).toLocaleString([], { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
    table.append(el("tr", {}, el("td", { class: "nowrap", text: when }), el("td", { text: item.account }),
      el("td", { text: item.ip }), el("td", {}, yesNo(item.ok, "成功", "失败"))));
  }
  box.append(el("h3", { text: "最近登录", style: "margin-top:12px" }), table);
  return box;
}
