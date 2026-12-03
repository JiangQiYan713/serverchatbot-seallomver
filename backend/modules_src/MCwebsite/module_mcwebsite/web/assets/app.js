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
    options.headers["Content-Type"] = raw ? (typeof raw === "string" ? raw : "text/css") : "application/json";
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
    const box = el("div", {}, kv(pairs));
    if (data.placeholdersCachedAt) {
      box.append(el("p", { class: "muted small", text: `你不在线：部分变量显示的是你 ${time(data.placeholdersCachedAt)} 在线时的值。` }));
    } else if (data.placeholderSource === "openinv") {
      box.append(el("p", { class: "muted small", text: "你不在线：变量由 OpenInv 读取存档后解析。" }));
    }
    return box;
  },

  skin(data) {
    return renderSkinWidget(data);
  },

  inventory(data) {
    const box = el("div");
    loadInventory(box, data.name, data.openInv);
    return box;
  },

  inventories(data) {
    const box = el("div");
    const result = el("div");
    const input = el("input", { placeholder: "玩家名", maxlength: "32", list: "inv-online" });
    const datalist = el("datalist", { id: "inv-online" }, ...(data.online || []).map((n) => el("option", { value: n })));
    const go = () => { if (input.value.trim()) loadInventory(result, input.value.trim(), data.openInv); };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
    box.append(
      el("div", { class: "row" }, input, datalist, el("button", { type: "button", class: "nowrap", text: "查看", onclick: go })),
      data.online && data.online.length
        ? el("div", { class: "chips" }, ...data.online.map((name) => el("button", { type: "button", class: "chip", text: name, onclick: () => { input.value = name; go(); } })))
        : el("p", { class: "muted", text: "当前没有玩家在线；可以直接输入玩家名。" }),
      ...(data.openInv ? [] : [el("p", { class: "muted", text: "服务器没有安装 OpenInv，只能查看在线玩家的背包。" })]),
      result);
    return box;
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

// ------------------------------------------------------------ skin viewer

const VIEWER_DEFAULTS = {
  background: "#2b3038", brightness: 100, lightAzimuth: 45, lightElevation: 35,
  lightIntensity: 100, outerLayer: true, model: "auto", rotate: true,
};
let viewerLibrary = null;

// Downloads with a progress callback (0..1); falls back to indeterminate.
async function fetchWithProgress(url, onProgress) {
  const response = await fetch(url, { credentials: "same-origin" });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || `下载失败（${response.status}）`);
  }
  const total = Number(response.headers.get("Content-Length")) || 0;
  if (!response.body || !total) {
    onProgress(null);
    return new Uint8Array(await response.arrayBuffer());
  }
  const reader = response.body.getReader();
  const chunks = [];
  let received = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    received += value.length;
    onProgress(Math.min(1, received / total));
  }
  const data = new Uint8Array(received);
  let offset = 0;
  for (const chunk of chunks) { data.set(chunk, offset); offset += chunk.length; }
  return data;
}

// The 3D engine (~470 KB) is loaded once, on first use; fetching it first
// shows real progress, the <script> then comes from the browser cache.
function loadViewerLibrary(onProgress) {
  if (window.skinview3d) return Promise.resolve(window.skinview3d);
  if (!viewerLibrary) {
    viewerLibrary = (async () => {
      const src = "/assets/vendor/skinview3d.bundle.js";
      await fetchWithProgress(src, onProgress).catch(() => onProgress(null));
      await new Promise((resolve, reject) => {
        const script = el("script", { src });
        script.onload = resolve;
        script.onerror = () => reject(new Error("3D 引擎加载失败"));
        document.head.append(script);
      });
      return window.skinview3d;
    })();
    viewerLibrary.catch(() => { viewerLibrary = null; });
  }
  return viewerLibrary;
}

