let total = 0;
let labeledCount = 0;
let currentIndex = 0;
let currentRow = null;
let displayColumns = [];
let columnLabels = {};

let outputColumns = [];          // from /api/state, render order preserved
let perColumnLabeledCount = {};
let pendingValues = {};          // {columnName: pendingValue}, seeded from currentRow on every row load
let touchedColumns = new Set();  // columns actually edited since the last load/save -- decides what's POSTed
let selectableColumns = [];      // outputColumns filtered to single_select | multi_select, for Tab cycling
let activeSelectableIndex = 0;   // index into selectableColumns; the "active" one for 0-9
let focusedMultiIndex = -1;      // focused chip index inside active multi_select for ArrowUp/ArrowDown + Space
let panelImageElements = {};     // {displayColumnName: <img>} populated by renderRow, reused by bbox overlays
let bboxState = {};              // {outputColumnName: {canvas, ctx, wrap, col, shapes, selectedId, dragging, dragStart, dragCurrent, pickerEl}}

const BBOX_DRAG_THRESHOLD = 0.01; // normalized (0..1) distance below which a drag counts as a point, not a box
const _cssColorCache = {};

function labelFor(col) {
  return columnLabels[col] || col;
}

function labelForOutput(col) {
  return col.label || col.name;
}

function isColumnAnswered(col, row) {
  return !!(row && row[col.datetime_column]);
}

function isRowComplete(row) {
  return outputColumns.every((c) => isColumnAnswered(c, row));
}

function isColumnSelected(col) {
  const val = pendingValues[col.name];
  if (col.kind === "multi_select" || col.kind === "bbox") {
    return Array.isArray(val) && val.length > 0;
  }
  return val !== null && val !== undefined && val !== "";
}

function findNextUnselectedSelectableIndex() {
  const n = selectableColumns.length;
  if (n === 0) return -1;
  for (let offset = 1; offset <= n; offset++) {
    const idx = (activeSelectableIndex + offset) % n;
    if (!isColumnSelected(selectableColumns[idx])) {
      return idx;
    }
  }
  return -1;
}

function computeSelectableColumns() {
  selectableColumns = outputColumns.filter(
    (c) => c.kind === "single_select" || c.kind === "multi_select" || c.kind === "int_range" || c.kind === "float_range"
  );
  if (activeSelectableIndex >= selectableColumns.length) {
    activeSelectableIndex = 0;
  }
}

function activeColumn() {
  return selectableColumns[activeSelectableIndex] || null;
}

function setActiveIndex(newIndex) {
  if (selectableColumns.length === 0) return;
  const n = selectableColumns.length;
  activeSelectableIndex = ((newIndex % n) + n) % n;
  focusedMultiIndex = -1;
  renderOutputControls();
  const activeBlock = document.querySelector(".output-block--active");
  if (activeBlock && typeof activeBlock.scrollIntoView === "function") {
    activeBlock.scrollIntoView({ block: "nearest" });
  }
}

function updateActiveIndicator() {
  const indicator = document.getElementById("active-group-indicator");
  const nameEl = document.getElementById("active-group-name");
  const col = activeColumn();
  if (!col) {
    indicator.hidden = true;
    return;
  }
  indicator.hidden = false;
  nameEl.textContent = labelForOutput(col);
}

function valuesEqual(a, b) {
  if (Array.isArray(a) || Array.isArray(b)) {
    const aa = Array.isArray(a) ? [...a].sort() : [];
    const bb = Array.isArray(b) ? [...b].sort() : [];
    return JSON.stringify(aa) === JSON.stringify(bb);
  }
  return a === b;
}

function toggleMultiChoice(col, choice) {
  const current = Array.isArray(pendingValues[col.name]) ? pendingValues[col.name].slice() : [];
  const idx = current.indexOf(choice);
  if (idx >= 0) current.splice(idx, 1);
  else current.push(choice);
  pendingValues[col.name] = current;
  touchedColumns.add(col.name);
  updateControlHighlight();
}

