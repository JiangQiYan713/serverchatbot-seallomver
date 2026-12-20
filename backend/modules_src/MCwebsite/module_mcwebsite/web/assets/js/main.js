// 入口：读取 /api/me，显示登录页，或顶栏标签页 + 当前标签页的组件；“组件箱”按钮进入 / 退出编辑。
// 地址栏 #tab=<id> 记住当前标签页，#share 是文件分享。
"use strict";
import { LOCAL_KEY, api, applyTheme, me, setMe } from "./core.js";
import { SHARE_TAB, currentTab, narrow, renderAccount, renderBoard, renderTabsBar, view } from "./dashboard.js";
import { finishDesign, isEditing, redrawDesign, startDesign } from "./design.js";
import { normaliseLocal } from "./layout.js";
import { celebrate } from "./effects.js";
import { renderLogin, showMessage } from "./login.js";
import { openShare } from "./share.js";
import { initI18n, languageButton } from "./i18n.js";

let languageReady = null;

export async function boot() {
  // the language first, so the page is drawn in it (also for guests and the login page)
  languageReady = languageReady || initI18n().then(() => document.getElementById("lang").replaceChildren(languageButton()));
  await languageReady;
  try {
    setMe(await api("GET", "/api/me"));
  } catch (error) {
    showMessage(error.message);
    return;
  }
  document.title = me.title;
  document.getElementById("brand").textContent = me.title;
  if (!me.loggedIn) {
    applyTheme("auto");
    renderLogin();
    return;
  }
  if (me.guest) {
    me.settings = normaliseLocal(JSON.parse(localStorage.getItem(LOCAL_KEY) || "null"), me.settings);
  }
  applyTheme(me.settings.theme);
  renderAccount();
  route();
  if (me.birthdayToday) celebrate(me.name);
}

function tabFromHash() {
  if (location.hash === "#share") return SHARE_TAB;
  const match = /^#tab=([A-Za-z0-9_-]{1,16})$/.exec(location.hash);
  return match ? match[1] : "";
}

function pick(tabId) {
  const hash = tabId === SHARE_TAB ? "#share" : tabId ? `#tab=${tabId}` : "";
  if (location.hash !== hash && (hash || location.hash)) location.hash = hash; else route();
}

function route() {
  if (!me || !me.loggedIn || isEditing()) return;
  const layout = me.settings.layout;
  view.tab = tabFromHash();
  view.tab = currentTab(layout);
  renderTabsBar(layout, pick);
  if (view.tab === SHARE_TAB) openShare(); else renderBoard(layout, view.tab);
}

document.addEventListener("DOMContentLoaded", () => {
  window.addEventListener("hashchange", route);
  // 手机和电脑之间切换（旋转屏幕、调窗口宽度）：组件箱换成对应的编辑方式
  narrow.addEventListener("change", () => { if (isEditing()) redrawDesign(); });
  document.getElementById("design").addEventListener("click", () => {
    if (isEditing()) finishDesign(true);
    else startDesign(() => pick(view.tab));
  });
  boot();
});
