// 文件分享页（顶栏“文件分享”）：搜索、标签树、上传者 / 后缀筛选、排序、列表 / 平铺；
// OP 和 owner 可以上传、修改、删除文件和标签；owner 设置下载价格（代币 / MB）和大文件限速。
// 每个文件都显示 SHA-256，并提供校验方法（鼓励玩家下载后互相分发）。
"use strict";
import { api, confirmDialog, el, errorDialog, openDialog, promptDialog, size, time } from "./core.js";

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

// 下载：要花代币的文件先确认并付款（之后 passHours 小时内再下载、续传都免费），再交给浏览器下载。
async function download(file, data, reload) {
  const url = `/api/share/files/${file.id}/download`;
  if (file.price > 0 && !file.paid) {
    const balance = data.balance === null ? "" : `\n你现在有 ${data.balance} ${data.coin}。`;
    if (!(await confirmDialog("付费下载", `下载“${file.title}”（${size(file.size)}）需要 ${file.price} ${data.coin}。${balance}\n付款后 ${data.pricing.passHours} 小时内再次下载、断点续传都不再扣费。`, { ok: "付款并下载" }))) return;
    try {
      await api("POST", `/api/share/files/${file.id}/buy`);
    } catch (error) { errorDialog(error); return; }
    file.paid = true;
    setTimeout(reload, 1500);
  }
  location.href = url;
}

function priceText(file, data) {
  if (!data.pricing.jcoin || data.pricing.free) return "";
  if (!file.price) return "免费";
  return file.paid ? `已付款（${data.pricing.passHours} 小时内免费）` : `${file.price} ${data.coin}`;
}

function hashLine(file) {
  return el("div", { class: "muted small share-hash" }, "SHA-256 ",
    el("code", { text: file.sha256, title: "点击复制", "data-i18n-skip": "", onclick: async (event) => {
      try { await navigator.clipboard.writeText(file.sha256); event.target.classList.add("copied"); setTimeout(() => event.target.classList.remove("copied"), 1200); }
      catch { /* not a secure page */ }
    } }));
}

