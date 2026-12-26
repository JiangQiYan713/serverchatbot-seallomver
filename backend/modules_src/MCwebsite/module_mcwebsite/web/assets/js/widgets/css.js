// 自定义 CSS：我的 CSS 是 3 个槽位（编辑、下载、启用、请求上传、清空），启用中的槽位按钮变灰；
// 启用空槽位 = 网页默认外观。示例 CSS 只能下载。公共 CSS 库（含网站内置的外观）
// 点按钮才在弹窗里加载（列表 / 平铺），不能直接编辑或使用：预览后“加载”到某个槽位（覆盖原内容）。
// 每个“预览”按钮用它自己那份 CSS 画（Shadow DOM，不受当前外观影响）。CSS 开头的 @mcweb-css { … } 是
// 可追溯信息（版本等）；从公共库加载的槽位有新版本时可以更新、忽略这次或不再提醒。“信息”：版本、检查结果，
// 作者和 OP / owner 还能下载、上传新版本；编辑槽位时可以“检查”（../csscheck.js）。
"use strict";
import { codeEditor } from "../codeedit.js";
import { checkCssDialog, checkReport } from "../csscheck.js";
import { scopedSheet, siteSheet } from "../cssscope.js";
import { alertDialog, api, confirmDialog, el, errorDialog, me, openDialog, reloadUserCss, size, time } from "../core.js";
import { t } from "../i18n.js";

let libraryFilter = "";
let previewing = "";
let libraryView = localStorage.getItem("mcweb-css-library-view") === "grid" ? "grid" : "list";

