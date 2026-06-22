// src/vcl/viewer/static/js/main.js
import { initBrowse } from "./browse.js";
import { showTableGraph } from "./tableview.js";
import { showColumnGraph } from "./columnview.js";
import { showHealth } from "./health.js";
import { showTableInfo } from "./tableinfo.js";
import { clearSql } from "./sqlpanel.js";

const state = {
  tableId: null,
  view: "table",
  direction: "both",
  expanded: new Set(), // real table ids whose staging is currently expanded
};

// Navigation history (Back button). Each entry is a {tableId, view, expanded}.
const history = [];

function setTitle() {
  document.getElementById("view-title").textContent =
    state.tableId ? `${state.tableId} — ${state.view} view` : "Select a table";
}

function updateBackBtn() {
  document.getElementById("back-btn").disabled = history.length === 0;
}

function pushHistory() {
  if (state.tableId) {
    history.push({ tableId: state.tableId, view: state.view, expanded: new Set(state.expanded) });
    updateBackBtn();
  }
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
      onOpenColumns: (id) => openColumns(id),
      onToggleStaging: (id) => {
        if (state.expanded.has(id)) state.expanded.delete(id);
        else state.expanded.add(id);
        render();
      },
    });
  } else {
    // Column view keeps staging columns visible so per-hop SQL stays intact.
    await showColumnGraph(state.tableId, state.direction, {
      isCurrent,
      onRecenter: (id) => openColumns(id),
    });
  }
}

// Focus a table in the table view (records history, resets expansion + SQL).
function focusTable(id) {
  pushHistory();
  state.tableId = id;
  state.view = "table";
  state.expanded = new Set();
  clearSql();
  showTableInfo(id);
  render();
}

// Open the column view for a table (records history).
function openColumns(id) {
  pushHistory();
  state.tableId = id;
  state.view = "column";
  clearSql();
  showTableInfo(id);
  render();
}

function goBack() {
  const prev = history.pop();
  if (!prev) return;
  state.tableId = prev.tableId;
  state.view = prev.view;
  state.expanded = prev.expanded;
  clearSql();
  showTableInfo(state.tableId);
  render();
  updateBackBtn();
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
  document.getElementById("back-btn").addEventListener("click", goBack);
  document.getElementById("tab-table").addEventListener("click", () => {
    if (!state.tableId || state.view === "table") return;
    pushHistory();
    state.view = "table";
    render();
  });
  document.getElementById("tab-columns").addEventListener("click", () => {
    if (!state.tableId || state.view === "column") return;
    pushHistory();
    state.view = "column";
    render();
  });
  document.getElementById("dir-toggle").addEventListener("change", (e) => {
    state.direction = e.target.value;
    render();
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
  await initBrowse({ onSelectTable: (id) => focusTable(id) });
  setTitle();
}

main();
