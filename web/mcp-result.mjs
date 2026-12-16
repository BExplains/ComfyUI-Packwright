export function actionResult(title, result) {
  try {
    const info = JSON.parse(result);
    if (info.error) return title + " failed: " + info.error;
    if (info.prompt_id && info.status === "queued")
      return "Queued the workflow. Job ID " + info.prompt_id;
    if (info.download_id)
      return "Download " + (info.status || "submitted") + " · ID " + info.download_id;
    if (title === "server_info") {
      const workspace = info.workspace || info.environment?.workspace;
      return "Comfy MCP is targeting " + (workspace?.path || "an unknown workspace") +
        ". Manager: " + (workspace?.manager_detected || "unknown") + ".";
    }
    if (title === "install_node") {
      const installed = Array.isArray(info.installed) ? info.installed.join(", ") : "none confirmed";
      const failed = Array.isArray(info.failed) && info.failed.length
        ? " Failed: " + info.failed.map(item => item.name || item.id || String(item)).join(", ") + "." : "";
      return "Installed: " + installed + "." + failed;
    }
    if (info && typeof info === "object") return title + " returned structured data.";
  } catch {
    // Some MCP versions return plain text.
  }
  return title + "\n" + result;
}
