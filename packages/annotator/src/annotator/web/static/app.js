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
let panelImageElements = {};     // {displayColumnName: <img>} populated by renderRow, reused by bbox overlays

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

function computeSelectableColumns() {
  selectableColumns = outputColumns.filter((c) => c.kind === "single_select" || c.kind === "multi_select");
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
  renderOutputControls();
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
      block.querySelectorAll(".output-chip").forEach((chip) => {
        const value = chip.dataset.value;
        const inSaved = savedSet.has(value);
        const inPending = pendingSet.has(value);
        chip.classList.toggle("saved", inSaved && inPending);
        chip.classList.toggle("pending-add", inPending && !inSaved);
        chip.classList.toggle("pending-remove", inSaved && !inPending);
      });
    } else {
      block.classList.toggle("output-block--unanswered", !answered && (pendingValue === null || pendingValue === undefined));
    }
  });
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
}

async function loadRow(index) {
  const res = await fetch(`api/rows/${index}`);
  if (!res.ok) return;
  currentRow = await res.json();
  currentIndex = index;
  seedPendingValues();
  renderRow();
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
  computeSelectableColumns();

  document.getElementById("instructions-digits").hidden = selectableColumns.length === 0;
  document.getElementById("instructions-tab").hidden = selectableColumns.length <= 1;

  updateProgress();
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

document.getElementById("confirm-button").addEventListener("click", () => {
  confirmAndAdvance();
});

// El Enter sobre un <button> enfocado dispara ademas un "click" nativo del
// navegador: en Chrome ese click ocurre en el keydown (por eso alcanza con
// preventDefault aqui), pero en Firefox ocurre en el keyup, que es un evento
// distinto y no se cancela con el preventDefault del keydown. Sin manejar
// tambien el keyup, Firefox terminaba re-disparando el click del boton
// enfocado despues de que confirmAndAdvance ya habia cambiado de fila.
document.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    confirmAndAdvance();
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
    const target = currentIndex + (event.key === "ArrowLeft" ? -1 : 1);
    if (target < 0 || target >= total) return;
    if (touchedColumns.size > 0 && !confirm("Hay cambios sin guardar en esta fila. ¿Descartar y salir?")) return;
    loadRow(target);
    return;
  }
  if (/^[0-9]$/.test(event.key)) {
    const col = activeColumn();
    if (!col) return;
    const digit = Number(event.key);
    if (digit >= col.choices.length) return;
    event.preventDefault();
    const choice = col.choices[digit];
    if (col.kind === "multi_select") {
      toggleMultiChoice(col, choice);
      return;
    }
    pendingValues[col.name] = choice;
    touchedColumns.add(col.name);
    updateControlHighlight();
  }
});

document.addEventListener("keyup", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
  }
});

loadState();
