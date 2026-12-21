// module_jcoin 的网页组件：代币（余额、排名、转账、收支）、任务（进度、完成历史、按标签筛选）、
// 代币管理（OP / owner：名称、税率、修改余额、标签、任务）。由 module_MCwebsite 在第一次用到时加载。
"use strict";
import { codeEditor } from "/assets/js/codeedit.js";
import * as core from "/assets/js/core.js";
import { api, el, moreButton, openDialog, pagedDialog, time } from "/assets/js/core.js";

// MCwebsite 2.5.1+ draws confirmations (2.5.2+: notices and questions too) in the page's look; older versions: the browser's box
const confirmDialog = core.confirmDialog || ((title, text) => Promise.resolve(window.confirm(text)));
// MCwebsite older than 2.5.2 has no alertDialog / promptDialog: the browser's own boxes then.
const alertDialog = core.alertDialog || ((text) => Promise.resolve(window.alert(text)));
const errorDialog = core.errorDialog || ((error) => Promise.resolve(window.alert(error.message)));
const promptDialog = core.promptDialog || ((title, label, { value = "" } = {}) => Promise.resolve(window.prompt(label, value)));

const BASE = "/api/ext/jcoin/";
const KINDS = { transfer_out: "转出", transfer_in: "转入", admin: "管理员调整", task: "任务", share_download: "下载分享文件",
  // module_social
  redpacket_send: "发红包", redpacket_claim: "领红包", redpacket_refund: "红包退还",
  team_create: "创建团队", team_contribute: "团队贡献", team_subsidy: "团队补助" };

// 1.5.0 styles: a file of this module, so they also work with a module_MCwebsite that does not have them
if (!document.getElementById("jcoin-css")) {
  const link = el("link", { rel: "stylesheet", href: "/ext/jcoin/jcoin.css", id: "jcoin-css" });
  const user = document.getElementById("user-css");   // before the player's own CSS, so it can restyle these
  if (user) user.before(link); else document.head.append(link);
}

const call = (method, path, body) => api(method, BASE + path, body);
const signed = (n) => (n > 0 ? `+${n}` : String(n));

function ledgerTable(rows, withName) {
  if (!rows.length) return el("p", { class: "muted small", text: "还没有记录。" });
  return el("table", { class: "jcoin-ledger" },
    el("tr", {}, el("th", { text: "时间" }), withName ? el("th", { text: "玩家" }) : null, el("th", { text: "类型" }),
      el("th", { text: "变动" }), el("th", { text: "余额" }), el("th", { text: "说明" })),
    ...rows.map((r) => el("tr", {},
      el("td", { class: "nowrap", text: time(r.at) }), withName ? el("td", { text: r.name }) : null,
      el("td", { class: "nowrap", text: KINDS[r.kind] || r.kind }),
      el("td", { class: "nowrap " + (r.delta < 0 ? "jcoin-minus" : "jcoin-plus"), text: signed(r.delta) }),
      el("td", { class: "nowrap", text: String(r.balance) }),
      el("td", { class: "muted small", text: [r.other && (r.kind === "transfer_out" ? `给 ${r.other}` : r.kind === "transfer_in" ? `来自 ${r.other}` : r.other),
        r.note, r.kind === "admin" && r.actor ? `由 ${r.actor}` : ""].filter(Boolean).join(" · ") }))));
}

// ------------------------------------------------------------------ 代币

function renderCoins(data, { reload } = {}) {
  const box = el("div", { class: "jcoin" });
  const to = el("input", { placeholder: "对方的游戏名", maxlength: "32", "aria-label": "收款人" });
  const amount = el("input", { type: "number", min: "1", step: "1", placeholder: "数量", "aria-label": "数量" });
  const preview = el("p", { class: "muted small" });
  const message = el("p", { class: "muted small", role: "status" });
  const updatePreview = () => {
    const n = Math.floor(Number(amount.value));
    if (!n || n < 1) { preview.textContent = data.taxPercent ? `转账税率 ${data.taxPercent}%（向下取整），从转账金额里扣除。` : "转账不收税。"; return; }
    const tax = Math.floor(n * Math.round(data.taxPercent * 100) / 10000);
    preview.textContent = `你付出 ${n}，税 ${tax}，对方收到 ${n - tax} ${data.coin}。`;
  };
  amount.addEventListener("input", updatePreview);
  updatePreview();
  box.append(
    el("div", { class: "jcoin-balance" }, el("span", { class: "big", text: String(data.balance) }), el("span", { text: ` ${data.coin}` })),
    el("p", { class: "muted small", text: (data.admin ? "管理员不参与排名。" : data.rank ? `排名第 ${data.rank} / ${data.ranked}。` : "还没有排名（有代币后才会上榜）。")
      + "完整的代币排行在排行榜组件的“网页排行”里。" }),
    el("h3", { text: "转账" }),
    el("div", { class: "row gap wrap" }, to, amount, el("button", { type: "button", text: "转账", onclick: async () => {
      const n = Math.floor(Number(amount.value));
      if (!to.value.trim() || !n) { message.textContent = "请填写对方的游戏名和数量"; return; }
      if (!(await confirmDialog("转账", `转给 ${to.value.trim()} ${n} ${data.coin}？`, { ok: "转账" }))) return;
      try {
        const result = await call("POST", "transfer", { to: to.value.trim(), amount: n });
        message.textContent = `已转给 ${result.to}：对方收到 ${result.received}${result.tax ? `，税 ${result.tax}` : ""}。`;
        if (reload) setTimeout(reload, 1200);
      } catch (error) { message.textContent = error.message; }
    } })),
    preview, message);
  // 2.0（module_MCwebsite 2.8.0+）：代币排行在排行榜组件的“网页排行”里，可以关注、查看完整榜单
  box.append(el("h3", { text: "收支记录" }), ledgerTable(data.ledger, false),
    moreButton(data.ledgerTotal, data.ledger.length, () => pagedDialog("收支记录", {
      load: (page, size) => call("GET", `myledger?page=${page}&size=${size}`), render: (rows) => ledgerTable(rows, false) })) || "");
  return box;
}

