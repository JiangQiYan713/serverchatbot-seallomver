// module_FAWE 的网页组件：结构文件库（自己的 FAWE 结构文件：上传、下载、删除、3D 预览；owner 可以看所有玩家的库）、
// 结构文件管理（OP / owner：各服务器的 FAWE 设置和限额、网页上传限额、可疑上传的安全提醒）。
"use strict";
import * as core from "/assets/js/core.js";
import { api, el, serverTabs, size as fileSize, time } from "/assets/js/core.js";
import { openViewer } from "./viewer.js";

const confirmDialog = core.confirmDialog || ((title, text) => Promise.resolve(window.confirm(text)));
const BASE = "/api/ext/fawe/";
const call = (method, path, body) => api(method, BASE + path, body);

if (!document.getElementById("fawe-css")) {
  const link = el("link", { rel: "stylesheet", href: "/ext/fawe/fawe.css", id: "fawe-css" });
  const user = document.getElementById("user-css");
  if (user) user.before(link); else document.head.append(link);
}

const kb = (value) => (value < 0 ? "不限" : value >= 1000 ? `${(value / 1000).toFixed(value % 1000 ? 1 : 0)} MB` : `${value} kB`);
const files = (value) => (value < 0 ? "不限" : `${value} 个`);
const stricter = (a, b) => (a < 0 ? b : b < 0 ? a : Math.min(a, b));

function query(params) {
  return new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "")).toString();
}

// 下载文件（带进度）
async function download(url, onProgress) {
  const response = await fetch(url, { credentials: "same-origin", headers: { "X-Requested-With": "mcweb" } });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || `请求失败（${response.status}）`);
  }
  const total = Number(response.headers.get("Content-Length")) || 0;
  if (!response.body || !total) { onProgress(null); return response.arrayBuffer(); }
  const reader = response.body.getReader();
  const out = new Uint8Array(total);
  let at = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    out.set(value, at); at += value.length;
    onProgress(at / total);
  }
  return out.buffer;
}

async function iconUrlFor(server) {
  const icons = await call("GET", "icons?" + query({ server })).catch(() => ({}));
  if (!icons.key) return null;
  return (item) => "/api/icon?" + query({ id: item, set: icons.key });
}

// ------------------------------------------------------------------ 结构文件库

