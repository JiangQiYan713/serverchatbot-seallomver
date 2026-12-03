// 首页：按设置里的顺序排列组件，每个组件从 /api/widget/<id> 取数据后交给 widgets/ 里对应的渲染函数。
"use strict";
import { TIER_NAMES, api, el, me } from "./core.js";
import { RENDERERS } from "./widgets/index.js";

export function renderAccount() {
  document.getElementById("account").hidden = false;
  document.getElementById("who-name").textContent = me.name;
  const badge = document.getElementById("who-role");
  badge.textContent = me.roleName;
  badge.className = "badge " + me.role;
}

export function renderDashboard() {
  const grid = el("div", { class: "grid" });
  const known = new Map(me.widgets.map((w) => [w.id, w]));
  for (const item of me.settings.widgets) {
    const widget = known.get(item.id);
    if (!widget || !item.enabled) continue;
    const body = el("div", {}, el("p", { class: "muted", text: "加载中…" }));
    grid.append(el("article", { class: "card widget-" + widget.id },
      el("header", {}, el("h2", { text: widget.title }),
        widget.tier !== "guest" && widget.tier !== "player" ? el("span", { class: "tier", text: TIER_NAMES[widget.tier] + " 组件" }) : null),
      body));
    loadWidget(widget.id, body);
  }
  if (!grid.children.length) {
    grid.append(el("p", { class: "muted", text: "没有启用任何组件，可以在“设置”里打开。" }));
  }
  document.getElementById("app").replaceChildren(grid);
}

export async function loadWidget(id, body) {
  try {
    const data = await api("GET", "/api/widget/" + encodeURIComponent(id));
    body.replaceChildren(RENDERERS[id](data));
  } catch (error) {
    body.replaceChildren(el("p", { class: "error", text: error.message }));
  }
}
