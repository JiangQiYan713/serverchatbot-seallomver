// 公共工具：请求、DOM 构造、格式化、当前登录信息 me。所有文字都用 textContent 写入页面。
"use strict";

export const TIER_NAMES = { guest: "游客", player: "玩家", op: "OP", owner: "Owner" };

// The tag on a widget's title bar: who sees it, and management parts for higher roles inside.
export function tierTag(widget) {
  const extras = widget.extras || [];
  const parts = extras.filter((x) => x !== widget.tier && !(widget.tier === "owner"))
    .map((x) => (x === "owner" ? "Owner" : "OP"));
  if (widget.tier === "owner") return { text: "仅Owner可见", title: "只有已提权的 owner 能看到这个组件" };
  if (widget.tier === "op") return parts.length
    ? { text: "仅OP可见-含Owner功能", title: "只有 OP 能看到；其中部分管理功能只有已提权的 owner 能用" }
    : { text: "仅OP可见", title: "只有 OP 能看到这个组件" };
  if (!parts.length) return null;
  return { text: `含${parts.join("/")}功能`, title: `所有玩家都能用；其中部分管理功能只有${parts.map((p) => p === "OP" ? " OP" : "已提权的 owner").join("或")}能看到` };
}
export const LOCAL_KEY = "mcweb-guest-settings";
export let me = null;

export function setMe(value) {
  me = value;
}

// ------------------------------------------------------------------ helpers

export async function api(method, path, body, raw) {
  const options = { method, credentials: "same-origin", headers: { "X-Requested-With": "mcweb" } };
  if (body !== undefined) {
    options.body = raw ? body : JSON.stringify(body);
    options.headers["Content-Type"] = raw ? (typeof raw === "string" ? raw : "text/css") : "application/json";
  }
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.error || `请求失败（${response.status}）`);
    error.status = response.status;
    throw error;
  }
  return data;
}

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;  // attribute left out
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "style") node.style.cssText = value; // CSSOM: allowed by the CSP
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child !== null && child !== undefined) {
      node.append(typeof child === "string" ? document.createTextNode(child) : child);
    }
  }
  return node;
}

export function kv(pairs) {
  const list = el("dl", { class: "kv" });
  for (const [key, value] of pairs) {
    if (value === null || value === undefined || value === "") continue;
    list.append(el("dt", { text: key }), el("dd", {}, value instanceof Node ? value : String(value)));
  }
  return list;
}

export function time(ms) {
  if (!ms) return "—";
  return new Date(ms).toLocaleString();
}

export function yesNo(value, yes = "是", no = "否") {
  return el("span", { class: value ? "yes" : "no", text: value ? yes : no });
}

export function applyTheme(theme) {
  document.documentElement.dataset.theme = theme || "auto";
}

export function reloadUserCss() {
  const link = document.getElementById("user-css");
  link.href = "/api/css?t=" + Date.now();
}

export function size(bytes) {
  if (!bytes && bytes !== 0) return "—";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes, unit = 0;
  while (value >= 1024 && unit < units.length - 1) { value /= 1024; unit++; }
  return `${value < 10 && unit ? value.toFixed(1) : Math.round(value)} ${units[unit]}`;
}

// ------------------------------------------------------------------ remembered choices

// Small choices a widget remembers (the server tab last opened, …): with the account when
// signed in (PUT /api/prefs), in this browser for guests.
const PREFS_KEY = "mcweb-prefs";
function localPrefs() {
  try { return JSON.parse(localStorage.getItem(PREFS_KEY) || "{}") || {}; } catch { return {}; }
}
export function pref(key, fallback = null) {
  const prefs = me && !me.guest && me.settings ? me.settings.prefs || {} : localPrefs();
  return prefs[key] === undefined ? fallback : prefs[key];
}
export function setPref(key, value) {
  if (me && !me.guest && me.settings) {
    me.settings.prefs = { ...(me.settings.prefs || {}), [key]: value };
    api("PUT", "/api/prefs", { key, value }).catch(() => {});
    return;
  }
  const prefs = localPrefs();
  prefs[key] = value;
  try { localStorage.setItem(PREFS_KEY, JSON.stringify(prefs)); } catch { /* storage full or off */ }
}

