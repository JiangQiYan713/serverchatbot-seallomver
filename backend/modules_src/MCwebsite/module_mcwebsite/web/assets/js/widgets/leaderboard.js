// 排行榜组件（2.8.0）：顶栏是“网页排行”和各服务器的标签（记住上次选的）；下面只显示这个标签里
// 我关注的排行榜，每个显示前几名、我的名次，点“详细”翻看完整榜单（每页 10 名）。
// 排行榜来源：网页排行（其它模块提供，例如 jcoin 的代币排行）、各服务器 ajLeaderboards 的排行榜、
// Parkour 的跑酷赛道成绩（不需要 ajLeaderboards）。关注的排行榜随账号同步，游客保存在浏览器里。
// 缺插件之类的运维提示只给那台服务器的 OP 看。
"use strict";
import { LOCAL_KEY, api, el, openDialog, promptDialog, serverTabs } from "../core.js";

const MEDALS = ["", "gold", "silver", "bronze"];
const SOURCE_TAG = { parkour: "跑酷", web: "" };

function rankRow(row, mine) {
  return el("li", { class: "lb-row" + (mine ? " mine" : "") + (row.excluded ? " excluded" : "") + (MEDALS[row.position] ? ` ${MEDALS[row.position]}` : "") },
    el("span", { class: "lb-pos", text: row.position ? String(row.position) : "—" }),
    el("span", { class: "lb-name", text: row.name, title: row.name }),
    el("span", { class: "lb-value" + (row.excluded ? " muted" : ""), text: row.value,
      title: row.excluded ? "管理员不参与排名" : row.deaths !== undefined ? `死亡 ${row.deaths} 次` : row.time || "" }));
}

// 完整榜单：每页 10 名，可以一直翻到最后一名
function detailDialog(title, query) {
  const view = openDialog(title);
  const list = el("ol", { class: "lb-list lb-detail" });
  const pageLabel = el("span", { class: "muted small" });
  const prev = el("button", { type: "button", class: "ghost small", text: "上一页" });
  const next = el("button", { type: "button", class: "ghost small", text: "下一页" });
  const status = el("p", { class: "muted small", role: "status" });
  let page = 0;
  const me = (query.me || "").toLowerCase();
  async function load() {
    prev.disabled = next.disabled = true;
    status.textContent = "读取…";
    try {
      const result = await api("GET", "/api/leaderboards/page?" + new URLSearchParams({ ...query.params, page: String(page) }));
      list.replaceChildren(...result.rows.map((row) => rankRow(row, me && row.name.toLowerCase() === me)));
      if (!result.rows.length) list.append(el("li", { class: "muted small", text: page ? "已经是最后一页了。" : "还没有数据。" }));
      status.textContent = "";
      pageLabel.textContent = `第 ${page + 1} 页` + (result.total !== undefined ? ` · 共 ${result.total} 人` : "");
      prev.disabled = page === 0;
      next.disabled = !result.hasMore;
    } catch (error) { status.textContent = error.message; prev.disabled = page === 0; }
  }
  prev.onclick = () => { page = Math.max(0, page - 1); load(); };
  next.onclick = () => { page += 1; load(); };
  view.body.append(list, status);
  view.foot.append(el("div", { class: "row gap lb-pager" }, prev, pageLabel, next));
  load();
}

