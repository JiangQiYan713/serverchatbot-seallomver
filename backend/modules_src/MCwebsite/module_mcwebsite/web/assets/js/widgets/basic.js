// 基础组件：服务器概况、账号信息（每台服务器一栏）、在线玩家、网站状态。
"use strict";
import { TIER_NAMES, api, el, kv, moreButton, openDialog, pagedDialog, time, yesNo } from "../core.js";

// 版本：服务器本身的版本；装了 ViaVersion 等跨版本插件时再列出可以进入的客户端版本范围。
function versionCell(s) {
  const cross = s.crossVersion;
  if (!cross) return el("span", { text: s.version });
  const names = Object.entries(cross.plugins).map(([name, version]) => `${name} ${version}`).join("\n");
  const range = cross.min && cross.max ? (cross.min === cross.max ? cross.min : `${cross.min} – ${cross.max}`) : "";
  return el("span", { class: "version-cell" },
    el("span", { text: s.version, title: "服务器原始版本" }),
    range ? el("span", { class: "muted small", title: names, text: `兼容 ${range}` })
      : el("span", { class: "muted small", title: cross.error || names, text: `跨版本：${Object.keys(cross.plugins).join("、")}` }));
}

// 子服状态（2.6.2）：代理能否连上这台子服 × 它的插件是否连着后台。
const SUB_STATES = {
  ok: ["", ""],
  no_plugin: ["未装插件", "代理能连上这台子服，但后台没有与它对应的服务器：没有安装 MatrixChatBridge（Paper 版），或者它的 server-id 与代理 config.yml 里的子服名不同"],
  plugin_offline: ["插件未连接后台", "代理能连上这台子服，它也在后台登记过，但它的插件现在没有连接后台：检查插件的 bridge.url 和 token"],
  down: ["未运行", "代理连不上这台子服，它的插件也没有连接后台：多半是没有开服"],
  unreachable: ["代理连不上", "代理连不上这台子服，但它的插件连着后台：多半是代理 config.yml 里这台子服的地址写错了，或者防火墙挡住了代理"],
  unknown: ["状态未知", "代理离线，或代理版插件版本过旧（需要 2.6.2），无法判断这台子服的状态"],
};

export function subServerState(sub) {
  const [text, reason] = SUB_STATES[sub.state] || SUB_STATES.unknown;
  const details = [sub.pingError ? `代理的错误：${sub.pingError}` : "", sub.pingMs != null ? `代理延迟 ${sub.pingMs} ms` : ""]
    .filter(Boolean).join("\n");
  return { text, reason, details, help: [reason, details].filter(Boolean).join("\n"),
    warn: sub.state === "unreachable" || sub.state === "plugin_offline", down: sub.state === "down" };
}

// 连接地址（2.11.0-beta.7）：BungeeCord 代理和不在代理后面的服务器下方；点地址复制。owner 或这台服务器
// （代理：它的所有子服）的 OP 可以修改
function addressLine(entry, reload) {
  const line = el("div", { class: "server-address" });
  const draw = () => {
    const copy = entry.address ? el("button", { type: "button", class: "link-button server-address-copy", title: "点击复制",
      text: entry.address, onclick: async () => {
        try { await navigator.clipboard.writeText(entry.address); copy.classList.add("copied"); copy.title = "已复制"; }
        catch { copy.title = "复制失败，请手动选中"; }
        setTimeout(() => { copy.classList.remove("copied"); copy.title = "点击复制"; }, 1500);
      } }) : null;
    const edit = entry.canEditAddress ? el("button", { type: "button", class: "ghost small", text: entry.address ? "修改" : "设置连接地址",
      onclick: () => {
        const input = el("input", { type: "text", value: entry.address, maxlength: "100", placeholder: "mc.example.com:25565",
          "aria-label": "连接地址" });
        const status = el("span", { class: "error small", role: "alert" });
        const save = async () => {
          try {
            const result = await api("PUT", "/api/servers/address", { server: entry.id, address: input.value });
            entry.address = result.address;
            if (reload) reload(); else draw();
          } catch (error) { status.textContent = error.message; }
        };
        input.addEventListener("keydown", (event) => { if (event.key === "Enter") save(); if (event.key === "Escape") draw(); });
        line.replaceChildren(input, el("button", { type: "button", class: "small", text: "保存", onclick: save }),
          el("button", { type: "button", class: "ghost small", text: "取消", onclick: draw }), status);
        input.focus();
      } }) : null;
    line.replaceChildren(...[copy, edit].filter(Boolean));
    line.hidden = !copy && !edit;
  };
  draw();
  return line;
}

