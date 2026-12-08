// 文件分享页（顶栏“文件分享”）：搜索、标签树、上传者 / 后缀筛选、排序、列表 / 平铺；
// OP 和 owner 可以上传、修改、删除文件和标签。
"use strict";
import { api, el, openDialog, size, time } from "./core.js";

const VIEW_KEY = "mcweb-share-view";
const ICONS = { zip: "🗜", rar: "🗜", "7z": "🗜", jar: "☕", exe: "⚙", msi: "⚙", png: "🖼", jpg: "🖼", jpeg: "🖼",
  gif: "🖼", mp4: "🎞", mp3: "🎵", txt: "📄", md: "📄", pdf: "📕", json: "📄", yml: "📄", mcpack: "📦", mcworld: "🌍" };

const state = { q: "", tag: "", uploader: "", ext: "", sort: "time", order: "desc", view: localStorage.getItem(VIEW_KEY) || "list" };

function tagTree(tags, onPick) {
  const byParent = new Map();
  for (const tag of tags) {
    const key = tag.parent || 0;
    if (!byParent.has(key)) byParent.set(key, []);
    byParent.get(key).push(tag);
  }
  function branch(parent) {
    const children = byParent.get(parent) || [];
    if (!children.length) return null;
    return el("ul", {}, ...children.map((tag) => el("li", {},
      el("button", { type: "button", class: "tag" + (String(tag.id) === state.tag ? " active" : ""),
        text: `${tag.name}${tag.files ? `（${tag.files}）` : ""}`, title: tag.path, onclick: () => onPick(String(tag.id)) }),
      branch(tag.id))));
  }
  return el("nav", { class: "tag-tree" },
    el("button", { type: "button", class: "tag" + (state.tag ? "" : " active"), text: "全部文件", onclick: () => onPick("") }),
    branch(0));
}

function fileActions(file, data, reload) {
  const actions = el("span", { class: "skin-actions" },
    el("a", { class: "button", href: `/api/share/files/${file.id}/download`, text: "下载" }));
  if (data.canManage) {
    actions.append(
      el("button", { type: "button", class: "ghost", text: file.pinned ? "取消置顶" : "置顶",
        title: file.pinned ? "不再排在最前面" : "在全部文件和它所在的每一级标签里都排在最前面",
        onclick: async () => {
          await api("POST", `/api/share/files/${file.id}/pin`, { pinned: !file.pinned }).catch((e) => alert(e.message));
          reload();
        } }),
      el("button", { type: "button", class: "ghost", text: "编辑", onclick: () => openEditor(data, reload, file) }),
      el("button", { type: "button", class: "ghost danger", text: "删除", onclick: async () => {
        if (!confirm(`删除“${file.title}”？`)) return;
        await api("DELETE", `/api/share/files/${file.id}`).catch((e) => alert(e.message));
        reload();
      } }));
  }
  return actions;
}

const pinBadge = (file) => file.pinned ? el("span", { class: "badge pin", text: "📌 置顶" }) : null;

function fileMeta(file) {
  return `${size(file.size)} · ${file.uploader} · ${time(file.uploaded)} · 下载 ${file.downloads} 次`;
}

function listView(data, reload) {
  const table = el("table", { class: "share-table" }, el("tr", {},
    el("th", { text: "文件" }), el("th", { text: "标签" }), el("th", { text: "大小" }), el("th", { text: "上传" }), el("th", {})));
  for (const file of data.files) {
    table.append(el("tr", {},
      el("td", {}, pinBadge(file), el("strong", { text: file.title }), file.version ? el("span", { class: "badge", text: file.version }) : null,
        el("div", { class: "muted small", text: file.description }), el("div", { class: "muted small", text: file.filename })),
      el("td", { class: "small", text: file.tagPath }),
      el("td", { class: "nowrap", text: size(file.size) }),
      el("td", { class: "small", text: `${file.uploader}\n${time(file.uploaded)}` }),
      el("td", {}, fileActions(file, data, reload))));
  }
  return table;
}

