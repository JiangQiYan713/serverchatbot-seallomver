// 设置对话框：主题、组件开关与顺序、自定义 CSS（已登录玩家同步到账号，游客存在浏览器里）。
"use strict";
import { api, applyTheme, el, me, reloadUserCss } from "./core.js";
import { renderDashboard } from "./dashboard.js";

// ---------------------------------------------------------------- settings

export function normaliseLocal(saved) {
  const ids = me.widgets.map((w) => w.id);
  const order = [];
  for (const item of (saved && saved.widgets) || []) {
    if (ids.includes(item.id) && !order.some((o) => o.id === item.id)) order.push({ id: item.id, enabled: item.enabled !== false });
  }
  for (const id of ids) if (!order.some((o) => o.id === id)) order.push({ id, enabled: true });
  return { widgets: order, theme: (saved && saved.theme) || "auto", viewer: (saved && saved.viewer) || {} };
}

export function openSettings() {
  const dialog = document.getElementById("settings");
  const draft = structuredClone(me.settings);
  document.getElementById("theme").value = draft.theme;
  document.getElementById("sync-note").textContent = me.canSync
    ? "设置保存在你的账号上，换一台设备登录也会同步。"
    : "游客的设置只保存在这个浏览器里。";
  document.getElementById("settings-error").textContent = "";
  const titles = new Map(me.widgets.map((w) => [w.id, w]));
  const list = document.getElementById("widget-list");

  function draw() {
    list.replaceChildren(...draft.widgets.map((item, index) => {
      const widget = titles.get(item.id);
      const checkbox = el("input", { type: "checkbox", onchange: (e) => { item.enabled = e.target.checked; } });
      checkbox.checked = item.enabled;
      const move = (delta) => () => {
        const target = index + delta;
        if (target < 0 || target >= draft.widgets.length) return;
        [draft.widgets[index], draft.widgets[target]] = [draft.widgets[target], draft.widgets[index]];
        draw();
      };
      return el("li", {},
        el("label", {}, checkbox, widget.title, el("span", { class: "muted", text: widget.description })),
        el("button", { type: "button", class: "ghost", text: "↑", "aria-label": "上移", onclick: move(-1) }),
        el("button", { type: "button", class: "ghost", text: "↓", "aria-label": "下移", onclick: move(1) }));
    }));
  }
  draw();

  const cssSection = document.getElementById("css-section");
  cssSection.hidden = !me.customCss.allowed;
  if (me.customCss.allowed) {
    fetch("/api/css?t=" + Date.now(), { credentials: "same-origin" }).then((r) => r.text()).then((text) => {
      document.getElementById("css-text").value = text;
    });
  }

  document.getElementById("settings-save").onclick = async () => {
    draft.theme = document.getElementById("theme").value;
    try {
      if (me.canSync) {
        const result = await api("PUT", "/api/settings", draft);
        me.settings = result.settings;
      } else {
        localStorage.setItem(LOCAL_KEY, JSON.stringify(draft));
        me.settings = draft;
      }
      applyTheme(me.settings.theme);
      renderDashboard();
      dialog.close();
    } catch (error) {
      document.getElementById("settings-error").textContent = error.message;
    }
  };
  dialog.showModal();
}

export function setupCssControls() {
  const text = document.getElementById("css-text");
  const error = document.getElementById("settings-error");
  document.getElementById("css-file").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    if (me.customCss.maxBytes && file.size > me.customCss.maxBytes) {
      error.textContent = `CSS 文件不能超过 ${Math.floor(me.customCss.maxBytes / 1024)} KB`;
      return;
    }
    text.value = await file.text();
    event.target.value = "";
  });
  document.getElementById("css-save").addEventListener("click", async () => {
    try {
      await api("PUT", "/api/css", text.value, true);
      error.textContent = "";
      reloadUserCss();
    } catch (problem) {
      error.textContent = problem.message;
    }
  });
  document.getElementById("css-clear").addEventListener("click", async () => {
    try {
      await api("DELETE", "/api/css");
      text.value = "";
      reloadUserCss();
    } catch (problem) {
      error.textContent = problem.message;
    }
  });
}
