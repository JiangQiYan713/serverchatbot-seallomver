// 自定义 CSS：编辑自己的 CSS（只对自己生效）；发布到公共 CSS 库（名称不重复，分类 浅色 / 深色 / 其它）；
// 浏览公共库、预览、选用。选用浅色 / 深色的 CSS 时，主题也跟着切换。
"use strict";
import { api, applyTheme, el, me, openDialog, reloadUserCss, size, time } from "../core.js";

let libraryFilter = "";

function setTheme(category) {
  if (category !== "light" && category !== "dark") return;
  me.settings.theme = category;
  applyTheme(category);
  if (me.canSync) api("PUT", "/api/settings", me.settings).then((r) => { me.settings = r.settings; }).catch(() => {});
}

async function choose(choice, category) {
  await api("POST", "/api/css/use", { choice });
  reloadUserCss();
  setTheme(category);
}

function editor(data, refresh) {
  const text = el("textarea", { rows: "8", spellcheck: "false", placeholder: "/* 例如 :root { --accent: #e67e22; } */" });
  const message = el("p", { class: "muted small", role: "status" });
  api("GET", "/api/css/mine").then((mine) => { text.value = mine.css; }).catch((e) => { message.textContent = e.message; });
  const file = el("input", { type: "file", accept: ".css,text/css" });
  file.addEventListener("change", async () => {
    const chosen = file.files[0];
    if (!chosen) return;
    if (chosen.size > data.maxBytes) { message.textContent = `CSS 文件不能超过 ${Math.floor(data.maxBytes / 1024)} KB`; return; }
    text.value = await chosen.text();
    file.value = "";
  });
  return el("div", { class: "stack" }, text, el("div", { class: "row gap" },
    el("label", { class: "file", text: "从文件读取" }, file),
    el("button", { type: "button", text: "保存并使用", onclick: async () => {
      try {
        await api("PUT", "/api/css", text.value, true);
        await choose("private");
        message.textContent = "已保存，正在使用你自己的 CSS。";
        refresh();
      } catch (error) { message.textContent = error.message; }
    } }),
    el("button", { type: "button", class: "ghost", text: "不使用任何 CSS", onclick: async () => {
      await choose("none").catch((e) => { message.textContent = e.message; });
      refresh();
    } }),
    data.library ? el("button", { type: "button", class: "ghost", text: "发布到公共库…", onclick: () => publish(text.value, refresh) }) : null),
  message);
}

function publish(css, refresh, entry) {
  const { body, close } = openDialog(entry ? `修改“${entry.name}”` : "发布到公共 CSS 库");
  const name = el("input", { maxlength: "32", placeholder: "名称（2–32 个字符，全站不重复）", value: entry ? entry.name : "" });
  const category = el("select", {}, el("option", { value: "light", text: "浅色" }), el("option", { value: "dark", text: "深色" }),
    el("option", { value: "other", text: "其它" }));
  category.value = entry ? entry.category : "other";
  const description = el("input", { maxlength: "200", placeholder: "简介（可选）", value: entry ? entry.description : "" });
  const replace = entry ? el("input", { type: "checkbox" }) : null;
  const message = el("p", { class: "error", role: "alert" });
  body.append(el("div", { class: "stack" }, name, el("label", { class: "row" }, "分类", category), description,
    replace ? el("label", { class: "row" }, replace, "用我当前的 CSS 替换它的内容") : null,
    message, el("div", { class: "row end gap" },
      el("button", { type: "button", class: "ghost", text: "取消", onclick: close }),
      el("button", { type: "button", text: entry ? "保存" : "发布", onclick: async () => {
        const payload = { name: name.value, category: category.value, description: description.value };
        try {
          if (entry) {
            if (replace.checked) payload.css = css;
            await api("PATCH", `/api/css/library/${entry.id}`, payload);
          } else {
            await api("POST", "/api/css/library", { ...payload, css });
          }
          close();
          refresh();
        } catch (error) { message.textContent = error.message; }
      } }))));
}

function library(data, refresh) {
  const box = el("div", { class: "css-library" }, el("p", { class: "muted small", text: "读取公共库…" }));
  const query = libraryFilter ? `?category=${libraryFilter}` : "";
  api("GET", "/api/css/library" + query).then((lib) => {
    const filters = el("div", { class: "chips" }, ...[["", "全部"], ...Object.entries(lib.categories)].map(([key, name]) =>
      el("button", { type: "button", class: "chip" + (libraryFilter === key ? " active" : ""), text: name,
        onclick: () => { libraryFilter = key; box.replaceWith(library(data, refresh)); } })));
    const list = el("ul", { class: "css-list" });
    for (const entry of lib.entries) {
      const using = lib.choice === `public:${entry.id}`;
      list.append(el("li", { class: using ? "current" : "" },
        el("div", {}, el("strong", { text: entry.name }), el("span", { class: "badge", text: entry.categoryName }),
          using ? el("span", { class: "badge owner", text: "使用中" }) : null,
          el("div", { class: "muted small", text: `${entry.description ? entry.description + " · " : ""}${entry.author} · ${time(entry.updated)} · ${size(entry.size)}` })),
        el("span", { class: "skin-actions" },
          el("button", { type: "button", class: "ghost small", text: "预览", title: "临时套用，刷新网页后恢复", onclick: () => {
            document.getElementById("user-css").href = `/api/css/library/${entry.id}.css?t=${Date.now()}`;
            if (entry.category !== "other") applyTheme(entry.category);
          } }),
          using ? null : el("button", { type: "button", class: "small", text: "使用", onclick: async () => {
            await choose(`public:${entry.id}`, entry.category).catch((e) => alert(e.message));
            refresh();
          } }),
          entry.canEdit ? el("button", { type: "button", class: "ghost small", text: "修改", onclick: async () => {
            const mine = await api("GET", "/api/css/mine").catch(() => ({ css: "" }));
            publish(mine.css, refresh, entry);
          } }) : null,
          entry.canEdit ? el("button", { type: "button", class: "ghost small danger", text: "删除", onclick: async () => {
            if (!confirm(`从公共库删除“${entry.name}”？正在使用它的玩家会变成不使用 CSS。`)) return;
            await api("DELETE", `/api/css/library/${entry.id}`).catch((e) => alert(e.message));
            refresh();
          } }) : null)));
    }
    if (!lib.entries.length) list.append(el("li", { class: "muted", text: "这个分类还没有 CSS。" }));
    const quota = lib.limit === null ? "" : `你已发布 ${lib.published} / ${lib.limit} 份。`;
    box.replaceChildren(filters, list, el("p", { class: "muted small", text: quota }));
  }).catch((error) => box.replaceChildren(el("p", { class: "error", text: error.message })));
  return box;
}

export function renderCss(data, { reload }) {
  const label = data.choice === "none" ? "不使用 CSS" : data.choice === "private" ? "我自己的 CSS" : "公共库中的一份";
  return el("div", { class: "css-widget" },
    el("p", { class: "muted small", text: `正在使用：${label}。CSS 只影响你自己看到的网页，可以覆盖 style.css 里 :root 的变量。` }),
    el("h3", { text: "我的 CSS" }), editor(data, reload),
    data.library ? el("h3", { text: "公共 CSS 库" }) : null, data.library ? library(data, reload) : null);
}
