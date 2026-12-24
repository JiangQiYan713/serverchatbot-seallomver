// 材质包托管（module_resourcepack，只有已提权的 owner）：上传资源包 zip，按文件夹分类，复制 sha1 / 下载直链 / server.properties。
// 文件夹是一棵树；材质包可以拖到文件夹上，或用“移动”选择文件夹。
"use strict";
import { api, confirmDialog, el, errorDialog, promptDialog, size as fileSize, time } from "/assets/js/core.js";

const BASE = "/api/ext/resourcepack/";
// Java Properties: the same escaping as the backend (packs.py)
const ESCAPE = { "\\": "\\\\", ":": "\\:", "=": "\\=", "#": "\\#", "!": "\\!", "/": "\\/", " ": "\\ " };
const escapeValue = (text) => [...text].map((c) => ESCAPE[c] || c).join("");

let stylesheet = null;
function ensureStyle() {
  if (stylesheet) return;
  stylesheet = el("link", { rel: "stylesheet", href: "/ext/resourcepack/resourcepack.css" });
  document.head.append(stylesheet);
}

async function copy(text, button) {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = el("textarea", { style: "position:fixed;opacity:0" });
    area.value = text;
    document.body.append(area); area.select();
    document.execCommand("copy");
    area.remove();
  }
  const old = button.textContent;
  button.textContent = "已复制";
  button.classList.add("copied");
  setTimeout(() => { button.textContent = old; button.classList.remove("copied"); }, 1200);
}

function upload(file, folder, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", BASE + "upload" + (folder ? `?folder=${folder}` : ""));
    xhr.withCredentials = true;
    xhr.setRequestHeader("X-Requested-With", "mcweb");
    xhr.setRequestHeader("Content-Type", "application/zip");
    xhr.setRequestHeader("X-File-Name", encodeURIComponent(file.name));
    xhr.upload.onprogress = (event) => { if (event.lengthComputable) onProgress(event.loaded / event.total); };
    xhr.onload = () => {
      let data = {};
      try { data = JSON.parse(xhr.responseText); } catch { /* not JSON */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data);
      else reject(new Error(data.error || (xhr.status === 413 ? "文件太大（经过 Cloudflare 时单次上传最多 100 MB）" : `上传失败（${xhr.status}）`)));
    };
    xhr.onerror = () => reject(new Error("上传失败：网络错误（经过 Cloudflare 时单次上传最多 100 MB）"));
    xhr.send(file);
  });
}

