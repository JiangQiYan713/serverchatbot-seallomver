// 生日管理（OP / owner）：修改、清除任何人的生日，替玩家设置生日；
// 生日礼物：玩家生日当天上线时，在选定的服务器上由控制台执行的一组命令（写法见示例），可以先“试发”。
"use strict";
import { codeEditor } from "../codeedit.js";
import { api, confirmDialog, el, openDialog, time } from "../core.js";
import { whenText } from "./birthday.js";

const DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];

function datePickers(month0, day0) {
  const month = el("select", { "aria-label": "月" }, ...DAYS.map((_, i) => el("option", { value: String(i + 1), text: `${i + 1} 月` })));
  const day = el("select", { "aria-label": "日" });
  const fill = () => {
    const keep = day.value;
    day.replaceChildren(...Array.from({ length: DAYS[Number(month.value) - 1] }, (_, i) => el("option", { value: String(i + 1), text: `${i + 1} 日` })));
    if (keep && Number(keep) <= DAYS[Number(month.value) - 1]) day.value = keep;
  };
  month.value = String(month0 || 1);
  fill();
  day.value = String(day0 || 1);
  month.addEventListener("change", fill);
  return { month, day };
}

function birthdayDialog(entry, reload) {
  const { body, foot, close } = openDialog(entry ? `修改 ${entry.name} 的生日` : "为玩家设置生日");
  const name = el("input", { placeholder: "玩家名（游戏名）", maxlength: "32", value: entry ? entry.name : "" });
  if (entry) name.readOnly = true;
  const { month, day } = datePickers(entry && entry.month, entry && entry.day);
  const visible = el("input", { type: "checkbox" });
  visible.checked = entry ? entry.public : true;
  const message = el("p", { class: "error", role: "alert" });
  body.append(el("div", { class: "stack" }, name, el("div", { class: "row gap" }, month, day),
    el("label", { class: "check" }, visible, "公开（显示在“最近生日”里）"), message));
  foot.append(el("button", { type: "button", class: "ghost", text: "取消", onclick: close }),
    el("button", { type: "button", text: "保存", onclick: async () => {
      try {
        await api("PUT", "/api/admin/birthdays", { name: name.value.trim(), month: Number(month.value), day: Number(day.value), public: visible.checked });
        close(); reload();
      } catch (error) { message.textContent = error.message; }
    } }));
}

function giftDialog(data, gift, reload) {
  const { body, foot, close } = openDialog(gift ? `编辑礼物“${gift.name}”` : "新建生日礼物", { wide: true });
  const name = el("input", { maxlength: "40", placeholder: "礼物名称，例如 烟花和蛋糕", value: gift ? gift.name : "" });
  const boxes = data.servers.map((s) => {
    const box = el("input", { type: "checkbox", value: s.id });
    box.checked = !!gift && gift.servers.includes(s.id);
    return el("label", { class: "check" }, box, s.name);
  });
  const enabled = el("input", { type: "checkbox" });
  enabled.checked = gift ? gift.enabled : true;
  const editor = codeEditor({ value: gift ? gift.commands : data.example, language: "commands", rows: 18,
    placeholder: "每行一条命令，{player} 换成玩家名" });
  const message = el("p", { class: "error", role: "alert" });
  body.append(el("div", { class: "stack" }, name,
    el("div", {}, el("span", { class: "muted small", text: "在哪些服务器执行（都不选 = 全部服务器）：" }), el("div", { class: "checks" }, ...boxes)),
    el("label", { class: "check" }, enabled, "启用"),
    el("p", { class: "muted small", text: "玩家生日当天在选中的服务器上线时，由控制台依次执行（每台服务器每天一次）。写法和 mcfunction 相似：每行一条命令，# 开头是注释，wait 秒数 表示等待；{player} {server} {date} 会被替换。" }),
    editor.node, message));
  foot.append(
    el("button", { type: "button", class: "ghost", text: "放入示例", onclick: async () => {
      if (!editor.value.trim() || await confirmDialog("放入示例", "用示例替换编辑区里的命令？", { ok: "替换" })) editor.setValue(data.example);
    } }),
    el("button", { type: "button", class: "ghost", text: "取消", onclick: close }),
    el("button", { type: "button", text: "保存", onclick: async () => {
      const payload = { name: name.value, enabled: enabled.checked, commands: editor.value,
        servers: boxes.map((l) => l.firstChild).filter((b) => b.checked).map((b) => b.value) };
      try {
        await api(gift ? "PUT" : "POST", gift ? `/api/admin/birthday-gifts/${gift.id}` : "/api/admin/birthday-gifts", payload);
        close(); reload();
      } catch (error) { message.textContent = error.message; }
    } }));
}

