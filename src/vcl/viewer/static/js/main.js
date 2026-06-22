// src/vcl/viewer/static/js/main.js
import { initBrowse } from "./browse.js";
import { showTableGraph } from "./tableview.js";
import { showColumnGraph } from "./columnview.js";
import { showHealth } from "./health.js";

const state = { tableId: null, view: "table", direction: "both" };

function setTitle() {
  document.getElementById("view-title").textContent =
    state.tableId ? `${state.tableId} — ${state.view} view` : "Select a table";
}

async function render() {
  if (!state.tableId) return;
  setTitle();
  if (state.view === "table") {
    await showTableGraph(state.tableId, state.direction, {
      onRecenter: (id) => { state.tableId = id; render(); },
    });
  } else {
    await showColumnGraph(state.tableId, "upstream");
  }
}

function wireToolbar() {
  document.getElementById("tab-table").addEventListener("click", () => {
    state.view = "table"; render();
  });
  document.getElementById("tab-columns").addEventListener("click", () => {
    state.view = "column"; render();
  });
  document.getElementById("dir-toggle").addEventListener("change", (e) => {
    state.direction = e.target.value;
    if (state.view === "table") render();
  });
  document.getElementById("copy-btn").addEventListener("click", () => {
    const text = document.getElementById("sql-text").textContent || "";
    if (text) navigator.clipboard.writeText(text);
  });
  document.getElementById("health-btn").addEventListener("click", () => { showHealth(); });
}

async function main() {
  wireToolbar();
  await initBrowse({
    onSelectTable: (id) => { state.tableId = id; state.view = "table"; render(); },
  });
  setTitle();
}

main();
