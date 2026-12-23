// module_FAWE：结构预览的后台线程（Web Worker）。读文件、数方块、按 32³ 分块生成网格（只画露在外面的面），
// 还有鼠标指向的方块（射线逐格前进）。大结构按 step 取样（每 step³ 格取一格，画成 step 大小的方块）。
"use strict";
import { decodeVarints, gunzip, readNbt, schematic } from "./nbt.js";
import { applyBlockRules } from "./edit-rules.js";

const CHUNK = 32;
const MAX_FACES = 4_000_000;
const FULL_DETAIL = 8_000_000;     // 超过这么多格就取样
// 每个面：法线、亮度、四个角（相对方块的 0/1 坐标）
const FACES = [
  { d: [1, 0, 0], shade: 0.68, corners: [[1, 0, 0], [1, 1, 0], [1, 1, 1], [1, 0, 1]] },
  { d: [-1, 0, 0], shade: 0.68, corners: [[0, 0, 1], [0, 1, 1], [0, 1, 0], [0, 0, 0]] },
  { d: [0, 1, 0], shade: 1.0, corners: [[0, 1, 0], [0, 1, 1], [1, 1, 1], [1, 1, 0]] },
  { d: [0, -1, 0], shade: 0.5, corners: [[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]] },
  { d: [0, 0, 1], shade: 0.82, corners: [[1, 0, 1], [1, 1, 1], [0, 1, 1], [0, 0, 1]] },
  { d: [0, 0, -1], shade: 0.82, corners: [[0, 0, 0], [0, 1, 0], [1, 1, 0], [1, 0, 0]] },
];

let state = null;   // { size, blocks, names, skip, solid, group, original, blockEntities, entities, biomes }
// 每个面四个角的贴图坐标（u, v 各 0 / 1），和 FACES 的角一一对应
const UV = FACES.map((face, f) => face.corners.map((c) => {
  const [x, y, z] = c;
  const uv = [[1 - z, 1 - y], [z, 1 - y], [x, z], [x, 1 - z], [x, 1 - y], [1 - x, 1 - y]][f];
  return (uv[0] << 14) | (uv[1] << 15);
}));

self.onmessage = async (event) => {
  const message = event.data;
  try {
    if (message.type === "parse") self.postMessage({ type: "parsed", info: await parse(message.buffer) });
    else if (message.type === "mesh") mesh(message);
    else if (message.type === "edit") self.postMessage({ type: "edited", ...edit(message.rules, message.properties) });
    else if (message.type === "pick") {
      const hit = pick(message.from, message.dir);
      const entity = pickEntity(message.from, message.dir, hit);
      self.postMessage({ type: "picked", id: message.id, click: !!message.click, hit: entity ? null : hit, entity,
        details: message.details ? details(hit, entity) : null });
    }
  } catch (error) {
    self.postMessage({ type: "error", error: String(error && error.message || error) });
  }
};

async function parse(buffer) {
  const root = readNbt(await gunzip(buffer));
  const s = schematic(root);
  if (!s) throw new Error("旧格式（MCEdit）的结构文件不能预览");
  const [w, h, l] = s.size;
  const volume = w * h * l;
  if (!volume) throw new Error("结构的尺寸是 0");
  if (!(s.data instanceof Uint8Array)) throw new Error("结构文件没有方块数据");
  const blocks = decodeVarints(s.data, volume);
  const counts = new Float64Array(s.names.length);
  for (let i = 0; i < volume; i++) {
    const b = blocks[i];
    if (b >= counts.length) throw new Error("方块数据超出调色板");
    counts[b]++;
  }
  state = { size: s.size, blocks, names: s.names, original: { blocks, names: s.names }, blockEntities: new Map(),
    entities: [], biomes: null };
  // 方块实体（箱子、告示牌…）按格子找
  const [bw, , bl] = s.size;
  for (const be of s.blockEntities.slice(0, 200_000)) {
    const pos = be && be.Pos;
    if (!pos || pos.length !== 3) continue;
    const [x, y, z] = pos;
    if (x < 0 || y < 0 || z < 0 || x >= w || y >= h || z >= l) continue;
    state.blockEntities.set(x + z * bw + y * bw * bl, be);
  }
  const entities = [];
  s.entities.slice(0, 5000).forEach((e, index) => {
    const pos = e.Pos;
    const data = e.Data && typeof e.Data === "object" ? e.Data : e;
    if (pos && pos.length === 3) {
      entities.push({ index, id: String(e.Id || e.id || ""), pos: [...pos], name: customName(data.CustomName) });
      state.entities.push({ index, pos: [...pos], raw: e });
    }
  });
  // 生物群系：每种占多少格（v3 每格一个，v2 每列一个）
  let biomeCounts = [];
  if (s.biomeData && s.biomeNames.length) {
    try {
      const cells = decodeVarints(s.biomeData, s.biomeCells);
      const c = new Float64Array(s.biomeNames.length);
      for (let i = 0; i < cells.length; i++) if (cells[i] < c.length) c[cells[i]]++;
      biomeCounts = [...c];
      state.biomes = { cells, names: s.biomeNames, columns: s.version !== 3 };
    } catch { biomeCounts = []; }
  }
  return { version: s.version, dataVersion: s.dataVersion, size: s.size, names: s.names, counts: [...counts],
    origin: s.origin, entities, entityCount: s.entities.length, blockEntities: s.blockEntities.length, biomes: s.biomes,
    biomeNames: s.biomeNames, biomeCounts, biomeColumns: s.version !== 3, meta: plainMeta(s.meta) };
}