function renderFiles(data) {
  const box = el("div", { class: "fawe-files" });
  const servers = data.servers.filter((s) => s.supported && s.fawe);
  if (!servers.length) {
    const reasons = data.servers.map((s) => `${s.name}：${!s.fawe ? "没有安装 FastAsyncWorldEdit" : "插件版本过旧（需要 2.12.0-beta.9+）"}`);
    box.append(el("p", { class: "muted", text: "没有可以使用结构文件库的服务器。" }),
      ...reasons.map((r) => el("p", { class: "muted small", text: r })));
    return box;
  }
  const content = el("div", { class: "fawe-library" });
  let current = null;
  let owner = "";
  const ownerPick = el("select", { "aria-label": "文件库", hidden: data.owner ? null : "" });
  ownerPick.addEventListener("change", () => { owner = ownerPick.value; load(); });
  const tabs = serverTabs(servers.map((s) => ({ id: s.id, name: s.name })), (server) => {
    current = servers.find((s) => s.id === server.id);
    owner = "";
    if (data.owner) fillOwners();
    load();
  }, { prefKey: "fawe.server", label: "服务器" });
  box.append(el("div", { class: "row gap wrap" }, tabs.node, ownerPick), content);

  async function fillOwners() {
    ownerPick.replaceChildren(el("option", { value: "", text: "我的文件库" }));
    try {
      const result = await call("GET", "libraries?" + query({ server: current.id }));
      ownerPick.append(el("option", { value: "shared", text: `公共文件夹（${fileSize(result.shared.bytes)}）` }),
        ...result.owners.sort((a, b) => (a.name || a.owner).localeCompare(b.name || b.owner)).map((o) => el("option", {
          value: o.owner, text: `${o.name || o.owner}（${o.usage.files} 个，${fileSize(o.usage.bytes)}）` })));
    } catch (error) { ownerPick.append(el("option", { disabled: "", text: error.message })); }
  }

  async function load() {
    content.replaceChildren(el("p", { class: "muted", text: "读取文件库…" }));
    try {
      const library = await call("GET", "library?" + query({ server: current.id, owner }));
      content.replaceChildren(libraryView(library));
    } catch (error) { content.replaceChildren(el("p", { class: "error", text: error.message })); }
  }

  function libraryView(library) {
    const can = library.abilities;
    const limit = { sizeKb: stricter(library.faweLimit.sizeKb, library.webQuota.sizeKb), files: stricter(library.faweLimit.files, library.webQuota.files) };
    const usedKb = library.usage.bytes / 1000;
    const parts = [];
    if (!library.shared) {
      const percent = limit.sizeKb > 0 ? Math.min(100, usedKb / limit.sizeKb * 100) : 0;
      parts.push(el("div", { class: "fawe-quota" },
        el("div", { class: "progress-track" }, el("div", { class: "progress-bar" + (percent > 90 ? " danger" : ""), style: `width: ${percent}%` })),
        el("span", { class: "small", text: `已用 ${fileSize(library.usage.bytes)} / ${kb(limit.sizeKb)} · ${library.usage.files} / ${files(limit.files)}` }),
        el("span", { class: "muted small", title: "取网页限额和 FAWE 限额里更严的一个",
          text: `网页限额 ${kb(library.webQuota.sizeKb)}、${files(library.webQuota.files)}；FAWE 限额 ${kb(library.faweLimit.sizeKb)}、${files(library.faweLimit.files)}` +
            (library.faweLimitSource === "default" ? "（离线时按 default 组）" : "") }),
      ));
    }
    if (can.source === "remembered") parts.push(el("p", { class: "muted small", text: "你现在不在这台服务器上：按上次在线时的 FAWE 权限显示。" }));
    if (!library.own) parts.push(el("p", { class: "muted small", text: library.shared ? "公共文件夹（schematics 目录本身的文件）" : `${library.name} 的文件库` }));
    const table = el("table", { class: "fawe-table" }, el("tr", {}, el("th", { text: "文件" }), el("th", { text: "大小" }),
      el("th", { text: "修改时间" }), el("th", {})),
    ...library.files.map((file) => el("tr", {}, el("td", { class: "fawe-name", text: file.name }),
      el("td", { class: "nowrap", text: fileSize(file.size) }), el("td", { class: "nowrap muted small", text: time(file.modified) }),
      el("td", { class: "fawe-actions" },
        el("button", { type: "button", class: "ghost small", text: current.edit && (can.upload || library.shared) ? "预览 / 编辑" : "预览",
          onclick: () => preview(library, file) }),
        el("a", { class: "button ghost small", text: "下载",
          href: BASE + "file?" + query({ server: current.id, owner, name: file.name, download: 1 }) }),
        can.delete ? el("button", { type: "button", class: "ghost small danger", text: "删除", onclick: async () => {
          if (!(await confirmDialog("删除结构文件", `删除 ${file.name}？删除后不能恢复。`, { ok: "删除", danger: true }))) return;
          try { await call("DELETE", "file?" + query({ server: current.id, owner, name: file.name })); load(); }
          catch (error) { message.textContent = error.message; }
        } }) : null))));
    const message = el("p", { class: "error small", role: "alert" });
    parts.push(library.files.length ? table : el("p", { class: "muted", text: "这个文件库还没有结构文件。" }));
    if (can.upload && !library.shared) parts.push(uploader(message));
    parts.push(message);
    return el("div", {}, ...parts);
  }

  function uploader(message) {
    const input = el("input", { type: "file", accept: ".schem,.schematic", multiple: "", hidden: "" });
    const overwrite = el("input", { type: "checkbox" });
    const progress = el("span", { class: "muted small", role: "status" });
    const bar = el("div", { class: "progress-bar", style: "width: 0%" });
    const track = el("div", { class: "progress-track fawe-upload-track", hidden: "" }, bar);
    const zone = el("div", { class: "fawe-drop" },
      el("button", { type: "button", text: "上传结构文件", onclick: () => input.click() }),
      el("span", { class: "muted small", text: `拖到这里也可以 · .schem / .schematic，单个最大 ${fileSize(data.maxFile)}` }),
      el("label", { class: "check small" }, overwrite, el("span", { text: "覆盖同名文件" })), input, track, progress);
    // 1.2：上传后在后台检查，这里跟着显示解压进度
    const follow = async (job, file) => {
      for (;;) {
        await new Promise((r) => setTimeout(r, 400));
        const answer = await call("GET", "job?" + query({ id: job }));
        if (answer.state === "done") return answer.result;
        if (answer.state === "error") throw new Error(answer.error);
        const share = answer.total ? Math.min(1, answer.read / answer.total) : 0;
        bar.style.width = `${Math.round(share * 100)}%`;
        progress.replaceChildren(el("span", { text: answer.state === "inflate" ? "解压" : answer.state === "check" ? "检查" : "保存" }),
          el("span", { text: ` ${file.name} · ${Math.round(share * 100)}% · ` }),
          el("span", { text: "已解压" }), el("span", { text: ` ${fileSize(answer.inflated)}` }));
      }
    };
    const send = async (list) => {
      message.textContent = "";
      for (const file of list) {
        if (file.size > data.maxFile) { message.textContent = `${file.name} 超过 ${fileSize(data.maxFile)}`; continue; }
        progress.textContent = `上传 ${file.name}…`;
        bar.style.width = "0%"; track.hidden = false;
        try {
          const response = await fetch(BASE + "upload?" + query({ server: current.id, owner, overwrite: overwrite.checked ? 1 : "", job: 1 }), {
            method: "POST", credentials: "same-origin", body: file,
            headers: { "X-Requested-With": "mcweb", "Content-Type": "application/octet-stream", "X-File-Name": encodeURIComponent(file.name) } });
          const started = await response.json().catch(() => ({}));
          if (!response.ok) throw new Error(started.error || `上传失败（${response.status}）`);
          const result = started.job ? await follow(started.job, file) : started;
          track.hidden = true;
          const notes = [...(result.report.danger || []), ...(result.report.notes || [])];
          progress.textContent = `已上传 ${result.name}` + (notes.length ? `（${notes.join("；")}）` : "");
        } catch (error) {
          message.textContent = `${file.name}：${error.message}`;
          progress.textContent = ""; track.hidden = true;
        }
      }
      if (!message.textContent) load();
    };
    input.addEventListener("change", () => send([...input.files]));
    zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
    zone.addEventListener("dragleave", () => zone.classList.remove("over"));
    zone.addEventListener("drop", (e) => { e.preventDefault(); zone.classList.remove("over"); send([...e.dataTransfer.files]); });
    return zone;
  }

  async function preview(library, file) {
    const server = current.id;
    const params = { server, owner, name: file.name };
    const [iconUrl, info] = await Promise.all([iconUrlFor(server), call("GET", "info?" + query(params)).catch(() => null)]);
    const report = info && info.report && !info.report.error ? info.report : null;
    if (info && info.report && info.report.error) {
      openViewerError(file.name, info.report.error);
      return;
    }
    if (report && !report.preview) {
      openViewerError(file.name, report.notes.join("；") || "这个文件不能预览");
      return;
    }
    // 编辑（插件 2.12.0-beta.10+）：存回同一个文件库；公共文件夹的文件存到自己的文件库
    const canEdit = current.edit && (library.abilities.upload || library.shared) && report && report.preview;
    const editor = canEdit ? {
      fileName: file.name,
      saveTo: library.shared ? "我的文件库" : library.own ? "我的文件库" : `${library.name} 的文件库`,
      registry: () => call("GET", "registry?" + query({ server })),
      save: async (plan, saveAs, overwrite) => {
        const result = await call("POST", "edit?" + query(params), { plan, saveAs, overwrite });
        load();
        return result;
      },
    } : null;
    // 1.2：用这台服务器的版本和材质包画方块（后台读材质，可以取消）
    const textures = {
      start: async (blocks) => (await call("POST", "textures?" + query({ server }), { blocks })).job,
      poll: (job) => call("GET", "job?" + query({ id: job })),
      cancel: (job) => { call("DELETE", "job?" + query({ id: job })).catch(() => {}); },
    };
    openViewer({ title: `${file.name} · ${current.name}${library.own ? "" : ` · ${library.name || "公共文件夹"}`}`,
      load: (onProgress) => download(BASE + "file?" + query(params), onProgress), iconUrl, report, editor, textures });
  }
  return box;
}

