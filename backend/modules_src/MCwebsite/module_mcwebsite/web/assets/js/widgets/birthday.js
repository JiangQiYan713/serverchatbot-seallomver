// 生日组件：设置自己的生日（月、日，绑定游戏名；每人只能设置一次，修改要找 OP / owner），
// 今天和最近过生日的玩家。OP / owner 在这里也可以修改自己的，在“生日管理”里修改别人的。
// 生日当天打开网页会有庆祝特效（effects.js），进服时收到游戏内祝福（后台发送）。
"use strict";
import { api, confirmDialog, el } from "../core.js";
import { celebrate } from "../effects.js";

const DAYS = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];

// inDays: 0 today, > 0 coming, < 0 a few days ago (also used by 生日管理)
export function whenText(entry) {
  if (entry.inDays === 0) return "今天 🎂";
  if (entry.inDays === 1) return "明天";
  if (entry.inDays === -1) return "昨天";
  if (entry.inDays < 0) return `${-entry.inDays} 天前`;
  return `${entry.inDays} 天后`;
}

// 设置 / 修改自己的生日（也被 module_social 的“个人主页”编辑器使用）。
export function birthdayEditor(data, { reload } = {}) {
  const month = el("select", { "aria-label": "月" }, el("option", { value: "", text: "月" }),
    ...DAYS.map((_, i) => el("option", { value: String(i + 1), text: `${i + 1} 月` })));
  const day = el("select", { "aria-label": "日" });
  const fillDays = () => {
    const keep = day.value;
    const count = month.value ? DAYS[Number(month.value) - 1] : 31;
    day.replaceChildren(el("option", { value: "", text: "日" }),
      ...Array.from({ length: count }, (_, i) => el("option", { value: String(i + 1), text: `${i + 1} 日` })));
    if (Number(keep) <= count) day.value = keep;
  };
  month.addEventListener("change", fillDays);
  fillDays();
  const visible = el("input", { type: "checkbox" });
  visible.checked = data.mine ? data.mine.public : true;
  if (data.mine) { month.value = String(data.mine.month); fillDays(); day.value = String(data.mine.day); }
  const message = el("p", { class: "muted small", role: "status" });

  const save = el("button", { type: "button", text: data.mine ? "修改" : "保存", onclick: async () => {
    if (!month.value || !day.value) { message.textContent = "请选择月份和日期"; return; }
    if (!data.mine && !(await confirmDialog("设置生日", `把生日设为 ${month.value} 月 ${day.value} 日？\n生日只能设置一次，之后要修改需要联系管理员。`, { ok: "保存" }))) return;
    save.disabled = true;
    try {
      const result = await api("PUT", "/api/birthday", { month: Number(month.value), day: Number(day.value), public: visible.checked });
      message.textContent = "已保存。";
      if (result.today) celebrate(data.name, true);
      if (reload) reload();
    } catch (error) { message.textContent = error.message; save.disabled = false; }
  } });
  const clear = data.mine ? el("button", { type: "button", class: "ghost danger", text: "清除", onclick: async () => {
    if (!(await confirmDialog("清除生日", "清除你的生日记录？", { ok: "清除", danger: true }))) return;
    try { await api("DELETE", "/api/birthday"); if (reload) reload(); } catch (error) { message.textContent = error.message; }
  } }) : null;

  const form = data.locked
    ? el("div", { class: "stack" },
      el("p", { class: "birthday-mine" }, el("strong", { text: `${data.mine.month} 月 ${data.mine.day} 日` }),
        el("span", { class: "badge", text: data.mine.public ? "公开" : "不公开" })),
      el("p", { class: "muted small", text: "生日只能设置一次；需要修改请联系管理员。" }))
    : el("div", {},
      el("div", { class: "row gap wrap" }, month, day, save, clear),
      data.inProfile ? el("p", { class: "muted small", text: "谁可以看到你的生日：在“隐私设置”组件里选择。" })
        : el("label", { class: "check" }, visible, "公开（显示在“最近生日”和个人主页里）"),
      data.mine ? null : el("p", { class: "muted small", text: "注意：生日只能设置一次，之后修改需要联系管理员。" }));
  return el("div", { class: "birthday-editor" }, form, message);
}

export function renderBirthday(data, { reload } = {}) {
  const greet = [data.greetInGame ? "生日当天进服时会收到祝福" : "", data.announce ? "全服玩家也会看到" : ""].filter(Boolean).join("，");
  const today = data.today ? el("div", { class: "birthday-today" },
    el("strong", { text: `🎂 ${data.name}，生日快乐！` }),
    el("button", { type: "button", class: "ghost small", text: "再放一次烟花", onclick: () => celebrate(data.name, true) })) : null;

  const list = el("ul", { class: "birthday-list" });
  for (const entry of data.coming) {
    list.append(el("li", { class: (entry.inDays === 0 ? "today" : entry.inDays < 0 ? "past" : "") + (entry.mine ? " mine" : "") },
      el("span", { class: "birthday-name", text: entry.name, title: entry.name }),
      el("span", { class: "muted", text: `${entry.month} 月 ${entry.day} 日` }),
      el("span", { class: "birthday-when", text: whenText(entry) })));
  }
  if (!data.coming.length) list.append(el("li", { class: "muted", text: data.days ? `前 ${data.pastDays || 0} 天到未来 ${data.days} 天内没有人过生日。` : "今天没有人过生日。" }));

  // module_social: the birthday is set in 个人主页; this widget only lists the coming ones
  const mine = data.inProfile
    ? el("p", { class: "muted small", text: data.mine
      ? `我的生日：${data.mine.month} 月 ${data.mine.day} 日（在“个人主页”组件里查看；谁能看到在“隐私设置”组件里改）。${greet ? greet + "。" : ""}`
      : `在“个人主页”组件里设置自己的生日。${greet ? greet + "。" : ""}` })
    : el("div", {}, el("h3", { text: "我的生日" }), birthdayEditor(data, { reload }),
      el("p", { class: "muted small", text: `生日绑定游戏名 ${data.name}，只记月和日。${greet ? greet + "。" : ""}` }));
  return el("div", { class: "birthday" }, today,
    el("h3", { text: data.days ? (data.pastDays ? `最近生日（前 ${data.pastDays} 天 ~ 未来 ${data.days} 天）` : `最近生日（${data.days} 天内）`) : "今天的生日" }), list, mine);
}