// ------------------------------------------------------------------ 任务

function tagTree(tags) {
  const children = new Map();
  for (const tag of tags) {
    const key = tag.parent_id ?? null;
    if (!children.has(key)) children.set(key, []);
    children.get(key).push(tag);
  }
  const ordered = [];
  const walk = (parent, depth) => {
    for (const tag of children.get(parent) || []) { ordered.push({ ...tag, depth }); walk(tag.id, depth + 1); }
  };
  walk(null, 0);
  return ordered;
}

function subtree(tags, id) {
  const result = new Set([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const tag of tags) if (result.has(tag.parent_id) && !result.has(tag.id)) { result.add(tag.id); grew = true; }
  }
  return result;
}

function progressBar(task) {
  const p = task.progress;
  if (task.done) return el("div", { class: "jcoin-progress done" }, el("div", { class: "fill", style: "width:100%" }),
    el("span", { text: p && !p.hidden ? "已完成" : "1/1 · 已完成" }));
  if (!p) return el("div", { class: "jcoin-progress" }, el("span", { class: "muted", text: "这个周期还没有检测（上线后自动检测）" }));
  const fraction = p.target ? Math.max(0, Math.min(1, p.current / p.target)) : 0;
  const fmt = (n) => (Number.isInteger(n) ? String(n) : Number(n).toFixed(1));
  return el("div", { class: "jcoin-progress", title: p.updated ? `更新于 ${time(p.updated)}` : "" },
    el("div", { class: "fill", style: `width:${Math.round(fraction * 100)}%` }),
    el("span", { text: p.hidden ? "0/1" : `${fmt(p.current)}/${fmt(p.target)}` }));
}

let taskFilter = null;
let taskServer = null;   // "*" = 全服共通, else a server id (1.5.0)
const COMMON = "*";

// server tabs: 全服共通 + every server that checks tasks; remembered (MCwebsite 2.8.0+ serverTabs, else plain chips)
function taskTabs(view, onSelect) {
  const tabs = [{ id: COMMON, name: "全服共通", title: "在所有检测任务的服务器上都能完成的任务（按现在连接的服务器实时判断）" },
    ...(view.servers || []).map((s) => ({ id: s.id, name: s.name, title: `只在 ${s.name} 能完成的任务` }))];
  if (core.serverTabs) return core.serverTabs(tabs, (s) => onSelect(s.id), { prefKey: "jcoin.tasks.server", label: "任务服务器" }).node;
  const bar = el("div", { class: "chips server-tabs" });
  const draw = () => bar.replaceChildren(...tabs.map((t) => el("button", { type: "button", class: "chip" + (taskServer === t.id ? " active" : ""),
    text: t.name, title: t.title, onclick: () => { onSelect(t.id); draw(); } })));
  if (!tabs.some((t) => t.id === taskServer)) queueMicrotask(() => { onSelect(COMMON); draw(); });
  draw();
  return bar;
}

function taskShown(task, server) {
  const ready = task.state === "ok" || task.state === "partial";
  if (!ready) return server === COMMON;          // cannot be checked now: listed once, greyed, under 全服共通
  if (server === COMMON) return task.common;
  return !task.common && (task.where || []).includes(server);
}

