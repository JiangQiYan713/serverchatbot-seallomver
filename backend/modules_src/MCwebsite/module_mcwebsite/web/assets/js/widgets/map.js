// 地图：把 dynmap 网页嵌在组件里（经本网页转发；页面在沙箱里运行，碰不到本站的登录信息）。
// 上方列出所有服务器，点击切换到那台服务器的地图；下方固定一栏是这台服务器上我能看到的
// Residence 领地（OP 看到全部）：点地图上方的“领地”按钮在弹窗里列出（2.11.0-beta.3），点“传送”让地图按领地的
// 维度、位置和大小定位过去并选合适的缩放。
"use strict";
import { api, el, openDialog, serverTabs } from "../core.js";

// dynmap 的配置（每个世界的地图、缩放级数），经本站转发读取；读不到时用 dynmap 的默认值
const configs = new Map();
async function dynmapConfig(embed) {
  if (!configs.has(embed)) {
    configs.set(embed, fetch(`${embed}up/configuration`, { credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null)).catch(() => null));
  }
  return configs.get(embed);
}

// 让领地（加一点边距）正好放进地图：dynmap 在 zoom = mapzoomout 时 1 格 = 1 像素，每级放大一倍
function zoomFor(size, pixels, map) {
  const out = map && Number.isFinite(map.mapzoomout) ? map.mapzoomout : 6;
  const zin = map && Number.isFinite(map.mapzoomin) ? map.mapzoomin : 2;
  const zoom = out + Math.floor(Math.log2(Math.max(1, pixels) / (Math.max(16, size) * 1.5)));
  return Math.max(0, Math.min(out + zin, zoom));
}

// 多的只显示前几个，点“+n”在格子里展开全部、再点收起（2.11.0-beta.3：原来是悬停展开，展开后“+n”移开鼠标又收起，会来回跳）
function expandable(shown, all, count) {
  const rest = el("span", { class: "res-more", hidden: "" }, ...all);
  const toggle = el("button", { type: "button", class: "badge res-toggle", text: `+${count}`, "aria-expanded": "false" });
  toggle.onclick = () => {
    const open = rest.hidden;
    rest.hidden = !open;
    toggle.textContent = open ? "收起" : `+${count}`;
    toggle.setAttribute("aria-expanded", String(open));
  };
  return el("span", { class: "res-cell" }, ...shown, rest, toggle);
}

function membersCell(members) {
  if (!members.length) return el("span", { class: "muted", text: "—" });
  if (members.length <= 2) return el("span", { text: members.join("、") });
  return expandable([el("span", { text: `${members.slice(0, 2).join("、")} ` })],
    [`全部 ${members.length} 人：`, members.join("、")], members.length - 2);
}

// 权限：开启的绿色、关闭的红色（和游戏里一样）；2.12.0-beta.3 之前的插件只发开启的
const flagChip = (name, on) => el("span", { class: `res-flag ${on ? "on" : "off"}`, text: name, title: `${name}：${on ? "开启" : "关闭"}` });

function flagsCell(claim) {
  if (claim.mine) return el("span", { class: "badge owner", text: "领地主（全部权限）" });
  if (!claim.member) return el("span", { class: "muted", text: "—（管理员查看）" });
  const chips = [...claim.flags.map((f) => flagChip(f, true)), ...(claim.denied || []).map((f) => flagChip(f, false))];
  if (!chips.length) return el("span", { class: "muted", text: "成员（没有单独的权限）" });
  if (chips.length <= 4) return el("span", { class: "res-cell" }, ...chips);
  return expandable(chips.slice(0, 4), chips.slice(4), chips.length - 4);
}

const DIMENSIONS = { normal: "主世界", nether: "下界", the_end: "末地", custom: "自定义" };