function gridView(data, reload) {
  return el("div", { class: "share-grid" }, ...data.files.map((file) => el("article", { class: "share-card" },
    el("div", { class: "share-icon", text: ICONS[file.ext] || "📁" }),
    pinBadge(file), el("strong", { text: file.title }), file.version ? el("span", { class: "badge", text: file.version }) : null,
    el("p", { class: "small", text: file.description }),
    el("p", { class: "muted small", text: `${file.tagPath} · ${fileMeta(file)}` }),
    fileActions(file, data, reload))));
}

function openEditor(data, reload, file) {
  const { dialog, body, foot } = openDialog(file ? "编辑文件" : "上传文件");
  const title = el("input", { placeholder: "标题（默认取文件名）", maxlength: "120", value: file ? file.title : "" });
  const description = el("textarea", { rows: "3", placeholder: "描述（必填）：用途、简介、使用方法…", maxlength: "2000" });
  description.value = file ? file.description : "";
  const version = el("input", { placeholder: "内部版本号（可选）", maxlength: "40", value: file ? file.version : "" });
  const tag = el("input", { placeholder: "标签路径，如 客户端/电脑/java/PCL", list: "share-tags", value: file ? file.tagPath : "" });
  const datalist = el("datalist", { id: "share-tags" }, ...data.tags.map((t) => el("option", { value: t.path })));
  const input = el("input", { type: "file" });
  const bar = el("div", { class: "progress-track" }, el("div", { class: "progress-bar" }));
  bar.hidden = true;
  const message = el("p", { class: "error", role: "alert" });
  const save = el("button", { type: "button", text: file ? "保存" : "上传" });
  input.addEventListener("change", () => {
    if (!title.value && input.files[0]) title.value = input.files[0].name.replace(/\.[^.]+$/, "");
  });
  save.addEventListener("click", async () => {
    message.textContent = "";
    if (!description.value.trim()) { message.textContent = "请填写文件描述"; return; }
    if (!tag.value.trim()) { message.textContent = "请填写标签"; return; }
    if (file) {
      try {
        await api("PATCH", `/api/share/files/${file.id}`, { title: title.value, description: description.value, version: version.value, tag: tag.value });
        dialog.close(); reload();
      } catch (error) { message.textContent = error.message; }
      return;
    }
    const chosen = input.files[0];
    if (!chosen) { message.textContent = "请选择文件"; return; }
    if (chosen.size > data.maxUploadBytes) { message.textContent = `文件不能超过 ${size(data.maxUploadBytes)}`; return; }
    const form = new FormData();
    form.append("title", title.value); form.append("description", description.value);
    form.append("version", version.value); form.append("tag", tag.value); form.append("file", chosen);
    // XMLHttpRequest for upload progress (fetch cannot report it).
    const request = new XMLHttpRequest();
    request.open("POST", "/api/share/files");
    request.setRequestHeader("X-Requested-With", "mcweb");
    bar.hidden = false; save.disabled = true;
    request.upload.onprogress = (event) => { if (event.lengthComputable) bar.firstChild.style.width = `${Math.round(event.loaded / event.total * 100)}%`; };
    request.onload = () => {
      save.disabled = false;
      const result = JSON.parse(request.responseText || "{}");
      if (request.status === 200) { dialog.close(); reload(); } else message.textContent = result.error || `上传失败（${request.status}）`;
    };
    request.onerror = () => { save.disabled = false; message.textContent = "网络错误，上传失败"; };
    request.send(form);
  });
  body.append(el("div", { class: "stack" },
    file ? null : input, title, description, version, tag, datalist,
    el("p", { class: "muted small", text: "标签名全站唯一，用 / 表示上下级；文件会保存在 share/ 下同名的文件夹里。" }),
    bar, message));
  foot.append(el("button", { type: "button", class: "ghost", text: "取消", onclick: () => dialog.close() }), save);
}

