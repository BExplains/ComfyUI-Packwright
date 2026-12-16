const defaults = {
  "LM Studio": "http://127.0.0.1:1234/v1",
  "llama.cpp": "http://127.0.0.1:8080/v1",
  "OpenAI compatible": "https://api.openai.com/v1",
};
export function bindSettings($, post, icon, state) {
  const source = $("source"),
    settings = $("settings"),
    model = $("model");
  bindKnowledge($, icon, state, post);
  $("gear").append(icon("gear"));
  $("back").append(icon("close"));
  $("cancel").append(icon("close"));
  $("back").onclick = () => settings.close();
  $("cancel").onclick = () => $("manage").close();
  $("addProject").onclick = () => manage($, post, state());
  source.replaceChildren(
    ...[...$("provider").options].map((o) => o.cloneNode(true)),
  );
  const models = document.createElement("datalist");
  models.id = "models";
  settings.append(models);
  function load() {
    const name = source.value,
      s = state(),
      saved = s.connections[name] || {};
    const direct = Object.hasOwn(defaults, name);
    for (const id of ["endpoint", "secret"])
      $(id).parentElement.hidden = !direct;
    $("privacy").hidden = !direct;
    $("endpoint").value = saved.url || defaults[name] || "";
    $("secret").value = "";
    $("forget").checked = false;
    const known = s.hasKeys.includes(name);
    $("forgetLabel").hidden = !direct || !known;
    $("secret").placeholder = known ? "Key set for this tab" : "Optional";
    $("feedback").textContent = "";
    model.value = saved.model || "";
    model.parentElement.hidden = name === "Codex";
    model.removeAttribute("list");
    model.placeholder = "First available model";
    if (name === "OpenCode") {
      model.setAttribute("list", "models");
      model.placeholder = "OpenCode default";
      if (!models.options.length) post("models");
    }
    if (name === "Claude") model.placeholder = "Claude Code default";
    if (name === "Antigravity" || name === "Gemini") model.placeholder = name + " CLI default";
    $("hint").textContent =
      name === "OpenCode"
        ? "Uses your local OpenCode service and its provider credentials. Leave the model blank for its default. Requests use archived sessions and follow OpenCode permissions."
        : name === "Claude"
          ? "Uses your signed-in Claude Code CLI. Leave the model blank for its default. Built-in tools and configured MCP servers are disabled for Packwright requests."
        : name === "Antigravity"
          ? "Uses your signed-in Antigravity CLI (agy). Leave the model blank for its default. CLI tools are denied for Packwright requests."
        : name === "Gemini"
          ? "Uses your signed-in Gemini CLI. Leave the model blank for its default. CLI tools are denied for Packwright requests."
        : name === "Codex"
          ? "Uses your signed-in Codex CLI."
          : "Use the API base path including /v1. A model ID skips automatic discovery.";
  }
  $("autoApply").onchange = () => post("autoApply", $("autoApply").checked);
  $("setAgent").onclick = () => post("agent", $("agentFolder").value.trim());
  $("gear").onclick = () => {
    $("autoApply").checked = state().autoApply;
    $("agentFolder").value = state().agent?.folder || "";
    source.value = state().provider;
    load();
    settings.showModal();
  };
  settings.onclose = () => {
    $("secret").value = "";
  };
  source.onchange = load;
  for (const action of ["save", "test"]) {
    $(action).onclick = () => {
      const name = source.value,
        url = $("endpoint").value.trim();
      if (defaults[name]) {
        try {
          const u = new URL(url);
          if (
            u.username ||
            u.password ||
            u.search ||
            u.hash ||
            !(
              u.protocol === "https:" ||
              (u.protocol === "http:" &&
                ["localhost", "127.0.0.1", "[::1]"].includes(u.hostname))
            )
          )
            throw Error();
        } catch {
          $("feedback").textContent =
            "Enter a local HTTP or HTTPS base URL without credentials or query parameters.";
          return;
        }
      }
      post(action === "save" ? "configure" : "test", {
        name,
        url,
        model: model.value,
        token: $("secret").value,
        clear: $("forget").checked,
      });
      if (action === "save") settings.close();
      else {
        $("feedback").textContent = "Testing connection…";
        $("test").disabled = true;
      }
    };
  }
}
function bindKnowledge($, icon, state, post) {
  const dialog = $("knowledge"), input = $("notesText"), save = $("saveNotes");
  const status = $("notesStatus"), download = $("downloadNotes");
  $("closeNotes").append(icon("close"));
  $("cancelNotes").onclick = $("closeNotes").onclick = () => dialog.close();
  dialog.onclose = () => {
    input.value = "";
    save.onclick = null;
    download.onclick = null;
  };
  function request(value) {
    return new Promise((resolve, reject) => {
      const { port1, port2 } = new MessageChannel();
      const timer = setTimeout(() => {
        port1.close();
        reject(Error("No response from ComfyUI. Reopen Packwright: Preview Edition."));
      }, 15000);
      port1.onmessage = ({ data }) => {
        clearTimeout(timer);
        port1.close();
        if (data.error) reject(Error(data.error));
        else resolve(data.result);
      };
      post("knowledge", value, port2);
    });
  }
  let version = 0;
  async function edit(scope) {
    const id = ++version, s = state(), personal = scope === "personal";
    const target = { scope, project: s.project };
    $("notesTitle").textContent = personal ? "Personal knowledge" :
      "Project · " + s.projects.find((p) => p.id === s.project).name;
    $("notesHint").textContent = personal
      ? "Shared by profiles in this ComfyUI installation. Project notes take priority."
      : "Only for this project. Your current request takes priority.";
    input.placeholder = personal ? "Prefer dark colors and female voices." :
      "Use golden lighting for the concert. Prefer guidance over reference.";
    input.value = "";
    input.disabled = save.disabled = download.disabled = true;
    status.textContent = "Loading…";
    dialog.showModal();
    try {
      const { text } = await request(target);
      if (!dialog.open || id !== version) return;
      input.value = text;
      input.disabled = save.disabled = download.disabled = false;
      input.focus();
      status.textContent = "Clear and save to remove these notes.";
      download.onclick = async () => {
        download.disabled = true;
        try {
          const latest = await request(target);
          const file = personal ? "user-knowledge.md" : "project-knowledge.md";
          const url = URL.createObjectURL(new Blob([latest.text], { type: "text/markdown;charset=utf-8" }));
          const link = document.createElement("a");
          link.href = url;
          link.download = file;
          document.body.append(link);
          link.click();
          link.remove();
          setTimeout(() => URL.revokeObjectURL(url), 60000);
          status.textContent = "Downloaded the saved " + file + ".";
        } catch (error) {
          status.textContent = error.message;
        } finally {
          if (dialog.open && id === version) download.disabled = false;
        }
      };
      save.onclick = async () => {
        save.disabled = input.disabled = true;
        status.textContent = "Saving…";
        try {
          await request({ ...target, original: text, text: input.value });
          if (id === version) dialog.close();
        } catch (error) {
          if (id !== version) return;
          status.textContent = error.message;
          input.disabled = save.disabled = false;
        }
      };
    } catch (error) {
      if (id === version) status.textContent = error.message;
    }
  }
  $("personalNotes").onclick = () => edit("personal");
  $("projectNotes").onclick = () => edit("project");
}

