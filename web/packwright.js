import { companion } from "./companion.mjs";
import { readChatStream } from "./stream.mjs";
import { prepareUpdates } from "./updates.mjs?v=4";
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { context, applyPlan, runCanvas } from "./graph.mjs?v=6";



const defs = new Map(),
  key = "bexplains.packwright.v1";
const displayName = "Packwright: Preview Edition";
const page = new URL("./chat.html", import.meta.url).href;
let mcp = { installed: false, enabled: false, mode: "full", dismissed: false };
let autoApply = false, connections = {}, projects, chats, current;
let lastConnectionError;
let agent = { folder: "", message: "" };
let profile, revision, storageKey, initialized, previous, saveError = "";
let writes = Promise.resolve();
const session = crypto.randomUUID();
let activeRequest = null;
let pendingCancel = Promise.resolve();
const secrets = new Map();
const fresh = (project, provider) => ({
  id: crypto.randomUUID(),
  project,
  provider,
  messages: [],
});
async function profileRequest(route, body) {
  const response = await api.fetchApi("/packwright/" + route, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Packwright": "1" },
    body: JSON.stringify({ ...body, profile }),
  });
  if (response.status === 404) throw Error("Restart ComfyUI to load " + displayName + " profile storage.");
  if (!response.ok) throw Error((await response.text()).slice(0, 250));
  return response.json();
}
function installProgress(status) {
  const output = status.output_bytes
    ? Math.ceil(status.output_bytes / 1024) + " KB output; last activity " + status.quiet + "s ago"
    : "waiting for installer output";
  return status.step + " · " + status.elapsed + "s elapsed · " + output;
}
function applyMcpStatus(status) {
  mcp.source = status.source;
  mcp.target = status.target;
  mcp.workspace = status.workspace;
  mcp.otherInstall = status.other_install;
  mcp.installAction = status.installed ? "install-local" : "install";
  mcp.installed = !!status.installed && status.target_matches === true &&
    !status.other_install && status.state !== "running";
  mcp.enabled = mcp.installed && !mcp.disabled;
}
function mcpStatusMessage(status) {
  if (status.installed && !status.target_matches)
    return "Detected Comfy MCP targets " + (status.target || "an unknown workspace") +
      ". Current install: " + status.workspace + ". Install for this instance.";
  if (status.other_install)
    return "Found an older shared Packwright MCP install. Install for this ComfyUI instance.";
  return status.installed ? "Installed · " + (status.source || "Comfy MCP") +
    " · Targets current install: " + status.workspace +
    (mcp.disabled ? " · Disabled" : "") : "Comfy MCP executables were not found.";
}
async function watchMcpInstall(enableAfter = false) {
  mcp.pending = true;
  mcp.enabled = false;
  try {
    while (true) {
      const status = await profileRequest("mcp", { action: "status" });
      if (status.state === "running") {
        mcp.message = installProgress(status);
        broadcast();
        await new Promise((resolve) => setTimeout(resolve, 2000));
        continue;
      }
      if (status.state === "failed") throw Error(status.error || "Comfy MCP installation failed.");
      applyMcpStatus(status);
      if (!mcp.installed) throw Error(mcpStatusMessage(status));
      if (enableAfter) {
        mcp.message = "Installation finished. Testing Comfy MCP connection…";
        broadcast();
        const result = await profileRequest("mcp", { action: "test", mode: mcp.mode });
        mcp.enabled = result.installed;
        mcp.disabled = !mcp.enabled;
        mcp.message = result.count ? "Connected · " + result.count + " tools available" : "Connected to this ComfyUI server.";
      } else {
        mcp.enabled = false;
        mcp.disabled = true;
        mcp.message = "Installed · Disabled";
      }
      break;
    }
  } catch (ex) {
    mcp.message = ex.message;
    mcp.enabled = false;
  } finally {
    mcp.pending = false;
    persist();
    broadcast();
  }
}
function snapshot() {
  return JSON.stringify({ projects, chats });
}
async function initialize() {
  const data = await profileRequest("projects", {});
  ({ profile, revision, projects, chats } = data);
  agent = await profileRequest("agent", {});
  storageKey = key + ".settings." + profile;
  const prefs = JSON.parse(localStorage.getItem(storageKey) || "{}");
  autoApply = prefs.autoApply === true;
  connections = prefs.connections || {};
  mcp.dismissed = prefs.mcpDismissed === true;
  mcp.mode = prefs.mcpMode === "review" ? "review" : "full";
  mcp.consent = prefs.mcpConsent === true;
  mcp.disabled = !mcp.consent || prefs.mcpDisabled === true;
  try {
    const status = await profileRequest("mcp", { action: "status" });
    applyMcpStatus(status);
    if (status.state === "running") {
      mcp.message = installProgress(status);
      void watchMcpInstall(mcp.consent);
    } else if (status.state === "failed") {
      mcp.message = status.error;
    } else {
      mcp.message = mcpStatusMessage(status);
    }
  } catch (ex) {
    mcp.message = ex.message;
    mcp.dismissed = true;
  }
  previous = snapshot();
  const project = projects.some((p) => p.id === prefs.project) ? prefs.project : "general";
  current = (prefs.active ? chats.find((c) => c.id === prefs.active) : chats[0]) ||
    fresh(project, prefs.provider || "Codex");
}
function persist() {
  try {
    localStorage.setItem(storageKey, JSON.stringify({
      mcpDisabled: mcp.disabled, mcpConsent: mcp.consent,
      mcpMode: mcp.mode, mcpDismissed: mcp.dismissed,
      autoApply, active: current.id, project: current.project,
      provider: current.provider, connections,
    }));
  } catch {
    error = "Browser settings could not be saved.";
  }
  const next = snapshot();
  if (previous === next) return;
  previous = next;
  writes = writes.then(async () => {
    const result = await profileRequest("projects", { ...JSON.parse(next), revision });
    revision = result.revision;
    saveError = "";
    broadcast();
  }).catch((ex) => {
    previous = null;
    saveError = "Changes are only in memory. " + ex.message;
    broadcast();
  });
}
function connection(name, options = connections[name] || {}) {
  return {
    ...options,
    key: options.url === connections[name]?.url ? secrets.get(name) || "" : "",
  };
}
function activate(c) {
  lastConnectionError = undefined;
  current = c;
  proposal = null;
  undo = null;
  draft = "";
  persist();
}
let external, popup,
  frame,
  busy = false,
  streamText = "",
  streamStatus = "",
  proposal,
  undo,
  undoProposal,
  undoApplied = false,
  error = "",
  draft = "";
