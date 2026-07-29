let labels = [];
let total = 0;
let labeledCount = 0;
let currentIndex = 0;
let currentRow = null;
let pendingLabel = null;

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
  document.querySelectorAll(".label-button").forEach((btn) => {
    const label = btn.dataset.label;
    btn.classList.toggle("saved", currentRow && currentRow.label === label);
    btn.classList.toggle("pending", pendingLabel === label && !(currentRow && currentRow.label === label));
  });
}

function renderRow() {
  const meta = `${currentRow.source ?? ""} · ${currentRow.id} (#${currentIndex + 1}/${total})`;
  document.getElementById("row-id").textContent = meta;
  document.getElementById("question-text").textContent = currentRow.question;
  document.getElementById("response-text").textContent = currentRow.response;
  document.getElementById("saved-at").textContent = currentRow.label_datetime
    ? `Guardado: ${currentRow.label_datetime}`
    : "Sin etiquetar";
  updateButtonHighlight();
}

async function loadRow(index) {
  const res = await fetch(`/api/rows/${index}`);
  if (!res.ok) return;
  currentRow = await res.json();
  currentIndex = index;
  pendingLabel = currentRow.label || null;
  renderRow();
}

async function loadState() {
  const res = await fetch("/api/state");
  const data = await res.json();
  labels = data.labels;
  total = data.total;
  labeledCount = data.labeled_count;
  renderButtons();
  updateProgress();
  if (total > 0) {
    await loadRow(data.current_index);
  }
}

async function confirmLabel() {
  if (!currentRow) return;
  if (pendingLabel === null) {
    if (currentRow.label && currentIndex < total - 1) {
      await loadRow(currentIndex + 1);
    }
    return;
  }
  const res = await fetch(`/api/rows/${currentIndex}/label`, {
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
    pendingLabel = currentRow.label;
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
