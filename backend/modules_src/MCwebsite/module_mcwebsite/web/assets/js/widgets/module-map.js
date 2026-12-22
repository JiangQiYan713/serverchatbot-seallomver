// 用户反馈 →“查看关系”：后台模块的关系图（星链图）。每个模块一个圆点，箭头从模块指向它需要的模块：
// 实线 = 必需（前置），虚线 = 可选（联动），红色点线 = 替代（不要同时启用）。没有安装、只在 GitHub 上有发布的模块是灰色、半透明的。
// 点一个模块：只突出它和它的关系，右边列出详情。
"use strict";
import { api, el, openDialog } from "../core.js";

const SVG = "http://www.w3.org/2000/svg";
const W = 1000;
const H = 620;
const STATE = { running: "运行中", loaded: "未启动", stopped: "已停止", failed: "启动失败", disabled: "未启用（-- 开头）",
  available: "未安装（GitHub 上有发布）", missing: "没有安装，也没有发布" };
const KIND = { requires: "需要", optional: "可选联动", replaces: "替代" };

function svg(tag, attributes = {}, ...children) {
  const node = document.createElementNS(SVG, tag);
  for (const [key, value] of Object.entries(attributes)) if (value !== null && value !== undefined) node.setAttribute(key, value);
  node.append(...children.filter(Boolean));
  return node;
}

function versionParts(text) {
  const match = /^(\d+)\.(\d+)\.(\d+)(?:-(.+))?$/.exec(String(text || ""));
  return match ? [Number(match[1]), Number(match[2]), Number(match[3]), match[4] || null] : null;
}
// a >= b (pre-releases before the release; their parts compared as numbers or text)
function atLeast(a, b) {
  const x = versionParts(a); const y = versionParts(b);
  if (!x || !y) return true;
  for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] > y[i];
  if (x[3] === y[3]) return true;
  if (x[3] === null) return true;
  if (y[3] === null) return false;
  const p = x[3].split("."); const q = y[3].split(".");
  for (let i = 0; i < Math.max(p.length, q.length); i++) {
    if (p[i] === undefined) return false;
    if (q[i] === undefined) return true;
    const m = Number(p[i]); const n = Number(q[i]);
    const both = !Number.isNaN(m) && !Number.isNaN(n);
    if (both ? m !== n : p[i] !== q[i]) return both ? m > n : p[i] > q[i];
  }
  return true;
}

// Nodes and edges from the backend's list; a relation to a module that is nowhere becomes a "missing" node.
export function graph(modules) {
  const nodes = new Map();
  for (const m of modules) nodes.set(m.name.toLowerCase(), { ...m, key: m.name.toLowerCase(), relations: m.relations || {} });
  const edges = [];
  for (const node of [...nodes.values()]) {
    for (const kind of ["requires", "optional", "replaces"]) {
      for (const r of node.relations[kind] || []) {
        const key = r.name.toLowerCase();
        if (!nodes.has(key)) nodes.set(key, { name: r.name, key, version: "", state: "missing", relations: {} });
        const target = nodes.get(key);
        const installed = (n) => n.version && !["available", "missing"].includes(n.state);
        const tooOld = Boolean(r.min && installed(node) && installed(target) && !atLeast(target.version, r.min));
        edges.push({ from: node.key, to: key, kind, min: r.min || "", purpose: r.for || "", tooOld });
      }
    }
  }
  return { nodes: [...nodes.values()], edges };
}