function boardCard(board, ctx) {
  const mineName = (ctx.me || "").toLowerCase();
  const list = el("ol", { class: "lb-list" }, ...board.top.map((row) => rankRow(row, mineName && row.name.toLowerCase() === mineName)));
  let footer = null;
  if (board.error) footer = el("p", { class: ctx.ops ? "error small" : "muted small", text: ctx.ops ? board.error : "暂时读不到这个排行榜。" });
  else if (ctx.signedIn) {
    footer = board.me
      ? el("div", { class: "lb-me" }, el("span", { class: "muted", text: "我的名次" }),
        board.me.excluded ? el("span", { class: "muted", text: "不参与（管理员）" }) : el("strong", { text: `第 ${board.me.position} 名` }),
        board.me.excluded ? null : el("span", { class: "lb-value", text: board.me.value }))
      : el("div", { class: "lb-me muted", text: "我还没有上榜" });
  }
  const tag = SOURCE_TAG[ctx.source];
  const buttons = el("span", { class: "row gap lb-card-tools" },
    ctx.onRename ? el("button", { type: "button", class: "ghost small lb-rename", text: "改名",
      title: "修改这个排行榜在网页上显示的名称（留空恢复自动名称）", onclick: () => ctx.onRename(board) }) : null,
    el("button", { type: "button", class: "ghost small", text: "详细", title: "查看完整排行（每页 10 名）",
      onclick: () => detailDialog(board.label, { me: ctx.me, params: ctx.pageParams(board) }) }));
  return el("section", { class: "lb-card" },
    el("div", { class: "lb-head" },
      el("h3", { class: "lb-title", title: board.description || board.board },
        el("span", {}, tag ? el("span", { class: "badge", text: tag }) : null, " ", board.label),
        board.label !== board.board && ctx.source !== "web" ? el("span", { class: "muted small", text: board.board }) : null,
        ctx.note ? el("span", { class: "muted small", text: ctx.note }) : null),
      buttons),
    board.top.length ? list : el("p", { class: "muted small", text: "还没有数据。" }), footer);
}

const GUEST_FOLLOW = LOCAL_KEY + "-leaderboards";
const followKey = (f) => `${f.source || "ajlb"}\n${f.source === "web" ? "" : f.server}\n${f.board}`;
const groupOf = (f) => (f.source === "web" ? "web" : f.server);

function loadFollow(data) {
  let raw = data.follow || [];
  if (!data.signedIn) { try { raw = JSON.parse(localStorage.getItem(GUEST_FOLLOW) || "[]").slice(0, 50); } catch { raw = []; } }
  return raw.map((f) => ({ source: f.source || "ajlb", server: f.source === "web" ? "" : f.server || "", board: f.board }));
}

async function saveFollow(data, follow) {
  if (data.signedIn) return (await api("PUT", "/api/leaderboards/follow", { follow })).follow;
  localStorage.setItem(GUEST_FOLLOW, JSON.stringify(follow));
  return follow;
}

