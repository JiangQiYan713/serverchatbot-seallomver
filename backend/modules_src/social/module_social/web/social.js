// module_social 的网页组件：个人主页、公共频道、关注与好友、私信、隐私设置、黑名单、聊天记录导出、
// 团队-主页 / 团队-频道 / 团队-贡献榜 / 团队-管理。由 module_MCwebsite 在第一次用到时加载。
"use strict";
import { api, el, openDialog, size, time } from "/assets/js/core.js";
import { chatView, exportChannel } from "./chat.js";
import { avatar, blockButton, call, download, markdown, nameLink, openDirectMessage, openProfile, upload } from "./common.js";
import { markdownToolbar } from "./composer.js";

const message = () => el("p", { class: "muted small", role: "status" });
const tryRun = (out, fn, after) => async () => {
  try { const result = await fn(); if (after) after(result); } catch (error) { out.textContent = error.message; }
};

// ------------------------------------------------------------------ 个人主页

function editProfile(data, reload) {
  const view = openDialog("编辑个人主页", { wide: true, onClose: reload });
  const status = el("input", { value: data.status, maxlength: "60", placeholder: "一句话状态（类似个性签名）" });
  const gender = el("select", {}, ...data.genders.map((g) => el("option", { value: g.id, text: g.name })));
  gender.value = data.gender;
  // 主页外观: visitors see the profile popup with the CSS my own website uses (the default), one of my
  // slots, or their own look. Without CSS (default look / empty slot) it is always their own look.
  const look = el("select", {}, el("option", { value: "0", text: "和我自己网页正在用的外观一样（默认）" }),
    ...(data.cssSlots || []).map((slot) => el("option", { value: String(slot.slot), disabled: slot.empty ? "" : null,
      text: slot.empty ? `我的 CSS 槽位 ${slot.slot}（空）` : slot.title ? `我的 CSS 槽位 ${slot.slot} · ${slot.title}`
        : `我的 CSS 槽位 ${slot.slot}` })),
    el("option", { value: "-1", text: "跟随查看者自己的网页外观" }));
  look.value = String(data.cssSlot || 0);
  const text = el("textarea", { class: "social-md-editor", rows: "16", maxlength: String(data.maxMarkdown), spellcheck: "false" });
  text.value = data.markdown;
  const preview = el("div", { class: "social-md-preview" });
  const note = message();
  // the preview shows the page (=== 分页 ===) the cursor is on
  const pageAt = () => (text.value.slice(0, text.selectionStart).match(/^\s*={3,}\s*(?:分页|分頁|page)\s*(?:[:：].*)?$/gim) || []).length;
  let shownPage = -1;
  const showPreview = () => {
    shownPage = pageAt();
    const top = preview.scrollTop;
    preview.replaceChildren(markdown(text.value, (t) => el("code", { class: "social-md-token", text: t }), { page: shownPage }));
    preview.scrollTop = top;
  };
  text.addEventListener("input", showPreview);
  for (const event of ["click", "keyup"]) text.addEventListener(event, () => { if (pageAt() !== shownPage) showPreview(); });
  showPreview();
  const birthday = el("div", { class: "muted small", text: "读取生日…" });
  api("GET", "/api/widget/birthday").then(async (b) => {
    const { birthdayEditor } = await import("/assets/js/widgets/birthday.js");
    birthday.replaceChildren(birthdayEditor(b, { reload: () => {} }));
  }).catch(() => birthday.replaceChildren(el("span", { class: "muted small", text: "本站没有开启生日功能。" })));
  view.body.append(
    el("div", { class: "form-grid" }, el("label", {}, "状态", status), el("label", {}, "性别", gender),
      data.cssSlots && data.cssSlots.length ? el("label", {}, "主页外观", look) : null),
    data.cssSlots && data.cssSlots.length ? el("p", { class: "muted small", text: "别人打开你的主页时，整个主页弹窗都用这里选的 CSS 显示；选的外观没有 CSS（网页默认外观或空槽位）时，用查看者自己的外观。外部图片链接和 @import 不会生效；背景图请上传为附件后用 url(\"/api/ext/social/file/编号\")。" }) : "",
    el("div", { class: "social-birthday" }, el("strong", { text: "生日" }), birthday),
    el("div", { class: "row gap wrap" },
      el("button", { type: "button", class: "ghost small", text: "插入示例模板", onclick: () => {
        if (text.value.trim() && !confirm("用示例模板替换现在的内容？")) return;
        text.value = data.template; showPreview();
      } }),
      el("button", { type: "button", class: "ghost small", text: "调用他人的 Markdown", onclick: async () => {
        const who = prompt("调用谁的个人主页 Markdown？（对方需要在隐私设置里允许）");
        if (!who) return;
        try {
          const result = await call("GET", `profile/${encodeURIComponent(who.trim())}/markdown`);
          if (text.value.trim() && !confirm(`用 ${result.from} 的 Markdown 替换现在的内容？`)) return;
          text.value = result.markdown; showPreview();
        } catch (error) { note.textContent = error.message; }
      } }),
      el("span", { class: "muted small", text: "变量写成 {{名称}}，见示例模板（也列出了全部格式）；预览里变量显示为代码。" })),
    markdownToolbar(text), el("div", { class: "social-md-split" }, text, preview), note);
  view.foot.append(el("button", { type: "button", text: "保存", onclick: tryRun(note, () => call("PUT", "profile", {
    markdown: text.value, gender: gender.value, status: status.value, cssSlot: Number(look.value) }), () => { note.textContent = "已保存。"; }) }));
}

