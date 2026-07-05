// src/vcl/viewer/static/js/browse.js
import { api } from "./api.js";

export async function initBrowse({ onSelectTable }) {
  const listEl = document.getElementById("table-list");
  const searchEl = document.getElementById("search");

  async function refresh() {
    const q = searchEl.value.trim();
    let tables;
    try {
      tables = await api.tables(null, q || null);
    } catch (e) {
      listEl.innerHTML =
        `<div class="browse-error">Couldn't load tables — is the server running?` +
        `<br><small>${e.message}</small></div>`;
      return;
    }

    const bySchema = new Map();
    for (const t of tables) {
      if (!bySchema.has(t.schema)) bySchema.set(t.schema, []);
      bySchema.get(t.schema).push(t);
    }

    listEl.innerHTML = "";
    for (const schema of [...bySchema.keys()].sort()) {
      const folder = document.createElement("div");
      folder.className = "schema-folder";

      const header = document.createElement("div");
      header.className = "schema-header";
      header.dataset.schema = schema;
      const caret = document.createElement("span");
      caret.className = "schema-caret";
      caret.textContent = "▾";
      const name = document.createElement("span");
      name.className = "schema-name";
      name.textContent = schema;
      const count = document.createElement("span");
      count.className = "schema-count";
      count.textContent = bySchema.get(schema).length;
      header.append(caret, name, count);
      header.addEventListener("click", () => folder.classList.toggle("collapsed"));

      const tablesWrap = document.createElement("div");
      tablesWrap.className = "schema-tables";
      for (const t of bySchema.get(schema)) {
        const div = document.createElement("div");
        div.className = "table-item";
        div.dataset.id = t.id;
        div.textContent = t.name; // schema is shown by the folder header
        div.title = t.id;
        div.addEventListener("click", () => onSelectTable(t.id));
        tablesWrap.appendChild(div);
      }

      folder.append(header, tablesWrap);
      listEl.appendChild(folder);
    }
  }

  searchEl.addEventListener("input", refresh);
  await refresh();
}
