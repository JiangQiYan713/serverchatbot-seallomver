// 背包组件：我的背包（玩家）与玩家背包（OP），图标来自原版材质 + 服务器资源包（含插件生成的资源包）。
// 头颅显示它自己的皮肤；点潜影盒 / 收纳袋 / Slimefun 背包可以查看里面的物品。
"use strict";
import { api, el, me, openDialog, serverTabs } from "../core.js";

// -------------------------------------------------------------- inventory

const ARMOR_SLOTS = [[39, "头盔"], [38, "胸甲"], [37, "护腿"], [36, "靴子"]];
let tooltip = null;

let iconSet = "";

// Inventory size, like the game's GUI scale (1–4); "auto" = 2, smaller on narrow screens.
const SCALE_KEY = "mcweb-inventory-scale";
const SCALES = ["auto", "1", "2", "3", "4"];

function savedScale() {
  try {
    const value = localStorage.getItem(SCALE_KEY);
    return SCALES.includes(value) ? value : "auto";
  } catch { return "auto"; }
}

function applyScale(value) {
  if (value === "auto") document.documentElement.style.removeProperty("--inv-gui");
  else document.documentElement.style.setProperty("--inv-gui", value);
  // 2.12.0-beta.4：“自动”时格子随组件宽度缩小（组件最小 3 格宽也能放下整个背包）
  document.documentElement.classList.toggle("inv-auto", value === "auto");
}
applyScale(savedScale());

function scalePicker() {
  const box = el("div", { class: "inv-scale", role: "group", "aria-label": "背包尺寸" }, el("span", { class: "muted", text: "尺寸" }));
  const draw = () => {
    const current = savedScale();
    box.replaceChildren(box.firstChild, ...SCALES.map((value) => el("button", {
      type: "button", class: "tab" + (value === current ? " active" : ""), text: value === "auto" ? "自动" : value,
      title: value === "auto" ? "默认大小，组件或屏幕窄时自动缩小" : `和游戏里“界面尺寸 ${value}”一样大`,
      onclick: () => {
        try { localStorage.setItem(SCALE_KEY, value); } catch { /* private mode: only this page */ }
        applyScale(value);
        for (const other of document.querySelectorAll(".inv-scale")) other.dispatchEvent(new Event("redraw"));
      },
    })));
  };
  box.addEventListener("redraw", draw);
  draw();
  return box;
}

// Shulker box colours (the panel behind its contents).
const SHULKER = { white: "#e9ecec", orange: "#f07613", magenta: "#bd44b3", light_blue: "#3aafd9", yellow: "#f8c527",
  lime: "#70b919", pink: "#ed8dac", gray: "#3e4447", light_gray: "#8e8e86", cyan: "#158991", purple: "#792aac",
  blue: "#35399d", brown: "#724728", green: "#546d1b", red: "#a12722", black: "#141519" };

function bannerParam(layers) {
  return layers.map((layer) => `${layer.pattern}.${layer.color}`).join(",");
}

// plain: only the item id (the vanilla look), used when the custom model fails.
function iconUrl(item, plain = false) {
  if (item.skin && !plain) return "/api/icon?" + new URLSearchParams({ skin: item.skin });
  const query = new URLSearchParams({ id: item.id, set: iconSet });
  if (!plain) {
    if (item.customModelData !== undefined) query.set("cmd", item.customModelData);
    if (item.itemModel) query.set("model", item.itemModel);
    if (item.color !== undefined) query.set("color", item.color);
    if (item.banner && item.banner.layers.length) query.set("banner", bannerParam(item.banner.layers));
  }
  return "/api/icon?" + query;
}

// An <img> for an item: its own look, else the vanilla item, else the name.
function itemIcon(item, onFail) {
  const icon = el("img", { src: iconUrl(item), alt: item.label, loading: "lazy", draggable: "false" });
  let triedPlain = false;
  icon.onerror = () => {
    const custom = item.skin || item.customModelData !== undefined || item.itemModel || item.banner;
    if (custom && !triedPlain) {
      triedPlain = true;
      icon.src = iconUrl(item, true);
      return;
    }
    onFail(icon);
  };
  return icon;
}

