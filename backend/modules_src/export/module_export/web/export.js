// 数据导出：选择内容和格式，后台排队生成加密 zip；关掉网页任务也会继续。
"use strict";
import { api, el, errorDialog, openDialog, size, time } from "/assets/js/core.js";

const STATUS = { queued: "排队中", running: "进行中", done: "已完成", failed: "失败", expired: "已过期" };

function jobRow(job, refresh) {
  const bar = el("div", { class: "progress-track" }, el("div", { class: "progress-bar" }));
  bar.firstChild.style.width = `${Math.round(job.progress)}%`;
  const parts = [el("strong", { text: STATUS[job.status] || job.status })];
  if (job.status === "queued" && job.position) parts.push(el("span", { class: "muted", text: ` 第 ${job.position} 位` }));
  if (job.status === "running") parts.push(el("span", { class: "muted", text: ` ${job.step}（${Math.round(job.progress)}%）` }));
  if (job.status === "done") {
    parts.push(el("span", { class: "muted", text: ` ${size(job.size)} · 保留到 ${time(job.expires)}` }));
  }
  const actions = el("span", { class: "skin-actions" });
  if (job.status === "done") {
    actions.append(el("a", { class: "button", href: `/api/exports/${job.id}/download`, text: "下载" }));
  }
  if (job.status !== "queued" && job.status !== "running" && job.status !== "expired") {
    actions.append(el("button", { type: "button", class: "ghost", text: "删除", onclick: async () => {
      await api("DELETE", `/api/exports/${job.id}`).catch(errorDialog);
      refresh();
    } }));
  }
  return el("li", {},
    el("div", { class: "job-head" }, el("span", {}, ...parts), actions),
    job.status === "running" || job.status === "queued" ? bar : null,
    el("p", { class: "muted small", text: `${time(job.created)} 申请 · ${job.contents.length} 项内容 · `
      + (job.password_mode === "authme" ? "用 AuthMe 密码加密" : "网站生成的密码") }),
    job.error ? el("p", { class: job.status === "failed" ? "error small" : "muted small", text: job.error }) : null);
}

// ------------------------------------------------------------ package viewer

// What common keys of player files mean (shown next to the key).
const KEY_HINTS = {
  Health: "生命值", foodLevel: "饥饿值", foodSaturationLevel: "饱和度", XpLevel: "经验等级", XpTotal: "累计经验",
  XpP: "当前等级进度", Score: "分数", Pos: "坐标 [x, y, z]", Rotation: "朝向 [水平, 俯仰]", Dimension: "所在维度",
  Inventory: "背包", EnderItems: "末影箱", SelectedItemSlot: "选中的快捷栏", playerGameType: "游戏模式（0 生存 1 创造 2 冒险 3 旁观）",
  SpawnX: "重生点 X", SpawnY: "重生点 Y", SpawnZ: "重生点 Z", SpawnDimension: "重生点维度", Air: "剩余氧气", Fire: "着火时间",
  OnGround: "是否在地面", DeathTime: "死亡动画", HurtTime: "受伤动画", abilities: "能力（飞行等）", recipeBook: "配方书",
  active_effects: "状态效果", ActiveEffects: "状态效果", Attributes: "属性", attributes: "属性", UUID: "UUID",
  DataVersion: "数据版本", LastDeathLocation: "上次死亡位置", id: "物品 / 实体 ID", count: "数量", Count: "数量",
  Slot: "槽位", components: "物品组件", tag: "物品数据", "minecraft:custom": "统计：常规", "minecraft:mined": "统计：挖掘",
  "minecraft:used": "统计：使用", "minecraft:crafted": "统计：合成", "minecraft:killed": "统计：击杀", "minecraft:killed_by": "统计：被击杀",
  "minecraft:picked_up": "统计：拾起", "minecraft:dropped": "统计：丢弃", "minecraft:broken": "统计：损坏", stats: "统计",
};

function leaf(key, text, type) {
  return el("div", { class: "tree-leaf" }, el("span", { class: "tree-key", text: key }),
    KEY_HINTS[key] ? el("span", { class: "tree-hint", text: KEY_HINTS[key] }) : null,
    el("span", { class: "tree-value", text }), type ? el("span", { class: "tree-type", text: type }) : null);
}

// A collapsible branch whose children are built when first opened.
function branch(key, summary, build, open = false) {
  const details = el("details", { class: "tree-branch" },
    el("summary", {}, el("span", { class: "tree-key", text: key }),
      KEY_HINTS[key] ? el("span", { class: "tree-hint", text: KEY_HINTS[key] }) : null,
      el("span", { class: "tree-type", text: summary })));
  let built = false;
  const fill = () => { if (!built && details.open) { built = true; details.append(el("div", { class: "tree-children" }, ...build())); } };
  details.addEventListener("toggle", fill);
  if (open) { details.open = true; fill(); }
  return details;
}