function buildSingleSelectBlock(col) {
  const fieldset = document.createElement("fieldset");
  fieldset.className = "output-block";
  fieldset.dataset.column = col.name;
  const legend = document.createElement("legend");
  legend.className = "output-block__legend";
  legend.innerHTML = `<span class="output-block__status"></span>${labelForOutput(col)}`;
  fieldset.appendChild(legend);

  const options = document.createElement("div");
  options.className = "output-options output-options--stack";
  const isActive = activeColumn() === col;
  col.choices.forEach((choice, i) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "label-button";
    button.dataset.value = choice;
    button.innerHTML = isActive
      ? `<span class="key">${i}</span><span>${choice}</span>`
      : `<span>${choice}</span>`;
    button.addEventListener("click", () => {
      pendingValues[col.name] = choice;
      touchedColumns.add(col.name);
      updateControlHighlight();
      button.blur();
    });
    options.appendChild(button);
  });
  fieldset.appendChild(options);
  return fieldset;
}

function buildMultiSelectBlock(col) {
  const fieldset = document.createElement("fieldset");
  fieldset.className = "output-block";
  fieldset.dataset.column = col.name;
  const legend = document.createElement("legend");
  legend.className = "output-block__legend";
  legend.innerHTML = `<span class="output-block__status"></span>${labelForOutput(col)}`;
  fieldset.appendChild(legend);

  const options = document.createElement("div");
  options.className = "output-options output-options--wrap";
  const isActive = activeColumn() === col;
  col.choices.forEach((choice, i) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "output-chip";
    chip.dataset.value = choice;
    chip.innerHTML = isActive
      ? `<span class="key">${i}</span><span>${choice}</span>`
      : `<span>${choice}</span>`;
    chip.addEventListener("click", () => {
      toggleMultiChoice(col, choice);
      chip.blur();
    });
    options.appendChild(chip);
  });
  fieldset.appendChild(options);
  return fieldset;
}

function buildRangeBlock(col) {
  const fieldset = document.createElement("fieldset");
  fieldset.className = "output-block";
  fieldset.dataset.column = col.name;
  const hasStep = col.step !== null && col.step !== undefined;
  if (!hasStep) fieldset.classList.add("output-block--range-freeform");

  const legend = document.createElement("legend");
  legend.className = "output-block__legend";
  legend.innerHTML = `<span class="output-block__status"></span>${labelForOutput(col)}`;
  fieldset.appendChild(legend);

  const controlWrap = document.createElement("div");
  controlWrap.className = "range-control";

  let slider = null;
  if (hasStep) {
    slider = document.createElement("input");
    slider.type = "range";
    slider.className = "range-slider";
    slider.min = col.min;
    slider.max = col.max;
    slider.step = col.step;
  }

  const number = document.createElement("input");
  number.type = "number";
  number.className = "range-number";
  number.min = col.min;
  number.max = col.max;
  number.step = hasStep ? col.step : "any";

  const current = pendingValues[col.name];
  if (current !== null && current !== undefined) {
    number.value = current;
    if (slider) slider.value = current;
  }

  const commit = (raw) => {
    if (raw === "" || raw === null || Number.isNaN(raw)) {
      pendingValues[col.name] = null;
    } else {
      pendingValues[col.name] = Math.min(col.max, Math.max(col.min, raw));
    }
    touchedColumns.add(col.name);
    updateControlHighlight();
  };

  if (slider) {
    slider.addEventListener("input", () => {
      number.value = slider.value;
      commit(Number(slider.value));
    });
    controlWrap.appendChild(slider);
  }
  number.addEventListener("input", () => {
    if (slider && number.value !== "") slider.value = number.value;
    commit(number.value === "" ? null : Number(number.value));
  });
  controlWrap.appendChild(number);

  fieldset.appendChild(controlWrap);
  return fieldset;
}

function renderOutputControls() {
  computeSelectableColumns();
  const container = document.getElementById("output-controls");
  container.innerHTML = "";
  for (const col of outputColumns) {
    if (col.kind === "bbox") continue; // rendered as an overlay on its source image panel, see renderRow()
    let block;
    if (col.kind === "single_select") block = buildSingleSelectBlock(col);
    else if (col.kind === "multi_select") block = buildMultiSelectBlock(col);
    else block = buildRangeBlock(col);
    container.appendChild(block);
  }
  updateActiveIndicator();
  updateControlHighlight();
}

function updateProgress() {
  document.getElementById("progress-text").textContent = `${labeledCount} / ${total} etiquetados`;
  const pct = total ? (labeledCount / total) * 100 : 0;
  document.getElementById("progress-fill").style.width = `${pct}%`;
}

function updateNavButtons() {
  const prevBtn = document.getElementById("prev-button");
  const nextBtn = document.getElementById("next-button");
  if (prevBtn) prevBtn.disabled = total === 0 || currentIndex <= 0;
  if (nextBtn) nextBtn.disabled = total === 0 || currentIndex >= total - 1;
}

