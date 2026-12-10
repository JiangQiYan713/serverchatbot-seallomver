// 排行榜组件：服务器上 ajLeaderboards 已经创建的排行榜，每个显示前几名和我的名次、数值。
"use strict";
import { api, el, serverPicker } from "../core.js";

const MEDALS = ["", "gold", "silver", "bronze"];

function rankRow(row, mine) {
  return el("li", { class: "lb-row" + (mine ? " mine" : "") + (MEDALS[row.position] ? ` ${MEDALS[row.position]}` : "") },
    el("span", { class: "lb-pos", text: String(row.position) }),
    el("span", { class: "lb-name", text: row.name, title: row.name }),
    el("span", { class: "lb-value", text: row.value, title: row.time || "" }));
}

function boardCard(board, data, me, onRename) {
  const mineName = (me || "").toLowerCase();
  const list = el("ol", { class: "lb-list" }, ...board.top.map((row) => rankRow(row, mineName && row.name.toLowerCase() === mineName)));
  let footer = null;
  if (board.error) footer = el("p", { class: "error small", text: board.error });
  else if (data.signedIn) {
    footer = board.me
      ? el("div", { class: "lb-me" }, el("span", { class: "muted", text: "我的名次" }),
        el("strong", { text: `第 ${board.me.position} 名` }), el("span", { class: "lb-value", text: board.me.value }))
      : el("div", { class: "lb-me muted", text: "我还没有上榜" });
  }
  const rename = data.canRename ? el("button", { type: "button", class: "ghost small lb-rename", text: "改名",
    title: "修改这个排行榜在网页上显示的名称（留空恢复自动名称）", onclick: () => onRename(board) }) : null;
  return el("section", { class: "lb-card" },
    el("div", { class: "lb-head" },
      el("h3", { class: "lb-title", title: board.board },
        el("span", { text: board.label }), board.label !== board.board ? el("span", { class: "muted small", text: board.board }) : null),
      rename),
    board.top.length ? list : el("p", { class: "muted small", text: "还没有数据。" }), footer);
}

export function renderLeaderboard(data) {
  let server = data.servers[0].id;
  let type = "alltime";
  const result = el("div", { class: "lb-boards" });
  const status = el("p", { class: "muted small", role: "status" });
  const search = el("input", { type: "search", placeholder: "筛选排行榜", class: "lb-search" });
  let last = null;

  function draw() {
    if (!last) return;
    const needle = search.value.trim().toLowerCase();
    const boards = last.boards.filter((b) => !needle || b.label.toLowerCase().includes(needle) || b.board.toLowerCase().includes(needle));
    data.canRename = (data.renameServers || []).includes(server);   // OPs of this server
    result.replaceChildren(...boards.map((board) => boardCard(board, data, data.name, rename)));
    if (!last.boards.length) result.append(el("p", { class: "muted", text: "这台服务器还没有排行榜（用 /ajlb add <变量> 添加）。" }));
    else if (!boards.length) result.append(el("p", { class: "muted", text: "没有符合条件的排行榜。" }));
  }

  // 排行榜的名称：OP 在这里改的 > 配置文件 leaderboards.names > 常见变量的中文名 > ajLeaderboards 里的原名
  async function rename(board) {
    const label = prompt(`“${board.board}”在网页上显示的名称（留空恢复自动名称）：`, board.label === board.board ? "" : board.label);
    if (label === null) return;
    try {
      const result = await api("PUT", "/api/leaderboards/names", { board: board.board, label, server });
      for (const b of last.boards) if (b.board === board.board) b.label = result.label;
      draw();
    } catch (error) { status.textContent = error.message; }
  }

  async function load(refresh = false) {
    status.textContent = "读取排行榜…";
    try {
      const query = new URLSearchParams({ server, type });
      if (refresh) query.set("refresh", "1");
      last = await api("GET", "/api/leaderboards?" + query);
      status.textContent = `${last.server.name} · ${last.boards.length} 个排行榜 · 更新于 ${new Date(last.updated).toLocaleTimeString()}`;
      draw();
    } catch (error) {
      last = null;
      result.replaceChildren();
      status.textContent = error.message;
    }
  }

  const tabs = el("div", { class: "tabs lb-types", role: "group", "aria-label": "周期" });
  for (const [value, label] of Object.entries(data.types)) {
    tabs.append(el("button", {
      type: "button", class: "tab" + (value === type ? " active" : ""), text: label,
      onclick: (event) => {
        type = value;
        for (const b of tabs.children) b.classList.toggle("active", b === event.target);
        load();
      },
    }));
  }
  const picker = serverPicker(data.servers, (value) => { server = value; load(); }, server);
  search.addEventListener("input", draw);
  load();
  return el("div", { class: "leaderboard" },
    el("div", { class: "row gap wrap" }, picker, tabs, search,
      el("button", { type: "button", class: "ghost small", text: "刷新", onclick: () => load(true) })),
    status, result,
    !data.signedIn ? el("p", { class: "muted small", text: "登录后可以看到自己的名次。" }) : null);
}
