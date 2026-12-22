// module_FAWE：结构文件的 3D 预览（WebGL2，不依赖外部库）。很大的弹窗；方块按材质的平均颜色画成立方体，
// 只画露在外面的面；XOZ 面网格、XYZ 坐标轴、外框、基准点（粘贴时你站的位置）和朝向（东南西北）随视角实时更新。
"use strict";
import { el, openDialog } from "/assets/js/core.js";
import { buildEditor } from "./editor.js";

const WORKER = "/ext/fawe/schem-worker.js";
const DEG = Math.PI / 180;
const FOV = 50 * DEG;
// 不画的方块（看不见）
const INVISIBLE = new Set(["air", "cave_air", "void_air", "structure_void", "light", "barrier"]);
// 半透明：颜色的透明度
const TRANSLUCENT = { water: 150, bubble_column: 150, ice: 190, frosted_ice: 190, slime_block: 190, honey_block: 200,
  nether_portal: 140, end_gateway: 200, tinted_glass: 220 };
// 没有对应物品图标的方块：固定颜色
const FIXED = { water: [63, 118, 228], bubble_column: [63, 118, 228], lava: [212, 88, 15], fire: [230, 140, 30],
  soul_fire: [80, 200, 220], nether_portal: [120, 40, 200], end_portal: [20, 30, 40], end_gateway: [20, 30, 40],
  moving_piston: [150, 150, 150], piston_head: [160, 140, 100] };
// 不挡住旁边方块的方块（半格、透明、植物、装饰…）
const NOT_FULL = /glass|leaves|slab|stairs|fence|_wall$|^cobblestone_wall|pane|bars|door|sign|banner|flower|sapling|^grass$|short_grass|tall_grass|fern|bush|carpet|rail|button|lever|pressure_plate|ladder|vine|chain|lantern|candle|_head$|skull|pot|water|lava|ice$|_bed$|chest|cake|campfire|anvil|bell|grindstone|stonecutter|lectern|hopper|brewing|cauldron|composter|cactus|bamboo|kelp|seagrass|coral|pickle|mushroom$|wheat|carrots|potatoes|beetroots|_stem$|dripleaf|azalea$|^snow$|scaffolding|cobweb|tripwire|redstone_wire|repeater|comparator|daylight|end_rod|lightning_rod|cluster|_bud$|pointed_dripstone|sculk_sensor|sculk_shrieker|sculk_vein|lichen|hanging_roots|spore_blossom|frogspawn|_egg$|portal|fire$|slime_block|honey_block|beacon|conduit|enchanting_table|end_portal_frame|farmland|dirt_path|torch|crop|sprouts|roots$|_plant$|chorus_flower|cocoa|sweet_berry|pitcher|torchflower|_fan$|head$|pickle|bubble|piston_head|moving_piston|heavy_core|vault$|trial_spawner$|spawner$|decorated_pot|shelf/;

const ITEM_RENAMES = { redstone_wire: "redstone", tripwire: "string", carrots: "carrot", potatoes: "potato",
  beetroots: "beetroot_seeds", cocoa: "cocoa_beans", sweet_berry_bush: "sweet_berries", kelp_plant: "kelp",
  bamboo_sapling: "bamboo", melon_stem: "melon_seeds", pumpkin_stem: "pumpkin_seeds",
  attached_melon_stem: "melon_seeds", attached_pumpkin_stem: "pumpkin_seeds", cave_vines: "glow_berries",
  cave_vines_plant: "glow_berries", twisting_vines_plant: "twisting_vines", weeping_vines_plant: "weeping_vines",
  tall_seagrass: "seagrass", big_dripleaf_stem: "big_dripleaf", powder_snow: "powder_snow_bucket",
  frosted_ice: "ice", torchflower_crop: "torchflower_seeds", pitcher_crop: "pitcher_pod", wall_torch: "torch",
  soul_wall_torch: "soul_torch", redstone_wall_torch: "redstone_torch", copper_wall_torch: "copper_torch" };

export function itemFor(id) {
  if (ITEM_RENAMES[id]) return ITEM_RENAMES[id];
  if (id.startsWith("potted_")) return "flower_pot";
  return id.replace(/_wall_(sign|hanging_sign|banner|head|skull|fan)$/, "_$1").replace(/_wall_torch$/, "_torch");
}

export function baseId(state) {
  const id = String(state || "minecraft:air").split("[")[0].toLowerCase();
  return id.includes(":") ? id : `minecraft:${id}`;
}

function hashColor(name) {
  let h = 2166136261;
  for (let i = 0; i < name.length; i++) { h ^= name.charCodeAt(i); h = Math.imul(h, 16777619); }
  const hue = (h >>> 0) % 360; const s = 0.35; const l = 0.55;
  const k = (n) => (n + hue / 30) % 12;
  const a = s * Math.min(l, 1 - l);
  const f = (n) => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
  return [Math.round(f(0) * 255), Math.round(f(8) * 255), Math.round(f(4) * 255)];
}

// 物品图标的平均颜色（不透明的像素），按材质集合缓存
const colorCache = new Map();
function averageColor(url) {
  if (colorCache.has(url)) return colorCache.get(url);
  const promise = new Promise((resolve) => {
    const image = new Image();
    const timer = setTimeout(() => resolve(null), 8000);
    image.onload = () => {
      clearTimeout(timer);
      try {
        const canvas = document.createElement("canvas");
        canvas.width = 16; canvas.height = 16;
        const ctx = canvas.getContext("2d", { willReadFrequently: true });
        ctx.drawImage(image, 0, 0, 16, 16);
        const pixels = ctx.getImageData(0, 0, 16, 16).data;
        let r = 0; let g = 0; let b = 0; let n = 0;
        for (let i = 0; i < pixels.length; i += 4) {
          if (pixels[i + 3] < 128) continue;
          r += pixels[i]; g += pixels[i + 1]; b += pixels[i + 2]; n++;
        }
        resolve(n ? [Math.round(r / n), Math.round(g / n), Math.round(b / n)] : null);
      } catch { resolve(null); }
    };
    image.onerror = () => { clearTimeout(timer); resolve(null); };
    image.src = url;
  });
  colorCache.set(url, promise);
  return promise;
}