function updateControlHighlight() {
  document.querySelectorAll(".output-block").forEach((block) => {
    const name = block.dataset.column;
    const col = outputColumns.find((c) => c.name === name);
    if (!col) return;
    const savedValue = currentRow ? currentRow[name] : null;
    const pendingValue = pendingValues[name];
    const answered = isColumnAnswered(col, currentRow);
    const isDirty = touchedColumns.has(name) && !valuesEqual(savedValue, pendingValue);

    block.classList.toggle("output-block--answered", answered);
    block.classList.toggle("output-block--active", activeColumn() === col);
    block.classList.toggle("output-block--dirty", isDirty);

    if (col.kind === "single_select") {
      block.querySelectorAll(".label-button").forEach((btn) => {
        const value = btn.dataset.value;
        btn.classList.toggle("saved", savedValue === value);
        btn.classList.toggle("pending", pendingValue === value && savedValue !== value);
      });
    } else if (col.kind === "multi_select") {
      const savedSet = new Set(Array.isArray(savedValue) ? savedValue : []);
      const pendingSet = new Set(Array.isArray(pendingValue) ? pendingValue : []);
      const isActiveBlock = activeColumn() === col;
      block.querySelectorAll(".output-chip").forEach((chip, i) => {
        const value = chip.dataset.value;
        const inSaved = savedSet.has(value);
        const inPending = pendingSet.has(value);
        chip.classList.toggle("saved", inSaved && inPending);
        chip.classList.toggle("pending-add", inPending && !inSaved);
        chip.classList.toggle("pending-remove", inSaved && !inPending);
        chip.classList.toggle("output-chip--focused", isActiveBlock && focusedMultiIndex === i);
      });
    } else {
      block.classList.toggle("output-block--unanswered", !answered && (pendingValue === null || pendingValue === undefined));
    }
  });
}

function resolveCssColor(varExpr) {
  if (_cssColorCache[varExpr]) return _cssColorCache[varExpr];
  const probe = document.createElement("span");
  probe.style.color = varExpr;
  probe.style.display = "none";
  document.body.appendChild(probe);
  const color = getComputedStyle(probe).color;
  document.body.removeChild(probe);
  _cssColorCache[varExpr] = color;
  return color;
}

function bboxColor(col, label) {
  if (label === null || label === undefined) return null; // unlabeled: drawn neutral/dashed instead of guessing
  const idx = col.choices.indexOf(label);
  if (idx < 0) return null;
  return resolveCssColor(`var(--bbox-color-${idx % 8})`);
}

