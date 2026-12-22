// module_FAWE：结构文件编辑（预览弹窗的“编辑”页）：方块、生物群系、实体分别修改，另存为新文件上传。
// 方块规则在 3D 预览里实时生效（和后台保存的结果一致）；生物群系不显示在 3D 里；删除的实体从预览里消失。
// 保存时后台重新检查（和上传一样：大小、命令方块、限额），新出现的方块和生物群系还要服务器确认存在。
"use strict";
import { el } from "/assets/js/core.js";
import { BLOCK_STATE, RESOURCE, baseOf, normalizeState } from "./edit-rules.js";

let listId = 0;
const short = (id) => String(id).replace(/^minecraft:/, "");
const plural = (n) => Number(n).toLocaleString();

export function buildEditor(ctx) {
  const { data, editor } = ctx;
  const root = el("div", { class: "fawe-editor" });
  const rules = [];               // { from, to, keepState, box }
  let matched = [];
  const biomeRules = new Map();   // from → to
  let biomeAll = "";
  const removed = new Set();      // entity index
  const removedTypes = new Set();
  const message = el("p", { class: "small", role: "status" });

  // ---------------------------------------------------------------- suggestions
  const paletteList = el("datalist", { id: `fawe-palette-${++listId}` });
  const blockList = el("datalist", { id: `fawe-blocks-${listId}` });
  const biomeList = el("datalist", { id: `fawe-biomes-${listId}` });
  const inFile = [...new Set(data.names.filter(Boolean).map(baseOf))].sort();
  const options = (values) => values.map((v) => el("option", { value: v }));
  paletteList.append(el("option", { value: "*", label: "所有方块（含空气）" }), ...options(inFile),
    ...options([...new Set(data.names.filter((n) => n && n.includes("[")).map(normalizeState))].sort().slice(0, 500)));
  blockList.append(...options(inFile));
  biomeList.append(...options(data.biomeNames.filter(Boolean)));
  const registryNote = el("p", { class: "muted small", text: "读取这台服务器的方块列表…" });
  let properties = null;          // 方块 → 状态名（保留状态时只保留新方块也有的）
  const registryReady = editor.registry().then((registry) => {
    properties = registry.properties && Object.keys(registry.properties).length ? registry.properties : null;
    blockList.replaceChildren(...options(registry.blocks || []));
    biomeList.replaceChildren(...options(registry.biomes || []));
    registryNote.textContent = `输入时会提示这台服务器的 ${(registry.blocks || []).length} 种方块、${(registry.biomes || []).length} 种生物群系。`;
  }).catch((error) => { registryNote.textContent = `不能读取服务器的方块列表（${error.message}）：只提示文件里有的方块。`; });
  void registryReady;

  // ---------------------------------------------------------------- blocks
  const from = el("input", { type: "text", list: paletteList.id, placeholder: "minecraft:stone 或 *", "aria-label": "要替换的方块" });
  const to = el("input", { type: "text", list: blockList.id, placeholder: "minecraft:stone_bricks", "aria-label": "换成" });
  const keep = el("input", { type: "checkbox" });
  keep.checked = true;
  const useBox = el("input", { type: "checkbox" });
  const corners = [0, 1].map((c) => [0, 1, 2].map((i) => el("input", { type: "number", class: "fawe-num", step: "1",
    value: String(c ? data.size[i] - 1 : 0), "aria-label": `${c ? "终点" : "起点"} ${"XYZ"[i]}` })));
  const boxFields = el("div", { class: "fawe-box", hidden: "" },
    ...corners.map((inputs, c) => el("div", { class: "row gap" }, el("span", { class: "muted small", text: c ? "到" : "从" }), ...inputs)));
  let clickMode = "from";         // from / corner0 / corner1
  const clickHint = el("p", { class: "muted small" });
  const picked = el("p", { class: "small" });
  const box = () => (useBox.checked ? corners.map((inputs) => inputs.map((i) => Math.round(Number(i.value) || 0))) : null);
  const showBox = () => ctx.setSelection(box());
  useBox.addEventListener("change", () => { boxFields.hidden = !useBox.checked; showBox(); setHint(); });
  for (const inputs of corners) for (const input of inputs) input.addEventListener("input", showBox);
  function setHint() {
    clickHint.textContent = clickMode === "from" ? "在 3D 里单击一个方块：把它填到“要替换的方块”。"
      : `在 3D 里单击范围的${clickMode === "corner0" ? "第一个" : "第二个"}角（方块本身）。`;
  }
  setHint();
  ctx.onClick((hit) => {
    if (!hit) return;
    if (clickMode === "from") {
      const state = ctx.stateOf(hit.index) || "";
      from.value = baseOf(state);
      picked.replaceChildren(...[el("span", { class: "muted", text: `点中 ${hit.pos.join(", ")}：${state} ` }),
        state.includes("[") ? el("button", { type: "button", class: "ghost small", text: "只替换这个状态",
          onclick: () => { from.value = normalizeState(state); } }) : null].filter(Boolean));
      return;
    }
    const c = clickMode === "corner0" ? 0 : 1;
    corners[c].forEach((input, i) => { input.value = String(hit.pos[i]); });
    clickMode = c === 0 ? "corner1" : "from";
    showBox(); setHint();
  });
  const pickBox = el("button", { type: "button", class: "ghost small", text: "在 3D 里点两个角", onclick: () => {
    useBox.checked = true; boxFields.hidden = false; clickMode = "corner0"; setHint(); showBox(); ctx.focus();
  } });
  const ruleList = el("ol", { class: "fawe-rules" });
  const blockError = el("p", { class: "error small", role: "alert" });
  const add = el("button", { type: "button", text: "添加替换", onclick: () => {
    blockError.textContent = "";
    const source = from.value.trim().toLowerCase().replace(/\s+/g, "");
    const target = to.value.trim().toLowerCase().replace(/\s+/g, "");
    if (source !== "*" && !BLOCK_STATE.test(source)) { blockError.textContent = "要替换的方块无效"; return; }
    if (!BLOCK_STATE.test(target)) { blockError.textContent = "换成的方块无效（例如 minecraft:stone_bricks）"; return; }
    if (rules.length >= 200) { blockError.textContent = "最多 200 条"; return; }
    rules.push({ from: source === "*" ? "*" : normalizeState(source), to: normalizeState(target), keepState: keep.checked,
      box: box() });
    from.value = ""; to.value = ""; picked.replaceChildren();
    changed();
  } });
  function drawRules() {
    ruleList.replaceChildren(...rules.map((rule, i) => el("li", {},
      el("span", { class: "fawe-rule" }, rule.from === "*" ? el("span", { text: "所有方块" }) : el("span", { text: short(rule.from) }),
        el("span", { text: " → " }), el("span", { text: short(rule.to) }),
        rule.keepState && !rule.to.includes("[") ? el("span", { text: "（保留状态）" }) : null,
        rule.box ? el("span", { text: `，范围 ${rule.box[0].join(",")} 到 ${rule.box[1].join(",")}` }) : null),
      el("span", { class: matched[i] === 0 ? "error small" : "muted small", text: matched[i] === undefined ? ""
        : matched[i] === 0 ? "没有匹配的方块" : `${plural(matched[i])} 格` }),
      el("button", { type: "button", class: "ghost small", text: "撤销", "aria-label": "撤销这条替换", onclick: () => {
        rules.splice(i, 1); changed();
      } }))));
  }
  root.append(paletteList, blockList, biomeList,
    el("h4", { text: "方块" }),
    el("div", { class: "fawe-form" },
      el("label", {}, el("span", { class: "small", text: "要替换的方块" }), from),
      el("label", {}, el("span", { class: "small", text: "换成" }), to),
      el("label", { class: "check small" }, keep, el("span", { text: "保留方块状态（朝向、半砖上下等，只保留新方块也有的）" })),
      el("label", { class: "check small" }, useBox, el("span", { text: "只改一个范围（结构内坐标，两个角都包含）" })),
      boxFields, el("div", { class: "row gap wrap" }, add, pickBox), picked, clickHint, blockError),
    registryNote, ruleList);

  // ---------------------------------------------------------------- biomes
  const biomeBox = el("div", { class: "fawe-biomes" });
  if (data.biomeNames.filter(Boolean).length) {
    const unit = data.biomeColumns ? "列" : "格";
    const allInput = el("input", { type: "text", list: biomeList.id, placeholder: "例如 minecraft:desert" });
    const rowInputs = [];
    const rows = data.biomeNames.map((name, i) => {
      if (!name) return null;
      const input = el("input", { type: "text", list: biomeList.id, placeholder: "换成…", "aria-label": `${name} 换成` });
      rowInputs.push(input);
      input.addEventListener("change", () => {
        const value = input.value.trim().toLowerCase();
        if (value && !RESOURCE.test(value)) { input.setCustomValidity("生物群系无效"); input.reportValidity(); return; }
        input.setCustomValidity("");
        if (value) biomeRules.set(name.toLowerCase(), normalizeState(value)); else biomeRules.delete(name.toLowerCase());
        summary();
      });
      return el("li", {}, el("span", { class: "fawe-material", text: short(name) }),
        el("span", { class: "muted small", text: `${plural(data.biomeCounts[i] || 0)} ${unit}` }), input);
    });
    allInput.addEventListener("change", () => {
      const value = allInput.value.trim().toLowerCase();
      if (value && !RESOURCE.test(value)) { allInput.setCustomValidity("生物群系无效"); allInput.reportValidity(); return; }
      allInput.setCustomValidity("");
      biomeAll = value ? normalizeState(value) : "";
      for (const input of rowInputs) input.disabled = Boolean(biomeAll);
      summary();
    });
    biomeBox.append(el("ol", { class: "fawe-biome-list" }, ...rows.filter(Boolean)),
      el("label", { class: "fawe-biome-all" }, el("span", { class: "small", text: "全部换成" }), allInput),
      el("p", { class: "muted small", text: "生物群系不显示在 3D 预览里；粘贴时要用 //paste -b 才会带上生物群系。" }));
  } else {
    biomeBox.append(el("p", { class: "muted small", text: "这个文件没有保存生物群系（复制时没有用 //copy -b）。" }));
  }
  root.append(el("h4", { text: "生物群系" }), biomeBox);

  // ---------------------------------------------------------------- entities
  const entityBox = el("div", { class: "fawe-entities" });
  function visibleEntities() {
    return data.entities.filter((e) => !removed.has(e.index) && !removedTypes.has(normalizeState(e.id)));
  }
  function drawEntities() {
    if (!data.entityCount) { entityBox.replaceChildren(el("p", { class: "muted small", text: "这个文件没有实体（复制时没有用 //copy -e）。" })); return; }
    const types = new Map();
    for (const e of data.entities) {
      const id = normalizeState(e.id || "unknown");
      types.set(id, [...(types.get(id) || []), e]);
    }
    const typeRows = [...types.entries()].sort((a, b) => b[1].length - a[1].length).map(([id, list]) => {
      const gone = removedTypes.has(id);
      return el("li", {}, el("span", { class: "fawe-material" + (gone ? " removed" : ""), text: short(id) }),
        el("span", { class: "muted small", text: `× ${list.length}` }),
        el("button", { type: "button", class: "ghost small" + (gone ? "" : " danger"), text: gone ? "恢复" : "全部删除", onclick: () => {
          if (gone) removedTypes.delete(id); else removedTypes.add(id);
          entitiesChanged();
        } }));
    });
    const single = data.entities.slice(0, 300).filter((e) => !removedTypes.has(normalizeState(e.id))).map((e) => {
      const box = el("input", { type: "checkbox", "aria-label": `删除 ${e.id} ${e.index}` });
      box.checked = removed.has(e.index);
      box.addEventListener("change", () => { if (box.checked) removed.add(e.index); else removed.delete(e.index); entitiesChanged(); });
      return el("li", {}, el("label", { class: "check small" }, box,
        el("span", { text: `${short(e.id)}${e.name ? `「${e.name}」` : ""} @ ${e.pos.map((v) => v.toFixed(1)).join(", ")}` })));
    });
    entityBox.replaceChildren(el("ol", { class: "fawe-entity-types" }, ...typeRows),
      el("details", {}, el("summary", { class: "small", text: "逐个选择要删除的实体" }), el("ol", { class: "fawe-entity-list" }, ...single),
        data.entities.length > 300 ? el("p", { class: "muted small", text: `只列出前 300 个（共 ${data.entityCount} 个）；更多的请按类型删除。` }) : null));
  }
  function entitiesChanged() { drawEntities(); ctx.setEntities(visibleEntities()); summary(); }
  drawEntities();
  root.append(el("h4", { text: "实体" }), entityBox);

  // ---------------------------------------------------------------- saving
  const stem = String(editor.fileName || "structure.schem").split("/").pop().replace(/\.(schem|schematic)$/i, "");
  const saveAs = el("input", { type: "text", value: `${stem}_edited.schem`, "aria-label": "另存为文件名" });
  const overwrite = el("input", { type: "checkbox" });
  const changes = el("p", { class: "muted small" });
  const save = el("button", { type: "button", text: "另存并上传", disabled: "" });
  function plan() {
    const biomes = biomeAll ? [{ from: "*", to: biomeAll }] : [...biomeRules].map(([source, target]) => ({ from: source, to: target }));
    return { blocks: rules, biomes, entities: { remove: [...removed], removeTypes: [...removedTypes] } };
  }
  function summary() {
    const p = plan();
    const parts = [];
    if (p.blocks.length) parts.push(`${p.blocks.length} 条方块替换`);
    if (p.biomes.length) parts.push(biomeAll ? "全部生物群系" : `${p.biomes.length} 种生物群系`);
    const gone = data.entities.filter((e) => removed.has(e.index) || removedTypes.has(normalizeState(e.id))).length;
    if (gone || removedTypes.size) parts.push(`删除 ${gone} 个实体` + (data.entityCount > data.entities.length && removedTypes.size ? "（及未列出的同类）" : ""));
    changes.replaceChildren(...(parts.length
      ? [el("span", { text: "待保存：" }), ...parts.flatMap((t, i) => [i ? el("span", { text: "、" }) : null, el("span", { text: t })]).filter(Boolean)]
      : [el("span", { text: "还没有修改。" })]));
    save.disabled = !parts.length;
  }
  save.addEventListener("click", async () => {
    message.className = "small"; message.textContent = "保存中…";
    save.disabled = true;
    try {
      const name = saveAs.value.trim();
      if (!/\.(schem|schematic)$/i.test(name)) throw new Error("文件名要以 .schem 结尾");
      const result = await editor.save(plan(), name, overwrite.checked);
      const c = result.changes || {};
      const notes = [...(result.report?.danger || []), ...(result.report?.notes || [])];
      message.replaceChildren(...[el("span", { text: `已保存为 ${result.name}：${plural(c.blocks || 0)} 格方块、${plural(c.biomes || 0)} 格生物群系、` }),
        el("span", { text: `${c.entities || 0} 个实体` }),
        c.blockEntities ? el("span", { text: `，${c.blockEntities} 个方块实体（箱子内容等）随方块一起去掉了` }) : null,
        notes.length ? el("span", { text: `（${notes.join("；")}）` }) : null].filter(Boolean));
    } catch (error) {
      message.className = "error small";
      message.textContent = error.message;
    } finally { summary(); }
  });
  root.append(el("h4", { text: "保存" }), el("div", { class: "fawe-form" },
    editor.saveTo ? el("p", { class: "muted small", text: `保存到：${editor.saveTo}` }) : null,
    el("label", {}, el("span", { class: "small", text: "另存为" }), saveAs),
    el("label", { class: "check small" }, overwrite, el("span", { text: "覆盖同名文件（包括原文件）" })),
    changes, save, message,
    el("p", { class: "muted small", text: "保存时会和上传一样检查（大小、命令方块、限额）；被换掉的方块上的箱子内容、告示牌文字等会一起去掉。" })));

  // ---------------------------------------------------------------- preview
  let running = null;
  let again = false;
  async function changed() {
    drawRules(); summary();
    if (running) { again = true; return; }
    running = (async () => {
      do {
        again = false;
        try {
          await registryReady;
          const result = await ctx.preview(rules.map((r) => ({ ...r })), properties);
          matched = result.matched;
        } catch (error) { blockError.textContent = `预览失败：${error.message}`; }
      } while (again);
    })();
    await running;
    running = null;
    drawRules();
  }
  summary();
  return root;
}
