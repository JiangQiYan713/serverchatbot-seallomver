// 公共工具：请求、DOM 构造、格式化、当前登录信息 me。所有文字都用 textContent 写入页面。
"use strict";

export const TIER_NAMES = { guest: "游客", player: "玩家", op: "OP", owner: "Owner" };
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
    throw new Error(data.error || `请求失败（${response.status}）`);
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

export function serverPicker(servers, onChange, selected) {
  if (!servers || servers.length < 2) return null;
  const select = el("select", { class: "server-picker", "aria-label": "服务器",
    onchange: (event) => onChange(event.target.value) },
  ...servers.map((s) => el("option", { value: s.id, text: s.name })));
  if (selected) select.value = selected;
  return select;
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
export function openDialog(title, { wide = false, onClose } = {}) {
  const body = el("div", { class: "dialog-body" });
  const tools = el("div", { class: "dialog-tools" });
  const foot = el("footer", { class: "dialog-foot" });
  const close = el("button", { type: "button", class: "ghost dialog-close", text: "×", "aria-label": "关闭" });
  const dialog = el("dialog", { class: "panel-dialog" + (wide ? " wide" : "") },
    el("header", { class: "dialog-head" }, el("h2", { text: title }), close), tools, body, foot);
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => { dialog.remove(); if (onClose) onClose(); });
  document.body.append(dialog);
  dialog.showModal();
  return { dialog, tools, body, foot, close: () => dialog.close() };
}

export function roman(level) {
  return ["", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"][level] || String(level);
}