function renderTasks(data, { reload } = {}) {
  const root = el("div", { class: "jcoin" });
  const tags = tagTree(data.tags);
  let current = data;
  let tabsNode = null;
  function draw(view) {
    current = view;
    const wanted = taskFilter === null ? null : subtree(view.tags, taskFilter);
    const chips = el("div", { class: "chips" },
      el("button", { type: "button", class: "chip" + (taskFilter === null ? " active" : ""), text: "全部", onclick: () => { taskFilter = null; draw(view); } }),
      ...tags.map((t) => el("button", { type: "button", class: "chip" + (taskFilter === t.id ? " active" : ""),
        text: `${"· ".repeat(t.depth)}${t.name}`, onclick: () => { taskFilter = t.id; draw(view); } })));
    const list = el("ul", { class: "jcoin-tasks" });
    const server = taskServer || COMMON;
    const shown = view.tasks.filter((t) => (wanted === null || wanted.has(t.tag)) && (!view.self || taskShown(t, server)));
    const ready = (t) => t.state === undefined || t.state === "ok" || t.state === "partial";
    shown.sort((a, b) => Number(!ready(a)) - Number(!ready(b)));
    for (const task of shown) {
      const reward = task.reward === null ? "奖励：？" : task.reward < 0 ? `扣 ${-task.reward} ${view.coin}` : `奖励 ${task.reward} ${view.coin}`;
      const idle = !ready(task);
      list.append(el("li", { class: (task.done ? "done" : "") + (idle ? " jcoin-idle" : "") },
        el("div", { class: "css-entry-title" }, el("strong", { text: task.name }),
          task.tagPath ? el("span", { class: "badge", text: task.tagPath }) : null,
          el("span", { class: "badge", text: task.periodName }),
          el("span", { class: "badge " + (task.reward !== null && task.reward < 0 ? "warn" : "owner"), text: reward + (task.rewardHidden && task.reward !== null ? "（对玩家隐藏）" : "") }),
          task.limited ? el("span", { class: "badge warn", title: `开放 ${task.limited[0]} ~ ${task.limited[1]}`, text: `限时 · 到 ${task.limited[1].slice(5)}` }) : null,
          task.startsIn ? el("span", { class: "badge", text: `限时 · ${task.startsIn[0].slice(5)} 开始` }) : null,
          idle && task.stateLabel ? el("span", { class: "badge muted", text: task.stateLabel }) : null),
        task.description ? el("p", { class: "muted small", text: task.description }) : null,
        task.servers && task.servers.length && !task.common && server === COMMON && !idle
          ? el("p", { class: "muted small", text: `只在 ${task.servers.join("、")} 检测` }) : null,
        task.website && !task.done && !idle ? el("p", { class: "muted small", text: "登录网站或打开网页时检测，不需要进入服务器。" }) : null,
        idle && task.reasons && task.reasons.length ? el("ul", { class: "jcoin-reasons small" },
          ...task.reasons.map((r) => el("li", { text: r }))) : null,
        task.startsIn ? el("p", { class: "muted small", text: `${task.startsIn[0]} ~ ${task.startsIn[1]} 开放，到时上线即可完成。` })
          : view.self && !idle ? progressBar(task) : null));
    }
    if (!list.children.length) list.append(el("li", { class: "muted", text: server === COMMON ? "没有全服共通的任务。" : "这台服务器没有单独的任务。" }));
    const history = view.history.filter((h) => wanted === null || wanted.has(h.tag));
    const historyTable = history.length ? el("table", { class: "jcoin-ledger" },
      el("tr", {}, el("th", { text: "完成时间" }), el("th", { text: "任务" }), el("th", { text: "标签" }), el("th", { text: "奖励" })),
      ...history.map((h) => el("tr", {}, el("td", { class: "nowrap", text: time(h.at) }), el("td", { text: h.task }),
        el("td", { class: "muted small", text: h.tagPath }), el("td", { class: h.reward < 0 ? "jcoin-minus" : "jcoin-plus", text: signed(h.reward) }))))
      : el("p", { class: "muted small", text: "还没有完成记录。" });
    const historyRows = (rows) => el("table", { class: "jcoin-ledger" },
      el("tr", {}, el("th", { text: "完成时间" }), el("th", { text: "任务" }), el("th", { text: "标签" }), el("th", { text: "奖励" })),
      ...rows.map((h) => el("tr", {}, el("td", { class: "nowrap", text: time(h.at) }), el("td", { text: h.task }),
        el("td", { class: "muted small", text: h.tagPath }), el("td", { class: h.reward < 0 ? "jcoin-minus" : "jcoin-plus", text: signed(h.reward) }))));
    const tagQuery = wanted === null ? "" : `&tags=${[...wanted].join(",")}`;
    // the widget shows the 10 newest; the dialog pages through all of them (with the tag filter)
    const moreHistory = moreButton(view.historyTotal, wanted === null ? history.length : 0,
      () => pagedDialog(view.self ? "完成历史" : `${view.player} 的完成历史`, {
        load: (page, size) => call("GET", `history?player=${encodeURIComponent(view.player)}&page=${page}&size=${size}${tagQuery}`),
        render: historyRows }));
    const lookup = view.canViewOthers ? (() => {
      const who = el("input", { placeholder: "玩家名", maxlength: "32", value: view.self ? "" : view.player, "aria-label": "查看玩家" });
      return el("div", { class: "row gap wrap" }, who,
        el("button", { type: "button", class: "ghost small", text: "查看该玩家的完成历史", onclick: async () => {
          try { draw(await call("GET", `tasks?player=${encodeURIComponent(who.value.trim())}`)); } catch (error) { errorDialog(error); }
        } }),
        view.self ? null : el("button", { type: "button", class: "ghost small", text: "回到我自己", onclick: () => draw(data) }));
    })() : null;
    root.replaceChildren(...[
      view.checking ? el("p", { class: "muted small", text: `在线时每 ${view.checkSeconds} 秒自动检测一次，满足条件就自动完成并发放奖励。` })
        : el("p", { class: "notice muted small", text: "现在没有服务器在检测任务（需要 module_MCserver 和新版插件）。" }),
      view.self && tabsNode ? tabsNode : null, chips, lookup,
      view.self ? el("h3", { text: "任务" }) : el("h3", { text: `${view.player} 的完成历史` }),
      view.self ? list : null,
      view.self ? el("h3", { text: "完成历史" }) : null, historyTable, moreHistory,
      reload && view.self ? el("button", { type: "button", class: "ghost small", text: "刷新", onclick: reload }) : null,
    ].filter(Boolean));
  }
  if ((data.servers || []).length) tabsNode = taskTabs(data, (id) => { taskServer = id; draw(current); });
  draw(data);
  return root;
}