// 实体的自定义名字（JSON 文字或纯文字），只取文字部分
function customName(raw) {
  if (typeof raw !== "string" || !raw) return "";
  try {
    const value = JSON.parse(raw);
    const text = (v) => (typeof v === "string" ? v : Array.isArray(v) ? v.map(text).join("")
      : v && typeof v === "object" ? (v.text || "") + (v.extra ? text(v.extra) : "") : "");
    return text(value).slice(0, 80);
  } catch { return raw.slice(0, 80); }
}

// 编辑预览：从原文件重新应用全部规则（结果和后台保存的一样）
function edit(rules, properties) {
  if (!state) throw new Error("还没有读取文件");
  const result = applyBlockRules(state.original.names, state.original.blocks, state.size, rules || [], properties || null);
  state.blocks = result.blocks; state.names = result.names;
  const counts = new Float64Array(result.names.length);
  for (let i = 0; i < result.blocks.length; i++) counts[result.blocks[i]]++;
  return { names: result.names, counts: [...counts], matched: result.matched };
}

function plainMeta(meta) {
  const out = {};
  for (const key of ["Name", "Author", "Date", "FAWEVersion"]) if (meta[key] !== undefined) out[key] = meta[key];
  if (meta.WorldEdit && meta.WorldEdit.Version) out.WorldEdit = String(meta.WorldEdit.Version);
  return out;
}