function renderHosting(data, { reload }) {
  ensureStyle();
  const base = data.publicUrl || location.origin;
  const urlOf = (pack) => pack.url || base + pack.path;
  const propertiesOf = (pack) => pack.properties || `resource-pack=${escapeValue(urlOf(pack))}\nresource-pack-sha1=${pack.sha1}`;
  const folders = data.folders;
  const childrenOf = (parent) => folders.filter((f) => (f.parent ?? null) === parent);
  const packsIn = (folder) => data.packs.filter((p) => (p.folder ?? null) === folder);
  const pathOf = (id) => {
    const names = [];
    for (let f = folders.find((x) => x.id === id), guard = 0; f && guard < 50; f = folders.find((x) => x.id === f.parent), guard++) names.unshift(f.name);
    return names.join(" / ");
  };
  const folderOptions = (selected, skip = null) => {
    const options = [el("option", { value: "", text: "（最外层）" })];
    const walk = (parent, depth) => {
      for (const f of childrenOf(parent)) {
        if (f.id === skip) continue;
        options.push(el("option", { value: String(f.id), text: `${"　".repeat(depth)}📁 ${f.name}`, selected: f.id === selected ? "" : null }));
        walk(f.id, depth + 1);
      }
    };
    walk(null, 0);
    return options;
  };
  const run = async (fn) => { try { await fn(); reload(); } catch (error) { errorDialog(error); } };

  // ---- notes about the address the Minecraft client will use
  const notes = [];
  const host = new URL(base).hostname;
  if (new URL(base).protocol !== "https:") notes.push("当前地址不是 https：Minecraft 客户端下载不了。请用 https 域名打开网站，或在 config_resourcepack.yml 填 public_url。");
  else if (/^(\d+\.){3}\d+$|^\[|^localhost$/.test(host)) notes.push(`当前地址是 ${host}：如果它的证书是自签名的，Minecraft 客户端会拒绝下载。请用域名打开网站，或在 config_resourcepack.yml 填 public_url。`);

  // ---- upload
  const target = el("select", {}, ...folderOptions(null));
  const picker = el("input", { type: "file", accept: ".zip,application/zip", multiple: "" });
  const status = el("p", { class: "muted small", role: "status" });
  const bar = el("div", { class: "rp-bar" });
  const track = el("div", { class: "rp-track", hidden: "" }, bar);
  const send = el("button", { type: "button", text: "上传", onclick: async () => {
    const files = [...picker.files];
    if (!files.length) { status.textContent = "请先选择 zip 文件"; return; }
    send.disabled = true;
    let done = 0;
    for (const file of files) {
      if (file.size > data.maxFile) { status.textContent = `${file.name} 超过 ${fileSize(data.maxFile)}`; continue; }
      track.hidden = false; bar.style.width = "0%";
      status.textContent = `上传 ${file.name}…`;
      try {
        const result = await upload(file, target.value, (share) => {
          bar.style.width = `${Math.round(share * 100)}%`;
          status.textContent = share < 1 ? `上传 ${file.name} · ${Math.round(share * 100)}%` : `检查 ${file.name}，计算 sha1…`;
        });
        done++;
        status.textContent = `已上传 ${result.pack.name}` + (result.pack.warnings.length ? `（注意：${result.pack.warnings.join("；")}）` : "");
      } catch (error) {
        status.textContent = `${file.name}：${error.message}`;
      }
    }
    track.hidden = true;
    send.disabled = false;
    if (done) setTimeout(reload, status.textContent.includes("注意") ? 2500 : 300);
  } });
  const uploader = el("div", { class: "rp-upload" },
    el("label", {}, el("span", { text: "上传到" }), target), picker, send, track, status,
    el("p", { class: "muted small", text: `每个 zip 最多 ${fileSize(data.maxFile)}；同样内容的 zip 只存一份。网站经过 Cloudflare 时单次上传最多 100 MB。` }));

  // ---- a pack
  function packRow(pack) {
    const url = urlOf(pack);
    const line = (label, value, copyLabel) => {
      const button = el("button", { type: "button", class: "ghost small", text: copyLabel, onclick: (event) => copy(value, event.target) });
      return el("div", { class: "rp-line" }, el("span", { class: "muted small", text: label }), el("code", { text: value }), button);
    };
    const move = el("select", { class: "small", title: "移动到文件夹", onchange: () => run(() => api("PUT", BASE + `pack/${pack.id}`, { folder: move.value || null })) },
      ...folderOptions(pack.folder ?? null));
    const row = el("li", { class: "rp-pack", draggable: "true" },
      el("div", { class: "rp-pack-head" },
        el("strong", { text: pack.name }),
        el("span", { class: "muted small", text: ` ${fileSize(pack.size)}` + (pack.packFormat !== null ? ` · pack_format ${pack.packFormat}` : "")
          + ` · ${time(pack.uploaded)} · ${pack.uploader} · 下载 ${pack.downloads} 次` }),
        el("span", { class: "rp-actions" },
          el("a", { class: "button ghost small", href: url, target: "_blank", rel: "noopener noreferrer", text: "测试下载" }),
          move,
          el("button", { type: "button", class: "ghost small", text: "重命名", onclick: async () => {
            const name = await promptDialog("重命名材质包", "新名称", { value: pack.name, maxLength: 120 });
            if (name && name.trim() !== pack.name) run(() => api("PUT", BASE + `pack/${pack.id}`, { name: name.trim() }));
          } }),
          el("button", { type: "button", class: "ghost small danger", text: "删除", onclick: async () => {
            if (await confirmDialog("删除材质包", `删除“${pack.name}”？已经写进 server.properties 的直链会失效。`, { ok: "删除", danger: true })) {
              run(() => api("DELETE", BASE + `pack/${pack.id}`));
            }
          } }))),
      pack.description ? el("p", { class: "muted small rp-desc", text: pack.description }) : null,
      ...pack.warnings.map((w) => el("p", { class: "error small", text: `⚠ ${w}` })),
      line("sha1", pack.sha1, "复制"),
      line("直链", url, "复制"),
      line("server.properties", propertiesOf(pack), "复制两行"));
    row.addEventListener("dragstart", (event) => { event.dataTransfer.setData("text/x-rp-pack", String(pack.id)); event.dataTransfer.effectAllowed = "move"; });
    return row;
  }

  // ---- the tree
  function dropTarget(node, folder) {
    node.addEventListener("dragover", (event) => {
      if (event.dataTransfer.types.includes("text/x-rp-pack")) { event.preventDefault(); node.classList.add("rp-drop"); }
    });
    node.addEventListener("dragleave", () => node.classList.remove("rp-drop"));
    node.addEventListener("drop", (event) => {
      node.classList.remove("rp-drop");
      const id = event.dataTransfer.getData("text/x-rp-pack");
      if (id) { event.preventDefault(); run(() => api("PUT", BASE + `pack/${id}`, { folder })); }
    });
  }
  function folderNode(folder) {
    const id = folder ? folder.id : null;
    const subfolders = childrenOf(id);
    const packs = packsIn(id);
    const total = (fid) => packsIn(fid).length + childrenOf(fid).reduce((n, f) => n + total(f.id), 0);
    const add = el("button", { type: "button", class: "ghost small", text: "＋ 文件夹", onclick: async (event) => {
      event.preventDefault();
      const name = await promptDialog("新建文件夹", folder ? `在“${pathOf(id)}”里新建` : "在最外层新建", { maxLength: 120 });
      if (name && name.trim()) run(() => api("POST", BASE + "folder", { name: name.trim(), parent: id }));
    } });
    const tools = folder ? [
      el("select", { class: "small", title: "把这个文件夹移到…", onchange: (event) => run(() => api("PUT", BASE + `folder/${id}`, { parent: event.target.value || null })) },
        ...folderOptions(folder.parent ?? null, id)),
      el("button", { type: "button", class: "ghost small", text: "重命名", onclick: async (event) => {
        event.preventDefault();
        const name = await promptDialog("重命名文件夹", "新名称", { value: folder.name, maxLength: 120 });
        if (name && name.trim() !== folder.name) run(() => api("PUT", BASE + `folder/${id}`, { name: name.trim() }));
      } }),
      el("button", { type: "button", class: "ghost small danger", text: "删除", onclick: async (event) => {
        event.preventDefault();
        if (await confirmDialog("删除文件夹", `删除文件夹“${folder.name}”？里面的材质包和子文件夹会移到上一层，不会删除。`, { ok: "删除", danger: true })) {
          run(() => api("DELETE", BASE + `folder/${id}`));
        }
      } }),
    ] : [];
    const summary = el("summary", {}, el("span", { class: "rp-folder-name", text: folder ? `📁 ${folder.name}` : "📦 全部材质包" }),
      el("span", { class: "muted small", text: ` ${total(id)}` }), el("span", { class: "rp-actions" }, add, ...tools));
    dropTarget(summary, id);
    return el("details", { class: "rp-folder", open: "" }, summary,
      el("div", { class: "rp-children" },
        ...subfolders.map(folderNode),
        packs.length ? el("ul", { class: "rp-packs" }, ...packs.map(packRow)) : null,
        !packs.length && !subfolders.length ? el("p", { class: "muted small", text: folder ? "空文件夹（把材质包拖到这里）" : "还没有材质包。" }) : null));
  }

  return el("div", { class: "rp" },
    ...notes.map((text) => el("p", { class: "error small", text })),
    uploader,
    folderNode(null),
    el("p", { class: "muted small", text: "把 server.properties 的两行复制进服务器的 server.properties（替换原来的 resource-pack 和 resource-pack-sha1），重启服务器生效；require-resource-pack=true 可以要求玩家必须接受。直链的内容永远不变（换包就上传新的 zip，会得到新的直链和 sha1），所以 Cloudflare 可以放心缓存；下载次数只统计到达服务器的请求。" }));
}

export const RENDERERS = { resourcepack_hosting: renderHosting };
