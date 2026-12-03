// MatrixChatBridge 玩家网页。所有数据都用 textContent 写入页面，不拼接 HTML。
"use strict";

const TIER_NAMES = { guest: "游客", player: "玩家", op: "OP", owner: "Owner" };
const LOCAL_KEY = "mcweb-guest-settings";
let me = null;

// ------------------------------------------------------------------ helpers

async function api(method, path, body, raw) {
  const options = { method, credentials: "same-origin", headers: { "X-Requested-With": "mcweb" } };
  if (body !== undefined) {
    options.body = raw ? body : JSON.stringify(body);
    options.headers["Content-Type"] = raw ? "text/css" : "application/json";
  }
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.error || `请求失败（${response.status}）`);
  }
  return data;
}

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "style") node.style.cssText = value; // CSSOM: allowed by the CSP
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child !== null && child !== undefined) {
      node.append(typeof child === "string" ? document.createTextNode(child) : child);
    }
  }
  return node;
}

function kv(pairs) {
  const list = el("dl", { class: "kv" });
  for (const [key, value] of pairs) {
    if (value === null || value === undefined || value === "") continue;
    list.append(el("dt", { text: key }), el("dd", {}, value instanceof Node ? value : String(value)));
  }
  return list;
}

function time(ms) {
  if (!ms) return "—";
  return new Date(ms).toLocaleString();
}

function yesNo(value, yes = "是", no = "否") {
  return el("span", { class: value ? "yes" : "no", text: value ? yes : no });
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme || "auto";
}

function reloadUserCss() {
  const link = document.getElementById("user-css");
  link.href = "/api/css?t=" + Date.now();
}

// ------------------------------------------------------------------- boot