function attachmentsDialog(data, reload) {
  const view = openDialog("附件", { wide: true, onClose: reload });
  const note = message();
  const draw = (result) => {
    const used = result.quota.used, total = result.quota.total;
    const bar = el("div", { class: "social-quota" }, el("span", { class: "social-quota-fill" }));
    bar.firstChild.style.width = `${Math.min(100, total ? used * 100 / total : 100)}%`;
    view.tools.replaceChildren(el("p", { class: "small", text: `已用 ${size(used)} / ${size(total)}（压缩后计算）` }), bar);
    view.body.replaceChildren(result.attachments.length ? el("table", { class: "social-table" },
      el("tr", {}, el("th", { text: "文件" }), el("th", { text: "大小（原始 → 保存）" }), el("th", { text: "引用方式" }), el("th", { text: "" })),
      ...result.attachments.map((a) => {
        const variable = `{{${a.kind === "file" ? "file" : a.kind === "gif" ? "gif" : "image"} ${a.filename}}}`;
        return el("tr", {},
          el("td", {}, a.kind !== "file" ? el("img", { class: "social-thumb", src: a.url, alt: "" }) : null, el("a", { href: a.url, target: "_blank", text: a.filename })),
          el("td", { class: "small", text: `${size(a.originalSize)} → ${size(a.storedSize)}` }),
          el("td", {}, el("code", { text: variable }), el("button", { type: "button", class: "link small", text: "复制",
            onclick: () => navigator.clipboard && navigator.clipboard.writeText(variable) })),
          el("td", {}, el("button", { type: "button", class: "ghost small danger", text: "删除", onclick: tryRun(note, async () => {
            if (!confirm(`删除附件 ${a.filename}？引用它的地方会显示“没有附件”。`)) throw new Error("已取消");
            return call("DELETE", `attachments/${a.id}`);
          }, draw) })));
      })) : el("p", { class: "muted", text: "还没有附件。上传图片、GIF 或其它文件后可以在个人主页里引用。" }));
  };
  const input = el("input", { type: "file", multiple: "" });
  input.addEventListener("change", async () => {
    for (const file of input.files) {
      note.textContent = `上传 ${file.name}…`;
      try { draw(await upload("attachments", file)); note.textContent = `${file.name} 已上传。`; }
      catch (error) { note.textContent = `${file.name}：${error.message}`; }
    }
    input.value = "";
  });
  view.foot.append(note, el("label", { class: "button" }, "上传附件", input));
  draw(data);
}

