// 聊天视图：气泡、编辑 / 删除 / 隐藏、协管、红包、筛选（按人 / 关键字或表情 / 红包 / 日期，定位到原文）、
// 默认只加载最近 100 条，滚动到顶部时自动加载更早的 100 条，直到网页保留的最早消息。
"use strict";
import * as core from "/assets/js/core.js";
import { el, openDialog, time } from "/assets/js/core.js";
import { avatar, call, confirmDialog, confirmed, download, errorDialog, nameLink, promptDialog, richNode } from "./common.js";
import { MOJANGLES_EMOJI, composer } from "./composer.js";

// ------------------------------------------------------------------ 聊天视图

const KIND_NOTE = { edit: "编辑", delete: "删除", hide: "协管隐藏", unhide: "取消隐藏", claim: "领取红包", refund: "红包退还" };

function historyDialog(id) {
  const view = openDialog("消息记录");
  call("GET", `message/${id}/history`).then((data) => {
    view.body.append(el("div", { class: "social-history" }, el("h3", { text: "现在" }),
      data.current ? richNode(data.current) : el("p", { class: "muted", text: "（已删除）" }),
      el("h3", { text: "记录" }),
      ...data.history.map((h) => el("div", { class: "social-history-row" },
        el("p", { class: "muted small", text: `${time(h.at)} · ${h.actor} · ${KIND_NOTE[h.action] || h.action}` }),
        h.html ? el("div", { class: "social-history-old" }, el("span", { class: "muted small", text: "之前：" }), richNode(h.html)) : null))));
  }).catch((error) => view.body.append(el("p", { class: "error", text: error.message })));
}

async function packetDialog(id, refresh) {
  const view = openDialog("红包");
  const draw = (packet, note = "") => {
    const claims = el("ul", { class: "social-packet-claims" }, ...packet.claims.map((c) => el("li", {},
      el("span", { text: c.name }), el("span", { class: "muted small", text: time(c.at) }),
      el("strong", { text: `${c.amount} ${packet.coin}` }), packet.best === c.name ? el("span", { class: "badge", text: "手气最佳" }) : null)));
    const claim = !packet.done && packet.mine === null
      ? el("button", { type: "button", text: "领取", onclick: async () => {
        try { const result = await call("POST", `redpacket/${id}/claim`); draw(result.packet, `领到 ${result.amount} ${packet.coin}！`); refresh(); }
        catch (error) { draw(packet, error.message); }
      } }) : null;
    view.body.replaceChildren(el("div", { class: "social-packet-detail" },
      el("p", {}, el("strong", { text: `${packet.senderName} 的红包` }),
        el("span", { class: "muted small", text: ` · ${packet.mode === "random" ? "拼手气" : "平均"} · 共 ${packet.total} ${packet.coin} / ${packet.count} 个` })),
      el("p", { class: "muted small", text: packet.refunded ? `已过期，剩下的 ${packet.left} 已退还` : packet.done ? "已领完"
        : `已领 ${packet.claimed}/${packet.count}，剩 ${packet.left} ${packet.coin}；${time(packet.expires)} 后没领完的退还` }),
      packet.mine !== null ? el("p", { class: "social-packet-mine", text: `我领到了 ${packet.mine} ${packet.coin}` }) : null,
      note ? el("p", { class: "small", role: "status", text: note }) : null, claim, claims));
  };
  try { draw((await call("GET", `redpacket/${id}`)).packet); }
  catch (error) { view.body.append(el("p", { class: "error", text: error.message })); }
}

