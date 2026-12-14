// module_social 网页的公共部分：请求、安全的富文本 / Markdown 渲染、个人主页弹窗、聊天视图（气泡、编辑、协管、红包、轮询）。
// 所有文字都用 textContent / DOM 写入，不使用 innerHTML。
"use strict";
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
    alert("还没有把“私信”组件放进页面：点右上角“组件箱”，把“私信”放进一个标签页后再试。");
    return;
  }
  window.socialPendingDm = name;     // the 私信 widget opens it when it is drawn
  location.hash = `#tab=${tab.id}`;
}

// The red "!" that unfolds into 拉黑 while the pointer is on it; asks before blocking.
export function blockButton(name, after) {
  return el("button", { type: "button", class: "social-block", title: `拉黑 ${name}`, "aria-label": `拉黑 ${name}`, onclick: async () => {
    if (!confirm(`拉黑 ${name}？\n你们互相的关注都会被取消，TA 不能再关注你、给你发私信，你也看不到 TA 的消息。可以在“黑名单”里原谅。`)) return;
    try { await call("POST", "block", { name }); if (after) after(); } catch (error) { alert(error.message); }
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
        if (node.hasAttribute("data-mx-spoiler")) {   // 剧透: hidden until clicked (in game: &k)
          copy.className = "social-spoiler";
          copy.title = "剧透：点一下显示";
          copy.addEventListener("click", (event) => { event.stopPropagation(); copy.classList.toggle("revealed"); });
        }
      }
      if (copy) { walk(node, copy); target.append(copy); } else walk(node, target);
    }
  };
  walk(doc.body.firstChild, out);
  return out;
}

// ------------------------------------------------------------------ Markdown (+ {{变量}})

const INLINE = /(\{\{\s*[A-Za-z0-9_.]+(?:\s+[^{}\s]+){0,3}\s*\}\})|\*\*(.+?)\*\*|~~(.+?)~~|\*(.+?)\*|`([^`]+)`|\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/;

function inline(text, variable) {
  const out = [];
  let rest = text;
  while (rest) {
    const match = INLINE.exec(rest);
    if (!match) { out.push(document.createTextNode(rest)); break; }
    if (match.index) out.push(document.createTextNode(rest.slice(0, match.index)));
    if (match[1]) out.push(variable(match[1]));
    else if (match[2]) out.push(el("strong", {}, inline(match[2], variable)));
    else if (match[3]) out.push(el("del", {}, inline(match[3], variable)));
    else if (match[4]) out.push(el("em", {}, inline(match[4], variable)));
    else if (match[5]) out.push(el("code", { text: match[5] }));
    else if (match[6]) out.push(el("a", { href: match[7], target: "_blank", rel: "noopener noreferrer nofollow" }, inline(match[6], variable)));
    rest = rest.slice(match.index + match[0].length);
  }
  return out;
}

// variable(token) → a Node for "{{名称 参数}}" (the token text itself when unknown)
export function markdown(source, variable = (t) => document.createTextNode(t)) {
  const root = el("div", { class: "social-markdown" });
  const lines = String(source || "").replace(/\r/g, "").split("\n");
  let list = null, quote = null, paragraph = [];
  const flush = () => {
    if (paragraph.length) {
      const p = el("p");
      paragraph.forEach((line, i) => { if (i) p.append(el("br")); p.append(...inline(line, variable)); });
      (quote || root).append(p);
      paragraph = [];
    }
  };
  const endBlocks = () => { flush(); list = null; quote = null; };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (/^```/.test(line)) {
      endBlocks();
      const code = [];
      for (i++; i < lines.length && !/^```/.test(lines[i]); i++) code.push(lines[i]);
      root.append(el("pre", {}, el("code", { text: code.join("\n") })));
      continue;
    }
    let match;
    if (!line.trim()) { endBlocks(); continue; }
    if ((match = /^(#{1,4})\s+(.*)$/.exec(line))) {
      endBlocks();
      root.append(el(`h${Math.min(6, match[1].length + 2)}`, {}, inline(match[2], variable)));
    } else if (/^(-{3,}|\*{3,})\s*$/.test(line)) {
      endBlocks();
      root.append(el("hr"));
    } else if ((match = /^>\s?(.*)$/.exec(line))) {
      flush(); list = null;
      if (!quote) { quote = el("blockquote"); root.append(quote); }
      paragraph.push(match[1]);
    } else if ((match = /^\s*([-*+]|\d+\.)\s+(.*)$/.exec(line))) {
      flush(); quote = null;
      const ordered = /\d/.test(match[1]);
      if (!list || list.tagName !== (ordered ? "OL" : "UL")) { list = el(ordered ? "ol" : "ul"); root.append(list); }
      list.append(el("li", {}, inline(match[2], variable)));
    } else {
      if (list) list = null;
      paragraph.push(line);
    }
  }
  flush();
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

export function renderProfileBody(data) {
  if (!data.canView) return el("p", { class: "muted", text: `${data.name} 没有对你公开个人主页。` });
  if (!data.markdown.trim()) return el("p", { class: "muted", text: `${data.name} 还没有写个人主页。` });
  return markdown(data.markdown, profileVariable(data));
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
    r.blocked ? act("原谅（取消拉黑）", () => call("DELETE", `block/${encodeURIComponent(data.name)}`))
      : blockButton(data.name, () => { view.close(); openProfile(data.name, { onChange }); }),
  ];
  view.tools.append(el("div", { class: "row gap wrap social-profile-head" },
    el("img", { class: "social-avatar big", src: data.avatar, alt: "" }),
    el("div", { translate: "no" }, el("strong", { text: data.name }), el("div", { class: "muted small", text: data.status || "" })),
    ...tools), message);
  view.body.replaceChildren(renderProfileBody(data));
  if (data.css) styleProfileDialog(view, data.css);
}
