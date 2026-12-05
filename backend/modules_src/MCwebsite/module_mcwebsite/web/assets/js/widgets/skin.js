// 皮肤组件：3D 预览（skinview3d，带进度条和显示设置：动作、旋转方向和速度、光照…），
// “副本库”弹窗（我的皮肤副本：上传 / 启用 / 改名 / 上传到服务器皮肤库）与
// “服务器皮肤库”弹窗（各服务器 SkinsRestorer 里保存的皮肤：查询 / 筛选 / 排序 / 存到副本库 / 删除或申请删除）。
"use strict";
import { api, el, me, openDialog } from "../core.js";

// ------------------------------------------------------------ skin viewer

const VIEWER_DEFAULTS = {
  background: "#2b3038", brightness: 100, lightAzimuth: 45, lightElevation: 35,
  lightIntensity: 100, outerLayer: true, model: "auto", rotate: true,
  rotateDirection: 1, rotateSpeed: 60, pose: "idle", animationSpeed: 100,
};
const POSES = [["stand", "站立（静止）"], ["idle", "站立（呼吸）"], ["walk", "行走"], ["run", "奔跑"], ["sneak", "潜行"],
  ["sit", "坐下"], ["lie", "躺下"], ["wave", "挥手"], ["fly", "鞘翅飞行"]];

// Sitting (as when riding) and lying (as in a bed) are not built into skinview3d.
function sitting(player) {
  player.position.y = -9;
  player.skin.rightLeg.rotation.set(-1.41, 0.31, 0);
  player.skin.leftLeg.rotation.set(-1.41, -0.31, 0);
  player.skin.rightArm.rotation.x = -0.63;
  player.skin.leftArm.rotation.x = -0.63;
}

// On its side across the view (the neck is the pivot; the body points right).
function lying(player, progress) {
  player.rotation.set(0, 0, Math.PI / 2);
  player.position.set(0, 0, 0);  // centred in the view (checked with screenshots)
  player.skin.head.rotation.x = 0.12 * Math.sin(progress * 0.8);
}