// ------------------------------------------------------------------ 代币管理

let adminPart = "settings";

function balanceDialog(name, coin, done) {
  const { body, foot, close } = openDialog(name ? `修改 ${name} 的代币` : "修改玩家的代币");
  const who = el("input", { placeholder: "玩家名", maxlength: "32", value: name || "" });
  const mode = el("select", {}, el("option", { value: "delta", text: "增减（可以是负数）" }), el("option", { value: "value", text: "设为" }));
  const amount = el("input", { type: "number", step: "1", placeholder: "数量" });
  const note = el("input", { maxlength: "100", placeholder: "备注（可选，记在收支记录里）" });
  const message = el("p", { class: "error", role: "alert" });
  body.append(el("div", { class: "stack" }, who, el("div", { class: "row gap" }, mode, amount), note,
    el("p", { class: "muted small", text: `余额范围 -2147483646 到 2147483647（${coin}）。每次修改都记在敏感操作记录里。` }), message));
  foot.append(el("button", { type: "button", class: "ghost", text: "取消", onclick: close }),
    el("button", { type: "button", text: "保存", onclick: async () => {
      const n = Number(amount.value);
      if (!Number.isInteger(n) || amount.value === "") { message.textContent = "请填写整数"; return; }
      try {
        await call("PUT", "balance", { name: who.value.trim(), [mode.value]: n, note: note.value });
        close(); done();
      } catch (error) { message.textContent = error.message; }
    } }));
}

// ------------------------------------------------------------------ 依赖表（1.5.0）

const STATE_CLASS = { ok: "", partial: "warn", waiting: "warn", paused: "warn", noservers: "warn", error: "warn" };

// the dependency table of a task: what each condition needs, per ticked server; and the issues by source
function healthNode(health) {
  if (!health) return null;
  const box = el("div", { class: "jcoin-health" });
  const plugins = health.table.filter((row) => row.kind === "plugin");
  const modules = health.table.filter((row) => row.kind === "module");
  if (plugins.length && health.servers.length) {
    box.append(el("table", { class: "jcoin-ledger jcoin-deps" },
      el("tr", {}, el("th", { text: "依赖" }), ...health.servers.map((s) => el("th", { text: s.name, title: s.id }))),
      ...plugins.map((row) => el("tr", {}, el("td", { title: row.for.join("\n"), text: row.need }),
        ...row.servers.map((s) => el("td", { class: s.ok ? "jcoin-plus" : "jcoin-minus",
          text: s.website ? (s.ok ? "不需要" : "不支持") : !s.online ? "未连接" : s.ok ? "✓" : "缺少" })))),
      el("tr", {}, el("td", { class: "muted", text: "可以检测" }),
        ...health.servers.map((s) => el("td", { class: s.ready ? "jcoin-plus" : "jcoin-minus", title: s.reasons.join("；"),
          text: s.ready ? "是" : "否" })))));
  } else if (!plugins.length && health.servers.length) {
    box.append(el("p", { class: "muted small", text: "条件不需要额外的插件。可以检测：" +
      (health.servers.map((s) => `${s.name}${s.ready ? "" : `（${s.reasons.join("、")}）`}`).join("、") || "无") }));
  }
  for (const row of modules) box.append(el("p", { class: row.ok ? "muted small" : "error small",
    text: `后台模组 ${row.need}：${row.ok ? "运行中" : "没有运行"}` }));
  if (health.issues.length) {
    box.append(el("ul", { class: "jcoin-issues" }, ...health.issues.map((i) => el("li", { class: i.level === "error" ? "error small" : "muted small" },
      el("span", { class: "badge " + (i.source === "plugin" ? "" : i.source === "jcoin" ? "owner" : "warn"), text: i.sourceName }), " ", i.text))));
  } else {
    box.append(el("p", { class: "muted small", text: "依赖齐全，勾选的服务器都能检测这个任务。" }));
  }
  return box;
}

