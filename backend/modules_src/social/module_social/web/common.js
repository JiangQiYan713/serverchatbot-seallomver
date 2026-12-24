// module_social 网页的公共部分：请求、安全的富文本 / Markdown 渲染、个人主页弹窗、聊天视图（气泡、编辑、协管、红包、轮询）。
// 所有文字都用 textContent / DOM 写入，不使用 innerHTML。
"use strict";
import * as core from "/assets/js/core.js";
import { api, el, me, openDialog } from "/assets/js/core.js";
import { scopedSheet, siteSheet } from "/assets/js/cssscope.js";
import { translateTree } from "/assets/js/i18n.js";

export const BASE = "/api/ext/social/";
export const call = (method, path, body) => api(method, BASE + path, body);

// The page's own stylesheet for these widgets, before the player's CSS so it can be restyled.
(function addStylesheet() {
  if (document.getElementById("social-css")) return;
  const link = el("link", { rel: "stylesheet", href: "/ext/social/social.css", id: "social-css" });
  const user = document.getElementById("user-css");
  if (user) user.before(link); else document.head.append(link);
})();

// a status line under a form, and a click handler that shows an error there instead of throwing
export const message = () => el("p", { class: "muted small", role: "status" });
export const tryRun = (out, fn, after) => async () => {
  try { const result = await fn(); if (after) after(result); } catch (error) { out.textContent = error.message; }
};

// a confirmation in the page's look (MCwebsite 2.5.1+; older versions: the browser's box);
// confirmed() throws "已取消" when declined (for tryRun handlers)
export const confirmDialog = (title, text, { ok = "确认", danger = true } = {}) => core.confirmDialog
  ? core.confirmDialog(title, text, { ok, danger }) : Promise.resolve(window.confirm(text));
// MCwebsite older than 2.5.2 has no alertDialog / promptDialog: the browser's own boxes then.
export const alertDialog = (text) => core.alertDialog ? core.alertDialog(text) : Promise.resolve(window.alert(text));
export const errorDialog = (error) => core.errorDialog ? core.errorDialog(error) : Promise.resolve(window.alert(error.message));
export const promptDialog = (title, label, options = {}) => core.promptDialog
  ? core.promptDialog(title, label, options) : Promise.resolve(window.prompt(label, options.value || ""));
export const confirmed = async (...args) => { if (!(await confirmDialog(...args))) throw new Error("已取消"); };
const forgiveAndUnblock = async (name) => {
  if (!(await forgiveDialog(name))) throw new Error("已取消");
  await call("DELETE", `block/${encodeURIComponent(name)}`);
};