// A small deterministic force layout: nodes start on a circle (the most needed in the middle), then
// repel each other, edges pull, and everything stays inside the picture.
function layout(nodes, edges) {
  const needed = new Map(nodes.map((n) => [n.key, 0]));
  for (const e of edges) needed.set(e.to, needed.get(e.to) + (e.kind === "requires" ? 2 : 1));
  const order = [...nodes].sort((a, b) => needed.get(b.key) - needed.get(a.key) || a.name.localeCompare(b.name));
  const at = new Map();
  order.forEach((n, i) => {
    if (i === 0) { at.set(n.key, { x: W / 2, y: H / 2 }); return; }
    const ring = i <= 6 ? 1 : 2;
    const angle = (i / Math.min(6, order.length - 1)) * 2 * Math.PI + (ring - 1) * 0.5;
    const radius = ring === 1 ? 190 : 270;
    at.set(n.key, { x: W / 2 + Math.cos(angle) * radius * 1.35, y: H / 2 + Math.sin(angle) * radius * 0.85 });
  });
  for (let step = 0; step < 400; step++) {
    const cool = 1 - step / 400;
    const force = new Map(nodes.map((n) => [n.key, { x: 0, y: 0 }]));
    for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
      const a = at.get(nodes[i].key); const b = at.get(nodes[j].key);
      let dx = a.x - b.x; let dy = a.y - b.y;
      let d2 = dx * dx + dy * dy;
      if (d2 < 1) { dx = 1; dy = 0; d2 = 1; }
      const push = 60000 / d2;
      const d = Math.sqrt(d2);
      force.get(nodes[i].key).x += dx / d * push; force.get(nodes[i].key).y += dy / d * push;
      force.get(nodes[j].key).x -= dx / d * push; force.get(nodes[j].key).y -= dy / d * push;
    }
    for (const e of edges) {
      const a = at.get(e.from); const b = at.get(e.to);
      const dx = b.x - a.x; const dy = b.y - a.y;
      const d = Math.max(1, Math.hypot(dx, dy));
      const pull = (d - 220) * 0.04;
      force.get(e.from).x += dx / d * pull; force.get(e.from).y += dy / d * pull;
      force.get(e.to).x -= dx / d * pull; force.get(e.to).y -= dy / d * pull;
    }
    for (const n of nodes) {
      const p = at.get(n.key); const f = force.get(n.key);
      f.x += (W / 2 - p.x) * 0.01; f.y += (H / 2 - p.y) * 0.016;
      const length = Math.hypot(f.x, f.y);
      const limit = 30 * cool + 1;
      const scale = length > limit ? limit / length : 1;
      p.x = Math.max(90, Math.min(W - 90, p.x + f.x * scale));
      p.y = Math.max(60, Math.min(H - 60, p.y + f.y * scale));
    }
  }
  return at;
}