function showTooltip(item, anchor) {
  if (!tooltip) tooltip = el("div", { class: "item-tooltip", role: "tooltip" });
  // An open window (Slimefun backpack, shulker box, a profile) is drawn above the page: the tooltip has to be
  // inside it. A profile with its own CSS (module_social) is a Shadow DOM inside the <dialog>, which
  // closest() cannot see past: look outside each shadow root too.
  let host = null;
  for (let node = anchor; node && !host; ) {
    host = node.closest("dialog");
    const root = node.getRootNode();
    node = root instanceof ShadowRoot ? root.host : null;
  }
  host = host || document.body;
  if (tooltip.parentNode !== host) host.append(tooltip);
  const lines = [el("strong", { class: item.glint ? "enchanted" : "", text: item.label })];
  for (const name of item.effectNames || []) lines.push(el("span", { class: "effect", text: name }));
  for (const name of item.enchantmentNames || []) {
    lines.push(el("span", { class: "ench" + (item.enchantmentsHidden ? " hidden-ench" : ""), text: name + (item.enchantmentsHidden ? "（游戏内隐藏）" : "") }));
  }
  if (item.headOwner) lines.push(el("span", { class: "muted", text: `头颅：${item.headOwner}` }));
  if (item.slimefun) lines.push(el("span", { class: "muted", text: `Slimefun：${item.slimefun}` }));
  if (hasContents(item)) lines.push(el("span", { class: "hint", text: "点击查看里面的物品" }));
  if (item.banner) {
    for (const layer of item.banner.layers) lines.push(el("span", { class: "ench", text: layer.label }));
    lines.push(el("span", { class: "hint", text: "点击查看配方" }));
  }
  for (const line of item.lore || []) lines.push(el("span", { class: "lore", text: line }));
  if (item.maxDamage) lines.push(el("span", { class: "muted", text: `耐久 ${item.maxDamage - (item.damage || 0)} / ${item.maxDamage}` }));
  lines.push(el("span", { class: "muted id", text: item.id + (item.customModelData !== undefined ? ` · CMD ${item.customModelData}` : "") }));
  tooltip.replaceChildren(...lines);
  tooltip.hidden = false;
  const box = anchor.getBoundingClientRect();
  const left = Math.min(window.innerWidth - tooltip.offsetWidth - 8, box.right + 6);
  const top = Math.min(window.innerHeight - tooltip.offsetHeight - 8, box.top);
  tooltip.style.left = `${Math.max(8, left)}px`;
  tooltip.style.top = `${Math.max(8, top)}px`;
}

function hideTooltip() {
  if (tooltip) tooltip.hidden = true;
}

let iconsReady = true;

function slot(item, extraClass, placeholder) {
  const cell = el("div", { class: "slot " + (extraClass || "") });
  if (!item) {
    if (placeholder) cell.append(el("span", { class: "slot-hint", text: placeholder }));
    return cell;
  }
  const fallback = el("span", { class: "slot-text", text: item.label.slice(0, 2) });
  if (iconsReady || item.skin) {
    const icon = itemIcon(item, (img) => { img.replaceWith(fallback); cell.classList.remove("glint"); });
    cell.append(icon);
    if (item.glint) {
      // The glint follows the item's outline, like in game.
      const shine = el("span", { class: "glint-layer", "aria-hidden": "true" });
      const follow = () => shine.style.setProperty("--mask", `url("${icon.currentSrc || icon.src}")`);
      icon.addEventListener("load", follow);
      follow();
      cell.append(shine);
    }
  } else {
    cell.append(fallback);  // textures are still downloading
  }
  if (item.glint) cell.classList.add("glint");
  if (item.count > 1) cell.append(el("span", { class: "count", text: String(item.count) }));
  if (item.maxDamage && item.damage) {
    const left = 1 - item.damage / item.maxDamage;
    const bar = el("span", { class: "durability" }, el("span", {}));
    bar.firstChild.style.width = `${Math.round(left * 100)}%`;
    bar.firstChild.style.background = `hsl(${Math.round(left * 120)} 80% 45%)`;
    cell.append(bar);
  }
  const open = hasContents(item) ? openContents : item.banner ? openBanner : null;
  if (open) {
    cell.classList.add("container");
    cell.addEventListener("click", () => { hideTooltip(); open(item); });
    cell.addEventListener("keydown", (event) => { if (event.key === "Enter") open(item); });
  }
  cell.tabIndex = 0;
  cell.addEventListener("mouseenter", () => showTooltip(item, cell));
  cell.addEventListener("focus", () => showTooltip(item, cell));
  cell.addEventListener("mouseleave", hideTooltip);
  cell.addEventListener("blur", hideTooltip);
  return cell;
}