function nextShapeId(name) {
  return `${name}_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

function normalizedPoint(canvasEl, event) {
  const rect = canvasEl.getBoundingClientRect();
  const nx = rect.width ? (event.clientX - rect.left) / rect.width : 0;
  const ny = rect.height ? (event.clientY - rect.top) / rect.height : 0;
  return { x: Math.min(1, Math.max(0, nx)), y: Math.min(1, Math.max(0, ny)) };
}

function hitTestBbox(state, nx, ny) {
  const canvas = state.canvas;
  for (let i = state.shapes.length - 1; i >= 0; i--) {
    const s = state.shapes[i];
    if (s.type === "box") {
      if (nx >= s.x && nx <= s.x + s.w && ny >= s.y && ny <= s.y + s.h) return s;
    } else {
      const dx = (nx - s.x) * canvas.width;
      const dy = (ny - s.y) * canvas.height;
      if (Math.sqrt(dx * dx + dy * dy) <= 10) return s;
    }
  }
  return null;
}

function drawBboxShape(ctx, canvas, col, shape, selected) {
  const color = bboxColor(col, shape.label);
  ctx.save();
  ctx.strokeStyle = color || resolveCssColor("var(--sidebar-muted)");
  ctx.fillStyle = color || resolveCssColor("var(--sidebar-muted)");
  ctx.lineWidth = selected ? 3 : 2;
  ctx.setLineDash(color ? [] : [5, 4]);
  if (shape.type === "box") {
    ctx.strokeRect(shape.x * canvas.width, shape.y * canvas.height, shape.w * canvas.width, shape.h * canvas.height);
  } else {
    ctx.beginPath();
    ctx.arc(shape.x * canvas.width, shape.y * canvas.height, selected ? 7 : 5, 0, Math.PI * 2);
    ctx.globalAlpha = 0.85;
    ctx.fill();
    ctx.globalAlpha = 1;
    ctx.stroke();
  }
  if (shape.label) {
    ctx.setLineDash([]);
    ctx.font = "12px system-ui, sans-serif";
    const tx = shape.x * canvas.width;
    const ty = shape.type === "box" ? shape.y * canvas.height - 4 : shape.y * canvas.height - 10;
    ctx.fillText(shape.label, tx, Math.max(10, ty));
  }
  ctx.restore();
}

function redrawBbox(name) {
  const state = bboxState[name];
  if (!state) return;
  const canvas = state.canvas;
  canvas.width = canvas.clientWidth;
  canvas.height = canvas.clientHeight;
  const ctx = state.ctx;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  for (const shape of state.shapes) {
    drawBboxShape(ctx, canvas, state.col, shape, shape.id === state.selectedId);
  }
  if (state.dragging && state.dragStart && state.dragCurrent) {
    const x = Math.min(state.dragStart.x, state.dragCurrent.x) * canvas.width;
    const y = Math.min(state.dragStart.y, state.dragCurrent.y) * canvas.height;
    const w = Math.abs(state.dragCurrent.x - state.dragStart.x) * canvas.width;
    const h = Math.abs(state.dragCurrent.y - state.dragStart.y) * canvas.height;
    ctx.save();
    ctx.strokeStyle = resolveCssColor("var(--accent)");
    ctx.lineWidth = 2;
    ctx.setLineDash([4, 3]);
    ctx.strokeRect(x, y, w, h);
    ctx.restore();
  }
}

function commitBboxShapes(name) {
  pendingValues[name] = bboxState[name].shapes.map((s) => ({ ...s }));
  touchedColumns.add(name);
  updateControlHighlight();
}

function closeBboxLabelPicker() {
  for (const name of Object.keys(bboxState)) {
    const state = bboxState[name];
    if (state.pickerEl) {
      state.pickerEl.remove();
      state.pickerEl = null;
    }
  }
}

function setBboxShapeLabel(name, shapeId, label) {
  const state = bboxState[name];
  const shape = state.shapes.find((s) => s.id === shapeId);
  if (!shape) return;
  shape.label = label;
  commitBboxShapes(name);
  redrawBbox(name);
  closeBboxLabelPicker();
}

function deleteBboxShape(name, shapeId) {
  const state = bboxState[name];
  state.shapes = state.shapes.filter((s) => s.id !== shapeId);
  if (state.selectedId === shapeId) state.selectedId = null;
  commitBboxShapes(name);
  redrawBbox(name);
  closeBboxLabelPicker();
}

function openBboxLabelPicker(name, shapeId) {
  closeBboxLabelPicker();
  const state = bboxState[name];
  const shape = state.shapes.find((s) => s.id === shapeId);
  if (!shape) return;

  const picker = document.createElement("div");
  picker.className = "bbox-label-picker";
  picker.addEventListener("pointerdown", (e) => e.stopPropagation());

  const chipsWrap = document.createElement("div");
  chipsWrap.className = "output-options output-options--wrap";
  state.col.choices.forEach((choice) => {
    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "output-chip";
    if (shape.label === choice) chip.classList.add("saved");
    chip.textContent = choice;
    chip.addEventListener("click", () => setBboxShapeLabel(name, shapeId, choice));
    chipsWrap.appendChild(chip);
  });
  picker.appendChild(chipsWrap);

  const deleteBtn = document.createElement("button");
  deleteBtn.type = "button";
  deleteBtn.className = "bbox-delete-btn";
  deleteBtn.textContent = "Borrar";
  deleteBtn.addEventListener("click", () => deleteBboxShape(name, shapeId));
  picker.appendChild(deleteBtn);

  const rect = state.canvas.getBoundingClientRect();
  const px = shape.x * rect.width;
  const py = (shape.type === "box" ? shape.y + shape.h : shape.y) * rect.height;
  picker.style.left = `${Math.max(0, Math.min(px, rect.width - 180))}px`;
  picker.style.top = `${Math.max(0, Math.min(py + 6, rect.height - 80))}px`;

  state.wrap.appendChild(picker);
  state.pickerEl = picker;
}

function onBboxPointerDown(name, event) {
  const state = bboxState[name];
  if (!state) return;
  event.preventDefault();
  const { x, y } = normalizedPoint(state.canvas, event);
  const hit = hitTestBbox(state, x, y);
  if (hit) {
    state.selectedId = hit.id;
    state.dragging = false;
    state.dragStart = null;
    redrawBbox(name);
    openBboxLabelPicker(name, hit.id);
    return;
  }
  closeBboxLabelPicker();
  state.selectedId = null;
  state.dragging = true;
  state.dragStart = { x, y };
  state.dragCurrent = { x, y };
  redrawBbox(name);
  try {
    state.canvas.setPointerCapture(event.pointerId);
  } catch {
    // ignore -- pointer capture is a nicety, not required for correctness
  }
}

function onBboxPointerMove(name, event) {
  const state = bboxState[name];
  if (!state || !state.dragging) return;
  state.dragCurrent = normalizedPoint(state.canvas, event);
  redrawBbox(name);
}

function onBboxPointerUp(name, event) {
  const state = bboxState[name];
  if (!state || !state.dragging) return;
  state.dragging = false;
  const start = state.dragStart;
  const end = state.dragCurrent;
  state.dragStart = null;
  state.dragCurrent = null;
  if (!start || !end) {
    redrawBbox(name);
    return;
  }
  const allowedShapes = state.col.shapes && state.col.shapes.length ? state.col.shapes : ["box", "point"];
  const dx = Math.abs(end.x - start.x);
  const dy = Math.abs(end.y - start.y);
  let shape = null;
  if (dx < BBOX_DRAG_THRESHOLD && dy < BBOX_DRAG_THRESHOLD) {
    if (allowedShapes.includes("point")) {
      shape = { id: nextShapeId(name), type: "point", x: start.x, y: start.y, label: null };
    }
  } else if (allowedShapes.includes("box")) {
    shape = {
      id: nextShapeId(name),
      type: "box",
      x: Math.min(start.x, end.x),
      y: Math.min(start.y, end.y),
      w: dx,
      h: dy,
      label: null,
    };
  }
  if (!shape) {
    redrawBbox(name);
    return;
  }
  state.shapes.push(shape);
  state.selectedId = shape.id;
  commitBboxShapes(name);
  redrawBbox(name);
  openBboxLabelPicker(name, shape.id);
}

function setupBboxOverlay(col, img) {
  const wrap = document.createElement("div");
  wrap.className = "bbox-overlay-wrap";
  img.parentNode.insertBefore(wrap, img);
  wrap.appendChild(img);

  const canvas = document.createElement("canvas");
  canvas.className = "bbox-canvas";
  canvas.dataset.outputColumn = col.name;
  wrap.appendChild(canvas);

  const toolbar = document.createElement("div");
  toolbar.className = "bbox-toolbar";
  const legend = document.createElement("div");
  legend.className = "bbox-toolbar__legend";
  col.choices.forEach((choice, i) => {
    const item = document.createElement("span");
    item.className = "bbox-swatch";
    item.style.setProperty("--swatch-color", `var(--bbox-color-${i % 8})`);
    item.textContent = choice;
    legend.appendChild(item);
  });
  toolbar.appendChild(legend);
  const hint = document.createElement("span");
  hint.className = "bbox-toolbar__hint";
  hint.textContent = "Arrastra para dibujar una caja, click para un punto. Click sobre una forma para reetiquetarla o borrarla.";
  toolbar.appendChild(hint);
  wrap.parentNode.insertBefore(toolbar, wrap.nextSibling);

  const initialShapes = Array.isArray(pendingValues[col.name]) ? pendingValues[col.name].map((s) => ({ ...s })) : [];
  const state = {
    canvas,
    ctx: canvas.getContext("2d"),
    wrap,
    col,
    shapes: initialShapes,
    selectedId: null,
    dragging: false,
    dragStart: null,
    dragCurrent: null,
    pickerEl: null,
  };
  bboxState[col.name] = state;

  canvas.addEventListener("pointerdown", (e) => onBboxPointerDown(col.name, e));
  canvas.addEventListener("pointermove", (e) => onBboxPointerMove(col.name, e));
  canvas.addEventListener("pointerup", (e) => onBboxPointerUp(col.name, e));
  canvas.addEventListener("pointercancel", (e) => onBboxPointerUp(col.name, e));

  const draw = () => redrawBbox(col.name);
  if (img.complete) draw();
  else img.addEventListener("load", draw, { once: true });
}

function attachBboxOverlays() {
  bboxState = {};
  for (const col of outputColumns) {
    if (col.kind !== "bbox") continue;
    const img = panelImageElements[col.source_column];
    if (!img) continue;
    setupBboxOverlay(col, img);
  }
}

function renderCell(el, cell) {
  if (cell.error) {
    el.textContent = cell.value ? `${cell.value} [${cell.error}]` : `[error: ${cell.error}]`;
    el.classList.add("panel-error");
    return null;
  }
  if (cell.mime === "text/html") {
    el.innerHTML = cell.value ?? ""; // ya sanitizado server-side (ver web/rendering/sanitize.py)
    return null;
  }
  if (cell.mime && cell.mime.startsWith("image/")) {
    const img = document.createElement("img");
    img.src = cell.asset_url;
    img.loading = "lazy";
    img.className = "panel-image";
    el.appendChild(img);
    return img;
  }
  el.textContent = cell.value ?? "";
  return null;
}

function seedPendingValues() {
  pendingValues = {};
  touchedColumns = new Set();
  for (const col of outputColumns) {
    const value = currentRow ? currentRow[col.name] : null;
    if (col.kind === "multi_select" || col.kind === "bbox") {
      pendingValues[col.name] = Array.isArray(value) ? [...value] : [];
    } else {
      pendingValues[col.name] = value === undefined ? null : value;
    }
  }
}

function renderRow() {
  const meta = `${currentRow.source ?? ""} · ${currentRow.id} (#${currentIndex + 1}/${total})`;
  document.getElementById("row-id").textContent = meta;

  const container = document.getElementById("content-panels");
  container.innerHTML = "";
  panelImageElements = {};
  const render = currentRow.render || {};
  for (const col of displayColumns) {
    const section = document.createElement("section");
    section.className = "panel";
    section.dataset.displayColumn = col;
    const heading = document.createElement("h2");
    heading.textContent = labelFor(col);
    const body = document.createElement("div");
    body.className = "panel-text";
    const img = renderCell(body, render[col] || { mime: "text/plain", value: currentRow[col] ?? "" });
    if (img) panelImageElements[col] = img;
    section.appendChild(heading);
    section.appendChild(body);
    container.appendChild(section);
  }

  const savedTimestamps = outputColumns.map((c) => currentRow[c.datetime_column]).filter(Boolean).sort();
  const lastSaved = savedTimestamps.length ? savedTimestamps[savedTimestamps.length - 1] : null;
  document.getElementById("saved-at").textContent = lastSaved ? `Guardado: ${lastSaved}` : "Sin etiquetar";

  renderOutputControls();
  attachBboxOverlays();
  updateNavButtons();
}

function resetRowViewportAndFocus() {
  if (
    document.activeElement &&
    document.activeElement !== document.body &&
    typeof document.activeElement.blur === "function"
  ) {
    document.activeElement.blur();
  }
  const content = document.querySelector(".content");
  if (content) {
    content.scrollTop = 0;
    content.scrollLeft = 0;
  }
  const sidebar = document.querySelector(".sidebar");
  if (sidebar) {
    sidebar.scrollTop = 0;
    sidebar.scrollLeft = 0;
  }
  window.scrollTo(0, 0);
}

async function loadRow(index) {
  const res = await fetch(`api/rows/${index}`);
  if (!res.ok) return;
  currentRow = await res.json();
  currentIndex = index;
  activeSelectableIndex = 0;
  focusedMultiIndex = -1;
  seedPendingValues();
  renderRow();
  resetRowViewportAndFocus();
}

async function loadState() {
  const res = await fetch("api/state");
  const data = await res.json();
  total = data.total;
  labeledCount = data.labeled_count;
  displayColumns = data.display_columns || [];
  columnLabels = data.column_labels || {};
  outputColumns = data.output_columns || [];
  perColumnLabeledCount = data.per_column_labeled_count || {};
  activeSelectableIndex = 0;
  focusedMultiIndex = -1;
  computeSelectableColumns();

  document.getElementById("instructions-digits").hidden = selectableColumns.length === 0;
  document.getElementById("instructions-tab").hidden = selectableColumns.length <= 1;

  updateProgress();
  updateNavButtons();
  if (total > 0) {
    await loadRow(data.current_index);
  }
}

async function confirmAndAdvance() {
  if (!currentRow) return;
  if (touchedColumns.size === 0) {
    if (isRowComplete(currentRow) && currentIndex < total - 1) {
      await loadRow(currentIndex + 1);
    }
    return;
  }
  const values = {};
  for (const name of touchedColumns) values[name] = pendingValues[name];

  const res = await fetch(`api/rows/${currentIndex}/outputs`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ values }),
  });
  if (!res.ok) return;
  const data = await res.json();
  labeledCount = data.labeled_count;
  perColumnLabeledCount = data.per_column_labeled_count || {};
  updateProgress();

  if (data.next_unlabeled_index === null || data.next_unlabeled_index === undefined) {
    currentRow = data.row;
    seedPendingValues();
    renderRow();
  } else {
    await loadRow(data.next_unlabeled_index);
  }
}

