// 服务器性能历史（2.10.0，OP 组件）：顶栏是服务器标签（没有 OP 的服务器灰色、不能点），左边是查询列表
// （TPS / MSPT / CPU / 内存 / 实体 / 区块 / 在线人数 / 延迟 / 存储），右边是所选项目的曲线图。
// 后台每隔一段时间向各服务器取一次数据（config_MCwebsite.yml 的 performance）。
// 2.11.0-beta.3：三种标签页各有自己的查询列表——游戏服、BungeeCord 代理（玩家、子服、代理到子服的延迟）、
// 机器人后台本身（只有 owner 看得到：线路检测、连接的服务器、进程 CPU / 内存、程序和数据占用的空间）。
"use strict";
import { api, el, pref, serverTabs, setPref } from "/assets/js/core.js";

const SVG = "http://www.w3.org/2000/svg";
const W = 640, H = 260, PAD = { l: 46, r: 10, t: 10, b: 24 };

function svg(name, attrs = {}, ...children) {
  const node = document.createElementNS(SVG, name);
  for (const [key, value] of Object.entries(attrs)) if (value !== null && value !== undefined) node.setAttribute(key, String(value));
  node.append(...children.filter(Boolean));
  return node;
}

function niceStep(span) {
  const raw = span / 4;
  const power = 10 ** Math.floor(Math.log10(raw || 1));
  return [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw) || power * 10;
}

const fmt = (value, unit) => value === undefined || value === null ? "—"
  : `${Math.abs(value) >= 100 ? Math.round(value).toLocaleString() : (Math.round(value * 100) / 100).toLocaleString()}${unit ? " " + unit : ""}`;

