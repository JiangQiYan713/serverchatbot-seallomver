// 聊天输入框：格式按钮（激活时高亮）、颜色工具箱（色板、#RRGGBB、渐变）、剧透、Mojangles 表情。
// 输出的 HTML 由后台按允许的子集清理（b i u del span[data-mx-color|data-mx-spoiler] font[color]），
// 同步到游戏时插件把颜色、渐变（逐字颜色）和剧透（&k 乱码）转换成 Minecraft 格式。
"use strict";
import { el } from "/assets/js/core.js";

// Java Edition 1.20.2+ 的 Mojangles 字体支持的 44 个表情（https://minecraft.wiki/w/Mojangles）；
// 网页上按网页字体显示，在游戏里也能正常显示。
export const MOJANGLES_EMOJI = [..."☀☁☂☃☄☑☔☠☮☯☹☺♀♂♠♣♥♦⚓⚔⚗⚠⚡⛄⛈⛏✉✔❣❤❄"].concat(
  ["🔥", "🌊", "🗡", "🏹", "🪓", "🔱", "🎣", "🧪", "✂", "🍖", "🪣", "🔔", "⏳"]);

export const PALETTE = ["#AA0000", "#FF5555", "#FFAA00", "#FFFF55", "#00AA00", "#55FF55", "#55FFFF", "#00AAAA",
  "#0000AA", "#5555FF", "#FF55FF", "#AA00AA", "#FFFFFF", "#AAAAAA", "#555555", "#000000"];   // Minecraft 的 16 色
// emoji keep their own colour: a gradient skips them (in the chat and in Markdown)
const EMOJI = new Set(MOJANGLES_EMOJI);
export const isEmoji = (char) => EMOJI.has(char) || /\p{Extended_Pictographic}/u.test(char);
// inline formatting the chat input can hold (cleared by 清除格式)
const FORMAT_TAGS = "b, strong, i, em, u, s, strike, del, font, span, code, mark, sub, sup";

// Moves a collapsed range out of every ancestor (below `root`) that matches `selector`: each one is
// split in two at the range, which then sits between the halves.
function splitOut(range, root, selector) {
  for (let node = range.startContainer.nodeType === 1 ? range.startContainer : range.startContainer.parentElement;
    node && node !== root && root.contains(node); ) {
    const parent = node.parentElement;
    if (node.matches(selector)) {
      const tail = document.createRange();
      tail.setStart(range.startContainer, range.startOffset);
      tail.setEnd(node, node.childNodes.length);
      const rest = tail.extractContents();
      if (rest.textContent || rest.querySelector?.("br")) { const copy = node.cloneNode(false); copy.append(rest); node.after(copy); }
      range.setStartAfter(node);
      range.collapse(true);
      if (!node.textContent && !node.querySelector("br, img")) node.remove();
    }
    node = parent;
  }
}

// the fragment's text with its line breaks, without any inline formatting
function unformatted(fragment) {
  for (const element of [...fragment.querySelectorAll(FORMAT_TAGS)].reverse()) element.replaceWith(...element.childNodes);
  return fragment;
}

const FORMATS = [["bold", "粗体", "b", "B"], ["italic", "斜体", "i", "I"], ["underline", "下划线", "u", "U"],
  ["strikeThrough", "删除线", "del", "S"]];

export function hex(value) {
  const match = /^#?([0-9a-fA-F]{6})$/.exec(String(value).trim());
  return match ? "#" + match[1].toUpperCase() : null;
}

export function mix(a, b, t) {
  const pa = [1, 3, 5].map((i) => parseInt(a.slice(i, i + 2), 16));
  const pb = [1, 3, 5].map((i) => parseInt(b.slice(i, i + 2), 16));
  return "#" + pa.map((v, i) => Math.round(v + (pb[i] - v) * t).toString(16).padStart(2, "0")).join("").toUpperCase();
}