function renderProfile(data, { reload }) {
  const search = el("input", { placeholder: "玩家名", maxlength: "32", "aria-label": "查看玩家主页" });
  const found = el("div", { class: "social-found" });
  search.addEventListener("input", async () => {
    const q = search.value.trim();
    if (!q) { found.replaceChildren(); return; }
    const result = await call("GET", `players?q=${encodeURIComponent(q)}`).catch(() => ({ players: [] }));
    found.replaceChildren(...result.players.slice(0, 8).map((p) => el("button", { type: "button", class: "chip", onclick: () => openProfile(p.name) },
      el("img", { class: "social-avatar tiny", src: p.avatar, alt: "" }), p.name)));
  });
  search.addEventListener("keydown", (e) => { if (e.key === "Enter" && search.value.trim()) openProfile(search.value.trim()); });
  return el("div", { class: "social-profile" },
    el("div", { class: "row gap social-profile-head" }, el("img", { class: "social-avatar big", src: data.avatar, alt: "" }),
      el("div", {}, el("strong", { text: data.name }), el("div", { class: "muted small", text: data.status || "还没有设置状态" }))),
    el("div", { class: "row gap wrap" },
      el("button", { type: "button", text: "预览我的主页", onclick: () => openProfile(data.name) }),
      el("button", { type: "button", class: "ghost", text: "编辑", onclick: () => editProfile(data, reload) }),
      el("button", { type: "button", class: "ghost", text: `附件（${size(data.quota.used)} / ${size(data.quota.total)}）`, onclick: () => attachmentsDialog(data, reload) })),
    el("p", { class: "muted small", text: `主页现在：${data.privacy.profile_view === "self" ? "只有你自己（和 owner）能看" : "按隐私设置公开"}。在“隐私设置”组件里修改。` }),
    el("h3", { text: "查看玩家主页" }), el("div", { class: "row gap" }, search,
      el("button", { type: "button", class: "ghost", text: "打开", onclick: () => search.value.trim() && openProfile(search.value.trim()) })), found);
}

// ------------------------------------------------------------------ 公共频道

function renderChannel(data) {
  return chatView(data.channel);
}

// ------------------------------------------------------------------ 关注与好友

function renderFriends(data, { reload }) {
  let tab = "friends";
  const note = message();
  const body = el("div", { class: "social-relations" });
  const tabs = el("div", { class: "social-tabs" });
  const target = el("input", { placeholder: "玩家名", maxlength: "32", "aria-label": "关注玩家" });
  const run = (fn) => tryRun(note, fn, (result) => { if (result && result.following) { data = result; draw(); } });
  const afterBlock = () => call("GET", "relations").then((result) => { data = result; draw(); }).catch(() => {});
  const row = (p, kind) => el("li", {}, avatar(p.name, p.avatar), nameLink(p.name),
    p.friend && kind !== "friends" ? el("span", { class: "badge", text: "好友" }) : null,
    el("span", { class: "social-row-tools" },
      kind === "friends" ? el("button", { type: "button", class: "small", text: "发消息", onclick: () => openDirectMessage(p.name) }) : null,
      kind === "followers" && !p.friend ? el("button", { type: "button", class: "ghost small", text: "回关", onclick: run(() => call("POST", "follow", { name: p.name })) }) : null,
      kind === "followers" ? el("button", { type: "button", class: "ghost small", text: "拒绝被关注", title: "让 TA 不再关注你", onclick: run(() => call("DELETE", `follower/${encodeURIComponent(p.name)}`)) }) : null,
      kind === "following" ? el("button", { type: "button", class: "ghost small", text: "取消关注", onclick: run(() => call("DELETE", `follow/${encodeURIComponent(p.name)}`)) }) : null,
      blockButton(p.name, afterBlock)));
  const draw = () => {
    const lists = { friends: data.friends, following: data.following, followers: data.followers };
    const names = { friends: "好友", following: "我关注的", followers: "关注我的" };
    tabs.replaceChildren(...Object.keys(lists).map((key) => el("button", { type: "button", class: "chip" + (key === tab ? " active" : ""),
      text: `${names[key]} ${lists[key].length}`, onclick: () => { tab = key; draw(); } })));
    const items = lists[tab];
    body.replaceChildren(items.length ? el("ul", { class: "social-people" }, ...items.map((p) => row(p, tab)))
      : el("p", { class: "muted small", text: tab === "friends" ? "互相关注就会成为好友，好友之间可以发私信。" : "还没有。" }));
  };
  draw();
  return el("div", {},
    el("div", { class: "row gap" }, target, el("button", { type: "button", text: "关注", onclick: run(async () => {
      const result = await call("POST", "follow", { name: target.value.trim() });
      note.textContent = result.friend ? `你们互相关注，成为好友了。` : `已关注 ${target.value.trim()}。`;
      target.value = "";
      return result;
    }) })),
    note, tabs, body, el("p", { class: "muted small", text: `谁可以关注我：${data.followPrivacy}（隐私设置）` }));
}