const state = () => ({
  agent, mcp,
  autoApply,
  messages: current.messages,
  provider: current.provider,
  projects,
  connections,
  hasKeys: [...secrets.keys()],
  active: current.id,
  project: current.project,
  busy,
  streamText,
  streamStatus,
  error: saveError || error,
  draft,
  history: chats.map((c) => ({
    id: c.id,
    project: c.project,
    title: c.title || c.messages[0]?.text.slice(0, 60),
  })),
  approval: proposal?.approval,
  canUndo: !!undo,
});
function broadcast() {
  for (const w of [frame?.contentWindow, popup, external]) {
    if (w && !w.closed) w.postMessage({ packwright: state() }, location.origin);
  }
}
function append(role, text, details = {}) {
  const message = { role, text, ...details };
  current.messages.push(message);
  chats = [current, ...chats.filter((c) => c !== current)];
  persist();
  return message;
}
function applyProposal(edit) {
  const previousApplied = edit.applied;
  const change = applyPlan(
    app,
    window.LiteGraph,
    edit.plan,
    edit,
    edit.applied,
  );
  if (!change) {
    append("assistant", "The canvas already matches the proposal.");
    return;
  }
  undo = change;
  undoProposal = edit;
  undoApplied = previousApplied;
  edit.applied = true;
  append("assistant", "Applied to the canvas.");
}
function actionResult(title, result) {
  try {
    const info = JSON.parse(result);
    if (info.prompt_id && info.status === "queued")
      return "Queued the workflow. Job ID " + info.prompt_id;
    if (info.download_id && !info.error)
      return "Download " + (info.status || "submitted") + " · ID " + info.download_id;
  } catch {
    // Some MCP versions return plain text.
  }
  return title + "\n" + result;
}
async function ask(text, keepDraft = false) {
  const request = { id: crypto.randomUUID(), controller: new AbortController(), cancelled: false };
  activeRequest = request;
  if (proposal?.approval) proposal = null;
  busy = true;
  streamText = streamStatus = "";
  if (!keepDraft) draft = "";
  append("user", text);
  broadcast();
  let lookup = [];
  try {
    await pendingCancel;
    if (request.cancelled) return;
    while (true) {
      let answer;
      {
        const data = context(app, defs, text, lookup);
        streamText = "";
        const res = await api.fetchApi("/packwright/chat/stream", {
          method: "POST",
          timeoutMs: null,
          signal: request.controller.signal,
          headers: { "Content-Type": "application/json", "X-Packwright": "1" },
          body: JSON.stringify({
            provider: current.provider,
            connection: connection(current.provider),
            ...data,
            useMcp: mcp.enabled,
            mcpStatus: { installed: mcp.installed, enabled: mcp.enabled, detail: mcp.message },
            previousConnectionError: lastConnectionError,
            mcpMode: mcp.mode,
            session,
            requestId: request.id,
            localWorkflow: mcp.enabled ? app.graph.serialize() : undefined,
            profile,
            project: current.project,
            messages: current.messages.slice(-10).map(({ role, text }) => ({ role, text })),
          }),
        });
        answer = await readChatStream(res, (event) => {
          if (request.cancelled) return;
          if (event.type === "preview") streamText = event.text;
          if (event.type === "activity") streamStatus = event.text;
          broadcast();
        });
      }
      if (request.cancelled) return;
      lastConnectionError = undefined;
      if (answer.stopped) break;
      if (answer.canvasRun === true) {
        try {
          const queued = await runCanvas(app, api);
          append("assistant", queued
            ? "Queued the current canvas workflow. Progress and node previews will appear here."
            : "The canvas did not confirm a queued job. Check ComfyUI's queue and validation errors.");
        } catch (ex) {
          append("assistant", "Could not queue the current canvas workflow: " + ex.message);
          lastConnectionError = { operation: "run canvas", error: ex.message };
        }
        break;
      }
      if (answer.approval && mcp.enabled) {
        proposal = { approval: answer.approval };
        append("assistant", answer.reply);
        break;
      }
      if (Array.isArray(answer.lookup) && answer.lookup.length) {
        lookup = [...new Set([...lookup, ...answer.lookup.filter(q => typeof q === "string")])];
        continue;
      }
      const nodes = Array.isArray(answer.nodes) ? answer.nodes : [];
      const links = Array.isArray(answer.links) ? answer.links : [];
      const updates = Array.isArray(answer.updates) ? answer.updates : [];
      const prepared = prepareUpdates(app.graph, updates);
      const edit = nodes.length || links.length || prepared.length
        ? { plan: { nodes, links, updates: prepared }, applied: false } : null;
      append("assistant", answer.reply,
        edit ? { id: crypto.randomUUID(), proposal: edit } : {});
      if (autoApply && edit) {
        try {
          applyProposal(edit);
        } catch (ex) {
          error = ex.message;
          lastConnectionError = { operation: "apply", error };
        }
      }
      break;
    }

  } catch (ex) {
    if (!request.cancelled) throw ex;
  } finally {
    if (activeRequest === request) {
      activeRequest = null;
      busy = false;
      streamText = streamStatus = "";
      broadcast();
    }
  }
}