function redPacketDialog(state, refresh) {
  const view = openDialog("发红包");
  const count = el("input", { type: "number", min: "1", max: String(state.maxPackets), value: "5", "aria-label": "个数" });
  const total = el("input", { type: "number", min: "1", value: "100", "aria-label": "总金额" });
  const mode = el("select", { "aria-label": "类型" }, el("option", { value: "random", text: "拼手气（随机）" }), el("option", { value: "even", text: "平均" }));
  const sigma = el("input", { type: "number", min: "0", step: "any", placeholder: "默认", "aria-label": "标准差" });
  const text = el("input", { maxlength: "60", placeholder: "恭喜发财，大吉大利" });
  const note = el("p", { class: "muted small", role: "status" });
  const hint = () => {
    const sum = Math.floor(Number(total.value)) || 0;
    const tax = Math.floor(sum * Math.round((state.taxPercent || 0) * 100) / 10000);
    const sent = sum - tax;
    const mean = sent / Math.max(1, Number(count.value));
    const taxed = tax ? `你付出 ${sum}，按转账税率 ${state.taxPercent}% 扣税 ${tax}（向下取整），实际发出 ${sent}。` : `实际发出 ${sent}。`;
    note.textContent = taxed + (mode.value === "random"
      ? `每个平均 ${mean.toFixed(1)}，标准差默认是平均值的 ${state.sigmaPercent}%（${(mean * state.sigmaPercent / 100).toFixed(1)}）；每个至少 1。`
      : `每个 ${Math.floor(mean)}（除不尽的给前几个）。`);
    sigma.disabled = mode.value !== "random";
  };
  [count, total, mode, sigma].forEach((x) => x.addEventListener("input", hint));
  hint();
  view.body.append(el("div", { class: "form-grid" },
    el("label", {}, "个数", count), el("label", {}, `总金额（${state.coin}）`, total), el("label", {}, "类型", mode),
    el("label", {}, "标准差", sigma), el("label", { class: "wide" }, "祝福语", text)), note,
    el("p", { class: "muted small", text: `发出后立即从你的余额扣除（含税）；${state.refundHours} 小时内没领完的部分退还给你（税不退）。` }));
  view.foot.append(el("button", { type: "button", text: "发红包", onclick: async () => {
    try {
      await call("POST", `channel/${state.id}/redpacket`, { group: publicGroup, count: Math.floor(Number(count.value)), total: Math.floor(Number(total.value)),
        mode: mode.value, sigma: sigma.value === "" ? null : Number(sigma.value), text: text.value });
      view.close(); refresh();
    } catch (error) { note.textContent = error.message; }
  } }));
}