// 代理的版本（2.11.0-beta.7）：代理软件本身的版本，和它接受的客户端版本范围
function proxyVersionCell(net) {
  const v = net.version || {};
  if (!v.software && !v.minecraft) return el("span", { class: "muted small", text: "账号、皮肤、聊天互通" });
  return el("span", { class: "version-cell" },
    v.minecraft ? el("span", { title: "代理接受的客户端版本", text: v.minecraft }) : null,
    v.software ? el("span", { class: "muted small", title: "代理软件", text: v.software }) : null);
}

// 群组服（BungeeCord 代理版，2.6.0）：代理下的每个子服都列出；装了插件的子服显示自己的版本和人数上限。
export function server(data, { reload } = {}) {
  const box = el("div");
  const networks = data.networks || [];
  if (!data.servers.length && !networks.length) {
    box.append(el("p", { class: "muted", text: "服务器暂时没有连接。" }));
    return box;
  }
  box.append(el("div", { class: "big", text: String(data.total) }), el("p", { class: "muted", text: "全部服务器在线人数" }));
  const byId = new Map(data.servers.map((s) => [s.id, s]));
  // 2.12.0-beta.6：组件窄时不显示“版本”一列，版本改在服务器名下面一行小字（sub2 是这份副本）
  const sub2 = (node) => el("span", { class: "server-ver-sub muted small" }, node);
  const row = (s, name, indent) => el("tr", {}, el("td", { class: indent ? "sub-server" : "" }, name || s.name,
      sub2(versionCell(s)), indent ? null : addressLine(s, reload)),
    el("td", { class: "nowrap", text: s.reachable ? `${s.onlineCount} / ${s.maxPlayers}` : "无响应" }), el("td", { class: "server-ver" }, versionCell(s)));
  const table = el("table", { class: "server-table" }, el("tr", {}, el("th", { text: "服务器" }), el("th", { text: "在线" }),
    el("th", { class: "server-ver", text: "版本" })));
  for (const net of networks) {
    table.append(el("tr", { class: "network-row" },
      el("td", { title: net.software ? `${net.software} 代理` : "" }, net.name, " ", el("span", { class: "badge", text: "代理" }),
        sub2(proxyVersionCell(net)), addressLine(net, reload)),
      el("td", { class: "nowrap", text: net.online ? String(net.onlineCount) : "代理离线" }),
      el("td", { class: "server-ver" }, proxyVersionCell(net))));
    for (const sub of net.servers) {
      const own = sub.id && byId.get(sub.id);
      const state = subServerState(sub);
      if (own) {
        const line = row(own, sub.name, true);
        // its plugin is connected, but the proxy cannot reach it
        if (state.text) line.firstChild.append(" ", el("span", { class: "status warn", title: state.help, text: state.text }));
        table.append(line);
        byId.delete(sub.id);
      } else {
        const status = () => el("span", { class: "status " + (state.warn ? "warn" : state.down ? "no" : "muted"), title: state.help,
          text: state.text || "—" });
        table.append(el("tr", {}, el("td", { class: "sub-server" }, sub.name, state.text ? sub2(status()) : null),
          el("td", { class: "nowrap", text: net.online && !state.down ? String(sub.onlineCount) : "—" }),
          el("td", { class: "server-ver" }, status())));
      }
    }
  }
  for (const s of byId.values()) table.append(row(s));
  box.append(table);
  if (data.history) box.append(historyServers(data.history));
  return box;
}