// ------------------------------------------------------------------ 私信

function renderDm(data, { reload }) {
  let current = null;
  const list = el("ul", { class: "social-conversations" });
  const pane = el("div", { class: "social-dm-pane" }, el("p", { class: "muted", text: "选择一个好友开始聊天。" }));
  const drawList = () => {
    // pinned first; each group by the newest message (the server sorts)
    list.replaceChildren(...data.conversations.map((c) => el("li", { class: [c.name === current ? "active" : "", c.pinned ? "pinned" : ""].join(" ").trim() },
      el("button", { type: "button", class: "social-conversation", onclick: () => open(c) },
        el("img", { class: "social-avatar", src: c.avatar, alt: "" }),
        el("span", { class: "social-conversation-text" },
          el("strong", {}, c.self ? el("span", { "data-i18n-skip": "", text: c.name }) : c.name, c.self ? el("span", { class: "badge", text: "我自己" }) : null),
          el("span", { class: "muted small", text: c.last ? c.last.text : c.self ? "发给自己：备忘、草稿、存东西" : c.friend ? "还没有消息" : "已不是好友" })),
        c.unread ? el("span", { class: "social-unread", text: String(c.unread) }) : null),
      el("button", { type: "button", class: "ghost small social-pin" + (c.pinned ? " active" : ""), title: c.pinned ? "取消置顶" : "置顶",
        "aria-pressed": String(Boolean(c.pinned)), text: "📌", onclick: async (event) => {
          event.stopPropagation();
          try { data = await call("PUT", `dm/${encodeURIComponent(c.name)}/pin`, { pinned: !c.pinned }); drawList(); }
          catch (error) { alert(error.message); }
        } }))));
  };
  const refreshList = () => call("GET", "dms").then((result) => { data = result; drawList(); }).catch(() => {});
  const open = async (c) => {
    current = c.name;
    drawList();
    try {
      const result = await call("POST", `dm/${encodeURIComponent(c.name)}`);
      pane.replaceChildren(chatView(result.channel, { onRead: refreshList }),
        el("p", { class: "muted small", text: c.self ? "发给自己的消息只有你能看到，不会发到游戏里；发出的红包没有人会领，到期后自动退还。"
          : "对方在线时消息会以悄悄话发到游戏里；你们在游戏里互相 /msg 的悄悄话也会出现在这里。" }));
      refreshList();
    } catch (error) { pane.replaceChildren(el("p", { class: "error", text: error.message })); }
  };
  drawList();
  const root = el("div", { class: "social-dm" }, list, pane);
  // 发消息 from the friend list or a profile
  const openNamed = (name) => open(data.conversations.find((c) => c.name.toLowerCase() === name.toLowerCase()) || { name });
  const onRequest = (event) => { if (!root.isConnected) { window.removeEventListener("social:dm", onRequest); return; } openNamed(event.detail); };
  window.addEventListener("social:dm", onRequest);
  if (window.socialPendingDm) { const name = window.socialPendingDm; window.socialPendingDm = null; setTimeout(() => { openNamed(name); root.scrollIntoView({ block: "center" }); }, 0); }
  const timer = setInterval(() => { if (!root.isConnected) { clearInterval(timer); return; } refreshList(); }, 15000);
  return root;
}

// ------------------------------------------------------------------ 隐私设置、黑名单、导出

function renderPrivacy(data) {
  const note = message();
  return el("div", { class: "social-privacy" },
    ...Object.entries(data.items).map(([key, label]) => {
      const select = el("select", {}, ...(data.choices[key] || []).map((l) => el("option", { value: l.id, text: l.name })));
      select.value = data.values[key];
      select.addEventListener("change", tryRun(note, () => call("PUT", "privacy", { [key]: select.value }), () => { note.textContent = "已保存。"; }));
      return el("label", { class: "social-privacy-row" }, el("span", { text: label }), select);
    }),
    note, el("p", { class: "muted small", text: "默认全部“仅自己（和 owner）”：别人看不到你的主页、不能关注你、不能给你发私信。拉黑的人在任何设置下都不可以。" }),
    el("p", { class: "muted small", text: "私信本来就只在好友（互相关注）之间；选“仅自己和 owner”就不接收任何人的私信（owner 除外）。" +
      "“只有我关注的人”：你先关注了对方，对方才能关注你（回关）。" }));
}

