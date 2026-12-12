// 聊天输入框：格式按钮（激活时高亮）、颜色工具箱（色板、#RRGGBB、渐变）、剧透、Mojangles 表情。
// 输出的 HTML 由后台按允许的子集清理（b i u del span[data-mx-color|data-mx-spoiler] font[color]），
// 同步到游戏时插件把颜色、渐变（逐字颜色）和剧透（&k 乱码）转换成 Minecraft 格式。
"use strict";
import { el } from "/assets/js/core.js";

// Java Edition 1.20.2+ 的 Mojangles 字体支持的 44 个表情（https://minecraft.wiki/w/Mojangles）；
// 网页上按网页字体显示，在游戏里也能正常显示。
export const MOJANGLES_EMOJI = [..."☀☁☂☃☄☑☔☠☮☯☹☺♀♂♠♣♥♦⚓⚔⚗⚠⚡⛄⛈⛏✉✔❣❤❄"].concat(
  ["🔥", "🌊", "🗡", "🏹", "🪓", "🔱", "🎣", "🧪", "✂", "🍖", "🪣", "🔔", "⏳"]);

const PALETTE = ["#AA0000", "#FF5555", "#FFAA00", "#FFFF55", "#00AA00", "#55FF55", "#55FFFF", "#00AAAA",
  "#0000AA", "#5555FF", "#FF55FF", "#AA00AA", "#FFFFFF", "#AAAAAA", "#555555", "#000000"];   // Minecraft 的 16 色
const FORMATS = [["bold", "粗体", "b", "B"], ["italic", "斜体", "i", "I"], ["underline", "下划线", "u", "U"],
  ["strikeThrough", "删除线", "del", "S"]];

function hex(value) {
  const match = /^#?([0-9a-fA-F]{6})$/.exec(String(value).trim());
  return match ? "#" + match[1].toUpperCase() : null;
}

function mix(a, b, t) {
  const pa = [1, 3, 5].map((i) => parseInt(a.slice(i, i + 2), 16));
  const pb = [1, 3, 5].map((i) => parseInt(b.slice(i, i + 2), 16));
  return "#" + pa.map((v, i) => Math.round(v + (pb[i] - v) * t).toString(16).padStart(2, "0")).join("").toUpperCase();
}

// A small popover under a toolbar button; closes on outside click / Escape.
function popover(anchor, content) {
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
    input.focus();
    if (saved) { const selection = getSelection(); selection.removeAllRanges(); selection.addRange(saved); }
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
  colorButton.addEventListener("click", () => {
    const custom = el("input", { type: "color", value: "#FF5555", "aria-label": "自定义颜色" });
    const code = el("input", { value: "#FF5555", maxlength: "7", size: "8", "aria-label": "RRGGBB", spellcheck: "false" });
    custom.addEventListener("input", () => { code.value = custom.value.toUpperCase(); });
    code.addEventListener("input", () => { const value = hex(code.value); if (value) custom.value = value.toLowerCase(); });
    const from = el("input", { type: "color", value: "#ff5555", "aria-label": "渐变起点" });
    const to = el("input", { type: "color", value: "#5555ff", "aria-label": "渐变终点" });
    const message = el("p", { class: "muted small" });
    const box = popover(colorButton, el("div", { class: "social-color-box" },
      el("div", { class: "social-palette" }, ...PALETTE.map((c) => {
        const swatch = el("button", { type: "button", class: "social-color", title: c, onclick: () => { run("foreColor", c); box.remove(); } });
        swatch.style.background = c;
        return swatch;
      })),
      el("div", { class: "row gap" }, custom, code, el("button", { type: "button", class: "ghost small", text: "使用",
        onclick: () => { const value = hex(code.value); if (!value) { message.textContent = "颜色格式是 RRGGBB"; return; } run("foreColor", value); box.remove(); } })),
      el("div", { class: "row gap" }, el("span", { class: "small", text: "渐变" }), from, el("span", { text: "→" }), to,
        el("button", { type: "button", class: "ghost small", text: "应用到选中文字", onclick: () => {
          if (!gradient(from.value, to.value)) { message.textContent = "先选中要渐变的文字"; return; }
          box.remove();
        } })),
      message));
  });
  const gradient = (start, end) => {
    restore();
    const selection = getSelection();
    if (!selection.rangeCount || selection.isCollapsed) return false;
    const range = selection.getRangeAt(0);
    const text = [...range.toString()];
    if (!text.length) return false;
    range.deleteContents();
    const fragment = document.createDocumentFragment();
    const visible = text.filter((c) => c.trim()).length;
    let index = 0;
    for (const char of text) {
      if (!char.trim()) { fragment.append(document.createTextNode(char)); continue; }
      const color = mix(start, end, visible > 1 ? index / (visible - 1) : 0);
      fragment.append(el("font", { color }, char));
      index++;
    }
    range.insertNode(fragment);
    return true;
  };

  // ---- the 44 emoji of the Minecraft font
  const emojiButton = el("button", { type: "button", class: "ghost small", title: "表情（游戏里也能显示的 44 个）",
    onmousedown: (e) => { e.preventDefault(); remember(); } }, "☺ 表情");
  emojiButton.addEventListener("click", () => {
    const box = popover(emojiButton, el("div", { class: "social-emoji-box" }, ...MOJANGLES_EMOJI.map((emoji) =>
      el("button", { type: "button", class: "social-emoji", text: emoji, title: `U+${emoji.codePointAt(0).toString(16).toUpperCase()}`,
        onmousedown: (e) => e.preventDefault(),
        onclick: () => { restore(); document.execCommand("insertText", false, emoji); remember(); } }))));
    box.addEventListener("click", (event) => event.stopPropagation());
  });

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
    el("button", { type: "button", class: "ghost small", text: "清除格式", onmousedown: (e) => e.preventDefault(),
      onclick: () => { run("removeFormat"); } }));
  return { node: el("div", { class: "social-composer" }, toolbar, hint, input, el("div", { class: "row gap social-send" }, counter, send)), input, toolbar };
}