function timeLabel(ms, span) {
  const date = new Date(ms);
  return span > 86400000 * 1.5 ? `${date.getMonth() + 1}/${date.getDate()} ${String(date.getHours()).padStart(2, "0")}时`
    : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

// 颜色跟着项目走，不跟着顺序（2.11.0-beta.5）：固定项目按它在列表里的位置取前 5 种颜色，
// 第 6 个起和按名称的曲线（每个世界 / 模块 / 子服）用名字算出来的颜色。CSSOM 设置，CSP 允许
function hue(key) {
  let h = 0;
  for (const ch of key) h = (h * 31 + ch.codePointAt(0)) >>> 0;
  return (h * 137) % 360;
}
function tint(node, line) {
  if (line.cls) node.classList.add(line.cls);
  else { const color = `hsl(${hue(line.key)} 65% 48%)`; node.style.stroke = color; node.style.background = color; }
  return node;
}

// 要画的曲线：[{key, name, cls, has}]。固定的 series 总是列出（这段时间没有数据时 has = false，
// 图例变灰、鼠标处写“无数据”），optional 里的只在有数据时列出；按名称的（named：前缀 → 名称模板，
// 例如 world:<文件夹> → 世界-<文件夹> 文件夹）只列出有数据的
function seriesOf(points, metric) {
  const has = (key) => points.some((p) => p[key] !== undefined);
  const sides = [["left", metric], ...(metric.right ? [["right", metric.right]] : [])];
  // 颜色序号：左轴的固定项目在前，右轴的接着排（不管有没有数据，序号都不变）
  const fixedKeys = sides.flatMap(([, side]) => Object.keys(side.series));
  const lines = [];
  for (const [axis, side] of sides) {
    const optional = new Set(side.optional || []);
    for (const [key, name] of Object.entries(side.series)) {
      const index = fixedKeys.indexOf(key);
      const line = { key, name, axis, unit: side.unit, cls: index < 5 ? `s${index + 1}` : "", has: has(key) };
      if (line.has || !optional.has(key)) lines.push(line);
    }
    for (const [prefix, pattern] of Object.entries(side.named || {})) {
      const keys = [...new Set(points.flatMap((p) => Object.keys(p).filter((k) => k.startsWith(prefix) && !fixedKeys.includes(k))))].sort();
      lines.push(...keys.map((key) => ({ key, name: pattern.replace("{0}", key.slice(prefix.length)), axis, unit: side.unit, cls: "", has: true })));
    }
  }
  return lines;
}

// CPU 页下方：最新一次采样里每个核心的占用；这个服务器只能用的核心加框，主线程所在的核心标出来
// （Linux；2.11.0-beta.6 起 Paper 在 Windows 上也有，插件 2.12.0-beta.6+）
function coreList(points) {
  const last = [...points].reverse().find((p) => Object.keys(p).some((k) => k.startsWith("core:")));
  if (!last) return el("p", { class: "muted small", text: "没有各核心的数据（需要 Linux 和 2.12.0-beta.4+ 插件，或者 Windows 上的 Paper 和 2.12.0-beta.6+ 插件；代理在 Windows 上没有）。" });
  const cores = Object.keys(last).filter((k) => k.startsWith("core:")).map((k) => Number(k.slice(5))).sort((a, b) => a - b);
  const pinned = cores.some((c) => last[`pin:${c}`]);
  const main = last.mainCore;
  return el("div", { class: "perf-cores" },
    el("p", { class: "muted small" },
      el("span", { text: pinned ? "加框的核心是这个进程能用的（taskset / 容器限制，Windows：任务管理器的“设置相关性”）。" : "这个进程可以用所有核心。" }),
      main !== undefined ? el("span", { text: `主线程在核心 ${main} 上（采样时）。` }) : null,
      el("span", { text: "（最新一次采样）" })),
    el("div", { class: "perf-core-grid" }, ...cores.map((core) => {
      const use = last[`core:${core}`];
      const chip = el("div", { class: "perf-core" + (last[`pin:${core}`] ? " pinned" : "") + (core === main ? " main" : ""),
        title: core === main ? `核心 ${core}：${fmt(use, "%")}（主线程）` : `核心 ${core}：${fmt(use, "%")}` },
      el("span", { class: "perf-core-bar", style: `height:${Math.max(0, Math.min(100, use || 0))}%` }),
      el("span", { class: "perf-core-name", text: String(core) }),
      el("span", { class: "perf-core-use", text: `${Math.round(use || 0)}%` }));
      return chip;
    })));
}

// 一个 y 轴的范围：从 0（或更小的值）到最大值，取整到好看的刻度；integer 的轴刻度是整数
function scale(values, side) {
  let low = Math.min(0, ...values), high = Math.max(...values, side.max || 0);
  if (high === low) high = low + 1;
  let step = niceStep(high - low);
  if (side.integer) step = Math.max(1, Math.ceil(step));
  high = Math.ceil(high / step) * step;
  low = Math.floor(low / step) * step;
  return { low, high, step, y: (v) => PAD.t + (1 - (v - low) / (high - low)) * (H - PAD.t - PAD.b) };
}

// 一张折线图（2.11.0-beta.7：可以有左右两个 y 轴，x 轴的时间共用；点图例把那条线放到最上层）
function chart(points, metric, since, until) {
  const series = seriesOf(points, metric);
  const wrap = el("div", { class: "perf-chart" });
  if (!series.some((line) => line.has)) {
    wrap.append(el("p", { class: "muted perf-empty", text: points.length ? "这段时间没有这一项的数据（插件或服务器不支持，或没有玩家在线）。" : "这段时间还没有记录。" }));
    return wrap;
  }
  const right = metric.right ? 50 : PAD.r;
  const x = (t) => PAD.l + (t - since) / (until - since) * (W - PAD.l - right);
  const valuesOf = (axis) => series.filter((line) => line.axis === axis)
    .flatMap(({ key }) => points.map((p) => p[key]).filter((v) => v !== undefined));
  const scales = { left: scale(valuesOf("left"), metric) };
  if (metric.right) scales.right = scale(valuesOf("right"), metric.right);
  const grid = svg("g", { class: "perf-grid" });
  const ticks = (s) => { const list = []; for (let v = s.low; v <= s.high + s.step / 2; v += s.step) list.push(v); return list; };
  for (const v of ticks(scales.left)) {
    grid.append(svg("line", { x1: PAD.l, x2: W - right, y1: scales.left.y(v), y2: scales.left.y(v) }),
      svg("text", { x: PAD.l - 6, y: scales.left.y(v) + 4, "text-anchor": "end", class: "perf-axis" }, document.createTextNode(fmt(v))));
  }
  if (scales.right) {
    for (const v of ticks(scales.right)) {
      grid.append(svg("text", { x: W - right + 6, y: scales.right.y(v) + 4, "text-anchor": "start", class: "perf-axis perf-axis-right" },
        document.createTextNode(fmt(v))));
    }
    grid.append(svg("line", { class: "perf-axis-line", x1: W - right, x2: W - right, y1: PAD.t, y2: H - PAD.b }));
  }
  const span = until - since;
  for (let i = 0; i <= 4; i++) {
    const t = since + span * i / 4;
    grid.append(svg("text", { x: x(t), y: H - 6, "text-anchor": i === 0 ? "start" : i === 4 ? "end" : "middle", class: "perf-axis" },
      document.createTextNode(timeLabel(t, span))));
  }
  // 间隔超过平常 3 倍的地方断开（服务器关着的时候）
  const steps = points.slice(1).map((p, i) => p.at - points[i].at).sort((a, b) => a - b);
  const gap = steps.length ? steps[Math.floor(steps.length / 2)] * 3 : Infinity;
  const paths = new Map();
  for (const line of series.filter((l) => l.has)) {
    const y = scales[line.axis].y;
    let d = "", last = null;
    for (const p of points) {
      if (p[line.key] === undefined) { last = null; continue; }
      d += `${last === null || p.at - last > gap ? "M" : "L"}${x(p.at).toFixed(1)},${y(p[line.key]).toFixed(1)}`;
      last = p.at;
    }
    paths.set(line.key, tint(svg("path", { d, class: "perf-line" + (line.axis === "right" ? " right" : "") }), line));
  }
  const cursor = svg("line", { class: "perf-cursor", y1: PAD.t, y2: H - PAD.b, x1: -10, x2: -10 });
  const graph = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "perf-svg", role: "img", "aria-label": metric.label }, grid, ...paths.values(), cursor);
  const tip = el("div", { class: "perf-tip", hidden: "" });
  graph.addEventListener("pointermove", (event) => {
    const box = graph.getBoundingClientRect();
    const t = since + ((event.clientX - box.left) / box.width * W - PAD.l) / (W - PAD.l - right) * span;
    let best = null;
    for (const p of points) if (!best || Math.abs(p.at - t) < Math.abs(best.at - t)) best = p;
    if (!best) return;
    cursor.setAttribute("x1", x(best.at)); cursor.setAttribute("x2", x(best.at));
    tip.replaceChildren(el("strong", { text: new Date(best.at).toLocaleString() }),
      ...series.map((line) => el("div", { class: best[line.key] === undefined ? "perf-missing" : null },
        tint(el("span", { class: "perf-dot" }), line), " ", el("span", { text: line.name }), "：",
        best[line.key] === undefined ? el("span", { text: "无数据" }) : fmt(best[line.key], line.unit))));
    tip.hidden = false;
  });
  graph.addEventListener("pointerleave", () => { tip.hidden = true; cursor.setAttribute("x1", -10); cursor.setAttribute("x2", -10); });
  const items = [];
  const legend = el("div", { class: "perf-legend" }, ...series.map((line) => {
    const item = el(line.has ? "button" : "span", {
      type: line.has ? "button" : null, class: "perf-legend-item" + (line.has ? "" : " perf-missing"),
      title: line.has ? "点击把这条线放到最上层" : "这段时间没有数据", "aria-pressed": line.has ? "false" : null,
      onclick: line.has ? () => {
        graph.insertBefore(paths.get(line.key), cursor);      // SVG 里后画的在上面
        for (const other of items) other.setAttribute("aria-pressed", String(other === item));
        for (const [key, path] of paths) path.classList.toggle("front", key === line.key);
      } : null,
    }, tint(el("span", { class: "perf-dot" }), line), " ", el("span", { text: line.name }),
    metric.right ? el("span", { class: "muted perf-side", text: line.axis === "right" ? "（右轴）" : "（左轴）" }) : null);
    if (line.has) items.push(item);
    return item;
  }));
  wrap.append(legend, el("div", { class: "perf-plot" }, graph, tip));
  return wrap;
}