function testDialog(data, gift) {
  const { body, foot, close } = openDialog(`试发“${gift.name}”`);
  const player = el("input", { placeholder: "在线玩家名（例如你自己）", maxlength: "32" });
  const servers = gift.servers.length ? data.servers.filter((s) => gift.servers.includes(s.id)) : data.servers;
  const server = el("select", {}, ...servers.map((s) => el("option", { value: s.id, text: s.name })));
  const message = el("p", { class: "muted", role: "status" });
  body.append(el("div", { class: "stack" }, el("p", { class: "muted small", text: "立即在这台服务器上为这名玩家执行礼物里的命令（不管今天是不是他的生日，也不计入“今天已发过”）。玩家需要在线。" }),
    player, el("label", { class: "row" }, "服务器", server), message));
  foot.append(el("button", { type: "button", class: "ghost", text: "关闭", onclick: close }),
    el("button", { type: "button", text: "试发", onclick: async () => {
      message.className = "muted"; message.textContent = "发送中…";
      try {
        const result = await api("POST", `/api/admin/birthday-gifts/${gift.id}/test`, { player: player.value.trim(), server: server.value });
        message.textContent = `已发送，${result.ran} 条命令（带 wait 的会稍后执行）。`;
      } catch (error) { message.className = "error"; message.textContent = error.message; }
    } }));
}

export function renderBirthdayAdmin(data, { reload } = {}) {
  const refresh = () => { if (reload) reload(); };
  const status = el("p", { class: "muted small", role: "status" });
  const search = el("input", { type: "search", placeholder: "搜索玩家", class: "lb-search" });
  const table = el("table", { class: "birthday-table" });
  function draw() {
    const needle = search.value.trim().toLowerCase();
    const rows = data.birthdays.filter((b) => !needle || b.name.toLowerCase().includes(needle));
    table.replaceChildren(el("tr", {}, el("th", { text: "玩家" }), el("th", { text: "生日" }), el("th", { text: "距离生日" }), el("th", { text: "公开" }), el("th", {})),
      ...rows.map((b) => el("tr", { class: b.inDays === 0 ? "today" : b.inDays < 0 ? "past" : "" },
        el("td", { text: b.name }), el("td", { class: "nowrap", text: `${b.month} 月 ${b.day} 日` }),
        el("td", { class: "nowrap", text: whenText(b) }),
        el("td", { text: b.public ? "是" : "否" }),
        el("td", {}, el("span", { class: "skin-actions" },
          el("button", { type: "button", class: "ghost small", text: "修改", onclick: () => birthdayDialog(b, refresh) }),
          el("button", { type: "button", class: "ghost small danger", text: "清除", onclick: async () => {
            if (!(await confirmDialog("清除生日", `清除 ${b.name} 的生日？清除后玩家可以重新设置一次。`, { ok: "清除", danger: true }))) return;
            await api("DELETE", `/api/admin/birthdays?name=${encodeURIComponent(b.name)}`).catch((e) => alert(e.message));
            refresh();
          } }))))));
    if (!rows.length) table.append(el("tr", {}, el("td", { colspan: "5", class: "muted", text: "还没有人设置生日。" })));
  }
  search.addEventListener("input", draw);
  draw();

  const gifts = el("ul", { class: "css-list gift-list" });
  for (const gift of data.gifts) {
    const where = gift.servers.length ? gift.servers.map((id) => (data.servers.find((s) => s.id === id) || { name: id }).name).join("、") : "全部服务器";
    gifts.append(el("li", { class: gift.enabled ? "" : "pending" },
      el("div", { class: "css-entry" },
        el("div", { class: "css-entry-title" }, el("strong", { text: gift.name }),
          el("span", { class: "badge", text: `${gift.count} 条命令` }),
          gift.enabled ? null : el("span", { class: "badge warn", text: "已停用" })),
        el("div", { class: "muted small", text: `${where} · ${gift.updatedBy} · ${time(gift.updated)}` })),
      data.canEditGifts ? el("span", { class: "skin-actions" },
        el("button", { type: "button", class: "ghost small", text: "编辑", onclick: () => giftDialog(data, gift, refresh) }),
        el("button", { type: "button", class: "ghost small", text: "试发", onclick: () => testDialog(data, gift) }),
        el("button", { type: "button", class: "ghost small danger", text: "删除", onclick: async () => {
          if (!(await confirmDialog("删除生日礼物", `删除生日礼物“${gift.name}”？`, { ok: "删除", danger: true }))) return;
          await api("DELETE", `/api/admin/birthday-gifts/${gift.id}`).catch((e) => alert(e.message));
          refresh();
        } })) : null));
  }
  if (!data.gifts.length) gifts.append(el("li", { class: "muted", text: "还没有生日礼物。" }));

  return el("div", { class: "birthday-admin" },
    el("div", { class: "row gap wrap" }, search,
      el("button", { type: "button", class: "small", text: "为玩家设置生日", onclick: () => birthdayDialog(null, refresh) })),
    status, table,
    el("h3", { text: "生日礼物", style: "margin-top:12px" }),
    el("p", { class: "muted small", text: "玩家生日当天在指定服务器上线时，由控制台执行一组命令（例如标题、全服公告、粒子、烟花、给蛋糕）。" }),
    gifts,
    data.canEditGifts ? el("button", { type: "button", class: "small", text: "新建礼物", onclick: () => giftDialog(data, null, refresh) })
      : el("p", { class: "muted small", text: "只有 owner 可以设置生日礼物（birthdays.gift_role）。" }));
}