// Horizontal server tabs. servers: [{id, name, disabled?: "reason"}]; a disabled server is grey,
// cannot be chosen and is never picked by default. The choice is remembered under prefKey.
// Returns {node, current(), select(id)}; onSelect(server) runs for the first pick too.
export function serverTabs(servers, onSelect, { prefKey = "", label = "服务器", extra = null } = {}) {
  const bar = el("div", { class: "chips server-tabs", role: "tablist", "aria-label": label });
  let current = null;
  const usable = servers.filter((s) => !s.disabled);
  function draw() {
    bar.replaceChildren(...servers.map((s) => el("button", {
      type: "button", role: "tab", "aria-selected": String(s === current),
      class: "chip" + (s === current ? " active" : "") + (s.disabled ? " unavailable" : ""),
      text: s.name, title: s.disabled || s.title || null, disabled: s.disabled ? "" : null,
      onclick: () => select(s.id),
    })), ...(extra ? [extra] : []));
  }
  function select(id, remember = true) {
    const server = usable.find((s) => s.id === id);
    if (!server) return;
    current = server;
    if (remember && prefKey) setPref(prefKey, server.id);
    draw();
    onSelect(server);
  }
  const saved = prefKey ? pref(prefKey) : null;
  const first = usable.find((s) => s.id === saved) || usable[0];
  draw();
  if (first) queueMicrotask(() => select(first.id, false));
  return { node: bar, current: () => current, select };
}

// ------------------------------------------------------------------ progress

// A progress bar with a label; set(fraction | null, text). null = indeterminate.
export function progressBar(text = "加载中…") {
  const bar = el("div", { class: "progress-bar indeterminate" });
  const label = el("span", { class: "progress-label", text });
  const node = el("div", { class: "progress" }, el("div", { class: "progress-track" }, bar), label);
  return {
    node,
    set(fraction, message) {
      bar.classList.toggle("indeterminate", fraction === null);
      bar.style.width = fraction === null ? "" : `${Math.round(fraction * 100)}%`;
      if (message) label.textContent = message;
    },
  };
}

// GET JSON while reporting download progress (0..1, or null when the size is unknown).
export async function apiWithProgress(path, onProgress) {
  const response = await fetch(path, { credentials: "same-origin", headers: { "X-Requested-With": "mcweb" } });
  const total = Number(response.headers.get("Content-Length")) || 0;
  let text;
  if (response.body && total) {
    const reader = response.body.getReader();
    const chunks = [];
    let received = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      received += value.length;
      onProgress(Math.min(1, received / total));
    }
    text = new TextDecoder().decode(await new Blob(chunks).arrayBuffer());
  } else {
    onProgress(null);
    text = await response.text();
  }
  let data = {};
  try { data = JSON.parse(text); } catch { /* not JSON */ }
  if (!response.ok) throw new Error(data.error || `请求失败（${response.status}）`);
  return data;
}

// ------------------------------------------------------------------ dialogs

// A modal window; returns { dialog, tools, body, foot, close }. Closed dialogs remove themselves.
// 顶栏（标题和 tools 里的筛选、状态）固定在上面，foot 里的按钮固定在下面，只有 body 滚动。
// wide: true（最宽 860px）；"xl"（最宽 1240px：数据多的表格、分两栏的编辑器）
export function openDialog(title, { wide = false, onClose } = {}) {
  const body = el("div", { class: "dialog-body" });
  const tools = el("div", { class: "dialog-tools" });
  const foot = el("footer", { class: "dialog-foot" });
  const close = el("button", { type: "button", class: "ghost dialog-close", text: "×", "aria-label": "关闭" });
  const dialog = el("dialog", { class: "panel-dialog" + (wide ? " wide" : "") + (wide === "xl" ? " xwide" : "") },
    el("header", { class: "dialog-head" }, el("h2", { text: title }), close), tools, body, foot);
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => { dialog.remove(); if (onClose) onClose(); });
  // native append() writes null / undefined as text ("null" between two buttons): leave them out, like el()
  for (const part of [tools, body, foot]) {
    part.append = (...nodes) => Element.prototype.append.apply(part, nodes.filter((n) => n !== null && n !== undefined && n !== false));
  }
  document.body.append(dialog);
  dialog.showModal();
  return { dialog, tools, body, foot, close: () => dialog.close() };
}

// A confirmation in the page's look (instead of the browser's confirm()): 取消 and a confirm button
// (red with danger). Resolves true when confirmed; Esc, × and 取消 resolve false.
export function confirmDialog(title, text, { ok = "确定", danger = false } = {}) {
  return new Promise((resolve) => {
    let answer = false;
    const view = openDialog(title, { onClose: () => resolve(answer) });
    view.dialog.classList.add("confirm-dialog");
    view.body.append(...String(text).split("\n").map((line) => el("p", { text: line })));
    const yes = el("button", { type: "button", class: danger ? "danger" : "", text: ok, onclick: () => { answer = true; view.close(); } });
    view.foot.append(el("button", { type: "button", class: "ghost", text: "取消", onclick: view.close }), yes);
    yes.focus();
  });
}

// A notice in the page's look (instead of alert()): one 知道了 button. Resolves when closed, so
// `await alertDialog(...)` waits like alert() did (e.g. before a reload).
export function alertDialog(text, { title = "提示" } = {}) {
  return new Promise((resolve) => {
    const view = openDialog(title, { onClose: resolve });
    view.dialog.classList.add("confirm-dialog");
    view.body.append(...String(text ?? "").split("\n").map((line) => el("p", { text: line })));
    const ok = el("button", { type: "button", text: "知道了", onclick: view.close });
    view.foot.append(ok);
    ok.focus();
  });
}