function hasContents(item) {
  return Array.isArray(item.contents) || Boolean(item.backpack);
}

function openContents(item) {
  const { body } = openDialog(item.label, { wide: ["3", "4"].includes(savedScale()) });
  const backpack = item.backpack;
  const contents = backpack ? backpack.contents : item.contents;
  if (backpack && backpack.error) {
    body.append(el("p", { class: "muted", text: backpack.error }));
    return;
  }
  const bySlot = new Map((contents || []).map((entry) => [entry.slot, entry]));
  const isBundle = item.id.endsWith("bundle");
  const size = backpack ? backpack.size || 27 : isBundle ? Math.max(9, Math.ceil(bySlot.size / 9) * 9) : 27;
  const grid = el("div", { class: "main-inv" }, slotGrid(bySlot, 0, size));
  const colour = /minecraft:(\w+)_shulker_box/.exec(item.id);
  if (colour && SHULKER[colour[1]]) grid.style.setProperty("--container", SHULKER[colour[1]]);
  else if (item.id === "minecraft:shulker_box") grid.style.setProperty("--container", "#957895");
  body.append(el("div", { class: "inventory container-view" + (colour || item.id === "minecraft:shulker_box" ? " shulker" : "") },
    el("p", { class: "muted small", text: backpack ? `Slimefun 背包（${size} 格）` : isBundle ? `收纳袋（${bySlot.size} 种物品）` : "潜影盒" }),
    grid, !bySlot.size ? el("p", { class: "muted", text: "是空的。" }) : null));
}

// ------------------------------------------------------------- banner recipe

function recipeSlot(id, names, extra = {}) {
  if (!id) return el("div", { class: "slot" });
  const item = { id, label: names[id] || id.split(":")[1], ...extra };
  const cell = el("div", { class: "slot", title: item.label });
  cell.append(iconsReady ? itemIcon(item, (img) => img.replaceWith(el("span", { class: "slot-text", text: item.label.slice(0, 2) })))
    : el("span", { class: "slot-text", text: item.label.slice(0, 2) }));
  return cell;
}

function bannerAt(item, count) {
  return { id: item.id, label: item.label, banner: { ...item.banner, layers: item.banner.layers.slice(0, count) } };
}

function recipeStep(number, station, names, inputs, result, text) {
  return el("li", { class: "recipe-step" },
    el("div", { class: "recipe-title" }, el("span", { class: "badge", text: String(number) }), recipeSlot(station, names),
      el("span", { text })),
    el("div", { class: "recipe-row" }, inputs, el("span", { class: "recipe-arrow", text: "→" }), result));
}

