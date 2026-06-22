// src/vcl/viewer/static/js/main.js
import { initBrowse } from "./browse.js";

const state = { tableId: null, view: "table", direction: "both" };

function setTitle() {
  document.getElementById("view-title").textContent =
    state.tableId ? `${state.tableId} — ${state.view} view` : "Select a table";
}

async function main() {
  await initBrowse({
    onSelectTable: (id) => {
      state.tableId = id;
      state.view = "table";
      setTitle();
      // graph rendering wired in Task 3
    },
  });
  setTitle();
}

main();