// A failed action: shows the server's message.
export function errorDialog(error) {
  return alertDialog(error && error.message ? error.message : String(error), { title: "操作失败" });
}

// A question with a text field (instead of prompt()). Resolves the text (maybe "") on 确定 / Enter,
// null on 取消 / Esc / ×.
export function promptDialog(title, label, { value = "", ok = "确定", placeholder = "", maxLength } = {}) {
  return new Promise((resolve) => {
    let answer = null;
    const view = openDialog(title, { onClose: () => resolve(answer) });
    view.dialog.classList.add("confirm-dialog");
    const input = el("input", { type: "text", value, placeholder });
    if (maxLength) input.maxLength = maxLength;
    const submit = () => { answer = input.value; view.close(); };
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.isComposing) { event.preventDefault(); submit(); }
    });
    view.body.append(...String(label ?? "").split("\n").filter(Boolean).map((line) => el("p", { text: line })),
      el("label", { class: "prompt-field" }, input));
    view.foot.append(el("button", { type: "button", class: "ghost", text: "取消", onclick: view.close }),
      el("button", { type: "button", text: ok, onclick: submit }));
    input.focus();
    input.select();
  });
}

// 手机上把表格的每一行显示成一张卡片（每格前面写上列名），不用横向滚动。列名取自第一行的 <th>；
// 只在窄屏生效（CSS: table.card-table），桌面上还是普通表格。
export function cardTables(root) {
  const tables = root.matches && root.matches("table") ? [root] : [...root.querySelectorAll("table")];
  for (const table of tables) {
    const rows = [...table.rows];
    const heads = rows.length ? [...rows[0].cells].map((cell) => (cell.tagName === "TH" ? cell.textContent.trim() : null)) : [];
    if (!heads.length || heads.some((h) => h === null)) continue;
    table.classList.add("card-table");
    for (const row of rows.slice(1)) {
      if (row.cells.length !== heads.length) continue;
      [...row.cells].forEach((cell, i) => {
        if (heads[i]) cell.prepend(el("span", { class: "card-label", text: heads[i] }));
        else cell.classList.add("card-plain");
      });
    }
  }
  return root;
}

// 长记录列表的“查看更多”：弹窗分页，可以设每页条数（最多 100）和跳到第几页。
// load(page, size) → { rows, total }；render(rows) → Node。
export function pagedDialog(title, { load, render, size = 20 }) {
  const view = openDialog(title, { wide: "xl" });
  let page = 1;
  const sizeSelect = el("select", { "aria-label": "每页条数" }, ...[10, 20, 50, 100].map((n) => el("option", { value: String(n), text: `每页 ${n} 条` })));
  sizeSelect.value = String(size);
  const jump = el("input", { type: "number", min: "1", value: "1", class: "page-jump", "aria-label": "页码" });
  const info = el("span", { class: "muted small" });
  const prev = el("button", { type: "button", class: "ghost small", text: "上一页" });
  const next = el("button", { type: "button", class: "ghost small", text: "下一页" });
  let pages = 1;
  const go = async (target) => {
    const perPage = Number(sizeSelect.value);
    page = Math.max(1, Math.min(target, pages || 1));
    view.body.replaceChildren(el("p", { class: "muted", text: "读取中…" }));
    try {
      const result = await load(page, perPage);
      pages = Math.max(1, Math.ceil(result.total / perPage));
      if (page > pages) return go(pages);
      jump.value = String(page);
      jump.max = String(pages);
      info.textContent = `第 ${page} / ${pages} 页，共 ${result.total} 条`;
      prev.disabled = page <= 1;
      next.disabled = page >= pages;
      const shown = result.rows.length ? render(result.rows) : el("p", { class: "muted", text: "没有记录。" });
      cardTables(shown);
      view.body.replaceChildren(shown);
    } catch (error) { view.body.replaceChildren(el("p", { class: "error", text: error.message })); }
    return undefined;
  };
  prev.addEventListener("click", () => go(page - 1));
  next.addEventListener("click", () => go(page + 1));
  sizeSelect.addEventListener("change", () => { pages = 1; go(1); });
  jump.addEventListener("change", () => go(Number(jump.value) || 1));
  view.foot.append(el("div", { class: "row gap wrap pager" }, prev, next, info,
    el("label", { class: "row gap small" }, "跳到第", jump, "页"), sizeSelect));
  go(1);
  view.reload = () => go(page);     // 2.12.0-beta.4: after deleting rows in the dialog
  return view;
}

// The 10 newest records and, when there are more, a “查看更多” button.
export function moreButton(total, shown, onclick) {
  if (!total || total <= shown) return null;
  return el("button", { type: "button", class: "ghost small more-button", text: `查看更多（共 ${total} 条）`, onclick });
}
