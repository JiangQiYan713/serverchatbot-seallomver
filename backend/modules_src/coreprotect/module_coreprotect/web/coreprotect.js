// CoreProtect 记录（module_coreprotect）：按 CoreProtect 的 a: 类型查询记录，方块 / 击杀记录按同样的条件回滚 / 恢复。
// 1.1.0-beta.1：所有类型（聊天、命令、容器、物品、背包、登录、告示牌、改名……），每一项标出必填 / 可选，
// 玩家名像背包查询那样从在线 / 来过的玩家里自动补全，并给出等同的 /co 命令。
"use strict";
import * as core from "/assets/js/core.js";
import { api, confirmDialog, el, errorDialog, openDialog, serverTabs, time } from "/assets/js/core.js";
import { t } from "/assets/js/i18n.js";

const BASE = "/api/ext/coreprotect/";
const TIMES = [["10 分钟", 600], ["1 小时", 3600], ["6 小时", 21600], ["1 天", 86400], ["3 天", 259200], ["7 天", 604800], ["30 天", 2592000], ["365 天", 31536000]];
const UNITS = [["秒", 1, "s"], ["分钟", 60, "m"], ["小时", 3600, "h"], ["天", 86400, "d"], ["周", 604800, "w"]];
// CoreProtect 记下的非玩家来源
const SOURCES = ["#tnt", "#creeper", "#fire", "#lava", "#water", "#piston", "#dispenser", "#explosion", "#enderman", "#wither", "#natural"];
// CoreProtect 结果里的操作名
const ACTION_WORDS = {
  break: "破坏", place: "放置", click: "交互", interact: "交互", kill: "击杀", spawn: "生成", remove: "取出", add: "放入",
  drop: "丢出", pickup: "捡起", withdraw: "取出", deposit: "放入", throw: "投掷", shoot: "射出", destroy: "销毁", create: "制作",
  sell: "卖出", buy: "买入", login: "登录", logout: "退出", edit: "编辑", chat: "聊天", command: "命令", username: "改名",
  sign: "告示牌", session: "会话",
};
// a: 名（游戏里 /co lookup 的写法）
const CO_ACTION = { block: "block", click: "click", kill: "kill", container: "container", item: "item", inventory: "inventory",
  chat: "chat", command: "command", session: "session", sign: "sign", username: "username" };
const CO_SUB = { "block:break": "-block", "block:place": "+block", "container:add": "+container", "container:remove": "-container",
  "session:login": "+session", "session:logout": "-session", "item:drop": "-item", "item:pickup": "+item",
  "inventory:drop": "-inventory", "inventory:pickup": "+inventory" };

let stylesheet = null;
function ensureStyle() {
  if (stylesheet) return;
  stylesheet = el("link", { rel: "stylesheet", href: "/ext/coreprotect/coreprotect.css" });
  document.head.append(stylesheet);
}

let listCount = 0;
/** A list of names / texts as chips: type, Enter (or comma for names) adds; the pending text counts too. */
function tokenInput({ placeholder, suggestions = [], names = true, max = 20 }) {
  const id = `cp-list-${++listCount}`;
  const values = [];
  const chips = el("span", { class: "cp-tokens" });
  const input = el("input", { type: "text", placeholder, list: suggestions.length ? id : null, autocomplete: "off", maxlength: names ? "17" : "100" });
  const datalist = suggestions.length ? el("datalist", { id }, ...suggestions.map((s) => el("option", { value: s }))) : null;
  const changed = [];
  const draw = () => {
    chips.replaceChildren(...values.map((v, i) => el("span", { class: "chip cp-token" }, v,
      el("button", { type: "button", class: "cp-token-x", title: t("去掉"), "aria-label": `${t("去掉")} ${v}`, text: "×",
        onclick: () => { values.splice(i, 1); draw(); } }))));
    changed.forEach((f) => f());
  };
  const add = (raw) => {
    const parts = names ? raw.split(/[,，\s]+/) : [raw];
    for (const part of parts.map((p) => p.trim()).filter(Boolean)) {
      if (values.length >= max) break;
      if (!values.some((v) => v.toLowerCase() === part.toLowerCase())) values.push(part);
    }
    draw();
  };
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || (names && (e.key === "," || e.key === " "))) {
      e.preventDefault();
      if (input.value.trim()) { add(input.value); input.value = ""; }
    } else if (e.key === "Backspace" && !input.value && values.length) { values.pop(); draw(); }
  });
  // picking a suggestion from the list adds it at once
  input.addEventListener("input", (e) => {
    const picked = !e.inputType || e.inputType === "insertReplacementText";
    if (names && picked && suggestions.some((s) => s === input.value)) { add(input.value); input.value = ""; }
    changed.forEach((f) => f());
  });
  input.addEventListener("blur", () => { if (input.value.trim()) { add(input.value); input.value = ""; } });
  return {
    node: el("span", { class: "cp-token-box" }, chips, input, datalist),
    values: () => [...values, ...(input.value.trim() ? (names ? input.value.split(/[,，\s]+/) : [input.value]).map((v) => v.trim()).filter(Boolean) : [])],
    add, clear: () => { values.length = 0; input.value = ""; draw(); },
    onChange: (f) => changed.push(f),
  };
}