function shadeColour(hex, percent) {
  const value = parseInt(hex.slice(1), 16);
  const channel = (shift) => Math.max(0, Math.min(255, Math.round(((value >> shift) & 255) * percent / 100)));
  return (channel(16) << 16) | (channel(8) << 8) | channel(0);
}

// A legacy 64×32 skin or transparent arm pixels → probably slim.
function guessSlim(canvas) {
  if (canvas.height !== 64) return false;
  const pixel = canvas.getContext("2d").getImageData(54, 20, 1, 1).data;
  return pixel[3] === 0;
}

function viewerPrefs() {
  return { ...VIEWER_DEFAULTS, ...((me.settings && me.settings.viewer) || {}) };
}

function createSkinStage() {
  const canvas = el("canvas", { class: "skin3d-canvas" });
  const bar = el("div", { class: "progress-bar" });
  const label = el("span", { class: "progress-label", text: "准备中…" });
  const progress = el("div", { class: "progress" }, el("div", { class: "progress-track" }, bar), label);
  const gear = el("button", { type: "button", class: "gear", title: "显示设置", "aria-label": "显示设置", text: "⚙" });
  const panel = el("div", { class: "viewer-panel", hidden: "" });
  const stage = el("div", { class: "skin3d" }, canvas, progress, gear, panel);
  const state = { viewer: null, variant: "classic", prefs: viewerPrefs(), source: null };

  function setProgress(fraction, text) {
    progress.hidden = false;
    label.textContent = text;
    bar.classList.toggle("indeterminate", fraction === null);
    bar.style.width = fraction === null ? "" : `${Math.round(fraction * 100)}%`;
  }

  function apply() {
    const viewer = state.viewer;
    if (!viewer) return;
    const p = state.prefs;
    const colour = shadeColour(p.background, p.brightness);
    viewer.background = colour;
    stage.style.background = "#" + colour.toString(16).padStart(6, "0");
    const light = viewer.cameraLight;
    const azimuth = p.lightAzimuth * Math.PI / 180;
    const elevation = p.lightElevation * Math.PI / 180;
    light.position.set(
      60 * Math.cos(elevation) * Math.sin(azimuth),
      60 * Math.sin(elevation),
      60 * Math.cos(elevation) * Math.cos(azimuth));
    light.intensity = 2.2 * p.lightIntensity / 100;
    viewer.globalLight.intensity = 1.6;
    viewer.playerObject.skin.setOuterLayerVisible(p.outerLayer);
    viewer.autoRotate = p.rotate;
    const model = p.model === "auto" ? (state.variant === "slim" ? "slim" : "default") : (p.model === "slim" ? "slim" : "default");
    if (viewer.playerObject.skin.modelType !== model) viewer.playerObject.skin.modelType = model;
  }

  async function show(url, variant) {
    state.variant = variant;
    try {
      const lib = await loadViewerLibrary((f) => setProgress(f === null ? null : f * 0.8, "加载 3D 引擎…"));
      const data = await fetchWithProgress(url, (f) => setProgress(f === null ? null : 0.8 + f * 0.2, "读取皮肤…"));
      const bitmap = await createImageBitmap(new Blob([data], { type: "image/png" }));
      const source = el("canvas", { width: String(bitmap.width), height: String(bitmap.height) });
      source.getContext("2d").drawImage(bitmap, 0, 0);
      state.source = source;
      if (!state.viewer) {
        const box = stage.getBoundingClientRect();
        state.viewer = new lib.SkinViewer({ canvas, width: Math.max(200, box.width), height: 300, zoom: 0.85 });
        // The light follows the settings, not the camera.
        state.viewer.camera.remove(state.viewer.cameraLight);
        state.viewer.scene.add(state.viewer.cameraLight);
        state.viewer.cameraLight.decay = 0;
        state.viewer.autoRotateSpeed = 0.6;
        new ResizeObserver(() => {
          const width = stage.getBoundingClientRect().width;
          if (width > 0 && state.viewer) state.viewer.width = width;
        }).observe(stage);
      }
      state.viewer.loadSkin(source, { model: variant === "slim" ? "slim" : "default" });
      apply();
      setProgress(1, "完成");
      progress.hidden = true;
    } catch (error) {
      setProgress(0, error.message);
      bar.classList.remove("indeterminate");
    }
  }

  function field(text, input) {
    return el("label", { class: "viewer-field" }, el("span", { text }), input);
  }

  function range(key, min, max, unit) {
    const value = el("output", { text: state.prefs[key] + unit });
    const input = el("input", { type: "range", min: String(min), max: String(max) });
    input.value = String(state.prefs[key]);
    input.addEventListener("input", () => { state.prefs[key] = Number(input.value); value.textContent = input.value + unit; apply(); });
    return el("span", { class: "range" }, input, value);
  }

  function check(key) {
    const input = el("input", { type: "checkbox" });
    input.checked = state.prefs[key];
    input.addEventListener("change", () => { state.prefs[key] = input.checked; apply(); });
    return input;
  }

  function drawPanel() {
    const colour = el("input", { type: "color" });
    colour.value = state.prefs.background;
    colour.addEventListener("input", () => { state.prefs.background = colour.value; apply(); });
    const model = el("select", {},
      el("option", { value: "auto", text: "跟随皮肤副本" }),
      el("option", { value: "classic", text: "经典（Steve，4 像素手臂）" }),
      el("option", { value: "slim", text: "纤细（Alex，3 像素手臂）" }));
    model.value = state.prefs.model;
    model.addEventListener("change", () => { state.prefs.model = model.value; apply(); });
    const status = el("span", { class: "muted" });
    panel.replaceChildren(
      el("h3", { text: "显示设置" }),
      field("背景颜色", colour),
      field("背景亮度", range("brightness", 0, 200, "%")),
      field("光照方向", range("lightAzimuth", 0, 359, "°")),
      field("光照角度", range("lightElevation", -90, 90, "°")),
      field("光照强度", range("lightIntensity", 0, 300, "%")),
      field("外轮廓", check("outerLayer")),
      field("手臂模型", model),
      field("自动旋转", check("rotate")),
      el("div", { class: "row gap" },
        el("button", {
          type: "button", text: "保存",
          onclick: async () => {
            const settings = { ...me.settings, viewer: state.prefs };
            try {
              if (me.canSync) {
                me.settings = (await api("PUT", "/api/settings", settings)).settings;
              } else {
                me.settings = settings;
              }
              status.textContent = "已保存";
            } catch (error) {
              status.textContent = error.message;
            }
          },
        }),
        el("button", { type: "button", class: "ghost", text: "恢复默认", onclick: () => { state.prefs = { ...VIEWER_DEFAULTS }; apply(); drawPanel(); } }),
        status));
  }

  gear.addEventListener("click", () => {
    if (panel.hidden) drawPanel();
    panel.hidden = !panel.hidden;
  });
  return { stage, show, state };
}