function navigateRow(delta) {
  const target = currentIndex + delta;
  if (target < 0 || target >= total) return;
  if (touchedColumns.size > 0 && !confirm("Hay cambios sin guardar en esta fila. ¿Descartar y salir?")) return;
  loadRow(target);
}

document.getElementById("confirm-button").addEventListener("click", (event) => {
  event.currentTarget.blur();
  confirmAndAdvance();
});

document.getElementById("prev-button").addEventListener("click", (event) => {
  event.currentTarget.blur();
  navigateRow(-1);
});

document.getElementById("next-button").addEventListener("click", (event) => {
  event.currentTarget.blur();
  navigateRow(1);
});

function defaultRangeStep(col) {
  if (col.step !== null && col.step !== undefined && col.step > 0) return col.step;
  if (col.kind === "int_range") return 1;
  const span = Math.abs(col.max - col.min);
  if (span <= 1) return 0.05;
  if (span <= 10) return 0.1;
  return 1;
}

function stepRangeColumn(col, direction) {
  if (col.min === null || col.min === undefined || col.max === null || col.max === undefined) return;
  const step = defaultRangeStep(col);
  const current = pendingValues[col.name];
  let next;
  if (current === null || current === undefined || current === "" || Number.isNaN(Number(current))) {
    next = direction > 0 ? col.min : col.max;
  } else {
    next = Number(current) + direction * step;
  }
  if (col.kind === "int_range") {
    next = Math.round(next);
  } else {
    const stepStr = String(step);
    const decimals = stepStr.includes(".") ? stepStr.split(".")[1].length : 0;
    next = Number(next.toFixed(Math.max(decimals, 4)));
  }
  next = Math.min(col.max, Math.max(col.min, next));
  pendingValues[col.name] = next;
  touchedColumns.add(col.name);
  const block = document.querySelector(`.output-block[data-column="${col.name}"]`);
  if (block) {
    const numInput = block.querySelector(".range-number");
    const sliderInput = block.querySelector(".range-slider");
    if (numInput) numInput.value = next;
    if (sliderInput) sliderInput.value = next;
  }
  updateControlHighlight();
}

