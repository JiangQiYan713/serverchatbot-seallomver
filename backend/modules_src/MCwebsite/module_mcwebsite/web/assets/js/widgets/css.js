// 自定义 CSS：编辑区显示当前启用的 CSS（带行号和语法着色），保存后作为自己的 CSS 使用（只对自己生效）；
// 示例 CSS 列出网页所有可以改的变量和元素；发布到公共 CSS 库（名称不重复，分类 浅色 / 深色 / 其它，
// 玩家发布的要 OP 审核）；浏览公共库、预览、选用。选用浅色 / 深色的 CSS 时，主题也跟着切换。
"use strict";
import { codeEditor } from "../codeedit.js";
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

// 示例 CSS：网页里所有可以修改的变量和主要元素，可以复制或放进编辑区再改。
async function openDemo(intoEditor) {
  const { body, foot, close } = openDialog("示例 CSS：网页可修改的全部要素", { wide: true });
  const note = el("p", { class: "muted small", text: "读取示例…" });
  body.append(note);
  try {
    const response = await fetch("/assets/css-demo.css", { credentials: "same-origin" });
    if (!response.ok) throw new Error(`读取失败（${response.status}）`);
    const text = await response.text();
    const viewer = codeEditor({ value: text, readOnly: true, rows: 22 });
    note.textContent = "每一段都写了它改的是网页的哪一部分。把需要的段落复制到你的 CSS 里修改即可；去掉 /* */ 注释符号就会生效。";
    body.append(viewer.node);
    const copied = el("span", { class: "muted small", role: "status" });
    foot.append(copied,
      el("button", { type: "button", class: "ghost", text: "复制全部", onclick: async () => {
        try { await navigator.clipboard.writeText(text); copied.textContent = "已复制"; } catch { viewer.textarea.select(); copied.textContent = "请按 Ctrl+C 复制"; }
      } }),
      el("button", { type: "button", text: "放入编辑区", title: "替换编辑区里的内容（还没保存）", onclick: () => {
        if (intoEditor(text)) close();
      } }));
  } catch (error) { note.className = "error"; note.textContent = error.message; }
}

function editor(data, state, refresh) {
  const code = codeEditor({ placeholder: "/* 例如 :root { --accent: #e67e22; } */" });
  const source = el("p", { class: "muted small" });
  const message = el("p", { class: "muted small", role: "status" });
  let dirty = false;
  code.onInput(() => { dirty = true; });
  api("GET", "/api/css/mine").then((mine) => {
    state.mine = mine;
    // 编辑区显示当前启用的 CSS；不使用 CSS 时显示自己保存的
    const showing = mine.choice === "none" ? mine.css : mine.active;
    code.setValue(showing);
    source.textContent = mine.choice === "none"
      ? "现在没有启用 CSS，编辑区里是你自己保存的 CSS。"
      : mine.choice === "private" ? "编辑区里是正在启用的：我自己的 CSS。"
        : `编辑区里是正在启用的：${mine.activeName || "公共库中的一份"}。修改后保存会成为你自己的 CSS，不会改动公共库。`;
  }).catch((e) => { message.textContent = e.message; });
  const file = el("input", { type: "file", accept: ".css,text/css" });
  file.addEventListener("change", async () => {
    const chosen = file.files[0];
    if (!chosen) return;
    if (chosen.size > data.maxBytes) { message.textContent = `CSS 文件不能超过 ${Math.floor(data.maxBytes / 1024)} KB`; return; }
    code.setValue(await chosen.text());
    dirty = true;
    file.value = "";
  });
  const replace = (text) => {
    if (dirty && code.value.trim() && !confirm("编辑区里有没保存的修改，用示例替换它？")) return false;
    code.setValue(text);
    dirty = true;
    message.textContent = "已放入示例，按需修改后点“保存并使用”。";
    return true;
  };
  return el("div", { class: "stack css-editor" },
    el("div", { class: "row gap wrap css-editor-head" }, source,
      el("button", { type: "button", class: "ghost small", text: "示例 CSS", title: "网页所有可以修改的变量和元素", onclick: () => openDemo(replace) })),
    code.node,
    el("div", { class: "row gap wrap" },
      el("label", { class: "file", text: "从文件读取" }, file),
      el("button", { type: "button", text: "保存并使用", onclick: async () => {
        try {
          await api("PUT", "/api/css", code.value, true);
          await choose("private");
          dirty = false;
          message.textContent = "已保存，正在使用你自己的 CSS。";
          refresh();
        } catch (error) { message.textContent = error.message; }
      } }),
      el("button", { type: "button", class: "ghost", text: "不使用任何 CSS", onclick: async () => {
        try { await choose("none"); refresh(); } catch (e) { message.textContent = e.message; }
      } }),
      data.library ? el("button", { type: "button", class: "ghost", text: "发布到公共库…", onclick: () => publish(code.value, refresh, null, state.review) }) : null),
    message);
}

