// 用户反馈 →“查看关系”：后台模块的关系图（星链图）。每个模块一个圆点，箭头从模块指向它需要的模块：
// 实线 = 必需（前置），虚线 = 可选（联动），红色点线 = 替代（不要同时启用）。没有安装、只在 GitHub 上有发布的模块是灰色、半透明的。
// 点一个模块：只突出它和它的关系，右边列出详情。
// 2.11.0-beta.11：上方分页“后台模组 / 代理和插件 / 子服和插件”，插件页画每台服务器插件的 depend（实线）和 softdepend（虚线），
// 只给这台服务器的 OP 看。
// 2.11.0-beta.10：圆点之间留够距离、圆点躲开别人的连线，每条线选一条不穿过其他圆点的弧，版本标签放在线上空着的地方。
"use strict";
import { api, el, openDialog, serverTabs } from "../core.js";

const SVG = "http://www.w3.org/2000/svg";
let W = 1000;
let H = 620;   // taller for many plugins (drawMap)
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
      // other modules move off this line (the later steps, once the picture has settled a little)
      if (step < 120) continue;
      for (const n of nodes) {
        if (n.key === e.from || n.key === e.to) continue;
        const p = at.get(n.key);
        const t = Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / (d * d)));
        const qx = a.x + dx * t; const qy = a.y + dy * t;
        let ox = p.x - qx; let oy = p.y - qy;
        const gap = Math.hypot(ox, oy);
        if (gap > 70) continue;
        if (gap < 1e-3) { ox = -dy / d; oy = dx / d; }
        const shove = (70 - gap) * 0.25;
        const g = Math.max(gap, 1e-3);
        force.get(n.key).x += ox / g * shove; force.get(n.key).y += oy / g * shove;
      }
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
  // finally: no two circles closer than their size and a gap
  for (let round = 0; round < 60; round++) {
    let moved = false;
    for (let i = 0; i < nodes.length; i++) for (let j = i + 1; j < nodes.length; j++) {
      const a = at.get(nodes[i].key); const b = at.get(nodes[j].key);
      const dx = b.x - a.x; const dy = b.y - a.y; const d = Math.max(1e-3, Math.hypot(dx, dy));
      const need = 100;
      if (d >= need) continue;
      const push = (need - d) / 2;
      const ux = d > 1e-2 ? dx / d : 1; const uy = d > 1e-2 ? dy / d : 0;
      a.x = Math.max(50, Math.min(W - 50, a.x - ux * push)); a.y = Math.max(45, Math.min(H - 45, a.y - uy * push));
      b.x = Math.max(50, Math.min(W - 50, b.x + ux * push)); b.y = Math.max(45, Math.min(H - 45, b.y + uy * push));
      moved = true;
    }
    if (!moved) break;
  }
  return at;
}

// A point on the quadratic curve a → (control) c → b.
const curveAt = (a, c, b, t) => [(1 - t) * (1 - t) * a[0] + 2 * (1 - t) * t * c[0] + t * t * b[0],
  (1 - t) * (1 - t) * a[1] + 2 * (1 - t) * t * c[1] + t * t * b[1]];

/** The bend (control point) of an edge that passes the fewest other circles: tried both ways round, from gentle
 * to strong. obstacles: [{x, y, r}] (the edge's own two ends left out). */
export function route(a, b, obstacles, taken = []) {
  const dx = b[0] - a[0]; const dy = b[1] - a[1]; const d = Math.max(1, Math.hypot(dx, dy));
  let best = null;
  for (const bend of [0.12, -0.12, 0.25, -0.25, 0.4, -0.4, 0.6, -0.6, 0]) {
    const c = [(a[0] + b[0]) / 2 - dy / d * bend * d, (a[1] + b[1]) / 2 + dx / d * bend * d];
    let cost = Math.abs(bend) * 2;      // straighter is better
    for (let i = 1; i < 24; i++) {
      const p = curveAt(a, c, b, i / 24);
      for (const o of obstacles) {
        const gap = Math.hypot(p[0] - o.x, p[1] - o.y) - o.r - 6;
        if (gap < 0) cost += 10 + -gap * 0.2;
      }
      for (const q of taken) if (Math.hypot(p[0] - q[0], p[1] - q[1]) < 8) cost += 0.6;   // other lines
      if (p[0] < 10 || p[1] < 10 || p[0] > W - 10 || p[1] > H - 10) cost += 4;
    }
    if (!best || cost < best.cost) best = { c, cost };
  }
  return best.c;
}

