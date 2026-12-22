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

let state = null;   // { size, blocks, names, skip, solid, group, original: { blocks, names } }

self.onmessage = async (event) => {
  const message = event.data;
  try {
    if (message.type === "parse") self.postMessage({ type: "parsed", info: await parse(message.buffer) });
    else if (message.type === "mesh") mesh(message);
    else if (message.type === "edit") self.postMessage({ type: "edited", ...edit(message.rules, message.properties) });
    else if (message.type === "pick") {
      self.postMessage({ type: "picked", id: message.id, click: !!message.click, hit: pick(message.from, message.dir) });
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
  state = { size: s.size, blocks, names: s.names, original: { blocks, names: s.names } };
  const entities = [];
  s.entities.slice(0, 5000).forEach((e, index) => {
    const pos = e.Pos;
    const data = e.Data && typeof e.Data === "object" ? e.Data : e;
    if (pos && pos.length === 3) {
      entities.push({ index, id: String(e.Id || e.id || ""), pos: [...pos], name: customName(data.CustomName) });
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
function mesh({ colors, skip, solid, group }) {
  if (!state) throw new Error("还没有读取文件");
  Object.assign(state, { skip, solid, group });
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
              for (const face of FACES) {
                const nx = x + face.d[0]; const ny = y + face.d[1]; const nz = z + face.d[2];
                if (nx >= 0 && ny >= 0 && nz >= 0 && nx < cw && ny < ch && nz < cl) {
                  const n = at(nx, ny, nz);
                  if (!skip[n] && (solid[n] || group[n] === group[b])) continue;
                }
                const list = parts[translucent ? 1 : 0];
                const r = Math.round(colors[b * 4] * face.shade);
                const g = Math.round(colors[b * 4 + 1] * face.shade);
                const bl = Math.round(colors[b * 4 + 2] * face.shade);
                for (const c of face.corners) {
                  list.push(Math.min(w, (x + c[0]) * step), Math.min(h, (y + c[1]) * step), Math.min(l, (z + c[2]) * step),
                    r, g, bl, colors[b * 4 + 3]);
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

// 顶点：x, y, z（uint16）、空位（uint16）、r, g, b, a（uint8）= 12 字节
function pack(parts) {
  const out = {};
  ["opaque", "translucent"].forEach((key, i) => {
    const list = parts[i];
    const vertices = list.length / 7;
    if (!vertices) { out[key] = { data: null, quads: 0 }; return; }
    const buffer = new ArrayBuffer(vertices * 12);
    const u16 = new Uint16Array(buffer);
    const u8 = new Uint8Array(buffer);
    for (let v = 0; v < vertices; v++) {
      u16[v * 6] = list[v * 7]; u16[v * 6 + 1] = list[v * 7 + 1]; u16[v * 6 + 2] = list[v * 7 + 2];
      u8[v * 12 + 8] = list[v * 7 + 3]; u8[v * 12 + 9] = list[v * 7 + 4]; u8[v * 12 + 10] = list[v * 7 + 5];
      u8[v * 12 + 11] = list[v * 7 + 6];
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
  for (let guard = 0; guard < w + h + l + 3; guard++) {
    const [x, y, z] = cell;
    if (x < 0 || y < 0 || z < 0 || x >= w || y >= h || z >= l) return null;
    const b = state.blocks[x + z * w + y * w * l];
    if (!state.skip[b]) return { pos: [x, y, z], index: b };
    const axis = tMax[0] < tMax[1] ? (tMax[0] < tMax[2] ? 0 : 2) : (tMax[1] < tMax[2] ? 1 : 2);
    cell[axis] += stepDir[axis];
    tMax[axis] += tDelta[axis];
  }
  return null;
}
