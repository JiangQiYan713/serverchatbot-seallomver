// 用户反馈：后台与各服务器插件的版本（反馈问题时请附上），“前往反馈”打开 GitHub 的 issue 模板；
// OP / owner 还能看到最新的 issue，新的会标出来。
"use strict";
import { api, el, kv, me, time } from "../core.js";

export function renderFeedback(data) {
  const box = el("div", { class: "feedback" });
  const v = data.versions;
  box.append(kv([
    ["后台外壳", v.shell || "—"], ["网页模块", v.website || "—"], ["MCserver 模块", v.mcserver || "—"],
    ...data.servers.map((s) => [s.name, `插件 ${s.plugin || "?"} · ${s.platform || "?"}${s.minecraft ? " · MC " + s.minecraft : ""}`]),
  ]));
  if (data.links.newIssue) {
    const copy = el("button", { type: "button", class: "ghost small", text: "复制版本信息", onclick: async () => {
      const text = [`后台外壳 ${v.shell}`, `网页模块 ${v.website}`, `MCserver 模块 ${v.mcserver}`,
        ...data.servers.map((s) => `${s.name}: 插件 ${s.plugin} / ${s.platform} / MC ${s.minecraft || "?"}`)].join("\n");
      try { await navigator.clipboard.writeText(text); copy.textContent = "已复制"; } catch { copy.textContent = "复制失败"; }
    } });
    box.append(el("div", { class: "row gap" },
      el("a", { class: "button", href: data.links.newIssue, target: "_blank", rel: "noopener noreferrer", text: "前往反馈 ↗" }),
      copy,
      el("a", { href: data.links.issues, target: "_blank", rel: "noopener noreferrer", class: "small", text: "查看全部反馈" })));
    box.append(el("p", { class: "muted small", text: "反馈时请选择类型、填写版本（可直接粘贴上面复制的版本信息）、问题描述和期望效果。" }));
  }
  const issues = data.issues;
  if (issues) {
    const head = el("h3", { text: issues.unread ? `最新反馈（${issues.unread} 条新）` : "最新反馈" });
    box.append(head);
    if (!issues.enabled) box.append(el("p", { class: "muted small", text: "未开启新反馈提醒（feedback.check_minutes: 0）。" }));
    if (issues.error) box.append(el("p", { class: "muted small", text: "读取失败：" + issues.error }));
    const list = el("ul", { class: "issue-list" }, ...issues.items.slice(0, 10).map((issue) => el("li", { class: issue.new ? "new" : "" },
      issue.new ? el("span", { class: "badge op", text: "新" }) : null,
      el("a", { href: issue.url, target: "_blank", rel: "noopener noreferrer", text: `#${issue.number} ${issue.title}` }),
      el("span", { class: "muted small", text: ` ${issue.author} · ${time(issue.created)}` }))));
    if (!issues.items.length && issues.checked) list.append(el("li", { class: "muted", text: "没有未关闭的反馈。" }));
    if (!issues.checked) list.append(el("li", { class: "muted", text: "正在读取，稍后刷新…" }));
    box.append(list);
    if (issues.unread) {
      box.append(el("button", { type: "button", class: "ghost small", text: "全部标为已读", onclick: async (event) => {
        await api("POST", "/api/feedback/seen").catch(() => {});
        me.feedbackUnread = 0;
        for (const item of list.querySelectorAll(".new")) item.classList.remove("new");
        for (const badge of list.querySelectorAll(".badge")) badge.remove();
        for (const dot of document.querySelectorAll(".tab-button .dot")) dot.remove();
        head.textContent = "最新反馈";
        event.target.remove();
      } }));
    }
  }
  return box;
}