function openBanner(item) {
  const { body } = openDialog(`${item.label} · 配方`);
  const { base, layers, names } = item.banner;
  const wool = `minecraft:${base}_wool`;
  const craft = el("div", { class: "craft-grid" },
    ...[wool, wool, wool, wool, wool, wool, null, "minecraft:stick", null].map((id) => recipeSlot(id, names)));
  const plainBanner = bannerAt(item, 0);
  const steps = [recipeStep(1, "minecraft:crafting_table", names, craft,
    recipeSlot(item.id, { [item.id]: item.label }, { banner: plainBanner.banner }), "工作台：6 个羊毛 + 1 根木棍")];
  layers.forEach((layer, index) => {
    const inputs = el("div", { class: "loom-inputs" },
      recipeSlot(item.id, { [item.id]: item.label }, { banner: bannerAt(item, index).banner }),
      recipeSlot(`minecraft:${layer.color}_dye`, names),
      layer.needs ? recipeSlot(layer.needs, names) : el("span", { class: "muted small", text: "（不需要图案）" }));
    steps.push(recipeStep(index + 2, "minecraft:loom", names, inputs,
      recipeSlot(item.id, { [item.id]: item.label }, { banner: bannerAt(item, index + 1).banner }), `织布机：${layer.label}`));
  });
  const big = el("div", { class: "banner-preview" });
  if (iconsReady) big.append(itemIcon(item, (img) => img.remove()));
  body.append(el("div", { class: "banner-recipe" }, big,
    el("ol", { class: "recipe-steps" }, ...steps),
    layers.length > 6 ? el("p", { class: "muted small", text: `这面旗帜有 ${layers.length} 层图案，织布机最多只能加 6 层，多出的只能用命令得到。` }) : null,
    !layers.length ? el("p", { class: "muted small", text: "没有图案的旗帜。" }) : null));
}

function slotGrid(bySlot, from, to, selected) {
  const grid = el("div", { class: "slots" });
  for (let i = from; i < to; i++) grid.append(slot(bySlot.get(i), i === selected ? "selected" : ""));
  return grid;
}

export function renderInventory(data) {
  const inventory = new Map(data.inventory.map((item) => [item.slot, item]));
  const ender = new Map(data.enderChest.map((item) => [item.slot, item]));
  const armor = el("div", { class: "armor" },
    ...ARMOR_SLOTS.map(([index, hint]) => slot(inventory.get(index), "", hint)),
    slot(inventory.get(40), "offhand", "副手"));
  const main = el("div", { class: "main-inv" },
    slotGrid(inventory, 9, 36), el("div", { class: "hotbar-gap" }), slotGrid(inventory, 0, 9, data.selectedSlot));
  const invPanel = el("div", { class: "inv-panel" }, armor, main);
  const enderPanel = el("div", { class: "inv-panel", hidden: "" }, el("div", { class: "main-inv" }, slotGrid(ender, 0, 27)));
  const tabs = el("div", { class: "tabs" });
  const tab = (text, panel) => el("button", {
    type: "button", class: "tab", text,
    onclick: (event) => {
      for (const b of tabs.children) b.classList.remove("active");
      event.target.classList.add("active");
      invPanel.hidden = panel !== invPanel;
      enderPanel.hidden = panel !== enderPanel;
    },
  });
  tabs.append(tab("背包", invPanel), tab("末影箱", enderPanel));
  tabs.firstChild.classList.add("active");
  const source = data.online ? "在线" : "离线（经 OpenInv 读取存档）";
  return el("div", { class: "inventory" },
    el("p", { class: "muted", text: `${data.name} · ${source}` }), el("div", { class: "inv-head" }, tabs, scalePicker()), invPanel, enderPanel);
}

