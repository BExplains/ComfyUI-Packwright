import { companion } from "./companion.mjs";
const $ = (id) => document.getElementById(id);
let host = window.parent === window ? window.opener : window.parent;
const post = (pwAction, value, port) =>
  host?.postMessage({ pwAction, value }, location.origin, port ? [port] : []);
const icons = {
  warning: "M12 3 2 21h20L12 3zM12 9v5m0 3v.1",
  gear: "M10 2h4l.6 2.7 2 .9 2.4-1.3 2 3.4-2 1.9.2 2.4 2.5 1.5-1.3 3.7-2.8-.2-1.6 1.6-.1 2.8-3.9.7-1.2-2.5-2.2-.6-2.3 1.5-2.6-3 1.3-2.4-.8-2.2-2.5-1 .6-3.9 2.8-.3L7 5.9 6.8 3.5z M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0",
  history: "M3 4h18v16H3zM9 4v16",
  undo: "M9 5l-6 6 6 6M3 11h11a6 6 0 0 1 6 6",
  new: "M13 5H4v15h15v-9M9 15l1-4 9-9 3 3-9 9z",
  pop: "M13 4h7v7M20 4 9 15M10 5H4v15h15v-6",
  send: "M12 20V4m-7 7 7-7 7 7",
  stop: "M6 6h12v12H6z",
  close: "M6 6l12 12M18 6 6 18",
  add: "M3 4h7v6H3zM14 14h7v6h-7zM10 7h7v7",
  select: "M4 3l16 9-7 1-3 7z",
  inspect: "M17 17l5 5M18 10a8 8 0 1 1-16 0 8 8 0 1 1 16 0",
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const path = document.createElementNS(svg.namespaceURI, "path");
  for (const [k, v] of Object.entries({
    width: 18,
    height: 18,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": 1.7,
    "stroke-linejoin": "round",
    "stroke-linecap": "round",
  }))
    svg.setAttribute(k, v);
  path.setAttribute("d", icons[name]);
  svg.append(path);
  return svg;
}
function el(tag, text, cls) {
  const n = document.createElement(tag);
  if (text) n.textContent = text;
  if (cls) n.className = cls;
  return n;
}
function button(text, fn) {
  const b = el("button", text);
  b.onclick = fn;
  return b;
}
import { bindSettings, renderProjects } from "./preferences.mjs";
let last;
const openProposalDetails = new Map();
$("mcpMode").onchange = (event) => post("mcp", event.target.value);
$("mcpStop").onclick = () => post("mcp", "stop");
$("mcpAccept").onclick = () => post("mcp", last.mcp.installAction || "install");
$("mcpSkip").onclick = () => post("mcp", "dismiss");
$("mcpDisable").onclick = () => post("mcp", "disable");
$("mcpCheck").onclick = () => post("mcp", "check");
$("mcpReinstall").onclick = () => post("mcp", "reinstall");
$("mcpSetup").onclick = () => post("mcp", last.mcp.installed ? "test" : last.mcp.installAction || "install");
function showMcp(mcp) {
  $("mcpOffer").hidden = !mcp || mcp.installed || mcp.dismissed;
  if (!mcp) {
    $("mcpStatus").textContent = "Reload ComfyUI to update Packwright: Preview Edition.";
    $("mcpSetup").disabled = true;
    return;
  }
  $("mcpMode").value = mcp.mode || "review";
  $("mcpMode").disabled = !!mcp.pending || busy;
  $("mcpStop").hidden = !busy || !mcp.enabled || mcp.mode !== "full";
  $("mcpPolicy").textContent = mcp.mode === "full"
    ? "Use ComfyUI MCP with full access through Packwright: Preview Edition, as you would through another agent. This can share local data, run jobs, change files, install software, restart ComfyUI or spend credits."
    : "Review each MCP tool call before it runs.";
  $("mcpAccept").textContent = mcp.otherInstall ? "Install for this instance" : "Install and enable";
  $("mcpSetup").textContent = !mcp.installed ? mcp.installAction === "install-local" || mcp.otherInstall
    ? "Install for this instance" : "Install and enable"
    : mcp.enabled ? "Test connection" : "Enable and test";
  $("mcpReinstall").textContent = mcp.source === "External" ? "Install for this instance" : "Reinstall Comfy MCP";
  $("mcpDisable").hidden = !mcp.enabled;
  $("mcpReinstall").hidden = !mcp.installed || mcp.source === "Packwright";
  $("mcpDetails").hidden = mcp.installed;
  for (const id of ["mcpSetup", "mcpAccept", "mcpSkip", "mcpDisable", "mcpCheck", "mcpReinstall"])
    $(id).disabled = !!mcp.pending;
  $("mcpProgress").textContent = mcp.message || "";
  $("mcpStatus").textContent = mcp.message || (mcp.enabled ? "Enabled" :
    mcp.installed ? "Installed" + (mcp.source ? " · " + mcp.source : "") + " · Disabled" : "Not installed");
}
bindSettings($, post, icon, () => last);
const nav = document.querySelector("nav"),
  main = document.querySelector("main"),
  draft = $("draft");