// Plugins of one server as a graph: depend = 需要, softdepend on an installed plugin = 可选 (a softdepend on a plugin
// that is not there is normal and left out). all = false: only the plugins with a relation (the rest are listed).
// A plugin.yml "provides" (FastAsyncWorldEdit provides WorldEdit) satisfies a depend on that name: the edge goes to
// the provider, as the server itself sees it.
export function pluginGraph(plugins, all = false) {
  const installed = new Set(plugins.map((p) => p.name.toLowerCase()));
  const provider = new Map();
  for (const p of plugins) for (const name of p.provides || []) if (!installed.has(name.toLowerCase())) provider.set(name.toLowerCase(), p.name);
  const target = (name) => {
    const by = installed.has(name.toLowerCase()) ? null : provider.get(name.toLowerCase());
    return by ? { name: by, for: `由 ${by} 提供 ${name}` } : { name };
  };
  const present = (name) => installed.has(name.toLowerCase()) || provider.has(name.toLowerCase());
  const { nodes, edges } = graph(plugins.map((p) => ({
    name: p.name, version: p.version, description: p.description, state: p.enabled ? "running" : "stopped",
    relations: { requires: (p.depend || []).map(target),
      optional: (p.softDepend || []).filter(present).map(target).filter((r) => r.name !== p.name) },
  })));
  if (all) return { nodes, edges, alone: [] };
  const linked = new Set(edges.flatMap((e) => [e.from, e.to]));
  return { nodes: nodes.filter((n) => linked.has(n.key)), edges, alone: nodes.filter((n) => !linked.has(n.key)) };
}

const MODULE_WORDS = {
  label: "后台模块关系图", hint: "点一个模块，查看它需要什么、被谁需要。", none: "它和其他模块没有关系。",
  requires: "需要（前置）", optional: "可选联动", neededBy: "被这些模块需要", optionalBy: "可选联动它的模块", states: STATE,
};
const PLUGIN_STATE = { running: "已启用", stopped: "未启用（被禁用或加载失败）", missing: "没有安装" };
const PLUGIN_WORDS = {
  label: "插件依赖关系图", hint: "点一个插件，查看它依赖什么（depend / softdepend）、被谁依赖。", none: "它和其他插件没有依赖关系。",
  requires: "依赖（depend）", optional: "软依赖（softdepend）", neededBy: "被这些插件依赖", optionalBy: "软依赖它的插件", states: PLUGIN_STATE,
  plugins: true,
};

export async function openModuleMap() {
  const view = openDialog("关系图", { wide: "xl" });
  view.dialog.classList.add("module-map-dialog");
  const panel = el("div");
  let plugins = null;      // GET /api/feedback/plugins, once
  async function show(tab) {
    panel.replaceChildren(el("p", { class: "muted", text: "读取中…" }));
    try {
      if (tab.id === "modules") {
        const data = await api("GET", "/api/feedback/modules");
        const { nodes, edges } = graph(data.modules);
        const notes = [];
        if (!data.catalog) notes.push(el("p", { class: "muted small", text: "后台外壳 2.12.0-beta.9 之前不提供 GitHub 上的模块列表：只显示已安装的模块。" }));
        if (data.catalogError) notes.push(el("p", { class: "muted small", text: "读取 GitHub 发布失败：" + data.catalogError }));
        panel.replaceChildren(nodes.length ? drawMap(nodes, edges, MODULE_WORDS) : el("p", { class: "muted", text: "没有模块。" }), ...notes);
        return;
      }
      plugins = plugins || await api("GET", "/api/feedback/plugins");
      const servers = plugins.servers.filter((s) => (tab.id === "proxy") === (s.kind === "proxy"));
      if (!servers.length) {
        panel.replaceChildren(el("p", { class: "muted", text: !plugins.op ? "插件列表是服务器的数据，只有 OP 可以查看（只显示你是 OP 的服务器）。"
          : tab.id === "proxy" ? "没有你能查看的代理端（BungeeCord / Velocity）。" : "没有你能查看的子服。" }));
        return;
      }
      const all = el("input", { type: "checkbox" });
      const holder = el("div");
      let current = null;
      const drawServer = () => {
        const server = current;
        if (server.error) { holder.replaceChildren(el("p", { class: "error", text: server.error })); return; }
        const { nodes, edges, alone } = pluginGraph(server.plugins, all.checked);
        holder.replaceChildren(...[
          nodes.length ? drawMap(nodes, edges, PLUGIN_WORDS) : el("p", { class: "muted", text: "这台服务器的插件之间没有依赖关系。" }),
          alone.length ? el("p", { class: "muted small", text: `没有依赖关系的插件（${alone.length} 个）：${alone.map((n) => n.name).join("、")}` }) : null,
        ].filter(Boolean));
      };
      all.addEventListener("change", drawServer);
      const tabs = serverTabs(servers.map((s) => ({ id: s.id, name: s.name, title: s.error || null })), (s) => {
        current = servers.find((x) => x.id === s.id);
        drawServer();
      }, { prefKey: `moduleMap.${tab.id}`, label: "服务器" });
      panel.replaceChildren(el("div", { class: "module-map-servers" }, tabs.node,
        el("label", { class: "small module-map-all" }, all, el("span", { text: "显示没有依赖关系的插件" }))), holder);
    } catch (error) {
      panel.replaceChildren(el("p", { class: "error", text: error.message }));
    }
  }
  const top = serverTabs([{ id: "modules", name: "后台模组" }, { id: "proxy", name: "代理和插件" }, { id: "sub", name: "子服和插件" }],
    show, { prefKey: "moduleMap.tab", label: "关系图" });
  top.node.classList.add("module-map-tabs");
  view.body.replaceChildren(top.node, panel);
  return view;
}

