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

function skinRow(url, title, badges, actions, current) {
  return el("li", { class: current ? "current" : "" }, skinThumbnail(url),
    el("span", { class: "skin-meta" }, el("span", { class: "skin-name", text: title }), el("span", { class: "skin-tags" }, ...badges)),
    el("span", { class: "skin-actions" }, ...actions));
}

// The front of a skin (head, body, arms, legs, with the outer layer), drawn 16×32.
function skinFront(url, variant) {
  const canvas = el("canvas", { width: "16", height: "32", class: "skin-front" });
  const image = new Image();
  image.onload = () => {
    const g = canvas.getContext("2d");
    g.imageSmoothingEnabled = false;
    const legacy = image.height < 64;
    const arm = variant === "slim" ? 3 : 4;
    const part = (sx, sy, w, h, dx, dy, mirror) => {
      if (!mirror) { g.drawImage(image, sx, sy, w, h, dx, dy, w, h); return; }
      g.save(); g.translate(dx + w, dy); g.scale(-1, 1); g.drawImage(image, sx, sy, w, h, 0, 0, w, h); g.restore();
    };
    const left = 4 - arm;  // slim arms sit next to the body
    // base layer: head, body, right arm / leg (viewer's left), left arm / leg
    part(8, 8, 8, 8, 4, 0);
    part(20, 20, 8, 12, 4, 8);
    part(44, 20, arm, 12, left, 8);
    part(legacy ? 44 : 36, legacy ? 20 : 52, arm, 12, 12, 8, legacy);
    part(4, 20, 4, 12, 4, 20);
    part(legacy ? 4 : 20, legacy ? 20 : 52, 4, 12, 8, 20, legacy);
    // outer layer
    part(40, 8, 8, 8, 4, 0);
    if (!legacy) {
      part(20, 36, 8, 12, 4, 8);
      part(44, 36, arm, 12, left, 8);
      part(52, 52, arm, 12, 12, 8);
      part(4, 36, 4, 12, 4, 20);
      part(4, 52, 4, 12, 8, 20);
    }
  };
  image.src = url;
  return canvas;
}

// A tile of the skin library: the front of the skin, its name, tags and buttons.
function skinTile(url, variant, title, badges, actions, current) {
  return el("li", { class: current ? "current" : "" }, skinFront(url, variant),
    el("span", { class: "skin-meta" }, el("span", { class: "skin-name", text: title, title }), el("span", { class: "skin-tags" }, ...badges)),
    el("span", { class: "skin-actions" }, ...actions));
}

const variantBadge = (variant) => el("span", { class: "badge", text: variant === "slim" ? "纤细" : "经典" });

// ------------------------------------------------------------ my copies