async function boot() {
  try {
    me = await api("GET", "/api/me");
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
  renderDashboard();
}

function showMessage(text) {
  const app = document.getElementById("app");
  app.replaceChildren(el("p", { class: "error center", text }));
}

// ------------------------------------------------------------------- login

function renderLogin() {
  document.getElementById("account").hidden = true;
  const error = el("p", { class: "error", role: "alert" });
  const name = el("input", { name: "name", autocomplete: "username", placeholder: "游戏名", maxlength: "32", required: "" });
  const password = el("input", { name: "password", type: "password", autocomplete: "current-password", placeholder: "游戏内的登录密码（AuthMe）", required: "" });
  const submit = el("button", { type: "submit", text: "登录" });
  const form = el("form", {
    onsubmit: async (event) => {
      event.preventDefault();
      submit.disabled = true;
      error.textContent = "";
      try {
        await api("POST", "/api/login", { name: name.value.trim(), password: password.value });
        location.reload();
      } catch (problem) {
        error.textContent = problem.message;
        submit.disabled = false;
      }
    },
  }, name, password, submit, error);
  if (!me.passwordLogin) {
    for (const input of [name, password, submit]) input.disabled = true;
  }
  const box = el("section", { class: "login card" },
    el("h2", { text: "登录" }),
    me.loginNotice ? el("p", { class: "notice muted", text: me.loginNotice }) : null,
    form);
  if (me.allowGuest) {
    box.append(el("p", { class: "or", text: "或" }), el("button", {
      type: "button", class: "ghost", style: "width:100%",
      text: "以游客身份进入",
      onclick: async () => {
        try {
          await api("POST", "/api/guest");
          location.reload();
        } catch (problem) {
          error.textContent = problem.message;
        }
      },
    }));
  }
  document.getElementById("app").replaceChildren(box);
}

// --------------------------------------------------------------- dashboard

function renderAccount() {
  document.getElementById("account").hidden = false;
  document.getElementById("who-name").textContent = me.name;
  const badge = document.getElementById("who-role");
  badge.textContent = me.roleName;
  badge.className = "badge " + me.role;
}

function renderDashboard() {
  const grid = el("div", { class: "grid" });
  const known = new Map(me.widgets.map((w) => [w.id, w]));
  for (const item of me.settings.widgets) {
    const widget = known.get(item.id);
    if (!widget || !item.enabled) continue;
    const body = el("div", {}, el("p", { class: "muted", text: "加载中…" }));
    grid.append(el("article", { class: "card widget-" + widget.id },
      el("header", {}, el("h2", { text: widget.title }),
        widget.tier !== "guest" && widget.tier !== "player" ? el("span", { class: "tier", text: TIER_NAMES[widget.tier] + " 组件" }) : null),
      body));
    loadWidget(widget.id, body);
  }
  if (!grid.children.length) {
    grid.append(el("p", { class: "muted", text: "没有启用任何组件，可以在“设置”里打开。" }));
  }
  document.getElementById("app").replaceChildren(grid);
}

async function loadWidget(id, body) {
  try {
    const data = await api("GET", "/api/widget/" + encodeURIComponent(id));
    body.replaceChildren(RENDERERS[id](data));
  } catch (error) {
    body.replaceChildren(el("p", { class: "error", text: error.message }));
  }
}

const RENDERERS = {
  server(data) {
    const box = el("div");
    if (data.server) {
      box.append(el("div", { class: "big", text: `${data.onlineCount} / ${data.maxPlayers}` }),
        el("p", { class: "muted", text: `${data.server} 在线人数 · Minecraft ${data.version}` }));
    } else {
      box.append(el("p", { class: "muted", text: "服务器暂时没有连接。" }));
    }
    if (data.servers.length > 1) {
      box.append(el("p", { class: "muted", text: "已连接：" + data.servers.map((s) => s.name).join("、") }));
    }
    return box;
  },

  account(data) {
    const pairs = [
      ["游戏名", data.name],
      ["UUID", data.uuid],
      ["服务器", data.server],
      ["网页身份", data.role],
      ["Matrix", data.matrixId || "未绑定"],
      ["在线", yesNo(data.online, "在线" + (data.world ? `（${data.world}）` : ""), "离线")],
      ["首次进服", time(data.firstPlayed)],
      ["最近在线", data.online ? "现在" : time(data.lastPlayed)],
    ];
    for (const [key, value] of Object.entries(data.placeholders || {})) pairs.push([key, value]);
    return kv(pairs);
  },

  skin(data) {
    const canvas = el("canvas", { width: "16", height: "32", style: "width:96px;height:192px" });
    const status = el("p", { class: "muted", text: "加载皮肤…" });
    const image = new Image();
    image.onload = () => {
      drawSkin(canvas, image);
      status.replaceChildren(el("a", { href: data.url, download: data.name + ".png", text: "下载皮肤文件" }));
    };
    image.onerror = () => { status.textContent = "没有找到皮肤（离线服未使用正版皮肤时可能显示不出）。"; };
    image.src = data.url;
    return el("div", { class: "skin" }, canvas, el("div", {}, el("p", { text: data.name }), status));
  },

  map(data) {
    return el("p", {}, el("a", { href: data.url, target: "_blank", rel: "noopener noreferrer", text: "打开 dynmap 地图 ↗" }));
  },

  online(data) {
    const table = el("table", {}, el("tr", {}, el("th", { text: "玩家" }), el("th", { text: "世界" }), el("th", { text: "延迟" })));
    for (const player of data.players || []) {
      table.append(el("tr", {},
        el("td", {}, player.name, player.op ? el("span", { class: "badge op", text: "OP", style: "margin-left:6px" }) : null),
        el("td", { text: player.world }),
        el("td", { text: player.pingMs + " ms" })));
    }
    const tps = data.tps !== undefined ? `TPS ${Number(data.tps).toFixed(1)}` : "";
    const mspt = data.mspt !== undefined ? ` · MSPT ${Number(data.mspt).toFixed(1)}` : "";
    return el("div", {},
      el("p", { class: "muted", text: `${data.server}：${data.onlineCount} / ${data.maxPlayers} 在线 ${tps}${mspt}` }),
      data.players && data.players.length ? table : el("p", { class: "muted", text: "当前没有玩家在线。" }));
  },

  plugins(data) {
    const box = el("div");
    if (!data.servers.length) box.append(el("p", { class: "muted", text: "没有已连接的服务器。" }));
    for (const server of data.servers) {
      const pairs = Object.entries(server.integrations).map(([name, version]) => [
        name + (data.servers[0].required.includes(name) ? "（必选）" : ""),
        yesNo(Boolean(version), version || "", "未安装"),
      ]);
      box.append(el("h3", { text: `${server.name}（插件 ${server.plugin || "?"}，${server.platform || "?"}）` }), kv(pairs));
    }
    return box;
  },

  site(data) {
    const sessions = Object.entries(data.sessions).map(([role, n]) => `${TIER_NAMES[role] || role} ${n}`).join("，") || "无";
    const cert = data.https;
    const box = el("div", {}, kv([
      ["模块版本", data.version],
      ["运行时间", Math.floor(data.uptimeSeconds / 3600) + " 小时"],
      ["有效会话", sessions],
      ["证书", `${cert.mode}（${cert.hostnames.join("、")}）`],
      ["证书到期", cert.expires ? `${new Date(cert.expires).toLocaleDateString()}（剩 ${cert.daysLeft} 天）` : "—"],
      ["续期错误", cert.lastError],
    ]));
    const table = el("table", {}, el("tr", {}, el("th", { text: "时间" }), el("th", { text: "账号" }), el("th", { text: "IP" }), el("th", { text: "结果" })));
    for (const item of data.recentLogins) {
      const when = new Date(item.at).toLocaleString([], { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
      table.append(el("tr", {}, el("td", { class: "nowrap", text: when }), el("td", { text: item.account }),
        el("td", { text: item.ip }), el("td", {}, yesNo(item.ok, "成功", "失败"))));
    }
    box.append(el("h3", { text: "最近登录", style: "margin-top:12px" }), table);
    return box;
  },
};

// Front view of a 64×64 (or old 64×32) skin, outer layer on top.
function drawSkin(canvas, image) {
  const ctx = canvas.getContext("2d");
  ctx.imageSmoothingEnabled = false;
  const modern = image.height === 64;
  const parts = [
    // [sx, sy, w, h, dx, dy]  base layer
    [8, 8, 8, 8, 4, 0],     // head
    [20, 20, 8, 12, 4, 8],  // body
    [44, 20, 4, 12, 0, 8],  // right arm (viewer's left)
    modern ? [36, 52, 4, 12, 12, 8] : [44, 20, 4, 12, 12, 8], // left arm
    [4, 20, 4, 12, 4, 20],  // right leg
    modern ? [20, 52, 4, 12, 8, 20] : [4, 20, 4, 12, 8, 20], // left leg
    // outer layer
    [40, 8, 8, 8, 4, 0],
  ];
  if (modern) {
    parts.push([20, 36, 8, 12, 4, 8], [44, 36, 4, 12, 0, 8], [52, 52, 4, 12, 12, 8],
      [4, 36, 4, 12, 4, 20], [4, 52, 4, 12, 8, 20]);
  }
  for (const [sx, sy, w, h, dx, dy] of parts) ctx.drawImage(image, sx, sy, w, h, dx, dy, w, h);
}

// ---------------------------------------------------------------- settings

function normaliseLocal(saved) {
  const ids = me.widgets.map((w) => w.id);
  const order = [];
  for (const item of (saved && saved.widgets) || []) {
    if (ids.includes(item.id) && !order.some((o) => o.id === item.id)) order.push({ id: item.id, enabled: item.enabled !== false });
  }
  for (const id of ids) if (!order.some((o) => o.id === id)) order.push({ id, enabled: true });
  return { widgets: order, theme: (saved && saved.theme) || "auto" };
}

function openSettings() {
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

function setupCssControls() {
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

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("open-settings").addEventListener("click", openSettings);
  document.getElementById("logout").addEventListener("click", async () => {
    await api("POST", "/api/logout").catch(() => {});
    location.reload();
  });
  setupCssControls();
  boot();
});