// 颜色工具箱 (chat input and the profile editor): the 16 Minecraft colours (or `colors`), a custom
// #RRGGBB and, with onGradient, a gradient over the selection. onGradient returns false without a selection.
export function colorPanel(anchor, { colors = PALETTE, onColor, onGradient, start = "#FF5555" }) {
  const custom = el("input", { type: "color", value: start.toLowerCase(), "aria-label": "自定义颜色" });
  const code = el("input", { value: start, maxlength: "7", size: "8", "aria-label": "RRGGBB", spellcheck: "false" });
  custom.addEventListener("input", () => { code.value = custom.value.toUpperCase(); });
  code.addEventListener("input", () => { const value = hex(code.value); if (value) custom.value = value.toLowerCase(); });
  const from = el("input", { type: "color", value: "#ff5555", "aria-label": "渐变起点" });
  const to = el("input", { type: "color", value: "#5555ff", "aria-label": "渐变终点" });
  const message = el("p", { class: "muted small" });
  const box = popover(anchor, el("div", { class: "social-color-box" },
    el("div", { class: "social-palette" }, ...colors.map((c) => {
      const swatch = el("button", { type: "button", class: "social-color", title: c, onclick: () => { onColor(c); box.remove(); } });
      swatch.style.background = c;
      return swatch;
    })),
    el("div", { class: "row gap" }, custom, code, el("button", { type: "button", class: "ghost small", text: "使用",
      onclick: () => { const value = hex(code.value); if (!value) { message.textContent = "颜色格式是 RRGGBB"; return; } onColor(value); box.remove(); } })),
    onGradient ? el("div", { class: "row gap" }, el("span", { class: "small", text: "渐变" }), from, el("span", { text: "→" }), to,
      el("button", { type: "button", class: "ghost small", text: "应用到选中文字", onclick: () => {
        if (!onGradient(from.value, to.value)) { message.textContent = "先选中要渐变的文字"; return; }
        box.remove();
      } })) : "",
    message));
  return box;
}

export function emojiPanel(anchor, onEmoji) {
  const box = popover(anchor, el("div", { class: "social-emoji-box" }, ...MOJANGLES_EMOJI.map((emoji) =>
    el("button", { type: "button", class: "social-emoji", text: emoji, title: `U+${emoji.codePointAt(0).toString(16).toUpperCase()}`,
      onmousedown: (e) => e.preventDefault(), onclick: () => onEmoji(emoji) }))));
  box.addEventListener("click", (event) => event.stopPropagation());
  return box;
}

// A small popover under a toolbar button; closes on outside click / Escape.
export function popover(anchor, content) {
  document.querySelectorAll(".social-popover").forEach((p) => p.remove());
  const box = el("div", { class: "social-popover", role: "dialog" }, content);
  anchor.after(box);
  const close = (event) => {
    if (event.type === "keydown" ? event.key === "Escape" : !box.contains(event.target) && event.target !== anchor) {
      box.remove();
      document.removeEventListener("pointerdown", close, true);
      document.removeEventListener("keydown", close, true);
    }
  };
  setTimeout(() => { document.addEventListener("pointerdown", close, true); document.addEventListener("keydown", close, true); });
  return box;
}