function makeAnimation(lib, pose) {
  switch (pose) {
    case "idle": return new lib.IdleAnimation();
    case "walk": return new lib.WalkingAnimation();
    case "run": return new lib.RunningAnimation();
    case "fly": return new lib.FlyingAnimation();
    case "wave": return new lib.WaveAnimation("right");
    case "sneak": {
      const crouch = new lib.CrouchAnimation();
      crouch.runOnce = true;      // crouch down, then hold it
      crouch.showProgress = true;
      return crouch;
    }
    case "sit": return new lib.FunctionAnimation((player) => sitting(player));
    case "lie": return new lib.FunctionAnimation((player, progress) => lying(player, progress));
    default: return null;
  }
}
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
  const state = { viewer: null, variant: "classic", prefs: viewerPrefs(), source: null, pose: null, lib: null };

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
    viewer.autoRotateSpeed = (p.rotateDirection === -1 ? -1 : 1) * p.rotateSpeed / 100;
    if (state.pose !== p.pose && state.lib) {
      state.pose = p.pose;
      viewer.animation = makeAnimation(state.lib, p.pose);
    }
    if (viewer.animation) viewer.animation.speed = p.animationSpeed / 100;
    const model = p.model === "auto" ? (state.variant === "slim" ? "slim" : "default") : (p.model === "slim" ? "slim" : "default");
    if (viewer.playerObject.skin.modelType !== model) viewer.playerObject.skin.modelType = model;
  }

  async function show(url, variant) {
    state.variant = variant;
    try {
      const lib = await loadViewerLibrary((f) => setProgress(f === null ? null : f * 0.8, "加载 3D 引擎…"));
      state.lib = lib;
      const data = await fetchWithProgress(url, (f) => setProgress(f === null ? null : 0.8 + f * 0.2, "读取皮肤…"));
      const bitmap = await createImageBitmap(new Blob([data], { type: "image/png" }));
      const source = el("canvas", { width: String(bitmap.width), height: String(bitmap.height) });
      source.getContext("2d").drawImage(bitmap, 0, 0);
      state.source = source;
      if (!state.viewer) {
        const box = stage.getBoundingClientRect();
        state.viewer = new lib.SkinViewer({ canvas, width: Math.max(160, box.width), height: Math.max(160, box.height || 300), zoom: 0.7 });
        // The light follows the settings, not the camera.
        state.viewer.camera.remove(state.viewer.cameraLight);
        state.viewer.scene.add(state.viewer.cameraLight);
        state.viewer.cameraLight.decay = 0;
        new ResizeObserver(() => {
          const rect = stage.getBoundingClientRect();
          if (rect.width > 0 && state.viewer) state.viewer.setSize(rect.width, Math.max(160, rect.height));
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
    const pose = el("select", {}, ...POSES.map(([value, text]) => el("option", { value, text })));
    pose.value = state.prefs.pose;
    pose.addEventListener("change", () => { state.prefs.pose = pose.value; apply(); });
    const direction = el("select", {}, el("option", { value: "1", text: "逆时针（俯视）" }), el("option", { value: "-1", text: "顺时针（俯视）" }));
    direction.value = String(state.prefs.rotateDirection);
    direction.addEventListener("change", () => { state.prefs.rotateDirection = Number(direction.value); apply(); });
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
      field("动作", pose),
      field("动作速度", range("animationSpeed", 10, 300, "%")),
      field("自动旋转", check("rotate")),
      field("旋转方向", direction),
      field("旋转速度", range("rotateSpeed", 10, 300, "%")),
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

// The face (with the hat layer) of a skin PNG, drawn 8×8.
function skinThumbnail(url) {
  const canvas = el("canvas", { width: "8", height: "8", class: "skin-thumb" });
  const image = new Image();
  image.onload = () => {
    const ctx = canvas.getContext("2d");
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(image, 8, 8, 8, 8, 0, 0, 8, 8);
    ctx.drawImage(image, 40, 8, 8, 8, 0, 0, 8, 8);
  };
  image.src = url;
  return canvas;
}

const copyUrl = (id) => `/api/skins/${id}.png`;
const textureUrl = (hash) => `/api/server-skins/texture/${hash}.png`;

function skinRow(url, title, badges, actions, current) {
  return el("li", { class: current ? "current" : "" }, skinThumbnail(url),
    el("span", { class: "skin-meta" }, el("span", { class: "skin-name", text: title }), el("span", { class: "skin-tags" }, ...badges)),
    el("span", { class: "skin-actions" }, ...actions));
}

const variantBadge = (variant) => el("span", { class: "badge", text: variant === "slim" ? "纤细" : "经典" });

// ------------------------------------------------------------ my copies

function openCopies(ctx) {
  const { body } = openDialog("皮肤副本库", { wide: true, onClose: () => ctx.refresh() });
  const message = el("p", { class: "muted", role: "status" });
  const list = el("ul", { class: "skin-list" });
  let copies = ctx.copies;

  async function action(work, done) {
    for (const button of body.querySelectorAll("button")) button.disabled = true;
    message.textContent = "";
    try {
      await work();
      if (done) message.textContent = done;
      copies = (await api("GET", "/api/skins")).copies;
      ctx.copies = copies;
    } catch (error) {
      message.textContent = error.message;
    } finally {
      for (const button of body.querySelectorAll("button")) button.disabled = false;
      draw();
    }
  }

  function toServer(copy) {
    const { body: form, close } = openDialog(`上传“${copy.label}”到服务器皮肤库`);
    const server = el("select", {}, ...ctx.data.skinServers.map((s) => el("option", { value: s.id, text: s.name })));
    const name = el("input", { maxlength: "24", placeholder: "皮肤名称：2–24 个英文字母、数字、_ 或 -",
      value: copy.label.toLowerCase().replace(/[^a-z0-9_-]/g, "").slice(0, 24) });
    const note = el("p", { class: "muted small", text: "上传前会检查名称和皮肤内容是否与服务器上已有的重复。SkinsRestorer 会把名称转成小写，玩家在游戏里用 /skin <名称> 使用。上传后只能申请删除。" });
    const error = el("p", { class: "error", role: "alert" });
    form.append(el("div", { class: "stack" }, el("label", { class: "row" }, "服务器", server), name, note, error,
      el("div", { class: "row end gap" }, el("button", { type: "button", class: "ghost", text: "取消", onclick: close }),
        el("button", { type: "button", text: "上传", onclick: async (event) => {
          if (!/^[a-z0-9_-]{2,24}$/.test(name.value.trim().toLowerCase())) { error.textContent = "名称只能用 2–24 个英文字母、数字、_ 或 -"; return; }
          event.target.disabled = true;
          error.textContent = "正在通过 SkinsRestorer 生成签名皮肤（可能需要十几秒）…";
          try {
            const result = await api("POST", "/api/server-skins", { copy: copy.id, server: server.value, name: name.value.trim() });
            close();
            message.textContent = `已上传为 ${result.name}，可以在“服务器皮肤库”里看到。`;
          } catch (problem) { error.textContent = problem.message; event.target.disabled = false; }
        } }))));
  }

  function draw() {
    list.replaceChildren(...copies.map((copy) => skinRow(copyUrl(copy.id), copy.label,
      [variantBadge(copy.variant), copy.active ? el("span", { class: "badge owner", text: "使用中" }) : null,
        ctx.previewing === `copy:${copy.id}` && !copy.active ? el("span", { class: "badge op", text: "预览中" }) : null],
      [
        el("button", { type: "button", class: "ghost small", text: "预览", onclick: () => { ctx.preview(copyUrl(copy.id), copy.variant, `copy:${copy.id}`); draw(); } }),
        copy.active ? null : el("button", { type: "button", class: "small", text: "启用", onclick: () => action(async () => {
          message.textContent = "正在通过 SkinsRestorer 生成并应用皮肤（可能需要十几秒）…";
          const result = await api("POST", `/api/skins/${copy.id}/activate`);
          ctx.preview(copyUrl(copy.id), copy.variant, `copy:${copy.id}`);
          message.textContent = result.appliedNow ? "已启用，游戏内已刷新。" : "已启用，下次进入游戏时生效。";
        }) }),
        el("button", { type: "button", class: "ghost small", text: "改名", onclick: () => {
          const label = prompt("新的名称", copy.label);
          if (label !== null) action(() => api("PATCH", `/api/skins/${copy.id}`, { label }));
        } }),
        el("button", { type: "button", class: "ghost small", text: copy.variant === "slim" ? "改为经典" : "改为纤细",
          title: "切换手臂模型（启用后在游戏中生效）",
          onclick: () => action(() => api("PATCH", `/api/skins/${copy.id}`, { variant: copy.variant === "slim" ? "classic" : "slim" })) }),
        ctx.data.serverLibrary && ctx.data.skinServers.length
          ? el("button", { type: "button", class: "ghost small", text: "上传到服务器", onclick: () => toServer(copy) }) : null,
        copy.active ? null : el("button", { type: "button", class: "ghost small danger", text: "删除",
          onclick: () => { if (confirm(`删除皮肤副本“${copy.label}”？`)) action(() => api("DELETE", `/api/skins/${copy.id}`)); } }),
      ], ctx.previewing === `copy:${copy.id}`)));
    if (!copies.length) list.append(el("li", { class: "muted", text: "还没有皮肤副本。" }));
    upload.hidden = copies.length >= ctx.data.max;
    full.hidden = copies.length < ctx.data.max;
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
    el("button", { type: "button", text: "上传为新副本", onclick: () => {
      const chosen = file.files[0];
      if (!chosen) { message.textContent = "请先选择一个 64×64 的 PNG 皮肤文件"; return; }
      const query = `?label=${encodeURIComponent(label.value)}&variant=${variant.value}`;
      action(async () => {
        await api("POST", "/api/skins" + query, chosen, "image/png");
        file.value = ""; label.value = "";
      }, "已上传。点“启用”即可在游戏里使用。");
    } }));
  const full = el("p", { class: "muted", text: `最多保存 ${ctx.data.max} 个副本，删除一些后才能上传新的。` });
  body.append(message, list, upload, full);
  draw();
}

// ------------------------------------------------------------ server library

function openServerLibrary(ctx) {
  const { body } = openDialog("服务器皮肤库", { wide: true, onClose: () => ctx.refresh() });
  const servers = ctx.data.skinServers;
  const checks = servers.map((s) => {
    const box = el("input", { type: "checkbox", value: s.id });
    box.checked = servers.length === 1 || s.id === servers[0].id;
    return el("label", { class: "inline" }, box, s.name);
  });
  const message = el("p", { class: "muted", role: "status", text: "选择服务器后点“查询”。查询会读取所选服务器 SkinsRestorer 里保存的全部自定义皮肤。" });
  const list = el("ul", { class: "skin-list" });
  const filter = el("select", {}, el("option", { value: "", text: "全部服务器" }), ...servers.map((s) => el("option", { value: s.id, text: s.name })));
  const sort = el("select", {}, el("option", { value: "asc", text: "名称 A→Z" }), el("option", { value: "desc", text: "名称 Z→A" }));
  const search = el("input", { type: "search", placeholder: "按名称搜索" });
  let result = null;

  async function query() {
    const wanted = checks.map((label) => label.firstChild).filter((box) => box.checked).map((box) => box.value);
    if (!wanted.length) { message.textContent = "请至少选择一台服务器"; return; }
    message.textContent = "查询中…";
    try {
      result = await api("GET", "/api/server-skins?servers=" + encodeURIComponent(wanted.join(",")));
      message.textContent = `共 ${result.skins.length} 个皮肤` + (result.pending ? `，${result.pending} 个删除申请待处理` : "")
        + (result.errors.length ? `；${result.errors.join("；")}` : "");
      draw();
    } catch (error) { message.textContent = error.message; }
  }

  async function act(work, done) {
    try {
      await work();
      if (done) message.textContent = done;
      await query();
    } catch (error) { message.textContent = error.message; }
  }

  function draw() {
    if (!result) return;
    let skins = result.skins.filter((s) => !filter.value || s.server === filter.value);
    const needle = search.value.trim().toLowerCase();
    if (needle) skins = skins.filter((s) => s.name.includes(needle));
    skins.sort((a, b) => (sort.value === "desc" ? -1 : 1) * a.name.localeCompare(b.name) || a.serverName.localeCompare(b.serverName));
    list.replaceChildren(...skins.map((skin) => {
      const key = `server:${skin.server}:${skin.name}`;
      const badges = [variantBadge(skin.variant), servers.length > 1 ? el("span", { class: "badge", text: skin.serverName }) : null,
        skin.mine ? el("span", { class: "badge op", text: "我上传的" }) : null,
        skin.uploader && !skin.mine && result.manager ? el("span", { class: "badge", text: `上传者 ${skin.uploader}` }) : null,
        skin.deleteRequested ? el("span", { class: "badge warn", title: skin.deleteReason || "", text: "已申请删除" }) : null];
      const actions = [
        skin.texture ? el("button", { type: "button", class: "ghost small", text: "预览", onclick: () => { ctx.preview(textureUrl(skin.texture), skin.variant, key); draw(); } }) : null,
        el("button", { type: "button", class: "small", text: "存到副本库", onclick: () => act(
          () => api("POST", "/api/server-skins/save", { server: skin.server, name: skin.name }), `已把 ${skin.name} 存到你的副本库，可以在副本库里改名。`) }),
        skin.canDelete ? el("button", { type: "button", class: "ghost small danger", text: skin.deleteRequested ? "批准删除" : "删除", onclick: () => {
          if (confirm(`从 ${skin.serverName} 的 SkinsRestorer 删除皮肤 ${skin.name}？正在用它的玩家会恢复默认皮肤。`)) {
            act(() => api("POST", "/api/server-skins/delete", { server: skin.server, name: skin.name }), `已删除 ${skin.name}。`);
          }
        } }) : null,
        skin.canDelete && skin.deleteRequested ? el("button", { type: "button", class: "ghost small", text: "驳回申请", onclick: () => act(
          () => api("POST", "/api/server-skins/reject", { server: skin.server, name: skin.name }), "已驳回删除申请。") }) : null,
        skin.canRequest && !skin.deleteRequested ? el("button", { type: "button", class: "ghost small danger", text: "申请删除", onclick: () => {
          const reason = prompt(`申请删除 ${skin.name}，由 OP / owner 处理。原因（可选）：`, "");
          if (reason !== null) act(() => api("POST", "/api/server-skins/delete", { server: skin.server, name: skin.name, reason }), "已提交删除申请。");
        } }) : null,
      ];
      return skinRow(skin.texture ? textureUrl(skin.texture) : "", skin.name, badges, actions, ctx.previewing === key);
    }));
    if (!skins.length) list.append(el("li", { class: "muted", text: "没有符合条件的皮肤。" }));
  }

  for (const control of [filter, sort]) control.addEventListener("change", draw);
  search.addEventListener("input", draw);
  body.append(
    el("div", { class: "row gap" }, ...checks, el("button", { type: "button", text: "查询", onclick: query })),
    el("div", { class: "row gap" }, servers.length > 1 ? filter : null, sort, search),
    message, list);
}

// ------------------------------------------------------------ widget

export function renderSkinWidget(data) {
  const viewer = createSkinStage();
  const message = el("p", { class: "muted small", role: "status" });
  const ctx = {
    data, copies: data.copies, previewing: "",
    preview(url, variant, key) { ctx.previewing = key; viewer.show(url, variant); },
    async refresh() {
      try { ctx.copies = (await api("GET", "/api/skins")).copies; } catch { /* keep the old list */ }
      const active = ctx.copies.find((c) => c.active);
      label.textContent = active ? `使用中：${active.label}` : "";
    },
  };
  const label = el("span", { class: "muted small" });
  const buttons = el("div", { class: "row gap" },
    el("button", { type: "button", text: "副本库", onclick: () => openCopies(ctx) }),
    data.serverLibrary && data.skinServers.length
      ? el("button", { type: "button", class: "ghost", text: "服务器皮肤库", onclick: () => openServerLibrary(ctx) }) : null,
    label);
  if (data.notice) message.textContent = data.notice;
  else if (data.skinName) message.textContent = `SkinsRestorer 当前皮肤：${data.skinName}`;
  const active = data.copies.find((c) => c.active) || data.copies[0];
  if (active) ctx.preview(copyUrl(active.id), active.variant, `copy:${active.id}`);
  ctx.refresh();
  return el("div", { class: "skin-widget" }, viewer.stage, buttons, message);
}
