function sortedUserEntries(perUser) {
  return Object.entries(perUser).sort((a, b) => a[1].name.localeCompare(b[1].name));
}

function renderProgress(perUser) {
  const container = document.getElementById("progress-list");
  container.innerHTML = "";
  for (const [userId, u] of sortedUserEntries(perUser)) {
    const row = document.createElement("div");
    row.className = "progress-row";
    row.innerHTML = `
      <div>${u.name} (${userId}) &mdash; ${u.labeled}/${u.total} (${u.pct}%)</div>
      <div class="progress-bar"><div class="progress-fill" style="width:${u.pct}%"></div></div>
    `;
    container.appendChild(row);
  }
}

function renderAgreement(agreement, isFinal) {
  document.getElementById("agreement-status").textContent = isFinal ? "(final)" : "(parcial)";
  const tbody = document.querySelector("#agreement-table tbody");
  tbody.innerHTML = "";
  for (const [pair, stats] of Object.entries(agreement.pairwise)) {
    const [u1, u2] = pair.split("|");
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${u1} / ${u2}</td><td>${stats.n_overlap}</td><td>${stats.percent_agreement ?? "-"}</td><td>${stats.cohen_kappa ?? "-"}</td>`;
    tbody.appendChild(tr);
  }
  const fleissLine = document.getElementById("fleiss-line");
  if (agreement.fleiss_kappa !== null && agreement.fleiss_kappa !== undefined) {
    fleissLine.textContent = `Fleiss' kappa (todos los anotadores, ${agreement.n_common_rows_all_users} filas en comun): ${agreement.fleiss_kappa}`;
  } else {
    fleissLine.textContent = "";
  }
}

function showLinkResult(cell, link) {
  cell.querySelector(".link-text")?.remove();
  const div = document.createElement("div");
  div.className = "link-text";
  div.textContent = link;
  cell.appendChild(div);
}

function renderUsers(perUser) {
  const tbody = document.querySelector("#users-table tbody");
  tbody.innerHTML = "";
  for (const [userId, u] of sortedUserEntries(perUser)) {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td>${u.name}</td><td>${userId}</td><td>${u.is_admin ? "si" : ""}</td>`;

    const linkCell = document.createElement("td");
    tr.appendChild(linkCell);

    const actionsCell = document.createElement("td");
    const showBtn = document.createElement("button");
    showBtn.type = "button";
    showBtn.className = "confirm-button";
    showBtn.textContent = "Mostrar link";
    showBtn.addEventListener("click", async () => {
      const res = await fetch(`api/admin/users/${userId}/link`);
      if (!res.ok) return;
      const data = await res.json();
      showLinkResult(linkCell, data.link);
    });

    const rotateBtn = document.createElement("button");
    rotateBtn.type = "button";
    rotateBtn.className = "confirm-button";
    rotateBtn.textContent = "Rotar secret";
    rotateBtn.addEventListener("click", async () => {
      if (!confirm(`El link anterior de "${userId}" dejara de funcionar de inmediato. Continuar?`)) return;
      const res = await fetch(`api/admin/users/${userId}/rotate-secret`, { method: "POST" });
      if (!res.ok) return;
      const data = await res.json();
      showLinkResult(linkCell, data.link);
    });

    actionsCell.appendChild(showBtn);
    actionsCell.appendChild(rotateBtn);
    tr.appendChild(actionsCell);
    tbody.appendChild(tr);
  }
}

async function loadStats() {
  const res = await fetch("api/admin/stats");
  if (!res.ok) return;
  const data = await res.json();
  renderProgress(data.per_user);
  renderAgreement(data.agreement, data.is_final);
  renderUsers(data.per_user);
}

loadStats();
