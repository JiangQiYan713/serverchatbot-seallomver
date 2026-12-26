// 账号安全（玩家）：修改自己的 AuthMe 密码、与自己相关的敏感操作记录。
// 管理员（OP / owner）：修改任意玩家的密码。
// 敏感操作记录（OP / owner，2.0 起从“管理员”组件分出来）：全部记录，只有 owner 能删除。
"use strict";
import { api, confirmDialog, el, errorDialog, moreButton, pagedDialog } from "../core.js";

function auditTable(entries, selectable) {
  const table = el("table", { class: "audit" }, el("tr", {},
    selectable ? el("th", {}) : null, el("th", { text: "时间" }), el("th", { text: "操作" }),
    el("th", { text: "操作者" }), el("th", { text: "对象" }), el("th", { text: "结果" })));
  for (const entry of entries) {
    const when = new Date(entry.at * 1000).toLocaleString([], { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
    table.append(el("tr", { title: JSON.stringify(entry.detail) + (entry.ip ? ` · ${entry.ip}` : "") },
      selectable ? el("td", {}, el("input", { type: "checkbox", value: String(entry.id) })) : null,
      el("td", { class: "nowrap", text: when }), el("td", { text: entry.label }),
      el("td", { text: entry.actor }), el("td", { text: entry.target || entry.detail?.player || "—" }),
      el("td", {}, el("span", { class: entry.ok ? "yes" : "no", text: entry.ok ? "成功" : "失败" }))));
  }
  if (!entries.length) table.append(el("tr", {}, el("td", { colspan: "6", class: "muted", text: "没有记录" })));
  return table;
}

function passwordForm(fields, minLength, submitText, send) {
  const message = el("p", { class: "muted", role: "status" });
  const inputs = Object.fromEntries(fields.map(([key, placeholder, type]) => [key,
    el("input", { type: type || "password", placeholder, autocomplete: key === "player" ? "off" : "new-password" })]));
  const button = el("button", { type: "submit", text: submitText });
  const form = el("form", { class: "stack", onsubmit: async (event) => {
    event.preventDefault();
    if (inputs.confirm && inputs.confirm.value !== inputs.new.value) {
      message.textContent = "两次输入的新密码不一致";
      return;
    }
    button.disabled = true;
    try {
      message.textContent = await send(Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value])));
      for (const input of Object.values(inputs)) if (input.type === "password") input.value = "";
    } catch (error) {
      message.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  } }, ...Object.values(inputs), el("p", { class: "muted small", text: `新密码至少 ${minLength} 个字符，并需符合服务器 AuthMe 的密码规则。` }), button, message);
  return form;
}

export function renderSecurity(data) {
  const box = el("div");
  if (data.canChange) {
    box.append(el("h3", { text: "修改游戏密码" }), passwordForm(
      [["old", "旧密码"], ["new", "新密码"], ["confirm", "再输入一次新密码"]], data.minLength, "修改密码",
      async (values) => {
        const result = await api("POST", "/api/password", { old: values.old, new: values.new });
        return `已修改。下次进入游戏请使用新密码${result.loggedOutSessions ? `；其他 ${result.loggedOutSessions} 处网页登录已退出` : ""}。`;
      }));
  }
  box.append(el("h3", { text: "与我相关的敏感操作" }), auditTable(data.entries, false),
    moreButton(data.total, data.entries.length, () => pagedDialog("与我相关的敏感操作", {
      load: async (page, size) => { const r = await api("GET", `/api/audit?scope=mine&page=${page}&size=${size}`); return { rows: r.entries, total: r.total }; },
      render: (rows) => auditTable(rows, false) })) || "");
  return box;
}

export function renderAdmin(data) {
  const box = el("div");
  if (data.canChange) {
    box.append(el("h3", { text: "修改玩家密码" }), passwordForm(
      [["player", "玩家名", "text"], ["new", "新密码"], ["confirm", "再输入一次新密码"]], data.minLength, "设置新密码",
      async (values) => {
        await api("POST", "/api/admin/password", { player: values.player.trim(), new: values.new });
        return `已为 ${values.player.trim()} 设置新密码，并已退出他在网页上的登录。`;
      }));
  } else {
    box.append(el("p", { class: "muted", text: "本站没有开放在网页上修改密码（password.allow_change）。" }));
  }
  box.append(el("p", { class: "muted small", text: "敏感操作记录在“敏感操作记录”组件里（组件箱 → 放进标签页）。" }));
  return box;
}

