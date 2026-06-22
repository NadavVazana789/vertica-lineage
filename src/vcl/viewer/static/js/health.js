// src/vcl/viewer/static/js/health.js
import { api } from "./api.js";

export async function showHealth() {
  const panel = document.getElementById("health-panel");
  const data = await api.health();
  panel.textContent = JSON.stringify(data.report, null, 2);
  panel.removeAttribute("hidden");
}