function renderBlocks(data) {
  const note = message();
  const list = el("ul", { class: "social-people" });
  const draw = (blocks) => {
    list.replaceChildren(...blocks.map((b) => el("li", {}, avatar(b.name, b.avatar), nameLink(b.name),
      el("span", { class: "muted small", text: time(b.since) }),
      el("span", { class: "social-row-tools" }, el("button", { type: "button", class: "ghost small", text: "原谅",
        onclick: tryRun(note, () => call("DELETE", `block/${encodeURIComponent(b.name)}`), (r) => draw(r.blocks)) })))));
    if (!blocks.length) list.append(el("li", { class: "muted small", text: "黑名单是空的。" }));
  };
  draw(data.blocks);
  return el("div", {}, list, note);
}

function renderHistory(data) {
  const note = message();
  return el("div", {},
    el("ul", { class: "social-people" }, ...data.channels.map((c) => el("li", {},
      el("span", { text: c.title }),
      c.left && !c.never ? el("span", { class: "muted small", text: "已退出" }) : null, c.banned ? el("span", { class: "muted small", text: "已被拉黑" }) : null,
      el("span", { class: "social-row-tools" },
        el("button", { type: "button", class: "ghost small", text: "HTML", onclick: tryRun(note, () => exportChannel(c.id, "html")) }),
        el("button", { type: "button", class: "ghost small", text: "TXT", onclick: tryRun(note, () => exportChannel(c.id, "txt")) }))))),
    note, el("p", { class: "muted small", text: `网页只保留最近 ${data.keepDays} 天的消息。被拉黑或退出后，仍可以导出当时能看到的部分。` }));
}

// ------------------------------------------------------------------ 团队

const TEAM_LOG = { create: "创建", contribute: "贡献", upgrade: "升级", subsidy: "补助", refund: "退回", transfer: "转让队长", inactive: "队长长期无活动" };

function teamHeader(team) {
  return el("div", { class: "row gap social-team-head" },
    team.avatar ? el("img", { class: "social-team-avatar", src: team.avatar, alt: "" }) : el("span", { class: "social-team-avatar empty", text: team.name.slice(0, 1) }),
    el("div", {}, el("strong", { text: team.name }),
      el("div", { class: "muted small", text: `${team.level} 级 · ${team.count}/${team.cap} 人 · 副队长 ${team.vices}/${team.viceCap} · 贡献库 ${team.pool}` })));
}

