// 组件箱（编辑状态）：标签页的新建 / 改名 / 排序 / 隐藏，把组件放进当前标签页，
// 在 10 列的正方形网格上拖动位置、拖动右下角改大小（拖动时才显示网格线），每个组件的间隙。
// 外观（主题、全局间隙）在“自定义 CSS”组件里，退出登录和其它设备在“会话管理”组件里。
// 点顶栏右上角按钮进入，再点一次保存并使用。
"use strict";
import { LOCAL_KEY, api, applyTheme, confirmDialog, el, me } from "./core.js";
import { SHARE_TAB, board, cardFrame, keepLoaded, narrow, placeCard, renderTabsBar, shareVisible, view, widgetBody } from "./dashboard.js";
import { COLUMNS, freeSpot, mobileOrder, newTabId, resolve, rows, unassigned, widgetInfo } from "./layout.js";

let draft = null;
let onFinish = null;

export function isEditing() {
  return view.editing;
}

export function startDesign(done) {
  draft = structuredClone(me.settings);
  onFinish = done;
  keepLoaded();
  view.editing = true;
  document.body.classList.add("designing");
  const button = document.getElementById("design");
  button.textContent = "保存并使用";
  button.classList.add("active");
  draw();
}

export async function finishDesign(save) {
  const button = document.getElementById("design");
  if (save) {
    button.disabled = true;
    try {
      if (me.canSync) {
        me.settings = (await api("PUT", "/api/settings", draft)).settings;
      } else {
        localStorage.setItem(LOCAL_KEY, JSON.stringify(draft));
        me.settings = draft;
      }
    } catch (error) {
      button.disabled = false;
      const message = document.querySelector(".design-message");
      if (message) message.textContent = "保存失败：" + error.message;
      return;
    }
    button.disabled = false;
  }
  view.editing = false;
  draft = null;
  document.body.classList.remove("designing");
  button.textContent = "组件箱";
  button.classList.remove("active");
  applyTheme(me.settings.theme);
  if (onFinish) onFinish();
}

function activeTab() {
  const layout = draft.layout;
  let tab = layout.tabs.find((t) => t.id === view.tab);
  if (!tab) {
    tab = layout.tabs[0];
    view.tab = tab ? tab.id : "";
  }
  return tab;
}

function pick(tabId) {
  if (tabId === SHARE_TAB) return;
  view.tab = tabId;
  draw();
}

function draw() {
  renderTabsBar(draft.layout, pick);
  const tab = activeTab();
  document.getElementById("app").replaceChildren(panel(tab),
    !tab ? el("p", { class: "muted", text: "先新建一个标签页。" }) : narrow.matches ? mobileList(tab) : editBoard(tab));
}

export function redrawDesign() {
  if (draft) draw();
}

// 手机上的组件箱（2.11.0-beta.3）：只排顺序、放进 / 移出组件；电脑上的位置和长宽不变（新放进的组件在电脑上排到空位）
function mobileList(tab) {
  const known = new Map(me.widgets.map((w) => [w.id, w]));
  tab.widgets = tab.widgets.filter((item) => known.has(item.id));
  const order = mobileOrder(tab, tab.widgets);
  if (!order.length) return el("p", { class: "muted", text: `“${tab.name}”里还没有组件。点上面“未分配的组件”放进来。` });
  const move = (index, delta) => () => {
    const ids = order.map((item) => item.id);
    [ids[index], ids[index + delta]] = [ids[index + delta], ids[index]];
    tab.order = ids;
    draw();
  };
  return el("ol", { class: "mobile-order" }, ...order.map((item, index) => {
    const widget = known.get(item.id);
    return el("li", {},
      el("span", { class: "mobile-order-name" }, el("strong", { text: widget.title }), el("span", { class: "muted small", text: widget.description })),
      el("span", { class: "row gap" },
        el("button", { type: "button", class: "ghost small", text: "↑", "aria-label": "上移", disabled: index ? null : "", onclick: move(index, -1) }),
        el("button", { type: "button", class: "ghost small", text: "↓", "aria-label": "下移", disabled: index < order.length - 1 ? null : "", onclick: move(index, 1) }),
        el("button", { type: "button", class: "ghost small danger", text: "移除", title: "移出这个标签页（回到未分配）", onclick: () => {
          tab.widgets.splice(tab.widgets.indexOf(item), 1);
          if (tab.order) tab.order = tab.order.filter((id) => id !== item.id);
          draw();
        } })));
  }));
}

// ------------------------------------------------------------------ panel

function section(title, ...children) {
  return el("section", { class: "design-section" }, el("h3", { text: title }), ...children);
}

