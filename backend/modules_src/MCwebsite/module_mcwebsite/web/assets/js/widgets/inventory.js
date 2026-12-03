// 背包组件：我的背包（玩家）与玩家背包（OP），图标来自原版材质 + 服务器资源包。
"use strict";
import { api, el, serverPicker } from "../core.js";

// -------------------------------------------------------------- inventory

const ARMOR_SLOTS = [[39, "头盔"], [38, "胸甲"], [37, "护腿"], [36, "靴子"]];
let tooltip = null;

let iconSet = "";

function iconUrl(item) {
  const query = new URLSearchParams({ id: item.id, set: iconSet });
  if (item.customModelData !== undefined) query.set("cmd", item.customModelData);
  if (item.itemModel) query.set("model", item.itemModel);
  if (item.color !== undefined) query.set("color", item.color);
  return "/api/icon?" + query;
}

function showTooltip(item, anchor) {
  if (!tooltip) {
    tooltip = el("div", { class: "item-tooltip", role: "tooltip" });
    document.body.append(tooltip);
  }
  const lines = [el("strong", { class: item.glint ? "enchanted" : "", text: item.label })];
  for (const name of item.enchantmentNames || []) lines.push(el("span", { class: "ench", text: name }));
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
  if (iconsReady) {
    const icon = el("img", { src: iconUrl(item), alt: item.label, loading: "lazy", draggable: "false" });
    icon.onerror = () => icon.replaceWith(fallback);
    cell.append(icon);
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
  cell.tabIndex = 0;
  cell.addEventListener("mouseenter", () => showTooltip(item, cell));
  cell.addEventListener("focus", () => showTooltip(item, cell));
  cell.addEventListener("mouseleave", hideTooltip);
  cell.addEventListener("blur", hideTooltip);
  return cell;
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
    el("p", { class: "muted", text: `${data.name} · ${source}` }), tabs, invPanel, enderPanel);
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

export function renderOwnInventory(data) {
  const result = el("div");
  let server = data.servers.length ? data.servers[0].id : "";
  const picker = serverPicker(data.servers, (value) => { server = value; loadInventory(result, data.name, server); }, server);
  loadInventory(result, data.name, server);
  return el("div", {}, picker ? el("div", { class: "row" }, el("span", { class: "muted", text: "服务器" }), picker) : null, result);
}

export function renderInventories(data) {
  const result = el("div");
  let server = data.servers.length ? data.servers[0].id : "";
  const input = el("input", { placeholder: "玩家名", maxlength: "32", list: "inv-online" });
  const datalist = el("datalist", { id: "inv-online" }, ...data.online.map((p) => el("option", { value: p.name })));
  const go = () => { if (input.value.trim()) loadInventory(result, input.value.trim(), server); };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  const picker = serverPicker(data.servers, (value) => { server = value; go(); }, server);
  const current = data.servers.find((s) => s.id === server);
  return el("div", {},
    el("div", { class: "row" }, input, datalist, picker, el("button", { type: "button", class: "nowrap", text: "查看", onclick: go })),
    data.online.length
      ? el("div", { class: "chips" }, ...data.online.map((p) => el("button", {
        type: "button", class: "chip", text: data.servers.length > 1 ? `${p.name} · ${(data.servers.find((s) => s.id === p.server) || {}).name || p.server}` : p.name,
        onclick: () => { input.value = p.name; server = p.server; if (picker) picker.value = p.server; go(); },
      })))
      : el("p", { class: "muted", text: "当前没有玩家在线；可以直接输入玩家名。" }),
    current && !current.openInv ? el("p", { class: "muted", text: `${current.name} 没有安装 OpenInv，只能查看在线玩家的背包。` }) : null,
    result);
}
