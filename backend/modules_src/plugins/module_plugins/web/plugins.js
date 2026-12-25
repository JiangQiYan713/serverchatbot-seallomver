// 插件检测（OP / owner）：左栏是服务器列表（群组服按代理分组），右栏是选中服务器的插件明细：
// 版本、是否启用、与网页的关系（必选 / 可选 / 无关，按服务器在网络里的角色判断）、最新版本。
// 最新版本只在点“检查最新版本”或单个插件的“检查”时查询（SpigotMC / Modrinth / Hangar / GitHub）。
"use strict";
import { api, el, errorDialog } from "/assets/js/core.js";
import { subServerState } from "/assets/js/widgets/basic.js";

let stylesheet = null;
function ensureStyle() {
  if (stylesheet) return;
  stylesheet = el("link", { rel: "stylesheet", href: "/ext/plugins/plugins.css" });
  document.head.append(stylesheet);
}

const STATUS = {
  latest: ["最新", "yes"], outdated: ["有更新", "warn"], newer: ["比发布版新", "muted"], different: ["版本不同", "muted"],
  // 本项目插件：新版本只是跟着外壳升版本号，插件代码没变（2.7.2）
  same_code: ["仅版本跟进", "yes"],
};
const KIND = {
  proxy: "代理：AuthMeBungee、SkinsRestorer 必须装在代理上",
  auth: "认证子服（AuthMeBungee 的 authServers）：网页登录在这里校验密码，需要 AuthMe",
  sub: "子服：不是认证子服，可以不装 AuthMe；皮肤由代理管理",
  server: "独立服务器",
};
let filter = "all";
let selected = "";

function latestCell(plugin, server, reload, enabled) {
  const box = el("span", { class: "latest" });
  if (plugin.checking) return box.append(el("span", { class: "muted small", text: "查询中…" })), box;
  const latest = plugin.latest;
  if (latest && latest.error) box.append(el("span", { class: "muted small", title: latest.error, text: "未找到" }));
  else if (latest) {
    const [text, cls] = STATUS[latest.status] || ["", "muted"];
    const when = latest.checked ? `；查询于 ${new Date(latest.checked * 1000).toLocaleString()}` : "";
    const parts = [latest.url
      ? el("a", { href: latest.url, target: "_blank", rel: "noopener noreferrer", text: latest.version, title: `来源：${latest.source}${when}` })
      : el("span", { text: latest.version, title: when.slice(1) })];
    if (latest.prerelease) parts.push(el("span", { class: "muted small", text: "（预发布）" }));
    parts.push(el("span", { class: "status " + cls, text,
      title: latest.status === "same_code" ? `插件代码自 ${latest.codeSince} 起没有变化，新版本只是跟着后台升了版本号；不换也不会缺少功能` : "" }));
    box.append(...parts);
  } else box.append(el("span", { class: "muted small", text: "—" }));
  if (enabled && plugin.name) {
    box.append(el("button", { type: "button", class: "ghost small plugin-check", text: "检查", title: `查询 ${plugin.name} 的最新版本`,
      onclick: async (event) => {
        event.target.disabled = true;
        await api("POST", "/api/plugins/check", { server: server.id, plugin: plugin.name }).catch(errorDialog);
        setTimeout(reload, 2500);
      } }));
  }
  return box;
}

// 左栏的条目：key → { label, sub, server(已连接的服务器), state(子服状态), kind }
function entries(data) {
  const byId = new Map(data.servers.map((s) => [s.id, s]));
  const groups = [];
  for (const net of data.networks || []) {
    const items = [];
    const proxy = byId.get(net.id);
    items.push({ key: `s:${net.id}`, label: net.name, badge: "代理", server: proxy, offline: !net.online && !proxy });
    byId.delete(net.id);
    const subs = [...net.servers].sort((a, b) => (a.priority < 0) - (b.priority < 0) || a.priority - b.priority
      || a.name.localeCompare(b.name));
    for (const sub of subs) {
      const own = sub.id && byId.get(sub.id);
      if (own) byId.delete(sub.id);
      items.push({ key: own ? `s:${sub.id}` : `n:${net.id}/${sub.name}`, label: sub.displayName, name: sub.name,
        server: own, sub, state: subServerState(sub), child: true });
    }
    groups.push({ title: net.name, items });
  }
  const rest = [...byId.values()].map((s) => ({ key: `s:${s.id}`, label: s.name, server: s }));
  if (rest.length) groups.push({ title: groups.length ? "独立服务器" : "", items: rest });
  return groups;
}