export async function loadInventory(box, name, server, attempt = 0) {
  box.replaceChildren(el("p", { class: "muted", text: "读取背包…" }));
  try {
    const query = new URLSearchParams({ player: name });
    if (server) query.set("server", server);
    const data = await api("GET", "/api/inventory?" + query);
    if (!data.available) {
      box.replaceChildren(el("p", { class: "muted", text: `${data.server ? data.server.name + "：" : ""}${data.reason || "无法读取背包"}` }));
      return;
    }
    const assets = data.assets || {};
    iconsReady = assets.status === "就绪";
    iconSet = assets.key || "";
    const view = renderInventory(data);
    box.replaceChildren(view);
    if (assets.packs && assets.packs.length) {
      view.append(el("p", { class: "muted small", text: `物品材质：原版 + 资源包 ${assets.packs.join("、")}` }));
    }
    if (assets.status === "就绪" && assets.error) view.append(el("p", { class: "muted small", text: assets.error }));
    if (assets.status !== "就绪") {
      const text = assets.status === "失败"
        ? `物品材质准备失败：${assets.error}（暂时只显示物品名称）`
        : `${assets.status === "未开始" ? "正在准备物品材质" : assets.status}…（首次需要下载原版材质，完成后自动刷新）`;
      view.prepend(el("p", { class: "notice muted", text }));
      if (assets.status !== "失败" && attempt < 40) {
        setTimeout(() => { if (box.isConnected) loadInventory(box, name, server, attempt + 1); }, 6000);
      }
    }
  } catch (error) {
    box.replaceChildren(el("p", { class: "error", text: error.message }));
  }
}

// 服务器标签：列出全部服务器，没装 OpenInv 的变灰、不能选，也不会被默认选中；记住上次选的服务器。
// 为什么变灰只告诉这台服务器的 OP（运维提示），玩家只看到“暂不支持”。
function inventoryTabs(servers, onSelect, prefKey) {
  const ops = new Set(((me && me.opServers) || []).map((s) => s.id));
  const tabs = servers.map((s) => ({ ...s, disabled: s.openInv ? "" : ops.has(s.id)
    ? "这台服务器没有安装 OpenInv，不能读取背包" : "这台服务器暂不支持在网页查看背包" }));
  if (!tabs.some((s) => !s.disabled)) {
    const opHint = tabs.some((s) => ops.has(s.id));
    return { node: opHint
      ? el("p", { class: "error ops-warning", text: servers.length ? "已连接的服务器都没有安装 OpenInv，网页上读不到背包。" : "没有已连接的服务器。" })
      : el("p", { class: "muted", text: "暂时无法在网页查看背包。" }), current: () => null, select: () => {} };
  }
  return serverTabs(tabs, onSelect, { prefKey, label: "背包服务器" });
}

export function renderOwnInventory(data) {
  const result = el("div");
  const tabs = inventoryTabs(data.servers, (server) => loadInventory(result, data.name, server.id), "inventory.server");
  return el("div", {}, tabs.node, result);
}

export function renderInventories(data) {
  const result = el("div");
  const input = el("input", { placeholder: "玩家名", maxlength: "32", list: "inv-online" });
  const datalist = el("datalist", { id: "inv-online" }, ...data.online.map((p) => el("option", { value: p.name })));
  let tabs = null;
  const go = () => { const server = tabs.current(); if (input.value.trim() && server) loadInventory(result, input.value.trim(), server.id); };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  tabs = inventoryTabs(data.servers, () => go(), "inventories.server");
  const usable = new Set(data.servers.filter((s) => s.openInv).map((s) => s.id));
  const serverName = (id) => (data.servers.find((s) => s.id === id) || {}).name || id;
  return el("div", {},
    tabs.node,
    el("div", { class: "row" }, input, datalist, el("button", { type: "button", class: "nowrap", text: "查看", onclick: go })),
    data.online.length
      ? el("div", { class: "chips" }, ...data.online.map((p) => el("button", {
        type: "button", class: "chip" + (usable.has(p.server) ? "" : " unavailable"), disabled: usable.has(p.server) ? null : "",
        text: data.servers.length > 1 ? `${p.name} · ${serverName(p.server)}` : p.name,
        onclick: () => { input.value = p.name; if (tabs.current() && tabs.current().id === p.server) go(); else tabs.select(p.server); },
      })))
      : el("p", { class: "muted", text: "当前没有玩家在线；可以直接输入玩家名。" }),
    result);
}