function duration(seconds) {
  for (const [, size, unit] of [...UNITS].reverse()) if (seconds % size === 0) return `${seconds / size}${unit}`;
  return `${seconds}s`;
}

function renderLookup(data) {
  ensureStyle();
  if (!data.servers.length) return el("p", { class: "muted", text: "没有你是 OP、并且装有 CoreProtect 的服务器。" });
  const KINDS = data.kinds || { block: { label: "方块破坏 / 放置", actions: { break: "破坏", place: "放置" }, filter: "materials", location: true, change: true } };
  const body = el("div", { class: "cp-body" });
  const tabs = serverTabs(data.servers.map((s) => ({ ...s, disabled: s.supported ? "" : "插件需要 2.12.0-beta.14+" })),
    (server) => open(server), { prefKey: "coreprotect-server" });
  async function open(server) {
    body.replaceChildren(el("p", { class: "muted", text: "读取 CoreProtect…" }));
    let info;
    try { info = await api("GET", BASE + `info?server=${encodeURIComponent(server.id)}`); } catch (error) { body.replaceChildren(el("p", { class: "error", text: error.message })); return; }
    if (!info.installed || !info.enabled) { body.replaceChildren(el("p", { class: "error", text: info.installed ? "CoreProtect 没有启用（或 config.yml 的 api-enabled 是 false）" : "这台服务器没有安装 CoreProtect" })); return; }
    body.replaceChildren(form(server, info));
  }
  return el("div", { class: "cp" }, tabs.node, body);

  function form(server, info) {
    const rights = info.rights || {};
    const usable = new Set(info.kinds || data.legacyKinds || ["block"]);
    const changeKinds = new Set(info.changeKinds || ["block", "kill"]);
    const players = info.players || { online: [], known: [] };
    const nameSuggestions = [...new Set([...(players.online || []), ...(players.known || []), ...SOURCES])];

    // ---- fields
    const kind = el("select", { "aria-label": t("记录类型") }, ...Object.entries(KINDS).map(([key, k]) => el("option", {
      value: key, disabled: usable.has(key) ? null : "",
      text: usable.has(key) ? k.label : `${k.label}（${info.oldPlugin ? "需要插件 2.12.0-beta.16+" : "需要 CoreProtect CE 23+"}）`,
    })));
    const timeSelect = el("select", { "aria-label": t("时间范围") }, ...TIMES.map(([label, seconds]) => el("option", { value: String(seconds), text: label, selected: seconds === 86400 ? "" : null })),
      el("option", { value: "custom", text: "自定义…" }));
    const customAmount = el("input", { type: "number", min: "1", value: "2", class: "cp-coord", "aria-label": t("时长") });
    const customUnit = el("select", { "aria-label": t("单位") }, ...UNITS.map(([label, size]) => el("option", { value: String(size), text: label, selected: size === 3600 ? "" : null })));
    const custom = el("span", { class: "cp-inline", hidden: "" }, customAmount, customUnit);
    const users = tokenInput({ placeholder: "输入玩家名自动补全，回车添加", suggestions: nameSuggestions });
    const quick = el("span", { class: "chips cp-quick" },
      data.me ? el("button", { type: "button", class: "chip", text: `我（${data.me}）`, onclick: () => users.add(data.me) }) : null,
      ...(players.online || []).filter((n) => n.toLowerCase() !== String(data.me || "").toLowerCase()).slice(0, 12)
        .map((n) => el("button", { type: "button", class: "chip", title: t("在线"), text: n, onclick: () => users.add(n) })));
    const excludeUsers = tokenInput({ placeholder: "例如 #tnt、某个玩家", suggestions: nameSuggestions });
    const include = tokenInput({ placeholder: "", max: 50 });
    const exclude = tokenInput({ placeholder: "", max: 50 });
    const textStarts = tokenInput({ placeholder: "例如 /give（至少 3 个字，回车添加）", names: false, max: 10 });
    const textNotStarts = tokenInput({ placeholder: "排除这样开头的（可留空）", names: false, max: 10 });
    const actionBox = el("span", { class: "cp-inline" });
    let checks = [];
    const where = el("select", { "aria-label": t("位置") },
      el("option", { value: "any", text: "不限位置" }), el("option", { value: "world", text: "整个世界" }), el("option", { value: "radius", text: "坐标 + 半径" }));
    const world = el("select", { "aria-label": t("世界") }, ...info.worlds.map((w) => el("option", { value: w, text: w })));
    const coords = ["x", "y", "z"].map((axis) => el("input", { type: "number", class: "cp-coord", placeholder: `${axis}（必填）`, "aria-label": axis }));
    const radius = el("input", { type: "number", min: "1", max: String(data.maxRadius), value: "10", class: "cp-coord", "aria-label": t("半径") });
    const fill = (position) => {
      world.value = position.world;
      coords[0].value = position.x; coords[1].value = position.y; coords[2].value = position.z;
    };
    const here = el("button", { type: "button", class: "ghost small", text: "用我在游戏里的位置", onclick: async () => {
      try {
        const fresh = await api("GET", BASE + `info?server=${encodeURIComponent(server.id)}`);
        if (!fresh.position) { status.textContent = t("你现在不在这台服务器上"); return; }
        fill(fresh.position);
        if (where.value === "any") where.value = "radius";
        update();
      } catch (error) { errorDialog(error); }
    } });
    if (info.position) fill(info.position);
    const radiusBox = el("span", { class: "cp-inline" }, ...coords, el("span", { class: "small", text: "半径" }), radius, here);

    const status = el("p", { class: "muted small", role: "status" });
    const command = el("code", { class: "cp-command" });
    // 1.1.0-beta.3：结果表格在“查看结果”弹窗里（组件里只显示一行状态），手机上每条记录是一张卡片
    let view = null;
    let last = null;
    const again = el("button", { type: "button", class: "ghost small", text: "再次打开结果", hidden: "", onclick: () => showResults() });

    // ---- rows, each with 必填 / 可选
    const need = (required) => el("span", { class: required ? "cp-need" : "cp-may", text: required ? "必填" : "可选" });
    const row = (label, tag, ...nodes) => {
      const badge = el("span");
      const node = el("div", { class: "cp-row" }, el("span", { class: "cp-label" }, el("span", { text: label }), badge), ...nodes);
      const set = (required, hint) => { badge.replaceChildren(need(required)); if (hint !== undefined) node.title = hint; };
      set(tag);
      return { node, set, show: (on) => { node.hidden = !on; } };
    };
    const rows = {
      kind: row("类型", true, kind),
      time: row("时间", true, timeSelect, custom, el("span", { class: "muted small", text: `CoreProtect ${info.version}` })),
      actions: row("操作", false, actionBox, el("span", { class: "muted small", text: "不选 = 全部" })),
      users: row("玩家", false, users.node, quick),
      excludeUsers: row("排除玩家", false, excludeUsers.node),
      include: row("包含", false, include.node),
      exclude: row("排除", false, exclude.node),
      textStarts: row("开头是", false, textStarts.node),
      textNotStarts: row("开头不是", false, textNotStarts.node),
      where: row("位置", false, where, world, radiusBox),
    };

    const current = () => KINDS[kind.value] || KINDS.block;
    const seconds = () => (timeSelect.value === "custom"
      ? Math.round(Number(customAmount.value || 0) * Number(customUnit.value)) : Number(timeSelect.value));
    function update() {
      const k = current();
      custom.hidden = timeSelect.value !== "custom";
      const entries = Object.entries(k.actions || {});
      const ticked = new Set(checks.filter(([box]) => box.checked).map(([box]) => box.value));
      checks = entries.map(([key, label]) => {
        const box = el("input", { type: "checkbox", value: key, checked: ticked.has(key) ? "" : null, onchange: preview });
        return [box, el("label", { class: "cp-check" }, box, ` ${label}`)];
      });
      actionBox.replaceChildren(...checks.map(([, label]) => label));
      rows.actions.show(entries.length > 0);
      rows.users.set(Boolean(k.needs_user), k.needs_user ? t("改名记录按玩家查，必须填") : t("不填 = 所有玩家；回滚 / 恢复时玩家和半径至少填一个"));
      const things = k.filter === "entities" ? "实体（例如 zombie、villager）" : k.filter === "materials" ? (kind.value === "block" || kind.value === "click" ? "方块（例如 diamond_ore、chest）" : "物品（例如 diamond、elytra）") : "";
      rows.include.show(Boolean(k.filter)); rows.exclude.show(Boolean(k.filter));
      include.node.querySelector("input").placeholder = things ? t(`${things}，回车添加`) : "";
      exclude.node.querySelector("input").placeholder = things ? t(things) : "";
      rows.textStarts.show(Boolean(k.text)); rows.textNotStarts.show(Boolean(k.text));
      rows.where.show(k.location !== false);
      const mode = where.value;
      world.hidden = mode === "any";
      radiusBox.hidden = mode !== "radius";
      rows.where.set(mode === "radius", mode === "radius" ? t("坐标和半径必填") : undefined);
      const canChange = changeKinds.has(kind.value) && k.change;
      rollbackButton.hidden = !rights.rollback || !canChange;
      restoreButton.hidden = !rights.restore || !canChange;
      changeNote.textContent = (rights.rollback || rights.restore) && !canChange
        ? t("这类记录不能在网页回滚 / 恢复（CoreProtect 的 API 只支持方块和击杀），请在游戏里用 /co rollback。") : "";
      preview();
    }

    const filter = () => {
      const k = current();
      const result = { server: server.id, kind: kind.value, time: seconds(), users: users.values(), excludeUsers: excludeUsers.values(),
        actions: checks.filter(([box]) => box.checked).map(([box]) => box.value) };
      if (k.filter) Object.assign(result, { include: include.values(), exclude: exclude.values() });
      if (k.text) Object.assign(result, { textStarts: textStarts.values(), textNotStarts: textNotStarts.values() });
      if (k.location !== false && where.value !== "any") result.world = world.value;
      if (k.location !== false && where.value === "radius") {
        Object.assign(result, { radius: Number(radius.value || 0) });
        coords.forEach((c, i) => { result["xyz"[i]] = c.value === "" ? null : Number(c.value); });
      }
      return result;
    };
    // the same check as the server, so the message comes before the request
    const problem = (f, changing) => {
      const k = current();
      if (!(f.time > 0)) return "时间必填";
      if (k.needs_user && !f.users.length) return `查${k.label}必须填玩家`;
      if (f.radius !== undefined) {
        if (!(f.radius >= 1 && f.radius <= data.maxRadius)) return `半径必填，1–${data.maxRadius} 格`;
        if (["x", "y", "z"].some((a) => f[a] === null || Number.isNaN(f[a]))) return "选了“坐标 + 半径”，x、y、z 都必填";
      }
      const short = [...(f.textStarts || []), ...(f.textNotStarts || [])].find((v) => [...v].length < 3);
      if (short) return `开头文字至少 3 个字：${short}`;
      if (changing) {
        if (!f.users.length && !f.radius) return "回滚 / 恢复必须填玩家或半径";
        if (f.world && !f.radius) return "回滚 / 恢复不能只按世界，请填半径";
        if (f.actions.includes("spawn")) return "生成记录不能回滚 / 恢复";
        if (f.time > data.maxChangeDays * 86400) return `网页上回滚 / 恢复最多 ${data.maxChangeDays} 天`;
      }
      return "";
    };
    function preview() {
      const f = filter();
      const k = current();
      const subs = f.actions.length ? f.actions.map((a) => CO_SUB[`${f.kind}:${a}`] || CO_ACTION[f.kind]) : [CO_ACTION[f.kind]];
      const parts = ["/co lookup", `a:${[...new Set(subs)].join(",")}`];
      if (f.users.length) parts.push(`u:${f.users.join(",")}`);
      if (f.time > 0) parts.push(`t:${duration(f.time)}`);
      if (f.radius) parts.push(`r:${f.radius}`); else if (f.world) parts.push(`r:#${f.world}`);
      if (k.filter && f.include.length) parts.push(`i:${f.include.join(",")}`);
      const excluded = [...(k.filter ? f.exclude : []), ...f.excludeUsers];
      if (excluded.length) parts.push(`e:${excluded.join(",")}`);
      command.textContent = parts.join(" ") + (f.radius ? t("（以填的坐标为中心）") : "");
    }

    const describe = (f) => [
      timeSelect.value === "custom" ? duration(f.time) : timeSelect.selectedOptions[0].textContent,
      current().label,
      f.users.length ? `玩家 ${f.users.join(", ")}` : "所有玩家",
      f.radius ? `${f.world} (${f.x}, ${f.y}, ${f.z}) 半径 ${f.radius}` : f.world ? `整个 ${f.world}` : "所有位置",
      f.include && f.include.length ? `包含 ${f.include.join(", ")}` : "", f.exclude && f.exclude.length ? `排除 ${f.exclude.join(", ")}` : "",
      f.actions.length ? f.actions.map((a) => current().actions[a]).join(", ") : "",
    ].filter(Boolean).map(t).join(" · ");

    const columns = (k, rowsData) => {
      const has = (key) => rowsData.some((r) => r[key] !== undefined && r[key] !== "");
      const cols = [["时间", (r) => time(r.time)], ["玩家", (r) => r.player]];
      if (k !== "chat" && k !== "command" && k !== "username" && k !== "sign") cols.push(["操作", (r) => ACTION_WORDS[r.transaction || r.action] || r.action]);
      if (has("target") || has("block")) cols.push([KINDS[k] && KINDS[k].filter === "entities" ? "实体" : (k === "block" || k === "click" ? "方块" : "物品"),
        (r) => String(r.target || r.block || "").replace(/^minecraft:/, "")]);
      if (has("amount")) cols.push(["数量", (r) => (r.amount === undefined ? "" : String(r.amount))]);
      if (has("text")) cols.push([k === "username" ? "用过的名字" : "内容", (r) => r.text || ""]);
      if (k !== "username") cols.push(["位置", (r) => (r.world ? `${r.world} ${r.x}, ${r.y}, ${r.z}` : "")]);
      return cols;
    };

    let page = 0;
    function showResults() {
      if (!last) return;
      const { result, k, f } = last;
      if (!view) view = openDialog(`CoreProtect 记录：${server.name}`, { wide: "xl", onClose: () => { view = null; } });
      const cols = columns(k, result.rows);
      view.tools.replaceChildren(el("p", { class: "muted small cp-dialog-filter", text: `${describe(f)} · 第 ${page + 1} 页` }));
      const shown = result.rows.length ? el("table", { class: "cp-table" },
        el("tr", {}, ...cols.map(([h]) => el("th", { text: h })), el("th", { text: "" })),
        ...result.rows.map((r) => el("tr", { class: r.rolledBack ? "cp-rolled" : "" },
          ...cols.map(([h, value]) => el("td", { class: h === "内容" ? "cp-text" : "", text: value(r) })),
          el("td", { class: "muted small", text: r.rolledBack ? "已回滚" : "" }))))
        : el("p", { class: "muted", text: page ? "没有更多记录" : "没有符合条件的记录" });
      if (core.cardTables) core.cardTables(shown);
      view.body.replaceChildren(shown);
      view.body.scrollTop = 0;
      view.foot.replaceChildren(el("div", { class: "row gap cp-pages" },
        el("button", { type: "button", class: "ghost small", text: "上一页", disabled: page ? null : "", onclick: () => lookup(page - 1) }),
        el("button", { type: "button", class: "ghost small", text: "下一页", disabled: result.more ? null : "", onclick: () => lookup(page + 1) }),
        el("span", { class: "muted small", text: `第 ${page + 1} 页${result.rows.length ? `，${result.rows.length} 条` : ""}` })));
    }
    async function lookup(to = 0) {
      const f = filter();
      const wrong = problem(f, false);
      if (wrong) { status.textContent = t(wrong); return; }
      page = to;
      status.textContent = t("查询中…");
      try {
        const result = await api("POST", BASE + "lookup", { ...f, page });
        last = { result, k: result.kind || f.kind, f };
        status.textContent = t(result.rows.length ? `第 ${page + 1} 页：${result.rows.length} 条${result.more ? "（还有更多）" : ""}` : (page ? "没有更多记录" : "没有符合条件的记录"));
        again.hidden = false;
        showResults();
      } catch (error) { status.textContent = error.message; }
    }
    async function change(which) {
      const f = filter();
      const rollback = which === "rollback";
      const wrong = problem(f, true);
      if (wrong) { status.textContent = t(wrong); return; }
      const text = (rollback ? `在 ${server.name} 上回滚：${describe(f)}。` : `在 ${server.name} 上恢复：${describe(f)}。`)
        + "\n\n这会直接改动世界，并记进敏感操作记录。建议先点“查看结果”确认范围。";
      if (!await confirmDialog(rollback ? "CoreProtect 回滚" : "CoreProtect 恢复", text, { ok: rollback ? "回滚" : "恢复", danger: rollback })) return;
      status.textContent = t(rollback ? "回滚中…（范围大时可能要几分钟）" : "恢复中…（范围大时可能要几分钟）");
      try {
        const result = await api("POST", BASE + which, f);
        if (rights.lookup && last) await lookup(0);
        status.textContent = t(rollback ? `回滚完成：${result.changed} 处` : `恢复完成：${result.changed} 处`);
      } catch (error) { status.textContent = error.message; }
    }

    const rollbackButton = el("button", { type: "button", class: "danger", text: "回滚", onclick: () => change("rollback") });
    const restoreButton = el("button", { type: "button", class: "ghost", text: "恢复", onclick: () => change("restore") });
    const changeNote = el("span", { class: "muted small" });
    for (const node of [kind, timeSelect, customAmount, customUnit, where, world, radius, ...coords]) node.addEventListener("change", update);
    for (const node of [customAmount, radius, ...coords]) node.addEventListener("input", preview);
    for (const tokens of [users, excludeUsers, include, exclude, textStarts, textNotStarts]) tokens.onChange(preview);
    const result = el("div", { class: "cp-form" },
      ...Object.values(rows).map((r) => r.node),
      el("div", { class: "cp-row" }, el("span", { class: "cp-label", text: "等同于" }), command),
      el("div", { class: "cp-buttons" },
        rights.lookup ? el("button", { type: "button", text: "查看结果", title: "按上面的条件查询，结果在弹窗里", onclick: () => lookup(0) }) : el("span", { class: "muted small", text: "你没有 coreprotect.lookup 权限" }),
        rollbackButton, restoreButton, changeNote),
      el("p", { class: "muted small", text: `必填：类型、时间；改名记录要填玩家；选了“坐标 + 半径”要填 x、y、z 和半径。回滚 / 恢复只支持方块和击杀记录，必须填玩家或半径，最多 ${data.maxChangeDays} 天、半径 ${data.maxRadius} 格。权限按你在这台服务器上的 coreprotect.lookup / rollback / restore（不在线时按是否 OP）；已提权的 owner 不受限。` }),
      info.oldPlugin ? el("p", { class: "muted small", text: "这台服务器的插件早于 2.12.0-beta.16，只能查方块、交互和击杀记录。" }) : null,
      el("div", { class: "row gap wrap cp-status" }, status, again));
    update();
    return result;
  }
}

export const RENDERERS = { coreprotect_lookup: renderLookup };
