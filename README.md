# Packwright: Preview Edition by BExplains

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="web/assets/packwright-bexplains-color-dark.svg">
  <img src="web/assets/packwright-bexplains-color-light.svg" alt="Packwright by BExplains" width="365">
</picture>

> [!CAUTION]
> **BEST-EFFORT WORK IN PROGRESS — RESULTS DEPEND ON THE LLM YOU USE.**
>
> This connector is an experimental interface between a chat model and your
> ComfyUI installation. It is not a reliable workflow builder or an assurance
> that a proposed graph will run, produce usable media, or follow every detail
> of your request. Different LLMs, providers, model versions and settings can
> behave very differently with the same prompt. The installed nodes, models,
> ComfyUI version and available tools also affect what Packwright can do.
>
> Expect incomplete or incorrect node choices, links, widget values, file
> selections and explanations. The model may stop at a proposal, miss an
> available tool, misunderstand a tool result or fail to finish a requested
> run. A successful structural edit is not evidence of a successful generation
> or of output quality. Check the proposed changes, selected files and model
> compatibility before applying or running a workflow. Inspect the actual
> queue result and output before treating a task as complete.
>
> Auto Apply can change the active canvas, and Full Comfy MCP access can use
> the permissions of the local server to read or change files, install
> software, queue jobs and invoke services that cost money. Keep backups of
> important workflows and data. Use a provider and tools you trust. This
> project is under active development; behavior, compatibility and guidance
> may change.

