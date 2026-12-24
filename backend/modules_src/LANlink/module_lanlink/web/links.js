// 其他功能（2.11.0）：服主设置的按钮，点击在新标签页打开局域网里的面板（UPS 面板等）。
// 网址里只有随机名称，看不到面板的 IP 和端口；按钮由已提权的 owner 在这里添加、修改、删除。
"use strict";
import { api, confirmDialog, el, openDialog } from "/assets/js/core.js";

const ACCESS = [["player", "所有玩家"], ["op", "OP"], ["owner", "只有 owner"]];

function editor(link, done) {
  const view = openDialog(link ? `编辑：${link.label}` : "添加按钮", { wide: true });
  view.body.classList.add("links-editor");
  const label = el("input", { type: "text", maxlength: "30", value: link ? link.label : "", placeholder: "例如：UPS 面板" });
  const description = el("input", { type: "text", maxlength: "120", value: link ? link.description : "", placeholder: "可选" });
  const scheme = el("select", {}, ...["https", "http"].map((s) => el("option", { value: s, text: s })));
  scheme.value = link ? link.scheme : "https";
  const host = el("input", { type: "text", maxlength: "45", value: link ? link.host : "", placeholder: "192.168.1.20" });
  const port = el("input", { type: "number", min: "1", max: "65535", value: link ? String(link.port) : "443" });
  const path = el("input", { type: "text", maxlength: "200", value: link ? link.path : "/", placeholder: "/" });
  const access = el("select", {}, ...ACCESS.map(([value, text]) => el("option", { value, text })));
  access.value = link ? link.access : "player";
  const isolate = el("input", { type: "checkbox" });
  isolate.checked = link ? link.isolate : true;
  const sort = el("input", { type: "number", value: String(link ? link.sort : 0) });
  const message = el("p", { class: "small", role: "status" });
  scheme.addEventListener("change", () => {
    if (port.value === "443" && scheme.value === "http") port.value = "80";
    else if (port.value === "80" && scheme.value === "https") port.value = "443";
  });
  view.body.append(
    el("label", { class: "field" }, el("span", { text: "按钮名称" }), label),
    el("label", { class: "field" }, el("span", { text: "说明" }), description),
    el("div", { class: "row gap links-target" },
      el("label", { class: "field" }, el("span", { text: "协议" }), scheme),
      el("label", { class: "field" }, el("span", { text: "局域网 IP" }), host),
      el("label", { class: "field" }, el("span", { text: "端口" }), port),
      el("label", { class: "field" }, el("span", { text: "路径" }), path)),
    el("p", { class: "muted small", text: "只能填局域网地址（10.x、172.16–31.x、192.168.x、127.x 等）。https 面板的自签名证书不检查。玩家看不到这个地址。" }),
    el("div", { class: "row gap" },
      el("label", { class: "field" }, el("span", { text: "谁可以使用" }), access),
      el("label", { class: "field" }, el("span", { text: "排序（小的在前）" }), sort)),
    el("label", { class: "check" }, isolate, " 隔离运行（推荐）"),
    el("p", { class: "muted small", text: "隔离运行时，面板的脚本碰不到本网站的登录和数据；但需要登录的面板可能因此登录不上。"
      + "取消隔离后面板和本网站在同一个网址下运行，面板的脚本能以访问者的身份操作本网站，只对完全信任的设备取消。" }),
    message);
  view.foot.append(
    link ? el("button", { type: "button", class: "danger", text: "删除", onclick: async () => {
      if (!(await confirmDialog("删除按钮", `删除“${link.label}”？`, { ok: "删除", danger: true }))) return;
      try { await api("DELETE", `/api/links/${link.id}`); view.close(); done(); } catch (error) { message.textContent = error.message; }
    } }) : null,
    el("button", { type: "button", text: "保存", onclick: async () => {
      message.textContent = "";
      const body = { label: label.value, description: description.value, scheme: scheme.value, host: host.value.trim(),
        port: Number.parseInt(port.value, 10), path: path.value.trim() || "/", access: access.value,
        isolate: isolate.checked, sort: Number.parseInt(sort.value, 10) || 0 };
      try {
        await api(link ? "PUT" : "POST", link ? `/api/links/${link.id}` : "/api/links", body);
        view.close();
        done();
      } catch (error) { message.textContent = error.message; message.className = "small error"; }
    } }));
}

export function renderLinks(data, { reload } = {}) {
  const box = el("div", { class: "links" });
  const refresh = () => (reload ? reload() : location.reload());
  if (!data.links.length) {
    box.append(el("p", { class: "muted small", text: data.canEdit ? "还没有按钮。点“添加按钮”设置局域网面板的地址。" : "服主还没有设置按钮。" }));
  }
  box.append(el("ul", { class: "links-list" }, ...data.links.map((link) => el("li", {},
    el("a", { class: "button links-open", href: link.url, target: "_blank", rel: "noopener noreferrer", text: link.label + " ↗" }),
    link.description ? el("span", { class: "muted small", text: link.description }) : null,
    data.canEdit ? el("span", { class: "muted small links-admin", text: `${link.scheme}://${link.host}:${link.port}${link.path} · ${link.accessName}${link.isolate ? "" : " · 未隔离"}` }) : null,
    data.canEdit ? el("button", { type: "button", class: "ghost small", text: "编辑", onclick: () => editor(link, refresh) }) : null))));
  if (data.canEdit && data.links.length < data.max) {
    box.append(el("div", { class: "row gap" }, el("button", { type: "button", class: "ghost", text: "添加按钮", onclick: () => editor(null, refresh) })));
  }
  return box;
}
export const RENDERERS = { links: renderLinks };
