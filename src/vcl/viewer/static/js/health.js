// src/vcl/viewer/static/js/health.js
import { api } from "./api.js";

export async function showHealth() {
  const panel = document.getElementById("health-panel");
  // Resolve the content (success or error) BEFORE unhiding, so anything that
  // waits on the panel becoming visible always sees populated text.
  try {
    const data = await api.health();
    panel.textContent = JSON.stringify(data.report, null, 2);
  } catch (e) {
    panel.textContent = "Failed to load build health: " + (e && e.message ? e.message : e);
  }
  panel.removeAttribute("hidden");
}