for (const k of ["history", "new", "pop", "send", "close", "undo"])
  $(k).append(icon(k));
$("history").onclick = () => (nav.hidden = false);
$("close").onclick = () => (nav.hidden = true);
document.onkeydown = (e) => {
  if (e.key === "Escape") nav.hidden = true;
};
$("pop").hidden = window.parent === window;
$("pop").onclick = () => window.openPackwright?.();
$("new").onclick = () => post("new");
$("undo").onclick = () => post("undo");
$("provider").onchange = (e) => post("provider", e.target.value);
let busy = false,
  connected = false,
  signature,
  lastSeen = 0;
function resize() {
  draft.style.height = "auto";
  draft.style.height = draft.scrollHeight + "px";
  $("send").disabled = !busy && (!connected || !draft.value.trim());
}
draft.oninput = () => {
  resize();
  post("draft", draft.value);
};
draft.onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    if (!busy && !$("send").disabled) draft.form.requestSubmit();
  }
};
draft.form.onsubmit = (e) => {
  e.preventDefault();
  if (!$("send").disabled) {
    if (busy) post("cancel");
    else {
      post("send", draft.value);
      draft.value = "";
      resize();
    }
  }
};
for (const [name, text] of [
  ["inspect", "Explain this workflow"],
  ["select", "Check the selected nodes"],
  ["add", "Build a basic RefPack workflow"],
]) {
  const b = button(text, () => {
    draft.value = text;
    draft.oninput();
    draft.focus();
  });
  b.prepend(icon(name));
  $("ideas").append(b);
}
function connection(ok) {
  connected = ok;
  const status = $("status");
  const cls = ok ? "live" : "warning";
  const mode = last?.mcp?.enabled ? last.mcp.mode || "review" : "off";
  if (status.className !== cls || (ok && status.dataset.mcp !== mode)) {
    status.className = cls;
    if (ok) {
      status.dataset.mcp = mode;
      status.textContent = "Canvas connected · " + (mode === "full" ? "Full MCP access · " :
        mode === "review" ? "MCP review · " : "") + "Context shared on send";
    } else {
      const warning = icon("warning");
      warning.setAttribute("aria-hidden", "true");
      status.replaceChildren(warning, "Open Packwright: Preview Edition from the ComfyUI sidebar");
    }
  }
  resize();
}
setInterval(() => {
  if (!host || host.closed || Date.now() - lastSeen > 12000) connection(false);
  if (host && !host.closed) post("ping");
}, 4000);
function renderProposal(message) {
  const { plan, applied } = message.proposal;
  const card = el("section", "", "proposal-card");
  card.append(el("strong", applied ? "Applied changes" : "Proposed changes"));
  const details = el("details", "", "proposal-details");
  details.open = openProposalDetails.get(message.id) || false;
  details.ontoggle = () => openProposalDetails.set(message.id, details.open);
  const count = (plan.updates?.length || 0) + plan.nodes.length + plan.links.length;
  details.append(el("summary", "Details · " + count + " changes"));
  const items = el("div", "", "proposal-items");
  for (const u of plan.updates || [])
    items.append(el("p", "#" + u.id + " · " + u.type + " · " + u.key + "\n" +
      JSON.stringify(u.before) + " → " + JSON.stringify(u.value)));
  for (const n of plan.nodes)
    items.append(el("p", n.id + " · " + n.type + " " +
      (n.widgets ? JSON.stringify(n.widgets) : "")));
  for (const [from, out, to, input] of plan.links)
    items.append(el("p", from + " [" + out + "] → " + to + " · " + input));
  details.append(items);
  card.append(details);
  const row = el("div", "", "row");
  const apply = button(applied ? "Apply to canvas (Applied)" : "Apply to canvas",
    () => post("apply", message.id));
  if (applied) apply.title = "Restore missing nodes and links while keeping your edits";
  row.append(apply,
    button(applied ? "Dismiss" : "Discard", () => post("discard", message.id)));
  card.append(row);
  return card;
}
window.onmessage = (e) => {
  if (!host || e.origin !== location.origin || e.source !== host) return;
  receive(e.data);
};
function receive(data) {
  if (data?.pwModels) {
    $("models").replaceChildren(
      ...data.pwModels.map((m) => new Option(m, m)),
    );
    if ($("source").value === "OpenCode")
      $("model").placeholder = data.pwModels.length
        ? "OpenCode default or choose a model"
        : "Enter provider/model";
    return;
  }
  if (data?.testResult) {
    $("feedback").textContent = data.testResult;
    $("test").disabled = false;
    return;
  }
  if (data?.pwAlive) {
    lastSeen = Date.now();
    if (!connected) post("ready");
    return;
  }
  if (!data?.packwright) return;
  lastSeen = Date.now();
  const s = data.packwright;
  if (last && last.active !== s.active) draft.value = s.draft;
  last = s;
  $("autoApply").checked = s.autoApply;
  $("autoApply").disabled = s.busy;
  busy = s.busy;
  $("send").replaceChildren(icon(busy ? "stop" : "send"));
  $("send").title = busy ? "Stop request" : "Send message";
  $("send").setAttribute("aria-label", $("send").title);
  if (
    draft.value !== s.draft &&
    (document.activeElement !== draft || !draft.value || busy)
  )
    draft.value = s.draft;
  connection(true);
  const next = JSON.stringify({ ...s, draft: null });
  if (signature === next) return;
  signature = next;
  $("agentNotice").textContent = s.agent?.message || "";
  $("agentNotice").hidden = !s.agent?.message;
  $("agentFeedback").textContent = s.agent?.feedback || s.agent?.message || "";
  showMcp(s.mcp);
  $("provider").value = s.provider;
  $("undo").disabled = busy || !s.canUndo;
  for (const id of ["new", "provider", "history", "gear"])
    $(id).disabled = busy;
  $("intro").hidden = !!s.messages.length;
  $("thread").replaceChildren(
    ...s.messages.flatMap((m) => [el("article", m.text, m.role),
      ...(m.proposal?.plan ? [renderProposal(m)] : [])]),
  );
  if (busy) $("thread").append(el("article",
    [s.streamText, s.streamStatus].filter(Boolean).join("\n\n") || "Thinking…", "assistant"));
  $("projectName").textContent = s.projects.find(
    (p) => p.id === s.project,
  )?.name;
  $("projectNotes").textContent = "Project · " + $("projectName").textContent;
  renderProjects(s, $, post, el, button, nav);
  const panel = $("plan");
  panel.hidden = !s.approval;
  panel.replaceChildren();
  if (s.approval) {
    const { id, title, arguments: args } = s.approval;
    const details = el("div", "", "mcpDetails");
    const labels = { names: "Registry pack", name: "Template", params: "Values",
      prompt_id: "Job ID", download_id: "Download ID", prompt: "Prompt",
      checkpoint: "Checkpoint", url: "Source", relative_path: "Folder" };
    for (const [key, value] of Object.entries(args)) {
      if (["wait", "confirm_spend", "confirm_install", "action"].includes(key)) continue;
      if (key === "params" && !Object.keys(value).length) continue;
      const item = el("p");
      item.append(el("strong", labels[key] || key), el("span",
        typeof value === "string" ? value : JSON.stringify(value, null, 2)));
      details.append(item);
    }
    const row = el("div", "", "row");
    for (const [label, decision] of [["Approve once", "approve"], ["Discard", "discard"]]) {
      const control = button(label, () => post("mcpDecision", { id, decision }));
      control.disabled = busy || !s.mcp.enabled;
      row.append(control);
    }
    panel.append(el("strong", title), details, el("p", "Approval expires in 5 minutes."), row);
  }
  $("error").textContent = s.error;
  main.scrollTop = main.scrollHeight;
}
const token = location.hash.slice(1);
if (token) history.replaceState(null, "", location.pathname + location.search);
if (host && !host.closed) post("ready");
else if (window.parent === window && token.length === 36) {
  lastSeen = Date.now();
  host = companion(token, "chat", receive, () => {
    host = null;
    connection(false);
  });
} else connection(false);
