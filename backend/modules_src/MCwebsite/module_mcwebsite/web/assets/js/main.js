// 入口：读取 /api/me，显示登录页或首页，连接顶栏按钮。
"use strict";
import { LOCAL_KEY, api, applyTheme, me, setMe } from "./core.js";
import { renderAccount, renderDashboard } from "./dashboard.js";
import { renderLogin, showMessage } from "./login.js";
import { normaliseLocal, openSettings, setupCssControls } from "./settings.js";
import { openShare } from "./share.js";

export async function boot() {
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
    me.settings = normaliseLocal(JSON.parse(localStorage.getItem(LOCAL_KEY) || "null"));
  }
  applyTheme(me.settings.theme);
  renderAccount();
  route();
}

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("open-settings").addEventListener("click", openSettings);
  document.getElementById("open-share").addEventListener("click", () => { location.hash = "#share"; });
  document.getElementById("open-home").addEventListener("click", () => { location.hash = ""; });
  window.addEventListener("hashchange", route);
  document.getElementById("logout").addEventListener("click", async () => {
    await api("POST", "/api/logout").catch(() => {});
    location.reload();
  });
  setupCssControls();
  boot();
});

// #share 显示文件分享页，其余显示首页。
function route() {
  if (!me || !me.loggedIn) return;
  const sharing = location.hash === "#share" && me.share;
  document.getElementById("open-share").hidden = !me.share || sharing;
  document.getElementById("open-home").hidden = !sharing;
  if (sharing) openShare(); else renderDashboard();
}