function openViewerError(title, text) {
  const view = core.openDialog(title);
  view.body.append(el("p", { class: "error", text }));
}

// ------------------------------------------------------------------ 结构文件管理

// 1.3.0-beta.3：分成子标签（各服务器 / 上传限额 / 安全提醒 / 上传锁定 / 上传检查）；每台服务器先显示一行概述，点开看说明
function renderAdmin(data, { reload }) {
  const unseen = (data.alerts || []).filter((a) => !a.seen).length;
  const panels = [
    ["servers", "各服务器", () => serverView(data)],
    ["quotas", "上传限额", () => quotaView(data, reload)],
    ["alerts", unseen ? `安全提醒（${unseen}）` : "安全提醒", () => alertView(data)],
    ["locks", (data.locks || []).length ? `上传锁定（${data.locks.length}）` : "上传锁定", () => lockView(data)],
    ["rules", "上传检查", () => rulesView(data)],
  ];
  const body = el("div", { class: "fawe-admin-panel" });
  const tabs = el("div", { class: "tabs fawe-admin-tabs", role: "tablist", "aria-label": "结构文件管理" });
  const show = (key) => {
    for (const button of tabs.children) {
      const on = button.dataset.key === key;
      button.classList.toggle("active", on);
      button.setAttribute("aria-selected", String(on));
    }
    body.replaceChildren(panels.find((p) => p[0] === key)[2]());
    show.current = key;
  };
  tabs.append(...panels.map(([key, text]) => el("button", { type: "button", class: "tab", role: "tab", "data-key": key, text, onclick: () => show(key) })));
  show(sessionStorage.getItem("fawe-admin-tab") && panels.some((p) => p[0] === sessionStorage.getItem("fawe-admin-tab"))
    ? sessionStorage.getItem("fawe-admin-tab") : "servers");
  tabs.addEventListener("click", () => { try { sessionStorage.setItem("fawe-admin-tab", show.current); } catch { /* private mode */ } });
  return el("div", { class: "fawe-admin" }, tabs, body);
}

