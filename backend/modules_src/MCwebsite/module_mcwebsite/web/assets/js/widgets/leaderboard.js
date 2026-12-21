// 排行榜组件（2.8.0）：顶栏是“网页排行”和各服务器的标签（记住上次选的）；下面只显示这个标签里
// 我关注的排行榜，每个显示前几名、我的名次，点“详细”翻看完整榜单（每页 10 名）。
// 排行榜来源：网页排行（其它模块提供，例如 jcoin 的代币排行）、各服务器 ajLeaderboards 的排行榜、
// Parkour 的跑酷赛道成绩（不需要 ajLeaderboards）、多服运算排行榜（2.10.0：几台服务器 ajLeaderboards 分数的公式）。关注的排行榜随账号同步，游客保存在浏览器里。
// 缺插件之类的运维提示只给那台服务器的 OP 看。
"use strict";
import { LOCAL_KEY, api, cardTables, confirmDialog, el, openDialog, progressBar, promptDialog, serverTabs } from "../core.js";

const MEDALS = ["", "gold", "silver", "bronze"];
const SOURCE_TAG = { parkour: "跑酷", web: "", combo: "" };
const SERVERLESS = new Set(["web", "combo"]);   // 不属于某一台服务器的排行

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
    ctx.onEdit ? el("button", { type: "button", class: "ghost small", text: "编辑", title: "修改公式、名称（公式用到的每台服务器你都有 OP）", onclick: () => ctx.onEdit(board) }) : null,
    ctx.onRename ? el("button", { type: "button", class: "ghost small lb-rename", text: "改名",
      title: "修改这个排行榜在网页上显示的名称（留空恢复自动名称）", onclick: () => ctx.onRename(board) }) : null,
    el("button", { type: "button", class: "ghost small", text: "详细", title: "查看完整排行（每页 10 名）",
      onclick: () => detailDialog(board.label, { me: ctx.me, params: ctx.pageParams(board) }) }));
  return el("section", { class: "lb-card" },
    el("div", { class: "lb-head" },
      el("h3", { class: "lb-title", title: board.description || board.board },
        el("span", {}, tag ? el("span", { class: "badge", text: tag }) : null, " ", board.label),
        board.label !== board.board && !SERVERLESS.has(ctx.source) ? el("span", { class: "muted small", text: board.board }) : null,
        ctx.note ? el("span", { class: "muted small", text: ctx.note }) : null),
      buttons),
    ctx.source === "combo" ? comboInfo(board) : null,
    board.top.length ? list : el("p", { class: "muted small", text: board.progress ? "正在运算…" : "还没有数据。" }), footer);
}

// 多服运算排行榜：计算方式（公开或有权编辑时）、运算进度、数据来源
function comboInfo(board) {
  const parts = [];
  if (board.shown) parts.push(el("details", { class: "lb-formula" }, el("summary", { text: "计算方式" }), el("pre", { text: board.shown })));
  if (board.error) parts.push(el("p", { class: "error small", text: board.error }));
  if (board.progress) {
    const bar = progressBar();
    const p = board.progress;
    bar.set(p.total ? p.done / p.total : null,
      p.phase === "读取" ? `读取数据源 ${p.done} / ${p.total}` + (p.rows ? `（已读 ${p.rows} 行）` : "") : `已运算 ${p.done} / ${p.total} 人`);
    bar.node.classList.add("lb-progress");
    parts.push(bar.node);
  }
  const notes = [];
  if (board.computedAt) notes.push(`运算于 ${new Date(board.computedAt).toLocaleString()}`);
  if (board.servers && board.servers.length) notes.push(board.servers.join("、"));
  if (board.stale) notes.push("部分服务器暂时读不到，用的是之前的数据");
  if (board.failed) notes.push(`${board.failed} 人算不出结果（例如除以 0），不上榜`);
  if (notes.length) parts.push(el("p", { class: "muted small", text: notes.join(" · ") }));
  for (const source of board.sources || []) {
    if (source.error || source.stale) parts.push(el("p", { class: "error small ops-warning",
      text: `${source.server}:${source.board}：${source.error || "读取失败"}` + (source.stale ? `（用 ${new Date(source.fetchedAt).toLocaleString()} 的数据，${source.rows} 行）` : "（没有数据）") }));
  }
  return parts.length ? el("div", { class: "lb-combo" }, ...parts) : null;
}

