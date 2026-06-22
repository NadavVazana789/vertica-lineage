// src/vcl/viewer/static/js/main.js
import { initBrowse } from "./browse.js";
import { showTableGraph } from "./tableview.js";
import { showColumnGraph } from "./columnview.js";
import { showHealth } from "./health.js";
import { showTableInfo } from "./tableinfo.js";

const state = {
  tableId: null,
  view: "table",
  direction: "both",
  expanded: new Set(), // real table ids whose staging is currently expanded
};

function setTitle() {
  document.getElementById("view-title").textContent =
    state.tableId ? `${state.tableId} — ${state.view} view` : "Select a table";
}

// Renders are async (they fetch). If two are kicked off close together (e.g.
// select a table, then quickly switch views), an older one must not clobber the
// newer graph. Each render takes a token; show* only paints if still current.
let renderSeq = 0;

async function render() {
  if (!state.tableId) return;
  const token = ++renderSeq;
  const isCurrent = () => token === renderSeq;
  setTitle();
  if (state.view === "table") {
    await showTableGraph(state.tableId, state.direction, {
      expanded: state.expanded,
      isCurrent,
      onRecenter: (id) => focusTable(id),
      onToggleStaging: (id) => {
        if (state.expanded.has(id)) state.expanded.delete(id);
        else state.expanded.add(id);
        render();
      },
    });
  } else {
    // Column view keeps staging columns visible so per-hop SQL stays intact.
    await showColumnGraph(state.tableId, "upstream", { isCurrent });
  }
}

// Change the focused table: reset staging expansion, refresh the column list,
// then re-render the graph.
function focusTable(id) {
  state.tableId = id;
  state.expanded = new Set();
  showTableInfo(id);
  render();
}

function wireTheme() {
  const btn = document.getElementById("theme-btn");
  const apply = (dark) => {
    document.body.classList.toggle("dark", dark);
    btn.textContent = dark ? "Light" : "Dark";
  };
  apply(localStorage.getItem("vcl-theme") === "dark");
  btn.addEventListener("click", () => {
    const dark = !document.body.classList.contains("dark");
    localStorage.setItem("vcl-theme", dark ? "dark" : "light");
    apply(dark);
    render(); // rebuild the graph so node/label colors follow the new theme
  });
}

function wireToolbar() {
  document.getElementById("tab-table").addEventListener("click", () => {
    state.view = "table";
    render();
  });
  document.getElementById("tab-columns").addEventListener("click", () => {
    state.view = "column";
    render();
  });
  document.getElementById("dir-toggle").addEventListener("change", (e) => {
    state.direction = e.target.value;
    if (state.view === "table") render();
  });
  document.getElementById("copy-btn").addEventListener("click", () => {
    const text = document.getElementById("sql-text").textContent || "";
    if (text) navigator.clipboard.writeText(text);
  });
  document.getElementById("health-btn").addEventListener("click", () => {
    showHealth();
  });
  wireTheme();
}

async function main() {
  wireToolbar();
  await initBrowse({
    onSelectTable: (id) => {
      state.view = "table";
      focusTable(id);
    },
  });
  setTitle();
}

main();