function skinThumbnail(id) {
  const canvas = el("canvas", { width: "8", height: "8", class: "skin-thumb" });
  const image = new Image();
  image.onload = () => {
    const ctx = canvas.getContext("2d");
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(image, 8, 8, 8, 8, 0, 0, 8, 8);
    ctx.drawImage(image, 40, 8, 8, 8, 0, 0, 8, 8);
  };
  image.src = `/api/skins/${id}.png`;
  return canvas;
}

function renderSkinWidget(data) {
  const viewer = createSkinStage();
  const list = el("ul", { class: "skin-list" });
  const message = el("p", { class: "muted", role: "status" });
  const box = el("div", { class: "skin-widget" }, viewer.stage, message, list);
  let copies = data.copies;
  let previewing = null;

  function busy(flag) {
    for (const button of box.querySelectorAll("button:not(.gear)")) button.disabled = flag;
  }

  async function refresh() {
    const result = await api("GET", "/api/skins");
    copies = result.copies;
    draw();
  }

  function preview(copy) {
    previewing = copy.id;
    viewer.show(`/api/skins/${copy.id}.png`, copy.variant);
    draw();
  }

  async function action(work, done) {
    busy(true);
    message.textContent = "";
    try {
      await work();
      if (done) message.textContent = done;
      await refresh();
    } catch (error) {
      message.textContent = error.message;
    } finally {
      busy(false);
    }
  }

  function draw() {
    list.replaceChildren(...copies.map((copy) => {
      const name = el("span", { class: "skin-name", text: copy.label });
      const tags = el("span", { class: "skin-tags" },
        el("span", { class: "badge", text: copy.variant === "slim" ? "纤细" : "经典" }),
        copy.active ? el("span", { class: "badge owner", text: "使用中" }) : null,
        previewing === copy.id && !copy.active ? el("span", { class: "badge op", text: "预览中" }) : null);
      const buttons = el("span", { class: "skin-actions" },
        el("button", { type: "button", class: "ghost", text: "预览", onclick: () => preview(copy) }),
        copy.active ? null : el("button", {
          type: "button", text: "启用",
          onclick: () => action(async () => {
            message.textContent = "正在通过 SkinsRestorer 生成并应用皮肤（可能需要十几秒）…";
            const result = await api("POST", `/api/skins/${copy.id}/activate`);
            preview(copy);
            message.textContent = result.appliedNow ? "已启用，游戏内已刷新。" : "已启用，下次进入游戏时生效。";
          }),
        }),
        el("button", {
          type: "button", class: "ghost", text: "改名",
          onclick: () => {
            const label = prompt("新的名称", copy.label);
            if (label !== null) action(() => api("PATCH", `/api/skins/${copy.id}`, { label }));
          },
        }),
        el("button", {
          type: "button", class: "ghost", text: copy.variant === "slim" ? "改为经典" : "改为纤细",
          title: "切换手臂模型（启用后在游戏中生效）",
          onclick: () => action(() => api("PATCH", `/api/skins/${copy.id}`, { variant: copy.variant === "slim" ? "classic" : "slim" })),
        }),
        copy.active ? null : el("button", {
          type: "button", class: "ghost danger", text: "删除",
          onclick: () => { if (confirm(`删除皮肤副本“${copy.label}”？`)) action(() => api("DELETE", `/api/skins/${copy.id}`)); },
        }));
      return el("li", { class: previewing === copy.id ? "current" : "" },
        skinThumbnail(copy.id), el("span", { class: "skin-meta" }, name, tags), buttons);
    }));
    if (!copies.length) list.append(el("li", { class: "muted", text: "还没有皮肤副本。" }));
    upload.hidden = copies.length >= data.max;
    full.hidden = copies.length < data.max;
  }

  const file = el("input", { type: "file", accept: "image/png" });
  const label = el("input", { placeholder: "副本名称（可选）", maxlength: "32" });
  const variant = el("select", {}, el("option", { value: "classic", text: "经典手臂" }), el("option", { value: "slim", text: "纤细手臂" }));
  file.addEventListener("change", async () => {
    const chosen = file.files[0];
    if (!chosen) return;
    if (!label.value) label.value = chosen.name.replace(/\.png$/i, "").slice(0, 32);
    try {
      const bitmap = await createImageBitmap(chosen);
      const canvas = el("canvas", { width: String(bitmap.width), height: String(bitmap.height) });
      canvas.getContext("2d").drawImage(bitmap, 0, 0);
      variant.value = guessSlim(canvas) ? "slim" : "classic";
    } catch {
      // the server reports what is wrong with the file
    }
  });
  const upload = el("div", { class: "skin-upload" },
    el("label", { class: "file", text: "选择 PNG 皮肤" }, file), label, variant,
    el("button", {
      type: "button", text: "上传为新副本",
      onclick: () => {
        const chosen = file.files[0];
        if (!chosen) { message.textContent = "请先选择一个 64×64 的 PNG 皮肤文件"; return; }
        const query = `?label=${encodeURIComponent(label.value)}&variant=${variant.value}`;
        action(async () => {
          await api("POST", "/api/skins" + query, chosen, "image/png");
          file.value = ""; label.value = "";
        }, "已上传。点“启用”即可在游戏里使用。");
      },
    }));
  const full = el("p", { class: "muted", text: `最多保存 ${data.max} 个副本，删除一些后才能上传新的。` });
  box.append(upload, full);
  if (data.notice) message.textContent = data.notice;

  const active = copies.find((c) => c.active) || copies[0];
  if (active) preview(active); else draw();
  return box;
}

