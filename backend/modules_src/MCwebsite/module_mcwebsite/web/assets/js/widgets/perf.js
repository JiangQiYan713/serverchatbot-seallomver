// 服务器性能历史（2.10.0，OP 组件）：顶栏是服务器标签（没有 OP 的服务器灰色、不能点），左边是查询列表
// （TPS / MSPT / CPU / 内存 / 实体 / 区块 / 在线人数 / 延迟 / 存储），右边是所选项目的曲线图。
// 后台每隔一段时间向各服务器取一次数据（config_MCwebsite.yml 的 performance）。
// 2.11.0-beta.3：三种标签页各有自己的查询列表——游戏服、BungeeCord 代理（玩家、子服、代理到子服的延迟）、
// 机器人后台本身（只有 owner 看得到：线路检测、连接的服务器、进程 CPU / 内存、程序和数据占用的空间）。
"use strict";
import { api, el, pref, serverTabs, setPref } from "../core.js";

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

// 第 6 条以后的曲线（每个世界 / 模块一条）用算出来的颜色；CSSOM 设置，CSP 允许
const extraColor = (index) => index < 5 ? "" : `hsl(${(index * 67 + 20) % 360} 65% 50%)`;
function tint(node, index) {
  const color = extraColor(index);
  if (color) { node.style.stroke = color; node.style.background = color; }
  return node;
}

// 要画的曲线：固定的 series，加上按名称的（named：前缀 → 名称模板，例如 world:<文件夹> → 世界-<文件夹> 文件夹）
function seriesOf(points, metric) {
  const fixed = Object.entries(metric.series);
  const named = [];
  for (const [prefix, pattern] of Object.entries(metric.named || {})) {
    const keys = [...new Set(points.flatMap((p) => Object.keys(p).filter((k) => k.startsWith(prefix))))].sort();
    named.push(...keys.map((key) => [key, pattern.replace("{0}", key.slice(prefix.length))]));
  }
  return [...fixed, ...named].filter(([key]) => points.some((p) => p[key] !== undefined));
}

// CPU 页下方：最新一次采样里每个核心的占用；这个服务器只能用的核心加框，主线程最后所在的核心标出来（Linux）
function coreList(points) {
  const last = [...points].reverse().find((p) => Object.keys(p).some((k) => k.startsWith("core:")));
  if (!last) return el("p", { class: "muted small", text: "没有各核心的数据（需要 Linux，以及 2.12.0-beta.4+ 插件）。" });
  const cores = Object.keys(last).filter((k) => k.startsWith("core:")).map((k) => Number(k.slice(5))).sort((a, b) => a - b);
  const pinned = cores.some((c) => last[`pin:${c}`]);
  const main = last.mainCore;
  return el("div", { class: "perf-cores" },
    el("p", { class: "muted small" },
      el("span", { text: pinned ? "加框的核心是这个进程能用的（taskset / 容器限制）。" : "这个进程可以用所有核心。" }),
      main !== undefined ? el("span", { text: `主线程最后在核心 ${main} 上运行。` }) : null,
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

// 一张折线图：series = [[key, 名称], …]
function chart(points, metric, since, until) {
  const series = seriesOf(points, metric);
  const wrap = el("div", { class: "perf-chart" });
  if (!series.length) {
    wrap.append(el("p", { class: "muted perf-empty", text: points.length ? "这段时间没有这一项的数据（插件或服务器不支持，或没有玩家在线）。" : "这段时间还没有记录。" }));
    return wrap;
  }
  const values = series.flatMap(([key]) => points.map((p) => p[key]).filter((v) => v !== undefined));
  let low = Math.min(0, ...values), high = Math.max(...values, metric.max || 0);
  if (high === low) high = low + 1;
  const step = niceStep(high - low);
  high = Math.ceil(high / step) * step;
  low = Math.floor(low / step) * step;
  const x = (t) => PAD.l + (t - since) / (until - since) * (W - PAD.l - PAD.r);
  const y = (v) => PAD.t + (1 - (v - low) / (high - low)) * (H - PAD.t - PAD.b);
  const grid = svg("g", { class: "perf-grid" });
  for (let v = low; v <= high + step / 2; v += step) {
    grid.append(svg("line", { x1: PAD.l, x2: W - PAD.r, y1: y(v), y2: y(v) }),
      svg("text", { x: PAD.l - 6, y: y(v) + 4, "text-anchor": "end", class: "perf-axis" }, document.createTextNode(fmt(v))));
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
  const lines = series.map(([key], index) => {
    let d = "", last = null;
    for (const p of points) {
      if (p[key] === undefined) { last = null; continue; }
      d += `${last === null || p.at - last > gap ? "M" : "L"}${x(p.at).toFixed(1)},${y(p[key]).toFixed(1)}`;
      last = p.at;
    }
    return tint(svg("path", { d, class: `perf-line s${index + 1}` }), index);
  });
  const cursor = svg("line", { class: "perf-cursor", y1: PAD.t, y2: H - PAD.b, x1: -10, x2: -10 });
  const graph = svg("svg", { viewBox: `0 0 ${W} ${H}`, class: "perf-svg", role: "img", "aria-label": metric.label }, grid, ...lines, cursor);
  const tip = el("div", { class: "perf-tip", hidden: "" });
  graph.addEventListener("pointermove", (event) => {
    const box = graph.getBoundingClientRect();
    const t = since + ((event.clientX - box.left) / box.width * W - PAD.l) / (W - PAD.l - PAD.r) * span;
    let best = null;
    for (const p of points) if (!best || Math.abs(p.at - t) < Math.abs(best.at - t)) best = p;
    if (!best) return;
    cursor.setAttribute("x1", x(best.at)); cursor.setAttribute("x2", x(best.at));
    tip.replaceChildren(el("strong", { text: new Date(best.at).toLocaleString() }),
      ...series.map(([key, name], index) => el("div", {}, tint(el("span", { class: `perf-dot s${index + 1}` }), index), ` ${name}：${fmt(best[key], metric.unit)}`)));
    tip.hidden = false;
  });
  graph.addEventListener("pointerleave", () => { tip.hidden = true; cursor.setAttribute("x1", -10); cursor.setAttribute("x2", -10); });
  const legend = el("div", { class: "perf-legend" }, ...series.map(([, name], index) =>
    el("span", {}, tint(el("span", { class: `perf-dot s${index + 1}` }), index), " " + name)));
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
      const first = (answer ? seriesOf(answer.points, m)[0]?.[0] : null) || Object.keys(m.series)[0];
      return el("li", {}, el("button", {
        type: "button", role: "option", "aria-selected": String(id === metric), class: "perf-metric" + (id === metric ? " active" : ""),
        onclick: () => { metric = id; setPref(`perf.metric.${(server && server.kind) || "server"}`, id); drawList(); drawChart(); },
      }, el("span", { text: m.label }), el("span", { class: "muted small", text: answer ? fmt(latest(first), m.unit) : "" })));
    }));
  }
  function drawChart() {
    if (!answer) { right.replaceChildren(); return; }
    const m = metrics[metric];
    right.replaceChildren(...[el("h4", { text: m.label + (m.unit ? `（${m.unit}）` : "") }),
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