function serverView(data) {
  const status = el("div", { class: "fawe-status-list" });
  if (!data.servers.length) status.append(el("p", { class: "muted small", text: "你不是任何服务器的 OP。" }));
  for (const server of data.servers) {
    const line = el("span", { class: "muted small fawe-server-line", text: "读取中…" });
    const detail = el("div", { class: "fawe-server-detail" });
    const row = el("details", { class: "fawe-server" }, el("summary", {}, el("strong", { text: server.name }), line), detail);
    status.append(row);
    if (!server.fawe || !server.supported) {
      line.textContent = !server.fawe ? (server.worldedit ? "只装了 WorldEdit" : "没有 FAWE") : "插件过旧";
      line.className = "error small fawe-server-line";
      detail.append(el("p", { class: "muted small", text: !server.fawe
        ? (server.worldedit ? "只装了 WorldEdit：结构文件库需要 FastAsyncWorldEdit。" : "没有安装 FastAsyncWorldEdit。")
        : "插件版本过旧（需要 2.12.0-beta.9+）。" }));
      continue;
    }
    call("GET", "status?" + query({ server: server.id })).then(({ info }) => {
      const guard = info.protection || {};
      const problems = [!info.perPlayer ? "没有独立文件夹" : "", guard.regionRestrictions === false ? "领地限制关" : ""].filter(Boolean);
      line.textContent = `FAWE ${info.version} · ${problems.length ? problems.join(" · ") : "正常"}`;
      line.className = `${problems.length ? "error" : "muted"} small fawe-server-line`;
      if (problems.length) row.open = true;
      detail.append(el("p", { class: "small" }, `文件夹 ${info.folder} · `,
        el("span", { class: info.perPlayer ? "" : "error", text: info.perPlayer ? "每个玩家独立文件夹" : "没有开启每个玩家独立文件夹（per-player-schematics）" }),
        ` · FAWE 默认限额 ${kb(info.defaultLimit.sizeKb)}、${files(info.defaultLimit.files)}`));
      if (!info.perPlayer) {
        detail.append(el("p", { class: "muted small", text: "玩家的文件库需要在 plugins/FastAsyncWorldEdit/config.yml 设置 paths.per-player-schematics: true（然后 /fawe reload 或重启）。" }));
      }
      if (guard.regionRestrictions !== undefined) {
        const INVENTORY = { 0: "0 不用背包（创造）", 1: "1 拆和放都走背包", 2: "2 放置走背包（生存）" };
        detail.append(el("p", { class: "small" },
          el("span", { class: guard.regionRestrictions ? "" : "error", text: guard.regionRestrictions
            ? `领地限制：开（${guard.mode === "OWNER" ? "只有领地主人" : "领地成员"}才能在领地里用 FAWE；领地外、他人领地需要 fawe.<插件名> 等绕过权限）`
            : "领地限制：关（region-restrictions: false，玩家在任何地方都能用 FAWE）" }),
          guard.inventoryMode !== undefined ? el("span", { class: "muted", text: ` · default 组背包模式 ${INVENTORY[guard.inventoryMode] || guard.inventoryMode}` }) : null,
          guard.groups && guard.groups.length ? el("span", { class: "muted", text: ` · 限额组 ${guard.groups.join("、")}（权限 fawe.limit.<组名>，取玩家所有组里最大的）` }) : null));
      }
      if (info.defaultLimit.sizeKb < 0 && info.defaultLimit.files < 0) {
        detail.append(el("p", { class: "muted small", text: "FAWE 自己没有限额（limits.default.schem-file-size-limit / schem-file-num-limit 为 -1）：游戏里 //schem save 不受限，网页上传仍按网页限额。" }));
      }
    }).catch((error) => { line.textContent = error.message; line.className = "error small fawe-server-line"; row.open = true; });
  }
  return status;
}

