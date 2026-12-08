// 地图：把 dynmap 网页嵌在组件里（经本网页转发；页面在沙箱里运行，碰不到本站的登录信息）。
// 上方列出所有服务器，点击切换到那台服务器的地图；下方固定一栏是这台服务器上我能看到的
// Residence 领地（OP 看到全部），点“传送”让地图按领地的维度、位置和大小定位过去并选合适的缩放。
"use strict";
import { api, el } from "../core.js";

let lastServer = "";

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

function membersCell(members) {
  if (!members.length) return el("span", { class: "muted", text: "—" });
  if (members.length <= 2) return el("span", { text: members.join("、") });
  return el("span", { class: "res-members", tabindex: "0" },
    el("span", { text: `${members.slice(0, 2).join("、")} ` }),
    el("span", { class: "badge", text: `+${members.length - 2}` }),
    el("span", { class: "res-members-all", role: "tooltip" }, `全部 ${members.length} 人：`, members.join("、")));
}

function flagsCell(claim) {
  if (claim.mine) return el("span", { class: "badge owner", text: "领地主（全部权限）" });
  if (!claim.member) return el("span", { class: "muted", text: "—（管理员查看）" });
  if (!claim.flags.length) return el("span", { class: "muted", text: "成员（没有单独的权限）" });
  if (claim.flags.length <= 4) return el("span", { class: "small", text: claim.flags.join(" ") });
  return el("span", { class: "res-members small", tabindex: "0" }, `${claim.flags.slice(0, 4).join(" ")} `,
    el("span", { class: "badge", text: `+${claim.flags.length - 4}` }),
    el("span", { class: "res-members-all", role: "tooltip" }, claim.flags.join(" ")));
}

const DIMENSIONS = { normal: "主世界", nether: "下界", the_end: "末地", custom: "自定义" };

export function renderMap(data) {
  const box = el("div", { class: "map-widget" });
  const bar = el("div", { class: "chips map-servers", role: "tablist" });
  const frame = el("div", { class: "map-frame" });
  const notes = el("div", { class: "muted small" });
  const residences = el("div", { class: "map-residences" });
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

  async function listResidences(server) {
    if (!server.residence) { residences.hidden = true; return; }
    residences.hidden = false;
    residences.replaceChildren(el("p", { class: "muted small", text: "读取领地…" }));
    try {
      const result = await api("GET", `/api/map/residences?server=${encodeURIComponent(server.id)}`);
      if (current !== server) return;
      const head = el("div", { class: "row gap wrap res-head" }, el("strong", { text: result.all ? "全部领地" : "我的领地" }),
        el("span", { class: "muted small", text: `${result.total} 个${result.all ? "（管理员可以看到所有领地）" : "（我拥有的和我是成员的）"}` }));
      if (!result.residences.length) {
        residences.replaceChildren(head, el("p", { class: "muted small", text: "这台服务器上没有你能看到的领地。" }));
        return;
      }
      const table = el("table", { class: "res-table" },
        el("tr", {}, el("th", { text: "领地名" }), el("th", { text: "领地主" }), el("th", { text: "成员" }),
          el("th", { text: "我的权限" }), el("th", { text: "位置" }), el("th", {})),
        ...result.residences.map((claim) => el("tr", { class: claim.mine ? "mine" : "" },
          el("td", { text: claim.name }), el("td", { text: claim.owner }), el("td", {}, membersCell(claim.members)),
          el("td", {}, flagsCell(claim)),
          el("td", { class: "muted small nowrap", text: claim.min ? `${DIMENSIONS[claim.dimension] || claim.world} ${Math.round((claim.min.x + claim.max.x) / 2)}, ${Math.round((claim.min.z + claim.max.z) / 2)} · ${claim.max.x - claim.min.x + 1}×${claim.max.z - claim.min.z + 1}` : claim.world }),
          el("td", {}, el("button", { type: "button", class: "ghost small", text: "传送", disabled: server.embed && claim.min ? null : "",
            title: "在地图上定位到这个领地（不会在游戏里传送）", onclick: () => locate(server, claim) })))));
      residences.replaceChildren(head, table);
    } catch (error) {
      if (current === server) residences.replaceChildren(el("p", { class: "error small", text: `领地：${error.message}` }));
    }
  }

  function show(id) {
    const server = data.servers.find((s) => s.id === id) || data.servers[0];
    current = server || null;
    lastServer = server ? server.id : "";
    bar.replaceChildren(...data.servers.map((s) => el("button", { type: "button", role: "tab", "aria-selected": String(s === server),
      class: "chip" + (s === server ? " active" : ""), text: s.name, onclick: () => show(s.id) })));
    notes.replaceChildren();
    if (!server) { frame.replaceChildren(el("p", { class: "muted", text: "没有安装 dynmap 的服务器。" })); residences.hidden = true; return; }
    if (server.problem) frame.replaceChildren(el("p", { class: "error", text: server.problem }));
    else if (server.embed) load(server);
    else if (data.link) frame.replaceChildren(el("a", { href: data.link, target: "_blank", rel: "noopener noreferrer", text: "打开 dynmap 地图 ↗" }));
    if (server.addons.length) {
      notes.append(`联动插件：${server.addons.map((a) => `${a.name} ${a.version}${a.enabled ? "" : "（未启用）"}`).join("、")}`);
    }
    listResidences(server);
  }
  box.append(bar, frame, notes, residences);
  show(data.servers.some((s) => s.id === lastServer) ? lastServer : data.servers.length ? data.servers[0].id : "");
  return box;
}
