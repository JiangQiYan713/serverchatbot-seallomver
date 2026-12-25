// 页面主体：顶栏的标签页（大类）与当前标签页的组件网格。
// 只加载“已放进标签页 + 该标签页正在显示”的组件；每个组件加载时显示进度条。
"use strict";
import { apiWithProgress, el, me, progressBar, tierTag } from "./core.js";
import { COLUMNS, mobileOrder, rows } from "./layout.js";
import { RENDERERS } from "./widgets/index.js";

export const SHARE_TAB = "share";
// 手机（2.11.0-beta.3）：组件排成一列，只按顺序排、高度跟着内容走，不用电脑上的位置和长宽（和 style.css 的断点一致）
export const narrow = window.matchMedia("(max-width: 720px)");
export const view = { tab: "", editing: false };

export function renderAccount() {
  document.getElementById("account").hidden = false;
  document.getElementById("who-name").textContent = me.name;
  const badge = document.getElementById("who-role");
  badge.textContent = me.roleName;
  badge.className = "badge " + me.role;
}

export function shareVisible(layout) {
  return Boolean(me.share) && !layout.share.hidden;
}

// The tab shown when the address names none (or a hidden / deleted one).
export function currentTab(layout) {
  const visible = layout.tabs.filter((t) => !t.hidden || view.editing);
  if (view.tab === SHARE_TAB && shareVisible(layout) && !view.editing) return SHARE_TAB;
  const found = visible.find((t) => t.id === view.tab);
  if (found) return found.id;
  if (visible.length) return visible[0].id;
  return shareVisible(layout) && !view.editing ? SHARE_TAB : "";
}

export function renderTabsBar(layout, onPick) {
  const bar = document.getElementById("tabs");
  bar.hidden = false;
  const active = currentTab(layout);
  const buttons = layout.tabs.filter((t) => !t.hidden || view.editing).map((tab) => {
    const unread = me.feedbackUnread && tab.widgets.some((w) => w.id === "feedback");
    return el("button", {
      type: "button", class: "tab-button" + (tab.id === active ? " active" : "") + (tab.hidden ? " hidden-tab" : ""),
      title: tab.hidden ? "已隐藏（只在编辑时显示）" : tab.name, onclick: () => onPick(tab.id),
    }, tab.name, unread ? el("span", { class: "dot", title: `${me.feedbackUnread} 个新反馈` }) : null);
  });
  if (shareVisible(layout) && !view.editing) {
    buttons.push(el("button", {
      type: "button", class: "tab-button share-tab" + (active === SHARE_TAB ? " active" : ""),
      text: "文件分享", onclick: () => onPick(SHARE_TAB),
    }));
  }
  bar.replaceChildren(...buttons);
}

// ------------------------------------------------------------------ board

// Keeps --cell equal to one column's width, so cells stay square.
const sizer = new ResizeObserver((entries) => {
  for (const entry of entries) {
    const width = entry.contentRect.width;
    if (width > 0) entry.target.style.setProperty("--cell", `${width / COLUMNS}px`);
  }
});

export function placeCard(card, item, layout) {
  card.style.gridColumn = `${item.x + 1} / span ${item.w}`;
  card.style.gridRow = `${item.y + 1} / span ${item.h}`;
  card.style.setProperty("--h", item.h);
  card.style.order = String(item.y * COLUMNS + item.x);
  const gap = item.gap === null || item.gap === undefined ? layout.gap : item.gap;
  card.classList.toggle("no-gap", !gap);
}

export function board(items, extraRows = 0) {
  const grid = el("div", { class: "board" });
  grid.style.setProperty("--rows", String(Math.max(1, rows(items) + extraRows)));
  sizer.observe(grid);
  return grid;
}

export function cardFrame(widget, item, layout) {
  const body = el("div", { class: "card-body" });
  const header = el("header", { class: "card-head" }, el("h2", { text: widget.title }),
    ((tag) => tag ? el("span", { class: "tier", text: tag.text, title: tag.title }) : null)(tierTag(widget)));
  const card = el("article", { class: "card widget-" + widget.id, "data-widget": widget.id }, header, body);
  placeCard(card, item, layout);
  return { card, header, body };
}

// 2.12.0-beta.4：手机上（一栏）每个组件的标题栏有“收起 / 展开”，收起后只剩标题；每台设备自己记住
const FOLD_KEY = "mcw-folded";
function foldedSet() {
  try { return new Set(JSON.parse(localStorage.getItem(FOLD_KEY) || "[]")); } catch { return new Set(); }
}
function foldButton(card, header) {
  const id = card.dataset.widget;
  const button = el("button", { type: "button", class: "ghost small card-fold" });
  const draw = () => {
    const folded = card.classList.contains("folded");
    button.textContent = folded ? "展开 ▸" : "收起 ▾";
    button.setAttribute("aria-expanded", String(!folded));
  };
  card.classList.toggle("folded", foldedSet().has(id));
  button.addEventListener("click", () => {
    const set = foldedSet();
    card.classList.toggle("folded");
    if (card.classList.contains("folded")) set.add(id); else set.delete(id);
    try { localStorage.setItem(FOLD_KEY, JSON.stringify([...set])); } catch { /* private mode: only this page */ }
    draw();
  });
  draw();
  header.append(button);
}

