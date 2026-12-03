// 数据导出：选择内容和格式，后台排队生成加密 zip；关掉网页任务也会继续。
"use strict";
import { api, el, size, time } from "../core.js";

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
      await api("DELETE", `/api/exports/${job.id}`).catch((e) => alert(e.message));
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
    el("div", { class: "row gap" }, submit), secret, message, list);
  draw(data);
  if (data.active) timer = setTimeout(refresh, 2000);
  return box;
}
