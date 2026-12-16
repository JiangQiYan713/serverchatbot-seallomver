// 插件检测（OP / owner）：每台服务器的全部插件、版本、是否启用、与网页的关系（必选 / 可选 / 无关）、
// 最新版本（后台按 plugin.yml 的网址或名称查询 SpigotMC / Modrinth / Hangar / GitHub）。
"use strict";
import { api, el, errorDialog } from "../core.js";
import { subServerState } from "./basic.js";

const STATUS = {
  latest: ["最新", "yes"], outdated: ["有更新", "warn"], newer: ["比发布版新", "muted"], different: ["版本不同", "muted"],
};
let filter = "all";

function latestCell(plugin) {
  if (plugin.checking) return el("span", { class: "muted small", text: "查询中…" });
  const latest = plugin.latest;
  if (!latest) return el("span", { class: "muted small", text: "—" });
  if (latest.error) return el("span", { class: "muted small", title: latest.error, text: "未找到" });
  const [text, cls] = STATUS[latest.status] || ["", "muted"];
  const version = latest.url
    ? el("a", { href: latest.url, target: "_blank", rel: "noopener noreferrer", text: latest.version, title: `来源：${latest.source}` })
    : el("span", { text: latest.version });
  return el("span", { class: "latest" }, version, latest.prerelease ? el("span", { class: "muted small", text: "（预发布）" }) : null,
    el("span", { class: "status " + cls, text }));
}

export function renderPlugins(data, { reload }) {
  const box = el("div", { class: "plugins" });
  const counts = { all: 0, required: 0, optional: 0, unrelated: 0 };
  for (const server of data.servers) for (const p of server.plugins) { counts.all++; counts[p.category]++; }
  const chips = el("div", { class: "chips" }, ...[["all", "全部"], ...Object.entries(data.categories)].map(([key, name]) =>
    el("button", { type: "button", class: "chip" + (filter === key ? " active" : ""), text: `${name}（${counts[key] || 0}）`,
      onclick: () => { filter = key; box.replaceWith(renderPlugins(data, { reload })); } })));
  const tools = el("div", { class: "row gap" }, chips);
  if (data.checkLatest) {
    tools.append(el("button", { type: "button", class: "ghost small", text: "重新检查最新版本", onclick: async (event) => {
      event.target.disabled = true;
      await api("POST", "/api/plugins/check").catch(errorDialog);
      setTimeout(reload, 3000);
    } }));
  }
  box.append(tools);
  if (!data.servers.length) box.append(el("p", { class: "muted", text: "没有已连接的服务器。" }));
  // 群组服（2.6.0）：代理自己的插件，再是每个子服；没装 MatrixChatBridge 的子服无法列出插件
  const byId = new Map(data.servers.map((s) => [s.id, s]));
  for (const net of data.networks || []) {
    const group = el("div", { class: "plugin-network" }, el("h3", {}, net.name, " ", el("span", { class: "badge", text: "代理" }),
      net.online ? null : el("span", { class: "muted small", text: " · 代理离线" })));
    const proxy = byId.get(net.id);
    if (proxy) { group.append(serverSection(proxy, data, "代理")); byId.delete(net.id); }
    for (const sub of net.servers) {
      const own = sub.id && byId.get(sub.id);
      const state = subServerState(sub);
      if (own) {
        const section = serverSection(own, data, "子服");
        if (state.text) section.firstChild.after(el("p", { class: "status warn", title: state.details, text: `${state.text}：${state.reason}` }));
        group.append(section); byId.delete(sub.id); continue;
      }
      group.append(el("h4", { text: `子服 ${sub.displayName}` + (sub.displayName !== sub.name ? `（${sub.name}）` : "") },
        state.text ? el("span", { class: "status " + (state.warn ? "warn" : state.down ? "no" : "muted"), text: ` ${state.text}` }) : null),
        el("p", { class: "plugin-sub-missing", text: state.reason + "（列出插件需要它的 MatrixChatBridge 连着后台）" }),
        state.details ? el("p", { class: "muted small", text: state.details.replace("\n", " · ") }) : null);
    }
    box.append(group);
  }
  for (const server of byId.values()) box.append(serverSection(server, data));
  if (data.checking) {
    box.append(el("p", { class: "muted small", text: `正在查询 ${data.checking} 个插件的最新版本，稍后自动刷新…` }));
    setTimeout(() => { if (box.isConnected) reload(); }, 5000);
  }
  return box;
}

function serverSection(server, data, kind = "") {
  const box = el("div");
  {
    const title = `${server.name} · ${server.minecraft || "?"} · ${server.platform || "?"} · 桥接插件 ${server.plugin || "?"}`;
    box.append(el(kind ? "h4" : "h3", { text: kind ? `${kind}：${title}` : title }));
    if (server.error) box.append(el("p", { class: "muted small", text: server.error + "（下面只列出与网页相关的插件）" }));
    if (server.missingRequired && server.missingRequired.length) {
      box.append(el("p", { class: "error", text: `缺少或未启用网页必选插件：${server.missingRequired.join("、")}` }));
    }
    const table = el("table", { class: "plugin-table" }, el("tr", {},
      el("th", { text: "插件" }), el("th", { text: "版本" }), el("th", { text: "状态" }), el("th", { text: "网页" }), el("th", { text: "最新版本" })));
    for (const plugin of server.plugins.filter((p) => filter === "all" || p.category === filter)) {
      table.append(el("tr", { class: plugin.enabled ? "" : "disabled" },
        el("td", { title: plugin.description || "" }, plugin.website
          ? el("a", { href: plugin.website, target: "_blank", rel: "noopener noreferrer", text: plugin.name })
          : el("span", { text: plugin.name })),
        el("td", { class: "nowrap", text: plugin.version || "—" }),
        el("td", {}, el("span", { class: "status " + (plugin.enabled ? "yes" : "no"), text: plugin.enabled ? "已启用" : "未启用" })),
        el("td", {}, el("span", { class: "badge cat-" + plugin.category, title: plugin.use || "", text: data.categories[plugin.category] })),
        el("td", {}, latestCell(plugin))));
    }
    box.append(table);
  }
  return box;
}
