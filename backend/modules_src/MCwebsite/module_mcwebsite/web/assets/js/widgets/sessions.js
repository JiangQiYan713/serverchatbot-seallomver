// 会话管理：退出当前账号、其它设备的登录、owner 提权（token 只能在后台用 owner token get 获取）。
"use strict";
import { api, el, me, time } from "../core.js";

async function logout() {
  await api("POST", "/api/logout").catch(() => {});
  location.hash = "";
  location.reload();
}

function ownerBox(data, reload) {
  if (!data.ownerId) return null;
  if (data.elevated) {
    return el("div", { class: "owner-box elevated" },
      el("p", {}, el("strong", { text: "已提权为 owner" }),
        el("span", { class: "muted small", text: "：所有服务器和全站管理。退出登录或放弃提权后恢复为各服务器 OP 列表的权限。" })),
      el("button", { type: "button", class: "ghost small", text: "放弃提权",
        onclick: async () => { await api("POST", "/api/owner/drop").catch((e) => alert(e.message)); location.reload(); } }));
  }
  const input = el("input", { type: "password", autocomplete: "off", placeholder: "owner-…", maxlength: "100",
    "aria-label": "提权 token" });
  const message = el("p", { class: "error small", role: "alert" });
  const submit = async (event) => {
    event.preventDefault();
    message.textContent = "";
    try {
      await api("POST", "/api/owner/elevate", { token: input.value });
      location.reload();
    } catch (error) { message.textContent = error.message; }
  };
  return el("form", { class: "owner-box", onsubmit: submit },
    el("p", { class: "small" }, el("strong", { text: "owner 提权" }),
      el("span", { class: "muted", text: "：在后台控制台输入 owner token get 获取 token（10 分钟内有效，只能用一次）。" })),
    el("div", { class: "row gap" }, input, el("button", { type: "submit", text: "提权" })), message);
}

export function renderSessions(data, { reload }) {
  const role = data.guest ? "游客" : data.elevated ? "owner（已提权）"
    : data.opServers.length ? `OP（${data.opServers.join("、")}）` : "玩家";
  const box = el("div", { class: "sessions" },
    el("div", { class: "session-row first" }, el("span", { text: `${data.name}（${role}）· 当前设备` }),
      el("button", { type: "button", class: "danger", text: "退出当前账号", onclick: logout })));
  if (data.guest) return box;
  const owner = ownerBox(data, reload);
  if (owner) box.append(owner);
  const list = el("div", { class: "muted small other-sessions", text: "读取其它设备…" });
  box.append(list);
  api("GET", "/api/sessions").then((result) => {
    const others = result.sessions.filter((s) => !s.current);
    if (!others.length) { list.replaceChildren(el("p", { class: "muted small", text: "没有其它设备登录这个账号。" })); return; }
    list.replaceChildren(el("p", { class: "muted small", text: `其它设备（${others.length}）` }), ...others.map((s) => el("div", { class: "session-row" },
      el("span", { text: `${s.ip || "未知 IP"} · 登录于 ${time(s.created)} · 最近活动 ${time(s.lastSeen)}${s.elevated ? " · 已提权" : ""}` }),
      el("button", { type: "button", class: "ghost small", text: "退出该设备",
        onclick: async () => { await api("DELETE", `/api/sessions/${s.id}`).catch((e) => alert(e.message)); reload(); } }))),
    el("button", { type: "button", class: "ghost small", text: "退出其它全部设备",
      onclick: async () => { await api("DELETE", "/api/sessions/others").catch((e) => alert(e.message)); reload(); } }));
  }).catch((error) => list.replaceChildren(el("p", { class: "error", text: error.message })));
  return box;
}

export { me };