// -------------------------------------------------------------- inventory

const ARMOR_SLOTS = [[39, "头盔"], [38, "胸甲"], [37, "护腿"], [36, "靴子"]];
let tooltip = null;

function iconUrl(item) {
  const query = new URLSearchParams({ id: item.id });
  if (item.customModelData !== undefined) query.set("cmd", item.customModelData);
  if (item.itemModel) query.set("model", item.itemModel);
  if (item.color !== undefined) query.set("color", item.color);
  return "/api/icon?" + query;
}

function showTooltip(item, anchor) {
  if (!tooltip) {
    tooltip = el("div", { class: "item-tooltip", role: "tooltip" });
    document.body.append(tooltip);
  }
  const lines = [el("strong", { class: item.glint ? "enchanted" : "", text: item.label })];
  for (const name of item.enchantmentNames || []) lines.push(el("span", { class: "ench", text: name }));
  for (const line of item.lore || []) lines.push(el("span", { class: "lore", text: line }));
  if (item.maxDamage) lines.push(el("span", { class: "muted", text: `耐久 ${item.maxDamage - (item.damage || 0)} / ${item.maxDamage}` }));
  lines.push(el("span", { class: "muted id", text: item.id + (item.customModelData !== undefined ? ` · CMD ${item.customModelData}` : "") }));
  tooltip.replaceChildren(...lines);
  tooltip.hidden = false;
  const box = anchor.getBoundingClientRect();
  const left = Math.min(window.innerWidth - tooltip.offsetWidth - 8, box.right + 6);
  const top = Math.min(window.innerHeight - tooltip.offsetHeight - 8, box.top);
  tooltip.style.left = `${Math.max(8, left)}px`;
  tooltip.style.top = `${Math.max(8, top)}px`;
}