function openCopies(ctx) {
  const { body, tools, foot } = openDialog("皮肤副本库", { wide: true, onClose: () => ctx.refresh() });
  const message = el("p", { class: "muted", role: "status" });
  const list = el("ul", { class: "skin-list" });
  let copies = ctx.copies;

  async function action(work, done) {
    const buttons = [...body.querySelectorAll("button"), ...foot.querySelectorAll("button")];
    for (const button of buttons) button.disabled = true;
    message.textContent = "";
    try {
      await work();
      if (done) message.textContent = done;
      copies = (await api("GET", "/api/skins")).copies;
      ctx.copies = copies;
    } catch (error) {
      message.textContent = error.message;
    } finally {
      for (const button of buttons) button.disabled = false;
      draw();
    }
  }

  function toLibrary(copy) {
    const { body: form, foot: formFoot, close } = openDialog(`上传“${copy.label}”到皮肤库`);
    const name = el("input", { maxlength: "32", placeholder: "在皮肤库里的名称（2–32 个字符，不能重复）", value: copy.label });
    const error = el("p", { class: "error", role: "alert" });
    form.append(el("div", { class: "stack" }, name,
      el("p", { class: "muted small", text: "皮肤库里的皮肤所有玩家都能看到、下载和存到自己的副本库。上传前会检查名称和内容是否重复；上传后只能申请删除。" }),
      error));
    formFoot.append(el("button", { type: "button", class: "ghost", text: "取消", onclick: close }),
        el("button", { type: "button", text: "上传", onclick: async (event) => {
          event.target.disabled = true;
          try {
            await api("POST", "/api/skin-library/from-copy", { copy: copy.id, name: name.value.trim() });
            close();
            message.textContent = `已上传到皮肤库：${name.value.trim()}`;
          } catch (problem) { error.textContent = problem.message; event.target.disabled = false; }
        } }));
  }

  // Apply a copy in game: on one server directly, or pick servers.
  function apply(copy) {
    const servers = ctx.data.skinServers;
    const run = (chosen) => action(async () => {
      message.textContent = copy.signed ? "正在应用皮肤…" : "正在通过 SkinsRestorer 生成签名皮肤并应用（可能需要十几秒）…";
      const result = await api("POST", `/api/skins/${copy.id}/activate`, { servers: chosen });
      ctx.preview(copyUrl(copy.id), copy.variant, `copy:${copy.id}`);
      const failed = result.results.filter((r) => !r.ok);
      const done = result.results.filter((r) => r.ok).map((r) => r.name).join("、");
      message.textContent = `已应用到 ${done}` + (result.appliedNow ? "，游戏内已刷新。" : "，下次进入游戏时生效。")
        + (failed.length ? ` 失败：${failed.map((r) => `${r.name}（${r.error}）`).join("；")}` : "");
    });
    if (servers.length <= 1) { run(servers.map((s) => s.id)); return; }
    const { body: form, foot: formFoot, close } = openDialog(`把“${copy.label}”应用到…`);
    const boxes = servers.map((s) => {
      const box = el("input", { type: "checkbox", value: s.id });
      box.checked = !copy.servers.length || copy.servers.includes(s.id);
      return el("label", { class: "inline" }, box, s.name);
    });
    form.append(el("div", { class: "stack" }, el("p", { class: "muted small", text: "选择要使用这个皮肤的服务器（每台服务器的 SkinsRestorer 分别保存玩家的皮肤）。" }),
      el("div", { class: "row gap wrap" }, ...boxes)));
    formFoot.append(el("button", { type: "button", class: "ghost", text: "取消", onclick: close }),
        el("button", { type: "button", class: "ghost", text: "全部服务器", onclick: () => { close(); run("all"); } }),
        el("button", { type: "button", text: "应用", onclick: () => {
          const chosen = boxes.map((l) => l.firstChild).filter((b) => b.checked).map((b) => b.value);
          if (!chosen.length) return;
          close(); run(chosen);
        } }));
  }

  function draw() {
    const serverName = (id) => (ctx.data.skinServers.find((s) => s.id === id) || {}).name || id;
    list.replaceChildren(...copies.map((copy) => skinRow(copyUrl(copy.id), copy.label,
      [variantBadge(copy.variant), copy.active ? el("span", { class: "badge owner", text: "使用中" }) : null,
        copy.active && copy.servers.length && ctx.data.skinServers.length > 1
          ? el("span", { class: "badge", text: copy.servers.map(serverName).join("、") }) : null,
        ctx.previewing === `copy:${copy.id}` && !copy.active ? el("span", { class: "badge op", text: "预览中" }) : null],
      [
        el("button", { type: "button", class: "ghost small", text: "预览", onclick: () => { ctx.preview(copyUrl(copy.id), copy.variant, `copy:${copy.id}`); draw(); } }),
        ctx.data.skinServers.length ? el("button", { type: "button", class: "small", text: ctx.data.skinServers.length > 1 ? "应用到服务器…" : "应用", onclick: () => apply(copy) }) : null,
        el("a", { class: "button ghost small", href: copyUrl(copy.id), download: `${copy.label}.png`, text: "下载" }),
        el("button", { type: "button", class: "ghost small", text: "改名", onclick: () => {
          const label = prompt("新的名称", copy.label);
          if (label !== null) action(() => api("PATCH", `/api/skins/${copy.id}`, { label }));
        } }),
        el("button", { type: "button", class: "ghost small", text: copy.variant === "slim" ? "改为经典" : "改为纤细",
          title: "切换手臂模型（启用后在游戏中生效）",
          onclick: () => action(() => api("PATCH", `/api/skins/${copy.id}`, { variant: copy.variant === "slim" ? "classic" : "slim" })) }),
        ctx.data.serverLibrary ? el("button", { type: "button", class: "ghost small", text: "上传到皮肤库", onclick: () => toLibrary(copy) }) : null,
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
      }, "已上传。点“应用”即可在游戏里使用。");
    } }));
  const full = el("p", { class: "muted", text: `最多保存 ${ctx.data.max} 个副本，删除一些后才能上传新的。` });
  tools.append(message);
  body.append(list);
  foot.append(upload, full);
  draw();
}

