// 排行榜组件：只显示自己关注的排行榜（“设置排行榜查看”里从各服务器 ajLeaderboards 的排行榜中关注、排序；
// 随账号同步，游客保存在浏览器里），每个显示前几名和我的名次、数值。
"use strict";
import { LOCAL_KEY, api, el, openDialog, promptDialog, serverPicker } from "../core.js";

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

const GUEST_FOLLOW = LOCAL_KEY + "-leaderboards";

function loadFollow(data) {
  if (data.signedIn) return [...(data.follow || [])];
  try { return JSON.parse(localStorage.getItem(GUEST_FOLLOW) || "[]").slice(0, 50); } catch { return []; }
}

async function saveFollow(data, follow) {
  if (data.signedIn) return (await api("PUT", "/api/leaderboards/follow", { follow })).follow;
  localStorage.setItem(GUEST_FOLLOW, JSON.stringify(follow));
  return follow;
}

// 设置排行榜查看：每台服务器的全部排行榜（名称 + 统计的变量），关注 / 取消，调整顺序。
function followDialog(data, follow, done) {
  const view = openDialog("设置排行榜查看", { wide: true });
  let chosen = follow.map((f) => ({ ...f }));
  let server = data.servers[0].id;
  const serverName = (id) => (data.servers.find((s) => s.id === id) || { name: id }).name;
  const labels = new Map();     // "server\nboard" → label
  const available = el("div", { class: "lb-follow-list" });
  const followed = el("ol", { class: "lb-follow-order" });
  const key = (f) => `${f.server}\n${f.board}`;
  const isFollowed = (srv, board) => chosen.some((f) => f.server === srv && f.board === board);
  const drawFollowed = () => {
    followed.replaceChildren(...chosen.map((f, index) => el("li", {},
      el("span", { class: "lb-follow-name" }, el("strong", { text: labels.get(key(f)) || f.board }),
        el("span", { class: "muted small", text: ` · ${serverName(f.server)}` })),
      el("span", { class: "row gap" },
        el("button", { type: "button", class: "ghost small", text: "↑", "aria-label": "上移", disabled: index === 0 ? "" : null,
          onclick: () => { [chosen[index - 1], chosen[index]] = [chosen[index], chosen[index - 1]]; drawFollowed(); } }),
        el("button", { type: "button", class: "ghost small", text: "↓", "aria-label": "下移", disabled: index === chosen.length - 1 ? "" : null,
          onclick: () => { [chosen[index + 1], chosen[index]] = [chosen[index], chosen[index + 1]]; drawFollowed(); } }),
        el("button", { type: "button", class: "ghost small", text: "取消关注",
          onclick: () => { chosen.splice(index, 1); drawFollowed(); drawAvailable(); } })))));
    if (!chosen.length) followed.append(el("li", { class: "muted small", text: "还没有关注排行榜。" }));
  };
  let boards = [];
  const drawAvailable = () => {
    available.replaceChildren(...boards.map((b) => {
      const on = isFollowed(server, b.board);
      return el("div", { class: "lb-follow-row" },
        el("span", {}, el("strong", { text: b.label }), el("code", { class: "small", text: `%${b.board}%`, title: "统计的变量" })),
        el("button", { type: "button", class: on ? "small" : "ghost small", text: on ? "已关注" : "关注", onclick: () => {
          if (on) chosen = chosen.filter((f) => !(f.server === server && f.board === b.board));
          else if (chosen.length < 50) chosen.push({ server, board: b.board });
          drawAvailable(); drawFollowed();
        } }));
    }));
    if (!boards.length) available.append(el("p", { class: "muted small", text: "这台服务器还没有排行榜（用 /ajlb add <变量> 添加）。" }));
  };
  const load = async () => {
    available.replaceChildren(el("p", { class: "muted small", text: "读取排行榜…" }));
    try {
      const result = await api("GET", "/api/leaderboards?" + new URLSearchParams({ server, type: "alltime" }));
      boards = result.boards;
      for (const b of boards) labels.set(`${server}\n${b.board}`, b.label);
      drawAvailable(); drawFollowed();
    } catch (error) { available.replaceChildren(el("p", { class: "error", text: error.message })); }
  };
  const message = el("p", { class: "muted small", role: "status" });
  view.body.append(
    el("div", { class: "lb-follow" },
      el("section", {}, el("h3", { text: "全部排行榜" }), serverPicker(data.servers, (value) => { server = value; load(); }, server), available),
      el("section", {}, el("h3", { text: "我关注的（按这个顺序显示）" }), followed)),
    message);
  view.foot.append(el("button", { type: "button", text: "保存", onclick: async () => {
    try { done(await saveFollow(data, chosen)); view.close(); } catch (error) { message.textContent = error.message; }
  } }));
  drawFollowed();
  load();
}