export function composer({ placeholder = "输入消息，Enter 发送，Shift+Enter 换行", onSend, maxChars = 2000 }) {
  const input = el("div", { class: "social-input", contenteditable: "true", role: "textbox", "aria-multiline": "true",
    "data-placeholder": placeholder, translate: "no", "data-i18n-skip": "" });
  let saved = null;   // the selection while a popover is open
  const remember = () => {
    const selection = getSelection();
    if (selection.rangeCount && input.contains(selection.anchorNode)) saved = selection.getRangeAt(0).cloneRange();
  };
  const restore = () => {
    const selection = getSelection();
    const inside = selection.rangeCount && input.contains(selection.anchorNode);
    input.focus();
    if (!inside && saved) { selection.removeAllRanges(); selection.addRange(saved); }
  };
  const run = (name, value) => { restore(); document.execCommand("styleWithCSS", false, false); document.execCommand(name, false, value); refreshState(); };

  // ---- format buttons, highlighted while active at the cursor
  const formatButtons = FORMATS.map(([command, label, tag, text]) => {
    const button = el("button", { type: "button", class: "ghost small social-format", title: label, "aria-pressed": "false",
      "data-command": command, onmousedown: (e) => e.preventDefault(), onclick: () => run(command) }, el(tag, { text }));
    return button;
  });
  const spoilerButton = el("button", { type: "button", class: "ghost small social-format", title: "剧透：别人点一下才能看到；在游戏里显示为乱码（&k）",
    "aria-pressed": "false", onmousedown: (e) => e.preventDefault(), onclick: () => toggleSpoiler() }, "▒ 剧透");
  const hint = el("p", { class: "muted small social-hint", hidden: "" }, "剧透内容在游戏里显示为乱码（&k），游戏内的玩家看不到。");
  const refreshState = () => {
    if (!input.contains(getSelection().anchorNode)) return;
    for (const button of formatButtons) {
      let on = false;
      try { on = document.queryCommandState(button.dataset.command); } catch { on = false; }
      button.classList.toggle("active", on);
      button.setAttribute("aria-pressed", String(on));
    }
    const node = getSelection().anchorNode;
    const inSpoiler = Boolean(node && (node.nodeType === 1 ? node : node.parentElement).closest("[data-mx-spoiler]"));
    spoilerButton.classList.toggle("active", inSpoiler);
    spoilerButton.setAttribute("aria-pressed", String(inSpoiler));
  };
  const onSelection = () => { if (!input.isConnected) { document.removeEventListener("selectionchange", onSelection); return; } refreshState(); };
  document.addEventListener("selectionchange", onSelection);
  input.addEventListener("input", () => { hint.hidden = !input.querySelector("[data-mx-spoiler]"); refreshState(); });

  const toggleSpoiler = () => {
    restore();
    const selection = getSelection();
    if (!selection.rangeCount) return;
    const node = selection.anchorNode;
    const existing = node && (node.nodeType === 1 ? node : node.parentElement).closest("[data-mx-spoiler]");
    if (existing && input.contains(existing)) {       // unwrap
      existing.replaceWith(...existing.childNodes);
    } else if (!selection.isCollapsed) {
      const range = selection.getRangeAt(0);
      const span = el("span", { "data-mx-spoiler": "", class: "social-spoiler" });
      span.append(range.extractContents());
      range.insertNode(span);
      selection.removeAllRanges();
      const after = document.createRange();
      after.selectNodeContents(span);
      selection.addRange(after);
    }
    hint.hidden = !input.querySelector("[data-mx-spoiler]");
    refreshState();
  };

  // ---- colour toolbox: palette, #RRGGBB, gradient over the selected text
  const colorButton = el("button", { type: "button", class: "ghost small", title: "颜色工具箱：色板、自定义颜色、渐变",
    onmousedown: (e) => { e.preventDefault(); remember(); } }, "🎨 颜色");
  colorButton.addEventListener("click", () => colorPanel(colorButton, {
    onColor: (c) => run("foreColor", c), onGradient: (from, to) => gradient(from, to) }));
  const gradient = (start, end) => {
    restore();
    const selection = getSelection();
    if (!selection.rangeCount || selection.isCollapsed) return false;
    const range = selection.getRangeAt(0);
    const text = [...range.toString()];
    if (!text.length) return false;
    range.deleteContents();
    const fragment = document.createDocumentFragment();
    const visible = text.filter((c) => c.trim() && !isEmoji(c)).length;
    let index = 0;
    for (const char of text) {
      if (!char.trim() || isEmoji(char) || char === "\uFE0F") { fragment.append(document.createTextNode(char)); continue; }
      const color = mix(start, end, visible > 1 ? index / (visible - 1) : 0);
      fragment.append(el("font", { color }, char));
      index++;
    }
    const lastNode = fragment.lastChild;
    range.insertNode(fragment);
    // the cursor after the coloured text: typing or an emoji must not replace it
    if (lastNode) { const after = document.createRange(); after.setStartAfter(lastNode); after.collapse(true); selection.removeAllRanges(); selection.addRange(after); }
    remember();
    return true;
  };

  // ---- the 44 emoji of the Minecraft font
  const emojiButton = el("button", { type: "button", class: "ghost small", title: "表情（游戏里也能显示的 44 个）",
    onmousedown: (e) => { e.preventDefault(); remember(); } }, "☺ 表情");
  emojiButton.addEventListener("click", () => emojiPanel(emojiButton, (emoji) => {
    restore(); insertUncoloured(emoji); remember();
  }));
  // An emoji keeps its own (default) colour: inside coloured text the colour is split around it.
  // (execCommand would put it into the coloured element before the cursor.)
  const insertUncoloured = (text) => {
    const selection = getSelection();
    if (!selection.rangeCount || !input.contains(selection.anchorNode)) { input.focus(); document.execCommand("insertText", false, text); return; }
    const range = selection.getRangeAt(0);
    range.deleteContents();
    splitOut(range, input, "font[color], span[data-mx-color]");
    const node = document.createTextNode(text);
    range.insertNode(node);
    range.setStartAfter(node);
    range.collapse(true);
    selection.removeAllRanges();
    selection.addRange(range);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  };

  // 清除格式: the selection (nothing selected: the whole message) loses every inline format —
  // bold, colours, gradients, spoilers… Formatting around the selection is split, not removed.
  const clearFormat = () => {
    restore();
    const selection = getSelection();
    if (!selection.rangeCount) return;
    let range = selection.getRangeAt(0);
    const whole = range.collapsed;
    if (whole) { range = document.createRange(); range.selectNodeContents(input); }
    const cleaned = unformatted(range.extractContents());
    splitOut(range, input, FORMAT_TAGS);
    const first = cleaned.firstChild, last = cleaned.lastChild;
    range.insertNode(cleaned);
    for (const element of [...input.querySelectorAll(FORMAT_TAGS)]) if (!element.textContent && !element.querySelector("br, img")) element.remove();
    if (first && last && input.contains(first) && input.contains(last)) {
      const chosen = document.createRange(); chosen.setStartBefore(first); chosen.setEndAfter(last);
      if (whole) chosen.collapse(false);     // nothing was selected: the cursor goes to the end
      selection.removeAllRanges(); selection.addRange(chosen);
    }
    input.dispatchEvent(new Event("input", { bubbles: true }));
  };

  const counter = el("span", { class: "muted small" });
  const send = el("button", { type: "button", text: "发送" });
  const submit = async () => {
    const text = input.innerText.trim();
    if (!text) return;
    if (text.length > maxChars) { counter.textContent = `超过 ${maxChars} 字`; return; }
    send.disabled = true;
    try { await onSend(input.innerHTML); input.replaceChildren(); counter.textContent = ""; hint.hidden = true; }
    catch (error) { counter.textContent = error.message; }
    send.disabled = false;
    input.focus();
  };
  send.addEventListener("click", submit);
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) { event.preventDefault(); submit(); }
  });
  input.addEventListener("paste", (event) => {   // paste as plain text
    event.preventDefault();
    document.execCommand("insertText", false, event.clipboardData.getData("text/plain"));
  });
  const toolbar = el("div", { class: "social-toolbar" }, ...formatButtons, spoilerButton, colorButton, emojiButton,
    el("button", { type: "button", class: "ghost small", text: "清除格式", title: "清除选中文字的格式（没有选中时清除整条消息的格式）",
      onmousedown: (e) => e.preventDefault(), onclick: clearFormat }));
  return { node: el("div", { class: "social-composer" }, toolbar, hint, input, el("div", { class: "row gap social-send" }, counter, send)), input, toolbar };
}

