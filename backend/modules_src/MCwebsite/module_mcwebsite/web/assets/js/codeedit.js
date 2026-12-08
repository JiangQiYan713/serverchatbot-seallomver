// 类似记事本 / Notepad++ 的 CSS 编辑区：行号、语法着色（注释、选择器、属性、值、数字、颜色、字符串、@规则）、
// 当前行列号。底下是透明文字的 textarea（负责输入、选择、撤销），上面叠一层着色的 <pre> 跟着滚动。
// 颜色全部来自 CSS 变量 --code-*，自定义 CSS 可以改编辑器的配色。
"use strict";
import { el } from "./core.js";

const NUMBER = /^-?(?:\d+\.?\d*|\.\d+)(?:%|[a-zA-Z]+)?/;
const COLOR = /^#[0-9a-fA-F]{3,8}\b/;
const WORD = /^-?[a-zA-Z_][\w-]*/;

// CSS → [[type, text], …]；type 为 "" 时是普通文字。
export function tokenize(source) {
  const out = [];
  const push = (type, text) => {
    const last = out[out.length - 1];
    if (last && last[0] === type) last[1] += text; else out.push([type, text]);
  };
  let i = 0, depth = 0, context = "", start = true;
  const n = source.length;
  while (i < n) {
    const rest = source.slice(i, i + 200);
    const ch = source[i];
    if (source.startsWith("/*", i)) {
      const end = source.indexOf("*/", i + 2);
      const stop = end < 0 ? n : end + 2;
      push("comment", source.slice(i, stop)); i = stop; continue;
    }
    if (ch === "\"" || ch === "'") {
      let j = i + 1;
      while (j < n && source[j] !== ch && source[j] !== "\n") j += source[j] === "\\" ? 2 : 1;
      const stop = Math.min(n, j + 1);
      push("string", source.slice(i, stop)); i = stop; continue;
    }
    const space = /^\s+/.exec(rest);
    if (space) { push("", space[0]); i += space[0].length; continue; }
    if (ch === "{" || ch === "}" || ch === ";") {
      depth = ch === "{" ? depth + 1 : ch === "}" ? Math.max(0, depth - 1) : depth;
      push("punct", ch); i += 1; start = true; context = ""; continue;
    }
    if (ch === "@") {
      const at = /^@[\w-]+/.exec(rest);
      if (at) { push("atrule", at[0]); i += at[0].length; start = false; context = "at"; continue; }
    }
    if (start) {
      // 在 { 或 ; 之后：后面先遇到 { 的是选择器（嵌套规则），否则是属性
      const ahead = source.slice(i, i + 2000);
      context = depth === 0 || /^[^;{}]*\{/.test(ahead) ? "selector" : "property";
      start = false;
    }
    let match;
    if (context === "property") {
      if (ch === ":") { push("punct", ch); i += 1; context = "value"; continue; }
      if ((match = /^--[\w-]+/.exec(rest))) { push("variable", match[0]); i += match[0].length; continue; }
      if ((match = /^[-\w]+/.exec(rest))) { push("property", match[0]); i += match[0].length; continue; }
    } else if (context === "value") {
      if ((match = /^!\s*important\b/i.exec(rest))) { push("important", match[0]); i += match[0].length; continue; }
      if ((match = COLOR.exec(rest))) { push("color", match[0]); i += match[0].length; continue; }
      if ((match = /^--[\w-]+/.exec(rest))) { push("variable", match[0]); i += match[0].length; continue; }
      if ((match = NUMBER.exec(rest))) { push("number", match[0]); i += match[0].length; continue; }
      if ((match = WORD.exec(rest))) {
        push(source[i + match[0].length] === "(" ? "function" : "value", match[0]); i += match[0].length; continue;
      }
    } else if (context === "at") {
      if ((match = NUMBER.exec(rest))) { push("number", match[0]); i += match[0].length; continue; }
      if ((match = WORD.exec(rest))) { push("value", match[0]); i += match[0].length; continue; }
    } else {
      if ((match = /^[.#][\w-]+/.exec(rest))) { push("selector", match[0]); i += match[0].length; continue; }
      if ((match = /^::?[\w-]+/.exec(rest))) { push("pseudo", match[0]); i += match[0].length; continue; }
      if ((match = /^\[[^\]\n]*\]?/.exec(rest))) { push("attr", match[0]); i += match[0].length; continue; }
      if ((match = /^[\w-]+/.exec(rest))) { push("tag", match[0]); i += match[0].length; continue; }
    }
    push("punct", ch); i += 1;
  }
  return out;
}

// 生日礼物的命令（每行一条）：# 注释、wait 秒数、命令名、{player} 等变量、字符串、数字、JSON 括号。
export function tokenizeCommands(source) {
  const out = [];
  const push = (type, text) => {
    const last = out[out.length - 1];
    if (last && last[0] === type) last[1] += text; else out.push([type, text]);
  };
  for (const [index, line] of source.split("\n").entries()) {
    if (index) push("", "\n");
    const indent = /^\s*/.exec(line)[0];
    push("", indent);
    const rest = line.slice(indent.length);
    if (rest.startsWith("#")) { push("comment", rest); continue; }
    const wait = /^(wait)(\s+)(\S*)(.*)$/i.exec(rest);
    if (wait) { push("atrule", wait[1]); push("", wait[2]); push("number", wait[3]); push("", wait[4]); continue; }
    const head = /^\/?[\w:.-]+/.exec(rest);
    let i = 0;
    if (head) { push("tag", head[0]); i = head[0].length; }
    while (i < rest.length) {
      const part = rest.slice(i);
      let match;
      if ((match = /^\{(player|server|date)\}/.exec(part))) push("variable", match[0]);
      else if ((match = /^"(?:[^"\\]|\\.)*"?/.exec(part))) push("string", match[0]);
      else if ((match = /^@[aeprs](?:\[[^\]]*\])?/.exec(part))) push("pseudo", match[0]);
      else if ((match = /^[~^]-?\d*\.?\d*/.exec(part))) push("number", match[0]);
      else if ((match = /^-?\d+(?:\.\d+)?[bdfsLl]?\b/.exec(part))) push("number", match[0]);
      else if ((match = /^[{}\[\],:;]/.exec(part))) push("punct", match[0]);
      else if ((match = /^[A-Za-z_][\w:.-]*/.exec(part))) push(/^(run|at|as|positioned|if|unless|in)$/.test(match[0]) ? "atrule" : "value", match[0]);
      else match = [part[0]], push("", part[0]);
      i += match[0].length;
    }
  }
  return out;
}

// { node, textarea, value, setValue(text), onInput(fn) }；language: "css" | "commands"
export function codeEditor({ value = "", placeholder = "", readOnly = false, rows = 16, language = "css" } = {}) {
  const lex = language === "commands" ? tokenizeCommands : tokenize;
  const input = el("textarea", { class: "code-input", spellcheck: "false", wrap: "off", autocapitalize: "off",
    autocomplete: "off", placeholder, "aria-label": "CSS 编辑区" });
  if (readOnly) input.readOnly = true;
  const code = el("code");
  const highlight = el("pre", { class: "code-highlight", "aria-hidden": "true" }, code);
  const gutter = el("pre", { class: "code-gutter", "aria-hidden": "true" });
  const status = el("div", { class: "code-status" });
  const area = el("div", { class: "code-area" }, highlight, input);
  const node = el("div", { class: "code-editor", style: `--code-rows:${rows}` },
    el("div", { class: "code-main" }, gutter, area), status);
  const listeners = [];
  let lines = 0;
  let frame = 0;

  function paint() {
    frame = 0;
    const text = input.value;
    code.replaceChildren(...lex(text).map(([type, part]) =>
      type ? el("span", { class: `tok-${type}`, text: part }) : document.createTextNode(part)), "\n");
    const count = text.split("\n").length;
    if (count !== lines) {
      lines = count;
      gutter.textContent = Array.from({ length: count }, (_, k) => k + 1).join("\n") + "\n";
    }
    position();
    scroll();
  }
  function position() {
    const before = input.value.slice(0, input.selectionStart);
    const line = before.split("\n").length;
    const column = before.length - before.lastIndexOf("\n");
    status.textContent = `行 ${line}，列 ${column} · ${lines} 行 · ${new Blob([input.value]).size} 字节 · ${language === "commands" ? "命令" : "CSS"}${readOnly ? " · 只读" : ""}`;
  }
  function scroll() {
    highlight.style.transform = `translate(${-input.scrollLeft}px, ${-input.scrollTop}px)`;
    gutter.style.transform = `translateY(${-input.scrollTop}px)`;
  }
  const schedule = () => { if (!frame) frame = requestAnimationFrame(paint); };
  input.addEventListener("input", () => { schedule(); for (const fn of listeners) fn(input.value); });
  input.addEventListener("scroll", scroll);
  for (const type of ["keyup", "click", "select"]) input.addEventListener(type, position);
  input.addEventListener("keydown", (event) => {
    if (event.key !== "Tab" || readOnly || event.ctrlKey || event.altKey || event.metaKey) return;
    event.preventDefault();  // Tab 插入两个空格（Esc 后再按 Tab 可以离开编辑区）
    document.execCommand("insertText", false, "  ") || input.setRangeText("  ", input.selectionStart, input.selectionEnd, "end");
    schedule();
  });
  input.addEventListener("keydown", (event) => { if (event.key === "Escape") input.blur(); });
  input.value = value;
  paint();
  return {
    node, textarea: input,
    get value() { return input.value; },
    setValue(text) { input.value = text; paint(); },
    onInput(fn) { listeners.push(fn); },
  };
}