export function renderLeaderboard(data) {
  let follow = loadFollow(data);
  let type = "alltime";
  const result = el("div", { class: "lb-boards" });
  const status = el("p", { class: "muted small", role: "status" });
  let pages = new Map();     // server → the last answer

  // 排行榜的名称：OP 在这里改的 > 配置文件 leaderboards.names > 常见变量的中文名 > ajLeaderboards 里的原名
  async function rename(board) {
    const label = await promptDialog("排行榜名称", `“${board.board}”在网页上显示的名称（留空恢复自动名称）：`, { value: board.label === board.board ? "" : board.label, ok: "保存" });
    if (label === null) return;
    try {
      const answer = await api("PUT", "/api/leaderboards/names", { board: board.board, label, server: board.server });
      board.label = answer.label;
      draw();
    } catch (error) { status.textContent = error.message; }
  }

  function draw() {
    if (!follow.length) {
      result.replaceChildren(el("div", { class: "lb-empty" },
        el("p", { class: "muted", text: "还没有关注排行榜。点“设置排行榜查看”，从各服务器的排行榜里选择要看的。" }),
        el("button", { type: "button", text: "设置排行榜查看", onclick: openSettings })));
      return;
    }
    const cards = [];
    for (const f of follow) {
      const page = pages.get(f.server);
      if (!page) continue;
      const board = page.boards.find((b) => b.board === f.board);
      if (!board) { cards.push(el("p", { class: "muted small", text: `${f.board}（${f.server}）已经不存在或被隐藏。` })); continue; }
      board.server = f.server;
      data.canRename = (data.renameServers || []).includes(f.server);   // OPs of that server
      const card = boardCard(board, data, data.name, rename);
      if (data.servers.length > 1) card.querySelector(".lb-title").append(el("span", { class: "muted small", text: page.server.name }));
      cards.push(card);
    }
    result.replaceChildren(...cards);
  }

  async function load(refresh = false) {
    if (!follow.length) { draw(); status.textContent = ""; return; }
    status.textContent = "读取排行榜…";
    const servers = [...new Set(follow.map((f) => f.server))];
    const errors = [];
    await Promise.all(servers.map(async (server) => {
      try {
        const query = new URLSearchParams({ server, type });
        if (refresh) query.set("refresh", "1");
        pages.set(server, await api("GET", "/api/leaderboards?" + query));
      } catch (error) { errors.push(`${server}：${error.message}`); }
    }));
    const updated = Math.max(0, ...[...pages.values()].map((p) => p.updated));
    status.textContent = errors.join("；") || `${follow.length} 个排行榜 · 更新于 ${new Date(updated).toLocaleTimeString()}`;
    draw();
  }

  function openSettings() {
    followDialog(data, follow, (saved) => { follow = saved; pages = new Map(); load(); });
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
  load();
  return el("div", { class: "leaderboard" },
    el("div", { class: "row gap wrap" }, tabs,
      el("button", { type: "button", class: "ghost small", text: "设置排行榜查看", onclick: openSettings }),
      el("button", { type: "button", class: "ghost small", text: "刷新", onclick: () => load(true) })),
    status, result,
    !data.signedIn ? el("p", { class: "muted small", text: "登录后可以看到自己的名次；关注的排行榜保存在这个浏览器里。" }) : null);
}