function nbtNode(key, node, open = false) {
  if (node.t === "compound") {
    const entries = Object.entries(node.v);
    return branch(key, `{${entries.length} 项}`, () => entries.map(([k, v]) => nbtNode(k, v)), open);
  }
  if (node.t === "list") {
    return branch(key, `[${node.n} 个 ${node.of}]`, () => node.v.map((v, i) => nbtNode(String(i), v)), open);
  }
  if (node.t.endsWith("[]")) {
    const more = node.n > node.v.length ? ` …共 ${node.n} 个` : "";
    return leaf(key, `[${node.v.join(", ")}${more}]`, node.t);
  }
  return leaf(key, node.t === "string" ? JSON.stringify(node.v) : String(node.v), node.t);
}

function jsonNode(key, value, open = false) {
  if (value && typeof value === "object") {
    const entries = Array.isArray(value) ? value.map((v, i) => [String(i), v]) : Object.entries(value);
    return branch(key, Array.isArray(value) ? `[${entries.length} 个]` : `{${entries.length} 项}`,
      () => entries.map(([k, v]) => jsonNode(k, v)), open);
  }
  return leaf(key, typeof value === "string" ? JSON.stringify(value) : String(value), value === null ? "null" : typeof value);
}

function fileView(file) {
  const head = el("div", { class: "row gap" }, el("strong", { text: file.path }), el("span", { class: "muted small", text: size(file.size) }));
  const truncated = file.truncated ? el("p", { class: "muted small", text: "内容太多，只显示了一部分。" }) : null;
  if (file.kind === "nbt") {
    return [head, el("p", { class: "muted small", text: "NBT 文件（Minecraft 的二进制存档格式），已解码为树状图。点 ▸ 展开。" }),
      el("div", { class: "tree" }, nbtNode(file.root || "(根)", file.tree, true)), truncated];
  }
  if (file.kind === "json") return [head, el("div", { class: "tree" }, jsonNode("(根)", file.value, true)), truncated];
  if (file.kind === "csv") {
    const table = el("table", {}, ...file.rows.map((row, i) => el("tr", {}, ...row.map((cell) => el(i ? "td" : "th", { text: cell })))));
    return [head, el("div", { class: "table-scroll" }, table), truncated];
  }
  if (file.kind === "text") return [head, el("pre", { class: "file-text", text: file.text }), truncated];
  if (file.kind === "image") return [head, el("img", { class: "file-image", src: file.data, alt: file.path })];
  if (file.kind === "error") return [head, el("p", { class: "error", text: `无法解析：${file.error}` })];
  return [head, el("p", { class: "muted", text: file.note || "无法在网页里显示" })];
}

function fileTree(files, onPick) {
  const root = { folders: new Map(), files: [] };
  for (const file of files) {
    const parts = file.path.split("/");
    let node = root;
    for (const part of parts.slice(0, -1)) {
      if (!node.folders.has(part)) node.folders.set(part, { folders: new Map(), files: [] });
      node = node.folders.get(part);
    }
    node.files.push([parts[parts.length - 1], file]);
  }
  const render = (node) => [
    ...[...node.folders].map(([name, child]) => el("details", { class: "tree-branch", open: "" },
      el("summary", {}, el("span", { class: "tree-key", text: `📁 ${name}` })), el("div", { class: "tree-children" }, ...render(child)))),
    ...node.files.map(([name, file]) => el("button", { type: "button", class: "file-link", title: file.path,
      text: `${{ nbt: "🧩", json: "📄", csv: "📊", text: "📝", image: "🖼", error: "⚠" }[file.kind] || "📦"} ${name}`,
      onclick: (event) => onPick(file, event.target) })),
  ];
  return el("div", { class: "tree file-tree" }, ...render(root));
}

function openInspector() {
  const { body } = openDialog("解析导出包", { wide: true });
  const file = el("input", { type: "file", accept: ".zip,application/zip" });
  const password = el("input", { type: "password", placeholder: "解压密码（AuthMe 密码或网站生成的密码）", autocomplete: "off" });
  const message = el("p", { class: "muted", role: "status",
    text: "选择你下载的数据包并输入解压密码，就能直接在网页里查看里面的内容（包括 .dat 存档），不需要另外安装软件。数据包只在解析时临时使用，解析完立即删除。" });
  const view = el("div", { class: "inspector" });
  const go = el("button", { type: "button", text: "解析", onclick: async () => {
    if (!file.files[0]) { message.textContent = "请先选择数据包"; return; }
    const form = new FormData();
    form.append("password", password.value);
    form.append("file", file.files[0]);
    go.disabled = true;
    message.textContent = "上传并解析中…";
    try {
      const response = await fetch("/api/exports/inspect", { method: "POST", body: form, credentials: "same-origin",
        headers: { "X-Requested-With": "mcweb" } });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || `请求失败（${response.status}）`);
      message.textContent = `共 ${data.count} 个文件。点左侧的文件查看内容。`;
      const content = el("div", { class: "inspector-content" }, el("p", { class: "muted", text: "← 选择一个文件" }));
      let current = null;
      const tree = fileTree(data.files, (picked, button) => {
        if (current) current.classList.remove("active");
        current = button;
        button.classList.add("active");
        content.replaceChildren(...fileView(picked));
      });
      view.replaceChildren(tree, content);
      const first = data.files.find((f) => f.kind === "nbt") || data.files[0];
      const firstButton = first && [...tree.querySelectorAll(".file-link")].find((b) => b.title === first.path);
      if (firstButton) firstButton.click();
    } catch (error) {
      message.textContent = error.message;
    } finally {
      go.disabled = false;
    }
  } });
  body.append(el("div", { class: "row gap wrap" }, el("label", { class: "file", text: "选择数据包" }, file), password, go), message, view);
}