export function renderPerf(data) {
  const metricsOf = (s) => data.metrics[(s && s.kind) || "server"] || data.metrics.server;
  let metrics = metricsOf(null);
  const pickMetric = (s) => {
    const saved = pref(`perf.metric.${(s && s.kind) || "server"}`) || pref("perf.metric");
    return saved in metrics ? saved : Object.keys(metrics)[0];
  };
  let metric = pickMetric(null);
  let range = data.ranges.includes(pref("perf.range")) ? pref("perf.range") : "24h";
  let server = null;
  let answer = null;
  const list = el("ul", { class: "perf-metrics", role: "listbox", "aria-label": "查询列表" });
  const right = el("div", { class: "perf-right" });
  const status = el("p", { class: "muted small", role: "status" });

  function latest(key) {
    for (let i = (answer?.points || []).length - 1; i >= 0; i--) if (answer.points[i][key] !== undefined) return answer.points[i][key];
    return undefined;
  }
  function drawList() {
    list.replaceChildren(...Object.entries(metrics).map(([id, m]) => {
      const first = (answer ? seriesOf(answer.points, m).find((line) => line.has)?.key : null) || Object.keys(m.series)[0];
      return el("li", {}, el("button", {
        type: "button", role: "option", "aria-selected": String(id === metric), class: "perf-metric" + (id === metric ? " active" : ""),
        onclick: () => { metric = id; setPref(`perf.metric.${(server && server.kind) || "server"}`, id); drawList(); drawChart(); },
      }, el("span", { text: m.label }), el("span", { class: "muted small", text: answer ? fmt(latest(first), m.unit) : "" })));
    }));
  }
  function drawChart() {
    if (!answer) { right.replaceChildren(); return; }
    const m = metrics[metric];
    const units = [m.unit, m.right?.unit].filter(Boolean).join(" · ");
    right.replaceChildren(...[el("h4", { text: m.label + (units ? `（${units}）` : "") }),
      m.note ? el("p", { class: "muted small", text: m.note }) : null, chart(answer.points, m, answer.since, answer.until),
      m.cores ? coreList(answer.points) : null].filter(Boolean));
  }
  async function load() {
    if (!server) return;
    status.textContent = "读取…";
    const current = server;
    try {
      const result = await api("GET", "/api/perf?" + new URLSearchParams({ server: server.id, range }));
      if (current !== server) return;
      answer = result;
      status.textContent = `${result.samples} 次采样` + (server.online ? "" : " · 服务器现在没有连接") +
        (!data.enabled ? " · 采样已关闭（config_MCwebsite.yml 的 performance.enabled）" : ` · 每 ${data.interval} 秒一次，保留 ${data.keepDays} 天`);
    } catch (error) { answer = null; status.textContent = error.message; }
    drawList(); drawChart();
  }
  const ranges = el("div", { class: "tabs perf-ranges", role: "group", "aria-label": "时间范围" },
    ...data.ranges.map((value) => el("button", {
      type: "button", class: "tab" + (value === range ? " active" : ""), text: { "1h": "1 小时", "6h": "6 小时", "24h": "24 小时", "7d": "7 天", "30d": "30 天" }[value] || value,
      onclick: (event) => { range = value; setPref("perf.range", value); for (const b of ranges.children) b.classList.toggle("active", b === event.target); load(); },
    })));
  const tabsList = data.servers.map((s) => ({ ...s, disabled: !s.ops ? "你不是这台服务器的 OP"
    : !s.supported && !s.last ? (s.kind === "proxy" ? "代理上的插件太旧（需要 2.12.0-beta.3+）" : "这台服务器的插件太旧（需要 2.11.0+）") : "" }));
  if (!tabsList.length) return el("p", { class: "muted", text: "还没有能提供性能数据的服务器（需要 2.11.0 或更新的 MC 插件）。" });
  const tabs = serverTabs(tabsList, (picked) => {
    server = picked;
    metrics = metricsOf(picked);
    metric = pickMetric(picked);
    answer = null;
    drawList();
    load();
  }, { prefKey: "perf.server", label: "服务器" });
  const usable = tabsList.some((s) => !s.disabled);
  drawList();
  return el("div", { class: "perf" }, tabs.node,
    el("div", { class: "perf-toolbar" }, ranges, el("button", { type: "button", class: "ghost small", text: "刷新", onclick: load })),
    usable ? el("div", { class: "perf-body" }, list, right) : el("p", { class: "muted", text: "你不是任何一台服务器的 OP。" }),
    status);
}
export const RENDERERS = { perf: renderPerf };