function tabRows() {
  const layout = draft.layout;
  const list = el("ul", { class: "tab-list" });
  layout.tabs.forEach((tab, index) => {
    const name = el("input", { value: tab.name, maxlength: "16", "aria-label": "标签页名称" });
    name.addEventListener("change", () => { tab.name = name.value.trim().slice(0, 16) || "未命名"; draw(); });
    const hidden = el("input", { type: "checkbox" });
    hidden.checked = tab.hidden;
    hidden.addEventListener("change", () => { tab.hidden = hidden.checked; draw(); });
    const move = (delta) => () => {
      const target = index + delta;
      if (target < 0 || target >= layout.tabs.length) return;
      [layout.tabs[index], layout.tabs[target]] = [layout.tabs[target], layout.tabs[index]];
      draw();
    };
    list.append(el("li", { class: tab.id === view.tab ? "current" : "" },
      el("button", { type: "button", class: "ghost small", text: "编辑", title: "在下方编辑这个标签页的组件", onclick: () => pick(tab.id) }),
      name,
      el("label", { class: "inline" }, hidden, "隐藏"),
      el("span", { class: "muted small", text: `${tab.widgets.length} 个组件` }),
      el("button", { type: "button", class: "ghost small", text: "←", "aria-label": "左移", onclick: move(-1) }),
      el("button", { type: "button", class: "ghost small", text: "→", "aria-label": "右移", onclick: move(1) }),
      el("button", {
        type: "button", class: "ghost small danger", text: "删除", disabled: layout.tabs.length <= 1 ? "" : null,
        onclick: async () => {
          if (tab.widgets.length && !(await confirmDialog("删除标签页", `删除标签页“${tab.name}”？其中的 ${tab.widgets.length} 个组件会回到“未分配”。`, { ok: "删除", danger: true }))) return;
          layout.tabs.splice(index, 1);
          draw();
        },
      })));
  });
  if (me.share) {
    const hidden = el("input", { type: "checkbox" });
    hidden.checked = layout.share.hidden;
    hidden.addEventListener("change", () => { layout.share.hidden = hidden.checked; draw(); });
    list.append(el("li", { class: "fixed" }, el("span", { class: "badge", text: "固定在最后" }),
      el("strong", { text: "文件分享" }), el("label", { class: "inline" }, hidden, "隐藏")));
  }
  const add = el("button", {
    type: "button", class: "ghost", text: "＋ 新建标签页", disabled: layout.tabs.length >= 12 ? "" : null,
    onclick: () => {
      const id = newTabId(layout);
      layout.tabs.push({ id, name: `标签页 ${layout.tabs.length + 1}`, hidden: false, widgets: [] });
      view.tab = id;
      draw();
    },
  });
  return [list, add];
}

function palette(tab) {
  const free = unassigned(draft.layout);
  if (!tab) return el("p", { class: "muted", text: "先新建一个标签页。" });
  if (!free.length) return el("p", { class: "muted", text: "所有组件都已经放进标签页了。移除某个组件后它会回到这里。" });
  return el("div", { class: "chips" }, ...free.map((widget) => el("button", {
    type: "button", class: "chip", title: widget.description,
    text: `＋ ${widget.title}`,
    onclick: () => {
      const before = mobileOrder(tab, tab.widgets).map((item) => item.id);
      const spot = freeSpot(tab.widgets, widget.w, widget.h);
      tab.widgets.push({ id: widget.id, x: spot.x, y: spot.y, w: widget.w, h: widget.h, gap: null });
      if (narrow.matches) tab.order = [...before, widget.id];   // 手机上放进来的排在最后
      draw();
    },
  })));
}

function panel(tab) {
  return el("div", { class: "design-panel card" },
    el("header", { class: "design-head" },
      el("h2", { text: "组件箱" }),
      el("span", { class: "muted small", text: me.canSync ? "保存后在你所有设备上同步；布局只属于你，不会分享给别人。" : "游客的设计只保存在这个浏览器里。" }),
      el("span", { class: "row gap" },
        el("button", { type: "button", class: "ghost", text: "放弃修改", onclick: () => finishDesign(false) }),
        el("button", { type: "button", text: "保存并使用", onclick: () => finishDesign(true) }))),
    el("p", { class: "error design-message", role: "alert" }),
    el("div", { class: "design-grid" },
      section("标签页", ...tabRows()),
      section(tab ? `未分配的组件（点击放进“${tab.name}”）` : "未分配的组件", palette(tab),
        el("p", { class: "muted small", text: narrow.matches
          ? "手机上组件排成一列：这里只调整顺序和放进 / 移出组件，电脑上的位置和大小不会改变。"
          : "每个组件只能放在一个标签页里。拖动组件标题栏移动位置，拖动右下角改变大小；组件之间不会重叠。外观在“自定义 CSS”组件里，退出登录在“会话管理”组件里。" }))));
}

// ------------------------------------------------------------------ board

