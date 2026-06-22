// src/vcl/viewer/static/js/main.js
import { api } from "./api.js";

// Task 1 slice: confirm the app loads and the API is reachable.
// Browse/graph/health wiring is added in later tasks.
async function main() {
  try {
    await api.schemas();
    console.log("vcl viewer loaded");
  } catch (e) {
    console.error("vcl viewer failed to reach API", e);
  }
}

main();
