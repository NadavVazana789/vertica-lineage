// src/vcl/viewer/static/js/sqlpanel.js
// Shared helpers for the detail panel's SQL area (title, text, Copy button).
// The whole block is hidden until there's something to show.

function els() {
  return {
    title: document.getElementById("sql-title"),
    text: document.getElementById("sql-text"),
    copy: document.getElementById("copy-btn"),
  };
}

export function setSql(title, sql) {
  const { title: t, text, copy } = els();
  t.textContent = title;
  text.textContent = sql;
  t.hidden = false;
  text.hidden = false;
  copy.hidden = !sql;          // nothing to copy until SQL has loaded
}

export function clearSql() {
  const { title, text, copy } = els();
  title.textContent = "";
  text.textContent = "";
  title.hidden = true;
  text.hidden = true;
  copy.hidden = true;
}