function rulesView(data) {
  const o = data.options;
  const POLICY = { strip: "非 OP 上传含命令方块、基岩等的结构时只保存合法的部分（静默提醒）",
    refuse: "非 OP 不能上传含命令的结构", allow: "允许上传含命令的结构" };
  return el("div", { class: "fawe-rules" },
    el("p", { class: "muted small", text: "在 config_FAWE.yml 里设置：" }),
    el("ul", { class: "small fawe-rule-list" },
      el("li", { text: `单个文件 ≤ ${o.maxFileMb} MB，解压后 ≤ ${o.maxRawMb} MB，≤ ${o.maxVolume.toLocaleString()} 格` }),
      el("li", { text: POLICY[o.commandPolicy || (o.refuseCommands ? "refuse" : "allow")] }),
      el("li", { text: `每人每小时 ${o.uploadsPerHour} 次` })),
    o.commandPolicy === "strip" && o.stripBlocks ? el("details", { class: "small" }, el("summary", { text: "非 OP 上传时换成空气的方块" }),
      el("p", { class: "muted small", text: o.stripBlocks.map((b) => b.replace(/^minecraft:/, "")).join("、") })) : null);
}

function quotaView(data, reload) {
  const wrap = el("div", { class: "fawe-quotas" });
  wrap.append(el("p", { class: "muted small", text: "每个玩家在每台服务器上的文件库：网页上传时取“网页限额”和 FAWE 自己的限额（limits.<组>）里更严的一个；-1 表示只用 FAWE 的限额。" }));
  const field = (value, label) => el("input", { type: "number", min: "-1", step: "1", value: String(value), style: "width:8em", "aria-label": label });
  const defSize = field(data.defaultQuota.sizeKb, "默认容量（kB）");
  const defFiles = field(data.defaultQuota.files, "默认文件数");
  const message = el("span", { class: "small", role: "status" });
  const save = async (body) => {
    try { await call("PUT", "quotas", body); message.className = "muted small"; message.textContent = "已保存"; reload(); }
    catch (error) { message.className = "error small"; message.textContent = error.message; }
  };
  const disabled = data.manageQuotas ? null : "";
  wrap.append(el("div", { class: "row gap wrap" }, el("label", { class: "row" }, "默认容量（kB）", defSize),
    el("label", { class: "row" }, "默认文件数", defFiles),
    el("button", { type: "button", class: "small", text: "保存默认", disabled,
      onclick: () => save({ default: { sizeKb: Number(defSize.value), files: Number(defFiles.value) } }) }), message));
  const rows = data.quotas.map((q) => el("tr", {}, el("td", { text: q.name }), el("td", { text: kb(q.sizeKb) }), el("td", { text: files(q.files) }),
    el("td", { class: "muted small", text: q.updatedBy }),
    el("td", {}, data.manageQuotas ? el("button", { type: "button", class: "ghost small", text: "删除", onclick: async () => {
      try { await call("DELETE", "quota?" + query({ player: q.name })); reload(); } catch (error) { message.textContent = error.message; }
    } }) : null)));
  if (rows.length) {
    wrap.append(core.cardTables ? core.cardTables(el("table", { class: "fawe-table" }, el("tr", {}, el("th", { text: "玩家" }),
      el("th", { text: "容量" }), el("th", { text: "文件数" }), el("th", { text: "设置者" }), el("th", {})), ...rows))
      : el("table", {}, ...rows));
  }
  if (data.manageQuotas) {
    const player = el("input", { maxlength: "32", placeholder: "玩家名", style: "width:10em", "aria-label": "玩家名" });
    const size = field(data.defaultQuota.sizeKb, "容量（kB）");
    const count = field(data.defaultQuota.files, "文件数");
    wrap.append(el("div", { class: "row gap wrap" }, player, el("label", { class: "row" }, "容量（kB）", size),
      el("label", { class: "row" }, "文件数", count),
      el("button", { type: "button", class: "small", text: "设置这位玩家",
        onclick: () => save({ player: player.value.trim(), sizeKb: Number(size.value), files: Number(count.value) }) })));
  }
  return wrap;
}