function moderationDialog(state) {
  const view = openDialog(`${state.title} · 管理`, { wide: true });
  const message = el("p", { class: "muted small", role: "status" });
  const target = el("input", { class: "social-manage-name", placeholder: "玩家名", maxlength: "32", "aria-label": "玩家名" });
  const minutes = el("input", { class: "social-manage-minutes", type: "number", min: "0", value: "10", "aria-label": "禁言分钟" });
  const run = (fn) => async () => { try { await fn(); message.textContent = "已完成。"; load(); } catch (error) { message.textContent = error.message; } };
  const list = el("div", { class: "social-members" });
  const load = () => call("GET", `channel/${state.id}/members`).then((data) => {
    const listed = data.members.filter((m) => m.moderator || m.muted || m.banned);
    if (!listed.length) { list.replaceChildren(el("p", { class: "muted small", text: "目前没有协管，也没有被禁言或拉黑的人。" })); return; }
    list.replaceChildren(el("table", { class: "social-table" }, el("tr", {}, el("th", { text: "玩家" }), el("th", { text: "状态" }), el("th", { text: "" })),
      ...listed.map((m) => el("tr", {},
        el("td", { text: m.name }),
        el("td", { text: [m.moderator ? "协管" : "", m.muted ? (m.mutedForever ? "永久禁言" : `禁言到 ${time(m.mutedUntil)}`) : "", m.banned ? "已拉黑" : ""].filter(Boolean).join("、") }),
        el("td", {},
          m.muted ? el("button", { type: "button", class: "ghost small", text: "解除禁言", onclick: run(() => call("POST", `channel/${state.id}/mute`, { name: m.name, seconds: null })) }) : null,
          m.banned ? el("button", { type: "button", class: "ghost small", text: "解除拉黑", onclick: run(async () => {
            await confirmed("解除拉黑", `解除 ${m.name} 在${state.title}的拉黑？\n给 TA 一次重新开始的机会，希望之后大家聊得开心 🌱\nTA 可以重新加入频道、看到之后的消息并发言。`, { ok: "解除拉黑", danger: false });
            return call("POST", `channel/${state.id}/ban`, { name: m.name, banned: false });
          }) }) : null,
          m.moderator && state.isAdmin ? el("button", { type: "button", class: "ghost small", text: "取消协管", onclick: run(() => call("PUT", "moderator", { name: m.name, moderator: false })) }) : null)))));
  }).catch((error) => list.replaceChildren(el("p", { class: "error", text: error.message })));
  load();
  view.body.append(
    el("h3", { text: "禁言 / 拉黑" }),
    el("p", { class: "muted small", text: "只能管理权限比你低的人（玩家 20、协管 50、owner 100）。禁言 0 分钟 = 永久；被拉黑的人看不到之后的消息，也不能发言。" }),
    el("div", { class: "row gap wrap social-manage-form" }, target,
      el("label", { class: "row gap muted small" }, "禁言", minutes, "分钟"),
      el("button", { type: "button", class: "ghost", text: "禁言", onclick: run(() => call("POST", `channel/${state.id}/mute`, { name: target.value.trim(), seconds: Math.max(0, Number(minutes.value)) * 60 })) }),
      state.kind === "public" ? el("button", { type: "button", class: "ghost danger", text: "拉黑", onclick: run(async () => { await confirmed("拉黑", `在${state.title}拉黑 ${target.value.trim()}？`, { ok: "确认拉黑" }); return call("POST", `channel/${state.id}/ban`, { name: target.value.trim(), banned: true }); }) }) : null,
      state.isAdmin && state.kind === "public" ? el("button", { type: "button", class: "ghost", text: "设为协管", onclick: run(() => call("PUT", "moderator", { name: target.value.trim(), moderator: true })) }) : null),
    message, el("h3", { text: "协管与处罚名单" }), list);
  if (state.kind === "public") {
    const bridge = el("div", { class: "social-bridge" }, el("p", { class: "muted small", text: "读取服务器…" }));
    view.body.append(el("h3", { text: "互通组与游戏聊天互通" }),
      el("p", { class: "muted small", text: "频道按互通组分开：每个组只收到本组服务器的聊天，网页上在这个组发的消息也只发到本组的服务器。“网页 → 游戏”：本组频道的消息显示在这台服务器的聊天栏；“游戏 → 网页”：这台服务器的聊天显示在本组频道里（标注服务器）。" }), bridge);
    const loadBridge = () => call("GET", "bridge").then((data) => {
      const groups = data.groups && data.groups.length ? data.groups : [{ id: "", name: "", matrix: true }];
      const known = new Set(groups.map((g) => g.id));
      const sections = groups.map((g) => {
        const servers = data.servers.filter((s) => s.group === g.id || (g.matrix && !known.has(s.group)));
        const title = el("div", { class: "row gap" }, el("strong", { text: g.name || g.id || "公共频道" }),
          g.id && g.name !== g.id ? el("span", { class: "muted small", text: `（互通组 ${g.id}）` }) : null,
          g.matrix ? el("span", { class: "badge", title: "后台自己的互通组，与 Matrix 房间相同；1.7.0 之前的消息都在这里", text: "Matrix" }) : null,
          data.canRenameGroups && g.id ? el("button", { type: "button", class: "ghost small", text: "改名", onclick: async () => {
            const name = await promptDialog("互通组名称", `互通组 ${g.id} 的显示名称（留空恢复为 ${g.id}；互通组本身不变）`,
              { value: g.name !== g.id ? g.name : "", maxLength: 32, ok: "保存" });
            if (name === null) return;
            try { await call("PUT", "groups", { id: g.id, name: name.trim() }); loadBridge(); } catch (error) { errorDialog(error); }
          } }) : null);
        if (!servers.length) return el("div", { class: "social-bridge-group" }, title, el("p", { class: "muted small", text: "这个组没有支持游戏互通的服务器。" }));
        return el("div", { class: "social-bridge-group" }, title, el("table", { class: "social-table" },
          el("tr", {}, el("th", { text: "服务器" }), el("th", { text: "网页 → 游戏" }), el("th", { text: "游戏 → 网页" })),
          ...servers.map((s) => {
          const box = (key) => {
            const input = el("input", { type: "checkbox" });
            input.checked = s[key];
            input.addEventListener("change", () => call("PUT", "bridge", { servers: { [s.id]: { toGame: key === "toGame" ? input.checked : s.toGame, fromGame: key === "fromGame" ? input.checked : s.fromGame } } })
              .then(() => { s[key] = input.checked; }).catch((e) => { input.checked = !input.checked; errorDialog(e); }));
            return el("td", {}, input);
          };
          return el("tr", {}, el("td", { text: s.name + (s.connected ? "" : "（未连接）") }), box("toGame"), box("fromGame"));
        })));
      });
      bridge.replaceChildren(...sections);
    }).catch((error) => bridge.replaceChildren(el("p", { class: "error", text: error.message })));
    loadBridge();
  }
}