export async function openShare() {
  const app = document.getElementById("app");
  app.replaceChildren(el("p", { class: "muted center", text: "加载中…" }));
  const query = new URLSearchParams(Object.fromEntries(Object.entries(state).filter(([k, v]) => v && k !== "view")));
  let data;
  try {
    data = await api("GET", "/api/share?" + query);
  } catch (error) {
    app.replaceChildren(el("p", { class: "error center", text: error.message }));
    return;
  }
  const reload = () => openShare();
  const search = el("input", { type: "search", placeholder: "搜索标题、描述、文件名、版本、标签", value: state.q });
  search.addEventListener("keydown", (event) => { if (event.key === "Enter") { state.q = search.value.trim(); reload(); } });
  const uploader = el("select", { onchange: (e) => { state.uploader = e.target.value; reload(); } },
    el("option", { value: "", text: "全部上传者" }),
    ...Object.entries(data.uploaders).map(([name, count]) => el("option", { value: name, text: `${name}（${count}）` })));
  uploader.value = state.uploader;
  const sort = el("select", { onchange: (e) => { [state.sort, state.order] = e.target.value.split(":"); reload(); } },
    ...[["time:desc", "最新上传"], ["time:asc", "最早上传"], ["size:desc", "文件最大"], ["size:asc", "文件最小"],
      ["name:asc", "名称 A→Z"], ["downloads:desc", "下载最多"]].map(([value, text]) => el("option", { value, text })));
  sort.value = `${state.sort}:${state.order}`;
  const views = el("div", { class: "tabs" }, ...[["list", "列表"], ["grid", "平铺"]].map(([id, text]) => el("button", {
    type: "button", class: "tab" + (state.view === id ? " active" : ""), text,
    onclick: () => { state.view = id; localStorage.setItem(VIEW_KEY, id); reload(); } })));
  const exts = el("div", { class: "chips" },
    el("button", { type: "button", class: "chip" + (state.ext ? "" : " active"), text: "全部类型", onclick: () => { state.ext = ""; reload(); } }),
    ...Object.entries(data.extensions).sort((a, b) => b[1] - a[1]).map(([ext, count]) => el("button", {
      type: "button", class: "chip" + (state.ext === ext ? " active" : ""), text: `${ext ? "." + ext : "无后缀"}（${count}）`,
      onclick: () => { state.ext = ext; reload(); } })));
  const body = data.files.length ? (state.view === "grid" ? gridView(data, reload) : listView(data, reload))
    : el("p", { class: "muted", text: "没有符合条件的文件。" });
  const manage = data.canManage ? el("div", { class: "row gap" },
    el("button", { type: "button", text: "上传文件", onclick: () => openEditor(data, reload) }),
    state.tag ? el("button", { type: "button", class: "ghost", text: "重命名此标签", title: "文件、下级标签都保留，share/ 里的文件夹一起改名",
      onclick: async () => {
        const tag = data.tags.find((t) => String(t.id) === state.tag);
        const name = prompt(`把标签“${tag ? tag.path : ""}”改名为：`, tag ? tag.name : "");
        if (name === null || !name.trim()) return;
        await api("PATCH", `/api/share/tags/${state.tag}`, { name: name.trim() }).then(reload).catch((e) => alert(e.message));
      } }) : null,
    state.tag ? el("button", { type: "button", class: "ghost danger", text: "删除此标签（需为空）", onclick: async () => {
      await api("DELETE", `/api/share/tags/${state.tag}`).then(() => { state.tag = ""; reload(); }).catch((e) => alert(e.message));
    } }) : null) : null;
  app.replaceChildren(el("div", { class: "share" },
    el("aside", { class: "card" }, el("h2", { text: "标签" }), tagTree(data.tags, (id) => { state.tag = id; reload(); })),
    el("section", { class: "card" },
      el("header", {}, el("h2", { text: "文件分享" }), manage),
      el("div", { class: "row gap" }, search, uploader, sort, views), exts, body)));
}
