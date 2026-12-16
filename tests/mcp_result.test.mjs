import test from "node:test";
import assert from "node:assert/strict";
import { actionResult } from "../web/mcp-result.mjs";

test("server info is shown as a workspace summary", () => {
  const result = JSON.stringify({ workspace: { path: "C:/ComfyUI", manager_detected: "venv-package" } });
  assert.equal(actionResult("server_info", result),
    "Comfy MCP is targeting C:/ComfyUI. Manager: venv-package.");
});

test("node installation shows confirmed packs without raw JSON", () => {
  const result = JSON.stringify({ installed: ["bexplains-refpacks"], restart_required: true });
  assert.equal(actionResult("install_node", result), "Installed: bexplains-refpacks.");
});
