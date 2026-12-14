// 网页语言：网页本身用中文写成；其它语言是后台 lang/ 文件夹里的 JSON（键是中文原文，{0}{1} 代表数值）。
// 选了别的语言后，页面上出现的文字、提示（title / placeholder / aria-label）和 alert / confirm / prompt
// 都会被替换；玩家自己输入的内容（聊天、主页、名字、CSS……）放在 [data-i18n-skip] / [translate="no"] 里，不翻译。
"use strict";

const STORAGE = "mcweb-lang";
const BASE = "zh-CN";
const CJK = /[㐀-鿿＀-￯　-〿]/;
const ATTRIBUTES = ["title", "placeholder", "aria-label", "data-placeholder", "alt"];
const SKIP = "[data-i18n-skip], [translate='no'], script, style, textarea, .code-editor, .social-markdown";

let strings = null;            // Chinese → the chosen language (null: Chinese, nothing to do)
let patterns = [];             // [{ regex, literals, template }]
const cache = new Map();
const done = new WeakMap();    // node → the text we wrote (so our own change is not translated again)
export let language = BASE;
export let languages = [{ code: BASE, name: "简体中文" }];

function compile(map) {
  patterns = [];
  for (const [source, target] of Object.entries(map)) {
    if (!/\{\d+\}/.test(source)) continue;
    const literals = source.split(/\{\d+\}/).filter((part) => CJK.test(part));
    if (!literals.length) continue;
    const order = [...source.matchAll(/\{(\d+)\}/g)].map((m) => Number(m[1]));
    const body = source.split(/\{\d+\}/).map((part) => part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("([\\s\\S]+?)");
    patterns.push({ regex: new RegExp(`^${body}$`), literals, order, template: target });
  }
  patterns.sort((a, b) => b.literals.join("").length - a.literals.join("").length);   // the most specific first
}

// The chosen language's text for a Chinese text (the text itself when there is none).
export function t(text) {
  if (!strings || typeof text !== "string" || !CJK.test(text)) return text;
  const trimmed = text.trim();
  if (cache.has(trimmed)) return text.replace(trimmed, cache.get(trimmed));
  let result = strings[trimmed];
  if (result === undefined) result = byPattern(trimmed, (value) => translateValue(value, true));
  if (result === undefined && trimmed.includes("\n")) result = trimmed.split("\n").map((line) => t(line)).join("\n");
  if (result === undefined) result = trimmed;
  if (cache.size > 20000) cache.clear();
  cache.set(trimmed, result);
  return text.replace(trimmed, result);
}

function byPattern(text, value) {
  for (const pattern of patterns) {
    if (!pattern.literals.every((literal) => text.includes(literal))) continue;
    const match = pattern.regex.exec(text);
    if (!match) continue;
    const values = {};
    pattern.order.forEach((number, index) => { values[number] = value(match[index + 1]); });
    return pattern.template.replace(/\{(\d+)\}/g, (_, n) => values[n] ?? "");
  }
  return undefined;
}

// a value inside a pattern (e.g. a widget title in “{0} · 管理”): an exact text, or one more pattern
// whose own values are exact texts (“还要 {1}” with {1} = “1 小时 58 分钟”)
function translateValue(value, nested = false) {
  const trimmed = value.trim();
  if (strings[trimmed] !== undefined) return value.replace(trimmed, strings[trimmed]);
  if (nested && CJK.test(trimmed)) {
    const result = byPattern(trimmed, (inner) => translateValue(inner));
    if (result !== undefined) return value.replace(trimmed, result);
  }
  return value;
}

function skipped(element) {
  return !element || Boolean(element.closest(SKIP)) || element.isContentEditable;
}

function translateText(node) {
  const data = node.data;
  if (!CJK.test(data) || done.get(node) === data || skipped(node.parentElement)) return;
  const result = t(data);
  done.set(node, result);
  if (result !== data) node.data = result;
}

function translateAttributes(element) {
  if (skipped(element)) return;
  for (const name of ATTRIBUTES) {
    const value = element.getAttribute(name);
    if (value && CJK.test(value)) {
      const result = t(value);
      if (result !== value) element.setAttribute(name, result);
    }
  }
}

function walk(root) {
  if (root.nodeType === Node.TEXT_NODE) { translateText(root); return; }
  if (root.nodeType !== Node.ELEMENT_NODE && root.nodeType !== Node.DOCUMENT_FRAGMENT_NODE) return;
  if (root.nodeType === Node.ELEMENT_NODE) {
    if (root.matches(SKIP)) return;
    translateAttributes(root);
  }
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
    acceptNode: (node) => node.nodeType === Node.ELEMENT_NODE && node.matches(SKIP) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT,
  });
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (node.nodeType === Node.TEXT_NODE) translateText(node); else translateAttributes(node);
  }
}