export function renderPlugins(data, { reload }) {
  ensureStyle();
  const box = el("div", { class: "plugins" });
  const counts = { all: 0, required: 0, optional: 0, unrelated: 0 };
  for (const server of data.servers) for (const p of server.plugins) { counts.all++; counts[p.category]++; }
  const rerender = () => box.replaceWith(renderPlugins(data, { reload }));
  const chips = el("div", { class: "chips" }, ...[["all", "全部"], ...Object.entries(data.categories)].map(([key, name]) =>
    el("button", { type: "button", class: "chip" + (filter === key ? " active" : ""), text: `${name}（${counts[key] || 0}）`,
      onclick: () => { filter = key; rerender(); } })));
  const tools = el("div", { class: "row gap" }, chips);
  if (data.checkLatest) {
    tools.append(el("button", { type: "button", class: "ghost small", text: "检查最新版本", title: "查询所有服务器全部插件的最新版本",
      onclick: async (event) => {
        event.target.disabled = true;
        await api("POST", "/api/plugins/check").catch(errorDialog);
        setTimeout(reload, 3000);
      } }));
  }
  box.append(tools);
  if (data.checking) {
    box.append(el("p", { class: "muted small", text: `正在查询 ${data.checking} 个插件的最新版本，稍后自动刷新…` }));
    setTimeout(() => { if (box.isConnected) reload(); }, 4000);
  }
  const groups = entries(data);
  const all = groups.flatMap((g) => g.items);
  if (!all.length) return box.append(el("p", { class: "muted", text: "没有已连接的服务器。" })), box;
  if (!all.some((item) => item.key === selected)) selected = (all.find((item) => item.server) || all[0]).key;

  const list = el("div", { class: "plugins-list" });
  for (const group of groups) {
    if (group.title && groups.length > 1) list.append(el("div", { class: "plugins-list-title", text: group.title }));
    for (const item of group.items) {
      const shown = item.server ? item.server.plugins.filter((p) => filter === "all" || p.category === filter).length : null;
      const missing = item.server && item.server.missingRequired && item.server.missingRequired.length;
      const tags = [];
      if (item.badge) tags.push(el("span", { class: "badge", text: item.badge }));
      if (item.sub && item.sub.authServer) tags.push(el("span", { class: "badge", title: "AuthMeBungee 的认证子服", text: "认证" }));
      if (item.sub && item.sub.priority >= 0) tags.push(el("span", { class: "muted small", title: "代理 priorities 里的顺序：玩家进入代理后依次尝试", text: `#${item.sub.priority + 1}` }));
      if (item.state && item.state.text) tags.push(el("span", { class: "status " + (item.state.warn ? "warn" : item.state.down ? "no" : "muted"),
        title: item.state.help, text: item.state.text }));
      if (item.offline) tags.push(el("span", { class: "status muted", text: "离线" }));
      if (item.sub && item.sub.hidden) tags.push(el("span", { class: "status muted", title: "你不是这台服务器的 OP", text: "非 OP" }));
      list.append(el("button", { type: "button", class: "plugins-list-item" + (item.child ? " child" : "") + (item.key === selected ? " active" : ""),
        onclick: () => { selected = item.key; rerender(); } },
        el("span", { class: "plugins-list-name", text: item.label }), ...tags,
        missing ? el("span", { class: "status no", title: `缺少网页必选插件：${item.server.missingRequired.join("、")}`, text: "缺必选" }) : null,
        shown != null ? el("span", { class: "muted small plugins-list-count", text: String(shown) }) : null));
    }
  }
  const current = all.find((item) => item.key === selected);
  const detail = el("div", { class: "plugins-detail" });
  if (current.server) detail.append(serverSection(current.server, data, reload, current));
  else detail.append(missingSection(current));
  box.append(el("div", { class: "plugins-layout" }, list, detail));
  return box;
}