// ------------------------------------------------------------------ 筛选

// 公共频道按互通组分开（1.7）：顶栏选择互通组，只看这个组的跨服消息；发言也只发到这个组的服务器。
let publicGroup = "";
const withGroup = (state, path, extra = "") => {
  if (state.kind !== "public" || !publicGroup) return path + (extra ? `?${extra}` : "");
  const query = `group=${encodeURIComponent(publicGroup)}`;
  return `${path}?${extra ? extra + "&" : ""}${query}`;
};

function filterDialog(state, jump) {
  const view = openDialog(`${state.title} · 筛选`, { wide: true });
  const sender = el("input", { placeholder: "玩家名（留空 = 所有人）", maxlength: "32", "aria-label": "发言人" });
  const words = el("input", { placeholder: "关键字或表情", maxlength: "100", "aria-label": "关键字" });
  const kind = el("select", { "aria-label": "类型" }, el("option", { value: "", text: "全部消息" }), el("option", { value: "redpacket", text: "红包记录" }),
    el("option", { value: "game", text: "游戏里的聊天" }));
  const today = new Date();
  const earliest = new Date(Date.now() - (state.keepDays || 30) * 86400000);
  const day = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const from = el("input", { type: "date", min: day(earliest), max: day(today), "aria-label": "开始日期" });
  const to = el("input", { type: "date", min: day(earliest), max: day(today), "aria-label": "结束日期" });
  const emoji = el("span", { class: "social-emoji-row" }, ...MOJANGLES_EMOJI.slice(0, 12).map((e) =>
    el("button", { type: "button", class: "social-emoji", text: e, onclick: () => { words.value += e; } })));
  const results = el("div", { class: "social-search-results" });
  const search = async () => {
    const query = new URLSearchParams();
    if (sender.value.trim()) query.set("sender", sender.value.trim());
    if (words.value.trim()) query.set("q", words.value.trim());
    if (kind.value) query.set("kind", kind.value);
    if (from.value) query.set("from", String(new Date(from.value + "T00:00:00").getTime()));
    if (to.value) query.set("to", String(new Date(to.value + "T23:59:59").getTime()));
    results.replaceChildren(el("p", { class: "muted small", text: "查找中…" }));
    try {
      const data = await call("GET", withGroup(state, `channel/${state.id}/search`, String(query)));
      if (!data.messages.length) { results.replaceChildren(el("p", { class: "muted small", text: "没有找到。" })); return; }
      results.replaceChildren(el("p", { class: "muted small", text: data.more ? `显示最近的 ${data.messages.length} 条，缩小范围可以看到更早的。` : `共 ${data.messages.length} 条。` }),
        ...data.messages.map((m) => el("div", { class: "social-search-row" },
          el("span", { class: "muted small", text: `${time(m.created)} · ${m.sender}${m.serverName ? " · " + m.serverName : ""}` }),
          el("div", { class: "social-search-text", translate: "no", "data-i18n-skip": "" },
            m.deleted ? el("span", { class: "muted", text: "（已删除）" }) : m.kind === "redpacket" && m.packet
              ? el("span", {}, "🧧 ", richNode(m.html), el("span", { class: "muted small", text: ` · ${m.packet.total} / ${m.packet.count} 个` }))
              : richNode(m.html)),
          el("button", { type: "button", class: "ghost small", text: "定位到原文", onclick: () => { view.close(); jump(m.id); } }))));
    } catch (error) { results.replaceChildren(el("p", { class: "error", text: error.message })); }
  };
  view.body.append(
    el("div", { class: "form-grid" }, el("label", {}, "发言人", sender), el("label", {}, "关键字 / 表情", words),
      el("label", {}, "类型", kind), el("label", {}, "从", from), el("label", {}, "到", to)),
    el("div", { class: "row gap wrap" }, emoji, el("button", { type: "button", text: "查找", onclick: search })),
    el("p", { class: "muted small", text: `可以查找网页保留的最近 ${state.keepDays || 30} 天的消息；被隐藏的消息只有发送者和协管能找到，被删除的只显示“已删除”。` }),
    results);
  sender.addEventListener("keydown", (e) => { if (e.key === "Enter") search(); });
  words.addEventListener("keydown", (e) => { if (e.key === "Enter") search(); });
}