// ------------------------------------------------------------ skin library (stored by the website)

const libraryUrl = (id) => `/api/skin-library/${id}.png`;

function openLibrary(ctx) {
  const { body, tools, foot } = openDialog("皮肤库", { wide: true, onClose: () => ctx.refresh() });
  const message = el("p", { class: "muted", role: "status", text: "读取皮肤库…" });
  const list = el("ul", { class: "skin-list tiles" });
  const sort = el("select", {}, el("option", { value: "asc", text: "名称 A→Z" }), el("option", { value: "desc", text: "名称 Z→A" }),
    el("option", { value: "new", text: "最新上传" }));
  const show = el("select", {}, el("option", { value: "", text: "全部" }), el("option", { value: "mine", text: "我上传的" }),
    el("option", { value: "requested", text: "申请删除的" }));
  const search = el("input", { type: "search", placeholder: "按名称或上传者搜索" });
  const status = el("div", { class: "library-import" });
  let result = null;

  async function load(done) {
    try {
      result = await api("GET", "/api/skin-library");
      const quota = result.limit ? `，你已上传 ${result.uploaded} / ${result.limit}` : "";
      message.textContent = done || `共 ${result.entries.length} 个皮肤${quota}` + (result.pending ? `，${result.pending} 个删除申请待处理` : "");
      draw();
    } catch (error) { message.textContent = error.message; }
  }

  async function act(work, done) {
    try {
      await work();
      await load(done);
    } catch (error) { message.textContent = error.message; }
  }

  function importStatus() {
    if (!result || !result.manager) return [];
    const state = result.import;
    const text = !state ? "还没有从游戏服务器导入过玩家皮肤。"
      : state.status === "running" ? `正在导入：${state.players} 个玩家，已找到 ${state.found} 个皮肤…`
        : state.status === "failed" ? `上次导入失败：${state.error}`
          : `上次导入（${new Date(state.finished).toLocaleString()}）：${state.players} 个${state.source === "authme" ? " AuthMe 注册" : ""}玩家，`
            + `${state.found} 个有 SkinsRestorer 皮肤，新增 ${state.added} 个皮肤、${state.copies} 个玩家副本。`;
    return [el("span", { class: "muted small", text }), el("button", { type: "button", class: "ghost small", text: "从游戏服务器导入",
      title: "通过 AuthMe 列出所有注册玩家，把 SkinsRestorer 保存的皮肤导入皮肤库（重复的会跳过）",
      onclick: () => act(() => api("POST", "/api/skin-library/import"), "已开始导入，稍后刷新查看进度。") })];
  }

  function draw() {
    if (!result) return;
    status.replaceChildren(...importStatus());
    let entries = result.entries;
    if (show.value === "mine") entries = entries.filter((e) => e.mine);
    if (show.value === "requested") entries = entries.filter((e) => e.deleteRequested);
    const needle = search.value.trim().toLowerCase();
    if (needle) entries = entries.filter((e) => e.name.toLowerCase().includes(needle) || e.uploader.includes(needle));
    entries = [...entries].sort((a, b) => sort.value === "new" ? b.created - a.created
      : (sort.value === "desc" ? -1 : 1) * a.name.localeCompare(b.name, "zh-CN"));
    list.replaceChildren(...entries.slice(0, 300).map((entry) => {
      const key = `library:${entry.id}`;
      const badges = [variantBadge(entry.variant),
        entry.mine ? el("span", { class: "badge op", text: "我上传的" }) : el("span", { class: "badge", text: entry.source === "import" ? `${entry.uploader} 的皮肤` : `上传者 ${entry.uploader}` }),
        entry.deleteRequested ? el("span", { class: "badge warn", title: entry.deleteReason || "", text: "已申请删除" }) : null];
      const actions = [
        el("button", { type: "button", class: "ghost small", text: "预览", onclick: () => { ctx.preview(libraryUrl(entry.id), entry.variant, key); draw(); } }),
        el("a", { class: "button ghost small", href: `${libraryUrl(entry.id)}?download=1`, text: "下载" }),
        entry.savedAs
          ? el("button", { type: "button", class: "small", disabled: "", text: "已在副本库", title: `你的副本“${entry.savedAs}”就是这个皮肤` })
          : el("button", { type: "button", class: "small", text: "存到副本库", onclick: () => act(
            () => api("POST", `/api/skin-library/${entry.id}/save`), `已把“${entry.name}”存到你的副本库，可以在副本库里应用到服务器。`) }),
        entry.canDelete ? el("button", { type: "button", class: "ghost small danger", text: entry.deleteRequested ? "批准删除" : "删除", onclick: () => {
          if (confirm(`从皮肤库删除“${entry.name}”？已经存到副本库的不受影响。`)) act(() => api("POST", `/api/skin-library/${entry.id}/delete`, {}), `已删除“${entry.name}”。`);
        } }) : null,
        entry.canDelete && entry.deleteRequested ? el("button", { type: "button", class: "ghost small", text: "驳回申请", onclick: () => act(
          () => api("POST", `/api/skin-library/${entry.id}/reject`, {}), "已驳回删除申请。") }) : null,
        entry.canRequest && !entry.deleteRequested ? el("button", { type: "button", class: "ghost small danger", text: "申请删除", onclick: () => {
          const reason = prompt(`申请删除“${entry.name}”，由 OP / owner 处理。原因（可选）：`, "");
          if (reason !== null) act(() => api("POST", `/api/skin-library/${entry.id}/delete`, { reason }), "已提交删除申请。");
        } }) : null,
      ];
      return skinTile(libraryUrl(entry.id), entry.variant, entry.name, badges, actions, ctx.previewing === key);
    }));
    if (!entries.length) list.append(el("li", { class: "muted", text: "没有符合条件的皮肤。" }));
    else if (entries.length > 300) list.append(el("li", { class: "muted", text: `只显示前 300 个，请用搜索缩小范围（共 ${entries.length} 个）。` }));
  }

  const file = el("input", { type: "file", accept: "image/png" });
  const name = el("input", { placeholder: "名称（2–32 个字符）", maxlength: "32" });
  const variant = el("select", {}, el("option", { value: "classic", text: "经典手臂" }), el("option", { value: "slim", text: "纤细手臂" }));
  file.addEventListener("change", async () => {
    const chosen = file.files[0];
    if (!chosen) return;
    if (!name.value) name.value = chosen.name.replace(/\.png$/i, "").slice(0, 32);
    try {
      const bitmap = await createImageBitmap(chosen);
      const canvas = el("canvas", { width: String(bitmap.width), height: String(bitmap.height) });
      canvas.getContext("2d").drawImage(bitmap, 0, 0);
      variant.value = guessSlim(canvas) ? "slim" : "classic";
    } catch { /* the server reports what is wrong */ }
  });
  const upload = el("div", { class: "skin-upload" }, el("label", { class: "file", text: "选择 PNG 皮肤" }, file), name, variant,
    el("button", { type: "button", text: "上传到皮肤库", onclick: () => {
      const chosen = file.files[0];
      if (!chosen) { message.textContent = "请先选择一个 64×64 的 PNG 皮肤文件"; return; }
      act(async () => {
        await api("POST", `/api/skin-library?name=${encodeURIComponent(name.value.trim())}&variant=${variant.value}`, chosen, "image/png");
        file.value = ""; name.value = "";
      }, "已上传到皮肤库。");
    } }));
  for (const control of [sort, show]) control.addEventListener("change", draw);
  search.addEventListener("input", draw);
  tools.append(status, el("div", { class: "row gap wrap" }, sort, show, search), message);
  body.append(list);
  foot.append(upload);
  load();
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
    data.serverLibrary ? el("button", { type: "button", class: "ghost", text: "皮肤库", onclick: () => openLibrary(ctx) }) : null,
    label);
  if (data.notice) message.textContent = data.notice;
  else if (data.skinName) message.textContent = `SkinsRestorer 当前皮肤：${data.skinName}`;
  const active = data.copies.find((c) => c.active) || data.copies[0];
  if (active) ctx.preview(copyUrl(active.id), active.variant, `copy:${active.id}`);
  ctx.refresh();
  return el("div", { class: "skin-widget" }, viewer.stage, buttons, message);
}
