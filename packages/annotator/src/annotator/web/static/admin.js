function sortedUserEntries(perUser) {
  return Object.entries(perUser).sort((a, b) => a[1].name.localeCompare(b[1].name));
}

function columnLabel(outputColumns, name) {
  const col = outputColumns.find((c) => c.name === name);
  return col ? col.label : name;
}

function renderProgress(perUser, outputColumns) {
  const container = document.getElementById("progress-list");
  container.innerHTML = "";
  const showPerColumn = outputColumns.length > 1;
  for (const [userId, u] of sortedUserEntries(perUser)) {
    const row = document.createElement("div");
    row.className = "progress-row";
    row.innerHTML = `
      <div>${u.name} (${userId}) &mdash; ${u.labeled}/${u.total} (${u.pct}%)</div>
      <div class="progress-bar"><div class="progress-fill" style="width:${u.pct}%"></div></div>
    `;
    if (showPerColumn && u.per_column) {
      const list = document.createElement("ul");
      list.className = "per-column-progress";
      for (const col of outputColumns) {
        const li = document.createElement("li");
        li.textContent = `${col.label}: ${u.per_column[col.name] ?? 0}/${u.total}`;
        list.appendChild(li);
      }
      row.appendChild(list);
    }
    container.appendChild(row);
  }
}

function buildTable(headers, rows) {
  const table = document.createElement("table");
  const thead = document.createElement("thead");
  thead.innerHTML = `<tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr>`;
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  for (const cells of rows) {
    const tr = document.createElement("tr");
    tr.innerHTML = cells.map((c) => `<td>${c}</td>`).join("");
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  return table;
}

function renderSingleSelectAgreement(section, agreement) {
  const rows = Object.entries(agreement.pairwise).map(([pair, stats]) => {
    const [u1, u2] = pair.split("|");
    return [`${u1} / ${u2}`, stats.n_overlap, stats.percent_agreement ?? "-", stats.cohen_kappa ?? "-"];
  });
  section.appendChild(buildTable(["Par", "Filas en comun", "% acuerdo", "Cohen's kappa"], rows));
  if (agreement.fleiss_kappa !== null && agreement.fleiss_kappa !== undefined) {
    const p = document.createElement("p");
    p.textContent = `Fleiss' kappa (todos los anotadores, ${agreement.n_common_rows_all_users} filas en comun): ${agreement.fleiss_kappa}`;
    section.appendChild(p);
  }
}

function renderMultiSelectAgreement(section, agreement) {
  const rows = Object.entries(agreement.pairwise).map(([pair, stats]) => {
    const [u1, u2] = pair.split("|");
    return [`${u1} / ${u2}`, stats.n_overlap, stats.mean_jaccard ?? "-"];
  });
  section.appendChild(buildTable(["Par", "Filas en comun", "Jaccard promedio"], rows));

  for (const [pair, stats] of Object.entries(agreement.pairwise)) {
    if (!stats.per_choice || !Object.keys(stats.per_choice).length) continue;
    const [u1, u2] = pair.split("|");
    const wrap = document.createElement("table");
    wrap.className = "sub-table";
    const caption = document.createElement("caption");
    caption.textContent = `Detalle por etiqueta: ${u1} / ${u2}`;
    wrap.appendChild(caption);
    const choiceRows = Object.entries(stats.per_choice).map(([choice, cstats]) => [
      choice,
      `${cstats.percent_agreement}%`,
      cstats.cohen_kappa,
    ]);
    wrap.appendChild(buildTable(["Etiqueta", "% acuerdo", "Cohen's kappa"], choiceRows));
    section.appendChild(wrap);
  }
}

function renderNumericAgreement(section, agreement) {
  const rows = Object.entries(agreement.pairwise).map(([pair, stats]) => {
    const [u1, u2] = pair.split("|");
    return [`${u1} / ${u2}`, stats.n_overlap, stats.mean_abs_diff ?? "-", stats.pearson_r ?? "-"];
  });
  section.appendChild(buildTable(["Par", "Filas en comun", "Diferencia absoluta media", "Pearson r"], rows));
}

function renderAgreementAll(outputColumns, agreementByColumn, isFinal) {
  document.getElementById("agreement-status").textContent = isFinal ? "(final)" : "(parcial)";
  const container = document.getElementById("agreement-sections");
  container.innerHTML = "";
  for (const col of outputColumns) {
    const agreement = agreementByColumn[col.name];
    if (!agreement) continue;
    const section = document.createElement("div");
    section.className = "agreement-column";
    const heading = document.createElement("h3");
    heading.innerHTML = `${col.label} <span class="kind-tag">(${col.kind})</span>`;
    section.appendChild(heading);

    if (agreement.kind === "single_select") renderSingleSelectAgreement(section, agreement);
    else if (agreement.kind === "multi_select") renderMultiSelectAgreement(section, agreement);
    else if (agreement.kind === "numeric") renderNumericAgreement(section, agreement);
    else {
      const note = document.createElement("p");
      note.className = "agreement-note";
      note.textContent = "El acuerdo entre anotadores para regiones/puntos (bbox) no se calcula todavia en esta version.";
      section.appendChild(note);
    }
    container.appendChild(section);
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
  const outputColumns = data.output_columns || [];
  renderProgress(data.per_user, outputColumns);
  renderAgreementAll(outputColumns, data.agreement, data.is_final);
  renderUsers(data.per_user);
}

loadStats();