function publish(css, refresh, entry, review) {
  const { body, foot, close } = openDialog(entry ? `修改“${entry.name}”` : "发布到公共 CSS 库");
  const name = el("input", { maxlength: "32", placeholder: "名称（2–32 个字符，全站不重复）", value: entry ? entry.name : "" });
  const category = el("select", {}, el("option", { value: "light", text: "浅色" }), el("option", { value: "dark", text: "深色" }),
    el("option", { value: "other", text: "其它" }));
  category.value = entry ? entry.category : "other";
  const description = el("input", { maxlength: "200", placeholder: "简介（可选）", value: entry ? entry.description : "" });
  const replace = entry ? el("input", { type: "checkbox" }) : null;
  const message = el("p", { class: "error", role: "alert" });
  const reviewNote = review && me.role !== "op" && me.role !== "owner"
    ? el("p", { class: "notice muted small", text: entry ? "替换内容需要 OP / owner 审核，通过前其他人看到的仍是原来的内容。"
      : "发布后需要 OP / owner 审核，通过后才会出现在公共库里；审核前只有你自己能看到和选用。" }) : null;
  body.append(el("div", { class: "stack" }, name, el("label", { class: "row" }, "分类", category), description,
    replace ? el("label", { class: "row" }, replace, "用编辑区里的 CSS 替换它的内容") : null, reviewNote, message));
  foot.append(
    el("button", { type: "button", class: "ghost", text: "取消", onclick: close }),
    el("button", { type: "button", text: entry ? "保存" : "发布", onclick: async () => {
      const payload = { name: name.value, category: category.value, description: description.value };
      try {
        if (entry) {
          if (replace.checked) payload.css = css;
          const result = await api("PATCH", `/api/css/library/${entry.id}`, payload);
          if (result.waiting) alert("已提交，等待 OP / owner 审核。");
        } else {
          const result = await api("POST", "/api/css/library", { ...payload, css });
          if (!result.approved) alert("已提交，等待 OP / owner 审核。");
        }
        close();
        refresh();
      } catch (error) { message.textContent = error.message; }
    } }));
}