// colors: RGBA 每个调色板编号一组；skip：不画（空气等）；solid：完整不透明（挡住旁边的面）；group：同类（水挨水不画中间的面）
// tiles：材质包渲染时每个调色板编号 6 个面的贴图编号（0 = 没有，用颜色）；faceColors：每个面的颜色（含染色）；
// biomeColors：显示生物群系时每种生物群系的颜色（和方块颜色混合）
function mesh({ colors, skip, solid, group, tiles = null, faceColors = null, biomeColors = null }) {
  if (!state) throw new Error("还没有读取文件");
  Object.assign(state, { skip, solid, group });
  const biomes = biomeColors && state.biomes ? state.biomes : null;
  const [w, h, l] = state.size;
  const volume = w * h * l;
  const step = volume <= FULL_DETAIL ? 1 : Math.ceil(Math.cbrt(volume / FULL_DETAIL));
  const cw = Math.ceil(w / step); const ch = Math.ceil(h / step); const cl = Math.ceil(l / step);
  const at = (cx, cy, cz) => state.blocks[cx * step + (cz * step) * w + (cy * step) * w * l];
  const chunks = [];
  let faces = 0;
  let truncated = false;
  outer:
  for (let by = 0; by < ch; by += CHUNK) {
    for (let bz = 0; bz < cl; bz += CHUNK) {
      for (let bx = 0; bx < cw; bx += CHUNK) {
        const parts = [[], []];   // opaque, translucent: [x, y, z, r, g, b, a] per vertex
        for (let y = by; y < Math.min(ch, by + CHUNK); y++) {
          for (let z = bz; z < Math.min(cl, bz + CHUNK); z++) {
            for (let x = bx; x < Math.min(cw, bx + CHUNK); x++) {
              const b = at(x, y, z);
              if (skip[b]) continue;
              const translucent = colors[b * 4 + 3] < 255;
              let tint = null;
              if (biomes) {
                const bx0 = Math.min(w - 1, x * step); const by0 = Math.min(h - 1, y * step); const bz0 = Math.min(l - 1, z * step);
                const cell = biomes.columns ? bx0 + bz0 * w : bx0 + bz0 * w + by0 * w * l;
                const id = biomes.cells[cell];
                if (id < biomes.names.length) tint = [biomeColors[id * 3], biomeColors[id * 3 + 1], biomeColors[id * 3 + 2]];
              }
              for (let f = 0; f < 6; f++) {
                const face = FACES[f];
                const nx = x + face.d[0]; const ny = y + face.d[1]; const nz = z + face.d[2];
                if (nx >= 0 && ny >= 0 && nz >= 0 && nx < cw && ny < ch && nz < cl) {
                  const n = at(nx, ny, nz);
                  if (!skip[n] && (solid[n] || group[n] === group[b])) continue;
                }
                const list = parts[translucent ? 1 : 0];
                const tile = tiles ? tiles[b * 6 + f] : 0;
                const source = tile && faceColors ? faceColors : colors;
                const at4 = tile && faceColors ? (b * 6 + f) * 4 : b * 4;
                let r = source[at4]; let g = source[at4 + 1]; let bl = source[at4 + 2];
                if (tint) { r = r * 0.45 + tint[0] * 0.55; g = g * 0.45 + tint[1] * 0.55; bl = bl * 0.45 + tint[2] * 0.55; }
                r = Math.round(r * face.shade); g = Math.round(g * face.shade); bl = Math.round(bl * face.shade);
                for (let k = 0; k < 4; k++) {
                  const c = face.corners[k];
                  list.push(Math.min(w, (x + c[0]) * step), Math.min(h, (y + c[1]) * step), Math.min(l, (z + c[2]) * step),
                    r, g, bl, colors[b * 4 + 3], tile ? tile | UV[f][k] : 0);
                }
                if (++faces >= MAX_FACES) { truncated = true; chunks.push(pack(parts)); break outer; }
              }
            }
          }
        }
        if (parts[0].length || parts[1].length) chunks.push(pack(parts));
      }
    }
  }
  const buffers = chunks.flatMap((c) => [c.opaque.data, c.translucent.data]).filter(Boolean);
  self.postMessage({ type: "meshes", chunks, faces, step, truncated }, buffers);
}

// 顶点：x, y, z（uint16）、贴图（uint16：编号 14 位 + u、v 各 1 位）、r, g, b, a（uint8）= 12 字节
function pack(parts) {
  const out = {};
  ["opaque", "translucent"].forEach((key, i) => {
    const list = parts[i];
    const vertices = list.length / 8;
    if (!vertices) { out[key] = { data: null, quads: 0 }; return; }
    const buffer = new ArrayBuffer(vertices * 12);
    const u16 = new Uint16Array(buffer);
    const u8 = new Uint8Array(buffer);
    for (let v = 0; v < vertices; v++) {
      const o = v * 8;
      u16[v * 6] = list[o]; u16[v * 6 + 1] = list[o + 1]; u16[v * 6 + 2] = list[o + 2]; u16[v * 6 + 3] = list[o + 7];
      u8[v * 12 + 8] = list[o + 3]; u8[v * 12 + 9] = list[o + 4]; u8[v * 12 + 10] = list[o + 5];
      u8[v * 12 + 11] = list[o + 6];
    }
    out[key] = { data: buffer, quads: vertices / 4 };
  });
  return out;
}