function missingSection(item) {
  const box = el("div");
  if (!item.sub) {
    return box.append(el("h3", { text: item.label }), el("p", { class: "muted", text: "代理离线，无法列出它的插件。" })), box;
  }
  if (item.sub.hidden) {
    return box.append(el("h3", { text: `子服 ${item.label}` + (item.label !== item.name ? `（${item.name}）` : "") }),
      el("p", { class: "muted", text: "你不是这台服务器的 OP，看不到它的插件。插件检测只列出你是 OP 的服务器（owner 提权后可以看到全部）。" })), box;
  }
  const state = item.state;
  box.append(el("h3", { text: `子服 ${item.label}` + (item.label !== item.name ? `（${item.name}）` : "") },
    state.text ? el("span", { class: "status " + (state.warn ? "warn" : state.down ? "no" : "muted"), text: ` ${state.text}` }) : null),
  el("p", { class: "plugin-sub-missing", text: state.reason + "（列出插件需要它的 MatrixChatBridge 连着后台）" }),
  state.details ? el("p", { class: "muted small", text: state.details.replace("\n", " · ") }) : null);
  return box;
}

function serverSection(server, data, reload, item) {
  const box = el("div");
  const title = `${server.name} · ${server.minecraft || "?"} · ${server.platform || "?"} · 桥接插件 ${server.plugin || "?"}`;
  box.append(el("h3", { text: title }), el("p", { class: "muted small", text: KIND[server.kind] || "" }));
  if (item && item.state && item.state.text) {
    box.append(el("p", { class: "status warn", title: item.state.details, text: `${item.state.text}：${item.state.reason}` }));
  }
  if (server.error) box.append(el("p", { class: "muted small", text: server.error + "（下面只列出与网页相关的插件）" }));
  if (server.missingRequired && server.missingRequired.length) {
    box.append(el("p", { class: "error", text: `缺少或未启用网页必选插件：${server.missingRequired.join("、")}` }));
  }
  // 窄组件（CSS 容器查询）：版本并到插件名下面，“网页”分类并到状态下面，表格只剩三列
  const table = el("table", { class: "plugin-table" }, el("tr", {},
    el("th", { text: "插件" }), el("th", { class: "plugin-wide", text: "版本" }), el("th", { text: "状态" }), el("th", { class: "plugin-wide", text: "网页" }), el("th", { text: "最新版本" })));
  const rows = server.plugins.filter((p) => filter === "all" || p.category === filter);
  for (const plugin of rows) {
    const category = () => el("span", { class: "badge cat-" + plugin.category, title: plugin.use || "", text: data.categories[plugin.category] });
    const sub = category(); sub.classList.add("plugin-sub");
    table.append(el("tr", { class: plugin.enabled ? "" : "disabled" },
      el("td", { title: plugin.description || "" }, plugin.website
        ? el("a", { href: plugin.website, target: "_blank", rel: "noopener noreferrer", text: plugin.name })
        : el("span", { text: plugin.name }),
      el("span", { class: "plugin-sub muted small nowrap", text: plugin.version || "—" })),
      el("td", { class: "nowrap plugin-wide", text: plugin.version || "—" }),
      el("td", {}, el("span", { class: "status " + (plugin.enabled ? "yes" : "no"), text: plugin.enabled ? "已启用" : "未启用" }), sub),
      el("td", { class: "plugin-wide" }, category()),
      el("td", {}, latestCell(plugin, server, reload, data.checkLatest && !server.error))));
  }
  box.append(rows.length ? table : el("p", { class: "muted", text: "没有符合筛选的插件。" }));
  const missing = server.missingOptional || [];
  if (missing.length && (filter === "all" || filter === "optional")) {
    box.append(el("h4", { text: "可选插件分析" }),
      el("p", { class: "muted small", text: KIND[server.kind] ? `按${server.kind === "proxy" ? "代理" : server.kind === "server" ? "独立服务器" : "子服"}判断：这台服务器没有装下面的可选插件，对应的网页功能会受影响。` : "" }),
      el("table", { class: "plugin-table plugin-analysis" }, el("tr", {}, el("th", { text: "缺少" }), el("th", { text: "影响" }), el("th", { text: "说明" })),
        ...missing.map((m) => el("tr", {},
          el("td", { text: m.plugins.join(" / ") }), el("td", { text: m.feature }),
          // 只说这台服务器自己（2.8.0）：网页组件不再硬依赖插件，其它服务器装没装由各自的分析说明
          el("td", {}, el("span", { class: "status muted", text: "这台服务器上的这项功能不可用" }))))));
  }
  return box;
}
export const RENDERERS = { plugins: renderPlugins };
