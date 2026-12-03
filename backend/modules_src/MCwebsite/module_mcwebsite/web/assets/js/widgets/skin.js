// 皮肤组件：3D 预览（skinview3d，带进度条和显示设置）与皮肤库（SkinsRestorer）。
"use strict";
import { api, el, me, setMe } from "../core.js";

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

export function renderSkinWidget(data) {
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
  else if (data.skinName) message.textContent = `SkinsRestorer 当前皮肤：${data.skinName}`;

  const active = copies.find((c) => c.active) || copies[0];
  if (active) preview(active); else draw();
  return box;
}