export async function openModuleMap() {
  const view = openDialog("后台模块关系", { wide: "xl" });
  view.dialog.classList.add("module-map-dialog");
  view.body.append(el("p", { class: "muted", text: "读取中…" }));
  let data;
  try {
    data = await api("GET", "/api/feedback/modules");
  } catch (error) {
    view.body.replaceChildren(el("p", { class: "error", text: error.message }));
    return view;
  }
  const { nodes, edges } = graph(data.modules);
  if (!nodes.length) {
    view.body.replaceChildren(el("p", { class: "muted", text: "没有模块。" }));
    return view;
  }
  const at = layout(nodes, edges);
  const picture = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "module-map", role: "img", "aria-label": "后台模块关系图" });
  const defs = svg("defs");
  for (const kind of ["requires", "optional", "replaces", "old"]) {
    defs.append(svg("marker", { id: `mm-arrow-${kind}`, viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "7",
      markerHeight: "7", orient: "auto-start-reverse" }, svg("path", { d: "M0,0 L10,5 L0,10 z", class: `mm-head mm-${kind}` })));
  }
  picture.append(defs);
  const edgeLayer = svg("g", { class: "mm-edges" });
  const nodeLayer = svg("g", { class: "mm-nodes" });
  picture.append(edgeLayer, nodeLayer);
  const radius = (n) => (["available", "missing"].includes(n.state) ? 30 : 38);
  const edgeNodes = edges.map((e) => {
    const a = at.get(e.from); const b = at.get(e.to);
    const from = nodes.find((n) => n.key === e.from); const to = nodes.find((n) => n.key === e.to);
    const dx = b.x - a.x; const dy = b.y - a.y; const d = Math.max(1, Math.hypot(dx, dy));
    // a gentle curve, so two modules that point at each other do not draw over one another
    const bend = 0.12 * d;
    const mx = (a.x + b.x) / 2 - dy / d * bend; const my = (a.y + b.y) / 2 + dx / d * bend;
    const start = [a.x + (mx - a.x) / Math.hypot(mx - a.x, my - a.y) * radius(from), a.y + (my - a.y) / Math.hypot(mx - a.x, my - a.y) * radius(from)];
    const end = [b.x + (mx - b.x) / Math.hypot(mx - b.x, my - b.y) * (radius(to) + 4), b.y + (my - b.y) / Math.hypot(mx - b.x, my - b.y) * (radius(to) + 4)];
    const kind = e.tooOld ? "old" : e.kind;
    const text = `${from.name} ${KIND[e.kind]} ${to.name}${e.min ? ` ${e.min}+` : ""}${e.purpose ? `：${e.purpose}` : ""}${e.tooOld ? `（已安装的 ${to.version} 太旧）` : ""}`;
    const path = svg("path", { d: `M${start[0]},${start[1]} Q${mx},${my} ${end[0]},${end[1]}`, class: `mm-edge mm-${kind}`,
      "marker-end": `url(#mm-arrow-${kind})` }, svg("title", {}, text));
    const label = e.min ? svg("text", { x: mx, y: my - 4, class: `mm-edge-label mm-${kind}`, "text-anchor": "middle" }, `${e.min}+`) : null;
    const group = svg("g", { "data-from": e.from, "data-to": e.to }, path, label);
    edgeLayer.append(group);
    return group;
  });
  const nodeGroups = nodes.map((n) => {
    const p = at.get(n.key);
    const ghost = ["available", "missing"].includes(n.state);
    const version = n.version || n.latest || "";
    const update = n.latest && n.version && n.latest !== n.version && atLeast(n.latest, n.version);
    const group = svg("g", { class: `mm-node mm-state-${n.state}${ghost ? " mm-ghost" : ""}`, tabindex: "0", role: "button",
      transform: `translate(${p.x},${p.y})`, "aria-label": `${n.name} ${version} ${STATE[n.state] || n.state}` },
    svg("circle", { r: radius(n) }),
    svg("text", { class: "mm-name", y: version ? -3 : 5, "text-anchor": "middle" }, n.name),
    version ? svg("text", { class: "mm-version", y: 13, "text-anchor": "middle" }, version) : null,
    update ? svg("circle", { class: "mm-update", r: 6, cx: radius(n) * 0.72, cy: -radius(n) * 0.72 }, svg("title", {}, `GitHub 上有新版本 ${n.latest}`)) : null,
    svg("title", {}, `${n.name} ${version} · ${STATE[n.state] || n.state}`));
    group.addEventListener("click", () => focus(n.key));
    group.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); focus(n.key); } });
    nodeLayer.append(group);
    return { key: n.key, group };
  });
  const details = el("div", { class: "module-map-details" });
  let focused = null;
  function focus(key) {
    focused = focused === key ? null : key;
    const linked = new Set([focused]);
    for (const e of edges) if (e.from === focused || e.to === focused) { linked.add(e.from); linked.add(e.to); }
    for (const { key: k, group } of nodeGroups) {
      group.classList.toggle("mm-dim", Boolean(focused) && !linked.has(k));
      group.classList.toggle("mm-focus", k === focused);
    }
    for (const group of edgeNodes) {
      const on = group.dataset.from === focused || group.dataset.to === focused;
      group.classList.toggle("mm-dim", Boolean(focused) && !on);
    }
    showDetails(focused ? nodes.find((n) => n.key === focused) : null);
  }
  function showDetails(node) {
    if (!node) {
      details.replaceChildren(el("p", { class: "muted small", text: "点一个模块，查看它需要什么、被谁需要。" }), summary());
      return;
    }
    const out = edges.filter((e) => e.from === node.key);
    const into = edges.filter((e) => e.to === node.key);
    const name = (key) => nodes.find((n) => n.key === key).name;
    const line = (e, other) => el("li", { class: e.tooOld ? "error" : "" },
      el("strong", { text: other }), e.min ? ` ${e.min}+` : "", e.purpose ? ` · ${e.purpose}` : "",
      e.tooOld ? el("span", { text: "（已安装的版本太旧）" }) : null);
    const section = (title, list, pick) => (list.length ? [el("h4", { text: title }), el("ul", {}, ...list.map((e) => line(e, pick(e))))] : []);
    details.replaceChildren(...[
      el("h3", { text: node.name }),
      el("p", { class: "small" }, el("span", { text: STATE[node.state] || node.state }),
        node.version ? el("span", { class: "muted", text: ` · 已安装 ${node.version}` }) : null,
        node.latest ? el("span", { class: "muted", text: ` · 最新发布 ${node.latest}` }) : null),
      node.description ? el("p", { class: "muted small", text: node.description }) : null,
      ...section("需要（前置）", out.filter((e) => e.kind === "requires"), (e) => name(e.to)),
      ...section("可选联动", out.filter((e) => e.kind === "optional"), (e) => name(e.to)),
      ...section("替代", out.filter((e) => e.kind === "replaces"), (e) => name(e.to)),
      ...section("被这些模块需要", into.filter((e) => e.kind === "requires"), (e) => name(e.from)),
      ...section("可选联动它的模块", into.filter((e) => e.kind === "optional"), (e) => name(e.from)),
      ...section("被替代", into.filter((e) => e.kind === "replaces"), (e) => name(e.from)),
      !out.length && !into.length ? el("p", { class: "muted small", text: "它和其他模块没有关系。" }) : null,
      node.state === "available" && node.url ? el("p", { class: "small" }, el("span", { text: "安装：在后台控制台输入 " }),
        el("code", { text: `module install ${node.name}` }), el("span", { text: " · " }),
        el("a", { href: node.url, target: "_blank", rel: "noopener noreferrer", text: "发布页 ↗" })) : null,
    ].filter(Boolean));
  }
  function summary() {
    const count = (states) => nodes.filter((n) => states.includes(n.state)).length;
    const problems = edges.filter((e) => e.tooOld || (e.kind === "requires" && nodes.find((n) => n.key === e.to).state !== "running"
      && nodes.find((n) => n.key === e.from).state === "running"));
    return el("div", {},
      el("p", { class: "small", text: `已安装 ${count(["running", "loaded", "stopped", "failed"])} 个 · 未启用 ${count(["disabled"])} 个 · 未安装 ${count(["available", "missing"])} 个` }),
      ...problems.map((e) => {
        const from = nodes.find((n) => n.key === e.from).name; const to = nodes.find((n) => n.key === e.to);
        return el("p", { class: "error small", text: e.tooOld ? `${from} 需要 ${to.name} ${e.min}+，已安装的是 ${to.version}`
          : `${from} 需要 ${to.name}，但它${STATE[to.state] || to.state}` });
      }));
  }
  const legend = el("div", { class: "module-map-legend small" },
    el("span", { class: "mm-key mm-key-requires", text: "需要（前置）" }), el("span", { class: "mm-key mm-key-optional", text: "可选联动" }),
    el("span", { class: "mm-key mm-key-replaces", text: "替代" }), el("span", { class: "mm-key mm-key-old", text: "版本不够" }),
    el("span", { class: "mm-key mm-key-ghost", text: "未安装 / 已卸载" }), el("span", { class: "mm-key mm-key-disabled", text: "未启用" }),
    el("span", { class: "mm-key mm-key-update", text: "有新版本" }));
  const notes = [];
  if (!data.catalog) notes.push(el("p", { class: "muted small", text: "后台外壳 2.12.0-beta.9 之前不提供 GitHub 上的模块列表：只显示已安装的模块。" }));
  if (data.catalogError) notes.push(el("p", { class: "muted small", text: "读取 GitHub 发布失败：" + data.catalogError }));
  view.body.replaceChildren(el("div", { class: "module-map-wrap" }, el("div", { class: "module-map-picture" }, picture, legend), details), ...notes);
  picture.addEventListener("click", (e) => { if (e.target === picture && focused) focus(focused); });
  showDetails(null);
  return view;
}