function hideTooltip() {
  if (tooltip) tooltip.hidden = true;
}

let iconsReady = true;

function slot(item, extraClass, placeholder) {
  const cell = el("div", { class: "slot " + (extraClass || "") });
  if (!item) {
    if (placeholder) cell.append(el("span", { class: "slot-hint", text: placeholder }));
    return cell;
  }
  const fallback = el("span", { class: "slot-text", text: item.label.slice(0, 2) });
  if (iconsReady) {
    const icon = el("img", { src: iconUrl(item), alt: item.label, loading: "lazy", draggable: "false" });
    icon.onerror = () => icon.replaceWith(fallback);
    cell.append(icon);
  } else {
    cell.append(fallback);  // textures are still downloading
  }
  if (item.glint) cell.classList.add("glint");
  if (item.count > 1) cell.append(el("span", { class: "count", text: String(item.count) }));
  if (item.maxDamage && item.damage) {
    const left = 1 - item.damage / item.maxDamage;
    const bar = el("span", { class: "durability" }, el("span", {}));
    bar.firstChild.style.width = `${Math.round(left * 100)}%`;
    bar.firstChild.style.background = `hsl(${Math.round(left * 120)} 80% 45%)`;
    cell.append(bar);
  }
  cell.tabIndex = 0;
  cell.addEventListener("mouseenter", () => showTooltip(item, cell));
  cell.addEventListener("focus", () => showTooltip(item, cell));
  cell.addEventListener("mouseleave", hideTooltip);
  cell.addEventListener("blur", hideTooltip);
  return cell;
}

