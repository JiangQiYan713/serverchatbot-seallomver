// 3D skin viewer (skinview3d, loaded on first use with a progress bar): the stage with its ⚙ settings
// (pose, rotation, light, background…) used by the 皮肤 widget, and skinViewer3D() for module_social's
// {{skin_3D}}, which shows a player's skin with that player's own saved settings.
"use strict";
import { api, el, me } from "./core.js";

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
export function guessSlim(canvas) {
  if (canvas.height !== 64) return false;
  const pixel = canvas.getContext("2d").getImageData(54, 20, 1, 1).data;
  return pixel[3] === 0;
}

// The viewer settings: mine (from my synced settings) or someone else's (their profile).
function viewerPrefs(saved = me.settings && me.settings.viewer) {
  return { ...VIEWER_DEFAULTS, ...(saved || {}) };
}

// editable: the ⚙ panel to change and save my own settings (not on someone else's profile).
export function createSkinStage({ prefs = viewerPrefs(), editable = true } = {}) {
  const canvas = el("canvas", { class: "skin3d-canvas" });
  const bar = el("div", { class: "progress-bar" });
  const label = el("span", { class: "progress-label", text: "准备中…" });
  const progress = el("div", { class: "progress" }, el("div", { class: "progress-track" }, bar), label);
  const gear = el("button", { type: "button", class: "gear", title: "显示设置", "aria-label": "显示设置", text: "⚙" });
  const panel = el("div", { class: "viewer-panel", hidden: "" });
  const stage = el("div", { class: "skin3d" }, canvas, progress, ...(editable ? [gear, panel] : []));
  const state = { viewer: null, variant: "classic", prefs, source: null, pose: null, lib: null };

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

  // variant "auto": slim when the skin's arm pixels say so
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
      if (variant === "auto") state.variant = variant = guessSlim(source) ? "slim" : "classic";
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

// A 3D view of a player's skin with given viewer settings and no ⚙ panel: module_social's
// {{skin_3D}} shows the profile owner's skin the way the owner set up their own 皮肤 widget.
export function skinViewer3D(name, saved) {
  const viewer = createSkinStage({ prefs: viewerPrefs(saved), editable: false });
  viewer.stage.classList.add("skin3d-embedded");
  viewer.show(`/api/head/${encodeURIComponent(name)}.png?skin=1`, "auto");
  return viewer.stage;
}
