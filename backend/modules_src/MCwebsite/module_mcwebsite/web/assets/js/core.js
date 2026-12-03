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