// One relation picture with its legend and the details column.
function drawMap(nodes, edges, words) {
  W = 1000;
  H = Math.max(620, Math.ceil(nodes.length / 7) * 150);
  const at = layout(nodes, edges);
  const STATE = words.states;
  const picture = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "module-map", role: "img", "aria-label": words.label });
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
  const taken = [];       // points on the lines drawn so far
  const labels = [];      // label boxes so far
  // 2.12.0-beta.2: A → B and B → A (e.g. FAWE needs MCwebsite, MCwebsite can use FAWE) share one route and are
  // drawn as a double line, one line for each direction, each with its own style and arrow
  const pairKey = (x, y) => (x < y ? `${x}\u0000${y}` : `${y}\u0000${x}`);
  const directed = new Set(edges.map((e) => `${e.from}\u0000${e.to}`));
  const shared = new Map();    // pair → control point
  const edgeNodes = edges.map((e) => {
    const a = at.get(e.from); const b = at.get(e.to);
    const from = nodes.find((n) => n.key === e.from); const to = nodes.find((n) => n.key === e.to);
    const mutual = e.from !== e.to && directed.has(`${e.to}\u0000${e.from}`);
    // a curve round the other circles (and not on top of other lines)
    const obstacles = nodes.filter((n) => n.key !== e.from && n.key !== e.to)
      .map((n) => ({ x: at.get(n.key).x, y: at.get(n.key).y, r: radius(n) }));
    let control = mutual ? shared.get(pairKey(e.from, e.to)) : null;
    if (!control) {
      control = route([a.x, a.y], [b.x, b.y], obstacles, taken);
      if (mutual) shared.set(pairKey(e.from, e.to), control);
      for (let i = 1; i < 24; i++) taken.push(curveAt([a.x, a.y], control, [b.x, b.y], i / 24));
    }
    // the double line: each direction moved 3.5 px to its own left, so the two run side by side
    const len = Math.max(1, Math.hypot(b.x - a.x, b.y - a.y));
    const shift = mutual ? [-(b.y - a.y) / len * 3.5, (b.x - a.x) / len * 3.5] : [0, 0];
    const mx = control[0] + shift[0]; const my = control[1] + shift[1];
    const start = [a.x + shift[0] + (mx - a.x) / Math.hypot(mx - a.x, my - a.y) * radius(from), a.y + shift[1] + (my - a.y) / Math.hypot(mx - a.x, my - a.y) * radius(from)];
    const end = [b.x + shift[0] + (mx - b.x) / Math.hypot(mx - b.x, my - b.y) * (radius(to) + 4), b.y + shift[1] + (my - b.y) / Math.hypot(mx - b.x, my - b.y) * (radius(to) + 4)];
    const kind = e.tooOld ? "old" : e.kind;
    const text = `${from.name} ${KIND[e.kind]} ${to.name}${e.min ? ` ${e.min}+` : ""}${e.purpose ? `：${e.purpose}` : ""}${e.tooOld ? `（已安装的 ${to.version} 太旧）` : ""}`;
    const path = svg("path", { d: `M${start[0]},${start[1]} Q${mx},${my} ${end[0]},${end[1]}`, class: `mm-edge mm-${kind}`,
      "marker-end": `url(#mm-arrow-${kind})` }, svg("title", {}, text));
    // the version label: on the line, where it covers no circle and no other label
    let label = null;
    if (e.min) {
      const width = 7 * (e.min.length + 1); const height = 14;
      const clear = (p) => obstacles.concat([{ x: a.x, y: a.y, r: radius(from) }, { x: b.x, y: b.y, r: radius(to) }])
        .every((o) => Math.abs(p[0] - o.x) > width / 2 + o.r * 0.8 || Math.abs(p[1] - o.y) > height / 2 + o.r * 0.8)
        && labels.every((q) => Math.abs(p[0] - q[0]) > width || Math.abs(p[1] - q[1]) > height);
      const spot = [0.5, 0.4, 0.6, 0.3, 0.7, 0.25, 0.75].map((t) => curveAt([a.x, a.y], [mx, my], [b.x, b.y], t)).find(clear)
        || curveAt([a.x, a.y], [mx, my], [b.x, b.y], 0.5);
      labels.push(spot);
      label = svg("text", { x: spot[0], y: spot[1] + 4, class: `mm-edge-label mm-${kind}`, "text-anchor": "middle" }, `${e.min}+`);
    }
    const group = svg("g", { "data-from": e.from, "data-to": e.to, ...(mutual ? { "data-mutual": "1" } : {}) }, path, label);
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
      details.replaceChildren(el("p", { class: "muted small", text: words.hint }), summary());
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
      ...section(words.requires, out.filter((e) => e.kind === "requires"), (e) => name(e.to)),
      ...section(words.optional, out.filter((e) => e.kind === "optional"), (e) => name(e.to)),
      ...section("替代", out.filter((e) => e.kind === "replaces"), (e) => name(e.to)),
      ...section(words.neededBy, into.filter((e) => e.kind === "requires"), (e) => name(e.from)),
      ...section(words.optionalBy, into.filter((e) => e.kind === "optional"), (e) => name(e.from)),
      ...section("被替代", into.filter((e) => e.kind === "replaces"), (e) => name(e.from)),
      !out.length && !into.length ? el("p", { class: "muted small", text: words.none }) : null,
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
      words.plugins
        ? el("p", { class: "small", text: `已启用 ${count(["running"])} 个 · 未启用 ${count(["stopped"])} 个 · 缺少 ${count(["missing"])} 个` })
        : el("p", { class: "small", text: `已安装 ${count(["running", "loaded", "stopped", "failed"])} 个 · 未启用 ${count(["disabled"])} 个 · 未安装 ${count(["available", "missing"])} 个` }),
      ...problems.map((e) => {
        const from = nodes.find((n) => n.key === e.from).name; const to = nodes.find((n) => n.key === e.to);
        return el("p", { class: "error small", text: e.tooOld ? `${from} 需要 ${to.name} ${e.min}+，已安装的是 ${to.version}`
          : `${from} 需要 ${to.name}，但它${STATE[to.state] || to.state}` });
      }));
  }
  const legend = words.plugins
    ? el("div", { class: "module-map-legend small" },
      el("span", { class: "mm-key mm-key-requires", text: "依赖（depend）" }), el("span", { class: "mm-key mm-key-optional", text: "软依赖（softdepend）" }),
      el("span", { class: "mm-key mm-key-mutual", text: "双线：互相依赖（A→B 和 B→A）" }),
      el("span", { class: "mm-key mm-key-ghost", text: "没有安装" }), el("span", { class: "mm-key mm-key-stopped", text: "未启用" }))
    : el("div", { class: "module-map-legend small" },
      el("span", { class: "mm-key mm-key-requires", text: "需要（前置）" }), el("span", { class: "mm-key mm-key-optional", text: "可选联动" }),
      el("span", { class: "mm-key mm-key-mutual", text: "双线：互相关联（A→B 和 B→A）" }),
      el("span", { class: "mm-key mm-key-replaces", text: "替代" }), el("span", { class: "mm-key mm-key-old", text: "版本不够" }),
      el("span", { class: "mm-key mm-key-ghost", text: "未安装 / 已卸载" }), el("span", { class: "mm-key mm-key-disabled", text: "未启用" }),
      el("span", { class: "mm-key mm-key-update", text: "有新版本" }));
  const wrap = el("div", { class: "module-map-wrap" }, el("div", { class: "module-map-picture" }, picture, legend), details);
  picture.addEventListener("click", (e) => { if (e.target === picture && focused) focus(focused); });
  showDetails(null);
  return wrap;
}