function handleVerticalArrow(delta) {
  const col = activeColumn();
  if (!col) return false;

  if (col.kind === "single_select") {
    if (!col.choices || col.choices.length === 0) return false;
    const n = col.choices.length;
    const curIdx = col.choices.indexOf(pendingValues[col.name]);
    const nextIdx = curIdx < 0 ? (delta > 0 ? 0 : n - 1) : ((curIdx + delta + n) % n);
    pendingValues[col.name] = col.choices[nextIdx];
    touchedColumns.add(col.name);
    updateControlHighlight();
    const activeBlock = document.querySelector(".output-block--active");
    const buttons = activeBlock ? activeBlock.querySelectorAll(".label-button") : [];
    if (buttons[nextIdx] && typeof buttons[nextIdx].scrollIntoView === "function") {
      buttons[nextIdx].scrollIntoView({ block: "nearest" });
    }
    return true;
  }

  if (col.kind === "multi_select") {
    if (!col.choices || col.choices.length === 0) return false;
    const n = col.choices.length;
    if (focusedMultiIndex < 0 || focusedMultiIndex >= n) {
      focusedMultiIndex = delta > 0 ? 0 : n - 1;
    } else {
      focusedMultiIndex = (focusedMultiIndex + delta + n) % n;
    }
    updateControlHighlight();
    const focusedChip = document.querySelector(".output-block--active .output-chip--focused");
    if (focusedChip && typeof focusedChip.scrollIntoView === "function") {
      focusedChip.scrollIntoView({ block: "nearest" });
    }
    return true;
  }

  if (col.kind === "int_range" || col.kind === "float_range") {
    stepRangeColumn(col, -delta);
    return true;
  }

  return false;
}