function library(data, state, refresh) {
  const box = el("div", { class: "css-library" }, el("p", { class: "muted small", text: "读取公共库…" }));
  const query = libraryFilter ? `?category=${libraryFilter}` : "";
  api("GET", "/api/css/library" + query).then((lib) => {
    state.review = lib.review;
    const filters = el("div", { class: "chips" }, ...[["", "全部"], ...Object.entries(lib.categories)].map(([key, name]) =>
      el("button", { type: "button", class: "chip" + (libraryFilter === key ? " active" : ""), text: name,
        onclick: () => { libraryFilter = key; box.replaceWith(library(data, state, refresh)); } })));
    const current = lib.choice.startsWith("public:") ? lib.entries.find((e) => `public:${e.id}` === lib.choice) : null;
    const using = el("p", { class: "css-using small" }, el("span", { class: "muted", text: "当前使用：" }),
      el("strong", { text: current ? `公共库 · ${current.name}` : lib.choice === "private" ? "我自己的 CSS" : lib.choice === "none" ? "不使用 CSS" : "公共库中的一份" }),
      lib.pendingReview ? el("span", { class: "badge warn", text: `${lib.pendingReview} 份待审核` }) : null);
    const list = el("ul", { class: "css-list" });
    for (const entry of lib.entries) {
      const inUse = lib.choice === `public:${entry.id}`;
      const waiting = !entry.approved;
      list.append(el("li", { class: (inUse ? "current" : "") + (waiting || entry.pendingChange ? " pending" : "") },
        el("div", { class: "css-entry" },
          el("div", { class: "css-entry-title" }, el("strong", { text: entry.name }), el("span", { class: "badge", text: entry.categoryName }),
            inUse ? el("span", { class: "badge owner", text: "使用中" }) : null,
            waiting ? el("span", { class: "badge warn", text: "待审核" }) : null,
            entry.pendingChange ? el("span", { class: "badge warn", text: "修改待审核" }) : null),
          el("div", { class: "muted small", text: `${entry.description ? entry.description + " · " : ""}${entry.author} · ${time(entry.updated)} · ${size(entry.size)}` })),
        el("span", { class: "skin-actions" },
          el("button", { type: "button", class: "ghost small", text: "预览", title: "临时套用，刷新网页后恢复", onclick: () => {
            document.getElementById("user-css").href = `/api/css/library/${entry.id}.css?t=${Date.now()}`;
            if (entry.category !== "other") applyTheme(entry.category);
          } }),
          entry.pendingChange && (entry.canReview || entry.mine) ? el("button", { type: "button", class: "ghost small", text: "预览修改",
            title: "临时套用等待审核的新内容", onclick: () => {
              document.getElementById("user-css").href = `/api/css/library/${entry.id}.css?pending=1&t=${Date.now()}`;
            } }) : null,
          el("button", { type: "button", class: "small", text: inUse ? "使用中" : "使用", disabled: inUse ? "" : null,
            title: inUse ? "你正在使用这份 CSS" : waiting ? "审核通过前只有你自己能选用" : null,
            onclick: async () => {
              try { await choose(`public:${entry.id}`, entry.category); } catch (e) { alert(e.message); }
              refresh();
            } }),
          entry.canReview && (waiting || entry.pendingChange) ? el("button", { type: "button", class: "small", text: "通过", onclick: async () => {
            await api("POST", `/api/css/library/${entry.id}/review`, { approve: true }).catch((e) => alert(e.message));
            refresh();
          } }) : null,
          entry.canReview && (waiting || entry.pendingChange) ? el("button", { type: "button", class: "ghost small danger", text: "驳回",
            title: waiting ? "删除这份待审核的 CSS" : "丢弃等待审核的修改", onclick: async () => {
              if (!confirm(waiting ? `驳回并删除“${entry.name}”？` : `丢弃“${entry.name}”等待审核的修改？`)) return;
              await api("POST", `/api/css/library/${entry.id}/review`, { approve: false }).catch((e) => alert(e.message));
              refresh();
            } }) : null,
          entry.canEdit ? el("button", { type: "button", class: "ghost small", text: "修改", onclick: async () => {
            const mine = state.mine || await api("GET", "/api/css/mine").catch(() => ({ css: "" }));
            publish(state.editorValue ? state.editorValue() : mine.css, refresh, entry, lib.review);
          } }) : null,
          entry.canEdit ? el("button", { type: "button", class: "ghost small danger", text: "删除", onclick: async () => {
            if (!confirm(`从公共库删除“${entry.name}”？正在使用它的玩家会变成不使用 CSS。`)) return;
            await api("DELETE", `/api/css/library/${entry.id}`).catch((e) => alert(e.message));
            refresh();
          } }) : null)));
    }
    if (!lib.entries.length) list.append(el("li", { class: "muted", text: "这个分类还没有 CSS。" }));
    const quota = lib.limit === null ? "" : `你已发布 ${lib.published} / ${lib.limit} 份。`;
    const review = lib.review ? "玩家发布的 CSS 经 OP / owner 审核后才会出现在公共库里。" : "";
    box.replaceChildren(using, filters, list, el("p", { class: "muted small", text: [quota, review].filter(Boolean).join(" ") }));
  }).catch((error) => box.replaceChildren(el("p", { class: "error", text: error.message })));
  return box;
}

export function renderCss(data) {
  const root = el("div", { class: "css-widget" });
  const state = { review: true, mine: null, editorValue: null };
  // 选用、保存之后就地重画（不依赖整个组件重新加载），按钮状态和编辑区内容都跟着更新
  function draw() {
    const edit = editor(data, state, draw);
    state.editorValue = () => edit.querySelector(".code-input").value;
    root.replaceChildren(
      el("p", { class: "muted small", text: "CSS 只影响你自己看到的网页，可以覆盖 style.css 里 :root 的变量；点“示例 CSS”查看所有可以改的地方。" }),
      el("h3", { text: "CSS 编辑区" }), edit,
      data.library ? el("h3", { text: "公共 CSS 库" }) : null, data.library ? library(data, state, draw) : null);
  }
  draw();
  return root;
}
