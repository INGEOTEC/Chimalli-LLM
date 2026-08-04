let labels = [];
let total = 0;
let labeledCount = 0;
let currentIndex = 0;
let currentRow = null;
let pendingLabel = null;
let displayColumns = [];
let columnLabels = {};
let labelColumn = "label";
let labelDatetimeColumn = "label_datetime";

function labelFor(col) {
  return columnLabels[col] || col;
}

function renderButtons() {
  const container = document.getElementById("label-buttons");
  container.innerHTML = "";
  labels.forEach((label, i) => {
    const button = document.createElement("button");
    button.className = "label-button";
    button.dataset.label = label;
    button.innerHTML = `<span class="key">${i}</span><span>${label}</span>`;
    button.addEventListener("click", () => {
      pendingLabel = label;
      updateButtonHighlight();
      button.blur();
    });
    container.appendChild(button);
  });
}

function updateProgress() {
  document.getElementById("progress-text").textContent = `${labeledCount} / ${total} etiquetados`;
  const pct = total ? (labeledCount / total) * 100 : 0;
  document.getElementById("progress-fill").style.width = `${pct}%`;
}

function updateButtonHighlight() {
  const savedLabel = currentRow ? currentRow[labelColumn] : null;
  document.querySelectorAll(".label-button").forEach((btn) => {
    const label = btn.dataset.label;
    btn.classList.toggle("saved", savedLabel === label);
    btn.classList.toggle("pending", pendingLabel === label && savedLabel !== label);
  });
}

function renderRow() {
  const meta = `${currentRow.source ?? ""} · ${currentRow.id} (#${currentIndex + 1}/${total})`;
  document.getElementById("row-id").textContent = meta;

  const container = document.getElementById("content-panels");
  container.innerHTML = "";
  const render = currentRow.render || {};
  for (const col of displayColumns) {
    const section = document.createElement("section");
    section.className = "panel";
    const heading = document.createElement("h2");
    heading.textContent = labelFor(col);
    const body = document.createElement("div");
    body.className = "panel-text";
    renderCell(body, render[col] || { mime: "text/plain", value: currentRow[col] ?? "" });
    section.appendChild(heading);
    section.appendChild(body);
    container.appendChild(section);
  }

  const savedAt = currentRow[labelDatetimeColumn];
  document.getElementById("saved-at").textContent = savedAt ? `Guardado: ${savedAt}` : "Sin etiquetar";
  updateButtonHighlight();
}

function renderCell(el, cell) {
  if (cell.error) {
    el.textContent = cell.value ? `${cell.value} [${cell.error}]` : `[error: ${cell.error}]`;
    el.classList.add("panel-error");
    return;
  }
  if (cell.mime === "text/html") {
    el.innerHTML = cell.value ?? ""; // ya sanitizado server-side (ver web/rendering/sanitize.py)
    return;
  }
  if (cell.mime && cell.mime.startsWith("image/")) {
    const img = document.createElement("img");
    img.src = cell.asset_url;
    img.loading = "lazy";
    img.className = "panel-image";
    el.appendChild(img);
    return;
  }
  el.textContent = cell.value ?? "";
}

async function loadRow(index) {
  const res = await fetch(`api/rows/${index}`);
  if (!res.ok) return;
  currentRow = await res.json();
  currentIndex = index;
  pendingLabel = currentRow[labelColumn] || null;
  renderRow();
}

async function loadState() {
  const res = await fetch("api/state");
  const data = await res.json();
  labels = data.labels;
  total = data.total;
  labeledCount = data.labeled_count;
  displayColumns = data.display_columns || [];
  columnLabels = data.column_labels || {};
  labelColumn = data.label_column || "label";
  labelDatetimeColumn = data.label_datetime_column || "label_datetime";
  renderButtons();
  updateProgress();
  if (total > 0) {
    await loadRow(data.current_index);
  }
}

async function confirmLabel() {
  if (!currentRow) return;
  if (pendingLabel === null) {
    if (currentRow[labelColumn] && currentIndex < total - 1) {
      await loadRow(currentIndex + 1);
    }
    return;
  }
  const res = await fetch(`api/rows/${currentIndex}/label`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ label: pendingLabel }),
  });
  if (!res.ok) return;
  const data = await res.json();
  labeledCount = data.labeled_count;
  updateProgress();

  if (data.next_unlabeled_index === null || data.next_unlabeled_index === undefined) {
    currentRow = data.row;
    pendingLabel = currentRow[labelColumn];
    renderRow();
  } else {
    await loadRow(data.next_unlabeled_index);
  }
}

document.getElementById("confirm-button").addEventListener("click", () => {
  confirmLabel();
});

// El Enter sobre un <button> enfocado dispara ademas un "click" nativo del
// navegador: en Chrome ese click ocurre en el keydown (por eso alcanza con
// preventDefault aqui), pero en Firefox ocurre en el keyup, que es un evento
// distinto y no se cancela con el preventDefault del keydown. Sin manejar
// tambien el keyup, Firefox terminaba re-disparando el click del boton
// enfocado despues de que confirmLabel ya habia cambiado de fila.
document.addEventListener("keydown", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
    confirmLabel();
    return;
  }
  if (event.key === "ArrowLeft") {
    event.preventDefault();
    if (currentIndex > 0) loadRow(currentIndex - 1);
    return;
  }
  if (event.key === "ArrowRight") {
    event.preventDefault();
    if (currentIndex < total - 1) loadRow(currentIndex + 1);
    return;
  }
  if (/^[0-9]$/.test(event.key)) {
    event.preventDefault();
    const digit = Number(event.key);
    if (digit < labels.length) {
      pendingLabel = labels[digit];
      updateButtonHighlight();
    }
  }
});

document.addEventListener("keyup", (event) => {
  if (event.key === "Enter") {
    event.preventDefault();
  }
});

loadState();