function taskDialog(data, task, done) {
  const { body, foot, close } = openDialog(task ? `编辑任务“${task.name}”` : "新建任务", { wide: "xl" });
  const name = el("input", { maxlength: "40", placeholder: "任务名称", value: task ? task.name : "" });
  const tag = el("select", {}, el("option", { value: "", text: "（不分类）" }),
    ...tagTree(data.tags).map((t) => el("option", { value: String(t.id), text: `${"　".repeat(t.depth)}${t.name}` })));
  tag.value = task && task.tag ? String(task.tag) : "";
  const period = el("select", {}, ...[["once", "一次性"], ["daily", "每天"], ["weekly", "每周"], ["monthly", "每月"], ["hours", "每 N 小时"]]
    .map(([v, t]) => el("option", { value: v, text: t })));
  const hours = el("input", { type: "number", min: "1", max: "999", step: "1", value: "6", style: "width:6em", "aria-label": "小时" });
  const current = task ? task.period : "daily";
  period.value = current.startsWith("hours:") ? "hours" : current;
  if (current.startsWith("hours:")) hours.value = current.slice(6);
  const syncHours = () => { hours.hidden = period.value !== "hours"; };
  period.addEventListener("change", syncHours);
  syncHours();
  const reward = el("input", { type: "number", step: "1", value: task ? String(task.reward) : "10", style: "width:9em", "aria-label": "奖励" });
  const hidden = el("input", { type: "checkbox" });
  hidden.checked = task ? task.rewardHidden : false;
  const enabled = el("input", { type: "checkbox" });
  enabled.checked = task ? task.enabled : false;
  const description = el("textarea", { rows: "2", maxlength: "300", placeholder: "给玩家看的说明" });
  description.value = task ? task.description : "";
  const editor = codeEditor({ value: task ? task.conditions : data.example, language: "conditions", rows: 14 });
  // where the task is checked: ticked servers (1.5.0: none ticked = not checked anywhere)
  const chosen = new Set(task ? task.servers || [] : []);
  const website = data.website;   // jcoin 1.7.0：网站也可以检测（登录 / 打开网页时）
  const known = [...data.servers.map((s) => s.id), ...[...chosen].filter((id) => !data.servers.some((s) => s.id === id)
    && !(website && id === website.id))];
  const websiteBox = website ? (() => {
    const box = el("input", { type: "checkbox", value: website.id });
    box.checked = chosen.has(website.id);
    return el("label", { class: "check", title: "玩家登录网站或打开网页时检测；网站上只知道玩家名（%player_name%），不需要登录任何服务器。适合新手礼包这类任务。" },
      box, el("span", { text: website.name }),
      website.available ? null : el("span", { class: "muted", text: "（需要 module_MCwebsite 2.11.0-beta.7+）" }));
  })() : null;
  const serverBoxes = [...(websiteBox ? [websiteBox] : []), ...known.map((id) => {
    const box = el("input", { type: "checkbox", value: id });
    box.checked = chosen.has(id);
    const server = data.servers.find((s) => s.id === id);
    const note = !server ? "（后台没有记录）" : server.online === false ? " · 未连接" : server.supported ? "" : " · 插件不支持";
    return el("label", { class: "check" }, box, server ? `${server.name}（${id}）${note}` : `${id}${note}`);
  })];
  const dates = el("textarea", { rows: "2", maxlength: "2000", placeholder: "留空：一直开放。例如 12-24~12-26（每年）、2027-01-01、2027-02-16~2027-02-20，用逗号或换行隔开" });
  dates.value = task ? task.dates || "" : "";
  const commands = codeEditor({ value: task ? task.commands || "" : "", language: "commands", rows: 7,
    placeholder: "完成后由控制台执行的命令（可以不写）。点“放入命令示例”看写法。" });
  const commandServer = el("select", { "aria-label": "执行命令的服务器" }, el("option", { value: "", text: "完成任务的那台服务器" }),
    ...data.servers.map((s) => el("option", { value: s.id, text: `${s.name}（${s.id}）` + (s.online === false ? " · 离线" : "") })));
  commandServer.value = task ? task.commandServer || "" : "";
  if (task && task.commandServer && commandServer.value !== task.commandServer)
    commandServer.append(el("option", { value: task.commandServer, text: `${task.commandServer}（未连接）`, selected: "" }));
  const commandOnline = el("input", { type: "checkbox" });
  commandOnline.checked = task ? task.commandOnline !== false : true;
  const check = el("p", { class: "muted small", role: "status" });
  const deps = el("div", { class: "jcoin-fieldset-body", role: "status" });
  const message = el("p", { class: "error", role: "alert" });
  const saveButton = el("button", { type: "button", text: "保存", onclick: async () => {
    const payload = payloadNow();
    const key = JSON.stringify(payload);
    if (reviewed !== key) {
      // checked before it is applied: problems are listed first, a second click saves anyway
      const health = await review(payload);
      if (health && health.issues.length && payload.enabled) {
        reviewed = key;
        saveButton.textContent = "仍然保存";
        message.textContent = "依赖检查发现问题（见上面的插件依赖表）。确认无误后再点一次“仍然保存”。";
        deps.scrollIntoView({ block: "nearest" });
        return;
      }
    }
    try {
      await call(task ? "PUT" : "POST", task ? `tasks/${task.id}` : "tasks", payload);
      close(); done();
    } catch (error) { message.textContent = error.message; }
  } });
  const tick = (on) => { for (const label of serverBoxes) label.querySelector("input").checked = on; stale(); };
  let reviewed = null;   // the payload whose dependency table was shown (saving it again needs no second look)
  const stale = () => { reviewed = null; saveButton.textContent = "保存"; };
  // 两栏（1.7.0）：左边是任务本身的设置，右边是条件和依赖表；窄屏合成一栏
  body.append(el("div", { class: "jcoin-task-form" }, el("div", { class: "stack" }, name,
    el("div", { class: "row gap wrap" }, el("label", { class: "row" }, "标签", tag), el("label", { class: "row" }, "刷新周期", period, hours),
      el("label", { class: "row" }, `奖励（${data.coin}，可为负）`, reward)),
    el("div", { class: "row gap wrap" }, el("label", { class: "check" }, hidden, "对玩家隐藏奖励"), el("label", { class: "check" }, enabled, "启用")),
    description,
    el("fieldset", { class: "jcoin-fieldset" }, el("legend", { text: "启用的服务器" }),
      el("p", { class: "muted small", text: "只在勾选的服务器上检测这个任务。一台都不勾选时任务不会被检测（列表里会提示）；要全部服务器就点“全选”。" +
        "没有连接的服务器也可以勾选，连上后开始检测。" }),
      serverBoxes.length ? el("div", { class: "row gap wrap" }, ...serverBoxes,
        el("button", { type: "button", class: "ghost small", text: "全选", onclick: () => { tick(true); } }),
        el("button", { type: "button", class: "ghost small", text: "全不选", onclick: () => { tick(false); } }))
        : el("p", { class: "muted small", text: "后台还没有注册任何服务器。" })),
    el("fieldset", { class: "jcoin-fieldset" }, el("legend", { text: "限时开放（节日任务）" }),
      el("p", { class: "muted small", text: "填了日期就是限时任务：只在这些日子检测，玩家也只在这些日子（和开始前 7 天的预告）看到它。" +
        "“一次性”的限时任务每次开放（如每年圣诞）都能再完成一次。" }), dates),
    el("fieldset", { class: "jcoin-fieldset" }, el("legend", { text: "奖励命令" }),
      el("p", { class: "muted small", text: "完成任务后由控制台执行，可用 {player} {task} {server} {date} 和 PlaceholderAPI 变量（如 %player_level%），例如 scoreboard players add {player} points 1。" }),
      commands.node,
      el("div", { class: "row gap wrap" }, el("label", { class: "row" }, "在", commandServer, "执行"),
        el("label", { class: "check" }, commandOnline, "等玩家在那台服务器上线时才执行")))),
  el("div", { class: "stack" },
    el("p", { class: "muted small", text: "完成条件（只有 OP / owner 能看到）：每行一个，全部满足时自动完成。写法见示例里的注释。" }),
    editor.node,
    el("fieldset", { class: "jcoin-fieldset" }, el("legend", { text: "插件依赖表" }),
      el("p", { class: "muted small", text: "保存前会按条件和勾选的服务器检查：需要的插件装了没有、服务器连上没有。问题按来源分为“代币模组”（后台）、“任务设置”和“任务所需插件”（服务器）。" }),
      deps),
    check, message)));
  body.addEventListener("input", stale);
  body.addEventListener("change", stale);
  foot.append(
    el("button", { type: "button", class: "ghost", text: "放入示例", onclick: async () => {
      if (!editor.value.trim() || await confirmDialog("放入示例", "用示例替换编辑区里的条件？", { ok: "替换" })) editor.setValue(data.example);
    } }),
    el("button", { type: "button", class: "ghost", text: "放入命令示例", onclick: async () => {
      if (!commands.value.trim() || await confirmDialog("放入命令示例", "用示例替换奖励命令？", { ok: "替换" })) commands.setValue(data.exampleCommands);
    } }),
    el("button", { type: "button", class: "ghost", text: "检查写法", onclick: async () => {
      const result = await call("POST", "validate", { conditions: editor.value, commands: commands.value, dates: dates.value })
        .catch((e) => ({ ok: false, error: e.message }));
      check.className = result.ok ? "muted small" : "error";
      check.textContent = result.ok ? `写法正确：${result.conditions.join("；")}。进度：${result.progress}，起始值：${result.start}` +
        (result.servers.length ? `；只在 ${result.servers.join("、")} 检查` : "") + `；奖励命令 ${result.commands} 条` : result.error;
    } }),
    el("button", { type: "button", class: "ghost", text: "检查依赖", onclick: () => review(payloadNow()) }),
    el("button", { type: "button", class: "ghost", text: "取消", onclick: close }),
    saveButton);
  review(payloadNow());

  async function review(payload) {
    const result = await call("POST", "tasks/check", payload).catch((e) => ({ error: e.message }));
    deps.replaceChildren(result.health ? healthNode(result.health) : el("p", { class: "error small", text: result.error || "检查失败" }));
    return result.health;
  }
  function payloadNow() {
    return { name: name.value, tag: tag.value ? Number(tag.value) : null,
      period: period.value === "hours" ? `hours:${Math.floor(Number(hours.value))}` : period.value,
      reward: Math.trunc(Number(reward.value)), rewardHidden: hidden.checked, enabled: enabled.checked,
      description: description.value, conditions: editor.value,
      servers: serverBoxes.map((label) => label.querySelector("input")).filter((b) => b.checked).map((b) => b.value),
      dates: dates.value, commands: commands.value, commandServer: commandServer.value, commandOnline: commandOnline.checked };
  }
}

