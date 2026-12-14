// 检查 CSS: the backend compares a stylesheet with this website (css/check.py: unknown variables,
// var() of variables that exist nowhere, class names / ids the website never uses, the website's
// variables it does not set, the ones added after the version in its @mcweb-css web:); the
// browser adds the properties and values it does not understand (CSS.supports).
"use strict";
import { api, el, openDialog } from "./core.js";

const code = (text) => el("code", { text, translate: "no" });

// [{line, text}] of properties / values this browser does not accept
function browserProblems(declarations) {
  if (!window.CSS || !CSS.supports) return [];
  const problems = [];
  for (const [line, property, rawValue] of declarations || []) {
    if (property.startsWith("-") || property.startsWith("@")) continue;      // vendor prefixes differ per browser
    const value = rawValue.replace(/!\s*important\s*$/i, "").trim();
    if (!/^[a-z-]+$/.test(property) || !CSS.supports(property, "inherit")) {
      problems.push({ line, node: el("span", {}, "浏览器不认识属性 ", code(property)) });
    } else if (value && !/\bvar\(|\benv\(|\battr\(/i.test(value) && !CSS.supports(property, value)) {
      problems.push({ line, node: el("span", {}, code(property), " 的值不对：", code(value.slice(0, 80))) });
    }
  }
  return problems;
}

function section(title, rows, open = true) {
  if (!rows.length) return null;
  const details = el("details", { class: "css-check-section" }, el("summary", {}, el("strong", { text: title }),
    el("span", { class: "badge warn", text: String(rows.length) })), el("ul", { class: "css-check-list" }, ...rows));
  details.open = open;
  return details;
}

const atLine = (line) => el("span", { class: "muted small", text: `第 ${line} 行` });
function nameRow(item, after) {
  return el("li", {}, atLine(item.line), " ", code(item.name),
    item.suggest ? el("span", { class: "muted" }, " → 也许是 ", code(item.suggest)) : null, after || null);
}

// The report as DOM (no request): result is what /api/css/check and the library's 信息 return.
export function checkReport(result) {
  const box = el("div", { class: "css-check" });
  const declared = result.declaredWeb;
  box.append(el("p", { class: "small" }, ...(declared
    ? [el("span", { text: "这份 CSS 声明的网页版本：" }), code(declared), el("span", { text: "；本站：" }), code(result.siteWeb),
      result.outdated ? el("span", { class: "badge warn", text: "版本较旧" }) : null,
      result.newer ? el("span", { class: "badge", text: "比本站新" }) : null]
    : [el("span", { text: "这份 CSS 没有声明网页版本（@mcweb-css 里的 web:），下面按本站的版本检查：" }), code(result.siteWeb)])));
  const browser = browserProblems(result.declarations);
  const parts = [
    section("写法错误", result.errors.map((e) => el("li", {}, atLine(e.line), " ", e.text))),
    section("网页不认识的变量（不会生效，可能写错了）", result.unknownVariables.map((v) => nameRow(v))),
    section("引用了不存在的变量", result.missingReferences.map((v) => nameRow(v))),
    section("网页上没有的类名（可能写错了，或网页里已经改名）", result.unknownClasses.map((v) => nameRow(v))),
    section("网页上没有的 id", result.unknownIds.map((v) => nameRow(v))),
    section("浏览器不认识的属性或值", browser.map((p) => el("li", {}, atLine(p.line), " ", p.node))),
  ].filter(Boolean);
  const problems = result.issues + browser.length;
  box.append(problems ? el("p", { class: "error small", text: `发现 ${problems} 处可能的问题：` })
    : el("p", { class: "small css-check-ok", text: "✔ 没有发现写错的地方。" }), ...parts);
  if (result.themed) {
    const fresh = new Set(result.newUnset);
    const unset = [...result.unset].sort((a, b) => fresh.has(b.name) - fresh.has(a.name));     // the new ones first
    const rows = unset.map((u) => el("li", {}, code(u.name), el("span", { class: "muted small", text: ` ${u.group} · ${u.note}` }),
      fresh.has(u.name) ? el("span", { class: "badge warn", text: "新增" }) : null));
    if (rows.length) {
      box.append(section(`没有设置的变量（用网页默认值）${fresh.size ? `，其中 ${fresh.size} 个是 ${declared} 之后新增的` : ""}`,
        rows, fresh.size > 0));
    } else box.append(el("p", { class: "small muted", text: "网页的变量全部设置了。" }));
  } else {
    box.append(el("p", { class: "small muted", text: "这份 CSS 没有设置网页的变量（只改元素的样式），所以不列出缺少的变量。" }));
  }
  return box;
}

// 检查 button of the slot editor: checks the text in the editor (not saved yet).
export async function checkCssDialog(css) {
  const view = openDialog("检查 CSS", { wide: true });
  view.body.append(el("p", { class: "muted", text: "检查中…" }));
  try {
    view.body.replaceChildren(checkReport(await api("POST", "/api/css/check", { css })));
  } catch (error) { view.body.replaceChildren(el("p", { class: "error", text: error.message })); }
  view.foot.append(el("button", { type: "button", text: "关闭", onclick: view.close }));
}
