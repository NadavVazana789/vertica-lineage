// src/vcl/viewer/static/js/tableinfo.js
import { api } from "./api.js";

// Render the selected table's name + its columns (with data types) into the
// detail panel, above the SQL area.
export async function showTableInfo(tableId) {
  const nameEl = document.getElementById("table-name");
  const listEl = document.getElementById("col-list");
  nameEl.textContent = tableId;
  listEl.innerHTML = "";
  try {
    const cols = await api.tableColumns(tableId);
    for (const c of cols) {
      const row = document.createElement("div");
      row.className = "col-row";
      const name = document.createElement("span");
      name.className = "col-name";
      name.textContent = c.name;
      const type = document.createElement("span");
      type.className = "col-type";
      type.textContent = c.data_type || "";
      row.appendChild(name);
      row.appendChild(type);
      listEl.appendChild(row);
    }
  } catch (e) {
    nameEl.textContent = `${tableId} — failed to load columns: ${e.message}`;
  }
}