const FORMULA_HELP = [
  "每行一个算式，可以先起名字再用：名字 = 算式；最后一行就是排名用的结果。# 后面是注释。",
  "[服务器ID:排行榜名]：这个玩家在那台服务器 ajLeaderboards 排行榜上的分数（没上榜算 0；周期跟着排行榜组件选的周期）。",
  "运算：+ - * / ^（乘方）、n!（阶乘）、括号；函数 sqrt abs min max floor ceil round log ln exp；常量 pi e。",
  "例：level = [survival:player_level]",
  "    time = [survival:statistic_time_played] + [skyblock:statistic_time_played]",
  "    2 ^ level / time",
  "公式用到的每台服务器都要装 ajLeaderboards、有这个排行榜，并且重置时间（时区、每周第一天）一致；你要在这些服务器上都有 OP 才能保存。",
];

// 新建 / 编辑多服运算排行榜
function comboEditor(board, servers, done) {
  const view = openDialog(board ? `编辑：${board.label}` : "新建多服运算排行榜", { wide: "xl" });
  const label = el("input", { type: "text", maxlength: "40", value: board ? board.label : "", placeholder: "例如：全服在线总时长" });
  const description = el("input", { type: "text", maxlength: "200", value: board ? board.description : "", placeholder: "可选" });
  const formula = el("textarea", { class: "lb-formula-input", rows: "6", spellcheck: "false", placeholder: "[survival:statistic_time_played] + [skyblock:statistic_time_played]" });
  formula.value = board ? board.formula || "" : "";
  const decimals = el("input", { type: "number", min: "0", max: "6", step: "1", value: String(board ? board.decimals : 0) });
  const shown = el("input", { type: "checkbox" });
  shown.checked = board ? !!board.public : false;
  // 2.11.0-beta.2：显示格式。预运算时读各服务器排行榜的显示方式（例如在线时长的“1周 2天 3小时”），选一个
  let formats = board && board.display ? [{ field: "current", format: board.display, values: [] }] : [];
  let preview = null;
  const display = el("select", {});
  const previewBox = el("div", { class: "lb-preview" });
  const FIELDS = { formatted: "格式化", pretty: "简写", time: "时间" };
  const numberText = (value) => Number(value).toLocaleString("en-US",
    { minimumFractionDigits: Number.parseInt(decimals.value, 10) || 0, maximumFractionDigits: Number.parseInt(decimals.value, 10) || 0 });
  let picked = board && board.display ? JSON.stringify(board.display) : "";   // 选中的格式（按内容记，不按位置）
  function fillDisplay() {
    display.replaceChildren(el("option", { value: "", text: "数字（按保留小数位数）" }),
      ...formats.map((f, i) => el("option", { value: String(i),
        text: f.field === "current" ? "保持现在的格式" : `和 ${f.serverName}·${f.board} 的${FIELDS[f.field] || f.field}显示一样（例：${f.example}）` })));
    const index = formats.findIndex((f) => JSON.stringify(f.format) === picked);
    display.value = index < 0 ? "" : String(index);
  }
  function drawPreview() {
    if (!preview) { previewBox.replaceChildren(); return; }
    const chosen = display.value === "" ? null : formats[Number(display.value)];
    const parts = [el("p", { class: "muted small",
      text: `预运算：只用每个排行榜的前 ${preview.limit} 名（全部周期），共 ${preview.players} 人有结果` + (preview.failed ? `，${preview.failed} 人算不出结果` : "") + "。保存后会用完整排行榜重新运算。" })];
    for (const source of preview.sources) {
      if (source.error) parts.push(el("p", { class: "error small", text: `${source.serverName}·${source.board}：${source.error}` }));
      else if (source.samples && source.samples.length) {
        parts.push(el("details", { class: "lb-samples" }, el("summary", { text: `${source.serverName}·${source.board} 的显示方式` }),
          cardTables(el("table", { class: "lb-check-table" },
            el("tr", {}, el("th", { text: "玩家" }), el("th", { text: "分数" }), ...Object.values(FIELDS).map((t) => el("th", { text: t }))),
            ...source.samples.map((r) => el("tr", {}, el("td", { text: r.name }), el("td", { text: String(r.score) }),
              ...Object.keys(FIELDS).map((k) => el("td", { text: r[k] || "—" }))))))));
      }
    }
    parts.push(preview.rows.length
      ? el("ol", { class: "lb-list" }, ...preview.rows.map((row, i) => rankRow({ position: row.position, name: row.name,
        value: chosen && chosen.values[i] !== undefined ? chosen.values[i] : numberText(row.score) }, false)))
      : el("p", { class: "muted small", text: "预运算没有结果（读不到数据，或者每个人都算不出结果）。" }));
    previewBox.replaceChildren(...parts);
  }
  display.onchange = () => { picked = display.value === "" ? "" : JSON.stringify(formats[Number(display.value)].format); drawPreview(); };
  decimals.oninput = drawPreview;
  fillDisplay();
  const check = el("div", { class: "lb-check" });
  const message = el("p", { class: "small", role: "status" });
  const insert = (text) => {
    const start = formula.selectionStart ?? formula.value.length;
    formula.setRangeText(text, start, formula.selectionEnd ?? start, "end");
    formula.focus();
  };
  const STATES = { ok: "可以读取", no_ajlb: "没有安装 ajLeaderboards", offline: "服务器没有连接（会用之前读到的数据）", unknown: "后台没有这台服务器" };
  async function runCheck() {
    try {
      check.replaceChildren(el("p", { class: "muted small", text: "检查并预运算…" }));
      const result = await api("POST", "/api/leaderboards/combo/check", { formula: formula.value, preview: true, display: board ? board.display : null });
      if (!result.ok) { check.replaceChildren(el("p", { class: "error small", text: result.error })); return false; }
      if (result.preview) {
        preview = result.preview;
        formats = preview.formats;
        fillDisplay();
        drawPreview();
      }
      check.replaceChildren(...[cardTables(el("table", { class: "lb-check-table" },
        el("tr", {}, el("th", { text: "服务器" }), el("th", { text: "排行榜" }), el("th", { text: "状态" }), el("th", { text: "我的 OP" })),
        ...result.refs.map((r) => el("tr", {}, el("td", { text: `${r.serverName}（${r.server}）` }), el("td", { text: r.board }),
          el("td", { class: r.state === "ok" ? "" : "error", text: STATES[r.state] || r.state }), el("td", { class: r.op ? "" : "error", text: r.op ? "有" : "没有" }))))),
      result.canSave ? null : el("p", { class: "error small", text: "公式用到的服务器里有你没有 OP 的，不能保存。" })].filter(Boolean));
      return result.canSave;
    } catch (error) { check.replaceChildren(el("p", { class: "error small", text: error.message })); return false; }
  }
  // 两栏：左边写公式，右边是检查和预运算结果（窄屏合成一栏）
  view.body.append(el("div", { class: "dialog-columns" }, el("div", {},
    el("label", { class: "field" }, el("span", { text: "名称" }), label),
    el("label", { class: "field" }, el("span", { text: "说明" }), description),
    el("div", { class: "field" }, el("span", { text: "公式" }),
      servers.length ? el("div", { class: "chips lb-insert" }, el("span", { class: "muted small", text: "插入服务器：" }),
        ...servers.map((s) => el("button", { type: "button", class: "chip", text: s.name, title: `插入 [${s.id}:排行榜名]`, onclick: () => insert(`[${s.id}:]`) }))) : null,
      formula),
    el("details", { class: "lb-help" }, el("summary", { text: "公式写法" }), ...FORMULA_HELP.map((line) => el("p", { class: "muted small", text: line }))),
    el("div", { class: "row gap" },
      el("label", { class: "field" }, el("span", { text: "保留小数位数（0–6）" }), decimals),
      el("label", { class: "check" }, shown, " 向玩家公开计算方式（变量名只有对应服务器的 OP 看得到，其他人看到“服务器·排行榜名称”）")),
    el("label", { class: "field" }, el("span", { text: "显示格式（先点“检查并预运算”，可以选和某台服务器一样的显示，例如在线时长显示成几天几小时）" }), display),
    message),
  el("div", {}, el("p", { class: "muted small", text: "点下方“检查并预运算”后，这里显示公式用到的排行榜和预运算的排名。" }), check, previewBox)));
  view.foot.append(
    el("button", { type: "button", class: "ghost", text: "检查并预运算", onclick: runCheck }),
    board ? el("button", { type: "button", class: "danger", text: "删除", onclick: async () => {
      if (!(await confirmDialog("删除排行榜", `删除“${board.label}”？关注它的人也会看不到；用它做条件的代币任务会无法完成。`, { ok: "删除", danger: true }))) return;
      try { await api("DELETE", `/api/leaderboards/combo/${board.id}`); view.close(); done(null); } catch (error) { message.textContent = error.message; }
    } }) : null,
    el("button", { type: "button", text: "保存", onclick: async () => {
      message.textContent = "";
      if (!board && !preview) {   // 新建：先预运算一遍，确认显示格式后再保存
        if (await runCheck() && preview) { message.className = "small"; message.textContent = "已预运算，确认显示格式后再点一次“保存”。"; }
        return;
      }
      const body = { label: label.value, description: description.value, formula: formula.value,
        decimals: Number.parseInt(decimals.value, 10) || 0, public: shown.checked,
        display: display.value === "" ? null : formats[Number(display.value)].format };
      try {
        const result = await api(board ? "PUT" : "POST", board ? `/api/leaderboards/combo/${board.id}` : "/api/leaderboards/combo", body);
        view.close();
        done(result.id);
      } catch (error) { message.textContent = error.message; message.className = "small error"; runCheck(); }
    } }));
  if (board) runCheck();
}