// 设置排行榜查看：左边是全部排行榜（一级：网页排行 / 每台服务器；二级：排行榜），右边是我关注的，
// 按服务器分组，组内调整顺序（顶栏选哪台服务器就显示哪一组）。
function followDialog(data, follow, done) {
  const view = openDialog("设置排行榜查看", { wide: true });
  let chosen = follow.map((f) => ({ ...f }));
  const labels = new Map();     // followKey → label
  for (const b of data.web) labels.set(followKey({ source: "web", board: b.board }), b.label);
  const groups = [{ id: "web", name: "网页排行" }, ...data.servers.map((s) => ({ id: s.id, name: `${s.name}排行`, server: s }))];
  const tree = el("div", { class: "lb-tree" });
  const followed = el("div", { class: "lb-follow-groups" });
  const isFollowed = (f) => chosen.some((c) => followKey(c) === followKey(f));
  const toggle = (f) => {
    if (isFollowed(f)) chosen = chosen.filter((c) => followKey(c) !== followKey(f));
    else if (chosen.length < 50) chosen.push(f);
    drawTree(); drawFollowed();
  };
  const loaded = new Map();     // group id → [{source, server, board, label, code}] | {error}
  const leaf = (f, label, code) => el("div", { class: "lb-follow-row" },
    el("span", {}, el("strong", { text: label }), code ? el("code", { class: "small", text: code, title: "统计的变量" }) : null),
    el("button", { type: "button", class: isFollowed(f) ? "small" : "ghost small", text: isFollowed(f) ? "已关注" : "关注", onclick: () => toggle(f) }));
  const hint = (text) => el("div", { class: "lb-follow-row lb-hint" }, el("span", { class: "error small ops-warning", text }));
  function drawTree() {
    tree.replaceChildren();
    for (const group of groups) {
      const items = el("div", { class: "lb-follow-list" });
      if (group.id === "web") {
        if (!data.web.length) items.append(el("p", { class: "muted small", text: "没有网页排行（需要 jcoin 等提供排行的模块）。" }));
        for (const b of data.web) items.append(leaf({ source: "web", server: "", board: b.board }, b.label, ""));
      } else {
        const s = group.server;
        const state = loaded.get(group.id);
        if (!state) items.append(el("p", { class: "muted small", text: "读取排行榜…" }));
        else {
          for (const b of state.boards || []) items.append(leaf(b, (b.source === "parkour" ? "跑酷 · " : "") + b.label, b.source === "ajlb" ? `%${b.board}%` : ""));
          for (const error of state.errors || []) if (s.ops) items.append(hint(error));
          if (!(state.boards || []).length && !(s.ops && (state.errors || []).length)) {
            items.append(el("p", { class: "muted small", text: "这台服务器还没有排行榜" + (s.ajlb && s.ops ? "（用 /ajlb add <变量> 添加）" : "") + "。" }));
          }
        }
        // 运维提示（只有这台服务器的 OP 看得到）
        if (s.ops && !s.ajlb) items.append(hint("未安装 ajLeaderboards（变量排行不可用）"));
        if (s.ops && !s.parkour) items.append(hint("未安装 Parkour（跑酷排行不可用）"));
      }
      // 玩家看不到没有任何排行的服务器
      if (group.server && !group.server.ops && !group.server.ajlb && !group.server.parkour) continue;
      tree.append(el("details", { class: "lb-tree-group", open: "" }, el("summary", { text: group.name }), items));
    }
  }
  function drawFollowed() {
    followed.replaceChildren();
    for (const group of groups) {
      const mine = chosen.filter((f) => groupOf(f) === group.id);
      if (!mine.length) continue;
      const list = el("ol", { class: "lb-follow-order" }, ...mine.map((f, index) => el("li", {},
        el("span", { class: "lb-follow-name" }, el("strong", { text: labels.get(followKey(f)) || f.board }),
          f.source === "parkour" ? el("span", { class: "muted small", text: " · 跑酷" }) : null),
        el("span", { class: "row gap" },
          el("button", { type: "button", class: "ghost small", text: "↑", "aria-label": "上移", disabled: index === 0 ? "" : null, onclick: () => move(f, mine[index - 1]) }),
          el("button", { type: "button", class: "ghost small", text: "↓", "aria-label": "下移", disabled: index === mine.length - 1 ? "" : null, onclick: () => move(f, mine[index + 1]) }),
          el("button", { type: "button", class: "ghost small", text: "取消关注", onclick: () => toggle(f) })))));
      followed.append(el("h4", { text: group.id === "web" ? "网页排行" : group.server.name }), list);
    }
    if (!chosen.length) followed.append(el("p", { class: "muted small", text: "还没有关注排行榜。" }));
  }
  function move(a, b) {
    const i = chosen.indexOf(a), j = chosen.indexOf(b);
    [chosen[i], chosen[j]] = [chosen[j], chosen[i]];
    drawFollowed();
  }
  async function loadServer(s) {
    const state = { boards: [], errors: [] };
    const jobs = [];
    if (s.ajlb) jobs.push(api("GET", "/api/leaderboards?" + new URLSearchParams({ server: s.id, type: "alltime" })).then((r) => {
      for (const b of r.boards) { state.boards.push({ source: "ajlb", server: s.id, board: b.board, label: b.label }); }
    }).catch((e) => state.errors.push(`ajLeaderboards：${e.message}`)));
    if (s.parkour) jobs.push(api("GET", "/api/leaderboards/parkour?" + new URLSearchParams({ server: s.id })).then((r) => {
      for (const b of r.boards) { state.boards.push({ source: "parkour", server: s.id, board: b.board, label: b.label }); }
    }).catch((e) => state.errors.push(`Parkour：${e.message}`)));
    await Promise.all(jobs);
    for (const b of state.boards) labels.set(followKey(b), b.label);
    loaded.set(s.id, state);
    drawTree(); drawFollowed();
  }
  const message = el("p", { class: "muted small", role: "status" });
  view.body.append(
    el("div", { class: "lb-follow" },
      el("section", {}, el("h3", { text: "全部排行榜" }), tree),
      el("section", {}, el("h3", { text: "我关注的（按服务器分组，组内按这个顺序显示）" }), followed)),
    message);
  view.foot.append(el("button", { type: "button", text: "保存", onclick: async () => {
    // 按分组排好再保存：顶栏的每个标签里按组内顺序显示
    const order = groups.map((g) => g.id);
    const sorted = [...chosen].sort((a, b) => order.indexOf(groupOf(a)) - order.indexOf(groupOf(b)));
    try { done(await saveFollow(data, sorted)); view.close(); } catch (error) { message.textContent = error.message; }
  } }));
  drawTree(); drawFollowed();
  for (const s of data.servers) if (s.ajlb || s.parkour) loadServer(s);
}