// 1.2：上传压缩炸弹的玩家和他用过的 IP 不能再上传（玩家只看到“队列正忙”）；只有 owner 可以解除
function lockView(data) {
  const wrap = el("div", { class: "fawe-locks" });
  const draw = (locks) => {
    if (!locks.length) { wrap.replaceChildren(el("p", { class: "muted small", text: "没有被锁定上传的玩家。" })); return; }
    wrap.replaceChildren(
      el("p", { class: "muted small", text: "这些玩家和 IP 上传时只会看到“服务器文件处理队列正忙”。只有 owner 可以解除。" }),
      el("ul", { class: "fawe-alert-list" }, ...locks.map((lock) => el("li", {},
        el("span", { class: "nowrap muted small", text: time(lock.at * 1000) }),
        el("strong", { text: lock.player }), el("span", { class: "muted small", text: lock.server }),
        el("span", { class: "muted small fawe-detail" },
          el("span", { text: `${lock.detail.file || ""} · ` }),
          el("span", { text: "解压到" }), el("span", { text: ` ${lock.detail.inflatedMb} MB · ` }),
          el("span", { text: "IP" }), el("span", { text: ` ${lock.ips.length ? lock.ips.join("、") : lock.ipCount ?? "-"}` })),
        data.owner ? el("button", { type: "button", class: "ghost small", text: "解除", onclick: async () => {
          if (!(await confirmDialog("解除上传锁定", `解除 ${lock.player} 和 ${lock.ips.length} 个 IP 的上传锁定？`, { ok: "解除" }))) return;
          draw((await call("POST", "locks/remove", { id: lock.id })).locks);
        } }) : null))));
  };
  draw(data.locks || []);
  return wrap;
}

function alertView(data) {
  const wrap = el("div", { class: "fawe-alerts" });
  const draw = (alerts) => {
    if (!alerts.length) { wrap.replaceChildren(el("p", { class: "muted small", text: "没有安全提醒。" })); return; }
    const unseen = alerts.filter((a) => !a.seen).map((a) => a.id);
    wrap.replaceChildren(
      el("p", { class: "muted small", text: "玩家不会看到这些记录：上传被拒时他们只看到原因，被去掉的内容不会告诉他们。" }),
      el("ul", { class: "fawe-alert-list" }, ...alerts.map((a) => el("li", { class: a.seen ? "seen" : "" },
        el("span", { class: "nowrap muted small", text: time(a.at * 1000) }),
        el("strong", { text: a.player }), el("span", { class: "muted small", text: a.server }),
        el("span", { text: data.kinds[a.kind] || a.kind }),
        el("span", { class: "muted small fawe-detail", text: Object.entries(a.detail).map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join("；") : v}`).join(" · ") + (a.ip ? ` · IP ${a.ip}` : "") })))),
      el("div", { class: "row gap" },
        unseen.length ? el("button", { type: "button", class: "ghost small", text: `标为已读（${unseen.length}）`, onclick: async () => {
          draw((await call("POST", "alerts/seen", { ids: unseen })).alerts);
        } }) : null,
        data.owner ? el("button", { type: "button", class: "ghost small danger", text: "删除已读", onclick: async () => {
          const ids = alerts.filter((a) => a.seen).map((a) => a.id);
          if (ids.length && await confirmDialog("删除安全提醒", `删除 ${ids.length} 条已读提醒？`, { ok: "删除", danger: true })) {
            draw((await call("POST", "alerts/delete", { ids })).alerts);
          }
        } }) : null));
  };
  draw(data.alerts);
  return wrap;
}

export const RENDERERS = { fawe_files: renderFiles, fawe_admin: renderAdmin };