function download(name, text) {
  const url = URL.createObjectURL(new Blob([text], { type: "text/css" }));
  const link = el("a", { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function fileName(title, fallback) {
  return `${(title || fallback).replace(/[\\/:*?"<>|\s]+/g, "_")}.css`;
}

function stopPreview() {
  previewing = "";
  reloadUserCss();
}

// 可追溯信息（@mcweb-css 注释）：键值对
function metaLine(meta) {
  if (!meta || !meta.length) return null;
  return el("div", { class: "css-meta small", translate: "no", "data-i18n-skip": "" },
    ...meta.map(([key, value]) => el("span", {}, el("span", { class: "muted", text: `${key}: ` }), value)));
}

// ---- 预览按钮：用这份 CSS 自己的样子（Shadow DOM 里，:root → :host）
const baseStyles = () => siteSheet("/assets/style.css");
const TILE = new CSSStyleSheet();
TILE.replaceSync(`:host { display: inline-block; vertical-align: middle; }
.tile { display: inline-flex; align-items: center; gap: 6px; padding: 4px 6px; border-radius: var(--radius, 8px);
  background: var(--bg); border: 1px solid var(--border); font-family: var(--font); color: var(--text); }
.tile .dot { width: 10px; height: 10px; border-radius: 50%; background: var(--accent); }
.tile.card { margin: 0; box-shadow: none; }`);
const tileObserver = "IntersectionObserver" in window ? new IntersectionObserver((entries) => {
  for (const entry of entries) {
    if (entry.isIntersecting) { tileObserver.unobserve(entry.target); entry.target.loadStyle(); }
  }
}, { rootMargin: "200px" }) : null;

function previewTile(entry, label, active, onclick) {
  const host = el("span", { class: "css-preview-tile", "data-theme": document.documentElement.dataset.theme || "auto",
    title: `用“${entry.name}”的样子显示` });
  const root = host.attachShadow({ mode: "open" });
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = t(label);   // inside the shadow root: not seen by the page translation
  if (active) button.className = "active";
  button.addEventListener("click", onclick);
  const dot = document.createElement("span");
  dot.className = "dot";
  const frame = document.createElement("span");
  frame.className = "tile card";
  frame.append(dot, button);
  root.append(frame);
  root.adoptedStyleSheets = [TILE];
  host.loadStyle = async () => {
    try {
      const response = await fetch(entry.url, { credentials: "same-origin" });
      const own = scopedSheet(await response.text());
      root.adoptedStyleSheets = [await baseStyles(), TILE, own];
    } catch { /* the plain button stays */ }
  };
  if (tileObserver) tileObserver.observe(host); else host.loadStyle();
  return host;
}

function slotLabel(slot) {
  return slot.empty ? `槽位 ${slot.slot}（空）` : `槽位 ${slot.slot} · ${slot.title || "未命名"}`;
}

// ------------------------------------------------------------------ slots

function editSlot(state, slot, done) {
  const { body, foot, close } = openDialog(`编辑槽位 ${slot.slot}`, { wide: true });
  const title = el("input", { maxlength: "32", placeholder: "名称（只给自己看，可不填）", value: slot.title });
  const code = codeEditor({ value: slot.css, rows: 20, placeholder: "/* 例如 :root { --accent: #e67e22; } */" });
  const message = el("p", { class: "error", role: "alert" });
  let dirty = false;
  code.onInput(() => { dirty = true; });
  const file = el("input", { type: "file", accept: ".css,text/css" });
  file.addEventListener("change", async () => {
    const chosen = file.files[0];
    if (!chosen) return;
    if (chosen.size > state.maxBytes) { message.textContent = `CSS 文件不能超过 ${Math.floor(state.maxBytes / 1024)} KB`; return; }
    code.setValue(await chosen.text());
    dirty = true;
    file.value = "";
  });
  body.append(el("div", { class: "stack" },
    el("p", { class: "muted small", text: `保存后${state.active === slot.slot ? "立即生效（这个槽位正在启用）" : "点“启用”才会生效"}。只影响你自己看到的网页；可以覆盖 style.css 里 :root 的变量，下载“示例 CSS”查看所有可以改的地方。` }),
    title, code.node, message));
  const save = async (andEnable) => {
    try {
      let result = await api("PUT", `/api/css/slots/${slot.slot}`, { title: title.value, css: code.value });
      if (andEnable) result = await api("POST", `/api/css/slots/${slot.slot}/enable`);
      dirty = false;
      close();
      done(result);
    } catch (error) { message.textContent = error.message; }
  };
  foot.append(
    el("label", { class: "file", text: "从文件读取" }, file),
    el("button", { type: "button", class: "ghost", text: "检查", title: "和本站最新的网页比较：写错的变量、类名，缺少的变量",
      onclick: () => checkCssDialog(code.value) }),
    el("button", { type: "button", class: "ghost", text: "取消", onclick: async () => {
      if (!dirty || await confirmDialog("放弃修改", "放弃没有保存的修改？", { ok: "放弃", danger: true })) close();
    } }),
    state.active === slot.slot ? "" : el("button", { type: "button", class: "ghost", text: "保存并启用", onclick: () => save(true) }),
    el("button", { type: "button", text: "保存", onclick: () => save(false) }));
}

function requestUpload(state, slot, done) {
  const { body, foot, close } = openDialog(`请求上传：${slotLabel(slot)}`);
  const name = el("input", { maxlength: "32", placeholder: "名称（2–32 个字符，全站不重复）", value: slot.title || "" });
  const category = el("select", {}, el("option", { value: "light", text: "浅色" }), el("option", { value: "dark", text: "深色" }),
    el("option", { value: "other", text: "其它" }));
  category.value = "other";
  const description = el("input", { maxlength: "200", placeholder: "简介（可选）" });
  const update = slot.canUpdateSource ? el("input", { type: "checkbox" }) : null;
  if (update) {
    update.checked = true;
    const sync = () => { name.disabled = update.checked; };
    update.addEventListener("change", sync);
    sync();
  }
  const message = el("p", { class: "error", role: "alert" });
  const reviewed = state.review && me.role !== "op" && me.role !== "owner";
  body.append(el("div", { class: "stack" },
    update ? el("label", { class: "check" }, update, `更新公共库里的“${slot.canUpdateSource}”（不勾选则作为新的一份上传）`) : null,
    name, el("label", { class: "row" }, "分类", category), description,
    reviewed ? el("p", { class: "notice muted small", text: `上传后需要 OP / owner 审核，通过后才会出现在公共库里。上传数量不限，但同时等待审核的最多 ${state.maxPending} 份（你现在有 ${state.pending} 份）。` }) : null,
    message));
  foot.append(el("button", { type: "button", class: "ghost", text: "取消", onclick: close }),
    el("button", { type: "button", text: "上传", onclick: async () => {
      const payload = update && update.checked
        ? { update: true, category: category.value, ...(description.value ? { description: description.value } : {}) }
        : { name: name.value, category: category.value, description: description.value };
      try {
        const result = await api("POST", `/api/css/slots/${slot.slot}/publish`, payload);
        close();
        if (!result.approved) alertDialog("已提交，等待 OP / owner 审核。");
        done();
      } catch (error) { message.textContent = error.message; }
    } }));
}

function slotList(state, redraw) {
  const list = el("ul", { class: "css-list css-slots" });
  for (const slot of state.slots) {
    const active = state.active === slot.slot;
    list.append(el("li", { class: active ? "current" : "" },
      el("div", { class: "css-entry" },
        el("div", { class: "css-entry-title" }, el("strong", { text: `槽位 ${slot.slot}` }),
          el("span", { text: slot.empty ? "（空）" : ` · ${slot.title || "未命名"}` }),
          active ? el("span", { class: "badge owner", text: slot.empty ? "启用中 · 默认外观" : "启用中" }) : null),
        el("div", { class: "muted small", text: slot.empty ? "空槽位：启用它就是网页默认的外观。"
          : [slot.sourceName, size(slot.size), time(slot.updated)].filter(Boolean).join(" · ") }),
        metaLine(slot.meta),
        slot.update ? el("div", { class: "css-update" },
          el("span", { class: "small", text: `公共库里的“${slot.update.name}”有新版本（${time(slot.update.updated)}）` }),
          metaLine(slot.update.meta),
          el("span", { class: "row gap" },
            el("button", { type: "button", class: "small", text: "更新", title: "用新版本覆盖这个槽位（你在槽位里的修改会丢失）",
              onclick: () => tracking(state, slot, "update", redraw, `用新版本覆盖槽位 ${slot.slot}？你在这个槽位里做的修改会丢失。`) }),
            el("button", { type: "button", class: "ghost small", text: "忽略这次", onclick: () => tracking(state, slot, "skip", redraw) }),
            el("button", { type: "button", class: "ghost small", text: "不再提醒", title: "这个槽位以后不再提示更新",
              onclick: () => tracking(state, slot, "mute", redraw) }))) : null,
        slot.noUpdates ? el("div", { class: "muted small" }, "这个槽位不接收更新提醒 ",
          el("button", { type: "button", class: "link small", text: "恢复提醒", onclick: () => tracking(state, slot, "unmute", redraw) })) : null),
      el("span", { class: "skin-actions" },
        el("button", { type: "button", class: "small", text: active ? "启用中" : "启用", disabled: active ? "" : null,
          title: active ? "正在使用这个槽位" : slot.empty ? "启用空槽位：回到网页默认外观" : null,
          onclick: async () => {
            try { Object.assign(state, await api("POST", `/api/css/slots/${slot.slot}/enable`)); stopPreview(); redraw(); }
            catch (error) { errorDialog(error); }
          } }),
        el("button", { type: "button", class: "ghost small", text: "编辑", onclick: () => editSlot(state, slot, (result) => {
          Object.assign(state, result); if (state.active === slot.slot) stopPreview(); redraw();
        }) }),
        el("button", { type: "button", class: "ghost small", text: "下载", disabled: slot.empty ? "" : null,
          onclick: () => download(fileName(slot.title, `css-slot-${slot.slot}`), slot.css) }),
        state.library ? el("button", { type: "button", class: "ghost small", text: "请求上传", disabled: slot.empty ? "" : null,
          title: "上传到公共 CSS 库（玩家上传的需要审核）", onclick: () => requestUpload(state, slot, redraw.library) }) : null,
        el("button", { type: "button", class: "ghost small danger", text: "清空", disabled: slot.empty ? "" : null, onclick: async () => {
          if (!(await confirmDialog("清空槽位", `清空槽位 ${slot.slot}？${active ? "它正在启用，清空后网页回到默认外观。" : ""}`, { ok: "清空", danger: true }))) return;
          try { Object.assign(state, await api("DELETE", `/api/css/slots/${slot.slot}`)); if (active) stopPreview(); redraw(); }
          catch (error) { errorDialog(error); }
        } }))));
  }
  return list;
}

async function tracking(state, slot, action, redraw, question) {
  if (question && !(await confirmDialog("确认", question))) return;
  try {
    Object.assign(state, await api("POST", `/api/css/slots/${slot.slot}/source`, { action }));
    if (action === "update" && state.active === slot.slot) stopPreview();
    redraw();
  } catch (error) { errorDialog(error); }
}

// ------------------------------------------------------------------ library

function loadInto(state, entry, redraw) {
  const { body, foot, close } = openDialog(`加载“${entry.name}”到槽位`);
  const picks = state.slots.map((slot) => {
    const radio = el("input", { type: "radio", name: "css-slot", value: String(slot.slot) });
    return { slot, radio, row: el("label", { class: "check slot-pick" }, radio,
      el("span", {}, slotLabel(slot), state.active === slot.slot ? el("span", { class: "badge owner", text: "启用中" }) : null)) };
  });
  const firstEmpty = picks.find((p) => p.slot.empty) || picks.find((p) => p.slot.slot !== state.active) || picks[0];
  firstEmpty.radio.checked = true;
  const enable = el("input", { type: "checkbox" });
  enable.checked = true;
  const message = el("p", { class: "error", role: "alert" });
  body.append(el("div", { class: "stack" },
    el("p", { class: "muted small", text: "加载会覆盖槽位里原来的 CSS。加载后可以在槽位里继续修改，不会影响公共库。" }),
    ...picks.map((p) => p.row), el("label", { class: "check" }, enable, "加载后启用这个槽位"), message));
  foot.append(el("button", { type: "button", class: "ghost", text: "取消", onclick: close }),
    el("button", { type: "button", text: "加载", onclick: async () => {
      const chosen = picks.find((p) => p.radio.checked).slot;
      if (!chosen.empty && !(await confirmDialog("覆盖槽位", `覆盖${slotLabel(chosen)}？`, { ok: "覆盖", danger: true }))) return;
      try {
        let result = await api("POST", `/api/css/slots/${chosen.slot}/load`, { from: entry.key });
        if (enable.checked) result = await api("POST", `/api/css/slots/${chosen.slot}/enable`);
        Object.assign(state, result);
        close();
        stopPreview();
        redraw();
      } catch (error) { message.textContent = error.message; }
    } }));
}

// 信息: everybody sees the @mcweb-css block, the declared website version and 检查; the author and
// OPs / owners also edit name / category / description, download it and upload a new version
// (from one of their slots or a .css file; players' new versions wait for review).
async function entryInfo(state, entry, done) {
  const view = openDialog(`“${entry.name}”的信息`, { wide: true });
  view.body.append(el("p", { class: "muted", text: "读取中…" }));
  let info;
  try {
    info = await api("GET", `/api/css/library/${entry.id}/info`);
  } catch (error) { view.body.replaceChildren(el("p", { class: "error", text: error.message })); return; }
  const message = el("p", { class: "error", role: "alert" });
  const parts = [
    el("div", { class: "muted small", text: [info.categoryName, info.author, info.updated ? time(info.updated) : "", size(info.size),
      `第 ${info.revision} 版`].filter(Boolean).join(" · ") }),
    info.meta.length ? el("div", {}, el("h3", { text: "可追溯信息（@mcweb-css）" }), metaLine(info.meta))
      : el("p", { class: "muted small", text: "这份 CSS 开头没有 @mcweb-css 可追溯信息。" }),
    el("h3", { text: "检查结果" }), checkReport(info.check),
    info.pendingCheck ? el("div", {}, el("h3", { text: "等待审核的新版本的检查结果" }), checkReport(info.pendingCheck)) : null,
  ];
  if (info.canEdit) {
    const name = el("input", { maxlength: "32", value: info.name });
    const category = el("select", {}, el("option", { value: "light", text: "浅色" }), el("option", { value: "dark", text: "深色" }),
      el("option", { value: "other", text: "其它" }));
    category.value = info.category;
    const description = el("input", { maxlength: "200", placeholder: "简介（可选）", value: info.description });
    parts.unshift(el("div", { class: "stack" }, el("h3", { text: "名称、分类、简介" }), name, el("label", { class: "row" }, "分类", category),
      description, el("span", {}, el("button", { type: "button", class: "small", text: "保存", onclick: async () => {
        try {
          await api("PATCH", `/api/css/library/${info.id}`, { name: name.value, category: category.value, description: description.value });
          message.textContent = "";
          done();
          alertDialog("已保存。");
        } catch (error) { message.textContent = error.message; }
      } }))));
    parts.push(uploadVersion(state, info, () => { view.close(); done(); }, message));
  }
  view.body.replaceChildren(el("div", { class: "stack" }, ...parts.filter(Boolean), message));
  if (info.canDownload) {
    view.foot.append(
      el("button", { type: "button", class: "ghost", text: "下载", title: "下载公共库里现在的内容", onclick: async () => {
        try {
          const response = await fetch(info.url, { credentials: "same-origin" });
          if (!response.ok) throw new Error(`读取失败（${response.status}）`);
          download(fileName(info.name, `css-${info.id}`), await response.text());
        } catch (error) { message.textContent = error.message; }
      } }),
      info.pendingChange ? el("button", { type: "button", class: "ghost", text: "下载待审核的新版本", onclick: async () => {
        try {
          const response = await fetch(`${info.url}?pending=1`, { credentials: "same-origin" });
          if (!response.ok) throw new Error(`读取失败（${response.status}）`);
          download(fileName(`${info.name}-new`, `css-${info.id}-new`), await response.text());
        } catch (error) { message.textContent = error.message; }
      } }) : "");   // native append() would print null
  }
  view.foot.append(el("button", { type: "button", text: "关闭", onclick: view.close }));
}

// 上传新版本: from one of my slots or a .css file
function uploadVersion(state, info, done, message) {
  const source = el("select", {}, ...state.slots.map((slot) => el("option", { value: String(slot.slot), disabled: slot.empty ? "" : null,
    text: slotLabel(slot) })), el("option", { value: "file", text: "从电脑上的 .css 文件…" }));
  const firstFull = state.slots.find((slot) => !slot.empty);
  source.value = firstFull ? String(firstFull.slot) : "file";
  const file = el("input", { type: "file", accept: ".css,text/css" });
  const fileRow = el("label", { class: "file", text: "选择文件" }, file);
  const sync = () => { fileRow.hidden = source.value !== "file"; };
  source.addEventListener("change", sync);
  sync();
  const reviewed = state.review && me.role !== "op" && me.role !== "owner";
  return el("div", { class: "stack css-upload-version" },
    el("h3", { text: "上传新版本" }),
    el("p", { class: "muted small", text: "用新内容替换公共库里的这一份；从它加载过的槽位会收到更新提示。记得先改好开头 @mcweb-css 里的 css-version 和 web。" +
      (reviewed ? "新版本要 OP / owner 审核，通过前大家用的还是现在的内容。" : "") }),
    el("div", { class: "row gap wrap" }, source, fileRow,
      el("button", { type: "button", class: "small", text: "上传新版本", onclick: async () => {
        let payload;
        if (source.value === "file") {
          const chosen = file.files[0];
          if (!chosen) { message.textContent = "请选择文件"; return; }
          if (chosen.size > state.maxBytes) { message.textContent = `CSS 文件不能超过 ${Math.floor(state.maxBytes / 1024)} KB`; return; }
          payload = { css: await chosen.text() };
        } else payload = { slot: Number(source.value) };
        if (!(await confirmDialog("上传新版本", `用新内容替换公共库里的“${info.name}”？`, { ok: "替换" }))) return;
        try {
          const result = await api("PUT", `/api/css/library/${info.id}/content`, payload);
          if (!result.approved) alertDialog("已提交，等待 OP / owner 审核。");
          done();
        } catch (error) { message.textContent = error.message; }
      } })));
}

function library(state, redraw) {
  const box = el("div", { class: "css-library" }, el("p", { class: "muted small", text: "读取公共库…" }));
  const query = libraryFilter ? `?category=${libraryFilter}` : "";
  api("GET", "/api/css/library" + query).then((lib) => {
    const filters = el("div", { class: "chips" }, ...[["", "全部"], ...Object.entries(lib.categories)].map(([key, name]) =>
      el("button", { type: "button", class: "chip" + (libraryFilter === key ? " active" : ""), text: name,
        onclick: () => { libraryFilter = key; redraw.library(); } })));
    const toggle = el("div", { class: "chips css-view-toggle" }, ...[["list", "☰ 列表"], ["grid", "▦ 平铺"]].map(([key, label]) =>
      el("button", { type: "button", class: "chip" + (libraryView === key ? " active" : ""), text: label, onclick: () => {
        libraryView = key; localStorage.setItem("mcweb-css-library-view", key); redraw.library();
      } })));
    const list = el("ul", { class: `css-list css-library-${libraryView}` });
    for (const entry of lib.entries) {
      const waiting = !entry.approved;
      const shown = previewing === entry.key;
      list.append(el("li", { class: (shown ? "current" : "") + (waiting || entry.pendingChange ? " pending" : "") },
        el("div", { class: "css-entry" },
          el("div", { class: "css-entry-title" }, el("strong", { text: entry.name }), el("span", { class: "badge", text: entry.categoryName }),
            entry.builtin ? el("span", { class: "badge", text: "内置" }) : null,
            shown ? el("span", { class: "badge owner", text: "预览中" }) : null,
            waiting ? el("span", { class: "badge warn", text: "待审核" }) : null,
            entry.pendingChange ? el("span", { class: "badge warn", text: "更新待审核" }) : null),
          el("div", { class: "muted small", text: [entry.description, entry.author, entry.updated ? time(entry.updated) : "", size(entry.size)].filter(Boolean).join(" · ") }),
          metaLine(entry.meta)),
        el("span", { class: "skin-actions" },
          previewTile(entry, shown ? "结束预览" : "预览", shown, () => {
            if (shown) stopPreview();
            else { previewing = entry.key; document.getElementById("user-css").href = `${entry.url}?t=${Date.now()}`; }
            redraw.library();
          }),
          entry.pendingChange && (entry.canReview || entry.mine) ? el("button", { type: "button", class: "ghost small", text: "预览更新",
            title: "临时套用等待审核的新内容", onclick: () => {
              previewing = entry.key + ":pending";
              document.getElementById("user-css").href = `${entry.url}?pending=1&t=${Date.now()}`;
              redraw.library();
            } }) : null,
          el("button", { type: "button", class: "small", text: "加载", title: "复制到自己的一个槽位（覆盖原内容）", onclick: () => loadInto(state, entry, redraw) }),
          entry.canReview && (waiting || entry.pendingChange) ? el("button", { type: "button", class: "small", text: "通过", onclick: async () => {
            await api("POST", `/api/css/library/${entry.id}/review`, { approve: true }).catch(errorDialog);
            redraw.library();
          } }) : null,
          entry.canReview && (waiting || entry.pendingChange) ? el("button", { type: "button", class: "ghost small danger", text: "驳回",
            title: waiting ? "删除这份待审核的 CSS" : "丢弃等待审核的更新", onclick: async () => {
              if (!(await confirmDialog("驳回", waiting ? `驳回并删除“${entry.name}”？` : `丢弃“${entry.name}”等待审核的更新？`, { ok: "驳回", danger: true }))) return;
              await api("POST", `/api/css/library/${entry.id}/review`, { approve: false }).catch(errorDialog);
              redraw.library();
            } }) : null,
          entry.builtin ? null : el("button", { type: "button", class: "ghost small", text: "信息",
            title: entry.canEdit ? "版本、检查结果；修改名称和简介、下载、上传新版本" : "版本和检查结果",
            onclick: () => entryInfo(state, entry, redraw.library) }),
          entry.canEdit ? el("button", { type: "button", class: "ghost small danger", text: "删除", onclick: async () => {
            if (!(await confirmDialog("从公共库删除", `从公共库删除“${entry.name}”？已经加载到槽位里的副本不受影响。`, { ok: "删除", danger: true }))) return;
            await api("DELETE", `/api/css/library/${entry.id}`).catch(errorDialog);
            redraw.library();
          } }) : null)));
    }
    if (!lib.entries.length) list.append(el("li", { class: "muted", text: "这个分类还没有 CSS。" }));
    const notes = [lib.review ? "玩家上传的 CSS 经 OP / owner 审核后才会出现在公共库里。" : "",
      lib.pendingReview ? `${lib.pendingReview} 份等待审核。` : ""].filter(Boolean).join(" ");
    box.replaceChildren(el("div", { class: "row gap wrap css-library-tools" }, filters, toggle), list,
      notes ? el("p", { class: "muted small", text: notes }) : "");
  }).catch((error) => box.replaceChildren(el("p", { class: "error", text: error.message })));
  return box;
}

// ------------------------------------------------------------------ widget

export function renderCss(data) {
  const state = { ...data };
  const root = el("div", { class: "css-widget" });
  const slotsBox = el("div");
  let libraryBox = null;      // inside the 公共 CSS 库 dialog while it is open
  const using = el("p", { class: "css-using small" });
  const gap = el("input", { type: "checkbox" });
  gap.checked = state.gap;
  gap.addEventListener("change", async () => {
    try {
      await api("PUT", "/api/css/gap", { gap: gap.checked });
      me.settings.layout.gap = gap.checked;
      for (const card of document.querySelectorAll("#app .board > .card")) {
        const item = me.settings.layout.tabs.flatMap((t) => t.widgets).find((w) => w.id === card.dataset.widget);
        if (item) card.classList.toggle("no-gap", !(item.gap === null || item.gap === undefined ? gap.checked : item.gap));
      }
    } catch (error) { gap.checked = !gap.checked; errorDialog(error); }
  });
  function drawSlots() {
    const active = state.slots.find((s) => s.slot === state.active);
    using.replaceChildren(el("span", { class: "muted", text: "当前使用：" }),
      el("strong", { text: active ? (active.empty ? `槽位 ${active.slot}（空槽位 · 网页默认外观）` : slotLabel(active)) : "网页默认外观" }));
    slotsBox.replaceChildren(slotList(state, redraw));
  }
  function drawLibrary() {
    if (libraryBox && libraryBox.isConnected) libraryBox.replaceChildren(library(state, redraw));
  }
  function openLibrary() {
    const view = openDialog("公共 CSS 库", { wide: "xl", onClose: () => { libraryBox = null; } });
    view.tools.append(el("p", { class: "muted small", text: "公共库里的 CSS 不能直接使用：先预览（每个预览按钮就是那份 CSS 的样子），满意后“加载”到自己的槽位。带“内置”标记的是网站自带的外观（跟随系统、浅色、深色，以及草地、海洋、纸张、高对比、下界、末地）。" }));
    libraryBox = el("div");
    view.body.append(libraryBox);
    drawLibrary();
  }
  function redraw() { reloadUserCss(); drawSlots(); drawLibrary(); }
  redraw.library = () => { drawLibrary(); api("GET", "/api/css/slots").then((s) => { Object.assign(state, s); drawSlots(); }).catch(() => {}); };
  drawSlots();
  root.append(...[
    using,
    el("div", { class: "row gap wrap" },
      el("label", { class: "check" }, gap, "组件与网格线之间留出间隙"),
      el("button", { type: "button", class: "ghost small", text: "下载示例 CSS", title: "网页所有可以修改的变量和元素（带说明）",
        onclick: async () => {
          try {
            const response = await fetch("/api/css/example.css", { credentials: "same-origin" });
            if (!response.ok) throw new Error(`读取失败（${response.status}）`);
            download("示例CSS.css", await response.text());
          } catch (error) { errorDialog(error); }
        } })),
    el("h3", { text: "我的 CSS（3 个槽位）" }), slotsBox,
    state.library !== false ? el("button", { type: "button", class: "ghost", text: "公共 CSS 库…", title: "打开公共 CSS 库（预览、加载、审核）",
      onclick: openLibrary }) : null,
    // 2.12.0-beta.4：长说明默认收起
    el("details", { class: "css-help" }, el("summary", { class: "small", text: "说明" }),
      el("p", { class: "muted small", text: "CSS 开头的 @mcweb-css { … } 一段记录版本等可追溯信息（见示例 CSS；浏览器会跳过它，不影响外观，请不要删掉）。“编辑”里的“检查”和公共库的“信息”会按它写的网页版本检查缺少和写错的地方。从公共库加载的槽位在作者更新后会提示，可以更新、忽略这次或不再提醒。" }))].filter(Boolean));
  return root;
}
