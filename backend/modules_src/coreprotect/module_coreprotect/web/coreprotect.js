// CoreProtect 记录（module_coreprotect）：查询方块记录，按同样的条件回滚 / 恢复。
"use strict";
import { api, confirmDialog, el, errorDialog, serverTabs, time } from "/assets/js/core.js";
import { t } from "/assets/js/i18n.js";

const BASE = "/api/ext/coreprotect/";
const TIMES = [["10 分钟", 600], ["1 小时", 3600], ["6 小时", 21600], ["1 天", 86400], ["3 天", 259200], ["7 天", 604800], ["30 天", 2592000], ["365 天", 31536000]];
const ACTIONS = { break: "破坏", place: "放置", interact: "交互", kill: "击杀" };

let stylesheet = null;
function ensureStyle() {
  if (stylesheet) return;
  stylesheet = el("link", { rel: "stylesheet", href: "/ext/coreprotect/coreprotect.css" });
  document.head.append(stylesheet);
}

function renderLookup(data) {
  ensureStyle();
  if (!data.servers.length) return el("p", { class: "muted", text: "没有你是 OP、并且装有 CoreProtect 的服务器。" });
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
    const timeSelect = el("select", {}, ...TIMES.map(([label, seconds]) => el("option", { value: String(seconds), text: label, selected: seconds === 86400 ? "" : null })));
    const users = el("input", { type: "text", placeholder: "玩家（逗号分隔，可留空；#tnt、#fire 等是 CoreProtect 的特殊来源）" });
    const blocks = el("input", { type: "text", placeholder: "方块（逗号分隔，例如 diamond_ore, chest，可留空）" });
    const exclude = el("input", { type: "text", placeholder: "排除的方块（可留空）" });
    const checks = Object.entries(ACTIONS).map(([key, label]) => {
      const box = el("input", { type: "checkbox", value: key });
      return [box, el("label", { class: "cp-check" }, box, ` ${label}`)];
    });
    const world = el("select", {}, ...info.worlds.map((w) => el("option", { value: w, text: w })));
    const coords = ["x", "y", "z"].map((axis) => el("input", { type: "number", class: "cp-coord", placeholder: axis, value: axis === "y" ? "64" : "" }));
    const radius = el("input", { type: "number", min: "0", max: String(data.maxRadius), value: "0", class: "cp-coord", title: "0 = 不限位置" });
    const here = el("button", { type: "button", class: "ghost small", text: "用我在游戏里的位置", onclick: async () => {
      try {
        const fresh = await api("GET", BASE + `info?server=${encodeURIComponent(server.id)}`);
        if (!fresh.position) { status.textContent = "你现在不在这台服务器上"; return; }
        world.value = fresh.position.world;
        coords[0].value = fresh.position.x; coords[1].value = fresh.position.y; coords[2].value = fresh.position.z;
        if (radius.value === "0") radius.value = "10";
      } catch (error) { errorDialog(error); }
    } });
    if (info.position) {
      world.value = info.position.world;
      coords[0].value = info.position.x; coords[1].value = info.position.y; coords[2].value = info.position.z;
    }
    const status = el("p", { class: "muted small", role: "status" });
    const table = el("div", { class: "cp-results" });
    let page = 0;
    const filter = () => {
      const result = {
        server: server.id, time: Number(timeSelect.value), users: users.value, blocks: blocks.value, excludeBlocks: exclude.value,
        actions: checks.filter(([box]) => box.checked).map(([box]) => box.value), radius: Number(radius.value || 0),
      };
      if (result.radius > 0) Object.assign(result, { world: world.value, x: Number(coords[0].value), y: Number(coords[1].value || 64), z: Number(coords[2].value) });
      return result;
    };
    const describe = (f) => [
      timeSelect.selectedOptions[0].textContent,
      f.users ? `玩家 ${f.users}` : "所有玩家",
      f.radius ? `${f.world} (${f.x}, ${f.y}, ${f.z}) 半径 ${f.radius}` : "所有位置",
      f.blocks ? `方块 ${f.blocks}` : "", f.excludeBlocks ? `排除 ${f.excludeBlocks}` : "",
      f.actions.length ? f.actions.map((a) => t(ACTIONS[a])).join(", ") : "所有操作",
    ].filter(Boolean).map(t).join(" · ");
    async function lookup(to = 0) {
      page = to;
      status.textContent = "查询中…";
      try {
        const result = await api("POST", BASE + "lookup", { ...filter(), page });
        status.textContent = result.rows.length ? `第 ${page + 1} 页` : (page ? "没有更多记录" : "没有符合条件的记录");
        table.replaceChildren(
          result.rows.length ? el("table", { class: "cp-table" },
            el("thead", {}, el("tr", {}, ...["时间", "玩家", "操作", "方块", "位置", ""].map((h) => el("th", { text: h })))),
            el("tbody", {}, ...result.rows.map((row) => el("tr", { class: row.rolledBack ? "cp-rolled" : "" },
              el("td", { text: time(row.time) }), el("td", { text: row.player }),
              el("td", { text: ACTIONS[row.action] || row.action }), el("td", { text: row.block.replace(/^minecraft:/, "") }),
              el("td", { text: `${row.world} ${row.x}, ${row.y}, ${row.z}` }),
              el("td", { class: "muted small", text: row.rolledBack ? "已回滚" : "" }))))) : el("span"),
          el("div", { class: "cp-pages" },
            el("button", { type: "button", class: "ghost small", text: "上一页", disabled: page ? null : "", onclick: () => lookup(page - 1) }),
            el("button", { type: "button", class: "ghost small", text: "下一页", disabled: result.more ? null : "", onclick: () => lookup(page + 1) })));
      } catch (error) { status.textContent = error.message; }
    }
    async function change(kind) {
      const f = filter();
      const rollback = kind === "rollback";
      if (!f.users.trim() && !f.radius) { status.textContent = "回滚 / 恢复必须填玩家或半径"; return; }
      const text = (rollback ? `在 ${server.name} 上回滚：${describe(f)}。` : `在 ${server.name} 上恢复：${describe(f)}。`)
        + "\n\n这会直接改动世界，并记进敏感操作记录。建议先点“查询”确认范围。";
      if (!await confirmDialog(rollback ? "CoreProtect 回滚" : "CoreProtect 恢复", text, { ok: rollback ? "回滚" : "恢复", danger: rollback })) return;
      status.textContent = rollback ? "回滚中…（范围大时可能要几分钟）" : "恢复中…（范围大时可能要几分钟）";
      try {
        const result = await api("POST", BASE + kind, f);
        if (rights.lookup) await lookup(0);
        status.textContent = rollback ? `回滚完成：${result.changed} 处` : `恢复完成：${result.changed} 处`;
      } catch (error) { status.textContent = error.message; }
    }
    const row = (label, ...nodes) => el("div", { class: "cp-row" }, el("span", { class: "cp-label", text: label }), ...nodes);
    return el("div", { class: "cp-form" },
      row("时间", timeSelect, el("span", { class: "muted small", text: `CoreProtect ${info.version}` })),
      row("玩家", users),
      row("方块", blocks), row("排除", exclude),
      row("操作", ...checks.map(([, label]) => label)),
      row("位置", world, ...coords, el("span", { class: "small", text: "半径" }), radius, here),
      el("div", { class: "cp-buttons" },
        rights.lookup ? el("button", { type: "button", text: "查询", onclick: () => lookup(0) }) : el("span", { class: "muted small", text: "你没有 coreprotect.lookup 权限" }),
        rights.rollback ? el("button", { type: "button", class: "danger", text: "回滚", onclick: () => change("rollback") }) : null,
        rights.restore ? el("button", { type: "button", class: "ghost", text: "恢复", onclick: () => change("restore") }) : null),
      el("p", { class: "muted small", text: `回滚 / 恢复必须填玩家或半径，最多 ${data.maxChangeDays} 天、半径 ${data.maxRadius} 格。权限按你在这台服务器上的 coreprotect.lookup / rollback / restore（不在线时按是否 OP）；已提权的 owner 不受限。` }),
      status, table);
  }
}

export const RENDERERS = { coreprotect_lookup: renderLookup };