// ------------------------------------------------------------------ Markdown 工具栏 (个人主页、团队公告)
// The chat toolbar for a <textarea> of Markdown: it writes Markdown / the allowed HTML around the selection
// (颜色 <span data-mx-color>, 底纹 <span data-mx-bg-color>, 渐变 <font color> per letter) and inserts
// blocks (表格, 代码块, 折叠, 分页符…). Typing keeps the browser's undo (execCommand insertText).
const HIGHLIGHTS = ["#FFF59D", "#FFE082", "#FFCC80", "#FFAB91", "#F8BBD0", "#E1BEE7", "#C5CAE9", "#BBDEFB",
  "#B2EBF2", "#C8E6C9", "#DCEDC8", "#E0E0E0", "#FFFF55", "#55FFFF", "#FF55FF", "#55FF55"];
const INLINE_MARKS = [["粗体", "B", "b", "**", "**"], ["斜体", "I", "i", "*", "*"], ["下划线", "U", "u", "__", "__"],
  ["删除线", "S", "del", "~~", "~~"], ["剧透：别人点一下才能看到", "▒ 剧透", "", "||", "||"], ["行内代码", "</>", "code", "`", "`"]];
const BLOCKS = [
  ["标题", "H", (sel) => linePrefix(sel, "## ")],
  ["引用", "❝", (sel) => linePrefix(sel, "> ")],
  ["列表", "•", (sel) => linePrefix(sel, "- ")],
  ["编号列表", "1.", (sel) => sel.split("\n").map((l, i) => `${i + 1}. ${l}`).join("\n")],
  ["待办列表", "☑", (sel) => linePrefix(sel, "- [ ] ")],
  ["链接", "🔗", (sel) => `[${sel || "文字"}](https://)`],
  ["表格", "▦", () => "\n| 标题 | 居中 | 靠右 |\n| --- | :---: | ---: |\n| 内容 | 内容 | 1 |\n| 内容 | 内容 | 2 |\n"],
  ["代码块", "{ }", (sel) => `\n\`\`\`\n${sel || "代码"}\n\`\`\`\n`],
  ["可折叠区块", "▸ 折叠", (sel) => `\n<details>\n<summary>点开看更多</summary>\n\n${sel || "折叠的内容（里面可以用其它格式）"}\n\n</details>\n`],
  ["分隔线", "—", () => "\n---\n"],
  ["分页符：后面的内容在新的一页，查看时有换页按钮", "⤓ 分页", () => "\n=== 分页：新的一页 ===\n"],
];