function cancelActiveRequest() {
  const request = activeRequest;
  if (!request || request.cancelled) return;
  request.cancelled = true;
  activeRequest = null;
  busy = false;
  streamText = streamStatus = "";
  append("assistant", "Cancelled");
  broadcast();
  pendingCancel = pendingCancel.then(() =>
    profileRequest("chat/cancel", { session, requestId: request.id }))
    .catch((ex) => { error = "Could not stop the provider: " + ex.message; broadcast(); })
    .finally(() => request.controller.abort());
}

window.addEventListener("message", async (e) => {
  if (
    e.origin !== location.origin ||
    !e.source ||
    (e.source !== frame?.contentWindow && e.source !== popup)
  )
    return;
  handleAction(e.data, (data) => e.source.postMessage(data, location.origin),
    e.ports[0] && ((value) => e.ports[0].postMessage(value)));
});
async function handleAction(data, send, reply) {
  const { pwAction: a, value: v } = data || {};
  if (!a) return;
  if (a === "cancel") {
    cancelActiveRequest();
    return;
  }
  if (a === "mcp") {
    if (v === "stop" && busy) {
      try {
        await profileRequest("mcp", { action: "stop", session });
      } catch (ex) {
        error = ex.message;
        broadcast();
      }
      return;
    }
    if (mcp.pending || busy) return;
    if (v === "dismiss") mcp.dismissed = true;
    else if (v === "full" || v === "review") {
      mcp.mode = v;
      mcp.message = "";
      if (proposal?.approval) proposal = null;
    } else if (v === "disable") {
      mcp.disabled = true;
      mcp.enabled = false;
      if (proposal?.approval) proposal = null;
      mcp.message = "";
    } else if (v === "check") {
      mcp.pending = true;
      mcp.message = "Checking this ComfyUI installation…";
      broadcast();
      try {
        const status = await profileRequest("mcp", { action: "status" });
        applyMcpStatus(status);
        if (status.state === "running") {
          mcp.message = installProgress(status);
          await watchMcpInstall(mcp.consent);
        } else {
          mcp.message = status.state === "failed" ? status.error : mcpStatusMessage(status);
        }
      } catch (ex) {
        mcp.message = ex.message;
      } finally {
        mcp.pending = false;
      }
    } else if (v === "install" || v === "install-local" || v === "reinstall" || v === "test") {
      mcp.consent = true;
      mcp.pending = true;
      mcp.message = v === "reinstall" ? "Reinstalling Comfy MCP…"
        : v === "install" || v === "install-local" ? "Installing and testing Comfy MCP…" : "Checking Comfy MCP…";
      broadcast();
      if (v === "install" || v === "install-local" || v === "reinstall") {
        try {
          await profileRequest("mcp", { action: v });
        } catch (ex) {
          if (!/fetch timeout/i.test(ex.message)) {
            mcp.message = ex.message;
            mcp.pending = false;
            persist();
            broadcast();
            return;
          }
        }
        await watchMcpInstall(true);
      } else {
        try {
          const result = await profileRequest("mcp", { action: "test", mode: mcp.mode });
          mcp.installed = mcp.enabled = result.installed;
          mcp.disabled = false;
          mcp.message = result.count ? "Connected · " + result.count + " tools available" : "Connected to this ComfyUI server.";
        } catch (ex) {
          mcp.enabled = false;
          mcp.message = ex.message;
        } finally {
          mcp.pending = false;
        }
      }
    } else return;
    persist();
    broadcast();
    return;
  }
  if (a === "agent") {
    try {
      agent = await profileRequest("agent", { folder: v });
      agent.feedback = "Agent folder saved.";
    } catch (ex) {
      agent.feedback = ex.message;
    }
    broadcast();
    return;
  }
  if (a === "knowledge" && reply) {
    try {
      reply({ result: await profileRequest("knowledge", v) });
    } catch (ex) {
      reply({ error: ex.message });
    }
    return;
  }
  if (a === "models") {
    try {
      const r = await api.fetchApi("/packwright/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Packwright": "1" },
        body: JSON.stringify({ provider: "OpenCode", modelsOnly: true }),
      });
      send({ pwModels: r.ok ? (await r.json()).models : [] });
    } catch {
      send({ pwModels: [] });
    }
    return;
  }
  if (a === "ping") {
    send({ pwAlive: true });
    return;
  }
  if (a === "ready") {
    broadcast();
    return;
  }
  if (a === "draft") {
    draft = v;
    broadcast();
    return;
  }
  if (busy) return;
  error = "";
  try {
    if (a === "mcpDecision") {
      const action = proposal?.approval;
      if (!mcp.enabled || !action || action.id !== v?.id) return;
      proposal = null;
      busy = true;
      broadcast();
      try {
        const response = await profileRequest("mcp/action", {
          session, id: action.id, decision: v.decision,
        });
        append("assistant", actionResult(action.title, response.result));
      } finally {
        busy = false;
      }
    }
    if (a === "autoApply") {
      autoApply = v === true;
      persist();
    }
    if (a === "send" && v.trim()) {
      try {
        await ask(v.trim());
      } catch (ex) {
        if (!draft) draft = v;
        throw ex;
      }
    }
    if (a === "configure" || a === "test") {
      const options = { url: v.url.trim(), model: v.model.trim() };
      const token = v.clear
        ? ""
        : v.token.trim() || connection(v.name, options).key;
      if (a === "test") {
        try {
          const res = await api.fetchApi("/packwright/chat", {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-Packwright": "1",
            },
            body: JSON.stringify({
              provider: v.name,
              connection: { ...options, key: token },
              test: true,
            }),
          });
          const detail = res.ok ? "" : await res.text();
          lastConnectionError = res.ok ? undefined : { provider: v.name, error: detail };
          send({ testResult: res.ok ? "Connection successful" : detail });
        } catch (ex) {
          lastConnectionError = { provider: v.name, error: ex.message };
          send({ testResult: ex.message });
        }
        return;
      }
      connections[v.name] = options;
      if (token) secrets.set(v.name, token);
      else secrets.delete(v.name);
      current.provider = v.name;
      persist();
    }
    if (a === "provider") {
      current.provider = v;
      persist();
    }
    if (a === "new") activate(fresh(current.project, current.provider));
    if (a === "open") activate(chats.find((c) => c.id === v) || current);
    if (a === "project") {
      const p = { id: crypto.randomUUID(), name: v };
      projects.push(p);
      activate(fresh(p.id, current.provider));
    }
    if (a === "switchProject")
      activate(
        chats.find((c) => c.project === v) || fresh(v, current.provider),
      );
    if (a === "renameProject") {
      projects.find((p) => p.id === v.id).name = v.text;
      persist();
    }
    if (a === "renameChat") {
      chats.find((c) => c.id === v.id).title = v.text;
      persist();
    }
    if (a === "move") {
      chats.find((c) => c.id === v.id).project = v.project;
      persist();
    }
    if (
      a === "removeProject" &&
      v !== "general" &&
      !chats.some((c) => c.project === v)
    ) {
      const i = projects.findIndex((p) => p.id === v);
      if (i >= 0) projects.splice(i, 1);
      if (current.project === v) activate(fresh("general", current.provider));
      persist();
    }
    if (a === "delete") {
      chats = chats.filter((c) => c.id !== v);
      if (current.id === v) activate(fresh(current.project, current.provider));
      persist();
    }
    if (a === "discard") {
      const message = current.messages.find(m => m.id === v);
      if (message?.proposal) {
        if (!message.proposal.applied)
          append("assistant", "Proposal discarded.");
        delete message.proposal;
        persist();
      }
    }
    if (a === "apply") {
      const edit = current.messages.find(m => m.id === v)?.proposal;
      if (edit?.plan) applyProposal(edit);
    }
    if (a === "undo" && undo) {
      undo();
      if (undoProposal) undoProposal.applied = undoApplied;
      undo = null;
      undoProposal = null;
      append("assistant", "Undid the last " + displayName + " edit.");
    }
  } catch (ex) {
    error = ex.message;
    lastConnectionError = { operation: a, error: ex.message };
  }
  broadcast();
}
function pop() {
  if (popup && !popup.closed) return popup.focus();
  external?.close();
  external = null;
  const token = crypto.randomUUID();
  popup = window.open(page + "#" + token, "_blank", "popup,width=520,height=760");
  if (popup && !popup.closed) return popup.focus();

  // Desktop hands the URL to the system browser and returns no window.
  let attached = false;
  const link = companion(token, "canvas", (data, send, reply) => {
    if (external !== link) return;
    attached = true;
    handleAction(data, send, reply);
  }, () => {
    if (external !== link) return;
    external = null;
    if (!attached) {
      error = "Could not open chat. Allow pop-ups and restart ComfyUI if needed.";
      broadcast();
    }
  });
  external = link;
  error = "";
  broadcast();
}
app.registerExtension({
  name: "BExplains.Packwright",
  beforeRegisterNodeDef(_, def) {
    defs.set(def.name, def);
  },
  setup() {
    const sidebarStyle = document.createElement("link");
    sidebarStyle.rel = "stylesheet";
    sidebarStyle.href = new URL("./sidebar.css", import.meta.url).href;
    document.head.append(sidebarStyle);
    app.extensionManager.registerSidebarTab({
      id: "packwright",
      title: displayName,
      tooltip: displayName + " by BExplains",
      icon: "packwright-sidebar-icon",
      type: "custom",
      async render(el) {
        el.textContent = "Loading " + displayName + " projects…";
        try {
          initialized ??= initialize();
          await initialized;
        } catch (ex) {
          initialized = null;
          el.textContent = displayName + " could not open this profile. " + ex.message;
          return;
        }
        frame = document.createElement("iframe");
        frame.title = displayName + " by BExplains";
        frame.style.cssText =
          "display:block;width:100%;height:100%;border:0;flex:1;min-height:0";
        frame.src = page;
        frame.onload = () => {
          frame.contentWindow.openPackwright = pop;
          broadcast();
        };
        el.style.height = "100%";
        el.replaceChildren(frame);
      },
    });
  },
});