// Widget bodies already loaded, handed between the page and the design
// editor so entering / leaving the editor (and redrawing it) does not load
// every widget again. Filled while editing, emptied by the next normal render.
const loaded = new Map();

export function keepLoaded() {
  for (const card of document.querySelectorAll("#app .board > .card")) {
    const body = card.querySelector(".card-body");
    if (body && !loaded.has(card.dataset.widget)) loaded.set(card.dataset.widget, body);
  }
}

// The loaded body of a widget (reused when one is kept), loading it if not.
export function widgetBody(id) {
  const kept = loaded.get(id);
  if (kept) return kept;
  const body = el("div", { class: "card-body" });
  loaded.set(id, body);
  loadWidget(id, body);
  return body;
}

export function renderBoard(layout, tabId) {
  const tab = layout.tabs.find((t) => t.id === tabId);
  const app = document.getElementById("app");
  if (!tab) {
    loaded.clear();
    app.replaceChildren(el("p", { class: "muted center", text: "还没有可以显示的标签页。点右上角“组件箱”添加。" }));
    return;
  }
  const known = new Map(me.widgets.map((w) => [w.id, w]));
  const items = tab.widgets.filter((item) => known.has(item.id));
  if (!items.length) {
    loaded.clear();
    app.replaceChildren(el("p", { class: "muted center",
      text: `“${tab.name}”里还没有组件。点右上角“组件箱”，把组件放进这个标签页。` }));
    return;
  }
  const grid = board(items);
  const order = mobileOrder(tab, items);
  for (const item of items) {
    const { card, header, body } = cardFrame(known.get(item.id), item, layout);
    foldButton(card, header);
    card.style.order = String(order.indexOf(item));   // 只影响手机上的一列（电脑上按格子定位）
    const kept = loaded.get(item.id);
    if (kept) { kept.inert = false; body.replaceWith(kept); } else loadWidget(item.id, body);
    grid.append(card);
  }
  loaded.clear();
  app.replaceChildren(grid);
}

// 其它模块（例如 jcoin）的组件：显示程序在模块自己的脚本里，第一次用到时才加载。
async function rendererFor(id) {
  if (RENDERERS[id]) return RENDERERS[id];
  const info = me.widgets.find((w) => w.id === id);
  if (info && info.script) {
    const module = await import(info.script);
    if (module.RENDERERS && module.RENDERERS[id]) return module.RENDERERS[id];
  }
  throw new Error("这个组件的模块没有加载，或者网页需要刷新");
}

// Scroll positions inside a widget body (the body and every scrolled element, by class and order),
// so a widget refreshing itself (插件检测 after 检查最新版本, …) does not jump back to the top.
function scrollState(body) {
  const state = [["", 0, body.scrollTop, body.scrollLeft]];
  const seen = new Map();
  for (const node of body.querySelectorAll("*")) {
    const key = node.tagName + "." + node.className;
    const index = seen.get(key) || 0;
    seen.set(key, index + 1);
    if (node.scrollTop || node.scrollLeft) state.push([key, index, node.scrollTop, node.scrollLeft]);
  }
  return state;
}

function restoreScroll(body, state) {
  const nodes = new Map();
  for (const node of body.querySelectorAll("*")) {
    const key = node.tagName + "." + node.className;
    if (!nodes.has(key)) nodes.set(key, []);
    nodes.get(key).push(node);
  }
  for (const [key, index, top, left] of state) {
    const node = key ? (nodes.get(key) || [])[index] : body;
    if (node) { node.scrollTop = top; node.scrollLeft = left; }
  }
}

export async function loadWidget(id, body, { keep = false } = {}) {
  // keep: the widget refreshes itself; the old content stays until the new one is ready
  const progress = progressBar("请求数据…");
  const scroll = keep ? scrollState(body) : null;
  if (!keep) body.replaceChildren(progress.node);
  try {
    const data = await apiWithProgress("/api/widget/" + encodeURIComponent(id),
      (fraction) => progress.set(fraction === null ? null : 0.2 + fraction * 0.7, "接收数据…"));
    progress.set(0.95, "显示…");
    const render = await rendererFor(id);
    body.replaceChildren(render(data, { reload: () => loadWidget(id, body, { keep: true }) }));
    if (scroll) requestAnimationFrame(() => restoreScroll(body, scroll));
  } catch (error) {
    body.replaceChildren(el("p", { class: "error", text: error.message }),
      el("button", { type: "button", class: "ghost", text: "重试", onclick: () => loadWidget(id, body) }));
  }
}