function observe(root) {
  new MutationObserver((records) => {
    for (const record of records) {
      if (record.type === "childList") record.addedNodes.forEach(walk);
      else if (record.type === "characterData") translateText(record.target);
      else if (record.type === "attributes" && record.attributeName !== "data-i18n-done") translateAttributes(record.target);
    }
  }).observe(root, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRIBUTES });
}

// A shadow root (e.g. a profile drawn with its owner's CSS) is not seen by the page's observer:
// translate it now and whenever it changes.
export function translateTree(root) {
  if (!strings) return;
  walk(root);
  observe(root);
}

function start() {
  walk(document.body);
  observe(document.documentElement);
  const { alert, confirm, prompt } = window;
  window.alert = (message) => alert.call(window, t(String(message ?? "")));
  window.confirm = (message) => confirm.call(window, t(String(message ?? "")));
  window.prompt = (message, value) => prompt.call(window, t(String(message ?? "")), value);
}

function chosen() {
  const saved = localStorage.getItem(STORAGE);
  if (saved && languages.some((l) => l.code === saved)) return saved;
  for (const wanted of navigator.languages || [navigator.language]) {
    const exact = languages.find((l) => l.code.toLowerCase() === String(wanted).toLowerCase());
    if (exact) return exact.code;
    if (/^zh/i.test(wanted)) return /tw|hk|mo|hant/i.test(wanted) && languages.some((l) => l.code === "zh-TW") ? "zh-TW" : BASE;
    const close = languages.find((l) => l.code.split("-")[0].toLowerCase() === String(wanted).split("-")[0].toLowerCase());
    if (close) return close.code;
  }
  return BASE;
}

// Called once before the page is drawn.
export async function initI18n() {
  try {
    const response = await fetch("/api/lang", { credentials: "same-origin" });
    if (response.ok) languages = (await response.json()).languages;
  } catch { /* Chinese only */ }
  language = chosen();
  document.documentElement.lang = language;
  if (language === BASE) return;
  try {
    const response = await fetch(`/api/lang/${encodeURIComponent(language)}.json`, { credentials: "same-origin" });
    if (!response.ok) throw new Error(String(response.status));
    strings = (await response.json()).strings || {};
    compile(strings);
    start();
  } catch {
    strings = null;
    language = BASE;
  }
}

export function setLanguage(code) {
  localStorage.setItem(STORAGE, code);
  location.reload();
}

// 🌐 in the top bar: everybody (guests and the login page too) picks a language.
export function languageButton() {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "ghost lang-button";
  button.setAttribute("aria-haspopup", "menu");
  button.title = "语言 / Language";
  button.setAttribute("data-i18n-skip", "");
  button.textContent = "🌐 " + ((languages.find((l) => l.code === language) || {}).name || language);
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    document.querySelectorAll(".lang-menu").forEach((m) => m.remove());
    const menu = document.createElement("div");
    menu.className = "lang-menu";
    menu.setAttribute("role", "menu");
    menu.setAttribute("data-i18n-skip", "");
    for (const item of languages) {
      const entry = document.createElement("button");
      entry.type = "button";
      entry.setAttribute("role", "menuitemradio");
      entry.setAttribute("aria-checked", String(item.code === language));
      entry.className = item.code === language ? "active" : "";
      entry.textContent = item.name;
      entry.addEventListener("click", () => setLanguage(item.code));
      menu.append(entry);
    }
    button.after(menu);
    const close = (e) => { if (!menu.contains(e.target)) { menu.remove(); document.removeEventListener("click", close); } };
    setTimeout(() => document.addEventListener("click", close));
  });
  return button;
}