export function renderMap(data) {
  const box = el("div", { class: "map-widget" });
  const frame = el("div", { class: "map-frame" });
  const notes = el("div", { class: "muted small" });
  const residenceButton = el("button", { type: "button", class: "ghost small", text: "领地", title: "列出这台服务器上我能看到的 Residence 领地，可以在地图上定位过去" });
  let current = null;

  function load(server, query = "") {
    frame.replaceChildren(el("iframe", {
      src: server.embed + query, title: `${server.name} 的 dynmap 地图`, loading: "lazy",
      sandbox: "allow-scripts allow-popups allow-popups-to-escape-sandbox", referrerpolicy: "no-referrer",
    }));
  }

  async function locate(server, claim) {
    if (!server.embed || !claim.min || !claim.max) return;
    const x = Math.round((claim.min.x + claim.max.x) / 2), z = Math.round((claim.min.z + claim.max.z) / 2);
    const y = Math.round((claim.min.y + claim.max.y) / 2);
    const size = Math.max(claim.max.x - claim.min.x, claim.max.z - claim.min.z) + 1;
    const config = await dynmapConfig(server.embed);
    const world = config && (config.worlds || []).find((w) => w.name === claim.world);
    const map = world && world.maps && world.maps[0];
    const rect = frame.getBoundingClientRect();
    const params = new URLSearchParams({ worldname: claim.world, ...(map ? { mapname: map.name } : {}),
      zoom: String(zoomFor(size, Math.min(rect.width, rect.height), map)), x: String(x), y: String(y), z: String(z) });
    load(server, `?${params}`);
  }

  // 领地列表在弹窗里（2.11.0-beta.3）；点“传送”关掉弹窗，地图定位过去
  async function openResidences(server) {
    const view = openDialog(`${server.name} 的领地`, { wide: "xl" });
    const box = el("div", { class: "map-residences" }, el("p", { class: "muted small", text: "读取领地…" }));
    view.body.append(box);
    try {
      const result = await api("GET", `/api/map/residences?server=${encodeURIComponent(server.id)}`);
      const head = el("div", { class: "row gap wrap res-head" }, el("strong", { text: result.all ? "全部领地" : "我的领地" }),
        el("span", { class: "muted small", text: `${result.total} 个${result.all ? "（管理员可以看到所有领地）" : "（我拥有的和我是成员的）"}` }));
      if (!result.residences.length) {
        box.replaceChildren(head, el("p", { class: "muted small", text: "这台服务器上没有你能看到的领地。" }));
        return;
      }
      // 手机上每行变成一块卡片（data-label 是列名），不用横向滚动
      const cell = (label, attrs, ...children) => el("td", attrs, el("span", { class: "res-label", text: label }),
        el("div", { class: "res-value" }, ...children));
      const table = el("table", { class: "res-table" },
        el("tr", {}, el("th", { text: "领地名" }), el("th", { text: "领地主" }), el("th", { text: "成员" }),
          el("th", { text: "我的权限" }), el("th", { text: "位置" }), el("th", {})),
        ...result.residences.map((claim) => el("tr", { class: claim.mine ? "mine" : "" },
          cell("领地名", { class: "res-name" }, claim.name), cell("领地主", {}, claim.owner),
          cell("成员", {}, membersCell(claim.members)),
          cell("我的权限", {}, flagsCell(claim)),
          cell("位置", { class: "muted small res-where" }, ...(claim.min ? [
            el("span", { text: `${DIMENSIONS[claim.dimension] || claim.world} ${Math.round((claim.min.x + claim.max.x) / 2)}, ${Math.round((claim.min.z + claim.max.z) / 2)}` }),
            el("span", { text: `${claim.max.x - claim.min.x + 1}×${claim.max.z - claim.min.z + 1}` })] : [el("span", { text: claim.world })])),
          el("td", { class: "res-go" }, el("button", { type: "button", class: "ghost small", text: "传送", disabled: server.embed && claim.min ? null : "",
            title: "在地图上定位到这个领地（不会在游戏里传送）", onclick: () => { view.close(); locate(server, claim); } })))));
      box.replaceChildren(head, el("div", { class: "res-scroll" }, table));
    } catch (error) {
      box.replaceChildren(el("p", { class: "error small", text: `领地：${error.message}` }));
    }
  }

  function show(server) {
    current = server;
    notes.replaceChildren();
    if (server.problem) frame.replaceChildren(el("p", { class: "error", text: server.problem }));
    else if (server.unavailable) frame.replaceChildren(el("p", { class: "muted", text: "这台服务器的地图暂时不可用。" }));
    else if (server.embed) load(server);
    else if (data.link) frame.replaceChildren(el("a", { href: data.link, target: "_blank", rel: "noopener noreferrer", text: "打开 dynmap 地图 ↗" }));
    if (server.addons.length) {
      notes.append(`联动插件：${server.addons.map((a) => `${a.name} ${a.version}${a.enabled ? "" : "（未启用）"}`).join("、")}`);
    }
    if (server.address) {   // 2.11.0-beta.5：后台访问 dynmap 用的地址（一般是内网地址），只发给本服 OP / owner
      notes.append(el("div", { class: "map-address muted" }, "dynmap 地址（只有本服 OP 看得到）：",
        el("a", { href: server.address + "/", target: "_blank", rel: "noopener noreferrer", text: server.address })));
    }
    residenceButton.hidden = !server.residence;
    residenceButton.onclick = () => openResidences(server);
  }
  if (!data.servers.length) {
    // 没有服务器装 dynmap：组件照常显示；原因只告诉 OP（运维提示），玩家只看到暂时没有地图
    box.append(data.opsHints
      ? el("p", { class: "error ops-warning", text: "没有已连接的服务器安装 dynmap：在要显示地图的服务器上安装 dynmap 后，这里会自动出现地图。" })
      : el("p", { class: "muted", text: "暂时没有可以查看的地图。" }));
    return box;
  }
  const tabs = serverTabs(data.servers, show, { prefKey: "map.server", label: "地图服务器" });
  tabs.node.classList.add("map-servers");
  box.append(el("div", { class: "row gap map-bar" }, tabs.node, residenceButton), frame, notes);
  return box;
}