async function resolveColors(ids, iconUrl, onProgress) {
  const out = new Map();
  const queue = [...ids];
  let done = 0;
  async function worker() {
    while (queue.length) {
      const id = queue.shift();
      const name = id.split(":")[1] || id;
      let color = FIXED[name] || null;
      const url = !color && iconUrl ? iconUrl(`minecraft:${itemFor(name)}`) : null;
      if (url) color = await averageColor(url);
      out.set(id, color || hashColor(name));
      onProgress(++done, ids.length);
    }
  }
  await Promise.all(Array.from({ length: 6 }, worker));
  return out;
}

// ------------------------------------------------------------------ matrices (column-major, like WebGL)

function multiply(a, b) {
  const o = new Float32Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
    o[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
  }
  return o;
}
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const norm = (a) => { const n = Math.hypot(...a) || 1; return a.map((v) => v / n); };

function lookAt(eye, forward, up, right) {
  return new Float32Array([right[0], up[0], -forward[0], 0, right[1], up[1], -forward[1], 0,
    right[2], up[2], -forward[2], 0, -dot(right, eye), -dot(up, eye), dot(forward, eye), 1]);
}
function perspective(fov, aspect, near, far) {
  const f = 1 / Math.tan(fov / 2);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), -1,
    0, 0, (2 * far * near) / (near - far), 0]);
}
function orthographic(halfW, halfH, near, far) {
  return new Float32Array([1 / halfW, 0, 0, 0, 0, 1 / halfH, 0, 0, 0, 0, -2 / (far - near), 0,
    0, 0, -(far + near) / (far - near), 1]);
}

// ------------------------------------------------------------------ WebGL

const BLOCK_VS = `#version 300 es
in vec3 a_pos; in vec4 a_color; uniform mat4 u_mvp; out vec4 v_color;
void main() { gl_Position = u_mvp * vec4(a_pos, 1.0); v_color = a_color; }`;
const BLOCK_FS = `#version 300 es
precision mediump float; in vec4 v_color; out vec4 o;
void main() { o = v_color; }`;

function program(gl, vs, fs) {
  const p = gl.createProgram();
  for (const [type, source] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
    const s = gl.createShader(type);
    gl.shaderSource(s, source);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    gl.attachShader(p, s);
  }
  gl.linkProgram(p);
  if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
  return p;
}

const VIEWS = {
  home: { name: "初始视角", yaw: 35, pitch: 30 },
  front: { name: "正视（从南往北看）", yaw: 0, pitch: 0 },
  back: { name: "背视（从北往南看）", yaw: 180, pitch: 0 },
  right: { name: "侧视（从东往西看）", yaw: 90, pitch: 0 },
  left: { name: "侧视（从西往东看）", yaw: -90, pitch: 0 },
  top: { name: "俯视（北在上）", yaw: 0, pitch: 89.9 },
  bottom: { name: "仰视", yaw: 0, pitch: -89.9 },
};

export const SHORTCUTS = [
  ["R / 0 / Home", "回到初始视角"], ["1", "正视（从南往北看）"], ["Ctrl+1", "背视（从北往南看）"],
  ["3", "侧视（从东往西看）"], ["Ctrl+3", "侧视（从西往东看）"], ["7", "俯视"], ["Ctrl+7", "仰视"],
  ["F", "让结构填满画面"], ["P", "透视 / 正交切换"], ["G", "XOZ 网格"], ["X", "坐标轴"], ["B", "外框"],
  ["O", "基准点"], ["E", "实体"], ["方向键", "转动 15°"], ["+ / −", "放大 / 缩小"],
  ["左键拖动", "转动"], ["右键 / Shift + 左键拖动", "平移"], ["滚轮 / 双指", "缩放"],
];

/**
 * Opens the preview. options: { title, load: async () => ArrayBuffer, iconUrl: (itemId) => url | null,
 * report: the backend's file report (or null), side: extra nodes for the info panel,
 * editor: { fileName, registry: async () => ({ blocks, biomes }), save: async (plan, saveAs, overwrite) => result }
 * to show the 编辑 tab (blocks, biomes, entities; saved as a new file through the backend) }.
 */