function fileActions(file, data, reload) {
  const price = priceText(file, data);
  const actions = el("span", { class: "skin-actions" },
    el("button", { type: "button", text: file.price > 0 && !file.paid ? `下载（${file.price} ${data.coin}）` : "下载",
      title: price, onclick: () => download(file, data, reload) }));
  if (data.canManage) {
    actions.append(
      el("button", { type: "button", class: "ghost", text: file.pinned ? "取消置顶" : "置顶",
        title: file.pinned ? "不再排在最前面" : "在全部文件和它所在的每一级标签里都排在最前面",
        onclick: async () => {
          await api("POST", `/api/share/files/${file.id}/pin`, { pinned: !file.pinned }).catch(errorDialog);
          reload();
        } }),
      el("button", { type: "button", class: "ghost", text: "编辑", onclick: () => openEditor(data, reload, file) }),
      el("button", { type: "button", class: "ghost danger", text: "删除", onclick: async () => {
        if (!(await confirmDialog("删除文件", `删除“${file.title}”？`, { ok: "删除", danger: true }))) return;
        await api("DELETE", `/api/share/files/${file.id}`).catch(errorDialog);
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
        el("div", { class: "muted small", text: file.description }), el("div", { class: "muted small", text: file.filename }), hashLine(file)),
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
    el("p", { class: "muted small", text: `${file.tagPath} · ${fileMeta(file)}` }), hashLine(file),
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

// 校验从别人那里拿到的文件：浏览器里直接算（文件不上传），或用系统自带的命令。
function verifyDialog() {
  const { body, foot, dialog } = openDialog("校验文件的 SHA-256", { wide: true });
  const input = el("input", { type: "file" });
  const expected = el("input", { placeholder: "粘贴这里列出的 SHA-256（可选，用来比对）", spellcheck: "false", "data-i18n-skip": "" });
  const result = el("p", { role: "status" });
  input.addEventListener("change", async () => {
    const chosen = input.files[0];
    if (!chosen) return;
    if (!crypto.subtle) { result.textContent = "浏览器只在 HTTPS 页面里提供这个功能，请用下面的命令校验。"; return; }
    if (chosen.size > 1024 * 1024 * 1024) { result.textContent = "文件超过 1 GB，在浏览器里计算太占内存，请用下面的命令校验。"; return; }
    result.className = "muted";
    result.textContent = "计算中…（文件只在你的电脑上读取，不会上传）";
    try {
      const digest = await crypto.subtle.digest("SHA-256", await chosen.arrayBuffer());
      const hex = [...new Uint8Array(digest)].map((b) => b.toString(16).padStart(2, "0")).join("");
      const want = expected.value.trim().toLowerCase();
      result.className = want ? (want === hex ? "ok" : "error") : "";
      result.replaceChildren(el("code", { text: hex, "data-i18n-skip": "" }), " ",
        want ? (want === hex ? "✔ 一致，文件完好" : "✘ 不一致：文件被改动过或没下载完整，不要使用") : "");
    } catch (error) { result.className = "error"; result.textContent = error.message; }
  });
  body.append(el("div", { class: "stack" },
    el("p", { text: "从其他玩家那里拿到的文件，和这里列出的 SHA-256 一致，就说明和服务器上的文件一模一样。" }),
    expected, input, result,
    el("h3", { text: "用命令校验" }),
    el("dl", { class: "share-verify" },
      el("dt", { text: "Windows（命令提示符）" }), el("dd", {}, el("code", { text: "certutil -hashfile 文件名 SHA256" })),
      el("dt", { text: "Windows（PowerShell）" }), el("dd", {}, el("code", { text: "Get-FileHash 文件名 -Algorithm SHA256" })),
      el("dt", { text: "macOS" }), el("dd", {}, el("code", { text: "shasum -a 256 文件名" })),
      el("dt", { text: "Linux" }), el("dd", {}, el("code", { text: "sha256sum 文件名" }))),
    el("p", { class: "muted small", text: "比对时不区分大小写；certutil 输出的结果中间可能带空格，去掉空格再比。" })));
  foot.append(el("button", { type: "button", class: "ghost", text: "关闭", onclick: () => dialog.close() }));
}

// owner（management.share）：每 MB 多少代币、超过多大开始限速、限速多少
function pricingDialog(data, reload) {
  const { body, foot, dialog } = openDialog("下载价格与限速");
  const p = data.pricing;
  const rate = el("input", { type: "number", min: "0", step: "0.01", value: String(p.coinsPerMb), style: "width:8em" });
  const after = el("input", { type: "number", min: "0", step: "1", value: String(p.throttleAfterMb), style: "width:8em" });
  const speed = el("input", { type: "number", min: "0.01", step: "0.1", value: String(p.throttleMbps), style: "width:8em" });
  const message = el("p", { class: "error", role: "alert" });
  body.append(el("div", { class: "stack" },
    p.jcoin ? null : el("p", { class: "notice muted small", text: "没有安装 module_jcoin（代币）：价格不生效，下载都免费。" }),
    el("label", { class: "row gap" }, `每 MB 收多少${data.coin || "代币"}`, rate),
    el("p", { class: "muted small", text: "按文件大小算，向上取整（0 = 免费）。付款后 24 小时内再次下载、续传不再扣费；管理文件分享的人下载免费。" }),
    el("label", { class: "row gap" }, "文件超过多少 MB 时限速（0 = 不限速）", after),
    el("label", { class: "row gap" }, "超出部分的速度（MB/s）", speed),
    el("p", { class: "muted small", text: "例如 100 MB 和 2 MB/s：前 100 MB 全速，之后按 2 MB/s；每人同时最多 2 个限速下载。" }),
    message));
  foot.append(el("button", { type: "button", class: "ghost", text: "取消", onclick: () => dialog.close() }),
    el("button", { type: "button", text: "保存", onclick: async () => {
      try {
        await api("PUT", "/api/share/settings", { coinsPerMb: Number(rate.value), throttleAfterMb: Math.trunc(Number(after.value)),
          throttleMbps: Number(speed.value) });
        dialog.close(); reload();
      } catch (error) { message.textContent = error.message; }
    } }));
}

function shareNotice(data) {
  const p = data.pricing;
  const parts = [];
  if (p.jcoin && p.coinsPerMb > 0 && !p.free) parts.push(`下载按大小收费：每 MB ${p.coinsPerMb} ${data.coin}` + (data.balance !== null ? `（你有 ${data.balance} ${data.coin}）` : ""));
  if (p.throttleAfterMb > 0 && !p.free) parts.push(`超过 ${p.throttleAfterMb} MB 的部分限速 ${p.throttleMbps} MB/s`);
  return el("div", { class: "share-notice muted small" },
    parts.length ? el("p", { text: parts.join("；") + "。" }) : null,
    el("p", {}, "💡 欢迎下载后直接分享给其他玩家（QQ 群、网盘、U 盘都行），既省大家的代币也减轻服务器负担。每个文件都列出了 SHA-256，拿到别人给的文件后可以",
      el("button", { type: "button", class: "link", text: "校验一下", onclick: verifyDialog }), "，确认和这里的一模一样。"));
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
    el("button", { type: "button", class: "ghost", text: "价格与限速", onclick: () => pricingDialog(data, reload) }),
    state.tag ? el("button", { type: "button", class: "ghost", text: "重命名此标签", title: "文件、下级标签都保留，share/ 里的文件夹一起改名",
      onclick: async () => {
        const tag = data.tags.find((t) => String(t.id) === state.tag);
        const name = await promptDialog("重命名标签", `把标签“${tag ? tag.path : ""}”改名为：`, { value: tag ? tag.name : "", ok: "改名" });
        if (name === null || !name.trim()) return;
        await api("PATCH", `/api/share/tags/${state.tag}`, { name: name.trim() }).then(reload).catch(errorDialog);
      } }) : null,
    state.tag ? el("button", { type: "button", class: "ghost danger", text: "删除此标签（需为空）", onclick: async () => {
      await api("DELETE", `/api/share/tags/${state.tag}`).then(() => { state.tag = ""; reload(); }).catch(errorDialog);
    } }) : null) : null;
  app.replaceChildren(el("div", { class: "share" },
    el("aside", { class: "card" }, el("h2", { text: "标签" }), tagTree(data.tags, (id) => { state.tag = id; reload(); })),
    el("section", { class: "card" },
      el("header", {}, el("h2", { text: "文件分享" }), manage),
      shareNotice(data),
      el("div", { class: "row gap" }, search, uploader, sort, views), exts, body)));
}
