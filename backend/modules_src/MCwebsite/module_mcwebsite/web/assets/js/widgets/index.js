// 组件 id → 渲染函数。新增组件：在 widgets/ 下写渲染函数，再在这里登记。
"use strict";
import { account, map, online, plugins, server, site } from "./basic.js";
import { renderExport } from "./export.js";
import { renderInventories, renderOwnInventory } from "./inventory.js";
import { renderAdmin, renderSecurity } from "./security.js";
import { renderSkinWidget } from "./skin.js";

export const RENDERERS = {
  server, account, map, online, plugins, site,
  skin: renderSkinWidget,
  inventory: renderOwnInventory,
  inventories: renderInventories,
  export: renderExport,
  security: renderSecurity,
  admin: renderAdmin,
};