export function openViewer({ title, load, iconUrl, report, side = [], editor = null }) {
  const view = openDialog(title, { wide: "xl" });
  view.dialog.classList.add("fawe-viewer-dialog");
  const canvas = el("canvas", { class: "fawe-canvas", tabindex: "0", "aria-label": "结构 3D 预览" });
  const labels = el("div", { class: "fawe-labels", "aria-hidden": "true" });
  const gizmo = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  gizmo.setAttribute("class", "fawe-gizmo");
  gizmo.setAttribute("viewBox", "-50 -50 100 100");
  const hud = el("div", { class: "fawe-hud" });
  const hover = el("div", { class: "fawe-hover" });
  const status = el("div", { class: "fawe-status" }, el("p", { text: "读取文件…" }));
  const stage = el("div", { class: "fawe-stage" }, canvas, labels, gizmo, hud, hover, status);
  const info = el("div", { class: "fawe-side-info" });
  const editPane = el("div", { class: "fawe-side-edit", hidden: "" });
  const tabButtons = editor ? el("div", { class: "fawe-side-tabs", role: "tablist" }, ...[["info", "信息"], ["edit", "编辑"]].map(([key, text]) =>
    el("button", { type: "button", class: "ghost small", role: "tab", "aria-selected": key === "info" ? "true" : "false", text,
      "data-tab": key, onclick: () => showTab(key) }))) : null;
  const sidePanel = el("div", { class: "fawe-side" }, tabButtons, info, editPane);
  view.body.append(el("div", { class: "fawe-viewer" }, stage, sidePanel));
  let editing = false;
  function showTab(key) {
    editing = key === "edit";
    info.hidden = editing; editPane.hidden = !editing;
    for (const b of tabButtons.children) b.setAttribute("aria-selected", b.dataset.tab === key ? "true" : "false");
    stage.classList.toggle("editing", editing);
    dirty();
  }
  const toggles = { grid: true, axes: true, box: true, origin: true, entities: true };
  const toggleBoxes = {};
  const toggleRow = el("div", { class: "fawe-toggles" }, ...[["grid", "网格 G"], ["axes", "坐标轴 X"], ["box", "外框 B"],
    ["origin", "基准点 O"], ["entities", "实体 E"]].map(([key, text]) => {
    const box = el("input", { type: "checkbox" });
    box.checked = true;
    box.addEventListener("change", () => { toggles[key] = box.checked; dirty(); });
    toggleBoxes[key] = box;
    return el("label", { class: "check" }, box, el("span", { text }));
  }));
  const viewButtons = el("div", { class: "fawe-views" }, ...[["home", "初始 R"], ["front", "正视 1"], ["right", "侧视 3"],
    ["top", "俯视 7"]].map(([key, text]) => el("button", { type: "button", class: "ghost small", text,
    onclick: () => { setView(key); canvas.focus(); } })),
  el("button", { type: "button", class: "ghost small", text: "适应 F", onclick: () => { fit(); canvas.focus(); } }),
  el("button", { type: "button", class: "ghost small", text: "透视/正交 P", onclick: () => { ortho = !ortho; dirty(); canvas.focus(); } }));
  view.tools.append(el("div", { class: "row gap wrap fawe-toolbar" }, viewButtons, toggleRow));

  const gl = canvas.getContext("webgl2", { antialias: true });
  if (!gl) {
    status.replaceChildren(el("p", { class: "error", text: "这个浏览器不支持 WebGL2，不能显示 3D 预览。" }));
    return view;
  }
  const blockProgram = program(gl, BLOCK_VS, BLOCK_FS);
  const lineProgram = program(gl, `#version 300 es
in vec3 a_pos; in vec4 a_color; uniform mat4 u_mvp; out vec4 v_color;
void main() { gl_Position = u_mvp * vec4(a_pos, 1.0); v_color = a_color; }`, BLOCK_FS);
  let meshes = [];          // { vao, buffer, count, translucent }
  let lineSets = {};        // key → { vao, count }
  let size = [1, 1, 1];
  let origin = [0, 0, 0];
  let names = [];
  let camera = { target: [0.5, 0.5, 0.5], yaw: 35 * DEG, pitch: 30 * DEG, dist: 10 };
  let ortho = false;
  let viewName = VIEWS.home.name;
  let needsDraw = false;
  let closed = false;
  let pickId = 0;
  let clickHandler = null;  // the editor: a block clicked (not dragged)
  const worker = new Worker(WORKER, { type: "module" });
  let waiting = null;
  worker.onmessage = (e) => {
    if (e.data.type === "picked") {
      if (e.data.click) { if (clickHandler) clickHandler(e.data.hit); }
      else if (e.data.id === pickId) showHover(e.data.hit);
      return;
    }
    const resolve = waiting; waiting = null;
    if (resolve) resolve(e.data);
  };
  const ask = (message, transfer = []) => new Promise((resolve) => { waiting = resolve; worker.postMessage(message, transfer); });
  view.dialog.addEventListener("close", () => {
    closed = true;
    worker.terminate();
    const lose = gl.getExtension("WEBGL_lose_context");
    if (lose) lose.loseContext();
  });

  // ---------------------------------------------------------------- camera
  function eye() {
    const c = camera;
    return [c.target[0] + c.dist * Math.sin(c.yaw) * Math.cos(c.pitch), c.target[1] + c.dist * Math.sin(c.pitch),
      c.target[2] + c.dist * Math.cos(c.yaw) * Math.cos(c.pitch)];
  }
  function basis() {
    const e = eye();
    const forward = norm(sub(camera.target, e));
    let right = cross(forward, [0, 1, 0]);
    if (Math.hypot(...right) < 1e-6) right = [Math.cos(camera.yaw), 0, -Math.sin(camera.yaw)];
    right = norm(right);
    const up = cross(right, forward);
    return { e, forward, right, up };
  }
  function matrices() {
    const { e, forward, right, up } = basis();
    const aspect = canvas.width / Math.max(1, canvas.height);
    const extent = Math.max(...size) * 4 + camera.dist * 4;
    const projection = ortho
      ? orthographic(camera.dist * Math.tan(FOV / 2) * aspect, camera.dist * Math.tan(FOV / 2), -extent, extent)
      : perspective(FOV, aspect, Math.max(0.05, camera.dist / 500), extent);
    return { mvp: multiply(projection, lookAt(e, forward, up, right)), e, forward, right, up, aspect };
  }
  function fitDistance() {
    const radius = Math.hypot(...size) / 2;
    return Math.max(2, radius / Math.sin(FOV / 2) * 1.05);
  }
  let animation = null;
  function animateTo(goal) {
    const start = { ...camera, target: [...camera.target] };
    // the shortest way round
    let dyaw = goal.yaw - start.yaw;
    dyaw = ((dyaw + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI;
    const began = performance.now();
    animation = (now) => {
      const t = Math.min(1, (now - began) / 280);
      const k = t * (2 - t);
      camera.yaw = start.yaw + dyaw * k;
      camera.pitch = start.pitch + (goal.pitch - start.pitch) * k;
      camera.dist = start.dist + (goal.dist - start.dist) * k;
      camera.target = start.target.map((v, i) => v + (goal.target[i] - v) * k);
      if (t >= 1) animation = null;
    };
    dirty();
  }
  function center() { return [size[0] / 2, size[1] / 2, size[2] / 2]; }
  function setView(key) {
    const v = VIEWS[key];
    viewName = v.name;
    animateTo({ yaw: v.yaw * DEG, pitch: v.pitch * DEG, dist: fitDistance(), target: center() });
  }
  function fit() { animateTo({ yaw: camera.yaw, pitch: camera.pitch, dist: fitDistance(), target: center() }); }

  // ---------------------------------------------------------------- input
  let drag = null;
  canvas.addEventListener("contextmenu", (e) => e.preventDefault());
  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId);
    drag = { x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey || e.button === 1, id: e.pointerId,
      startX: e.clientX, startY: e.clientY };
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    canvas.focus();
  });
  const pointers = new Map();
  let pinch = null;
  canvas.addEventListener("pointermove", (e) => {
    if (pointers.has(e.pointerId)) pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pointers.size === 2) {
      const [a, b] = [...pointers.values()];
      const distance = Math.hypot(a.x - b.x, a.y - b.y);
      const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 };
      if (pinch) {
        camera.dist = Math.max(1, camera.dist * pinch.distance / Math.max(1, distance));
        pan(mid.x - pinch.mid.x, mid.y - pinch.mid.y);
      }
      pinch = { distance, mid };
      viewName = "自由视角";
      dirty();
      return;
    }
    if (!drag) { schedulePick(e); return; }
    const dx = e.clientX - drag.x; const dy = e.clientY - drag.y;
    drag.x = e.clientX; drag.y = e.clientY;
    if (drag.pan) pan(dx, dy);
    else {
      camera.yaw -= dx * 0.008;
      camera.pitch = Math.max(-89.9 * DEG, Math.min(89.9 * DEG, camera.pitch + dy * 0.008));
    }
    viewName = "自由视角";
    dirty();
  });
  const release = (e) => { pointers.delete(e.pointerId); if (pointers.size < 2) pinch = null; drag = null; };
  canvas.addEventListener("pointerup", (e) => {
    const d = drag;
    release(e);
    // a click (not a drag) while editing: which block
    if (d && !d.pan && editing && clickHandler && Math.hypot(e.clientX - d.startX, e.clientY - d.startY) < 5) {
      const rect = canvas.getBoundingClientRect();
      const ray = rayAt((e.clientX - rect.left) / rect.width * 2 - 1, 1 - (e.clientY - rect.top) / rect.height * 2);
      worker.postMessage({ type: "pick", id: 0, click: true, ...ray });
    }
  });
  canvas.addEventListener("pointercancel", release);
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    camera.dist = Math.max(1, Math.min(fitDistance() * 20, camera.dist * Math.exp(e.deltaY * 0.0012)));
    dirty();
  }, { passive: false });
  function pan(dx, dy) {
    const { right, up } = basis();
    const scale = (2 * camera.dist * Math.tan(FOV / 2)) / Math.max(1, canvas.clientHeight);
    camera.target = camera.target.map((v, i) => v - right[i] * dx * scale + up[i] * dy * scale);
  }
  view.dialog.addEventListener("keydown", (e) => {
    if (e.target.closest("input, select, textarea") || e.altKey || e.metaKey) return;
    const key = e.key.toLowerCase();
    const ctrl = e.ctrlKey;
    const actions = {
      r: () => setView("home"), 0: () => setView("home"), home: () => setView("home"),
      1: () => setView(ctrl ? "back" : "front"), 3: () => setView(ctrl ? "left" : "right"),
      7: () => setView(ctrl ? "bottom" : "top"), f: fit, p: () => { ortho = !ortho; },
      g: () => flip("grid"), x: () => flip("axes"), b: () => flip("box"), o: () => flip("origin"), e: () => flip("entities"),
      arrowleft: () => { camera.yaw += 15 * DEG; }, arrowright: () => { camera.yaw -= 15 * DEG; },
      arrowup: () => { camera.pitch = Math.min(89.9 * DEG, camera.pitch + 15 * DEG); },
      arrowdown: () => { camera.pitch = Math.max(-89.9 * DEG, camera.pitch - 15 * DEG); },
      "+": () => { camera.dist = Math.max(1, camera.dist / 1.25); }, "=": () => { camera.dist = Math.max(1, camera.dist / 1.25); },
      "-": () => { camera.dist *= 1.25; },
    };
    const action = actions[key];
    if (!action || (ctrl && !["1", "3", "7"].includes(key))) return;
    e.preventDefault();
    if (key.startsWith("arrow") || ["+", "=", "-"].includes(key)) viewName = "自由视角";
    action();
    dirty();
  });
  function flip(key) { toggles[key] = !toggles[key]; toggleBoxes[key].checked = toggles[key]; }

  // ---------------------------------------------------------------- picking (in the worker)
  let pickQueued = null;
  function schedulePick(e) {
    if (!meshes.length) return;
    const rect = canvas.getBoundingClientRect();
    pickQueued = [(e.clientX - rect.left) / rect.width * 2 - 1, 1 - (e.clientY - rect.top) / rect.height * 2];
    dirty();
  }
  function sendPick() {
    if (!pickQueued) return;
    const [nx, ny] = pickQueued;
    pickQueued = null;
    worker.postMessage({ type: "pick", id: ++pickId, ...rayAt(nx, ny) });
  }
  function rayAt(nx, ny) {
    const { e, forward, right, up, aspect } = matrices();
    const halfH = Math.tan(FOV / 2);
    let from; let dir;
    if (ortho) {
      from = e.map((v, i) => v + right[i] * nx * camera.dist * halfH * aspect + up[i] * ny * camera.dist * halfH);
      dir = forward;
    } else {
      from = e;
      dir = norm(forward.map((v, i) => v + right[i] * nx * halfH * aspect + up[i] * ny * halfH));
    }
    return { from, dir };
  }
  function showHover(hit) {
    if (!hit) { hover.textContent = ""; return; }
    const [x, y, z] = hit.pos;
    hover.textContent = `${x}, ${y}, ${z}（相对基准点 ${x - origin[0]}, ${y - origin[1]}, ${z - origin[2]}）  ${names[hit.index] || "?"}`;
  }

  // ---------------------------------------------------------------- lines (grid, axes, box, origin, entities)
  function lines(key, vertices) {
    if (lineSets[key]) { gl.deleteVertexArray(lineSets[key].vao); gl.deleteBuffer(lineSets[key].buffer); delete lineSets[key]; }
    if (!vertices.length) return;
    const data = new Float32Array(vertices);
    const vao = gl.createVertexArray();
    gl.bindVertexArray(vao);
    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
    const pos = gl.getAttribLocation(lineProgram, "a_pos"); const color = gl.getAttribLocation(lineProgram, "a_color");
    gl.enableVertexAttribArray(pos); gl.vertexAttribPointer(pos, 3, gl.FLOAT, false, 28, 0);
    gl.enableVertexAttribArray(color); gl.vertexAttribPointer(color, 4, gl.FLOAT, false, 28, 12);
    gl.bindVertexArray(null);
    lineSets[key] = { vao, buffer, count: data.length / 7 };
  }
  const line = (list, a, b, c) => list.push(...a, ...c, ...b, ...c);
  function entityLines(entities) {
    const ent = [];
    for (const entity of entities) {
      const p = entity.pos;
      const c = [1, 0.4, 0.9, 1];
      line(ent, [p[0] - 0.3, p[1], p[2]], [p[0] + 0.3, p[1], p[2]], c);
      line(ent, [p[0], p[1], p[2] - 0.3], [p[0], p[1], p[2] + 0.3], c);
      line(ent, p, [p[0], p[1] + 0.8, p[2]], c);
    }
    lines("entities", ent);
    dirty();
  }
  // the editor's range (both corners included), drawn slightly outside the blocks
  function selectionLines(box) {
    const out = [];
    if (box) {
      const lo = box[0].map((v, i) => Math.min(v, box[1][i]) - 0.02);
      const hi = box[0].map((v, i) => Math.max(v, box[1][i]) + 1.02);
      const c = [0.2, 0.95, 1, 1];
      const xs = [lo[0], hi[0]]; const ys = [lo[1], hi[1]]; const zs = [lo[2], hi[2]];
      for (const y of ys) for (const z of zs) line(out, [xs[0], y, z], [xs[1], y, z], c);
      for (const x of xs) for (const z of zs) line(out, [x, ys[0], z], [x, ys[1], z], c);
      for (const x of xs) for (const y of ys) line(out, [x, y, zs[0]], [x, y, zs[1]], c);
    }
    lines("selection", out);
    dirty();
  }
  function buildLines(entities) {
    const [w, h, l] = size;
    const big = Math.max(w, l);
    const spacing = Math.max(1, 2 ** Math.ceil(Math.log2(big / 96)));
    const major = spacing * (spacing < 16 ? 16 / spacing : 4);
    const margin = Math.max(4, Math.ceil(big * 0.15 / spacing) * spacing);
    const grid = [];
    const x0 = Math.floor((-margin) / spacing) * spacing; const x1 = Math.ceil((w + margin) / spacing) * spacing;
    const z0 = Math.floor((-margin) / spacing) * spacing; const z1 = Math.ceil((l + margin) / spacing) * spacing;
    for (let x = x0; x <= x1; x += spacing) {
      const strong = (x - origin[0]) % major === 0;
      line(grid, [x, 0, z0], [x, 0, z1], strong ? [0.75, 0.78, 0.85, 0.55] : [0.6, 0.63, 0.7, 0.22]);
    }
    for (let z = z0; z <= z1; z += spacing) {
      const strong = (z - origin[2]) % major === 0;
      line(grid, [x0, 0, z], [x1, 0, z], strong ? [0.75, 0.78, 0.85, 0.55] : [0.6, 0.63, 0.7, 0.22]);
    }
    lines("grid", grid);
    const box = [];
    const corners = [[0, 0, 0], [w, 0, 0], [w, 0, l], [0, 0, l]];
    for (let i = 0; i < 4; i++) {
      const a = corners[i]; const b = corners[(i + 1) % 4];
      line(box, a, b, [1, 1, 1, 0.5]);
      line(box, [a[0], h, a[2]], [b[0], h, b[2]], [1, 1, 1, 0.5]);
      line(box, a, [a[0], h, a[2]], [1, 1, 1, 0.5]);
    }
    lines("box", box);
    const o = [origin[0] + 0.5, origin[1], origin[2] + 0.5];
    const length = Math.max(4, Math.max(w, h, l) * 0.6);
    const axes = [];
    line(axes, o, [o[0] + length, o[1], o[2]], [0.95, 0.3, 0.3, 1]);
    line(axes, o, [o[0] - length * 0.3, o[1], o[2]], [0.95, 0.3, 0.3, 0.35]);
    line(axes, o, [o[0], o[1] + length, o[2]], [0.35, 0.9, 0.35, 1]);
    line(axes, o, [o[0], o[1] - length * 0.3, o[2]], [0.35, 0.9, 0.35, 0.35]);
    line(axes, o, [o[0], o[1], o[2] + length], [0.35, 0.55, 1, 1]);
    line(axes, o, [o[0], o[1], o[2] - length * 0.3], [0.35, 0.55, 1, 0.35]);
    lines("axes", axes);
    const marker = [];
    const m = 0.5;
    const yellow = [1, 0.85, 0.2, 1];
    line(marker, [o[0] - m, o[1], o[2]], [o[0] + m, o[1], o[2]], yellow);
    line(marker, [o[0], o[1], o[2] - m], [o[0], o[1], o[2] + m], yellow);
    line(marker, o, [o[0], o[1] + 1.8, o[2]], yellow);
    line(marker, [o[0] - 0.3, o[1] + 1.8, o[2]], [o[0] + 0.3, o[1] + 1.8, o[2]], yellow);
    lines("origin", marker);
    entityLines(entities);
  }

  // ---------------------------------------------------------------- labels and the corner gizmo
  const labelNodes = {};
  function label(key, text, cls) {
    if (!labelNodes[key]) {
      labelNodes[key] = el("span", { class: "fawe-label " + (cls || ""), text });
      labels.append(labelNodes[key]);
    }
    return labelNodes[key];
  }
  function project(mvp, p) {
    const x = mvp[0] * p[0] + mvp[4] * p[1] + mvp[8] * p[2] + mvp[12];
    const y = mvp[1] * p[0] + mvp[5] * p[1] + mvp[9] * p[2] + mvp[13];
    const w = mvp[3] * p[0] + mvp[7] * p[1] + mvp[11] * p[2] + mvp[15];
    if (w <= 0) return null;
    return [(x / w * 0.5 + 0.5) * canvas.clientWidth, (0.5 - y / w * 0.5) * canvas.clientHeight];
  }
  function placeLabels(mvp) {
    const [w, h, l] = size;
    const o = [origin[0] + 0.5, origin[1], origin[2] + 0.5];
    const length = Math.max(4, Math.max(w, h, l) * 0.6);
    const margin = Math.max(3, Math.max(w, l) * 0.12);
    const items = [
      ["x", "X+ 东", [o[0] + length, o[1], o[2]], "axis-x", toggles.axes],
      ["y", "Y+ 上", [o[0], o[1] + length, o[2]], "axis-y", toggles.axes],
      ["z", "Z+ 南", [o[0], o[1], o[2] + length], "axis-z", toggles.axes],
      ["n", "北", [w / 2, 0, -margin], "compass", toggles.grid],
      ["s", "南", [w / 2, 0, l + margin], "compass", toggles.grid],
      ["e", "东", [w + margin, 0, l / 2], "compass", toggles.grid],
      ["w", "西", [-margin, 0, l / 2], "compass", toggles.grid],
      ["o", "基准点（粘贴时你站的位置）", [o[0], o[1] + 2.1, o[2]], "origin", toggles.origin],
    ];
    for (const [key, text, p, cls, shown] of items) {
      const node = label(key, text, cls);
      const at = shown ? project(mvp, p) : null;
      node.hidden = !at;
      if (at) node.style.transform = `translate(${at[0]}px, ${at[1]}px) translate(-50%, -50%)`;
    }
  }
  function drawGizmo() {
    const { right, up } = basis();
    const axes = [["X", [1, 0, 0], "#f25050"], ["Y", [0, 1, 0], "#5ae65a"], ["Z", [0, 0, 1], "#5a8cff"]];
    const parts = axes.map(([name, a, color]) => {
      const x = dot(a, right) * 34; const y = -dot(a, up) * 34;
      return { name, x, y, color, depth: dot(a, cross(up, right)) };
    }).sort((a, b) => a.depth - b.depth);
    gizmo.replaceChildren(...parts.flatMap((p) => {
      const lineNode = document.createElementNS("http://www.w3.org/2000/svg", "line");
      for (const [k, v] of Object.entries({ x1: 0, y1: 0, x2: p.x, y2: p.y, stroke: p.color, "stroke-width": 3,
        "stroke-linecap": "round" })) lineNode.setAttribute(k, v);
      const text = document.createElementNS("http://www.w3.org/2000/svg", "text");
      for (const [k, v] of Object.entries({ x: p.x * 1.28, y: p.y * 1.28 + 4, fill: p.color, "font-size": 12,
        "text-anchor": "middle", "font-weight": 700 })) text.setAttribute(k, v);
      text.textContent = p.name;
      return [lineNode, text];
    }));
  }

  // ---------------------------------------------------------------- drawing
  function dirty() {
    if (needsDraw || closed) return;
    needsDraw = true;
    requestAnimationFrame(draw);
  }
  function resize() {
    const ratio = Math.min(2, window.devicePixelRatio || 1);
    const width = Math.max(1, Math.round(canvas.clientWidth * ratio));
    const height = Math.max(1, Math.round(canvas.clientHeight * ratio));
    if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
  }
  new ResizeObserver(() => dirty()).observe(canvas);
  function draw(now) {
    needsDraw = false;
    if (closed) return;
    if (animation) { animation(now); dirty(); }
    resize();
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clearColor(0.11, 0.12, 0.15, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    const { mvp } = matrices();
    gl.enable(gl.DEPTH_TEST);
    gl.enable(gl.CULL_FACE);
    gl.disable(gl.BLEND);
    gl.depthMask(true);
    gl.useProgram(blockProgram);
    gl.uniformMatrix4fv(gl.getUniformLocation(blockProgram, "u_mvp"), false, mvp);
    for (const m of meshes) if (!m.translucent) { gl.bindVertexArray(m.vao); gl.drawElements(gl.TRIANGLES, m.count, gl.UNSIGNED_INT, 0); }
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.useProgram(lineProgram);
    gl.uniformMatrix4fv(gl.getUniformLocation(lineProgram, "u_mvp"), false, mvp);
    for (const key of ["grid", "box", "entities", "axes", "origin", "selection"]) {
      const set = lineSets[key];
      if (!set || (key !== "selection" && !toggles[key]) || (key === "selection" && !editing)) continue;
      gl.bindVertexArray(set.vao);
      gl.drawArrays(gl.LINES, 0, set.count);
    }
    gl.depthMask(false);
    gl.useProgram(blockProgram);
    for (const m of meshes) if (m.translucent) { gl.bindVertexArray(m.vao); gl.drawElements(gl.TRIANGLES, m.count, gl.UNSIGNED_INT, 0); }
    gl.depthMask(true);
    gl.bindVertexArray(null);
    placeLabels(mvp);
    drawGizmo();
    hud.textContent = `${viewName} · 方位 ${(Math.round(camera.yaw / DEG) % 360 + 360) % 360}° · 俯仰 ${Math.round(camera.pitch / DEG)}° · ${ortho ? "正交" : "透视"}`;
    sendPick();
  }

  // ---------------------------------------------------------------- loading
  let indexBuffer = null;
  function upload(chunks) {
    for (const m of meshes) { gl.deleteVertexArray(m.vao); gl.deleteBuffer(m.buffer); }
    meshes = [];
    if (indexBuffer) gl.deleteBuffer(indexBuffer);
    let maxQuads = 0;
    for (const c of chunks) maxQuads = Math.max(maxQuads, c.opaque.quads, c.translucent.quads);
    const indices = new Uint32Array(maxQuads * 6);
    for (let q = 0; q < maxQuads; q++) indices.set([q * 4, q * 4 + 1, q * 4 + 2, q * 4, q * 4 + 2, q * 4 + 3], q * 6);
    indexBuffer = gl.createBuffer();
    const pos = gl.getAttribLocation(blockProgram, "a_pos"); const color = gl.getAttribLocation(blockProgram, "a_color");
    let first = true;
    for (const c of chunks) {
      for (const [part, translucent] of [[c.opaque, false], [c.translucent, true]]) {
        if (!part.data) continue;
        const vao = gl.createVertexArray();
        gl.bindVertexArray(vao);
        const buffer = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
        gl.bufferData(gl.ARRAY_BUFFER, part.data, gl.STATIC_DRAW);
        gl.enableVertexAttribArray(pos); gl.vertexAttribPointer(pos, 3, gl.UNSIGNED_SHORT, false, 12, 0);
        gl.enableVertexAttribArray(color); gl.vertexAttribPointer(color, 4, gl.UNSIGNED_BYTE, true, 12, 8);
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, indexBuffer);
        if (first) { gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, gl.STATIC_DRAW); first = false; }
        meshes.push({ vao, buffer, count: part.quads * 6, translucent });
      }
    }
    gl.bindVertexArray(null);
  }

  // colors and the 3D model for a palette (again after each edit)
  const colorOf = new Map();
  async function render(palette, progress) {
    const ids = palette.map((n) => baseId(n));
    const unique = [...new Set(ids)].filter((id) => !INVISIBLE.has(id.split(":")[1]) && !colorOf.has(id));
    if (unique.length) {
      progress(`读取方块颜色 0 / ${unique.length}…`);
      const found = await resolveColors(unique, iconUrl, (n, total) => progress(`读取方块颜色 ${n} / ${total}…`));
      for (const [id, c] of found) colorOf.set(id, c);
    }
    if (closed) return null;
    const n = palette.length;
    const rgba = new Uint8Array(n * 4); const skip = new Uint8Array(n); const solid = new Uint8Array(n);
    const group = new Uint32Array(n);
    const groups = new Map();
    ids.forEach((id, i) => {
      const name = id.split(":")[1];
      if (!palette[i] || INVISIBLE.has(name)) { skip[i] = 1; return; }
      const c = colorOf.get(id) || hashColor(name);
      const glass = /glass/.test(name) && name !== "tinted_glass";
      rgba.set([c[0], c[1], c[2], TRANSLUCENT[name] || (glass ? 110 : 255)], i * 4);
      solid[i] = NOT_FULL.test(name) ? 0 : 1;
      if (!groups.has(id)) groups.set(id, groups.size + 1);
      group[i] = groups.get(id);
    });
    progress("生成 3D 模型…");
    const meshed = await ask({ type: "mesh", colors: rgba, skip, solid, group });
    if (meshed.type === "error") throw new Error(meshed.error);
    if (closed) return null;
    names = palette;
    upload(meshed.chunks);
    dirty();
    return { ids, colors: colorOf, meshed };
  }

  function say(text, cls = "muted") { status.hidden = false; status.replaceChildren(el("p", { class: cls, text })); }
  worker.onerror = (e) => say(`预览失败：${e.message || "后台线程出错"}`, "error");
  (async () => {
    let buffer;
    try {
      buffer = await load((fraction) => say(fraction === null ? "下载文件…" : `下载文件… ${Math.round(fraction * 100)}%`));
    } catch (error) { say(`下载失败：${error.message}`, "error"); return; }
    if (closed) return;
    say("解压并读取方块…");
    const parsed = await ask({ type: "parse", buffer }, [buffer]);
    if (parsed.type === "error") { say(`预览失败：${parsed.error}`, "error"); return; }
    const data = parsed.info;
    size = data.size; origin = data.origin;
    const first = await render(data.names, say);
    if (!first) return;
    buildLines(data.entities);
    status.hidden = true;
    const showInfo = (current, rendered) => info.replaceChildren(
      ...sideInfo(current, rendered.ids, rendered.colors, rendered.meshed, report, iconUrl), ...side);
    showInfo(data, first);
    if (editor) {
      editPane.replaceChildren(buildEditor({
        data, editor, iconUrl,
        // 从原文件重新应用全部方块规则，重新生成模型
        preview: async (rules, properties) => {
          const edited = await ask({ type: "edit", rules, properties });
          if (edited.type === "error") throw new Error(edited.error);
          const rendered = await render(edited.names, (text) => say(text));
          status.hidden = true;
          if (rendered) showInfo({ ...data, names: edited.names, counts: edited.counts }, rendered);
          return edited;
        },
        setSelection: selectionLines,
        setEntities: entityLines,
        onClick: (handler) => { clickHandler = handler; },
        stateOf: (index) => names[index],
        focus: () => canvas.focus(),
      }));
    }
    camera = { target: center(), yaw: VIEWS.home.yaw * DEG, pitch: VIEWS.home.pitch * DEG, dist: fitDistance() };
    dirty();
    canvas.focus();
  })().catch((error) => say(`预览失败：${error.message}`, "error"));
  return view;
}