function handleEnterKey() {
  const nextUnselected = findNextUnselectedSelectableIndex();
  if (nextUnselected !== -1) {
    const stayedOnSame = nextUnselected === activeSelectableIndex;
    setActiveIndex(nextUnselected);
    if (stayedOnSame) {
      const activeBlock = document.querySelector(".output-block--active");
      if (activeBlock) {
        activeBlock.classList.remove("output-block--attention");
        void activeBlock.offsetWidth;
        activeBlock.classList.add("output-block--attention");
      }
    }
    return;
  }
  confirmAndAdvance();
}

// El Enter sobre un <button> enfocado dispara ademas un "click" nativo del
// navegador: en Chrome ese click ocurre en el keydown (por eso alcanza con
// preventDefault aqui), pero en Firefox ocurre en el keyup, que es un evento
// distinto y no se cancela con el preventDefault del keydown. Sin manejar
// tambien el keyup, Firefox terminaba re-disparando el click del boton
// enfocado despues de que confirmAndAdvance ya habia cambiado de fila.
document.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    handleEnterKey();
    return;
  }
  if (event.key === "Escape") {
    let handled = false;
    for (const name of Object.keys(bboxState)) {
      const state = bboxState[name];
      if (state.dragging) {
        state.dragging = false;
        state.dragStart = null;
        state.dragCurrent = null;
        redrawBbox(name);
        handled = true;
      }
      if (state.pickerEl) handled = true;
    }
    closeBboxLabelPicker();
    if (handled) event.preventDefault();
    return;
  }
  if (event.key === "Tab") {
    if (selectableColumns.length === 0) return;
    event.preventDefault();
    setActiveIndex(activeSelectableIndex + (event.shiftKey ? -1 : 1));
    return;
  }
  if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
    event.preventDefault();
    navigateRow(event.key === "ArrowLeft" ? -1 : 1);
    return;
  }
  if (event.key === "ArrowUp" || event.key === "ArrowDown") {
    if (event.target && event.target.tagName === "TEXTAREA") return;
    if (event.target && event.target.tagName === "INPUT" && !event.target.closest(".output-block--active")) {
      return;
    }
    if (handleVerticalArrow(event.key === "ArrowDown" ? 1 : -1)) {
      event.preventDefault();
    }
    return;
  }
  if (event.key === " ") {
    if (event.target && (event.target.tagName === "INPUT" || event.target.tagName === "TEXTAREA")) {
      return;
    }
    const col = activeColumn();
    if (col && col.kind === "multi_select" && focusedMultiIndex >= 0 && col.choices && focusedMultiIndex < col.choices.length) {
      event.preventDefault();
      toggleMultiChoice(col, col.choices[focusedMultiIndex]);
    }
    return;
  }
  if (/^[0-9]$/.test(event.key)) {
    if (event.target && (event.target.tagName === "INPUT" || event.target.tagName === "TEXTAREA")) {
      return;
    }
    const col = activeColumn();
    if (!col) return;
    const digit = Number(event.key);
    if (col.kind === "single_select" || col.kind === "multi_select") {
      if (!col.choices || digit >= col.choices.length) return;
      event.preventDefault();
      const choice = col.choices[digit];
      if (col.kind === "multi_select") {
        focusedMultiIndex = digit;
        toggleMultiChoice(col, choice);
        return;
      }
      pendingValues[col.name] = choice;
      touchedColumns.add(col.name);
      updateControlHighlight();
    } else if (col.kind === "int_range" || col.kind === "float_range") {
      if (col.min !== null && col.min !== undefined && col.max !== null && col.max !== undefined) {
        if (digit >= col.min && digit <= col.max) {
          event.preventDefault();
          pendingValues[col.name] = digit;
          touchedColumns.add(col.name);
          const block = document.querySelector(`.output-block[data-column="${col.name}"]`);
          if (block) {
            const numInput = block.querySelector(".range-number");
            const sliderInput = block.querySelector(".range-slider");
            if (numInput) numInput.value = digit;
            if (sliderInput) sliderInput.value = digit;
          }
          updateControlHighlight();
        }
      }
    }
  }
});

document.addEventListener("keyup", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
  }
});

document.addEventListener("pointerdown", (event) => {
  const insidePicker = event.target.closest && event.target.closest(".bbox-label-picker");
  const onCanvas = event.target.classList && event.target.classList.contains("bbox-canvas");
  if (!insidePicker && !onCanvas) closeBboxLabelPicker();
});

loadState();