// 清除格式 in Markdown: [start, end) loses its inline HTML tags and Markdown marks. A tag pair that
// reaches outside the selection is closed before it and reopened after it, so nothing is left unbalanced.
// Returns the new text.
const INLINE_TAG = /<(\/?)(b|strong|i|em|u|s|del|strike|code|sub|sup|mark|span|font)\b[^<>]*>/gi;
export function clearMarkup(value, start, end) {
  // a selection edge inside a tag moves to the tag's edge
  const inTag = (at) => { const open = value.lastIndexOf("<", at - 1), close = value.lastIndexOf(">", at - 1); return open > close && value.indexOf(">", at) >= 0 ? open : -1; };
  if (inTag(start) >= 0) start = inTag(start);
  if (inTag(end) >= 0) end = value.indexOf(">", end) + 1;
  // Markdown marks in the selection (they never contain < or >, so tags stay intact)
  const chosen = value.slice(start, end).replace(/\*\*|__|~~|\|\||`/g, "").replace(/(^|[^*])\*([^*\s][^*]*)\*/g, "$1$2");
  value = value.slice(0, start) + chosen + value.slice(end);
  end = start + chosen.length;
  const pairs = [], stack = [];
  for (const match of value.matchAll(INLINE_TAG)) {
    const tag = { at: match.index, end: match.index + match[0].length, name: match[2].toLowerCase(), text: match[0] };
    if (!match[1]) { stack.push(tag); continue; }
    const index = stack.map((t) => t.name).lastIndexOf(tag.name);
    if (index >= 0) pairs.push({ open: stack.splice(index, 1)[0], close: tag });
  }
  const edits = [];   // [position, deleteLength, insertText, order]
  for (const { open, close } of pairs) {
    if (open.end > end || close.at < start) continue;          // the formatted text is outside the selection
    // formatted text left outside the selection keeps its format (a tag right at the edge just goes)
    const before = open.end < start, after = close.at > end;
    if (before) edits.push([start, 0, `</${open.name}>`, -open.at]); else edits.push([open.at, open.end - open.at, "", 0]);
    if (after) edits.push([end, 0, open.text, open.at]); else edits.push([close.at, close.end - close.at, "", 0]);
  }
  // unpaired tags inside the selection go too
  const paired = new Set(pairs.flatMap((p) => [p.open.at, p.close.at]));
  for (const match of value.slice(start, end).matchAll(INLINE_TAG)) {
    if (!paired.has(start + match.index)) edits.push([start + match.index, match[0].length, "", 0]);
  }
  // inserts at one position: closing tags innermost first, reopened ones outermost first, before a deletion there
  edits.sort((a, b) => a[0] - b[0] || (a[1] ? 1 : 0) - (b[1] ? 1 : 0) || a[3] - b[3]);
  let result = "", at = 0;
  for (const [position, length, insert] of edits) {
    if (position < at) continue;
    result += value.slice(at, position) + insert;
    at = position + length;
  }
  return result + value.slice(at);
}

// what changed between two texts: replace [from, to) of `before` with `text`
export function changedPart(before, after) {
  let from = 0;
  while (from < before.length && from < after.length && before[from] === after[from]) from++;
  let tail = 0;
  while (tail < before.length - from && tail < after.length - from && before[before.length - 1 - tail] === after[after.length - 1 - tail]) tail++;
  return { from, to: before.length - tail, text: after.slice(from, after.length - tail) };
}

function linePrefix(text, prefix) {
  return (text || "").split("\n").map((l) => prefix + l).join("\n");
}

export function markdownToolbar(textarea) {
  const selection = () => [textarea.selectionStart, textarea.selectionEnd];
  let kept = [0, 0];
  // replaces [start, end) with text; the cursor goes after it, or `selectPart` [from, to) of it is selected
  const insert = (text, [start, end] = selection(), selectPart = null) => {
    textarea.focus();
    textarea.setSelectionRange(start, end);
    if (!document.execCommand("insertText", false, text)) {
      textarea.setRangeText(text, start, end, "end");
      textarea.dispatchEvent(new Event("input", { bubbles: true }));
    }
    if (selectPart) textarea.setSelectionRange(start + selectPart[0], start + selectPart[1]);
    else textarea.setSelectionRange(start + text.length, start + text.length);
  };
  // wrap every non-empty line of the selection (inline marks end with the line); without a selection
  // the placeholder is inserted and selected, ready to be typed over
  const wrap = (before, after, placeholder = "文字", range = selection()) => {
    const chosen = textarea.value.slice(...range);
    if (!chosen) { insert(before + placeholder + after, range, [before.length, before.length + placeholder.length]); return; }
    insert(chosen.split("\n").map((l) => l.trim() ? before + l + after : l).join("\n"), range);
  };
  const button = (title, label, tag, onclick, keep) => el("button", { type: "button", class: "ghost small social-format", title,
    onmousedown: (e) => { e.preventDefault(); if (keep) kept = selection(); }, onclick }, tag ? el(tag, { text: label }) : label);
  const marks = INLINE_MARKS.map(([title, label, tag, before, after]) => button(title, label, tag, () => wrap(before, after)));
  const color = button("文字颜色：色板、自定义颜色、渐变", "🎨 颜色", "", () => colorPanel(color, {
    onColor: (c) => wrap(`<span data-mx-color="${c}">`, "</span>", "文字", kept),
    onGradient: (from, to) => {
      const text = textarea.value.slice(...kept);
      if (!text.trim()) return false;
      const chars = [...text], visible = chars.filter((c) => c.trim() && !isEmoji(c)).length;
      let index = 0;
      insert(chars.map((c) => {
        if (!c.trim() || "<>&".includes(c) || isEmoji(c) || c === "\uFE0F") return c;
        const value = mix(hex(from), hex(to), visible > 1 ? index++ / (visible - 1) : 0);
        return `<font color="${value}">${c}</font>`;
      }).join(""), kept);
      return true;
    } }), true);
  const background = button("文字底纹（背景色）", "🖍 底纹", "", () => colorPanel(background, { colors: HIGHLIGHTS, start: "#FFF59D",
    onColor: (c) => wrap(`<span data-mx-bg-color="${c}">`, "</span>", "文字", kept) }), true);
  const emoji = button("表情（游戏里也能显示的 44 个）", "☺ 表情", "", () => emojiPanel(emoji, (e) => {
    insert(e, kept);
    kept = selection();
  }), true);
  const clear = button("清除选中文字的格式（颜色、底纹、粗体等）", "清除格式", "", () => {
    const [start, end] = selection();
    if (start === end) return;
    const { from, to, text } = changedPart(textarea.value, clearMarkup(textarea.value, start, end));
    if (from === to && !text) return;
    insert(text, [from, to]);
    textarea.setSelectionRange(from, from + text.length);
  });
  const blocks = BLOCKS.map(([title, label, make]) => button(title, label, "", () => {
    const [start, end] = selection();
    let text = make(textarea.value.slice(start, end));
    // block syntax needs its own line
    if (!text.startsWith("\n") && start > 0 && textarea.value[start - 1] !== "\n" && /^(#|>|-|\d+\.)/.test(text)) text = "\n" + text;
    insert(text, [start, end]);
  }));
  return el("div", { class: "social-toolbar below social-md-toolbar" }, ...marks, color, background, emoji, clear,
    el("span", { class: "social-toolbar-gap", "aria-hidden": "true" }), ...blocks);
}