Chat with [Packwright](https://github.com/BExplains/packwright) alongside your live ComfyUI workflow, in the sidebar or a separate browser window. Ask your chosen model questions about RefPacks and the current workflow, or ask it to edit that workflow. When Comfy MCP is installed, the model can use the tools advertised by its server.

Packwright is a local preview with projects, saved conversations, personal and project notes, and Codex, Claude Code, Antigravity CLI, Gemini CLI, OpenCode and Chat Completions provider connections. It adds no execution node. RefPacks and H3 guidance are included, and ordinary ComfyUI tasks can use the same interface. Model reliability, installed nodes and available tools determine what a particular request can accomplish.

## Installation and requirements

You need a working ComfyUI installation, access through `127.0.0.1` or `localhost`, and one configured [chat provider](#providers-and-data). RefPacks packages are needed for RefPacks nodes. Comfy MCP is recommended and optional.

### Quick install from the ComfyUI folder

Open a terminal in the ComfyUI directory that contains `custom_nodes/`. These commands are for a fresh installation and require Git, Python and access to this repository while it is private. They put the agent beside ComfyUI and the connector inside `custom_nodes/`.

PowerShell (Windows):

```powershell
git clone https://github.com/BExplains/ComfyUI-Packwright.git .\custom_nodes\ComfyUI-Packwright
git clone https://github.com/BExplains/packwright.git ..\packwright
python ..\packwright\install_connector.py .\custom_nodes
```

Shell (Linux or macOS):

```sh
git clone https://github.com/BExplains/ComfyUI-Packwright.git ./custom_nodes/ComfyUI-Packwright
git clone https://github.com/BExplains/packwright.git ../packwright
python3 ../packwright/install_connector.py ./custom_nodes
```

Restart ComfyUI, then open Packwright in the sidebar and configure a provider. The installer records the cloned agent folder; it does not install or update Comfy MCP.

### Manual installation

1. Clone or download the [Packwright agent](https://github.com/BExplains/packwright) to a folder **outside** ComfyUI. Keep its `SKILL.md`, `Roles/` and `knowledge/` together.
2. Clone or download this connector repository into the `custom_nodes` directory used by your ComfyUI installation. Name the folder `ComfyUI-Packwright`; its `__init__.py` and `web/` must be directly inside that folder. Git access to this repository is required while it is private.
3. From the agent folder, run `python install_connector.py "<path to ComfyUI/custom_nodes>"`. This verifies an existing connector and records that agent folder for the sidebar. If the connector was extracted somewhere else instead, add `--connector-source "<path to extracted ComfyUI-Packwright>"`; the installer copies it when the target does not exist. You can also select the agent folder later under **Gear → Packwright agent → Use this folder**.
4. Restart ComfyUI. In ComfyUI Desktop, restart the application so the backend loads the extension. Open the Packwright speech-bubble sidebar tab. Use the gear to configure a provider, test it, then choose **Save and use**.
5. If Comfy MCP is missing, choose **Install and enable** or **Skip** in its recommendation. You can revisit this in Settings.

The installer does not download the connector or replace connector code that is already installed. To update the connector, update its `custom_nodes/ComfyUI-Packwright` directory and restart ComfyUI. The selected agent folder is read for each new chat request; updating its guides does not require reinstalling the connector.

The sidebar, direct canvas edits and requests to run the current canvas work without MCP. Packwright queues a current-canvas run through the connected ComfyUI tab, so node progress and previews appear on that canvas. Existing MCP executables can be detected, but MCP stays disabled in a browser profile until you choose **Install and enable** or **Enable and test**. Restart ComfyUI after updating Packwright, then reopen its companion window.

Chat streams the provider's reply preview and reports MCP tool activity while a request is running. The final response still controls any proposed canvas edit. Streaming shows progress; it does not shorten model or tool execution time. While a request is running, the Send button becomes Stop. Stopping marks the turn Cancelled, ends the active provider request, ignores late response data, and lets you start another request.

### Recommended optional setup · Comfy MCP

On first open, Packwright checks for [Comfy-Org/comfy-mcp](https://github.com/Comfy-Org/comfy-mcp) and its required [comfy-cli](https://github.com/Comfy-Org/comfy-cli) engine. It checks Packwright’s private environment, ComfyUI’s Python scripts directory and the server’s PATH. You can set `COMFY_BIN` to the full path of the CLI for a PATH-based server. A client configuration in another application alone does not make these executables available to ComfyUI.

- **Install and enable** requires Git on PATH, Python 3.10+ with uv or venv and pip, internet access to GitHub and PyPI, and a writable home folder. Packwright clones the official v0.12.0 release into temporary storage, verifies its commit and installs it alongside comfy-cli 1.31.0 in an installation-specific folder under `~/.packwright/comfy-mcp/instances/`. A managed install from another ComfyUI workspace is not reused. It verifies the connection. The clone is temporary. ComfyUI’s Python packages and global MCP settings are unchanged.
- Setup runs in the background. The recommendation card and Settings show the current step, elapsed time, how much installer output has arrived, and the time since the last output. Reloading Packwright resumes the progress display while ComfyUI stays running. Package installation can take up to an hour before its step times out.
- **Skip** dismisses the recommendation for this browser and ComfyUI profile. Return to **Settings → Comfy MCP** to install later. A detected external installation requires **Enable and test** before Packwright uses it.
- **Check install status** in the gear menu rereads the executable paths and asks comfy-cli which workspace it resolves under Packwright’s launch settings. If it points elsewhere, Packwright reports that path and offers **Install for this instance**. It also offers an instance install when it finds the older shared Packwright environment. **Reinstall Comfy MCP** refreshes this instance’s private environment in place; it does not modify an external installation found on PATH. A reinstall uses the same background progress display and then tests the connection. If the package step fails, retry the reinstall to repair the private environment.
- If setup fails, verify the prerequisites and retry in Settings. Restart ComfyUI after installing manually or changing PATH.

### Manual Comfy MCP installation

Comfy's [quickstart](https://github.com/Comfy-Org/comfy-mcp#quickstart) installs both `comfy-mcp` and `comfy-cli`. The MCP package does not install its CLI engine automatically. You already have ComfyUI, so skip the upstream `comfy install` step.

For a separate environment in your home folder, the following commands use the versions currently installed by Packwright. Run them in PowerShell on Windows.

```powershell
python -m venv "$HOME/.packwright/comfy-mcp-manual/venv"
& "$HOME/.packwright/comfy-mcp-manual/venv/Scripts/python.exe" -m pip install "comfy-mcp==0.12.0" "comfy-cli==1.31.0"
& "$HOME/.packwright/comfy-mcp-manual/venv/Scripts/comfy-mcp.exe" --version
& "$HOME/.packwright/comfy-mcp-manual/venv/Scripts/comfy.exe" --version
```

On Linux or macOS, use a terminal.

```sh
python3 -m venv "$HOME/.packwright/comfy-mcp-manual/venv"
"$HOME/.packwright/comfy-mcp-manual/venv/bin/python" -m pip install "comfy-mcp==0.12.0" "comfy-cli==1.31.0"
"$HOME/.packwright/comfy-mcp-manual/venv/bin/comfy-mcp" --version
"$HOME/.packwright/comfy-mcp-manual/venv/bin/comfy" --version
```

Make `comfy-mcp` available on the PATH inherited by ComfyUI and provide `comfy` beside it, on PATH or through `COMFY_BIN`. Restart ComfyUI and open Packwright. Settings provides **Enable and test** for the detected installation.

A successful version check confirms installation. Testing the connection verifies that Packwright can start the server. A bare `comfy-mcp` command waits for MCP messages on standard input and can appear idle. Packwright starts it as needed.

### Using Comfy MCP

**Full access is the default mode after you enable Comfy MCP.** Ask in ordinary language, for example “Validate the active workflow, run it and find the output.” The chat model chooses tools from the installed server. The footer shows the current mode. Change it under **Settings → Comfy MCP**. The choice is saved per browser and ComfyUI profile.

- **Full** exposes all advertised tools and arguments, including tools added in later server versions. Use ComfyUI MCP with full access through Packwright, as you would through another agent. This can share local data, run jobs, change files, install software, restart ComfyUI or spend credits. Use a trusted provider and workflows. The server, provider and account still enforce their own permissions. **Stop further MCP calls** ends the sequence. Submitted jobs can continue.
- **Disable Comfy MCP** leaves direct canvas integration available. Profiles with a saved off setting can reconnect with **Enable and test**.
- **Review** shows the tool name and arguments for your approval before execution.

In Review mode choose **Approve once** or **Discard**. Approval expires after five minutes. Auto Apply cannot approve a card. Approval runs the snapshot captured for that call. Packwright starts Comfy MCP from the running ComfyUI code directory so comfy-cli resolves that installation as its workspace. Check the `server_info` workspace before installation or download. Codex's read-only subprocess sandbox does not make the separate Comfy MCP workspace read-only.

In Full mode Packwright connects to MCP and exposes the discovered tools to each provider. Codex, Claude, Antigravity, Gemini and OpenCode use the JSON bridge. Chat Completions providers receive the tools as functions. Packwright forwards tool results and leaves the MCP server’s startup instructions out of the provider prompt. The bridge is also available when an endpoint explicitly rejects tool support. Each additional provider turn can add cost. Restarting the host can disconnect Packwright before it receives the result.

If a provider echoes an MCP result instead of continuing the request, Packwright retries once and then reports the incomplete task in plain language. A successful `install_node` result that requires a restart shows a reminder to restart ComfyUI before using the new nodes; reloading the browser does not load them.

With MCP enabled the local Packwright backend receives the canvas JSON separately from the provider request. Workflow tools use a temporary file. The provider receives the usual graph summary and requested tool results, which can include widget values, workflow notes, filenames, job details, errors, output URLs and system information. Keep secrets out of workflows. Disable MCP in Settings to stop these requests.

“Run this workflow” for the current canvas uses the live tab's Run path, even when a model requests `run_workflow` with `workflow_path: "@canvas"`. This keeps Preview Image and other node outputs attached to the visible graph. Running a separate workflow file through Comfy MCP still uses its own job path. A canvas run is queued, not completed, when Packwright reports that it was queued; inspect the canvas and queue for the result.

### MCP access and risks

Comfy's [security policy](https://github.com/Comfy-Org/comfy-mcp/blob/main/SECURITY.md#threat-model) treats the local installation and its privileges as trusted. The server gives an agent substantial control over that installation. Its input validation does not provide filesystem isolation.

- Tools can read and write files accessible to your user account. Workflows and custom nodes can execute code with that account's privileges.
- Server management can interrupt jobs or modify the installation. Launch options can expose ComfyUI to a network.
- Workflow notes, templates and tool results can contain instructions intended to mislead a model. Comfy treats this content as untrusted and explicitly considers prompt injection in its threat model.
- A valid workflow can still exhaust memory and terminate ComfyUI. Running a local LLM alongside ComfyUI also consumes shared compute and memory.

Packwright's separate Python environment isolates package dependencies. MCP operations still have the permissions of the processes running them. Choose software, nodes, workflows and providers you trust, and keep backups of work that matters.

**Local execution can still involve external services and charges.** Comfy's [spending guidance](https://github.com/Comfy-Org/comfy-mcp#spending-credits-on-partner-models) explains that partner tools and workflows with paid nodes can spend credits. Its consent checks cover recognized partner nodes, and arbitrary custom nodes may call other paid services. Full access in Packwright does not remove Comfy's own confirmation or account requirements.

**Provider privacy also matters.** Information returned by MCP tools can enter the model conversation and be retained under that provider's policies. Enabling a local MCP server does not make a hosted chat provider local. Review what your workflow contains and which provider will receive it.

Users choose whether MCP is installed and whether Packwright uses Full, Review or Disabled mode. Full access permits the agent to use the installed server's capabilities for the requested task. Review adds Packwright's approval controls for its supported operations. Stopping further calls or disabling MCP does not undo completed changes or cancel jobs already submitted.

## Try it

1. Open ComfyUI directly on `127.0.0.1` or `localhost`.
2. Click the **Packwright** speech bubbles in the sidebar. The history button opens recent conversations. The arrow at the top right opens a separate window attached to this tab. In ComfyUI Desktop, the arrow opens your default browser. Keep the original canvas open. After refreshing either window, reopen the chat from the sidebar arrow. A red warning means the chat is disconnected.
3. Choose a provider in the composer. Select one or more nodes and ask “What do these nodes do?” Or try “Add a Load RefPack connected to Add RefPack and set the role to item.”
4. Choose **Apply to canvas** or **Discard** on a proposal beneath its chat reply. Proposals remain with the conversation across later messages and reloads. Expand **Details** to inspect node types, values and links. The undo arrow reverses the latest Packwright edit if the graph still matches. Use ComfyUI's history for intervening edits.

The extension works with installed node types. The example requires shared RefPacks. Select your own files and models before running. Proposals support adding nodes, updating simple widgets on existing and new nodes and connecting inputs on the main canvas. Reapplying a proposal can replace a connection already on the target input. Custom widgets, dynamic ports and subgraphs can require manual work.

Desktop pairs the browser with the launching canvas through the local ComfyUI server. The launch link contains a temporary pairing code that the chat removes from the address bar. Keep the link private. Opening another external chat from the same canvas disconnects the previous one. Restart ComfyUI after updating the extension to load the connection route.

## Edit the active workflow

Ask Packwright to change an existing setting. For example, “Fix the H3 size error by setting width and height to 320. Keep the length unchanged.” The proposal shows the node IDs and old and new values. The proposal addresses widgets by node ID and name. Custom controls can require manual adjustment.


**Settings → Canvas → Auto Apply** applies new proposals as they arrive. It starts off and remembers your choice in this browser. It never queues a job. **Apply to canvas (Applied)** can retry missing nodes and links, including after reloading the chat. Apply uses the current canvas, including intervening edits; invalid nodes, sockets or values report an error from the attempted operation. Undo reverses the most recent addition or repair if the graph still matches. If applying fails, the proposal stays visible.

## Projects and settings

Open the history drawer to create projects. Existing conversations appear in General. Pick a project and use New chat to start a separate thread. The menu beside a chat lets you rename, move or delete it. Empty projects can be removed. Projects and conversations belong to the selected ComfyUI profile. Each message reads the current canvas, regardless of project. Other chats are excluded from the model context.

Use the gear to configure a connection, test it with a short synthetic prompt, then choose Save and use. The composer switches providers for the current conversation. Switching providers sends recent messages from that thread to the newly selected provider on your next request. Model and endpoint preferences apply across projects.

## Providers and data

- **Codex** uses the signed-in Codex CLI on the ComfyUI process PATH. Check `codex login status`. Each message uses an ephemeral invocation with shell and multi-agent tools disabled. The read-only shell sandbox does not restrict the separate Comfy MCP server.
- **Claude** uses the signed-in Claude Code CLI on the ComfyUI process PATH. Select its configured default model or enter a model name. Each message uses a separate non-interactive invocation without session persistence, built-in tools or configured MCP servers. Packwright controls Comfy MCP access separately.
- **Antigravity** uses the signed-in Antigravity CLI (`agy`) on the ComfyUI process PATH. Leave the model blank for its default or enter a model slug. Each request is headless and denies CLI tool actions; Packwright controls Comfy MCP separately.
- **Gemini** uses the signed-in Gemini CLI on the ComfyUI process PATH. Leave the model blank for its default or enter a model ID. Each request is headless with a temporary policy denying CLI tool calls; Packwright controls Comfy MCP separately.
- **OpenCode** uses the installed CLI or the Windows Desktop CLI to connect to its own background service. Choose a model from the list or leave it blank to use the configured default. Manage credentials in OpenCode. Each invocation creates an archived session with the service's permissions and retention settings. Packwright does not import OpenCode history.
- **LM Studio**, **llama.cpp** and **OpenAI compatible** use Chat Completions. Enter an HTTPS API base or a loopback HTTP base including the API path. The defaults use ports 1234 and 8080 for local servers. Set an explicit model ID or leave it blank to try the first model from /models. Use a model capable of following JSON instructions.
- Direct API keys stay in the ComfyUI tab's memory. Reloading ComfyUI or changing the endpoint clears that key. Only URLs and model IDs persist. Do not embed secrets in those fields.

Use this preview on a trusted local machine. The chosen provider receives the message, recent chat, Packwright instructions, node types, relevant definitions and a summary of the active graph. This may include prompt text, file names and widget values. Avoid sensitive workflows. The summary omits common credential fields and media tensors. MCP tools can transfer files and expose other data separately. Codex uses your account.

The graph summary prioritizes selected nodes and includes up to 80 nodes, installed type names and 32 definitions per turn. The LLM can request exact definitions from the installed list. Earlier chat can refer to another workflow. Start a new chat when changing tasks. Packwright saves conversations in the profile’s `packwright/projects.json`. Browser settings hold connection preferences, Auto Apply and the last selection. Use the chat menu to delete saved conversations.

## Local knowledge

Open **Settings → Local knowledge** and choose **Personal** or **Project**. Personal preferences are shared across this ComfyUI installation; project notes belong to the active project in the active profile. Save plain text or Markdown. Clear and save to remove a file. The next chat request uses your changes. Specific requests override project notes, which override personal defaults. Model constraints still apply.

You can also ask Packwright in chat to save or revise personal or active project knowledge. It uses the current file content, preserves unrelated notes, and confirms whether the write succeeded. This updates user-controlled knowledge only; bundled model guides are maintained in the skill repository.

The editor also offers **Download file** to save the current stored `user-knowledge.md` or `project-knowledge.md` locally. Save any editor changes first if you want them included in the download.

ComfyUI resolves its configured user directory and the active profile beneath it. Back up the entire configured user directory to include both installation-wide and profile data. Anyone using the installation can access personal knowledge; anyone sharing a profile shares its project data.

- `projects.json` contains the project list and conversations. A stale tab cannot overwrite a newer revision. Reload to see changes from another tab.
- `packwright/user-knowledge.md` in the configured ComfyUI user directory contains installation-wide personal notes.
- `projects/<project-id>/project-knowledge.md` contains project notes. The ID stays the same on rename. General uses `general`. Moving a chat moves its history and switches notes for the next message. Clear project notes before deleting a project if you want its file removed.

This preview starts fresh. It leaves earlier browser conversations and home-folder notes untouched and does not read them. Skill synchronization leaves the profile alone. The preview still requires localhost access.

Chat sends personal and active project notes to the selected provider, which may retain them. Use a local provider for local-only inference. Avoid secrets. Connection tests and model discovery omit notes.

## Packwright knowledge

Install the Packwright agent outside ComfyUI and select its folder under **Gear → Packwright agent**. Each sidebar request reads its SKILL.md, role and knowledge guides. An existing PACKWRIGHT_SKILL_DIR setting supplies the initial location until a folder is selected.

For extension development and contributions, see [Packdev](https://github.com/BExplains/packdev).
