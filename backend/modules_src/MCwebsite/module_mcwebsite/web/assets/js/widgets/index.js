// 组件 id → 渲染函数 render(data, { reload })。新增组件：在 widgets/ 下写渲染函数，再在这里登记，
// 并在后台 widgets/catalog.py 的 WIDGETS 里加上它（名称、权限、最小 / 默认格数）。
"use strict";
import { account, online, server, site } from "./basic.js";
import { renderCss } from "./css.js";
import { renderFeedback } from "./feedback.js";
import { renderInventories, renderOwnInventory } from "./inventory.js";
import { renderLeaderboard } from "./leaderboard.js";
import { renderMap } from "./map.js";
import { renderAdmin, renderAudit, renderSecurity } from "./security.js";
import { renderSessions } from "./sessions.js";
import { renderSkinWidget } from "./skin.js";

export const RENDERERS = {
  server, account, online, site,
  sessions: renderSessions,
  map: renderMap,
  skin: renderSkinWidget,
  inventory: renderOwnInventory,
  inventories: renderInventories,
  security: renderSecurity,
  admin: renderAdmin,
  audit: renderAudit,
  css: renderCss,
  feedback: renderFeedback,
  leaderboard: renderLeaderboard,
};