function manage($, post, s, item, chat = false) {
  const dialog = $("manage"),
    dest = $("destination"),
    input = $("name");
  const label = chat ? "chat" : "project";
  $("caption").textContent = item ? "Edit " + label : "New project";
  input.value = item?.name || item?.title || "";
  dest.parentElement.hidden = !chat;
  dest.replaceChildren(...s.projects.map((p) => new Option(p.name, p.id)));
  if (chat) dest.value = item.project;
  $("remove").hidden =
    !item ||
    (!chat &&
      (item.id === "general" || s.history.some((c) => c.project === item.id)));
  $("remove").textContent = "Delete";
  $("remove").onclick = () => {
    if ($("remove").textContent === "Delete") {
      $("remove").textContent = "Confirm delete";
      return;
    }
    post(chat ? "delete" : "removeProject", item.id);
    dialog.close();
  };
  $("confirm").onclick = () => {
    const text = input.value.trim();
    if (!text) {
      input.focus();
      return;
    }
    if (!item) post("project", text);
    else {
      post(chat ? "renameChat" : "renameProject", { id: item.id, text });
      if (chat && item.project !== dest.value)
        post("move", { id: item.id, project: dest.value });
    }
    dialog.close();
  };
  input.onkeydown = (e) => {
    if (e.key === "Enter") $("confirm").click();
  };
  dialog.showModal();
  input.select();
}
export function renderProjects(s, $, post, el, button, nav) {
  const list = $("recent");
  list.replaceChildren();
  for (const p of s.projects) {
    const row = el("div", "", "row folder");
    const active = p.id === s.project;
    const choose = button(p.name, () => {
      if (!active) post("switchProject", p.id);
    });
    choose.setAttribute("aria-expanded", String(active));
    const edit = button("•••", () => manage($, post, s, p));
    edit.title = "Edit project";
    row.append(choose, edit);
    list.append(row);
    if (!active) continue;
    const start = button("+ New chat", () => {
      post("new");
      nav.hidden = true;
    });
    start.className = "start";
    list.append(start);
    for (const h of s.history.filter((c) => c.project === p.id)) {
      const r = el("div", "", "row chat");
      if (h.id === s.active) r.classList.add("active");
      const menu = button("•••", () => manage($, post, s, h, true));
      menu.title = "Edit or move chat";
      r.append(
        button(h.title, () => {
          post("open", h.id);
          nav.hidden = true;
        }),
        menu,
      );
      list.append(r);
    }
  }
}
