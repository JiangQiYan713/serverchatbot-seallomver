// 地图：把 dynmap 网页嵌在组件里（经本网页转发；页面在沙箱里运行，碰不到本站的登录信息）。
"use strict";
import { el, serverPicker } from "../core.js";

export function renderMap(data) {
  const box = el("div", { class: "map-widget" });
  const servers = data.servers.map((s) => ({ id: s.id, name: s.name }));
  const frame = el("div", { class: "map-frame" });
  const notes = el("div", { class: "muted small" });
  function show(id) {
    const server = data.servers.find((s) => s.id === id) || data.servers[0];
    notes.replaceChildren();
    if (!server) { frame.replaceChildren(el("p", { class: "muted", text: "没有安装 dynmap 的服务器。" })); return; }
    if (server.problem) frame.replaceChildren(el("p", { class: "error", text: server.problem }));
    else if (server.embed) {
      frame.replaceChildren(el("iframe", {
        src: server.embed, title: `${server.name} 的 dynmap 地图`, loading: "lazy",
        sandbox: "allow-scripts allow-popups allow-popups-to-escape-sandbox", referrerpolicy: "no-referrer",
      }));
    } else if (data.link) {
      frame.replaceChildren(el("a", { href: data.link, target: "_blank", rel: "noopener noreferrer", text: "打开 dynmap 地图 ↗" }));
    }
    if (server.addons.length) {
      notes.append(`联动插件：${server.addons.map((a) => `${a.name} ${a.version}${a.enabled ? "" : "（未启用）"}`).join("、")}`);
    } else {
      notes.append("没有检测到 dynmap 联动插件（如 Dynmap-Residence）。");
    }
  }
  const picker = serverPicker(servers, show, servers.length ? servers[0].id : "");
  if (picker) box.append(el("div", { class: "row" }, el("span", { class: "muted", text: "服务器" }), picker));
  box.append(frame, notes);
  show(servers.length ? servers[0].id : "");
  return box;
}