export function renderLeaderboard(data) {
  let follow = loadFollow(data);
  let type = "alltime";
  let tab = null;               // {id: "web"} or a server
  const result = el("div", { class: "lb-boards" });
  const status = el("p", { class: "muted small", role: "status" });
  const pages = new Map();      // "source\nserver\ntype" → the last answer

  async function rename(board) {
    const label = await promptDialog("排行榜名称", `“${board.board}”在网页上显示的名称（留空恢复自动名称）：`, { value: board.label === board.board ? "" : board.label, ok: "保存" });
    if (label === null) return;
    try {
      const answer = await api("PUT", "/api/leaderboards/names", { board: board.board, label, server: tab.id });
      board.label = answer.label;
      draw();
    } catch (error) { status.textContent = error.message; }
  }

  const mineHere = () => follow.filter((f) => groupOf(f) === (tab ? tab.id : ""));
  const pageKey = (source, server) => `${source}\n${server}\n${source === "ajlb" ? type : "alltime"}`;

  function draw() {
    if (!tab) return;
    const mine = mineHere();
    const server = tab.id === "web" ? null : tab;
    const hints = [];
    if (server && server.ops && !server.ajlb) hints.push("这台服务器没有安装 ajLeaderboards：变量排行不可用。");
    if (!mine.length) {
      result.replaceChildren(el("div", { class: "lb-empty" },
        ...hints.map((text) => el("p", { class: "error small ops-warning", text })),
        el("p", { class: "muted", text: `还没有关注${tab.id === "web" ? "网页" : "这台服务器的"}排行榜。点“设置排行榜查看”选择要看的。` }),
        el("button", { type: "button", text: "设置排行榜查看", onclick: openSettings })));
      return;
    }
    const cards = [];
    for (const f of mine) {
      const page = pages.get(pageKey(f.source, f.server));
      if (!page) continue;
      if (page.error) { cards.push(el("p", { class: server && server.ops ? "error small" : "muted small", text: server && server.ops ? page.error : "暂时读不到排行榜。" })); continue; }
      const board = page.boards.find((b) => b.board === f.board);
      if (!board) { cards.push(el("p", { class: "muted small", text: `${f.board} 已经不存在或被隐藏。` })); continue; }
      cards.push(boardCard(board, {
        source: f.source, me: data.name, signedIn: data.signedIn, ops: !!(server && server.ops),
        note: f.source === "parkour" ? "最好成绩 · 不分周期" : f.source === "web" ? board.description : "",
        onRename: f.source === "ajlb" && (data.renameServers || []).includes(f.server) ? rename : null,
        pageParams: (b) => ({ source: f.source, server: f.server, board: b.board, type: f.source === "ajlb" ? type : "alltime" }),
      }));
    }
    result.replaceChildren(...hints.map((text) => el("p", { class: "error small ops-warning", text })), ...cards);
  }

  async function load(refresh = false) {
    if (!tab) return;
    const mine = mineHere();
    periods.hidden = sep.hidden = !(tab.id !== "web" && mine.some((f) => f.source === "ajlb"));
    if (!mine.length) { draw(); status.textContent = ""; return; }
    status.textContent = "读取排行榜…";
    const sources = [...new Set(mine.map((f) => f.source))];
    const current = tab;
    await Promise.all(sources.map(async (source) => {
      const server = source === "web" ? "" : current.id;
      const query = new URLSearchParams(source === "web" ? {} : source === "ajlb" ? { server, type } : { server });
      if (refresh) query.set("refresh", "1");
      const path = source === "web" ? "/api/leaderboards/web" : source === "ajlb" ? "/api/leaderboards" : "/api/leaderboards/parkour";
      try { pages.set(pageKey(source, server), await api("GET", `${path}?${query}`)); }
      catch (error) { pages.set(pageKey(source, server), { error: error.message }); }
    }));
    if (tab !== current) return;
    const updated = Math.max(0, ...[...pages.values()].map((p) => p.updated || 0));
    status.textContent = `${mine.length} 个排行榜` + (updated ? ` · 更新于 ${new Date(updated).toLocaleTimeString()}` : "");
    draw();
  }

  function openSettings() {
    followDialog(data, follow, (saved) => { follow = saved; pages.clear(); load(); });
  }

  const periods = el("div", { class: "tabs lb-types", role: "group", "aria-label": "周期" });
  let sep = null;
  for (const [value, label] of Object.entries(data.types)) {
    periods.append(el("button", {
      type: "button", class: "tab" + (value === type ? " active" : ""), text: label,
      onclick: (event) => {
        type = value;
        for (const b of periods.children) b.classList.toggle("active", b === event.target);
        load();
      },
    }));
  }
  const tabsList = [
    { id: "web", name: "网页排行", disabled: data.web.length ? "" : "没有网页排行" },
    ...data.servers.map((s) => ({ ...s, disabled: s.ajlb || s.parkour ? "" : s.ops ? "这台服务器没有安装 ajLeaderboards 或 Parkour" : "这台服务器没有排行榜" })),
  ];
  const tabs = serverTabs(tabsList, (picked) => { tab = picked; load(); }, { prefKey: "leaderboard.tab", label: "排行榜分类" });
  sep = el("span", { class: "lb-sep", "aria-hidden": "true", text: "|" });
  const toolbar = el("div", { class: "lb-toolbar" }, periods, sep,
    el("span", { class: "lb-actions" },
      el("button", { type: "button", class: "ghost small", text: "设置排行榜查看", onclick: openSettings }),
      el("button", { type: "button", class: "ghost small", text: "刷新", onclick: () => load(true) })));
  const anyOps = data.servers.some((s) => s.ops);
  const nothing = !tabsList.some((t) => !t.disabled);
  return el("div", { class: "leaderboard" },
    tabs.node, toolbar, status,
    nothing ? el("p", { class: anyOps ? "error ops-warning" : "muted", text: anyOps
      ? "没有任何排行：没有网页排行，已连接的服务器也都没有安装 ajLeaderboards 或 Parkour。" : "暂时没有排行榜。" }) : result,
    !data.signedIn ? el("p", { class: "muted small", text: "登录后可以看到自己的名次；关注的排行榜保存在这个浏览器里。" }) : null);
}
