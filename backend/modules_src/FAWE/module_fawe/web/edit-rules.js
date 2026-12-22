// module_FAWE：编辑规则（和后台 edit.py 相同的规则），网页预览和后台保存的结果一致。
"use strict";

// minecraft: 补全、小写、方块状态按名字排序
export function normalizeState(text) {
  const clean = String(text || "").trim().toLowerCase().replace(/\s+/g, "");
  const at = clean.indexOf("[");
  let base = at < 0 ? clean : clean.slice(0, at);
  base = base.includes(":") ? base : `minecraft:${base}`;
  if (at < 0) return base;
  const pairs = clean.slice(at + 1).replace(/\]$/, "").split(",").filter(Boolean).sort();
  return pairs.length ? `${base}[${pairs.join(",")}]` : base;
}

export const baseOf = (state) => normalizeState(state).split("[")[0];
const propsOf = (state) => { const s = normalizeState(state); const at = s.indexOf("["); return at < 0 ? "" : s.slice(at + 1, -1); };

export const BLOCK_STATE = /^(?:[a-z0-9_.-]+:)?[a-z0-9_./-]+(?:\[[a-z0-9_]+=[a-z0-9_]+(?:,[a-z0-9_]+=[a-z0-9_]+)*\])?$/;
export const RESOURCE = /^(?:[a-z0-9_.-]+:)?[a-z0-9_./-]+$/;

export function ruleMatches(rule, state) {
  if (rule.from === "*") return true;
  const normal = normalizeState(state);
  const from = normalizeState(rule.from);
  return from.includes("[") ? normal === from : normal.split("[")[0] === from;
}

// properties：方块 → 它有的状态名（服务器的方块列表；null：不知道，全部保留）
export function ruleResult(rule, state, properties = null) {
  const to = normalizeState(rule.to);
  if (rule.keepState && !to.includes("[")) {
    let pairs = propsOf(state).split(",").filter(Boolean);
    if (properties) {
      const allowed = new Set(properties[to] || []);
      pairs = pairs.filter((p) => allowed.has(p.split("=")[0]));
    }
    return pairs.length ? `${to}[${pairs.join(",")}]` : to;
  }
  return to;
}

function rowsOf(size, box) {
  const [w, h, l] = size;
  const lo = box[0].map((v, i) => Math.max(0, Math.min(v, box[1][i])));
  const hi = box[0].map((v, i) => Math.min(size[i] - 1, Math.max(v, box[1][i])));
  if (lo.some((v, i) => v > hi[i])) return [];
  const rows = [];
  for (let y = lo[1]; y <= hi[1]; y++) for (let z = lo[2]; z <= hi[2]; z++) {
    rows.push([lo[0] + z * w + y * w * l, hi[0] + 1 + z * w + y * w * l]);
  }
  void h;
  return rows;
}

/**
 * 按顺序应用方块规则。names：调色板（编号 → 方块状态），blocks：每格的编号（Uint32Array，不改原数组）。
 * 返回 { names, blocks, matched: 每条规则改了多少格 }；没有范围的规则只改调色板。
 */
export function applyBlockRules(names, blocks, size, rules, properties = null) {
  let out = blocks;
  let copied = false;
  const states = names.slice();
  const matched = [];
  let counts = null;
  const lookup = new Map();
  states.forEach((s, i) => { if (s !== undefined && !lookup.has(normalizeState(s))) lookup.set(normalizeState(s), i); });
  for (const rule of rules) {
    const hits = [];
    states.forEach((s, i) => { if (s !== undefined && ruleMatches(rule, s)) hits.push(i); });
    if (!hits.length) { matched.push(0); continue; }
    if (!rule.box) {
      if (!counts || counts.length !== states.length) {
        counts = new Float64Array(states.length);
        for (let i = 0; i < out.length; i++) counts[out[i]]++;
      }
      matched.push(hits.reduce((sum, i) => sum + counts[i], 0));
      for (const i of hits) states[i] = ruleResult(rule, states[i], properties);
      lookup.clear();
      states.forEach((s, i) => { if (!lookup.has(normalizeState(s))) lookup.set(normalizeState(s), i); });
      continue;
    }
    const mapping = new Uint32Array(states.length + hits.length);
    for (let i = 0; i < mapping.length; i++) mapping[i] = i;
    for (const i of hits) {
      const target = normalizeState(ruleResult(rule, states[i], properties));
      if (!lookup.has(target)) { lookup.set(target, states.length); states.push(target); }
      mapping[i] = lookup.get(target);
    }
    if (!copied) { out = new Uint32Array(out); copied = true; }
    const isHit = new Uint8Array(states.length);
    for (const i of hits) isHit[i] = 1;
    let changed = 0;
    for (const [a, b] of rowsOf(size, rule.box)) {
      for (let p = a; p < b; p++) {
        const v = out[p];
        if (isHit[v]) { out[p] = mapping[v]; changed++; }
      }
    }
    matched.push(changed);
    counts = null;
  }
  return { names: states, blocks: out, matched };
}

/** 生物群系规则：只改调色板。 */
export function applyBiomeRules(names, rules) {
  const out = names.slice();
  for (const rule of rules) {
    const from = rule.from === "*" ? "*" : normalizeState(rule.from);
    out.forEach((name, i) => { if (from === "*" || String(name).toLowerCase() === from) out[i] = normalizeState(rule.to); });
  }
  return out;
}