const GUEST_FOLLOW = LOCAL_KEY + "-leaderboards";
const followKey = (f) => `${f.source || "ajlb"}\n${SERVERLESS.has(f.source) ? "" : f.server}\n${f.board}`;
const groupOf = (f) => (SERVERLESS.has(f.source) ? f.source : f.server);

function loadFollow(data) {
  let raw = data.follow || [];
  if (!data.signedIn) { try { raw = JSON.parse(localStorage.getItem(GUEST_FOLLOW) || "[]").slice(0, 50); } catch { raw = []; } }
  return raw.map((f) => ({ source: f.source || "ajlb", server: SERVERLESS.has(f.source) ? "" : f.server || "", board: f.board }));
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
  for (const b of data.combo || []) labels.set(followKey({ source: "combo", board: b.board }), b.label);
  const groups = [{ id: "web", name: "网页排行" }, { id: "combo", name: "多服运算排行" }, ...data.servers.map((s) => ({ id: s.id, name: `${s.name}排行`, server: s }))];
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
      } else if (group.id === "combo") {
        if (!(data.combo || []).length) items.append(el("p", { class: "muted small", text: "还没有多服运算排行榜" + (data.comboCreate ? "（在“多服运算”标签里新建）" : "") + "。" }));
        for (const b of data.combo || []) items.append(leaf({ source: "combo", server: "", board: b.board }, b.label, `编号 ${b.board}`));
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
      followed.append(el("h4", { text: group.server ? group.server.name : group.name }), list);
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
  const pageKey = (source, server) => `${source}\n${server}\n${source === "ajlb" || source === "combo" ? type : "alltime"}`;

  function draw() {
    if (!tab) return;
    const mine = mineHere();
    const server = SERVERLESS.has(tab.id) ? null : tab;
    const hints = [];
    if (server && server.ops && !server.ajlb) hints.push("这台服务器没有安装 ajLeaderboards：变量排行不可用。");
    const create = tab.id === "combo" && data.comboCreate
      ? el("button", { type: "button", class: "ghost small", text: "新建多服运算排行榜", onclick: () => editCombo(null) }) : null;
    if (!mine.length) {
      result.replaceChildren(el("div", { class: "lb-empty" },
        ...hints.map((text) => el("p", { class: "error small ops-warning", text })),
        el("p", { class: "muted", text: `还没有关注${{ web: "网页", combo: "多服运算" }[tab.id] || "这台服务器的"}排行榜。点“设置排行榜查看”选择要看的。` }),
        el("div", { class: "row gap" }, el("button", { type: "button", text: "设置排行榜查看", onclick: openSettings }), create)));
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
        source: f.source, me: data.name, signedIn: data.signedIn, ops: !!(server && server.ops) || !!board.canEdit,
        note: f.source === "parkour" ? "最好成绩 · 不分周期" : SERVERLESS.has(f.source) ? board.description : "",
        onEdit: f.source === "combo" && board.canEdit ? editCombo : null,
        onRename: f.source === "ajlb" && (data.renameServers || []).includes(f.server) ? rename : null,
        pageParams: (b) => ({ source: f.source, server: f.server, board: b.board, type: f.source === "ajlb" || f.source === "combo" ? type : "alltime" }),
      }));
    }
    result.replaceChildren(...hints.map((text) => el("p", { class: "error small ops-warning", text })), ...cards,
      ...(create ? [el("div", { class: "row gap" }, create)] : []));
    // 正在运算的排行榜：每 2 秒看一次进度
    clearTimeout(poll);
    if (tab.id === "combo" && (pages.get(pageKey("combo", ""))?.boards || []).some((b) => b.progress)) poll = setTimeout(() => load(), 2000);
  }
  let poll = null;

  async function comboServers() {
    try { return (await api("GET", "/api/leaderboards/combo?" + new URLSearchParams({ type }))).servers || []; } catch { return []; }
  }
  async function editCombo(board) {
    comboEditor(board, await comboServers(), async (id) => {
      const answer = await api("GET", "/api/widget/leaderboard").catch(() => null);
      if (answer) data.combo = answer.combo;
      if (id !== null && !follow.some((f) => f.source === "combo" && f.board === String(id))) {
        try { follow = await saveFollow(data, [...follow, { source: "combo", server: "", board: String(id) }]); } catch { /* 关注失败不影响保存 */ }
      }
      if (id === null) follow = follow.filter((f) => !(f.source === "combo" && data.combo.every((b) => b.board !== f.board)));
      pages.clear();
      load();
    });
  }

  async function load(refresh = false) {
    if (!tab) return;
    const mine = mineHere();
    periods.hidden = sep.hidden = !mine.some((f) => f.source === "ajlb" || f.source === "combo");
    if (!mine.length) { draw(); status.textContent = ""; return; }
    status.textContent = "读取排行榜…";
    const sources = [...new Set(mine.map((f) => f.source))];
    const current = tab;
    await Promise.all(sources.map(async (source) => {
      const server = SERVERLESS.has(source) ? "" : current.id;
      const query = new URLSearchParams(source === "web" ? {} : source === "combo" ? { type } : source === "ajlb" ? { server, type } : { server });
      if (refresh) query.set("refresh", "1");
      const path = { web: "/api/leaderboards/web", combo: "/api/leaderboards/combo", ajlb: "/api/leaderboards" }[source] || "/api/leaderboards/parkour";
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
    { id: "combo", name: "多服运算", disabled: (data.combo || []).length || data.comboCreate ? "" : "还没有多服运算排行榜" },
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