function renderAdmin(data, { reload } = {}) {
  const root = el("div", { class: "jcoin jcoin-admin" });
  const refresh = () => { if (reload) reload(); };
  const parts = { settings: "设置", balances: "余额", tasks: "任务与标签", ledger: "收支记录" };
  const content = el("div");
  const nav = el("div", { class: "chips" });
  function show(part) {
    adminPart = part;
    nav.replaceChildren(...Object.entries(parts).map(([key, label]) => el("button", { type: "button",
      class: "chip" + (adminPart === key ? " active" : ""), text: label, onclick: () => show(key) })));
    content.replaceChildren(({ settings, balances, tasks, ledger })[part]());
  }

  function settings() {
    const coin = el("input", { maxlength: "16", value: data.coin, "aria-label": "代币名称" });
    const tax = el("input", { type: "number", min: "0", max: "100", step: "0.01", value: String(data.taxPercent), style: "width:7em" });
    const message = el("p", { class: "muted small", role: "status" });
    const servers = el("table", {}, el("tr", {}, el("th", { text: "服务器" }), el("th", { text: "任务检测 / 变量" })),
      ...data.servers.map((s) => el("tr", { class: s.online === false ? "muted" : "" }, el("td", { text: s.name }),
        el("td", { class: s.error ? "error" : s.supported ? "" : "muted", text: s.online === false
          ? "离线：恢复连接后继续检测" + (s.lastSeen ? `（上次连接 ${time(Date.parse(s.lastSeen))}）` : "")
          : s.error || (s.supported ? "支持" : "插件版本过旧（需要 2.0.0-alpha.2+）") }))));
    return el("div", { class: "stack" },
      el("label", { class: "row" }, "代币名称", coin),
      el("label", { class: "row" }, "转账税率 %", tax),
      el("p", { class: "muted small", text: "税从转账金额里扣（向下取整），被扣掉的代币直接销毁。游戏内变量：%jcoin_value% 余额、%jcoin_top% 排名（管理员不参与排名）、%jcoin_name% 代币名称、%jcoin_top_1_name% / %jcoin_top_1_value% 第 1 名（1–10）。" }),
      el("div", { class: "row gap" }, el("button", { type: "button", text: "保存", onclick: async () => {
        try {
          const result = await call("PUT", "settings", { coin: coin.value, taxPercent: Number(tax.value) });
          Object.assign(data, result);
          message.textContent = "已保存，游戏内变量随即更新。";
        } catch (error) { message.textContent = error.message; }
      } })), message,
      el("h3", { text: "服务器" }), data.servers.length ? servers : el("p", { class: "muted small", text: "没有服务器（需要 module_MCserver）。" }),
      el("div", { class: "row gap" },
        el("span", { class: "muted small", text: data.lastCheck ? `上次检测 ${time(data.lastCheck)}` : "还没有检测过" }),
        el("button", { type: "button", class: "ghost small", text: "立即检测", onclick: async (event) => {
          event.target.disabled = true;
          try {
            const result = await call("POST", "check");
            alertDialog(result.completed.length ? `完成了 ${result.completed.length} 个任务：\n` + result.completed.map((c) => `${c.player}：${c.task}`).join("\n") : "检测完成，没有新完成的任务。");
            refresh();
          } catch (error) { errorDialog(error); event.target.disabled = false; }
        } })),
      data.admins.length ? el("p", { class: "muted small", text: `不参与排名的管理员：${data.admins.join("、")}` }) : null);
  }

  function balances() {
    const search = el("input", { type: "search", placeholder: "搜索玩家", class: "lb-search" });
    const table = el("table");
    const fill = (rows) => table.replaceChildren(el("tr", {}, el("th", { text: "玩家" }), el("th", { text: `余额（${data.coin}）` }), el("th", {})),
      ...rows.map((b) => el("tr", {}, el("td", { text: b.name }), el("td", { text: String(b.balance) }),
        el("td", {}, el("button", { type: "button", class: "ghost small", text: "修改", onclick: () => balanceDialog(b.name, data.coin, refresh) })))));
    fill(data.balances);
    search.addEventListener("input", async () => {
      try { fill((await call("GET", `balances?q=${encodeURIComponent(search.value.trim())}`)).balances); } catch { /* keep the list */ }
    });
    return el("div", {}, el("div", { class: "row gap wrap" }, search,
      el("button", { type: "button", class: "small", text: "修改玩家的代币", onclick: () => balanceDialog("", data.coin, refresh) })), table);
  }

  function tasks() {
    const tree = tagTree(data.tags);
    const tagList = el("ul", { class: "css-list jcoin-tags" }, ...tree.map((t) => el("li", { style: `margin-left:${t.depth * 18}px` },
      el("span", {}, el("strong", { text: t.name }), el("span", { class: "muted small", text: ` · ${data.tasks.filter((x) => x.tag === t.id).length} 个任务` })),
      el("span", { class: "skin-actions" },
        el("button", { type: "button", class: "ghost small", text: "＋下级", onclick: async () => {
          const name = await promptDialog("新建标签", `在“${t.name}”下新建标签：`, { ok: "新建" });
          if (name) { await call("POST", "tags", { name, parent: t.id }).catch(errorDialog); refresh(); }
        } }),
        el("button", { type: "button", class: "ghost small", text: "重命名", onclick: async () => {
          const name = await promptDialog("重命名标签", "新的标签名：", { value: t.name, ok: "改名" });
          if (name && name !== t.name) { await call("PATCH", `tags/${t.id}`, { name }).catch(errorDialog); refresh(); }
        } }),
        el("button", { type: "button", class: "ghost small danger", text: "删除", onclick: async () => {
          if (!(await confirmDialog("删除标签", `删除标签“${t.name}”？（只能删除空标签）`, { ok: "删除", danger: true }))) return;
          await call("DELETE", `tags/${t.id}`).catch(errorDialog); refresh();
        } })))));
    const paths = new Map(tree.map((t) => [t.id, t.name]));
    const taskList = el("ul", { class: "css-list" }, ...data.tasks.map((task) => el("li", { class: task.enabled ? "" : "pending" },
      el("div", { class: "css-entry" },
        el("div", { class: "css-entry-title" }, el("strong", { text: task.name }),
          el("span", { class: "badge", text: paths.get(task.tag) || "不分类" }), el("span", { class: "badge", text: task.periodName }),
          el("span", { class: "badge " + (task.reward < 0 ? "warn" : "owner"), text: `${signed(task.reward)}${task.rewardHidden ? "（隐藏）" : ""}` }),
          task.enabled ? null : el("span", { class: "badge warn", text: "未启用" }),
          task.error ? el("span", { class: "badge warn", text: "条件有误" }) : null,
          task.dates ? el("span", { class: "badge", title: task.dates, text: "限时" }) : null,
          task.servers && task.servers.length ? el("span", { class: "badge", title: task.servers.join(" / "),
            text: task.servers.map((id) => (data.website && id === data.website.id ? "网站"
              : (data.servers.find((s) => s.id === id) || {}).name || id)).join(" / ") }) : null,
          task.commands && task.commands.trim() ? el("span", { class: "badge", text: "奖励命令" }) : null,
          task.enabled && task.health && task.health.state !== "ok" && !task.error
            ? el("span", { class: "badge " + (STATE_CLASS[task.health.state] || ""), text: task.health.label }) : null),
        el("div", { class: task.error ? "error small" : "muted small", text: task.error || `${task.updatedBy} · ${time(task.updated)}` }),
        task.enabled && task.health && task.health.issues.length && !task.error ? el("details", { class: "jcoin-health-details" },
          el("summary", { class: "small", text: `依赖检查：${task.health.issues.length} 个问题` }), healthNode(task.health)) : null),
      el("span", { class: "skin-actions" },
        el("button", { type: "button", class: "ghost small", text: "编辑", onclick: () => taskDialog(data, task, refresh) }),
        el("button", { type: "button", class: "ghost small", text: task.enabled ? "停用" : "启用", disabled: task.error && !task.enabled ? "" : null,
          onclick: async () => {
            await call("PUT", `tasks/${task.id}`, { ...task, enabled: !task.enabled }).catch(errorDialog);
            refresh();
          } }),
        el("button", { type: "button", class: "ghost small danger", text: "删除", onclick: async () => {
          if (!(await confirmDialog("删除任务", `删除任务“${task.name}”？完成历史会保留。`, { ok: "删除", danger: true }))) return;
          await call("DELETE", `tasks/${task.id}`).catch(errorDialog); refresh();
        } })))));
    return el("div", {},
      el("h3", { text: "标签" }), tagList,
      el("button", { type: "button", class: "ghost small", text: "＋ 新建顶级标签", onclick: async () => {
        const name = await promptDialog("新建标签", "标签名：", { ok: "新建" });
        if (name) { await call("POST", "tags", { name, parent: null }).catch(errorDialog); refresh(); }
      } }),
      el("h3", { text: "任务", style: "margin-top:12px" }),
      el("p", { class: "muted small", text: "自带的示例任务默认不启用，按服务器实际情况修改条件后再启用。" }),
      taskList, el("button", { type: "button", class: "small", text: "新建任务", onclick: () => taskDialog(data, null, refresh) }),
      data.pending && data.pending.length ? el("div", {},
        el("h3", { text: "等待执行的奖励命令", style: "margin-top:12px" }),
        el("p", { class: "muted small", text: "玩家不在线（且设置了等上线）或服务器没连上时先存着，下次检测时再发；30 天后丢弃。" }),
        el("table", { class: "jcoin-ledger" },
          el("tr", {}, el("th", { text: "时间" }), el("th", { text: "玩家" }), el("th", { text: "任务" }), el("th", { text: "服务器" }), el("th", { text: "原因" })),
          ...data.pending.map((p) => el("tr", {}, el("td", { class: "nowrap", text: time(p.created) }), el("td", { text: p.player }),
            el("td", { text: p.task }), el("td", { text: p.server }), el("td", { class: "muted small", text: p.error }))))) : null);
  }

  function ledger() {
    const who = el("input", { placeholder: "只看某个玩家", maxlength: "32" });
    const more = (total, shown) => moreButton(total, shown, () => {
      const name = who.value.trim();
      pagedDialog(name ? `${name} 的收支记录` : "全部收支记录", {
        load: (page, size) => call("GET", `ledger?page=${page}&size=${size}${name ? `&name=${encodeURIComponent(name)}` : ""}`),
        render: (rows) => ledgerTable(rows, true) });
    }) || "";
    const box = el("div", {}, ledgerTable(data.ledger, true), more(data.ledgerTotal, data.ledger.length));
    who.addEventListener("change", async () => {
      try {
        const result = await call("GET", `ledger?name=${encodeURIComponent(who.value.trim())}`);
        box.replaceChildren(ledgerTable(result.ledger, true), more(result.total, result.ledger.length));
      } catch (error) { errorDialog(error); }
    });
    return el("div", {}, who, box);
  }

  root.append(nav, content);
  show(adminPart);
  return root;
}

export const RENDERERS = { jcoin_coins: renderCoins, jcoin_tasks: renderTasks, jcoin_admin: renderAdmin };