export function renderExport(data) {
  const box = el("div", { class: "export" });
  const list = el("ul", { class: "job-list" });
  const message = el("p", { class: "muted", role: "status" });
  const secret = el("div", { class: "secret", hidden: "" });
  let timer = null;

  const contentBoxes = Object.entries(data.contents).map(([id, label]) => {
    const input = el("input", { type: "checkbox", value: id });
    input.checked = id !== "files";
    return el("label", { class: "check" }, input, label);
  });
  const formatBoxes = Object.entries(data.formats).map(([id, label]) => {
    const input = el("input", { type: "checkbox", value: id });
    input.checked = id !== "txt";
    if (id === "json") input.disabled = true;
    return el("label", { class: "check" }, input, label);
  });
  const password = el("input", { type: "password", placeholder: "你的 AuthMe（游戏）密码", autocomplete: "current-password" });
  const modes = Object.entries(data.passwordModes).map(([id, label], index) => {
    const input = el("input", { type: "radio", name: "export-mode", value: id });
    input.checked = data.authmeAvailable ? index === 0 : id === "generated";
    if (id === "authme" && !data.authmeAvailable) input.disabled = true;
    input.addEventListener("change", () => { password.hidden = id !== "authme"; });
    return el("label", { class: "check" }, input, label);
  });
  password.hidden = !data.authmeAvailable;
  const submit = el("button", { type: "button", text: "开始导出" });

  async function refresh() {
    try {
      const state = await api("GET", "/api/exports");
      draw(state);
      clearTimeout(timer);
      if (state.active && box.isConnected) timer = setTimeout(refresh, 2000);
    } catch (error) {
      message.textContent = error.message;
    }
  }

  function draw(state) {
    list.replaceChildren(...state.jobs.map((job) => jobRow(job, refresh)));
    if (!state.jobs.length) list.append(el("li", { class: "muted", text: "还没有导出过数据。" }));
    submit.disabled = state.active || state.cooldownSeconds > 0;
    message.textContent = state.active ? "你有一个任务正在进行，关掉网页也会继续。"
      : state.cooldownSeconds > 0 ? `冷却中：${Math.ceil(state.cooldownSeconds / 60)} 分钟后可以再次导出。` : "";
  }

  submit.addEventListener("click", async () => {
    const mode = modes.map((m) => m.firstChild).find((input) => input.checked).value;
    const body = {
      contents: contentBoxes.map((b) => b.firstChild).filter((i) => i.checked).map((i) => i.value),
      formats: formatBoxes.map((b) => b.firstChild).filter((i) => i.checked).map((i) => i.value),
      passwordMode: mode,
    };
    if (mode === "authme") body.password = password.value;
    submit.disabled = true;
    try {
      const result = await api("POST", "/api/exports", body);
      password.value = "";
      if (result.password) {
        secret.hidden = false;
        secret.replaceChildren(
          el("strong", { text: "解压密码（只显示这一次，请保存好）：" }),
          el("code", { class: "secret-code", text: result.password }),
          el("button", { type: "button", class: "ghost", text: "复制", onclick: () => navigator.clipboard.writeText(result.password) }));
      }
      refresh();
    } catch (error) {
      message.textContent = error.message;
      submit.disabled = false;
    }
  });

  box.append(
    el("details", { open: "" }, el("summary", { text: "导出内容" }), el("div", { class: "checks" }, ...contentBoxes)),
    el("details", {}, el("summary", { text: "格式" }), el("div", { class: "checks" }, ...formatBoxes)),
    el("div", { class: "checks" }, ...modes), password,
    el("p", { class: "muted small", text: `压缩包用 AES-256 加密（请用 7-Zip / WinRAR / Bandizip 打开），保留 ${data.keepHours} 小时；`
      + `每次完成后需等待 ${data.cooldownMinutes} 分钟才能再次导出。包内的“说明.txt”和 MANIFEST.json 写明了每个文件的来源。` }),
    el("div", { class: "row gap" }, submit,
      el("button", { type: "button", class: "ghost", text: "解析导出包", title: "上传数据包，在网页里查看内容", onclick: openInspector })),
    secret, message, list);
  draw(data);
  if (data.active) timer = setTimeout(refresh, 2000);
  return box;
}
export const RENDERERS = { export: renderExport };