function sideInfo(data, ids, colors, meshed, report, iconUrl) {
  const [w, h, l] = data.size;
  const counts = new Map();
  let solidBlocks = 0;
  data.counts.forEach((count, i) => {
    const id = ids[i];
    if (!count || INVISIBLE.has(id.split(":")[1])) return;
    counts.set(id, (counts.get(id) || 0) + count);
    solidBlocks += count;
  });
  const sorted = [...counts.entries()].sort((a, b) => b[1] - a[1]);
  const kv = (pairs) => el("dl", { class: "fawe-kv" }, ...pairs.filter(Boolean).flatMap(([k, v]) => [el("dt", { text: k }), el("dd", { text: String(v) })]));
  const origin = data.origin;
  const parts = [
    el("h4", { text: "结构" }),
    kv([["尺寸（X × Y × Z）", `${w} × ${h} × ${l}`], ["方块（不含空气）", solidBlocks.toLocaleString()],
      ["方块种类", counts.size], ["方块实体", data.blockEntities], ["实体", data.entityCount],
      ["格式", `Sponge v${data.version}`], report && report.game ? ["游戏版本", `${report.game}（数据版本 ${data.dataVersion}）`] : null,
      data.meta.Author ? ["作者", data.meta.Author] : null,
      data.meta.Date ? ["保存时间", new Date(Number(data.meta.Date)).toLocaleString()] : null,
      data.meta.FAWEVersion ? ["FAWE", data.meta.FAWEVersion] : null,
      data.meta.WorldEdit ? ["WorldEdit", data.meta.WorldEdit] : null]),
    el("h4", { text: "基准点和方向" }),
    kv([["基准点（结构内坐标）", origin.join(", ")],
      ["最小角相对基准点", origin.map((v) => -v).join(", ")],
      report && report.copiedAt ? ["复制时基准点的世界坐标", report.copiedAt.join(", ")] : null,
      ["坐标轴", "X+ 东 · Y+ 上 · Z+ 南"]]),
    el("p", { class: "muted small", text: "基准点是复制时你站的位置：//paste 时结构会按这个点对齐到你脚下。文件里没有记录结构的“正面”朝向。" }),
  ];
  if (meshed.step > 1) parts.push(el("p", { class: "muted small", text: `结构很大：按每 ${meshed.step}³ 格取一格显示。` }));
  if (meshed.truncated) parts.push(el("p", { class: "error small", text: "露在外面的面太多，只显示了一部分。" }));
  if (report && (report.danger.length || report.notes.length)) {
    parts.push(el("h4", { text: "检查结果" }),
      ...report.danger.map((t) => el("p", { class: "error small", text: t })),
      ...report.notes.map((t) => el("p", { class: "muted small", text: t })));
  }
  const listed = (limit) => sorted.slice(0, limit).map(([id, count]) => {
    const c = colors.get(id) || [128, 128, 128];
    const url = iconUrl ? iconUrl(`minecraft:${itemFor(id.split(":")[1])}`) : null;
    const swatch = () => el("span", { class: "fawe-swatch", style: `background: rgb(${c.join(",")})` });
    const icon = url ? el("img", { src: url, alt: "", loading: "lazy", width: "16", height: "16" }) : null;
    if (icon) icon.addEventListener("error", () => icon.replaceWith(swatch()), { once: true });
    return el("li", {}, icon || swatch(),
    el("span", { class: "fawe-material", text: id.replace(/^minecraft:/, "") }), el("span", { class: "muted", text: count.toLocaleString() }));
  });
  const list = el("ol", { class: "fawe-materials" }, ...listed(30));
  parts.push(el("h4", { text: "用料清单" }), list);
  if (sorted.length > 30) {
    parts.push(el("button", { type: "button", class: "ghost small", text: `显示全部 ${sorted.length} 种`, onclick: (e) => {
      list.replaceChildren(...listed(sorted.length)); e.target.remove();
    } }));
  }
  parts.push(el("details", { class: "fawe-keys" }, el("summary", { text: "快捷键" }),
    el("dl", { class: "fawe-kv" }, ...SHORTCUTS.flatMap(([k, v]) => [el("dt", { text: k }), el("dd", { text: v })]))));
  return parts;
}