export async function upload(path, file) {
  const response = await fetch(BASE + path, {
    method: "POST", credentials: "same-origin", body: file,
    headers: { "X-Requested-With": "mcweb", "Content-Type": file.type || "application/octet-stream",
      "X-File-Name": encodeURIComponent(file.name || "file") },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `上传失败（${response.status}）`);
  return data;
}

export function download(filename, content, type) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = el("a", { href: url, download: filename });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function avatar(name, src, onclick) {
  return el("img", { class: "social-avatar", src: src || `/api/head/${encodeURIComponent(name)}.png`, alt: "",
    title: name, loading: "lazy", onclick: onclick || (() => openProfile(name)) });
}

// 发消息: shows the 私信 widget (switching to its tab) and opens the conversation with ``name``.
export function openDirectMessage(name) {
  const deliver = () => {
    const card = document.querySelector(".card.widget-social_dm");
    if (!card) return false;
    card.scrollIntoView({ behavior: "smooth", block: "center" });
    window.dispatchEvent(new CustomEvent("social:dm", { detail: name }));
    return true;
  };
  document.querySelectorAll("dialog[open]").forEach((d) => d.close());
  if (deliver()) return;
  const tab = (me.settings && me.settings.layout ? me.settings.layout.tabs : []).find((t) => t.widgets.some((w) => w.id === "social_dm"));
  if (!tab) {
    alertDialog("还没有把“私信”组件放进页面：点右上角“组件箱”，把“私信”放进一个标签页后再试。");
    return;
  }
  window.socialPendingDm = name;     // the 私信 widget opens it when it is drawn
  location.hash = `#tab=${tab.id}`;
}

// Forgiving someone on the blacklist asks too, but kindly (1.7.2).
export const forgiveDialog = (name) => confirmDialog("原谅",
  `原谅 ${name}？\n愿你们放下过节、重归于好，以后相处愉快 🌸\n原谅后 TA 可以重新关注你，你也会重新看到 TA 的消息；互相关注成为好友后可以互发私信。`,
  { ok: "原谅 TA", danger: false });

// The red "!" that unfolds into 拉黑 while the pointer is on it; asks before blocking.
export function blockButton(name, after) {
  return el("button", { type: "button", class: "social-block", title: `拉黑 ${name}`, "aria-label": `拉黑 ${name}`, onclick: async () => {
    if (!(await confirmDialog("拉黑", `拉黑 ${name}？\n你们互相的关注都会被取消，TA 不能再关注你、给你发私信，你也看不到 TA 的消息。可以在“黑名单”里原谅。`, { ok: "确认拉黑" }))) return;
    try { await call("POST", "block", { name }); if (after) after(); } catch (error) { errorDialog(error); }
  } }, el("span", { class: "social-block-mark", text: "!" }), el("span", { class: "social-block-text", text: "拉黑" }));
}

export function nameLink(name) {
  return el("button", { type: "button", class: "link social-name", text: name, title: "查看个人主页", onclick: () => openProfile(name) });
}

// ------------------------------------------------------------------ rich text (the backend's allow-listed HTML)

const RICH_TAGS = { B: "b", I: "i", U: "u", DEL: "del", CODE: "code" };

export function richNode(html) {
  const doc = new DOMParser().parseFromString(`<div>${html || ""}</div>`, "text/html");
  const out = el("span", { class: "social-rich" });
  const walk = (source, target) => {
    for (const node of source.childNodes) {
      if (node.nodeType === Node.TEXT_NODE) { target.append(document.createTextNode(node.nodeValue)); continue; }
      if (node.nodeType !== Node.ELEMENT_NODE) continue;
      if (node.tagName === "BR") { target.append(el("br")); continue; }
      let copy = null;
      if (RICH_TAGS[node.tagName]) copy = el(RICH_TAGS[node.tagName]);
      else if (node.tagName === "FONT" && /^#[0-9a-fA-F]{6}$/.test(node.getAttribute("color") || "")) {
        copy = el("span");
        copy.style.color = node.getAttribute("color");
      } else if (node.tagName === "SPAN") {
        copy = el("span");
        const color = node.getAttribute("data-mx-color");
        if (color && /^#[0-9a-fA-F]{6}$/.test(color)) copy.style.color = color;
        if (node.hasAttribute("data-mx-spoiler")) spoiler(copy);
      }
      if (copy) { walk(node, copy); target.append(copy); } else walk(node, target);
    }
  };
  walk(doc.body.firstChild, out);
  return out;
}

// ------------------------------------------------------------------ Markdown (+ {{变量}})
// Blocks: # 标题, 段落, > 引用 (anything inside), - / 1. / - [ ] 列表 (indent 2 spaces to nest), ``` 代码块 ```,
// | 表格 | (GFM, :--: alignment), <details><summary>折叠</summary> … </details>, --- 分隔线, === 分页 === pages.
// Inline: **粗体** *斜体* __下划线__ ~~删除线~~ ||剧透|| `代码` [链接](https://…) {{变量}} \转义, and the
// HTML the toolbar writes: <span data-mx-color="#RRGGBB"> (文字颜色) <span data-mx-bg-color="#RRGGBB"> (底纹)
// <font color> <b> <i> <u> <s> <del> <code> <sub> <sup> <mark> <br>. Everything is built as DOM nodes from an
// allow-list: no other HTML, only http(s) links, only #RRGGBB colours.

const INLINE = new RegExp([
  String.raw`(\{\{\s*[A-Za-z0-9_.]+(?:\s+[^{}\s]+){0,3}\s*\}\})`,               // 1 {{变量}}
  String.raw`\\([\\\x60*_~|\[\]()<>{}#+\-.!=])`,                                   // 2 \escape
  String.raw`\x60([^\x60]+)\x60`,                                                   // 3 `code`
  String.raw`\*\*(.+?)\*\*`,                                                       // 4 **bold**
  String.raw`__(.+?)__`,                                                           // 5 __underline__
  String.raw`~~(.+?)~~`,                                                           // 6 ~~strike~~
  String.raw`\|\|(.+?)\|\|`,                                                       // 7 ||spoiler||
  String.raw`\*([^*\s](?:.*?[^*\s])?)\*`,                                          // 8 *italic*
  String.raw`\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)`,                                // 9, 10 [text](url)
  String.raw`<(\/?)(b|strong|i|em|u|s|del|strike|code|sub|sup|mark|span|font|br)\b([^<>]*)>`,  // 11–13 HTML
].join("|"), "i");
const COLOR = /^#[0-9a-fA-F]{6}$/;
// 1.9: links the backend found suspicious in someone else's profile (guard.py): shown as text only
let BLOCKED = new Set();
const ATTRIBUTE = /([\w-]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g;
const TAGS = { b: "strong", strong: "strong", i: "em", em: "em", u: "u", s: "del", del: "del", strike: "del", code: "code",
  sub: "sub", sup: "sup", mark: "mark", span: "span", font: "span" };

function spoiler(node) {   // 剧透: hidden until clicked (in game: &k)
  node.classList.add("social-spoiler");
  node.title = "剧透：点一下显示";
  node.addEventListener("click", (event) => { event.stopPropagation(); node.classList.toggle("revealed"); });
  return node;
}

function htmlTag(name, raw) {
  const node = el(TAGS[name]);
  const attrs = {};
  for (const [, key, a, b, c] of raw.matchAll(ATTRIBUTE)) attrs[key.toLowerCase()] = a ?? b ?? c ?? "";
  const color = attrs["data-mx-color"] || (name === "font" ? attrs.color : "");
  const background = attrs["data-mx-bg-color"];
  if (color && COLOR.test(color)) node.style.color = color;
  if (background && COLOR.test(background)) {
    node.style.backgroundColor = background;
    node.classList.add("social-md-bg");
    if (!(color && COLOR.test(color))) {   // readable on the highlight in light and dark looks alike
      const [r, g, b] = [1, 3, 5].map((i) => parseInt(background.slice(i, i + 2), 16));
      node.style.color = 0.299 * r + 0.587 * g + 0.114 * b > 150 ? "#1d2330" : "#ffffff";
    }
  }
  if (name === "span" && "data-mx-spoiler" in attrs) spoiler(node);
  return node;
}

function inline(text, variable) {
  const root = document.createDocumentFragment();
  const stack = [{ node: root, name: "" }];          // open HTML tags; unclosed ones end with the line
  const put = (node) => stack[stack.length - 1].node.append(node);
  let rest = text;
  while (rest) {
    const match = INLINE.exec(rest);
    if (!match) { put(document.createTextNode(rest)); break; }
    if (match.index) put(document.createTextNode(rest.slice(0, match.index)));
    if (match[1]) put(variable(match[1]));
    else if (match[2]) put(document.createTextNode(match[2]));
    else if (match[3]) put(el("code", { text: match[3] }));
    else if (match[4]) put(el("strong", {}, inline(match[4], variable)));
    else if (match[5]) put(el("u", {}, inline(match[5], variable)));
    else if (match[6]) put(el("del", {}, inline(match[6], variable)));
    else if (match[7]) put(spoiler(el("span", {}, inline(match[7], variable))));
    else if (match[8]) put(el("em", {}, inline(match[8], variable)));
    else if (match[9] && BLOCKED.has(match[10])) put(el("span", { class: "social-md-blocked" }, inline(match[9], variable)));
    else if (match[9]) put(el("a", { href: match[10], target: "_blank", rel: "noopener noreferrer nofollow" }, inline(match[9], variable)));
    else if (match[12]) {
      const name = match[12].toLowerCase();
      if (name === "br") put(el("br"));
      else if (!match[11]) { const node = htmlTag(name, match[13]); put(node); stack.push({ node, name }); }
      else {
        const at = stack.map((s) => s.name).lastIndexOf(name);
        if (at > 0) stack.length = at;
      }
    }
    rest = rest.slice(match.index + match[0].length);
  }
  return [root];
}

const PAGE = /^\s*={3,}\s*(?:分页|分頁|page)\s*(?:[:：]\s*(.*?))?\s*=*\s*$/i;
const FENCE = /^\s*(```+|~~~+)\s*([\w+#.-]*)\s*$/;
const TABLE_RULE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
const LIST = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;

function cells(line) {
  const out = [];
  let cell = "";
  const text = line.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "");
  for (let i = 0; i < text.length; i++) {
    if (text[i] === "\\" && text[i + 1] === "|") { cell += "|"; i++; } else if (text[i] === "|") { out.push(cell.trim()); cell = ""; } else cell += text[i];
  }
  out.push(cell.trim());
  return out;
}

function table(lines, variable) {
  const align = cells(lines[1]).map((c) => c.startsWith(":") && c.endsWith(":") ? "center" : c.endsWith(":") ? "right" : c.startsWith(":") ? "left" : "");
  const row = (line, tag) => el("tr", {}, ...align.map((a, i) => {
    const cell = el(tag, {}, inline(cells(line)[i] ?? "", variable));
    if (a) cell.style.textAlign = a;
    return cell;
  }));
  return el("div", { class: "social-md-table" }, el("table", {}, el("thead", {}, row(lines[0], "th")),
    el("tbody", {}, ...lines.slice(2).map((line) => row(line, "td")))));
}

function blocks(lines, variable, target, depth = 0) {
  let paragraph = [];
  const flush = () => {
    if (!paragraph.length) return;
    const p = el("p");
    paragraph.forEach((line, i) => { if (i) p.append(el("br")); p.append(...inline(line.trim(), variable)); });
    target.append(p);
    paragraph = [];
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    let match;
    if ((match = FENCE.exec(line))) {
      flush();
      const code = [];
      for (i++; i < lines.length && !(lines[i].trim().startsWith(match[1]) && !lines[i].trim().slice(match[1].length).trim()); i++) code.push(lines[i]);
      target.append(el("pre", { class: "social-md-code", "data-lang": match[2] || null }, el("code", { text: code.join("\n") })));
    } else if (!line.trim()) {
      flush();
    } else if (depth < 8 && (match = /^\s*<details(\s+open)?\s*>\s*(.*)$/i.exec(line))) {
      flush();
      const body = [];
      let summary = "", level = 1, first = match[2];
      const take = (text) => {   // <summary>…</summary> right after <details>
        const s = /^\s*<summary>(.*?)<\/summary>\s*(.*)$/i.exec(text);
        if (s && !summary && !body.length) { summary = s[1]; return s[2]; }
        return text;
      };
      first = take(first);
      if (first.trim()) body.push(first);
      for (i++; i < lines.length; i++) {
        if (/^\s*<details\b/i.test(lines[i])) level++;
        if (/^\s*<\/details>\s*$/i.test(lines[i]) && !--level) break;
        const text = body.length || summary ? lines[i] : take(lines[i]);
        if (text.trim() || body.length) body.push(text);
      }
      const box = el("details", { class: "social-md-details", open: match[1] ? "" : null },
        el("summary", {}, summary.trim() ? inline(summary.trim(), variable) : "展开"));
      blocks(body, variable, box, depth + 1);
      target.append(box);
    } else if ((match = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line))) {
      flush();
      target.append(el(`h${Math.min(6, match[1].length + 2)}`, {}, inline(match[2], variable)));
    } else if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) {
      flush();
      target.append(el("hr"));
    } else if (line.includes("|") && i + 1 < lines.length && lines[i + 1].includes("|") && TABLE_RULE.test(lines[i + 1])) {
      flush();
      const rows = [line, lines[i + 1]];
      for (i += 2; i < lines.length && lines[i].includes("|") && lines[i].trim(); i++) rows.push(lines[i]);
      i--;
      target.append(table(rows, variable));
    } else if (depth < 8 && /^\s*>/.test(line)) {
      flush();
      const quoted = [];
      for (; i < lines.length && /^\s*>/.test(lines[i]); i++) quoted.push(lines[i].replace(/^\s*>\s?/, ""));
      i--;
      const quote = el("blockquote");
      blocks(quoted, variable, quote, depth + 1);
      target.append(quote);
    } else if (LIST.test(line)) {
      flush();
      const items = [];
      for (; i < lines.length && (LIST.test(lines[i]) || (/^\s{2,}\S/.test(lines[i]) && items.length)); i++) items.push(lines[i]);
      i--;
      target.append(list(items, variable, depth));
    } else {
      paragraph.push(line);
    }
  }
  flush();
}

// Lines of a list: items by indent; deeper lines (2+ spaces more) belong to the item above (nested lists, text)
function list(lines, variable, depth) {
  const base = LIST.exec(lines[0]);
  const indent = base[1].length;
  const ordered = /\d/.test(base[2]);
  const node = el(ordered ? "ol" : "ul");
  if (ordered && parseInt(base[2], 10) !== 1) node.setAttribute("start", String(parseInt(base[2], 10)));
  let item = null, inner = [];
  const close = () => { if (item && inner.length) blocks(inner.map((l) => l.slice(Math.min(l.search(/\S/), indent + 2))), variable, item, depth + 1); inner = []; };
  for (const line of lines) {
    const match = LIST.exec(line);
    if (match && match[1].length <= indent + 1 && /\d/.test(match[2]) === ordered) {
      close();
      let text = match[3];
      const task = /^\[([ xX])\]\s+(.*)$/.exec(text);
      item = el("li", task ? { class: "social-md-task" } : {});
      if (task) { item.append(el("input", { type: "checkbox", disabled: "", checked: task[1] === " " ? null : "" }), " "); text = task[2]; }
      item.append(...inline(text, variable));
      node.append(item);
    } else if (match && match[1].length <= indent + 1) {      // another kind of list at the same level
      close();
      item = null;
      break;
    } else inner.push(line);
  }
  close();
  if (item === null && lines.length) {   // mixed bullets / numbers at one level: render the rest after this list
    const at = lines.findIndex((l, i) => i && LIST.exec(l) && LIST.exec(l)[1].length <= indent + 1 && /\d/.test(LIST.exec(l)[2]) !== ordered);
    const box = document.createDocumentFragment();
    box.append(node);
    blocks(lines.slice(at), variable, box, depth + 1);
    return box;
  }
  return node;
}

// variable(token) → a Node for "{{名称 参数}}" (the token text itself when unknown).
// Lines "=== 分页 ===" (or "=== 分页：标题 ===") split it into pages with 上一页 / 下一页 and page buttons;
// options.page: the page shown first (0-based); options.nav: where the page buttons go (the profile
// popup's side column) instead of above the text.
export function markdown(source, variable = (t) => document.createTextNode(t), options = {}) {
  const root = el("div", { class: "social-markdown" });
  const lines = String(source || "").replace(/\r/g, "").split("\n");
  const pages = [{ title: "", lines: [] }];
  let fenced = null;
  for (const line of lines) {
    const fence = FENCE.exec(line);
    if (fence && !fenced) fenced = fence[1]; else if (fenced && line.trim().startsWith(fenced) && !line.trim().slice(fenced.length).trim()) fenced = null;
    const page = !fenced && PAGE.exec(line);
    if (page) pages.push({ title: (page[1] || "").trim(), lines: [] }); else pages[pages.length - 1].lines.push(line);
  }
  if (pages.length === 1) { blocks(lines, variable, root); return root; }
  const names = pages.map((p, i) => p.title || (/^\s*#{1,6}\s+(.+?)\s*#*\s*$/m.exec(p.lines.join("\n")) || [])[1] || `第 ${i + 1} 页`);
  const bodies = pages.map((p) => { const box = el("div", { class: "social-md-page" }); blocks(p.lines, variable, box); return box; });
  let current = Math.max(0, Math.min(pages.length - 1, options.page || 0));
  const tabs = el("nav", { class: "social-md-pages", "aria-label": "分页" });
  const counter = el("span", { class: "muted small" });
  const prev = el("button", { type: "button", class: "ghost small", text: "‹ 上一页", onclick: () => show(current - 1, true) });
  const next = el("button", { type: "button", class: "ghost small", text: "下一页 ›", onclick: () => show(current + 1, true) });
  const buttons = names.map((name, i) => el("button", { type: "button", class: "ghost small", onclick: () => show(i, Boolean(options.nav)) },
    el("span", { translate: "no" }, inline(name, variable))));
  tabs.append(...buttons);
  const show = (index, scroll) => {
    current = Math.max(0, Math.min(pages.length - 1, index));
    bodies.forEach((b, i) => { b.hidden = i !== current; });
    buttons.forEach((b, i) => { b.classList.toggle("active", i === current); b.setAttribute("aria-current", i === current ? "page" : "false"); });
    prev.disabled = current === 0;
    next.disabled = current === pages.length - 1;
    counter.textContent = `${current + 1} / ${pages.length}`;
    if (scroll) (options.nav ? root : tabs).scrollIntoView({ block: options.nav ? "start" : "nearest" });
  };
  root.classList.add("paged");
  if (options.nav) options.nav.append(tabs);
  root.append(...(options.nav ? [] : [tabs]), ...bodies, el("div", { class: "social-md-pager" }, prev, counter, next));
  show(current);
  return root;
}

// ------------------------------------------------------------------ 个人主页弹窗

function profileVariable(data) {
  return (token) => {
    const match = /^\{\{\s*([A-Za-z0-9_.]+)((?:\s+[^{}\s]+){0,3})\s*\}\}$/.exec(token);
    if (!match) return document.createTextNode(token);
    const name = match[1];
    const words = [], named = {};
    for (const word of match[2].trim().split(/\s+/).filter(Boolean)) {
      const at = word.indexOf("=");
      if (at > 0) named[word.slice(0, at)] = word.slice(at + 1); else words.push(word);
    }
    const vars = data.vars || {};
    if (name === "head") return el("img", { class: "social-md-head", src: data.avatar, alt: data.name });
    if (name.toLowerCase() === "skin_3d") {   // the owner's 3D viewer settings, not the visitor's
      const box = el("div", { class: "social-md-skin3d" });
      import("/assets/js/skinviewer.js").then((m) => box.append(m.skinViewer3D(data.name, data.skin3d)))
        .catch((e) => box.replaceChildren(el("p", { class: "error", text: e.message })));
      return box;
    }
    if (name === "skin") return el("img", { class: "social-md-skin", src: `/api/head/${encodeURIComponent(data.name)}.png?body=1`, alt: `${data.name} 的皮肤` });
    if (name === "image" || name === "gif" || name === "file") {
      const item = (data.attachments || {})[(words[0] || "").toLowerCase()];
      if (!item) return el("span", { class: "muted small", text: `[没有附件 ${words[0] || ""}]` });
      if (name === "file" || item.kind === "file") return el("a", { href: item.url, class: "social-md-file", text: `📎 ${item.filename}` });
      return el("img", { class: "social-md-image", src: item.url, alt: item.filename, loading: "lazy" });
    }
    if (name === "inventory") {
      const box = el("div", { class: "social-md-inventory" });
      const server = named.server || (data.inventoryServers || [])[0] || "";
      import("/assets/js/widgets/inventory.js").then((m) => m.loadInventory(box, data.name, server))
        .catch((e) => box.replaceChildren(el("p", { class: "error", text: e.message })));
      return box;
    }
    if (name === "papi") {
      const papi = vars.papi || {};
      const key = named.server ? `${words[0]}@${named.server}` : words[0];
      return el("span", { class: "social-md-var", text: String(papi[key] ?? papi[words[0]] ?? "—") });
    }
    if (name in vars) return el("span", { class: "social-md-var", text: String(vars[name]) });
    return document.createTextNode(token);
  };
}

export function renderProfileBody(data, options = {}) {
  if (!data.canView) return el("p", { class: "muted", text: `${data.name} 没有对你公开个人主页。` });
  if (!data.markdown.trim()) return el("p", { class: "muted", text: `${data.name} 还没有写个人主页。` });
  BLOCKED = new Set(data.blockedLinks || []);
  try { return markdown(data.markdown, profileVariable(data), options); } finally { BLOCKED = new Set(); }
}

// The side column's facts (not written by the owner): online, team, follows.
function profileFacts(data) {
  const vars = data.vars || {};
  const rows = [["现在", vars.online], ["团队", vars.team && vars["team.level"] !== "—" ? `${vars.team}（${vars["team.level"]} 级）` : vars.team],
    ["关注", vars.following], ["粉丝", vars.followers], ["好友", vars.friends]].filter(([, value]) => value !== undefined && value !== "");
  return rows.length ? el("dl", { class: "social-profile-facts" }, ...rows.flatMap(([key, value]) =>
    [el("dt", { text: key }), el("dd", { translate: key === "团队" ? "no" : null, text: String(value) })])) : null;
}

// 主页外观: the whole popup drawn with its owner's CSS (cleaned by the backend: by default the CSS their
// own website uses), inside a Shadow DOM so it styles this popup only. The <dialog> stays (backdrop,
// Esc, focus) but becomes transparent; its header, buttons and body move into the shadow root.
// contain: layout paint keeps even position: fixed inside the box.
const PROFILE_PANEL = new CSSStyleSheet();
PROFILE_PANEL.replaceSync(`:host { display: flex; flex-direction: column; flex: 1 1 auto; min-height: 0; max-height: inherit; }
.social-profile-panel { display: flex; flex-direction: column; flex: 1 1 auto; min-height: 0; overflow: hidden;
  position: relative; contain: layout paint; background: var(--card); color: var(--text); font: 15px/1.5 var(--font);
  border: 1px solid var(--border); border-radius: var(--radius); box-shadow: var(--popup-shadow); }`);

function styleProfileDialog(view, css) {
  const host = el("div", { class: "social-profile-styled", "data-theme": "auto" });
  const root = host.attachShadow({ mode: "open" });
  const panel = el("div", { class: "panel-dialog social-profile-panel" }, ...view.dialog.childNodes);
  panel.style.visibility = "hidden";     // not unstyled while the sheets load
  root.append(panel);
  view.dialog.classList.add("social-profile-dialog");
  view.dialog.append(host);
  translateTree(root);
  Promise.all([siteSheet("/assets/style.css"), siteSheet("/ext/social/social.css")])
    .then(([site, social]) => { root.adoptedStyleSheets = [site, social, PROFILE_PANEL, scopedSheet(css)]; })
    .catch(() => { root.adoptedStyleSheets = [PROFILE_PANEL]; })
    .finally(() => { panel.style.visibility = ""; });
}

export async function openProfile(name, { onChange } = {}) {
  const view = openDialog(`${name} 的个人主页`, { wide: true, onClose: onChange });
  view.body.append(el("p", { class: "muted", text: "读取中…" }));
  let data;
  try {
    data = await call("GET", `profile/${encodeURIComponent(name)}`);
  } catch (error) {
    view.body.replaceChildren(el("p", { class: "error", text: error.message }));
    return;
  }
  const message = el("p", { class: "muted small", role: "status" });
  const act = (label, fn, extra = "") => el("button", { type: "button", class: "ghost small " + extra, text: label, onclick: async () => {
    try { await fn(); view.close(); openProfile(name, { onChange }); } catch (error) { message.textContent = error.message; }
  } });
  const r = data.relation;
  const tools = data.self ? [el("span", { class: "muted small", text: "这是你自己的主页（在“个人主页”组件里编辑）" })] : [
    data.canFollow ? act(r.followedBy ? "回关" : "关注", () => call("POST", "follow", { name: data.name })) : null,
    r.following ? act("取消关注", () => call("DELETE", `follow/${encodeURIComponent(data.name)}`)) : null,
    r.friend ? el("span", { class: "badge", text: "好友" }) : null,
    data.canDm ? el("button", { type: "button", class: "small", text: "发消息", onclick: () => openDirectMessage(data.name) }) : null,
    r.blocked ? act("原谅（取消拉黑）", () => forgiveAndUnblock(data.name))
      : blockButton(data.name, () => { view.close(); openProfile(data.name, { onChange }); }),
  ];
  // two columns when there is room: who / buttons / 3D skin / facts / pages on the left, the text on the right
  view.dialog.classList.add("social-profile-view");
  const nav = el("div", { class: "social-profile-nav" });
  const side = el("aside", { class: "social-profile-side" },
    el("div", { class: "social-profile-who" },
      el("img", { class: "social-avatar big", src: data.avatar, alt: "" }),
      el("div", { translate: "no" }, el("strong", { text: data.name }), el("div", { class: "muted small", text: data.status || "" }))),
    el("div", { class: "social-profile-actions" }, ...tools.filter(Boolean)), message);
  if (data.canView && data.showSkin) {
    const skin = el("div", { class: "social-profile-skin" });
    import("/assets/js/skinviewer.js").then((m) => skin.append(m.skinViewer3D(data.name, data.skin3d)))
      .catch((e) => skin.replaceChildren(el("p", { class: "error small", text: e.message })));
    side.append(skin);
  }
  if (data.canView) { const facts = profileFacts(data); if (facts) side.append(facts); }
  const main = el("div", { class: "social-profile-main" }, renderProfileBody(data, { nav }));
  if (nav.childElementCount) side.append(nav);
  view.body.classList.add("social-profile-body");
  view.body.replaceChildren(el("div", { class: "social-profile-layout" }, side, main));
  if (data.css) styleProfileDialog(view, data.css);
}