// 鼠标指向的方块：射线（结构自己的坐标）逐格前进，碰到第一个要画的方块
function pick(from, dir) {
  if (!state || !state.skip) return null;
  const [w, h, l] = state.size;
  // 先走到结构的外框上
  let tmin = 0; let tmax = Infinity;
  const size = [w, h, l];
  for (let i = 0; i < 3; i++) {
    if (Math.abs(dir[i]) < 1e-12) {
      if (from[i] < 0 || from[i] > size[i]) return null;
    } else {
      let t1 = (0 - from[i]) / dir[i]; let t2 = (size[i] - from[i]) / dir[i];
      if (t1 > t2) [t1, t2] = [t2, t1];
      tmin = Math.max(tmin, t1); tmax = Math.min(tmax, t2);
    }
  }
  if (tmin > tmax) return null;
  const p = from.map((v, i) => v + dir[i] * (tmin + 1e-6));
  const cell = p.map((v, i) => Math.min(size[i] - 1, Math.max(0, Math.floor(v))));
  const stepDir = dir.map((v) => (v > 0 ? 1 : -1));
  const next = cell.map((c, i) => (dir[i] > 0 ? c + 1 : c));
  const tMax = dir.map((v, i) => (Math.abs(v) < 1e-12 ? Infinity : tmin + (next[i] - p[i]) / v + 1e-6));
  const tDelta = dir.map((v) => (Math.abs(v) < 1e-12 ? Infinity : Math.abs(1 / v)));
  let tEnter = tmin;
  for (let guard = 0; guard < w + h + l + 3; guard++) {
    const [x, y, z] = cell;
    if (x < 0 || y < 0 || z < 0 || x >= w || y >= h || z >= l) return null;
    const cellIndex = x + z * w + y * w * l;
    const b = state.blocks[cellIndex];
    if (!state.skip[b]) {
      return { pos: [x, y, z], index: b, t: tEnter, biome: biomeAt(x, y, z), container: state.blockEntities.has(cellIndex) };
    }
    const axis = tMax[0] < tMax[1] ? (tMax[0] < tMax[2] ? 0 : 2) : (tMax[1] < tMax[2] ? 1 : 2);
    cell[axis] += stepDir[axis];
    tEnter = tMax[axis];
    tMax[axis] += tDelta[axis];
  }
  return null;
}

function biomeAt(x, y, z) {
  const b = state && state.biomes;
  if (!b) return "";
  const [w, , l] = state.size;
  const id = b.cells[b.columns ? x + z * w : x + z * w + y * w * l];
  return b.names[id] || "";
}

// 鼠标指向的实体：离射线 0.6 格以内、比方块近的最近一个
function pickEntity(from, dir, hit) {
  if (!state || !state.entities.length) return null;
  const limit = hit ? hit.t + 0.5 : Infinity;
  let best = null; let bestT = Infinity;
  for (const e of state.entities) {
    const p = [e.pos[0], e.pos[1] + 0.5, e.pos[2]];
    const rel = [p[0] - from[0], p[1] - from[1], p[2] - from[2]];
    const t = rel[0] * dir[0] + rel[1] * dir[1] + rel[2] * dir[2];
    if (t < 0 || t > limit) continue;
    const d = Math.hypot(rel[0] - dir[0] * t, rel[1] - dir[1] * t, rel[2] - dir[2] * t);
    if (d < 0.6 && t < bestT) { best = e; bestT = t; }
  }
  return best ? { index: best.index, pos: best.pos, id: String(best.raw.Id || best.raw.id || "") } : null;
}

// 弹窗显示的数据：NBT 转成普通 JSON（数组太长只留前面一段）
function plain(value, depth = 0) {
  if (depth > 24) return "…";
  if (ArrayBuffer.isView(value)) {
    const list = Array.from(value.slice(0, 64));
    return value.length > 64 ? [...list, `…（共 ${value.length} 个）`] : list;
  }
  if (Array.isArray(value)) {
    const list = value.slice(0, 200).map((v) => plain(v, depth + 1));
    return value.length > 200 ? [...list, `…（共 ${value.length} 个）`] : list;
  }
  if (value && typeof value === "object") {
    const out = {};
    for (const [k, v] of Object.entries(value)) out[k] = plain(v, depth + 1);
    return out;
  }
  return value;
}

function details(hit, entity) {
  if (entity) {
    const e = state.entities.find((x) => x.index === entity.index);
    return e ? { kind: "entity", id: entity.id, pos: entity.pos, data: plain(e.raw) } : null;
  }
  if (!hit) return null;
  const [w, , l] = state.size;
  const be = state.blockEntities.get(hit.pos[0] + hit.pos[2] * w + hit.pos[1] * w * l);
  return { kind: "block", state: state.names[hit.index] || "", pos: hit.pos, biome: hit.biome,
    data: be ? plain(be) : null };
}
