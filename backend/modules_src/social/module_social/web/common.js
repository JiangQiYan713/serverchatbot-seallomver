// module_social 网页的公共部分：请求、安全的富文本 / Markdown 渲染、个人主页弹窗、聊天视图（气泡、编辑、协管、红包、轮询）。
// 所有文字都用 textContent / DOM 写入，不使用 innerHTML。
"use strict";
import { api, el, openDialog, time } from "/assets/js/core.js";

export const BASE = "/api/ext/social/";
export const call = (method, path, body) => api(method, BASE + path, body);

// The page's own stylesheet for these widgets, before the player's CSS so it can be restyled.
(function addStylesheet() {
  if (document.getElementById("social-css")) return;
  const link = el("link", { rel: "stylesheet", href: "/ext/social/social.css", id: "social-css" });
  const user = document.getElementById("user-css");
  if (user) user.before(link); else document.head.append(link);
})();

export async function upload(path, file) {
  const response = await fetch(BASE + path, {
    method: "POST", credentials: "same-origin", body: file,
    headers: { "X-Requested-With": "mcweb", "Content-Type": file.type || "application/octet-stream",
      "X-File-Name": encodeURIComponent(file.name || "file") },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `上传失败（${response.status}）`);
  return data;
}

export function download(filename, content, type) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = el("a", { href: url, download: filename });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function avatar(name, src, onclick) {
  return el("img", { class: "social-avatar", src: src || `/api/head/${encodeURIComponent(name)}.png`, alt: "",
    title: name, loading: "lazy", onclick: onclick || (() => openProfile(name)) });
}

export function nameLink(name) {
  return el("button", { type: "button", class: "link social-name", text: name, title: "查看个人主页", onclick: () => openProfile(name) });
}

// ------------------------------------------------------------------ rich text (the backend's allow-listed HTML)

const RICH_TAGS = { B: "b", I: "i", U: "u", DEL: "del", CODE: "code" };

export function richNode(html) {
  const doc = new DOMParser().parseFromString(`<div>${html || ""}</div>`, "text/html");
  const out = el("span", { class: "social-rich" });
  const walk = (source, target) => {
    for (const node of source.childNodes) {
      if (node.nodeType === Node.TEXT_NODE) { target.append(document.createTextNode(node.nodeValue)); continue; }
      if (node.nodeType !== Node.ELEMENT_NODE) continue;
      if (node.tagName === "BR") { target.append(el("br")); continue; }
      let copy = null;
      if (RICH_TAGS[node.tagName]) copy = el(RICH_TAGS[node.tagName]);
      else if (node.tagName === "SPAN") {
        copy = el("span");
        const color = node.getAttribute("data-mx-color");
        if (color && /^#[0-9a-fA-F]{6}$/.test(color)) copy.style.color = color;
        if (node.hasAttribute("data-mx-spoiler")) copy.className = "social-spoiler";
      }
      if (copy) { walk(node, copy); target.append(copy); } else walk(node, target);
    }
  };
  walk(doc.body.firstChild, out);
  return out;
}

// ------------------------------------------------------------------ Markdown (+ {{变量}})

const INLINE = /(\{\{\s*[a-z.]+(?:\s+[^{}\s]+){0,3}\s*\}\})|\*\*(.+?)\*\*|~~(.+?)~~|\*(.+?)\*|`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/;

function inline(text, variable) {
  const out = [];
  let rest = text;
  while (rest) {
    const match = INLINE.exec(rest);
    if (!match) { out.push(document.createTextNode(rest)); break; }
    if (match.index) out.push(document.createTextNode(rest.slice(0, match.index)));
    if (match[1]) out.push(variable(match[1]));
    else if (match[2]) out.push(el("strong", {}, inline(match[2], variable)));
    else if (match[3]) out.push(el("del", {}, inline(match[3], variable)));
    else if (match[4]) out.push(el("em", {}, inline(match[4], variable)));
    else if (match[5]) out.push(el("code", { text: match[5] }));
    else if (match[6]) out.push(el("a", { href: match[7], target: "_blank", rel: "noopener noreferrer nofollow" }, inline(match[6], variable)));
    rest = rest.slice(match.index + match[0].length);
  }
  return out;
}

// variable(token) → a Node for "{{名称 参数}}" (the token text itself when unknown)
export function markdown(source, variable = (t) => document.createTextNode(t)) {
  const root = el("div", { class: "social-markdown" });
  const lines = String(source || "").replace(/\r/g, "").split("\n");
  let list = null, quote = null, paragraph = [];
  const flush = () => {
    if (paragraph.length) {
      const p = el("p");
      paragraph.forEach((line, i) => { if (i) p.append(el("br")); p.append(...inline(line, variable)); });
      (quote || root).append(p);
      paragraph = [];
    }
  };
  const endBlocks = () => { flush(); list = null; quote = null; };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (/^```/.test(line)) {
      endBlocks();
      const code = [];
      for (i++; i < lines.length && !/^```/.test(lines[i]); i++) code.push(lines[i]);
      root.append(el("pre", {}, el("code", { text: code.join("\n") })));
      continue;
    }
    let match;
    if (!line.trim()) { endBlocks(); continue; }
    if ((match = /^(#{1,4})\s+(.*)$/.exec(line))) {
      endBlocks();
      root.append(el(`h${Math.min(6, match[1].length + 2)}`, {}, inline(match[2], variable)));
    } else if (/^(-{3,}|\*{3,})\s*$/.test(line)) {
      endBlocks();
      root.append(el("hr"));
    } else if ((match = /^>\s?(.*)$/.exec(line))) {
      flush(); list = null;
      if (!quote) { quote = el("blockquote"); root.append(quote); }
      paragraph.push(match[1]);
    } else if ((match = /^\s*([-*+]|\d+\.)\s+(.*)$/.exec(line))) {
      flush(); quote = null;
      const ordered = /\d/.test(match[1]);
      if (!list || list.tagName !== (ordered ? "OL" : "UL")) { list = el(ordered ? "ol" : "ul"); root.append(list); }
      list.append(el("li", {}, inline(match[2], variable)));
    } else {
      if (list) list = null;
      paragraph.push(line);
    }
  }
  flush();
  return root;
}

// ------------------------------------------------------------------ 个人主页弹窗

function profileVariable(data) {
  return (token) => {
    const match = /^\{\{\s*([a-z.]+)((?:\s+[^{}\s]+){0,3})\s*\}\}$/.exec(token);
    if (!match) return document.createTextNode(token);
    const name = match[1];
    const words = [], named = {};
    for (const word of match[2].trim().split(/\s+/).filter(Boolean)) {
      const at = word.indexOf("=");
      if (at > 0) named[word.slice(0, at)] = word.slice(at + 1); else words.push(word);
    }
    const vars = data.vars || {};
    if (name === "head") return el("img", { class: "social-md-head", src: data.avatar, alt: data.name });
    if (name === "skin") return el("img", { class: "social-md-skin", src: `/api/head/${encodeURIComponent(data.name)}.png?body=1`, alt: `${data.name} 的皮肤` });
    if (name === "image" || name === "gif" || name === "file") {
      const item = (data.attachments || {})[(words[0] || "").toLowerCase()];
      if (!item) return el("span", { class: "muted small", text: `[没有附件 ${words[0] || ""}]` });
      if (name === "file" || item.kind === "file") return el("a", { href: item.url, class: "social-md-file", text: `📎 ${item.filename}` });
      return el("img", { class: "social-md-image", src: item.url, alt: item.filename, loading: "lazy" });
    }
    if (name === "inventory") {
      const box = el("div", { class: "social-md-inventory" });
      const server = named.server || (data.inventoryServers || [])[0] || "";
      import("/assets/js/widgets/inventory.js").then((m) => m.loadInventory(box, data.name, server))
        .catch((e) => box.replaceChildren(el("p", { class: "error", text: e.message })));
      return box;
    }
    if (name === "papi") {
      const papi = vars.papi || {};
      const key = named.server ? `${words[0]}@${named.server}` : words[0];
      return el("span", { class: "social-md-var", text: String(papi[key] ?? papi[words[0]] ?? "—") });
    }
    if (name in vars) return el("span", { class: "social-md-var", text: String(vars[name]) });
    return document.createTextNode(token);
  };
}

export function renderProfileBody(data) {
  if (!data.canView) return el("p", { class: "muted", text: `${data.name} 没有对你公开个人主页。` });
  if (!data.markdown.trim()) return el("p", { class: "muted", text: `${data.name} 还没有写个人主页。` });
  return markdown(data.markdown, profileVariable(data));
}

export async function openProfile(name, { onChange } = {}) {
  const view = openDialog(`${name} 的个人主页`, { wide: true, onClose: onChange });
  view.body.append(el("p", { class: "muted", text: "读取中…" }));
  let data;
  try {
    data = await call("GET", `profile/${encodeURIComponent(name)}`);
  } catch (error) {
    view.body.replaceChildren(el("p", { class: "error", text: error.message }));
    return;
  }
  const message = el("p", { class: "muted small", role: "status" });
  const act = (label, fn, extra = "") => el("button", { type: "button", class: "ghost small " + extra, text: label, onclick: async () => {
    try { await fn(); view.close(); openProfile(name, { onChange }); } catch (error) { message.textContent = error.message; }
  } });
  const r = data.relation;
  const tools = data.self ? [el("span", { class: "muted small", text: "这是你自己的主页（在“个人主页”组件里编辑）" })] : [
    data.canFollow ? act(r.followedBy ? "回关" : "关注", () => call("POST", "follow", { name: data.name })) : null,
    r.following ? act("取消关注", () => call("DELETE", `follow/${encodeURIComponent(data.name)}`)) : null,
    data.canDm ? el("span", { class: "badge", text: "好友 · 可以在“私信”组件里聊天" }) : r.friend ? el("span", { class: "badge", text: "好友" }) : null,
    r.blocked ? act("原谅（取消拉黑）", () => call("DELETE", `block/${encodeURIComponent(data.name)}`))
      : act("拉黑", async () => { if (!confirm(`拉黑 ${data.name}？互相的关注会被取消，TA 不能再关注你、给你发私信，你也看不到 TA 的消息。`)) throw new Error("已取消"); await call("POST", "block", { name: data.name }); }, "danger"),
  ];
  view.tools.append(el("div", { class: "row gap wrap social-profile-head" },
    el("img", { class: "social-avatar big", src: data.avatar, alt: "" }),
    el("div", {}, el("strong", { text: data.name }), el("div", { class: "muted small", text: data.status || "" })),
    ...tools), message);
  view.body.replaceChildren(renderProfileBody(data));
}

// ------------------------------------------------------------------ 富文本输入框

const COLORS = ["#E53935", "#FB8C00", "#FDD835", "#43A047", "#1E88E5", "#8E24AA", "#6D4C41", "#757575"];

export function composer({ placeholder = "输入消息，Enter 发送，Shift+Enter 换行", onSend, maxChars = 2000 }) {
  const input = el("div", { class: "social-input", contenteditable: "true", role: "textbox", "aria-multiline": "true",
    "data-placeholder": placeholder });
  const command = (name, value) => () => { input.focus(); document.execCommand("styleWithCSS", false, false); document.execCommand(name, false, value); };
  const colors = el("span", { class: "social-colors" }, ...COLORS.map((c) => {
    const button = el("button", { type: "button", class: "social-color", title: c, onclick: command("foreColor", c) });
    button.style.background = c;
    return button;
  }));
  const counter = el("span", { class: "muted small" });
  const send = el("button", { type: "button", text: "发送" });
  const submit = async () => {
    const text = input.innerText.trim();
    if (!text) return;
    if (text.length > maxChars) { counter.textContent = `超过 ${maxChars} 字`; return; }
    send.disabled = true;
    try { await onSend(input.innerHTML); input.replaceChildren(); counter.textContent = ""; }
    catch (error) { counter.textContent = error.message; }
    send.disabled = false;
    input.focus();
  };
  send.addEventListener("click", submit);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); submit(); }
  });
  input.addEventListener("paste", (event) => {   // paste as plain text
    event.preventDefault();
    document.execCommand("insertText", false, event.clipboardData.getData("text/plain"));
  });
  const toolbar = el("div", { class: "social-toolbar" },
    el("button", { type: "button", class: "ghost small", title: "粗体", onclick: command("bold") }, el("b", { text: "B" })),
    el("button", { type: "button", class: "ghost small", title: "斜体", onclick: command("italic") }, el("i", { text: "I" })),
    el("button", { type: "button", class: "ghost small", title: "下划线", onclick: command("underline") }, el("u", { text: "U" })),
    el("button", { type: "button", class: "ghost small", title: "删除线", onclick: command("strikeThrough") }, el("del", { text: "S" })),
    colors, el("button", { type: "button", class: "ghost small", text: "清除格式", onclick: command("removeFormat") }));
  return { node: el("div", { class: "social-composer" }, toolbar, input, el("div", { class: "row gap social-send" }, counter, send)), input, toolbar };
}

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
    const mean = Number(total.value) / Math.max(1, Number(count.value));
    note.textContent = mode.value === "random"
      ? `每个平均 ${mean.toFixed(1)}，标准差默认是平均值的 ${state.sigmaPercent}%（${(mean * state.sigmaPercent / 100).toFixed(1)}）；每个至少 1。`
      : `每个 ${Math.floor(mean)}（除不尽的给前几个）。`;
    sigma.disabled = mode.value !== "random";
  };
  [count, total, mode, sigma].forEach((x) => x.addEventListener("input", hint));
  hint();
  view.body.append(el("div", { class: "form-grid" },
    el("label", {}, "个数", count), el("label", {}, `总金额（${state.coin}）`, total), el("label", {}, "类型", mode),
    el("label", {}, "标准差", sigma), el("label", { class: "wide" }, "祝福语", text)), note,
    el("p", { class: "muted small", text: `发出后立即从你的余额扣除；${state.refundHours} 小时内没领完的部分退还给你。` }));
  view.foot.append(el("button", { type: "button", text: "发红包", onclick: async () => {
    try {
      await call("POST", `channel/${state.id}/redpacket`, { count: Math.floor(Number(count.value)), total: Math.floor(Number(total.value)),
        mode: mode.value, sigma: sigma.value === "" ? null : Number(sigma.value), text: text.value });
      view.close(); refresh();
    } catch (error) { note.textContent = error.message; }
  } }));
}

function moderationDialog(state) {
  const view = openDialog(`${state.title} · 管理`, { wide: true });
  const message = el("p", { class: "muted small", role: "status" });
  const target = el("input", { placeholder: "玩家名", maxlength: "32" });
  const minutes = el("input", { type: "number", min: "0", value: "10", "aria-label": "禁言分钟" });
  const run = (fn) => async () => { try { await fn(); message.textContent = "已完成。"; load(); } catch (error) { message.textContent = error.message; } };
  const list = el("div", { class: "social-members" });
  const load = () => call("GET", `channel/${state.id}/members`).then((data) => {
    list.replaceChildren(el("table", { class: "social-table" }, el("tr", {}, el("th", { text: "玩家" }), el("th", { text: "状态" }), el("th", { text: "" })),
      ...data.members.filter((m) => m.moderator || m.muted || m.banned).map((m) => el("tr", {},
        el("td", { text: m.name }),
        el("td", { text: [m.moderator ? "协管" : "", m.muted ? (m.mutedForever ? "永久禁言" : `禁言到 ${time(m.mutedUntil)}`) : "", m.banned ? "已拉黑" : ""].filter(Boolean).join("、") }),
        el("td", {},
          m.muted ? el("button", { type: "button", class: "ghost small", text: "解除禁言", onclick: run(() => call("POST", `channel/${state.id}/mute`, { name: m.name, seconds: null })) }) : null,
          m.banned ? el("button", { type: "button", class: "ghost small", text: "解除拉黑", onclick: run(() => call("POST", `channel/${state.id}/ban`, { name: m.name, banned: false })) }) : null,
          m.moderator && state.isAdmin ? el("button", { type: "button", class: "ghost small", text: "取消协管", onclick: run(() => call("PUT", "moderator", { name: m.name, moderator: false })) }) : null)))));
  }).catch((error) => list.replaceChildren(el("p", { class: "error", text: error.message })));
  load();
  view.body.append(
    el("h3", { text: "禁言 / 拉黑" }),
    el("p", { class: "muted small", text: "只能管理权限比你低的人（玩家 20、协管 50、owner 100）。禁言 0 分钟 = 永久；被拉黑的人看不到之后的消息，也不能发言。" }),
    el("div", { class: "row gap wrap" }, target, minutes, el("span", { class: "muted small", text: "分钟" }),
      el("button", { type: "button", class: "ghost", text: "禁言", onclick: run(() => call("POST", `channel/${state.id}/mute`, { name: target.value.trim(), seconds: Math.max(0, Number(minutes.value)) * 60 })) }),
      state.kind === "public" ? el("button", { type: "button", class: "ghost danger", text: "拉黑", onclick: run(() => { if (!confirm(`在${state.title}拉黑 ${target.value.trim()}？`)) throw new Error("已取消"); return call("POST", `channel/${state.id}/ban`, { name: target.value.trim(), banned: true }); }) }) : null,
      state.isAdmin && state.kind === "public" ? el("button", { type: "button", class: "ghost", text: "设为协管", onclick: run(() => call("PUT", "moderator", { name: target.value.trim(), moderator: true })) }) : null),
    message, list);
  if (state.kind === "public") {
    const bridge = el("div", { class: "social-bridge" }, el("p", { class: "muted small", text: "读取服务器…" }));
    view.body.append(el("h3", { text: "与游戏聊天互通" }),
      el("p", { class: "muted small", text: "“网页 → 游戏”：频道里的消息显示在这台服务器的聊天栏；“游戏 → 网页”：这台服务器的聊天显示在频道里（标注服务器）。" }), bridge);
    call("GET", "bridge").then((data) => {
      if (!data.servers.length) { bridge.replaceChildren(el("p", { class: "muted small", text: "没有装了 2.1.0+ 插件的服务器连接到后台。" })); return; }
      bridge.replaceChildren(el("table", { class: "social-table" }, el("tr", {}, el("th", { text: "服务器" }), el("th", { text: "网页 → 游戏" }), el("th", { text: "游戏 → 网页" })),
        ...data.servers.map((s) => {
          const box = (key) => {
            const input = el("input", { type: "checkbox" });
            input.checked = s[key];
            input.addEventListener("change", () => call("PUT", "bridge", { servers: { [s.id]: { toGame: key === "toGame" ? input.checked : s.toGame, fromGame: key === "fromGame" ? input.checked : s.fromGame } } })
              .then(() => { s[key] = input.checked; }).catch((e) => { input.checked = !input.checked; alert(e.message); }));
            return el("td", {}, input);
          };
          return el("tr", {}, el("td", { text: s.name + (s.connected ? "" : "（未连接）") }), box("toGame"), box("fromGame"));
        })));
    }).catch((error) => bridge.replaceChildren(el("p", { class: "error", text: error.message })));
  }
}

export async function exportChannel(id, format) {
  const result = await call("GET", `export/${id}?format=${format}`);
  download(result.filename, result.content, result.type);
}

// The channel with polling; returns the node. state: a channel state from the backend.
export function chatView(initial, { compact = false, onRead } = {}) {
  let state = initial;
  const root = el("div", { class: `social-chat social-chat-${state.kind}` });
  const head = el("div", { class: "social-chat-head" });
  const list = el("div", { class: "social-messages", "aria-live": "polite" });
  const foot = el("div", { class: "social-chat-foot" });
  root.append(head, list, foot);
  const byId = new Map();
  let since = 0, first = 0, timer = null, stopped = false;

  const refresh = () => poll();
  const bubble = (m) => {
    const side = m.kind === "game" ? "game" : m.kind === "system" ? "system" : m.mine ? "mine" : "other";
    const menu = el("span", { class: "social-actions" },
      m.canEdit ? el("button", { type: "button", class: "link small", text: "编辑", onclick: () => edit(m) }) : null,
      m.canDelete ? el("button", { type: "button", class: "link small", text: "删除", onclick: async () => {
        if (!confirm("删除这条消息？（会留下删除记录）")) return;
        try { await call("DELETE", `message/${m.id}`); refresh(); } catch (error) { alert(error.message); }
      } }) : null,
      m.canHide ? el("button", { type: "button", class: "link small", text: m.hidden ? "取消隐藏" : "隐藏", title: "设为仅协管和发送者可见", onclick: async () => {
        try { await call("POST", `message/${m.id}/hide`, { hidden: !m.hidden }); refresh(); } catch (error) { alert(error.message); }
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
      m.server ? el("span", { class: "social-server", text: m.kind === "game" ? m.serverName : `游戏内 · ${m.serverName}` }) : null,
      el("time", { class: "muted small", text: time(m.created) }),
      m.edited && !m.deleted ? el("span", { class: "muted small", text: "已编辑" }) : null,
      m.hidden ? el("span", { class: "badge warn", text: "已隐藏（仅协管和发送者可见）" }) : null, menu);
    return el("div", { class: `social-msg ${side}`, "data-id": String(m.id) },
      m.kind !== "system" ? avatar(m.sender, m.avatar) : null,
      el("div", { class: "social-msg-main" }, meta, el("div", { class: "social-bubble" }, body)));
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
    if (old) { old.replaceWith(node); return false; }
    const next = [...byId.keys()].filter((id) => id > m.id).sort((a, b) => a - b)[0];
    const nextNode = next !== undefined ? byId.get(next) : null;
    if (nextNode && nextNode.isConnected && nextNode !== node) list.insertBefore(node, nextNode); else list.append(node);
    return true;
  };
  const atBottom = () => list.scrollHeight - list.scrollTop - list.clientHeight < 60;
  const apply = (data) => {
    const stick = atBottom();
    let added = false;
    for (const m of data.messages) added = place(m) || added;
    for (const id of data.removed || []) { const node = byId.get(id); if (node) node.remove(); byId.delete(id); }
    since = data.now;
    if (added && stick) list.scrollTop = list.scrollHeight;
    const last = Math.max(0, ...byId.keys());
    if (added && last && document.visibilityState === "visible") call("POST", `channel/${state.id}/read`, { id: last }).then(() => onRead && onRead()).catch(() => {});
    if (data.channel) { const changed = JSON.stringify(data.channel) !== JSON.stringify(state); state = data.channel; if (changed) drawChrome(); }
  };
  const drawChrome = () => {
    const tools = el("span", { class: "row gap" },
      state.kind === "public" && !state.isAdmin ? (state.joined
        ? el("button", { type: "button", class: "ghost small", text: "退出频道", onclick: async () => { if (!confirm("退出公共频道？之后看不到频道消息，可以随时重新加入。")) return; state = (await call("POST", `channel/${state.id}/leave`)).channel; start(); } })
        : null) : null,
      state.canModerate ? el("button", { type: "button", class: "ghost small", text: "管理", onclick: () => moderationDialog(state) }) : null,
      state.canRead ? el("button", { type: "button", class: "ghost small", text: "导出", title: "导出聊天记录（HTML）", onclick: () => exportChannel(state.id, "html").catch((e) => alert(e.message)) }) : null);
    head.replaceChildren(...[el("strong", { text: state.title }),
      state.members !== undefined ? el("span", { class: "muted small", text: `${state.members} 人` }) : null,
      state.isAdmin && !state.joined && state.kind !== "dm" ? el("span", { class: "badge", text: "owner 查看" }) : null, tools]
      .filter(Boolean));
    if (compact) head.hidden = true;
    foot.replaceChildren();
    if (state.canSend) {
      const box = composer({ maxChars: state.maxChars, onSend: async (html) => { await call("POST", `channel/${state.id}/messages`, { html }); refresh(); } });
      if (state.redPackets) box.toolbar.append(el("button", { type: "button", class: "ghost small", text: "🧧 红包", onclick: () => redPacketDialog(state, refresh) }));
      foot.append(box.node);
    } else if (state.canRead) {
      foot.append(el("p", { class: "muted small", text: state.why || "你不能在这里发言。" }));
    }
  };
  const poll = async () => {
    if (stopped) return;
    if (!root.isConnected && since) { stopped = true; return; }
    try {
      const data = await call("GET", `channel/${state.id}?since=${since}`);
      apply(data);
    } catch (error) {
      if (!since) list.replaceChildren(el("p", { class: "error", text: error.message }));
    }
  };
  const loadOlder = el("button", { type: "button", class: "ghost small social-older", text: "更早的消息", onclick: async () => {
    const data = await call("GET", `channel/${state.id}?before=${first}`);
    const height = list.scrollHeight;
    for (const m of data.messages) place(m);
    first = Math.min(first, ...data.messages.map((m) => m.id));
    loadOlder.hidden = !data.more;
    list.scrollTop += list.scrollHeight - height;
  } });
  const start = async () => {
    clearInterval(timer);
    byId.clear();
    list.replaceChildren();
    since = 0;
    drawChrome();
    if (!state.canRead) {
      if (state.kind === "public" && !state.banned) {
        list.append(el("div", { class: "social-join" }, el("p", { text: "加入公共频道后可以看到和发送消息。" }),
          el("button", { type: "button", text: "加入频道", onclick: async () => {
            try { state = (await call("POST", `channel/${state.id}/join`)).channel; start(); } catch (error) { alert(error.message); }
          } })));
      } else list.append(el("p", { class: "muted", text: state.banned ? "你已被这个频道拉黑。" : "你不能查看这个频道。" }));
      return;
    }
    try {
      const data = await call("GET", `channel/${state.id}`);
      list.append(loadOlder);
      loadOlder.hidden = !data.more;
      first = Math.min(...data.messages.map((m) => m.id), Infinity);
      apply(data);
      if (!data.messages.length) list.append(el("p", { class: "muted small social-empty", text: "还没有消息。" }));
      list.scrollTop = list.scrollHeight;
    } catch (error) { list.replaceChildren(el("p", { class: "error", text: error.message })); return; }
    timer = setInterval(() => { if (!root.isConnected) { clearInterval(timer); stopped = true; return; } poll(); }, 3000);
  };
  start();
  return root;
}
