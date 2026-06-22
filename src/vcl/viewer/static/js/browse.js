// src/vcl/viewer/static/js/browse.js
import { api } from "./api.js";

export async function initBrowse({ onSelectTable }) {
  const listEl = document.getElementById("table-list");
  const searchEl = document.getElementById("search");

  async function refresh() {
    const q = searchEl.value.trim();
    const tables = await api.tables(null, q || null);
    listEl.innerHTML = "";
    for (const t of tables) {
      const div = document.createElement("div");
      div.className = "table-item";
      div.dataset.id = t.id;
      div.textContent = t.id;
      div.addEventListener("click", () => onSelectTable(t.id));
      listEl.appendChild(div);
    }
  }

  searchEl.addEventListener("input", refresh);
  await refresh();
}