// 2.12.0-beta.4：组件里只放筛选、最近几条的一行概述和“查看记录表”按钮；完整的表格（分页、删除）在弹窗里
function auditLine(entry) {
  const when = new Date(entry.at * 1000).toLocaleString([], { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
  return el("li", { title: JSON.stringify(entry.detail) + (entry.ip ? ` · ${entry.ip}` : "") },
    el("span", { class: "muted small nowrap", text: when }),
    el("span", { class: "audit-line-text", text: `${entry.label} · ${entry.actor}${entry.target || entry.detail?.player ? " → " + (entry.target || entry.detail.player) : ""}` }),
    el("span", { class: entry.ok ? "yes small" : "no small", text: entry.ok ? "成功" : "失败" }));
}

export function renderAudit(data) {
  const box = el("div", { class: "audit-widget" });
  const holder = el("div");
  const filter = el("select", { "aria-label": "筛选操作" }, el("option", { value: "", text: "全部操作" }), el("option", { value: "security", text: "安全提醒（全部）" }));
  const actions = {};
  for (const entry of data.entries) actions[entry.action] = entry.label;
  for (const [id, label] of Object.entries(actions)) filter.append(el("option", { value: id, text: label }));
  let total = data.total;
  const draw = (entries) => {
    holder.replaceChildren(
      entries.length ? el("ul", { class: "audit-lines" }, ...entries.slice(0, 5).map(auditLine)) : el("p", { class: "muted", text: "没有记录" }),
      el("button", { type: "button", class: "audit-open", text: `查看记录表（共 ${total} 条）`, onclick: openTable }));
  };
  async function load() {
    try {
      const result = await api("GET", "/api/audit?scope=all&limit=5" + (filter.value ? `&action=${filter.value}` : ""));
      total = result.total;
      draw(result.entries);
    } catch (error) {
      holder.replaceChildren(el("p", { class: "error", text: error.message }));
    }
  }
  function openTable() {
    const title = filter.value ? `敏感操作记录：${filter.selectedOptions[0].textContent}` : "全部敏感操作记录";
    const view = pagedDialog(title, {
      load: async (page, size) => {
        const r = await api("GET", `/api/audit?scope=all&page=${page}&size=${size}` + (filter.value ? `&action=${filter.value}` : ""));
        return { rows: r.entries, total: r.total };
      },
      render: (rows) => auditTable(rows, data.canDelete) });
    if (!data.canDelete) return;
    const before = el("input", { type: "date", "aria-label": "日期" });
    const after = () => { view.reload(); load(); };
    view.foot.append(el("div", { class: "row gap wrap audit-delete" },
      el("button", { type: "button", class: "ghost danger", text: "删除选中", onclick: async () => {
        const ids = [...view.body.querySelectorAll("input[type=checkbox]:checked")].map((i) => Number(i.value));
        if (!ids.length || !(await confirmDialog("删除记录", `删除 ${ids.length} 条敏感操作记录？此操作也会被记录。`, { ok: "删除", danger: true }))) return;
        await api("DELETE", "/api/audit", { ids }).catch(errorDialog);
        after();
      } }),
      el("span", { class: "muted small", text: "或删除此日期之前的全部：" }), before,
      el("button", { type: "button", class: "ghost danger", text: "删除", onclick: async () => {
        if (!before.value || !(await confirmDialog("删除记录", `删除 ${before.value} 之前的全部记录？`, { ok: "全部删除", danger: true }))) return;
        await api("DELETE", "/api/audit", { before: before.value }).catch(errorDialog);
        after();
      } })));
  }
  filter.addEventListener("change", load);
  // 2.11.0-beta.11: silent alerts (the players concerned are not told and do not see them)
  const recent = data.securityRecent || 0;
  box.append(el("div", { class: "row gap wrap" }, filter,
    recent ? el("button", { type: "button", class: "ghost small security-recent", text: `最近 7 天有 ${recent} 条安全提醒`,
      onclick: () => { filter.value = "security"; load(); } }) : null), holder);
  draw(data.entries);
  return box;
}
