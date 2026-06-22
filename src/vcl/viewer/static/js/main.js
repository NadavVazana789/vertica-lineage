// src/vcl/viewer/static/js/main.js
import { initBrowse } from "./browse.js";
import { showTableGraph } from "./tableview.js";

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
  }
}

function wireToolbar() {
  document.getElementById("tab-table").addEventListener("click", () => {
    state.view = "table"; render();
  });
  document.getElementById("dir-toggle").addEventListener("change", (e) => {
    state.direction = e.target.value;
    if (state.view === "table") render();
  });
}

async function main() {
  wireToolbar();
  await initBrowse({
    onSelectTable: (id) => { state.tableId = id; state.view = "table"; render(); },
  });
  setTitle();
}

main();