function renderTeam(data, { reload }) {
  const note = message();
  if (!data.team) {
    const name = el("input", { placeholder: "团队名称（2–16 字）", maxlength: "16" });
    return el("div", { class: "social-team" },
      el("h3", { text: "创建团队" }),
      el("div", { class: "row gap" }, name, el("button", { type: "button", text: "创建", onclick: tryRun(note, async () => {
        if (data.createCost && !confirm(`创建团队会消耗 ${data.createCost} ${data.coin}，确定？`)) throw new Error("已取消");
        return call("POST", "teams", { name: name.value });
      }, reload) })),
      el("p", { class: "muted small", text: data.createCost ? `创建消耗 ${data.createCost} ${data.coin}；创建者成为队长。每人只能加入一个团队。` : "创建者成为队长。每人只能加入一个团队。" }),
      note, el("h3", { text: "加入团队" }),
      data.teams.length ? el("ul", { class: "social-teams" }, ...data.teams.map((t) => el("li", {},
        t.avatar ? el("img", { class: "social-team-avatar small", src: t.avatar, alt: "" }) : el("span", { class: "social-team-avatar small empty", text: t.name.slice(0, 1) }),
        el("div", {}, el("strong", { text: t.name }), el("div", { class: "muted small", text: `${t.level} 级 · ${t.members}/${t.cap} 人 · ${t.joinModeName}` }),
          t.joinMode === "condition" ? el("code", { class: "small", text: t.joinCondition }) : null),
        t.joinMode !== "closed" ? el("button", { type: "button", class: "ghost small", text: "加入", onclick: tryRun(note, () => call("POST", `team/${t.id}/join`), reload) }) : null)))
        : el("p", { class: "muted small", text: "还没有团队。" }));
  }
  const team = data.team;
  const leader = team.myRole === "leader";
  return el("div", { class: "social-team" }, teamHeader(team),
    team.notice.trim() ? el("div", { class: "social-team-notice" }, markdown(team.notice, (t) => document.createTextNode(t === "{{name}}" ? (team.members.find((m) => m.role === "leader") || {}).name || t : t)))
      : el("p", { class: "muted small", text: "还没有公告。" }),
    el("h3", { text: "成员" }),
    el("ul", { class: "social-people" }, ...team.members.map((m) => el("li", {}, avatar(m.name, m.avatar), nameLink(m.name),
      el("span", { class: "badge" + (m.role === "leader" ? " accent" : ""), text: m.roleName }),
      el("span", { class: "muted small", text: `贡献 ${m.contributed}` }),
      leader && m.role !== "leader" ? el("span", { class: "social-row-tools" }, el("button", { type: "button", class: "ghost small", text: "转让队长",
        onclick: tryRun(note, async () => { if (!confirm(`把队长转让给 ${m.name}？你会变成副队长（副队长已满时变成队员）。`)) throw new Error("已取消"); return call("POST", "team/transfer", { name: m.name }); }, reload) })) : null))),
    note,
    el("button", { type: "button", class: "ghost danger", text: leader && team.count === 1 ? "解散团队" : "退出团队", onclick: tryRun(note, async () => {
      const text = leader && team.count === 1 ? `你是最后一个成员，退出后团队“${team.name}”会被解散，贡献库里的 ${team.pool} 也会消失。确定？` : `退出团队“${team.name}”？你的贡献记录会保留。`;
      if (!confirm(text)) throw new Error("已取消");
      return call("POST", "team/leave");
    }, reload) }));
}

// laid out like 公共频道: the chat fills the card, title on top, input at the bottom
function renderTeamChannel(data) {
  if (data.all && data.all.length) {   // owners pick any team's channel above the same chat
    const picker = el("select", { "aria-label": "团队频道" }, ...data.all.map((t) => el("option", { value: String(t.channel), text: t.team })));
    const area = el("div", { class: "social-team-channel-area" });
    const show = async () => {
      try {
        const list = await call("GET", "channels");
        const state = list.channels.find((c) => c.id === Number(picker.value));
        area.replaceChildren(state ? chatView(state) : el("p", { class: "muted", text: "这个频道不存在了。" }));
      } catch (error) { area.replaceChildren(el("p", { class: "error", text: error.message })); }
    };
    picker.addEventListener("change", show);
    if (data.channel) picker.value = String(data.channel.id);
    show();
    return el("div", { class: "social-team-channel" },
      el("label", { class: "row gap muted small social-team-picker" }, "owner：可以查看所有团队频道", picker), area);
  }
  if (!data.channel) return el("p", { class: "muted", text: "加入团队后这里是团队频道。" });
  return chatView(data.channel);
}