function slotGrid(bySlot, from, to, selected) {
  const grid = el("div", { class: "slots" });
  for (let i = from; i < to; i++) grid.append(slot(bySlot.get(i), i === selected ? "selected" : ""));
  return grid;
}

function renderInventory(data) {
  const inventory = new Map(data.inventory.map((item) => [item.slot, item]));
  const ender = new Map(data.enderChest.map((item) => [item.slot, item]));
  const armor = el("div", { class: "armor" },
    ...ARMOR_SLOTS.map(([index, hint]) => slot(inventory.get(index), "", hint)),
    slot(inventory.get(40), "offhand", "副手"));
  const main = el("div", { class: "main-inv" },
    slotGrid(inventory, 9, 36), el("div", { class: "hotbar-gap" }), slotGrid(inventory, 0, 9, data.selectedSlot));
  const invPanel = el("div", { class: "inv-panel" }, armor, main);
  const enderPanel = el("div", { class: "inv-panel", hidden: "" }, el("div", { class: "main-inv" }, slotGrid(ender, 0, 27)));
  const tabs = el("div", { class: "tabs" });
  const tab = (text, panel) => el("button", {
    type: "button", class: "tab", text,
    onclick: (event) => {
      for (const b of tabs.children) b.classList.remove("active");
      event.target.classList.add("active");
      invPanel.hidden = panel !== invPanel;
      enderPanel.hidden = panel !== enderPanel;
    },
  });
  tabs.append(tab("背包", invPanel), tab("末影箱", enderPanel));
  tabs.firstChild.classList.add("active");
  const source = data.online ? "在线" : "离线（经 OpenInv 读取存档）";
  return el("div", { class: "inventory" },
    el("p", { class: "muted", text: `${data.name} · ${source}` }), tabs, invPanel, enderPanel);
}

async function loadInventory(box, name, openInv, attempt = 0) {
  box.replaceChildren(el("p", { class: "muted", text: "读取背包…" }));
  try {
    const data = await api("GET", "/api/inventory?player=" + encodeURIComponent(name));
    if (!data.available) {
      box.replaceChildren(el("p", { class: "muted", text: data.reason || "无法读取背包" }));
      return;
    }
    const assets = data.assets || {};
    iconsReady = assets.status === "就绪";
    const view = renderInventory(data);
    box.replaceChildren(view);
    if (assets.status !== "就绪") {
      const text = assets.status === "失败"
        ? `物品材质准备失败：${assets.error}（暂时只显示物品名称）`
        : `${assets.status === "未开始" ? "正在准备物品材质" : assets.status}…（首次需要下载原版材质，完成后自动刷新）`;
      view.prepend(el("p", { class: "notice muted", text }));
      if (assets.status !== "失败" && attempt < 40) {
        setTimeout(() => { if (box.isConnected) loadInventory(box, name, openInv, attempt + 1); }, 6000);
      }
    }
  } catch (error) {
    box.replaceChildren(el("p", { class: "error", text: error.message }));
  }
}

// ---------------------------------------------------------------- settings

function normaliseLocal(saved) {
  const ids = me.widgets.map((w) => w.id);
  const order = [];
  for (const item of (saved && saved.widgets) || []) {
    if (ids.includes(item.id) && !order.some((o) => o.id === item.id)) order.push({ id: item.id, enabled: item.enabled !== false });
  }
  for (const id of ids) if (!order.some((o) => o.id === id)) order.push({ id, enabled: true });
  return { widgets: order, theme: (saved && saved.theme) || "auto", viewer: (saved && saved.viewer) || {} };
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
