// 网格布局的规则（与后台 widgets/layout.py 相同）：一行 10 个正方形格子，组件不能重叠，
// 重叠时把后面的组件往下推。
"use strict";
import { me } from "./core.js";

export const COLUMNS = 10;

export function widgetInfo(id) {
  return me.widgets.find((w) => w.id === id);
}

export function overlaps(a, b) {
  return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;
}

// `fixed` keeps its place; the others (in y, x order) move down until they fit.
export function resolve(items, fixed) {
  const placed = fixed ? [fixed] : [];
  const rest = items.filter((item) => item !== fixed).sort((a, b) => a.y - b.y || a.x - b.x);
  for (const item of rest) {
    let guard = 0;
    for (;;) {
      const hit = placed.filter((other) => overlaps(item, other));
      if (!hit.length || guard++ > 400) break;
      item.y = Math.min(...hit.map((other) => other.y + other.h));
    }
    placed.push(item);
  }
  return placed;
}

// First free spot (top to bottom, left to right) for a w×h widget.
export function freeSpot(items, w, h) {
  for (let y = 0; y < 400; y++) {
    for (let x = 0; x + w <= COLUMNS; x++) {
      const candidate = { x, y, w, h };
      if (!items.some((item) => overlaps(candidate, item))) return { x, y };
    }
  }
  return { x: 0, y: Math.max(0, ...items.map((i) => i.y + i.h)) };
}

// 手机上的顺序（2.11.0-beta.3）：在手机上调过就按 tab.order，没调过（或后来新加的）按电脑上的位置（从上到下、从左到右）
export function mobileOrder(tab, items) {
  const byPlace = [...items].sort((a, b) => a.y - b.y || a.x - b.x);
  const order = Array.isArray(tab.order) ? tab.order : [];
  const listed = order.map((id) => items.find((item) => item.id === id)).filter(Boolean);
  return [...listed, ...byPlace.filter((item) => !listed.includes(item))];
}

export function rows(items) {
  return Math.max(0, ...items.map((item) => item.y + item.h));
}

// Widgets the role sees that are in no tab yet.
export function unassigned(layout) {
  const used = new Set(layout.tabs.flatMap((tab) => tab.widgets.map((w) => w.id)));
  return me.widgets.filter((w) => !used.has(w.id));
}

export function newTabId(layout) {
  for (let i = 1; ; i++) {
    const id = "t" + i;
    if (!layout.tabs.some((tab) => tab.id === id)) return id;
  }
}

// Guests keep their design in this browser; clean what was stored there.
export function normaliseLocal(saved, fallback) {
  const result = structuredClone(fallback);
  if (!saved || typeof saved !== "object") return result;
  if (["auto", "light", "dark"].includes(saved.theme)) result.theme = saved.theme;
  if (saved.viewer && typeof saved.viewer === "object") result.viewer = { ...result.viewer, ...saved.viewer };
  const layout = saved.layout;
  if (layout && Array.isArray(layout.tabs) && layout.tabs.length) {
    const seen = new Set();
    const tabs = [];
    for (const tab of layout.tabs.slice(0, 12)) {
      if (!tab || typeof tab.id !== "string" || seen.has(tab.id)) continue;
      seen.add(tab.id);
      const widgets = [];
      for (const item of tab.widgets || []) {
        const info = widgetInfo(item && item.id);
        if (!info || tabs.some((t) => t.widgets.some((w) => w.id === item.id)) || widgets.some((w) => w.id === item.id)) continue;
        const w = Math.max(info.minW, Math.min(COLUMNS, Number(item.w) || info.w));
        const h = Math.max(info.minH, Number(item.h) || info.h);
        widgets.push({ id: item.id, w, h, x: Math.max(0, Math.min(COLUMNS - w, Number(item.x) || 0)),
          y: Math.max(0, Number(item.y) || 0), gap: typeof item.gap === "boolean" ? item.gap : null });
      }
      const entry = { id: tab.id, name: String(tab.name || "未命名").slice(0, 16), hidden: tab.hidden === true, widgets: resolve(widgets) };
      if (Array.isArray(tab.order)) entry.order = [...new Set(tab.order.filter((id) => widgets.some((w) => w.id === id)))];
      tabs.push(entry);
    }
    if (tabs.length) {
      result.layout = { tabs, gap: layout.gap !== false, share: { hidden: !!(layout.share && layout.share.hidden) } };
    }
  }
  return result;
}