function renderTeamBoard(data, { reload }) {
  if (!data.team) return el("p", { class: "muted", text: "加入团队后可以贡献代币。" });
  let tab = "all";
  const note = message();
  const amount = el("input", { type: "number", min: "1", step: "1", placeholder: "数量", "aria-label": "贡献数量" });
  const preview = el("p", { class: "muted small" });
  const update = () => {
    const n = Math.floor(Number(amount.value));
    const tax = n > 0 ? Math.floor(n * Math.round(data.taxPercent * 100) / 10000) : 0;
    preview.textContent = n > 0 ? `你付出 ${n}，税 ${tax}，贡献库收到 ${n - tax}。` : `余额 ${data.balance} ${data.coin}；转账税率 ${data.taxPercent}% 也适用于贡献。`;
  };
  amount.addEventListener("input", update);
  update();
  const board = el("div");
  const tabs = el("div", { class: "social-tabs" });
  const draw = () => {
    tabs.replaceChildren(...[["all", "总榜"], ["week", "最近 7 天"]].map(([key, label]) => el("button", { type: "button", class: "chip" + (tab === key ? " active" : ""), text: label, onclick: () => { tab = key; draw(); } })));
    const rows = data[tab];
    board.replaceChildren(rows.length ? el("ol", { class: "social-board" }, ...rows.map((r) => el("li", { class: r.member ? "" : "muted" },
      avatar(r.name, r.avatar), nameLink(r.name), r.member ? null : el("span", { class: "small", text: "（已离开）" }),
      el("strong", { text: String(r.received) })))) : el("p", { class: "muted small", text: "还没有贡献。" }));
  };
  draw();
  return el("div", {},
    el("p", {}, el("strong", { text: data.team.name }), ` · 贡献库 ${data.team.pool} ${data.coin}`),
    el("div", { class: "row gap" }, amount, el("button", { type: "button", text: "贡献", onclick: tryRun(note, async () => {
      const n = Math.floor(Number(amount.value));
      if (!n || !confirm(`向贡献库贡献 ${n} ${data.coin}？`)) throw new Error("已取消");
      return call("POST", "team/contribute", { amount: n });
    }, (r) => { note.textContent = `贡献库收到 ${r.received}${r.tax ? `（税 ${r.tax}）` : ""}。`; setTimeout(reload, 1000); }) })),
    preview, note, tabs, board);
}

function renderTeamAdmin(data, { reload }) {
  if (!data.team) return el("p", { class: "muted", text: "加入团队后，队长和副队长在这里管理团队。" });
  const team = data.team;
  const note = message();
  if (!data.canManage) {
    return el("div", {}, teamHeader(team), el("p", { class: "muted", text: "只有队长和副队长可以管理团队。" }),
      data.isAdmin ? logTable(data, team, note, reload) : null, note);
  }
  const name = el("input", { value: team.name, maxlength: "16" });
  const mode = el("select", {}, ...Object.entries(data.joinModes).map(([id, label]) => el("option", { value: id, text: label })));
  mode.value = team.joinMode;
  const condition = el("textarea", { rows: "3", placeholder: "papi %player_level% >= 10\njcoin >= 1000", spellcheck: "false" });
  condition.value = team.joinCondition;
  const notice = el("textarea", { rows: "6", placeholder: "Markdown", "aria-label": "公告（Markdown）" });
  notice.value = team.notice;
  const avatarInput = el("input", { type: "file", accept: "image/*" });
  avatarInput.addEventListener("change", tryRun(note, () => upload("team/avatar", avatarInput.files[0]), reload));
  const subsidyName = el("select", {}, ...team.members.map((m) => el("option", { value: m.name, text: m.name })));
  const subsidyAmount = el("input", { type: "number", min: "1", placeholder: "数量" });
  const leader = team.myRole === "leader";
  return el("div", { class: "social-team-admin" }, teamHeader(team),
    el("h3", { text: "设置" }),
    el("div", { class: "form-grid" }, el("label", {}, "名称", name), el("label", {}, "加入方式", mode),
      el("label", { class: "wide" }, "加入条件（每行一个，全部满足才能加入）", condition)),
    el("p", { class: "muted small", text: "条件写法：papi %变量% >= 数 [server=服务器ID]（在服务器上查询申请人的变量）、jcoin >= 数（代币余额）。" }),
    el("label", { class: "wide" }, "公告（Markdown）"), markdownToolbar(notice), notice,
    el("div", { class: "row gap wrap" },
      el("button", { type: "button", text: "保存设置", onclick: tryRun(note, () => call("PUT", "team/settings", {
        name: name.value, joinMode: mode.value, joinCondition: condition.value, notice: notice.value }), () => { note.textContent = "已保存。"; }) }),
      el("button", { type: "button", class: "ghost small", text: "公告示例", onclick: () => { notice.value = data.noticeExample; } }),
      el("label", { class: "button ghost small" }, "上传头像", avatarInput),
      el("span", { class: "muted small", text: "头像裁成正方形（最大 1000×1000），并生成 100×100 缩略图。" })),
    el("h3", { text: "贡献库" }),
    data.hasCoins ? el("div", { class: "row gap wrap" },
      team.upgradeCost !== null ? el("button", { type: "button", class: "ghost", text: `升到 ${team.level + 1} 级（${team.upgradeCost} ${data.coin}）`,
        onclick: tryRun(note, async () => { if (!confirm(`从贡献库花费 ${team.upgradeCost} 升级？升级后最多 ${Math.floor(10 + 5 * (team.level + 1))} 人、${Math.floor(2 + 0.2 * (team.level + 1))} 个副队长。`)) throw new Error("已取消"); return call("POST", "team/upgrade"); }, reload) })
        : el("span", { class: "muted small", text: `已经是最高等级 ${team.maxLevel}` }),
      el("span", { class: "muted small", text: "补助：" }), subsidyName, subsidyAmount,
      el("button", { type: "button", class: "ghost", text: "发放", onclick: tryRun(note, async () => {
        const n = Math.floor(Number(subsidyAmount.value));
        if (!n || !confirm(`从贡献库补助 ${subsidyName.value} ${n}（收税 ${data.taxPercent}%）？`)) throw new Error("已取消");
        return call("POST", "team/subsidy", { name: subsidyName.value, amount: n });
      }, reload) })) : el("p", { class: "muted small", text: "没有安装代币模块，贡献库不可用。" }),
    el("h3", { text: "成员管理" }),
    el("ul", { class: "social-people" }, ...team.members.filter((m) => m.role !== "leader").map((m) => el("li", {}, nameLink(m.name),
      el("span", { class: "badge", text: m.roleName }),
      el("span", { class: "social-row-tools" },
        leader ? el("button", { type: "button", class: "ghost small", text: m.role === "vice" ? "设为队员" : "设为副队长",
          onclick: tryRun(note, () => call("POST", "team/role", { name: m.name, role: m.role === "vice" ? "member" : "vice" }), reload) }) : null,
        leader || m.role === "member" ? el("button", { type: "button", class: "ghost small danger", text: "移出",
          onclick: tryRun(note, async () => { if (!confirm(`把 ${m.name} 移出团队？TA 的贡献记录会保留。`)) throw new Error("已取消"); return call("POST", "team/remove", { name: m.name }); }, reload) }) : null)))),
    note, logTable(data, team, note, reload));
}

