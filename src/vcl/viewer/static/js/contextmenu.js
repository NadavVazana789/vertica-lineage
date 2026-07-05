// src/vcl/viewer/static/js/contextmenu.js
// A tiny right-click menu rendered into #ctx-menu.

function el() {
  return document.getElementById("ctx-menu");
}

export function showMenu(x, y, items) {
  const menu = el();
  menu.innerHTML = "";
  for (const it of items) {
    const row = document.createElement("div");
    row.className = "ctx-item";
    row.textContent = it.label;
    row.addEventListener("click", (e) => {
      e.stopPropagation();
      hideMenu();
      it.action();
    });
    menu.appendChild(row);
  }
  menu.style.left = `${x}px`;
  menu.style.top = `${y}px`;
  menu.hidden = false;
}

export function hideMenu() {
  const menu = el();
  if (menu) menu.hidden = true;
}

// Dismiss on any left click elsewhere or Escape.
document.addEventListener("click", hideMenu);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideMenu(); });