// 历史注册服务器（2.9.0，仅 OP 可见）：在后台注册过、现在没有连接的服务器
function historyServers(rows) {
  const section = el("details", { class: "server-history" },
    el("summary", {}, `历史注册服务器（${rows.length}）`, " ", el("span", { class: "badge", text: "仅OP可见" })));
  if (!rows.length) {
    section.append(el("p", { class: "muted small", text: "注册过的服务器现在都已连接。" }));
    return section;
  }
  section.append(el("p", { class: "muted small", text: "在后台注册过、现在没有连接的服务器。任务等功能里勾选了它们的设置会保留，服务器重新连上后继续生效。" }),
    el("table", {}, el("tr", {}, el("th", { text: "服务器" }), el("th", { text: "ID" }), el("th", { text: "最后连接" })),
      ...rows.map((r) => el("tr", { class: "muted" },
        el("td", {}, r.name, r.proxy ? " " : "", r.proxy ? el("span", { class: "badge", text: "代理" }) : "",
          r.enabled ? "" : " ", r.enabled ? "" : el("span", { class: "badge warn", text: "已停用" })),
        el("td", { class: "small", text: r.id }),
        el("td", { class: "nowrap small", text: r.lastSeen ? time(Date.parse(r.lastSeen)) : "从未" })))));
  return section;
}

// LuckPerms 权限组（2.7.2）：主组加粗，其余继承的组依次列出
function groupsNode(groups) {
  const names = groups.groups.length ? groups.groups : [{ name: groups.primary, displayName: groups.primary }];
  return el("span", { class: "lp-groups" }, ...names.map((g) =>
    el("span", { class: "badge" + (g.name === groups.primary ? " lp-primary" : ""), title: g.name === groups.primary ? "主权限组" : "权限组",
      text: g.displayName || g.name })));
}

function matrixText(bindings) {
  if (bindings === undefined) return null;
  if (!bindings.length) return "未绑定（在游戏里用 /matrixbind 绑定）";
  const ids = [...new Set(bindings.map((b) => b.matrixId))];
  if (ids.length === 1) {
    const where = bindings.some((b) => b.everywhere) ? "" : `（在 ${[...new Set(bindings.map((b) => b.server))].join("、")}）`;
    return ids[0] + where;
  }
  return bindings.map((b) => `${b.matrixId}（${b.everywhere ? "全部服务器" : b.server}）`).join("、");
}