export async function exportChannel(id, format) {
  const result = await call("GET", `export/${id}?format=${format}`);
  download(result.filename, result.content, result.type);
}

// ------------------------------------------------------------------ 未读位置标注

// 打开频道时在第一条未读消息前标出“以下是新消息”并定位过去；公共频道、私信、团队频道各自开关
// （随账号保存；module_MCwebsite 2.8.0 之前的网页保存在这个浏览器里）。默认开启。
const MARK_KEY = (kind) => `social.unreadMark.${kind === "dm" ? "dm" : kind === "public" ? "public" : "team"}`;
function unreadMarkOn(kind) {
  if (core.pref) return core.pref(MARK_KEY(kind), true) !== false;
  return localStorage.getItem(MARK_KEY(kind)) !== "0";
}
// 这次打开网页时读到的位置：切换标签页后组件会重新加载（那时已经标为已读），标注仍留在原处
const sessionMarks = new Map();
function setUnreadMark(kind, on) {
  if (core.setPref) core.setPref(MARK_KEY(kind), on);
  else localStorage.setItem(MARK_KEY(kind), on ? "1" : "0");
}

// ------------------------------------------------------------------ 聊天视图

// The channel with polling; returns the node. state: a channel state from the backend.
export function chatView(initial, { compact = false, onRead } = {}) {
  let state = initial;
  const root = el("div", { class: `social-chat social-chat-${state.kind}` });
  const head = el("div", { class: "social-chat-head" });
  const list = el("div", { class: "social-messages", "aria-live": "polite" });
  const latest = el("button", { type: "button", class: "social-latest", hidden: "", text: "回到最新消息 ↓", onclick: () => start() });
  const foot = el("div", { class: "social-chat-foot" });
  root.append(head, el("div", { class: "social-messages-wrap" }, list, latest), foot);
  const byId = new Map();
  let since = 0, first = 0, last = 0, timer = null, stopped = false;
  let older = false;        // more before the first loaded message
  let newer = false;        // a jump left a gap after the last loaded message
  let loading = false;

  const refresh = () => poll();
  const bubble = (m) => {
    // mine / other: whose message (own messages on the right, also those sent in game);
    // game: sent from a Minecraft server (grey name, dashed bubble) rather than from the website
    const side = m.kind === "system" ? "system" : (m.mine ? "mine" : "other") + (m.kind === "game" ? " game" : " web");
    const menu = el("span", { class: "social-actions" },
      m.canEdit ? el("button", { type: "button", class: "link small", text: "编辑", onclick: () => edit(m) }) : null,
      m.canDelete ? el("button", { type: "button", class: "link small", text: "删除", onclick: async () => {
        if (!(await confirmDialog("删除消息", "删除这条消息？（会留下删除记录）", { ok: "删除" }))) return;
        try { await call("DELETE", `message/${m.id}`); refresh(); } catch (error) { errorDialog(error); }
      } }) : null,
      m.canHide ? el("button", { type: "button", class: "link small", text: m.hidden ? "取消隐藏" : "隐藏", title: "设为仅协管和发送者可见", onclick: async () => {
        try { await call("POST", `message/${m.id}/hide`, { hidden: !m.hidden }); refresh(); } catch (error) { errorDialog(error); }
      } }) : null,
      m.hasHistory && (m.mine || state.canModerate) ? el("button", { type: "button", class: "link small", text: "记录", onclick: () => historyDialog(m.id) }) : null);
    let body;
    if (m.deleted) body = el("span", { class: "muted", text: "（此消息已被发送者删除）" });
    else if (m.kind === "redpacket" && m.packet) {
      const p = m.packet;
      body = el("button", { type: "button", class: "social-packet" + (p.done ? " done" : ""), onclick: () => packetDialog(p.id, refresh) },
        el("span", { class: "social-packet-icon", text: "🧧" }),
        el("span", {}, richNode(m.html), el("br"),
          el("span", { class: "small", text: p.mine !== null ? `已领 ${p.mine}` : p.refunded ? "已过期" : p.done ? "已领完" : "点击领取" })));
    } else body = richNode(m.html);
    const meta = el("div", { class: "social-meta" },
      m.kind === "system" ? el("span", { text: "系统" }) : nameLink(m.sender),
      m.server ? el("span", { class: "social-server" + (m.serverOnline === false ? " offline" : ""),
        title: m.serverOnline === false ? `${m.server} · 这台服务器现在不在线` : m.server,
        text: m.kind === "game" ? m.serverName : `游戏内 · ${m.serverName}` }) : null,
      el("time", { class: "muted small", text: time(m.created) }),
      m.edited && !m.deleted ? el("span", { class: "muted small", text: "已编辑" }) : null,
      m.hidden ? el("span", { class: "badge warn", text: "已隐藏（仅协管和发送者可见）" }) : null, menu);
    return el("div", { class: `social-msg ${side}`, "data-id": String(m.id) },
      m.kind !== "system" ? avatar(m.sender, m.avatar) : null,
      el("div", { class: "social-msg-main" }, meta, el("div", { class: "social-bubble", translate: "no", "data-i18n-skip": "" }, body)));
  };
  const edit = (m) => {
    const view = openDialog("编辑消息");
    const box = composer({ maxChars: state.maxChars, onSend: async (html) => {
      await call("PUT", `message/${m.id}`, { html }); view.close(); refresh();
    } });
    box.input.append(richNode(m.html));
    view.body.append(box.node, el("p", { class: "muted small", text: "编辑后会显示“已编辑”，并留下修改记录。" }));
  };
  const place = (m) => {
    const node = bubble(m);
    const old = byId.get(m.id);
    byId.set(m.id, node);
    first = first ? Math.min(first, m.id) : m.id;
    last = Math.max(last, m.id);
    if (old) { old.replaceWith(node); return false; }
    const next = [...byId.keys()].filter((id) => id > m.id).sort((a, b) => a - b)[0];
    const nextNode = next !== undefined ? byId.get(next) : null;
    if (nextNode && nextNode.isConnected && nextNode !== node) list.insertBefore(node, nextNode); else list.append(node);
    return true;
  };
  const remove = (id) => { const node = byId.get(id); if (node) node.remove(); byId.delete(id); };
  const atBottom = () => list.scrollHeight - list.scrollTop - list.clientHeight < 60;
  const markRead = () => {
    if (last && document.visibilityState === "visible" && !newer) {
      call("POST", `channel/${state.id}/read`, { id: last, group: publicGroup }).then(() => onRead && onRead()).catch(() => {});
    }
  };
  const apply = (data, { poll: polled = false } = {}) => {
    const stick = atBottom();
    let added = false;
    for (const m of data.messages) {
      // after a jump, new messages are not appended below the gap; "回到最新消息" reloads them
      if (polled && newer && !byId.has(m.id) && m.id > last) { latest.hidden = false; continue; }
      added = place(m) || added;
    }
    for (const id of data.removed || []) remove(id);
    if (data.now) since = data.now;
    if (added && stick && !newer) list.scrollTop = list.scrollHeight;
    if (added) markRead();
    if (data.channel) { const changed = JSON.stringify(data.channel) !== JSON.stringify(state); state = data.channel; if (changed) drawChrome(); }
  };
  // 顶栏的互通组标签（1.8.0，横向排布，像私信的会话一样显示未读数）；选择记在账号里
  const groupPicker = () => {
    const groups = state.kind === "public" ? state.groups || [] : [];
    if (!groups.some((g) => g.id === publicGroup)) {
      const saved = core.pref ? core.pref("social.publicGroup", "") : "";
      publicGroup = (groups.find((g) => g.id === saved) || groups.find((g) => g.matrix) || groups[0] || { id: "" }).id;
    }
    if (groups.length < 2 && !state.canRenameGroups) return null;
    const label = (g) => g.name || g.id || "公共频道";
    const select = groups.length > 1 ? el("span", { class: "chips social-group-tabs", role: "tablist", "aria-label": "互通组" },
      ...groups.map((g) => el("button", { type: "button", role: "tab", "aria-selected": String(g.id === publicGroup),
        class: "chip" + (g.id === publicGroup ? " active" : ""), title: "只看这个互通组的跨服消息",
        onclick: () => { if (g.id === publicGroup) return; publicGroup = g.id; if (core.setPref) core.setPref("social.publicGroup", g.id); start(); } },
      label(g), g.unread && g.id !== publicGroup ? el("span", { class: "social-unread", text: String(g.unread) }) : null))) : null;
    const rename = state.canRenameGroups ? el("button", { type: "button", class: "ghost small", text: "✎", title: "修改互通组名称（owner）",
      onclick: async () => {
        const current = groups.find((g) => g.id === publicGroup);
        const name = await promptDialog("互通组名称", `互通组 ${publicGroup} 的显示名称（留空恢复为 ${publicGroup}；互通组本身不变）`,
          { value: current && current.name !== current.id ? current.name : "", maxLength: 32, ok: "保存" });
        if (name === null) return;
        try { await call("PUT", "groups", { id: publicGroup, name: name.trim() }); refresh(); } catch (error) { errorDialog(error); }
      } }) : null;
    return el("span", { class: "row gap social-group" }, select || el("span", { class: "muted small", text: label(groups[0] || {}) }), rename);
  };
  const drawChrome = () => {
    const tools = el("span", { class: "row gap" },
      state.canRead ? el("button", { type: "button", class: "ghost small", text: "🔍 筛选", title: "按人、关键字 / 表情、红包或日期查找消息",
        onclick: () => filterDialog(state, jump) }) : null,
      state.kind === "public" && !state.isAdmin && state.joined
        ? el("button", { type: "button", class: "ghost small", text: "退出频道", onclick: async () => { if (!(await confirmDialog("退出频道", "退出公共频道？之后看不到频道消息，可以随时重新加入。", { ok: "退出" }))) return; state = (await call("POST", `channel/${state.id}/leave`)).channel; start(); } })
        : null,
      state.canRead ? el("button", { type: "button", class: "ghost small social-mark-toggle", "aria-pressed": String(unreadMarkOn(state.kind)),
        text: unreadMarkOn(state.kind) ? "未读标注：开" : "未读标注：关",
        title: `打开${state.kind === "dm" ? "私信" : state.kind === "public" ? "公共频道" : "团队频道"}时标出并定位到第一条未读消息（${state.kind === "dm" ? "所有私信" : "这类频道"}共用这个开关）`,
        onclick: () => { setUnreadMark(state.kind, !unreadMarkOn(state.kind)); drawChrome(); if (!unreadMarkOn(state.kind)) for (const n of list.querySelectorAll(".social-new-mark")) n.remove(); } }) : null,
      state.canModerate ? el("button", { type: "button", class: "ghost small", text: "管理", onclick: () => moderationDialog(state) }) : null,
      state.canRead ? el("button", { type: "button", class: "ghost small", text: "导出", title: "导出聊天记录（HTML）", onclick: () => exportChannel(state.id, "html").catch(errorDialog) }) : null);
    head.replaceChildren(...[el("strong", { text: state.title }), groupPicker(),
      state.members !== undefined ? el("span", { class: "muted small", text: `${state.members} 人` }) : null,
      state.isAdmin && !state.joined && state.kind !== "dm" ? el("span", { class: "badge", text: "owner 查看" }) : null, tools]
      .filter(Boolean));
    if (compact) head.hidden = true;
    foot.replaceChildren();
    if (state.canSend) {
      const box = composer({ maxChars: state.maxChars, onSend: async (html) => {
        await call("POST", `channel/${state.id}/messages`, { html, group: publicGroup });
        if (newer) start(); else refresh();
      } });
      if (state.redPackets) box.toolbar.append(el("button", { type: "button", class: "ghost small", text: "🧧 红包", onclick: () => redPacketDialog(state, refresh) }));
      foot.append(box.node);
    } else if (state.canRead) {
      foot.append(el("p", { class: "muted small", text: state.why || "你不能在这里发言。" }));
    }
  };
  const poll = async () => {
    if (stopped) return;
    if (!root.isConnected && since) { stopped = true; return; }
    try { apply(await call("GET", withGroup(state, `channel/${state.id}`, `since=${since}`)), { poll: true }); }
    catch (error) { if (!since) list.replaceChildren(el("p", { class: "error", text: error.message })); }
  };
  // Scrolled to the top: the 100 before; to the bottom after a jump: the 100 after.
  const edge = el("p", { class: "muted small social-edge" });
  const loadOlder = async () => {
    if (loading || !older) return;
    loading = true;
    try {
      const data = await call("GET", withGroup(state, `channel/${state.id}`, `before=${first}`));
      const height = list.scrollHeight, top = list.scrollTop;
      for (const m of data.messages) place(m);
      older = data.more;
      list.scrollTop = top + list.scrollHeight - height;
      edgeText();
    } finally { loading = false; }
  };
  const loadNewer = async () => {
    if (loading || !newer) return;
    loading = true;
    try {
      const data = await call("GET", withGroup(state, `channel/${state.id}`, `after=${last}`));
      for (const m of data.messages) place(m);
      if (!data.more) { newer = false; latest.hidden = true; markRead(); }
    } finally { loading = false; }
  };
  const edgeText = () => {
    edge.textContent = older ? "向上滚动加载更早的消息…" : `已经到网页保留的最早消息（最近 ${state.keepDays || 30} 天）。`;
    if (list.firstChild !== edge) list.prepend(edge);
  };
  list.addEventListener("scroll", () => {
    if (list.scrollTop < 40) loadOlder();
    if (newer && list.scrollHeight - list.scrollTop - list.clientHeight < 40) loadNewer();
  });
  const reset = () => {
    clearInterval(timer);
    byId.clear();
    list.replaceChildren();
    since = 0; first = 0; last = 0; newer = false; older = false;
    latest.hidden = true;
  };
  const jump = async (id) => {
    try {
      const data = await call("GET", withGroup(state, `channel/${state.id}`, `around=${id}`));
      reset();
      for (const m of data.messages) place(m);
      older = data.older;
      newer = data.newer;
      latest.hidden = !newer;
      edgeText();
      since = data.now;
      const target = byId.get(id);
      if (target) {
        target.scrollIntoView({ block: "center" });
        target.classList.add("social-found");
        setTimeout(() => target.classList.remove("social-found"), 2500);
      }
      timer = setInterval(() => { if (!root.isConnected) { clearInterval(timer); stopped = true; return; } poll(); }, 3000);
    } catch (error) { errorDialog(error); }
  };
  const start = async () => {
    reset();
    drawChrome();
    if (!state.canRead) {
      if (state.kind === "public" && !state.banned) {
        list.append(el("div", { class: "social-join" }, el("p", { text: "加入公共频道后可以看到和发送消息。" }),
          el("button", { type: "button", text: "加入频道", onclick: async () => {
            try { state = (await call("POST", `channel/${state.id}/join`)).channel; start(); } catch (error) { errorDialog(error); }
          } })));
      } else list.append(el("p", { class: "muted", text: state.banned ? "你已被这个频道拉黑。" : "你不能查看这个频道。" }));
      return;
    }
    try {
      let data = await call("GET", withGroup(state, `channel/${state.id}`));
      const markKey = `${state.id}\n${publicGroup}`;
      if (!sessionMarks.has(markKey)) sessionMarks.set(markKey, data.lastRead || 0);
      const lastRead = unreadMarkOn(state.kind) ? Math.min(sessionMarks.get(markKey), data.lastRead || 0) : 0;
      const unreadOf = (messages) => messages.find((m) => m.id > lastRead && !m.mine && m.kind !== "system");
      let mark = lastRead ? unreadOf(data.messages) : null;
      if (lastRead && data.more && data.messages.length && data.messages[0].id > lastRead + 1) {
        // 未读的比最近 100 条还多：从读到的位置开始加载
        const around = await call("GET", withGroup(state, `channel/${state.id}`, `around=${lastRead}`));
        const first = unreadOf(around.messages);
        if (first) {
          for (const m of around.messages) place(m);
          older = around.older; newer = around.newer; latest.hidden = !newer; since = around.now;
          mark = first;
          data = null;
        }
      }
      if (data) {
        older = data.more;
        apply(data);
        if (!data.messages.length) list.append(el("p", { class: "muted small social-empty", text: "还没有消息。" }));
      }
      edgeText();
      const node = mark ? byId.get(mark.id) : null;
      if (node) {
        const divider = el("div", { class: "social-new-mark", role: "separator", text: "以下是新消息" });
        list.insertBefore(divider, node);
        list.scrollTop = Math.max(0, divider.offsetTop - list.offsetTop - 8);
        if (!newer) markRead();
      } else list.scrollTop = list.scrollHeight;
    } catch (error) { list.replaceChildren(el("p", { class: "error", text: error.message })); return; }
    timer = setInterval(() => { if (!root.isConnected) { clearInterval(timer); stopped = true; return; } poll(); }, 3000);
  };
  start();
  return root;
}