function logTable(data, team, note, reload) {
  const rows = data.log || [];
  return el("div", {},
    el("h3", { text: `贡献库记录（保留 ${data.logDays} 天）` }),
    data.isAdmin && rows.length ? el("button", { type: "button", class: "ghost small danger", text: "删除全部记录（owner）",
      onclick: tryRun(note, async () => { if (!confirm("删除这个团队的全部贡献库记录？")) throw new Error("已取消"); return call("DELETE", `team/${team.id}/log`, {}); }, reload) }) : null,
    rows.length ? el("table", { class: "social-table" },
      el("tr", {}, el("th", { text: "时间" }), el("th", { text: "谁" }), el("th", { text: "类型" }), el("th", { text: "变动" }), el("th", { text: "库存" }), el("th", { text: "说明" }), data.isAdmin ? el("th", { text: "" }) : null),
      ...rows.map((r) => el("tr", {},
        el("td", { class: "nowrap small", text: time(r.at) }), el("td", { text: r.actor }), el("td", { text: TEAM_LOG[r.kind] || r.kind }),
        el("td", { class: r.amount < 0 ? "jcoin-minus" : "jcoin-plus", text: r.amount > 0 ? `+${r.amount}` : String(r.amount) }),
        el("td", { text: String(r.pool) }), el("td", { class: "muted small", text: [r.other, r.note].filter(Boolean).join(" · ") }),
        data.isAdmin ? el("td", {}, el("button", { type: "button", class: "link small", text: "删除",
          onclick: tryRun(note, () => call("DELETE", `team/${team.id}/log`, { ids: [r.id] }), reload) })) : null)))
      : el("p", { class: "muted small", text: "还没有记录。" }));
}

export const RENDERERS = {
  social_profile: renderProfile,
  social_channel: renderChannel,
  social_friends: renderFriends,
  social_dm: renderDm,
  social_privacy: renderPrivacy,
  social_blocks: renderBlocks,
  social_history: renderHistory,
  social_team: renderTeam,
  social_team_channel: renderTeamChannel,
  social_team_board: renderTeamBoard,
  social_team_admin: renderTeamAdmin,
};

export { download };
