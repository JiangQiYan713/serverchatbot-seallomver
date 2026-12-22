// module_FAWE：在浏览器里解压（浏览器自带的 DecompressionStream）并读取 NBT，用于结构文件预览。
// 文件已经在后台上传时检查过（大小、嵌套、标签数）；这里仍然限制解压后的大小和嵌套，坏文件只会报错。
"use strict";

export const MAX_RAW = 512 * 1024 * 1024;

export async function gunzip(buffer, limit = MAX_RAW) {
  const stream = new Blob([buffer]).stream().pipeThrough(new DecompressionStream("gzip"));
  const reader = stream.getReader();
  const parts = [];
  let total = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.length;
    if (total > limit) {
      reader.cancel();
      throw new Error("解压后太大");
    }
    parts.push(value);
  }
  const out = new Uint8Array(total);
  let at = 0;
  for (const part of parts) { out.set(part, at); at += part.length; }
  return out;
}

// 读 NBT：复合标签 → 普通对象；字节数组 → Uint8Array（原数据的视图）；int 数组 → Int32Array；
// long 数组 → { longArray: 长度 }（预览用不到）。
export function readNbt(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const decoder = new TextDecoder("utf-8");
  let pos = 0;
  let tags = 0;
  const need = (n) => { if (n < 0 || pos + n > bytes.length) throw new Error("NBT 数据不完整"); };
  const u8 = () => { need(1); return view.getUint8(pos++); };
  const string = () => {
    need(2); const length = view.getUint16(pos); pos += 2;
    need(length); const text = decoder.decode(bytes.subarray(pos, pos + length)); pos += length;
    return text;
  };
  const count = (unit) => {
    need(4); const n = view.getInt32(pos); pos += 4;
    if (n < 0 || n * unit > bytes.length - pos) throw new Error("NBT 长度无效");
    return n;
  };
  function payload(type, depth) {
    if (++tags > 5_000_000 || depth > 64) throw new Error("NBT 太复杂");
    switch (type) {
      case 1: need(1); return view.getInt8(pos++);
      case 2: { need(2); const v = view.getInt16(pos); pos += 2; return v; }
      case 3: { need(4); const v = view.getInt32(pos); pos += 4; return v; }
      case 4: { need(8); const v = view.getBigInt64(pos); pos += 8; return Number(v); }
      case 5: { need(4); const v = view.getFloat32(pos); pos += 4; return v; }
      case 6: { need(8); const v = view.getFloat64(pos); pos += 8; return v; }
      case 7: { const n = count(1); const v = bytes.subarray(pos, pos + n); pos += n; return v; }
      case 8: return string();
      case 9: {
        const inner = u8(); const n = count(1); const list = new Array(n);
        for (let i = 0; i < n; i++) list[i] = payload(inner, depth + 1);
        return list;
      }
      case 10: {
        const object = {};
        for (;;) {
          const inner = u8();
          if (inner === 0) return object;
          const name = string();
          object[name] = payload(inner, depth + 1);
        }
      }
      case 11: {
        const n = count(4); const out = new Int32Array(n);
        for (let i = 0; i < n; i++) out[i] = view.getInt32(pos + i * 4);
        pos += n * 4; return out;
      }
      case 12: { const n = count(8); pos += n * 8; return { longArray: n }; }
      default: throw new Error(`未知的 NBT 类型 ${type}`);
    }
  }
  if (u8() !== 10) throw new Error("不是 NBT 结构文件");
  string();
  return payload(10, 0);
}

// 每格一个 varint，顺序 x + z * 宽 + y * 宽 * 长
export function decodeVarints(data, volume) {
  const out = new Uint32Array(volume);
  let pos = 0;
  for (let i = 0; i < volume; i++) {
    let value = 0; let shift = 0; let byte;
    do {
      if (pos >= data.length) throw new Error("方块数据不完整");
      byte = data[pos++];
      value |= (byte & 0x7f) << shift;
      shift += 7;
      if (shift > 28) throw new Error("方块数据无效");
    } while (byte & 0x80);
    out[i] = value;
  }
  return out;
}

// Sponge v1 / v2 / v3 的统一视图（MCEdit 旧格式：null）
export function schematic(root) {
  const body = root.Schematic && typeof root.Schematic === "object" && !ArrayBuffer.isView(root.Schematic) ? root.Schematic : root;
  const version = body.Version | 0;
  if (![1, 2, 3].includes(version)) return null;
  const size = [body.Width & 0xffff, body.Height & 0xffff, body.Length & 0xffff];
  const meta = body.Metadata || {};
  let palette; let data; let blockEntities; let biomePalette; let biomeData; let relative;
  if (version === 3) {
    const blocks = body.Blocks || {};
    palette = blocks.Palette || {}; data = blocks.Data; blockEntities = blocks.BlockEntities || [];
    biomePalette = (body.Biomes || {}).Palette || {}; biomeData = (body.Biomes || {}).Data;
    relative = body.Offset ? [...body.Offset] : [0, 0, 0];
  } else {
    palette = body.Palette || {}; data = body.BlockData;
    blockEntities = body[version === 2 ? "BlockEntities" : "TileEntities"] || [];
    biomePalette = body.BiomePalette || {}; biomeData = body.BiomeData;
    relative = "WEOffsetX" in meta ? [meta.WEOffsetX | 0, meta.WEOffsetY | 0, meta.WEOffsetZ | 0] : [0, 0, 0];
  }
  const names = [];
  for (const [state, index] of Object.entries(palette)) names[index] = state;
  const biomeNames = [];
  for (const [biome, index] of Object.entries(biomePalette)) biomeNames[index] = biome;
  // v3：每格一个生物群系；v1 / v2：每一列（x + z * 宽）
  const biomeCells = version === 3 ? size[0] * size[1] * size[2] : size[0] * size[2];
  return { version, dataVersion: body.DataVersion | 0, size, names, data, blockEntities,
    entities: Array.isArray(body.Entities) ? body.Entities : [], biomes: Object.keys(biomePalette),
    biomeNames, biomeData: biomeData instanceof Uint8Array ? biomeData : null, biomeCells,
    origin: relative.map((v) => -v), meta };
}
