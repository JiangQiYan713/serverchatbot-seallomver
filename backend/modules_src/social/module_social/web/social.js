// module_social 的网页组件：个人主页、公共频道、关注与好友、私信、隐私设置、黑名单、聊天记录导出、
// 团队组件在 teams.js。由 module_MCwebsite 在第一次用到时加载。
"use strict";
import { api, el, openDialog, size, time } from "/assets/js/core.js";
import { chatView, exportChannel } from "./chat.js";
import { avatar, blockButton, call, confirmDialog, confirmed, download, errorDialog, forgiveDialog, markdown, message, nameLink, openDirectMessage, openProfile, promptDialog, tryRun, upload } from "./common.js";
import { markdownToolbar } from "./composer.js";
import { TEAM_RENDERERS } from "./teams.js";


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
  // the 3D skin in the popup's side column (background, pose, light: my own 皮肤 ⚙ settings)
  const showSkin = el("input", { type: "checkbox" });
  showSkin.checked = data.showSkin !== false;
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
      data.cssSlots && data.cssSlots.length ? el("label", {}, "主页外观", look) : null,
      el("label", { class: "check", title: "背景、动作、光照用你在“皮肤”组件 ⚙ 里的设置" }, showSkin, "在主页左侧栏显示 3D 皮肤")),
    data.cssSlots && data.cssSlots.length ? el("p", { class: "muted small", text: "别人打开你的主页时，整个主页弹窗都用这里选的 CSS 显示；选的外观没有 CSS（网页默认外观或空槽位）时，用查看者自己的外观。外部图片链接和 @import 不会生效；背景图请上传为附件后用 url(\"/api/ext/social/file/编号\")。" }) : "",
    el("div", { class: "social-birthday" }, el("strong", { text: "生日" }), birthday),
    el("div", { class: "row gap wrap" },
      el("button", { type: "button", class: "ghost small", text: "插入示例模板", onclick: async () => {
        if (text.value.trim() && !(await confirmDialog("插入示例模板", "用示例模板替换现在的内容？", { ok: "替换" }))) return;
        text.value = data.template; showPreview();
      } }),
      el("button", { type: "button", class: "ghost small", text: "调用他人的 Markdown", onclick: async () => {
        const who = await promptDialog("调用他人的 Markdown", "调用谁的个人主页 Markdown？（对方需要在隐私设置里允许）", { placeholder: "游戏名", ok: "调用" });
        if (!who) return;
        try {
          const result = await call("GET", `profile/${encodeURIComponent(who.trim())}/markdown`);
          if (text.value.trim() && !(await confirmDialog("调用他人的 Markdown", `用 ${result.from} 的 Markdown 替换现在的内容？`, { ok: "替换" }))) return;
          text.value = result.markdown; showPreview();
        } catch (error) { note.textContent = error.message; }
      } }),
      el("span", { class: "muted small", text: "变量写成 {{名称}}，见示例模板（也列出了全部格式）；预览里变量显示为代码。" })),
    markdownToolbar(text), el("div", { class: "social-md-split" }, text, preview), note);
  view.foot.append(el("button", { type: "button", text: "保存", onclick: tryRun(note, () => call("PUT", "profile", {
    markdown: text.value, gender: gender.value, status: status.value, cssSlot: Number(look.value), showSkin: showSkin.checked }), () => { note.textContent = "已保存。"; }) }));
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
            await confirmed("删除附件", `删除附件 ${a.filename}？引用它的地方会显示“没有附件”。`, { ok: "删除" });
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
          catch (error) { errorDialog(error); }
        } }))));
  };
  const refreshList = () => call("GET", "dms").then((result) => { data = result; drawList(); }).catch(() => {});
  // 1.9.0-beta.3：组件窄时只显示一栏：先是会话列表，点进去看对话，“← 会话列表”返回
  const back = () => el("div", { class: "row gap social-dm-head" },
    el("button", { type: "button", class: "ghost small social-dm-back", text: "← 会话列表", onclick: () => root.classList.remove("chatting") }));
  const open = async (c) => {
    current = c.name;
    drawList();
    root.classList.add("chatting");
    try {
      const result = await call("POST", `dm/${encodeURIComponent(c.name)}`);
      pane.replaceChildren(back(), chatView(result.channel, { onRead: refreshList }),
        el("p", { class: "muted small", text: c.self ? "发给自己的消息只有你能看到，不会发到游戏里；发出的红包没有人会领，到期后自动退还。"
          : "对方在线时消息会以悄悄话发到游戏里；你们在游戏里互相 /msg 的悄悄话也会出现在这里。" }));
      refreshList();
    } catch (error) { pane.replaceChildren(back(), el("p", { class: "error", text: error.message })); }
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
        onclick: async () => { if (await forgiveDialog(b.name)) await tryRun(note, () => call("DELETE", `block/${encodeURIComponent(b.name)}`), (r) => draw(r.blocks))(); } })))));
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

export const RENDERERS = {
  social_profile: renderProfile,
  social_channel: renderChannel,
  social_friends: renderFriends,
  social_dm: renderDm,
  social_privacy: renderPrivacy,
  social_blocks: renderBlocks,
  social_history: renderHistory,
  ...TEAM_RENDERERS,
};

export { download };
