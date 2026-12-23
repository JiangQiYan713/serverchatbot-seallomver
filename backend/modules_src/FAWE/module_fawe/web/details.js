// module_FAWE 1.2：3D 预览里鼠标指向的实体、容器、告示牌等：它们的数据（JSON），有物品栏的画成格子
// （箱子、木桶、潜影盒、漏斗、发射器、熔炉、酿造台、展示框、盔甲架、运输矿车……）。
"use strict";
import { el } from "/assets/js/core.js";

const base = (id) => String(id || "").replace(/^minecraft:/, "").toLowerCase();

// 有固定格数的容器：[列数, 格数, 每格的名字]
const LAYOUTS = [
  [/^hopper$|hopper_minecart$/, 5, 5],
  [/^(dispenser|dropper|crafter)$/, 3, 9],
  [/^(furnace|blast_furnace|smoker)$|furnace_minecart$/, 3, 3, ["输入", "燃料", "产物"]],
  [/^brewing_stand$/, 5, 5, ["药水", "药水", "药水", "材料", "燃料"]],
  [/^chiseled_bookshelf$/, 3, 6],
  [/campfire$/, 4, 4],
  [/_shelf$/, 3, 3],
];

function textOf(raw) {
  if (raw === null || raw === undefined) return "";
  let value = raw;
  if (typeof raw === "string") {
    try { value = JSON.parse(raw); } catch { return raw; }
  }
  const walk = (v) => (typeof v === "string" ? v : Array.isArray(v) ? v.map(walk).join("")
    : v && typeof v === "object" ? (v.text ?? v.translate ?? "") + (v.extra ? walk(v.extra) : "") : String(v ?? ""));
  return walk(value);
}

function itemName(item) {
  const c = item.components || {};
  const tag = item.tag || {};
  return textOf(c["minecraft:custom_name"] || c["minecraft:item_name"] || (tag.display && tag.display.Name) || "");
}

function itemCount(item) {
  const n = item.count ?? item.Count ?? 1;
  return Number(n) || 1;
}

function itemId(item) { return String(item.id || item.Id || ""); }

function enchantments(item) {
  const c = item.components || {};
  const raw = c["minecraft:enchantments"] || (item.tag && (item.tag.Enchantments || item.tag.StoredEnchantments));
  if (!raw) return [];
  const levels = raw.levels || raw;
  if (Array.isArray(levels)) return levels.map((e) => `${base(e.id)} ${e.lvl ?? ""}`.trim());
  return Object.entries(levels).map(([k, v]) => `${base(k)} ${v}`);
}

function isItem(v) { return v && typeof v === "object" && !Array.isArray(v) && typeof (v.id || v.Id) === "string"; }

// 方块实体 / 实体的物品栏：[{ title, columns, slots: [物品 | null], labels }]
export function inventories(entry, id) {
  const data = entry && entry.Data && typeof entry.Data === "object" && !Array.isArray(entry.Data) ? entry.Data : entry || {};
  const name = base(id || entry.Id || entry.id);
  const out = [];
  if (Array.isArray(data.Items)) {
    const layout = LAYOUTS.find(([re]) => re.test(name));
    const slotted = data.Items.filter(isItem);
    const highest = slotted.reduce((m, it) => Math.max(m, Number(it.Slot ?? 0)), -1);
    const columns = layout ? layout[1] : 9;
    const count = layout ? layout[2] : Math.max(27, Math.ceil((highest + 1) / 9) * 9);
    const slots = new Array(Math.min(count, 256)).fill(null);
    let next = 0;
    for (const item of slotted) {
      const at = item.Slot !== undefined ? Number(item.Slot) & 0xff : next++;
      if (at < slots.length) slots[at] = item;
    }
    out.push({ title: "物品栏", columns, slots, labels: layout && layout[3] });
  }
  if (Array.isArray(data.Inventory)) {      // 村民、悦灵
    out.push({ title: "背包", columns: 8, slots: data.Inventory.filter(isItem).slice(0, 64) });
  }
  const single = [["Item", "物品"], ["item", "物品"], ["RecordItem", "唱片"], ["Book", "书"]]
    .filter(([key]) => isItem(data[key])).map(([key, title]) => ({ title, columns: 1, slots: [data[key]] }));
  out.push(...single);
  // 装备：旧格式 ArmorItems（脚、腿、胸、头）/ HandItems（主手、副手）；1.21.5+ equipment
  const equipment = [];
  const labels = [];
  if (data.equipment && typeof data.equipment === "object") {
    for (const [key, label] of [["head", "头"], ["chest", "胸"], ["legs", "腿"], ["feet", "脚"], ["mainhand", "主手"],
      ["offhand", "副手"], ["body", "身体"], ["saddle", "鞍"]]) {
      if (isItem(data.equipment[key])) { equipment.push(data.equipment[key]); labels.push(label); }
    }
  } else {
    const armor = Array.isArray(data.ArmorItems) ? data.ArmorItems : [];
    const hands = Array.isArray(data.HandItems) ? data.HandItems : [];
    [[armor[3], "头"], [armor[2], "胸"], [armor[1], "腿"], [armor[0], "脚"], [hands[0], "主手"], [hands[1], "副手"]]
      .forEach(([item, label]) => { if (isItem(item)) { equipment.push(item); labels.push(label); } });
  }
  if (equipment.length) out.push({ title: "装备", columns: equipment.length, slots: equipment, labels });
  return out;
}