// OP / owner：组件依赖的后台模块、至少一台 MC 服务器需要装的插件（或者只依赖网页）。
function dependencyBox(widget) {
  const deps = widget.dependencies;
  const needsServer = deps.plugins.length > 0;
  return el("div", { class: "design-deps", hidden: "" },
    el("p", {}, el("strong", { text: "后台模块：" }), deps.modules.map((m) => `module_${m}`).join("、")),
    el("p", {}, el("strong", { text: "MC 服务器：" }), needsServer
      ? `至少一台服务器装有 ${deps.plugins.join("、")}` : "不需要（只依赖网页）"),
    deps.optional.length ? el("p", { class: "muted", text: `可选（装了会多一些功能）：${deps.optional.join("、")}` }) : null);
}

const GAP_STATES = [null, true, false];
const GAP_TEXT = { null: "间隙：跟随全局", true: "间隙：留出", false: "间隙：贴紧" };

function editBoard(tab) {
  const known = new Map(me.widgets.map((w) => [w.id, w]));
  tab.widgets = tab.widgets.filter((item) => known.has(item.id));
  const grid = board(tab.widgets, 4);
  grid.classList.add("editing");
  const cards = new Map();
  const refresh = () => {
    for (const item of tab.widgets) placeCard(cards.get(item), item, draft.layout);
    grid.style.setProperty("--rows", String(rows(tab.widgets) + 4));
  };
  for (const item of tab.widgets) {
    const widget = known.get(item.id);
    const { card, header, body } = cardFrame(widget, item, draft.layout);
    cards.set(item, card);
    const size = el("span", { class: "size-label", text: `${item.w}×${item.h}` });
    const gapButton = el("button", { type: "button", class: "ghost small", text: GAP_TEXT[item.gap],
      onclick: () => { item.gap = GAP_STATES[(GAP_STATES.indexOf(item.gap) + 1) % 3]; gapButton.textContent = GAP_TEXT[item.gap]; refresh(); } });
    const deps = widget.dependencies ? dependencyBox(widget) : null;
    const depsButton = deps ? el("button", { type: "button", class: "ghost small", text: "依赖", "aria-expanded": "false",
      title: "这个组件依赖的后台模块和服务器插件", onclick: () => {
        deps.hidden = !deps.hidden;
        depsButton.setAttribute("aria-expanded", String(!deps.hidden));
        depsButton.classList.toggle("active", !deps.hidden);
      } }) : null;
    header.append(size, el("span", { class: "card-tools" }, depsButton, gapButton,
      el("button", { type: "button", class: "ghost small danger", text: "移除", title: "移出这个标签页（回到未分配）",
        onclick: () => { tab.widgets.splice(tab.widgets.indexOf(item), 1); draw(); } })));
    // The real widget, under a grey shade the mouse cannot pass through, so
    // the size can be judged with the actual content.
    const live = widgetBody(item.id);
    live.inert = true;
    body.replaceWith(el("div", { class: "design-preview" }, live, deps,
      el("div", { class: "design-shade", title: widget.description },
        el("span", { class: "design-shade-text", text: `${widget.description} · 最小 ${widget.minW}×${widget.minH} 格` }))));
    const handle = el("span", { class: "resize-handle", title: "拖动改变大小", "aria-hidden": "true" });
    card.append(handle);
    header.classList.add("drag-handle");
    header.addEventListener("pointerdown", (event) => {
      if (event.target.closest("button")) return;
      startDrag(event, grid, tab, item, "move", refresh, size);
    });
    handle.addEventListener("pointerdown", (event) => startDrag(event, grid, tab, item, "resize", refresh, size));
    grid.append(card);
  }
  return grid;
}

function startDrag(event, grid, tab, item, mode, refresh, size) {
  event.preventDefault();
  const cell = grid.getBoundingClientRect().width / COLUMNS;
  const info = widgetInfo(item.id);
  const origin = { x: event.clientX, y: event.clientY };
  const snapshot = tab.widgets.map((w) => ({ ...w }));
  const start = { ...item };
  grid.classList.add("lines");
  grid.setPointerCapture(event.pointerId);
  const move = (e) => {
    const dx = Math.round((e.clientX - origin.x) / cell);
    const dy = Math.round((e.clientY - origin.y) / cell);
    // Start again from the snapshot each time, so pushed widgets spring back.
    tab.widgets.forEach((w, i) => Object.assign(w, snapshot[i]));
    if (mode === "move") {
      item.x = Math.max(0, Math.min(COLUMNS - item.w, start.x + dx));
      item.y = Math.max(0, start.y + dy);
    } else {
      item.w = Math.max(info.minW, Math.min(COLUMNS - item.x, start.w + dx));
      item.h = Math.max(info.minH, start.h + dy);
    }
    resolve(tab.widgets, item);
    size.textContent = `${item.w}×${item.h}`;
    refresh();
  };
  const end = () => {
    grid.classList.remove("lines");
    grid.removeEventListener("pointermove", move);
    grid.removeEventListener("pointerup", end);
    grid.removeEventListener("pointercancel", end);
  };
  grid.addEventListener("pointermove", move);
  grid.addEventListener("pointerup", end);
  grid.addEventListener("pointercancel", end);
}

export { shareVisible };