export function account(data) {
  const matrix = matrixText(data.matrix);
  const box = el("div", {}, kv([
    ["游戏名", data.name],
    ["UUID", data.uuid + (data.offlineAccount ? "（离线账号）" : "")],
    ...(matrix !== null ? [["Matrix 绑定", matrix]] : []),
    ["认证服务器", data.authServer],
    ...(data.proxies || []).map((p) => [`${p.name}（代理）权限组`, groupsNode(p.groups)]),
    // 其它模块加的行（例如 jcoin 的代币余额）
    ...(data.extra || []).map((row) => [row.label, row.value]),
  ]));
  // 2.12.0-beta.17：每台服务器折叠成一行概述（在线状态），点开看详情；在线的、或只有一台时默认展开。
  // “你不在线”的说明只在最后写一次
  const offlineNotes = new Set();
  data.servers.forEach((s) => {
    const status = s.error ? "读取失败" : !s.found ? "没进过" : s.online ? `在线${s.world ? `（${s.world}）` : ""}` : `离线 · 最近 ${time(s.lastPlayed)}`;
    const section = el("details", { class: "server-block", open: data.servers.length === 1 || s.online || s.error ? "" : null },
      el("summary", {}, el("strong", { text: s.name }),
        s.op && s.opSource === "luckperms" ? el("span", { class: "op-wrap" },
          el("span", { class: "badge op lp", text: "OP",
            title: "这台服务器用 LuckPerms 自动 OP：你的权限（或所属权限组）里有 luckperms.autoop，上线时给 OP、下线时撤回" }),
          el("span", { class: "op-source", "aria-hidden": "true", text: "来自 LuckPerms" }))
          : s.op ? el("span", { class: "badge op", title: "你在这台服务器的 ops.json 里", text: "OP" }) : null,
        el("span", { class: s.error ? "error small" : "muted small", text: status })));
    if (s.error) {
      section.append(el("p", { class: "error", text: s.error }));
    } else if (!s.found) {
      section.append(el("p", { class: "muted", text: "还没有进入过这台服务器。" }));
    } else {
      const pairs = [
        ...(matrix === null ? [["Matrix", s.matrixId || "未绑定"]] : []),
        ...(s.groups ? [["权限组", groupsNode(s.groups)]] : []),
        ["在线", yesNo(s.online, "在线" + (s.world ? `（${s.world}）` : ""), "离线")],
        ["首次进服", time(s.firstPlayed)],
        ["最近在线", s.online ? "现在" : time(s.lastPlayed)],
      ];
      for (const [key, value] of Object.entries(s.placeholders || {})) pairs.push([key, value]);
      section.append(kv(pairs));
      if (!s.online) {
        offlineNotes.add(s.placeholderSource === "papi+openinv"
          ? "你不在线时，变量由 PlaceholderAPI 解析（部分借助 OpenInv 读取存档）；解析不了的显示原文。"
          : "你不在线时，变量由 PlaceholderAPI 按离线玩家解析（与 /papi parse 相同）；解析不了的显示原文。");
      }
    }
    box.append(section);
  });
  for (const note of offlineNotes) box.append(el("p", { class: "muted small", text: note }));
  return box;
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

// ------------------------------------------------------------ HTTPS settings (owner)

const MODE_NAMES = { self_signed: "自签名证书", files: "证书文件（Let's Encrypt 等）", cloudflare_origin: "Cloudflare Origin CA" };

const MODE_HELP = {
  self_signed: [
    "后台自动生成证书，不需要任何配置。",
    "浏览器会提示“不安全”，需要手动继续访问；适合测试或只在内网使用。",
  ],
  files: [
    "使用你自己申请的证书文件，例如 acme.sh、Posh-ACME、win-acme、宝塔面板申请的 Let's Encrypt 证书。",
    "把完整证书链（fullchain.pem）和私钥（privkey.pem）放进 DataAndConfig/data_MCwebsite/ 下，在下面填写相对路径。",
    "自动续期：在 config_MCwebsite.yml 的 https.renew.command 里写续期命令（出于安全考虑，网页上不能设置要执行的命令）。示例脚本在 data_MCwebsite/scripts/。",
  ],
  cloudflare_origin: [
    "1. 域名托管在 Cloudflare，网站用的域名（例如 mc.example.com）在 DNS 里开启代理（橙色云朵）。",
    "2. Cloudflare 后台 → SSL/TLS → 概述，加密模式选“完全（严格）”（Full (strict)）。",
    "3. 右上角头像 → 我的个人资料 → API 令牌 → 创建令牌 → 创建自定义令牌：权限选“区域 → SSL 和证书 → 编辑”（Zone / SSL and Certificates / Edit），区域资源选你的域名。复制生成的令牌填到下面。",
    "4. 域名填网站用的域名，可以加通配符（例如 *.example.com）。",
    "5. Cloudflare 只代理这些 HTTPS 端口：443、2053、2083、2087、2096、8443。网页端口不在其中时，需要在 Cloudflare 用“Origin Rules”改写目标端口，或把网页端口改成其中之一。",
    "Origin CA 证书只有经过 Cloudflare 代理访问时浏览器才信任；直接用 IP 或端口访问会提示不安全。后台会在到期前自动续期。",
  ],
};

function httpsForm(settings, done) {
  const { body, foot, close } = openDialog("HTTPS 证书设置", { wide: true });
  const mode = el("select", {}, ...settings.modes.map((m) => el("option", { value: m, text: MODE_NAMES[m] || m })));
  mode.value = settings.mode;
  const hostnames = el("textarea", { rows: "3", placeholder: "每行一个域名或 IP，例如 mc.example.com" });
  hostnames.value = settings.hostnames.join("\n");
  const certFile = el("input", { value: settings.certFile, placeholder: "certs/fullchain.pem" });
  const keyFile = el("input", { value: settings.keyFile, placeholder: "certs/privkey.pem" });
  const token = el("input", { type: "password", autocomplete: "off",
    placeholder: settings.tokenSet ? "已设置；留空表示不修改" : "粘贴 Cloudflare API 令牌" });
  const validity = el("select", {}, ...settings.validityChoices.map((d) => el("option", { value: String(d), text: d >= 365 ? `${d} 天（约 ${Math.round(d / 365)} 年）` : `${d} 天` })));
  validity.value = String(settings.validityDays);
  const renewBefore = el("input", { type: "number", min: "1", max: "365", value: String(settings.renewBeforeDays) });
  const proxy = el("input", { type: "checkbox" });
  proxy.checked = settings.useRouteProxy;
  const help = el("ul", { class: "help-list" });
  const filesBox = el("div", { class: "stack" }, el("label", { class: "row" }, "证书文件", certFile), el("label", { class: "row" }, "私钥文件", keyFile),
    el("p", { class: "muted small", text: settings.renewCommand ? "配置文件里已设置续期命令。" : "配置文件里没有设置续期命令：证书到期前需要你自己替换文件。" }));
  const cloudBox = el("div", { class: "stack" }, el("label", { class: "row" }, "API 令牌", token), el("label", { class: "row" }, "证书有效期", validity),
    el("label", { class: "row" }, proxy, "访问 Cloudflare 走后台“线路检测”选出的代理"));
  const portNote = el("p", { class: "notice muted small" });
  const message = el("p", { class: "error", role: "alert" });
  const sync = () => {
    help.replaceChildren(...MODE_HELP[mode.value].map((line) => el("li", { text: line })));
    filesBox.hidden = mode.value !== "files";
    cloudBox.hidden = mode.value !== "cloudflare_origin";
    portNote.hidden = !(mode.value === "cloudflare_origin" && !settings.cloudflarePorts.includes(settings.port));
    portNote.textContent = `当前网页端口是 ${settings.port}，Cloudflare 默认不代理这个端口（见第 5 条）。`;
  };
  mode.addEventListener("change", sync);
  const save = el("button", { type: "button", text: "申请 / 检查证书并保存", onclick: async () => {
    save.disabled = true;
    message.className = "muted";
    message.textContent = mode.value === "cloudflare_origin" ? "正在向 Cloudflare 申请证书…" : "正在生成 / 检查证书…";
    try {
      const result = await api("PUT", "/api/admin/https", {
        mode: mode.value, hostnames: hostnames.value, certFile: certFile.value, keyFile: keyFile.value,
        token: token.value, validityDays: Number(validity.value), renewBeforeDays: Number(renewBefore.value),
        useRouteProxy: proxy.checked,
      });
      close();
      done(result);
    } catch (error) {
      message.className = "error";
      message.textContent = error.message;
      save.disabled = false;
    }
  } });
  sync();
  body.append(el("div", { class: "stack" },
    el("label", { class: "row" }, "证书方式", mode), help,
    el("label", { class: "stack" }, el("span", { text: "域名 / IP" }), hostnames),
    filesBox, cloudBox, portNote,
    el("label", { class: "row" }, "剩余多少天时续期", renewBefore),
    el("p", { class: "muted small", text: "保存时会先拿到新证书并检查能否使用；成功后才写入 config_MCwebsite.yml（原文件会备份到 config-backups），新连接立即使用新证书，不需要重启。失败时保持原来的设置。" }),
    message));
  foot.append(el("button", { type: "button", class: "ghost", text: "取消", onclick: close }), save);
}

export function site(data, { reload } = {}) {
  const sessions = Object.entries(data.sessions).map(([role, n]) => `${TIER_NAMES[role] || role} ${n}`).join("，") || "无";
  const cert = data.https;
  const box = el("div", {}, kv([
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
  const loginRows = (rows) => {
    const all = el("table", {}, el("tr", {}, el("th", { text: "时间" }), el("th", { text: "账号" }), el("th", { text: "IP" }), el("th", { text: "结果" })));
    for (const item of rows) all.append(el("tr", {}, el("td", { class: "nowrap", text: new Date(item.at).toLocaleString() }),
      el("td", { text: item.account }), el("td", { text: item.ip }), el("td", {}, yesNo(item.ok, "成功", "失败"))));
    return all;
  };
  const moreLogins = moreButton(data.loginTotal, data.recentLogins.length, () => pagedDialog("登录记录", {
    load: async (page, size) => { const r = await api("GET", `/api/logins?page=${page}&size=${size}`); return { rows: r.entries, total: r.total }; },
    render: loginRows }));
  const status = el("p", { class: "muted small", role: "status" });
  box.append(el("div", { class: "row gap" }, el("button", { type: "button", class: "ghost small", text: "修改证书设置", onclick: async () => {
    try {
      httpsForm(await api("GET", "/api/admin/https"), () => { if (reload) reload(); });
    } catch (error) { status.textContent = error.message; }
  } }), status));
  box.append(...[el("h3", { text: "最近登录", style: "margin-top:12px" }), table, moreLogins].filter(Boolean));
  return box;
}