// 告示牌的文字（1.20+ front_text / back_text；更早的 Text1–4）
export function signText(entry) {
  const data = entry && entry.Data && typeof entry.Data === "object" ? entry.Data : entry || {};
  const sides = [];
  for (const [key, title] of [["front_text", "正面"], ["back_text", "背面"]]) {
    const messages = data[key] && data[key].messages;
    if (Array.isArray(messages)) {
      const lines = messages.map(textOf);
      if (lines.some((l) => l)) sides.push({ title, lines });
    }
  }
  if (!sides.length && ["Text1", "Text2", "Text3", "Text4"].some((k) => data[k])) {
    sides.push({ title: "文字", lines: ["Text1", "Text2", "Text3", "Text4"].map((k) => textOf(data[k])) });
  }
  return sides;
}

function slotNode(item, iconUrl, label) {
  const cell = el("div", { class: "fawe-slot" + (item ? "" : " empty") });
  if (label) cell.title = label;
  if (!item) return cell;
  const id = itemId(item);
  const name = itemName(item);
  const enchants = enchantments(item);
  cell.title = [label, name || base(id), name ? base(id) : "", ...enchants].filter(Boolean).join("\n");
  const url = iconUrl ? iconUrl(id.includes(":") ? id : `minecraft:${id}`) : null;
  if (url) {
    const img = el("img", { src: url, alt: "", loading: "lazy", width: "32", height: "32" });
    img.addEventListener("error", () => img.replaceWith(el("span", { class: "fawe-slot-text", text: base(id).slice(0, 6) })), { once: true });
    cell.append(img);
  } else cell.append(el("span", { class: "fawe-slot-text", text: base(id).slice(0, 6) }));
  if (enchants.length) cell.classList.add("enchanted");
  const count = itemCount(item);
  if (count > 1) cell.append(el("span", { class: "fawe-slot-count", text: String(count) }));
  return cell;
}

export function inventoryNodes(entry, id, iconUrl) {
  return inventories(entry, id).map((inv) => el("div", { class: "fawe-inventory" },
    el("div", { class: "muted small", text: inv.title }),
    el("div", { class: "fawe-slots", style: `grid-template-columns: repeat(${inv.columns}, 34px)` },
      ...inv.slots.map((item, i) => slotNode(item, iconUrl, inv.labels && inv.labels[i])))));
}

export function signNodes(entry) {
  return signText(entry).map((side) => el("div", { class: "fawe-sign" },
    el("div", { class: "muted small", text: side.title }),
    ...side.lines.map((line) => el("div", { class: "fawe-sign-line", text: line || " " }))));
}

/** The popup's content: title, where, inventories / sign text, and (full) the whole JSON. */
export function detailNodes(details, iconUrl, { full = false, origin = [0, 0, 0] } = {}) {
  if (!details) return [];
  const isEntity = details.kind === "entity";
  const title = isEntity ? details.id : details.state;
  const pos = details.pos.map((v) => (Number.isInteger(v) ? v : Number(v).toFixed(2)));
  const rel = details.pos.map((v, i) => {
    const r = v - origin[i];
    return Number.isInteger(r) ? r : r.toFixed(2);
  });
  const nodes = [el("div", { class: "fawe-popup-title", text: String(title || "").replace(/^minecraft:/, "") }),
    el("div", { class: "muted small" }, el("span", { text: `${pos.join(", ")} · ` }), el("span", { text: "相对基准点" }),
      el("span", { text: ` ${rel.join(", ")}` }), details.biome ? el("span", { text: ` · ${details.biome.replace(/^minecraft:/, "")}` }) : null)];
  if (details.data) {
    const id = isEntity ? details.id : (details.data.Id || details.data.id || details.state);
    nodes.push(...inventoryNodes(details.data, id, iconUrl), ...signNodes(details.data));
    const json = JSON.stringify(details.data, null, 2);
    if (full) nodes.push(el("pre", { class: "fawe-json", text: json.length > 200_000 ? json.slice(0, 200_000) + "\n…" : json }));
    else {
      nodes.push(el("pre", { class: "fawe-json short", text: json.length > 600 ? json.slice(0, 600) + "\n…" : json }),
        el("div", { class: "muted small", text: "单击查看完整数据" }));
    }
  }
  return nodes;
}
