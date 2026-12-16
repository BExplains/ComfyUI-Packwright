"""Packwright by BExplains. A frontend extension without execution nodes."""
import asyncio
import ipaddress
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import threading
from urllib.parse import urlsplit
import tempfile

import aiohttp
from aiohttp import web
from server import PromptServer
from .sync_skill import local_documents
from . import local_knowledge, comfy_tools, mcp_actions

WEB_DIRECTORY = "./web"
NODE_CLASS_MAPPINGS = {}
ROOT = Path(__file__).resolve().parent
routes = PromptServer.instance.routes
PROGRESS_KEY = web.RequestKey("packwright_progress", object)
lock = asyncio.Lock()
active_mcp = {}
active_chats = {}
cancelled_chats = {}


class ReplyPreview:
    """Extract only the reply string from a provider's partial JSON output."""

    def __init__(self, report):
        self.report = report
        self.raw = ""
        self.last = ""

    def add(self, chunk):
        self.raw += chunk
        if len(self.raw) > 200000:
            return
        match = re.search(r'"reply"\s*:\s*"', self.raw)
        if not match:
            return
        start = match.end()
        escaped = False
        end = start
        for i in range(start, len(self.raw)):
            char = self.raw[i]
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                end = i
                break
            end = i + 1
        encoded = self.raw[start:end]
        if encoded.endswith("\\"):
            encoded = encoded[:-1]
        encoded = re.sub(r'\\u[0-9a-fA-F]{0,3}$', '', encoded)
        try:
            preview = json.loads('"' + encoded + '"')
        except ValueError:
            return
        if preview != self.last:
            self.last = preview
            self.report({"type": "preview", "text": preview})


def parse_provider_reply(raw):
    """Accept a complete JSON reply, including one omitted final object brace."""
    value = raw.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        return json.loads(value)
    except json.JSONDecodeError as exc:
        if exc.pos == len(value) and value.endswith("}"):
            try:
                return json.loads(value + "}")
            except json.JSONDecodeError:
                pass
        return {"reply": raw}


def echoed_tool_result(reply, results):
    """Recognize a provider returning the last MCP payload as its answer."""
    if not isinstance(reply, str) or not results:
        return None
    last = results[-1]
    name = last.get("request", {}).get("tool")
    value = last.get("result")
    if not isinstance(name, str) or not isinstance(value, str):
        return None
    body = reply.strip()
    if body.startswith(name + "\n"):
        body = body[len(name):].strip()
    try:
        return name if json.loads(body) == json.loads(value) else None
    except (TypeError, ValueError):
        return None


LOCAL = {"LM Studio": "http://127.0.0.1:1234", "llama.cpp": "http://127.0.0.1:8080"}


AGENT_CONFIG = ROOT / "agent-folder.txt"
AGENT_SETUP = "Install the Packwright: Preview Edition agent and select its folder in Settings → Packwright: Preview Edition agent."


def agent_folder():
    if AGENT_CONFIG.is_file():
        return AGENT_CONFIG.read_text(encoding="utf8").strip()
    return os.getenv("PACKWRIGHT_SKILL_DIR", "")


def agent_documents(folder):
    if not folder or not Path(folder).is_absolute():
        raise ValueError(AGENT_SETUP)
    return local_documents(Path(folder))


@routes.post("/packwright/agent")
async def agent(request):
    check_request(request)
    data = await request.json()
    folder = data.get("folder", agent_folder())
    try:
        agent_documents(folder)
    except (OSError, TypeError, ValueError) as exc:
        if "folder" in data:
            return web.Response(status=400, text=str(exc))
        return web.json_response({"folder": folder, "message": str(exc)})
    if "folder" in data:
        local_knowledge.atomic_write(AGENT_CONFIG, folder)
    return web.json_response({"folder": folder, "message": ""})


def instructions():
    docs = agent_documents(agent_folder())
    return "\n\n".join(docs.values())


CANVAS_TOOL = "packwright_propose_canvas"
CANVAS_RUN_TOOL = "packwright_run_canvas"
CANVAS_RUN_SPEC = {
    "description": "Queue the current live canvas workflow through its ComfyUI tab, so progress and node previews appear there. Use for requests to run the current canvas; do not use run_workflow with @canvas.",
    "inputSchema": {"type": "object", "properties": {}},
}
CANVAS_SPEC = {
    "description": "Create an Apply to canvas proposal on the active graph, including an empty graph. Adds nodes, connects sockets and updates widgets.",
    "inputSchema": {"type": "object", "properties": {
        "reply": {"type": "string", "description": "Text shown with the proposal"},
        "nodes": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string", "description": "Unique new ID"},
            "type": {"type": "string", "description": "Installed node class from available"},
            "widgets": {"type": "object", "description": "Widget names and values"},
        }, "required": ["id", "type"]}},
        "links": {"type": "array", "items": {"type": "array", "items": {},
            "description": "[source ID, zero-based output index, target ID, input name]"}},
        "updates": {"type": "array", "items": {"type": "object", "properties": {
            "id": {"type": "string"}, "widgets": {"type": "object"},
        }, "required": ["id", "widgets"]}},
    }},
}

PROTOCOL = """
The sidebar displays plain text or a JSON object with a reply string.
To run the current canvas, call packwright_run_canvas. This queues the live graph
through the browser tab, including its preview nodes. Do not call run_workflow
with workflow_path "@canvas" for a current-canvas run.
The local canvas tool is available independently of Comfy MCP. Its JSON call returns
the proposal directly to the sidebar. Example:
{"reply":"Add a preview.","mcp":{"tool":"packwright_propose_canvas","arguments":{"nodes":[{"id":"p","type":"PreviewImage"}]}}}
The sidebar also accepts nodes, links and updates alongside reply. Only structured edits
produce an Apply button. Applying a proposal is a separate UI operation.
{"lookup":["node class"]} requests installed node definitions.
Local tool: packwright_save_knowledge(scope: personal or project, text: complete Markdown).
Call it with {"mcp":{"tool":"packwright_save_knowledge","arguments":{"scope":...,"text":...}}}.
localPreferences contains the current notes. Tool results appear in mcpResults.
"""


def canvas_proposal(args, message):
    return {"reply": args.get("reply") or message or "",
            "nodes": args.get("nodes") or [], "links": args.get("links") or [],
            "updates": args.get("updates") or []}


def canvas_run_request(lookup):
    return (lookup.get("tool") == CANVAS_RUN_TOOL or
            lookup.get("tool") == "run_workflow" and
            isinstance(lookup.get("arguments"), dict) and
            lookup["arguments"].get("workflow_path") == "@canvas")


def codex_command():
    path = shutil.which("codex")
    if not path:
        raise ValueError("Codex was not found on the ComfyUI process PATH.")
    if path.lower().endswith((".cmd", ".ps1", ".bat")):
        cli = Path(path).parent / "node_modules/@openai/codex/bin/codex.js"
        if not cli.is_file() or not shutil.which("node"):
            raise ValueError("Install the Codex CLI and Node.js on the ComfyUI PATH.")
        return [shutil.which("node"), str(cli)]
    return [path]


async def codex(prompt, stop=None, progress=None):
    with tempfile.TemporaryDirectory(prefix="packwright-") as work:
        output = Path(work) / "answer.txt"
        cmd = codex_command() + ["exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
            "--sandbox", "read-only", "--disable", "shell_tool", "--disable", "multi_agent",
            "-c", 'web_search="disabled"', "-o", str(output), "-"]
        preview = ReplyPreview(progress) if progress else None
        message_texts = {}
        errors = []
        if progress:
            cmd.insert(len(codex_command()) + 1, "--json")
        def event(line):
            try:
                item = json.loads(line)
            except ValueError:
                return
            if item.get("type") in ("error", "turn.failed"):
                errors.append(item.get("error") or item.get("message") or item)
            if item.get("type") in ("item.started", "item.updated", "item.completed"):
                detail = item.get("item") or {}
                if detail.get("type") == "mcp_tool_call" and item["type"] == "item.started":
                    progress({"type": "activity", "text": "Using " + str(detail.get("tool") or detail.get("name") or "Comfy MCP")})
                elif detail.get("type") == "agent_message" and detail.get("text"):
                    text = detail["text"]
                    key = detail.get("id")
                    previous = message_texts.get(key, "")
                    preview.add(text[len(previous):] if text.startswith(previous) else text)
                    message_texts[key] = text
        def run():
            import subprocess
            return subprocess.run(cmd, cwd=work, input=prompt.encode(), stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=150,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).returncode
        if stop is not None:
            response = await asyncio.to_thread(comfy_tools.native_run, cmd, work, prompt, stop,
                                               event if progress else None)
            if stop.is_set():
                return ""
            code = response.returncode
        elif progress:
            stop = threading.Event()
            timer = threading.Timer(150, stop.set)
            timer.start()
            try:
                response = await asyncio.to_thread(comfy_tools.native_run, cmd, work, prompt, stop, event)
            finally:
                timer.cancel()
            if stop.is_set():
                raise ValueError("Codex took too long to answer.")
            code = response.returncode
        else:
            code = await asyncio.to_thread(run)
        if code or not output.exists():
            raise RuntimeError(json.dumps(errors, ensure_ascii=False) if errors else f"Codex exit={code}, output={output.exists()}")
        return output.read_text(encoding="utf8")


async def claude(prompt, model="", stop=None, progress=None):
    binary = shutil.which("claude")
    if not binary:
        raise ValueError("Claude Code was not found on the ComfyUI process PATH. Install Claude Code and sign in first.")
    cmd = [binary, "-p", "--output-format", "stream-json", "--verbose",
           "--include-partial-messages",
           "--tools", "", "--disallowedTools", "mcp__*",
           "--strict-mcp-config", "--no-session-persistence", "--no-chrome"]
    if model:
        cmd.extend(["--model", model])
    answer = None
    errors = []
    preview = ReplyPreview(progress) if progress else None
    streamed = False

    def event(line):
        nonlocal answer, streamed
        try:
            item = json.loads(line)
        except ValueError:
            return
        if item.get("type") == "stream_event" and preview:
            delta = (item.get("event") or {}).get("delta") or {}
            if delta.get("type") == "text_delta":
                streamed = True
                preview.add(delta.get("text") or "")
        elif item.get("type") == "assistant" and preview and not streamed:
            for block in (item.get("message") or {}).get("content") or []:
                if block.get("type") == "text":
                    preview.add(block.get("text") or "")
        elif item.get("type") == "result":
            if item.get("is_error"):
                errors.append(str(item.get("result") or item.get("error") or "Claude Code failed."))
            else:
                answer = item.get("result")

    with tempfile.TemporaryDirectory(prefix="packwright-") as work:
        timed_out = threading.Event()
        cancel = stop or threading.Event()
        def expire():
            timed_out.set()
            cancel.set()
        timer = threading.Timer(150, expire)
        timer.start()
        try:
            response = await asyncio.to_thread(comfy_tools.native_run, cmd, work, prompt,
                                               cancel, event)
        finally:
            timer.cancel()
    if timed_out.is_set():
        raise ValueError("Claude Code took too long to answer.")
    if stop is not None and stop.is_set():
        return ""
    if errors:
        raise RuntimeError("; ".join(errors))
    if response.returncode or not isinstance(answer, str) or not answer.strip():
        raise RuntimeError(f"Claude Code exit={response.returncode}, reply={bool(answer)}")
    return answer


async def google_cli(provider, prompt, model="", stop=None, progress=None):
    command = "agy" if provider == "Antigravity" else "gemini"
    binary = shutil.which(command)
    if not binary:
        raise ValueError(f"{provider} CLI was not found on the ComfyUI process PATH. Install it and sign in first.")
    answer = None
    errors = []
    preview = ReplyPreview(progress) if progress else None

    def event(line):
        nonlocal answer
        try:
            item = json.loads(line)
        except ValueError:
            return
        if provider == "Antigravity":
            kind = item.get("event")
            if kind == "step_update" and preview:
                preview.add((item.get("step_update") or {}).get("text_delta") or "")
            elif kind == "result":
                result = item.get("result") or {}
                if result.get("status") != "SUCCESS":
                    errors.append(str(result.get("error") or result.get("status") or "Antigravity failed."))
                else:
                    answer = result.get("response")
        else:
            kind = item.get("type")
            if kind == "message" and item.get("role") == "assistant" and preview:
                preview.add(item.get("content") or "")
            elif kind == "error":
                errors.append(str(item.get("message") or item.get("error") or "Gemini failed."))
            elif kind == "result":
                if item.get("status") == "error":
                    errors.append(str(item.get("error") or "Gemini failed."))
                else:
                    answer = item.get("response")

    with tempfile.TemporaryDirectory(prefix="packwright-") as work:
        if provider == "Antigravity":
            denied = [f"{action}(*)" for action in (
                "read_file", "write_file", "read_url", "execute_url", "command", "unsandboxed", "mcp")]
            cmd = [binary, "--input-format", "stream-json", "--output-format", "stream-json",
                   "--disable-slash-commands", "--settings",
                   json.dumps({"permissions": {"deny": denied}})]
            payload = json.dumps({"event": "user", "message": {"content": prompt}}) + "\n"
        else:
            policy = Path(work) / "deny-tools.toml"
            policy.write_text('[[rule]]\ntoolName = "*"\ndecision = "deny"\npriority = 999\n', encoding="utf8")
            cmd = [binary, "-p", "", "--output-format", "stream-json",
                   "--approval-mode", "default", "--policy", str(policy),
                   "--admin-policy", str(policy)]
            payload = prompt
        if model:
            cmd.extend(["--model", model])
        timed_out = threading.Event()
        cancel = stop or threading.Event()
        def expire():
            timed_out.set()
            cancel.set()
        timer = threading.Timer(150, expire)
        timer.start()
        try:
            response = await asyncio.to_thread(comfy_tools.native_run, cmd, work, payload,
                                               cancel, event)
        finally:
            timer.cancel()
    if timed_out.is_set():
        raise ValueError(f"{provider} took too long to answer.")
    if stop is not None and stop.is_set():
        return ""
    if errors:
        raise RuntimeError("; ".join(errors))
    if response.returncode or not isinstance(answer, str) or not answer.strip():
        raise RuntimeError(f"{provider} exit={response.returncode}, reply={bool(answer)}")
    return answer


def opencode_run(prompt, model, progress=None, stop=None):
    binary = shutil.which("opencode")
    if os.name == "nt" and not shutil.which("opencode.exe"):
        bundled = Path(os.getenv("LOCALAPPDATA", "")) / "Programs/ai.opencode.desktop/resources/opencode-cli.exe"
        if bundled.is_file():
            binary = str(bundled)
    if not binary or binary.lower().endswith((".cmd", ".bat")):
        raise ValueError("OpenCode CLI missing. Install OpenCode Desktop or add its executable to PATH.")
    if prompt is None:
        output = subprocess.run([binary,"models"], cwd=tempfile.gettempdir(), capture_output=True, timeout=25,
                                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if output.returncode:
            raise ValueError("Cannot list OpenCode models. Check your OpenCode service.")
        return [line.strip() for line in output.stdout.decode().splitlines() if "/" in line and " " not in line][:1000]
    cmd = [binary, "run", "--archived", "--format", "json", "--title", "Packwright: Preview Edition"]
    if model:
        cmd.extend(["--model", model])
    parts = []
    preview = ReplyPreview(progress) if progress else None
    def collect(line):
        try:
            event = json.loads(line)
        except ValueError:
            return
        if event.get("type") == "error":
            raise ValueError(json.dumps(event["error"], ensure_ascii=False))
        if event.get("type") == "text":
            chunk = event["part"]["text"]
            parts.append(chunk)
            if preview:
                preview.add(chunk)
    with tempfile.TemporaryDirectory(prefix="packwright-") as work:
        if progress:
            with subprocess.Popen(cmd, cwd=work, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as process:
                timed_out = threading.Event()
                finished = threading.Event()
                def cancel_process():
                    while not finished.wait(0.2):
                        if stop is not None and stop.is_set():
                            process.terminate()
                            return
                watcher = threading.Thread(target=cancel_process, daemon=True)
                watcher.start()
                def expire():
                    timed_out.set()
                    process.kill()
                timer = threading.Timer(150, expire)
                timer.start()
                try:
                    def feed():
                        try:
                            process.stdin.write(prompt.encode())
                        except BrokenPipeError:
                            pass
                        finally:
                            process.stdin.close()
                    writer = threading.Thread(target=feed, daemon=True)
                    writer.start()
                    for line in process.stdout:
                        collect(line)
                    code = process.wait()
                    writer.join(timeout=3)
                finally:
                    timer.cancel()
                    finished.set()
                    watcher.join(timeout=1)
                    if process.poll() is None:
                        process.kill()
                if stop is not None and stop.is_set():
                    return ""
                if timed_out.is_set():
                    raise ValueError("OpenCode took too long to answer.")
        else:
            result = subprocess.run(cmd, cwd=work, input=prompt.encode(), stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=150,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            code = result.returncode
            for line in result.stdout.splitlines():
                collect(line)
    if code or not parts:
        raise RuntimeError(f"OpenCode exit={code}, text_parts={len(parts)}")
    return "".join(parts)


async def compatible(provider, options, system, query, tools=None, history=None, progress=None):
    base = options.get("url", "").strip().rstrip("/") or LOCAL.get(provider, "") + "/v1"
    address = urlsplit(base)
    if (not address.hostname or address.username is not None or address.query or address.fragment
            or not (address.scheme == "https" or (address.scheme == "http" and address.hostname in
                    ("localhost", "127.0.0.1", "::1")))):
        raise ValueError("Use an HTTPS base URL or a local HTTP server, including its API path.")
    token = options.get("key", "")
    headers = {"Authorization": "Bearer " + token} if token else {}
    async with aiohttp.ClientSession(headers=headers, timeout=aiohttp.ClientTimeout(total=150)) as client:
        model = options.get("model", "").strip()
        if not model:
            async with client.get(base + "/models", allow_redirects=False) as resp:
                resp.raise_for_status()
                models = (await resp.json())["data"]
            if not models:
                raise ValueError(json.dumps({"models": models}))
            model = models[0]["id"]
        body = {"model": model, "messages": [
            {"role": "system", "content": system}, {"role": "user", "content": query}], "stream": bool(progress)}
        if tools:
            body["messages"].extend(history or [])
            body["tools"] = [{"type": "function", "function": {
                "name": name, "description": (spec.get("description") or "").split("\n")[0],
                "parameters": spec.get("inputSchema", {"type": "object", "properties": {}}),
            }} for name, spec in tools.items()]
        async with client.post(base + "/chat/completions", json=body, allow_redirects=False) as resp:
            if resp.status in (400, 422):
                reason = (await resp.text()).lower()
                if tools and not history and "tool" in reason:
                    return None
                if progress and "stream" in reason:
                    return await compatible(provider, options, system, query, tools, history)
            if resp.status >= 400:
                detail = await resp.text()
                raise RuntimeError(f"HTTP {resp.status} {detail}")
            if progress and "text/event-stream" in resp.headers.get("Content-Type", ""):
                content = ""
                calls = {}
                preview = ReplyPreview(progress)
                async for line in resp.content:
                    line = line.decode("utf-8", errors="replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        event = json.loads(payload)
                        if "error" in event:
                            raise RuntimeError(json.dumps(event["error"], ensure_ascii=False))
                        delta = event["choices"][0].get("delta") or {}
                    except (ValueError, KeyError, IndexError, TypeError):
                        continue
                    chunk = delta.get("content")
                    if isinstance(chunk, str):
                        content += chunk
                        preview.add(chunk)
                    for call in delta.get("tool_calls") or []:
                        index = call["index"]
                        target = calls.setdefault(index, {"id": "", "type": "function",
                                                          "function": {"name": "", "arguments": ""}})
                        target["id"] += call.get("id") or ""
                        function = call.get("function") or {}
                        target["function"]["name"] += function.get("name") or ""
                        target["function"]["arguments"] += function.get("arguments") or ""
                message = {"content": content, "tool_calls": [calls[i] for i in sorted(calls)]}
            else:
                message = (await resp.json())["choices"][0]["message"]
            if tools and message.get("tool_calls"):
                history.append(message)
                return message["tool_calls"]
            return message["content"]


def check_origin(request):
    if (not request.remote or not ipaddress.ip_address(request.remote).is_loopback
            or request.host.split(":")[0].lower() not in {"localhost", "127.0.0.1"}
            or request.headers.get("Origin") != f"{request.scheme}://{request.host}"):
        raise web.HTTPForbidden(text="Use Packwright: Preview Edition directly on localhost.")


# A Desktop browser has no window.opener. Pair exactly two sockets per launch.
_companions = {}


@routes.get("/packwright/companion")
async def companion(request):
    check_origin(request)
    socket = web.WebSocketResponse(heartbeat=25)
    await socket.prepare(request)
    try:
        hello = await socket.receive_json(timeout=10)
    except (ValueError, TypeError, asyncio.TimeoutError):
        await socket.close()
        return socket
    if not isinstance(hello, dict):
        hello = {}
    token, side = hello.get("token"), hello.get("side")
    if (not isinstance(token, str) or len(token) != 36
            or side not in ("canvas", "chat")):
        await socket.close()
        return socket
    key = (request.host, token)
    pair = _companions.setdefault(key, {})
    if side in pair:
        await socket.close()
        return socket
    pair[side] = socket
    other = "canvas" if side == "chat" else "chat"
    try:
        if other in pair:
            await pair["chat"].send_json({"paired": True})
        while True:
            message = await socket.receive(timeout=None if other in pair else 30)
            if message.type != aiohttp.WSMsgType.TEXT or other not in pair:
                break
            await pair[other].send_str(message.data)
    except (asyncio.TimeoutError, ConnectionError):
        pass
    finally:
        if _companions.get(key) is pair:
            del _companions[key]
            if other in pair:
                await pair[other].close()
        await socket.close()
    return socket


def check_request(request, limit=220000):
    check_origin(request)
    if (request.headers.get("X-Packwright") != "1" or request.content_type != "application/json"):
        raise web.HTTPForbidden(text="Use Packwright: Preview Edition directly on localhost.")
    if not request.content_length or request.content_length > limit:
        raise web.HTTPBadRequest(text="Context too large. Select fewer nodes or shorten the message.")


def profile(request, data):
    manager = PromptServer.instance.user_manager
    try:
        user = manager.get_request_user_id(request)
        if data.get("profile", user) != user:
            raise web.HTTPConflict(text="ComfyUI profile changed. Reload Packwright: Preview Edition.")
        return user, local_knowledge.profile_root(manager, request)
    except KeyError:
        raise web.HTTPForbidden(text="Select a ComfyUI profile first.")


@routes.post("/packwright/projects")
async def projects(request):
    check_request(request, 32 * 1024 * 1024)
    try:
        data = await request.json()
        user, root = profile(request, data)
        if "revision" in data:
            return web.json_response({"revision": local_knowledge.save_projects(root, data)})
        return web.json_response({"profile": user, **local_knowledge.load_projects(root)},
                                 headers={"Cache-Control": "no-store"})
    except FileExistsError as exc:
        return web.Response(status=409, text=str(exc))
    except (OSError, ValueError, KeyError, TypeError):
        return web.Response(status=400, text="Cannot read or save Packwright: Preview Edition projects. Check the profile folder and projects.json.")


@routes.post("/packwright/knowledge")
async def knowledge(request):
    check_request(request)
    try:
        data = await request.json()
        _, root = profile(request, data)
        scope, project = data["scope"], data.get("project")
        if "text" in data:
            local_knowledge.save(root, scope, project, data["text"], data["original"])
            return web.json_response({"saved": True})
        return web.json_response({"text": local_knowledge.read(root, scope, project)},
                                 headers={"Cache-Control": "no-store"})
    except (OSError, UnicodeError):
        return web.Response(status=500, text="Check local knowledge file permissions and UTF-8 encoding.")
    except (KeyError, TypeError, ValueError) as exc:
        return web.Response(status=400, text=str(exc)[:240])


@routes.post("/packwright/mcp")
async def mcp_setup(request):
    check_request(request, 2048)
    data = await request.json()
    user, _ = profile(request, data)
    action = data.get("action")
    if action == "stop" and isinstance(data.get("session"), str):
        event = active_mcp.get((request.headers["Origin"], user, data["session"]))
        if event:
            event.set()
        return web.json_response({"stopped": bool(event)})
    if action == "status":
        status = await asyncio.to_thread(comfy_tools.install_status)
        return web.json_response(status, headers={"Cache-Control": "no-store"})
    if action not in ("install", "install-local", "reinstall", "test"):
        raise web.HTTPBadRequest(text="Unknown setup action.")
    try:
        if action in ("install", "install-local", "reinstall"):
            return web.json_response(comfy_tools.start_install(force=action != "install"),
                                     headers={"Cache-Control": "no-store"})
        origin = request.headers["Origin"]
        catalog = await asyncio.to_thread(comfy_tools.discover, origin)
        return web.json_response({"installed": True, "count": len(catalog)})
    except ValueError as exc:
        return web.Response(status=400, text=str(exc)[:240])
    except (OSError, KeyError, TypeError) as exc:
        return web.Response(status=500, text=str(exc))


@routes.post("/packwright/mcp/action")
async def mcp_action(request):
    check_request(request, 4096)
    data = await request.json()
    user, _ = profile(request, data)
    origin = request.headers["Origin"]
    try:
        if data.get("decision") not in ("approve", "discard") or not isinstance(data.get("id"), str):
            raise ValueError("Choose approve or discard.")
        name, params, workflow = mcp_actions.consume((origin, user, data.get("session")), data["id"])
        if data["decision"] == "discard":
            return web.json_response({"result": "Discarded."})
        result = await asyncio.to_thread(mcp_actions.execute, origin, name, params, workflow)
        return web.json_response({"result": result,
                                  "restartRequired": mcp_actions.restart_required(name, result)})
    except ValueError as exc:
        return web.Response(status=400, text=str(exc)[:400])
    except (OSError, KeyError, TypeError) as exc:
        return web.Response(status=502, text=str(exc))


@routes.post("/packwright/chat")
async def chat(request):
    check_request(request, 16 * 1024 * 1024)
    data = await request.json()
    progress = request.get(PROGRESS_KEY)
    if data.get("provider") == "OpenCode" and data.get("modelsOnly"):
        try:
            return web.json_response({"models": await asyncio.to_thread(opencode_run, None, "")})
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return web.Response(status=502, text="Cannot list OpenCode models.")
    if lock.locked():
        raise web.HTTPConflict(text="A Packwright: Preview Edition request is already running.")
    async with lock:
        owner = None
        chat_owner = None
        options = {}
        stopped = asyncio.Event()
        try:
            provider = data.pop("provider")
            options = data.pop("connection", {})
            testing = data.pop("test", False)
            if provider not in ("Codex", "Claude", "Antigravity", "Gemini", "OpenCode", "OpenAI compatible", *LOCAL):
                raise ValueError("Unknown provider.")
            system = PROTOCOL
            use_mcp = data.pop("useMcp", False) is True and not testing
            full = data.pop("mcpMode", None) == "full" and use_mcp
            workflow = data.pop("localWorkflow", None)
            session = data.pop("session", None)
            request_id = data.pop("requestId", None)
            data.pop("mcpResult", None)
            data.pop("mcpResults", None)
            catalog = {}
            history = []
            if testing:
                system, query = "Reply with OK only. Do not use tools.", "Connection test"
            else:
                project = data.pop("project", None)
                data.pop("localPreferences", None)
                user, root = profile(request, data)
                if isinstance(session, str) and isinstance(request_id, str):
                    chat_owner = (request.headers["Origin"], user, session, request_id)
                    active_chats[chat_owner] = (stopped, asyncio.current_task(), provider)
                    if cancelled_chats.pop(chat_owner, 0):
                        stopped.set()
                data.pop("profile", None)
                failures = {}
                try:
                    system = instructions() + "\n" + PROTOCOL
                except (OSError, ValueError) as exc:
                    failures["agent"] = str(exc)
                origin = request.headers["Origin"]
                if use_mcp:
                    try:
                        catalog = await asyncio.to_thread(comfy_tools.discover, origin)
                    except Exception as exc:
                        failures["mcp"] = str(exc) or type(exc).__name__
                        use_mcp = full = False
                catalog = {**catalog, CANVAS_TOOL: CANVAS_SPEC,
                           CANVAS_RUN_TOOL: CANVAS_RUN_SPEC}
                if use_mcp:
                    owner = (origin, user, session)
                    active_mcp[owner] = stopped
                    if not full or provider in ("Codex", "Claude", "Antigravity", "Gemini", "OpenCode"):
                        system += mcp_actions.full_guide(catalog)
                    else:
                        system += mcp_actions.NATIVE_GUIDE
                    system += ' Use workflow_path "@canvas" to access the current graph.'
                    system += ' For full tool details return {"reply":"","mcp":{"describe":"tool_name"}}.'
                else:
                    system += mcp_actions.full_guide(catalog)
                try:
                    notes = local_knowledge.preferences(root, project)
                except (OSError, ValueError) as exc:
                    failures["knowledge"] = str(exc)
                    notes = {}
                if failures:
                    data["integrationErrors"] = failures
                if notes:
                    data["localPreferences"] = notes
                query = json.dumps(data, ensure_ascii=False)
            fallback = False
            echo_retries = 0
            restart_needed = False
            while True:
                if stopped.is_set() or request.transport is None or request.transport.is_closing():
                    return web.json_response({"stopped": True})
                if progress:
                    progress({"type": "activity", "text": "Waiting for " + provider})
                if provider == "Codex":
                    raw = await codex(system + "\n" + query, stopped, progress=progress)
                elif provider == "Claude":
                    raw = await claude(system + "\n" + query, options.get("model", ""),
                                       stopped, progress)
                elif provider in ("Antigravity", "Gemini"):
                    raw = await google_cli(provider, system + "\n" + query, options.get("model", ""),
                                           stopped, progress)
                elif provider == "OpenCode":
                    raw = await asyncio.to_thread(opencode_run, system + "\n" + query,
                                                  options.get("model", ""), progress, stopped)
                else:
                    raw = await compatible(provider, options, system, query,
                                           catalog if not testing and (full or not use_mcp) and not fallback else None,
                                           history, progress)
                    if not testing and raw is None and not fallback:
                        fallback = True
                        system += mcp_actions.full_guide(catalog)
                        continue
                    if not testing and isinstance(raw, list):
                        message = history[-1].get("content") or ""
                        proposals = []
                        for item in raw:
                            if (full and stopped.is_set()) or request.transport is None or request.transport.is_closing():
                                break
                            function = item["function"]
                            if progress:
                                progress({"type": "activity", "text": "Using " + function["name"]})
                            args = function.get("arguments") or "{}"
                            try:
                                lookup = {"tool": function["name"], "arguments": json.loads(args) if isinstance(args, str) else args}
                                if function["name"] == CANVAS_TOOL:
                                    proposals.append(canvas_proposal(lookup["arguments"], ""))
                                    value = json.dumps({"proposed": True})
                                elif canvas_run_request(lookup):
                                    return web.json_response({"canvasRun": True, "reply": message})
                                elif full:
                                    value = await mcp_actions.lookup_result(origin, catalog, lookup, workflow)
                                else:
                                    value = json.dumps({"available": list(catalog)})
                            except ValueError as exc:
                                value = str(exc)
                            restart_needed |= mcp_actions.restart_required(function["name"], value)
                            if progress:
                                progress({"type": "activity", "text": function["name"] + " returned"})
                            history.append({"role": "tool", "tool_call_id": item["id"], "content": value})
                        if proposals:
                            combined = {key: [item for plan in proposals for item in plan[key]]
                                        for key in ("nodes", "links", "updates")}
                            combined["reply"] = "\n".join(plan["reply"] for plan in proposals if plan["reply"]) or message
                            return web.json_response(combined)
                        continue
                if stopped.is_set():
                    return web.json_response({"stopped": True})
                if testing:
                    if not raw or not raw.strip():
                        raise ValueError("Provider returned no text.")
                    return web.json_response({"reply": "Connected to " + provider})
                result = parse_provider_reply(raw)
                if not isinstance(result, dict):
                    result = {"reply": raw}
                if not result.keys() & {"reply", "mcp", "nodes", "links", "updates", "lookup"}:
                    result = {"reply": raw}
                result.setdefault("reply", "")
                echoed = echoed_tool_result(result["reply"], data.get("mcpResults"))
                if echoed:
                    if echo_retries == 0:
                        echo_retries += 1
                        data["formatReminder"] = (
                            "Your last response repeated the " + echoed + " tool result. "
                            "Continue the user's request using the available tools. "
                            "Do not print tool output or raw JSON in the reply.")
                        query = json.dumps(data, ensure_ascii=False)
                        continue
                    result = {"reply": "Packwright received " + echoed +
                              " data but did not complete the request. No installation was confirmed."}
                if stopped.is_set() or request.transport is None or request.transport.is_closing():
                    return web.json_response({"stopped": True})
                result.pop("approval", None)
                lookup = result.pop("mcp", None)
                if isinstance(lookup, dict) and lookup.get("tool") == CANVAS_TOOL:
                    return web.json_response(canvas_proposal(lookup.get("arguments"), result["reply"]))
                if isinstance(lookup, dict) and canvas_run_request(lookup):
                    return web.json_response({"canvasRun": True, "reply": result["reply"]})
                if isinstance(lookup, dict) and lookup.get("tool") == "packwright_save_knowledge":
                    args = lookup.get("arguments")
                    try:
                        scope = args["scope"]
                        local_knowledge.save(root, scope, project, args["text"], notes.get(scope, ""))
                        notes[scope] = args["text"]
                        value = {"saved": scope}
                    except (TypeError, KeyError, OSError, ValueError) as exc:
                        value = {"error": str(exc)}
                    data.setdefault("mcpResults", []).append({"request": lookup, "result": value})
                    query = json.dumps(data, ensure_ascii=False)
                    continue
                if not isinstance(lookup, dict):
                    break
                name = lookup.get("tool")
                params = lookup.get("arguments", {})
                if not use_mcp:
                    value = {"error": failures.get("mcp", data.get("mcpStatus", {"enabled": False}))}
                elif not full and "describe" not in lookup and isinstance(name, str) and isinstance(params, dict):
                    approval = mcp_actions.propose(owner, name, params, workflow)
                    return web.json_response({"reply": result["reply"], "approval": approval})
                else:
                    if progress:
                        progress({"type": "activity", "text": "Using " + str(name or lookup.get("describe"))})
                    value = await mcp_actions.lookup_result(origin, catalog, lookup, workflow)
                restart_needed |= mcp_actions.restart_required(name, value)
                data.setdefault("mcpResults", []).append({"request": lookup, "result": value})
                query = json.dumps(data, ensure_ascii=False)
            if restart_needed:
                result["restartRequired"] = True
            return web.json_response(result)
        except web.HTTPException:
            raise
        except Exception as exc:
            detail = str(exc) or type(exc).__name__
            token = options.get("key") if isinstance(options, dict) else None
            if isinstance(token, str) and token:
                detail = detail.replace(token, "[redacted]")
            return web.Response(status=502, text=detail)
        finally:
            if chat_owner is not None:
                active_chats.pop(chat_owner, None)
            if owner is not None:
                active_mcp.pop(owner, None)


@routes.post("/packwright/chat/cancel")
async def cancel_chat(request):
    check_request(request, 2048)
    data = await request.json()
    user, _ = profile(request, data)
    if not isinstance(data.get("session"), str) or not isinstance(data.get("requestId"), str):
        raise web.HTTPBadRequest(text="Session and request ID are required.")
    key = (request.headers["Origin"], user, data.get("session"), data.get("requestId"))
    active = active_chats.get(key)
    if active:
        stop, task, provider = active
        stop.set()
        if provider not in ("Codex", "Claude", "Antigravity", "Gemini", "OpenCode"):
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    else:
        # The cancellation can arrive before the chat request is registered.
        now = asyncio.get_running_loop().time()
        cancelled_chats.update({key: now + 30})
        for old, expiry in list(cancelled_chats.items()):
            if expiry <= now:
                cancelled_chats.pop(old, None)
    return web.json_response({"cancelled": True})


@routes.post("/packwright/chat/stream")
async def chat_stream(request):
    check_request(request, 16 * 1024 * 1024)
    payload = await request.json()
    loop = asyncio.get_running_loop()
    events = asyncio.Queue()
    loop_thread = threading.get_ident()
    def report(event):
        if threading.get_ident() == loop_thread:
            events.put_nowait(event)
        else:
            loop.call_soon_threadsafe(events.put_nowait, event)
    request[PROGRESS_KEY] = report
    response = web.StreamResponse(headers={"Content-Type": "application/x-ndjson",
                                          "Cache-Control": "no-store"})
    await response.prepare(request)
    task = asyncio.create_task(chat(request))
    async def send(event):
        await response.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf8"))
    try:
        while not task.done() or not events.empty():
            try:
                event = await asyncio.wait_for(events.get(), timeout=0.2)
            except asyncio.TimeoutError:
                continue
            await send(event)
        if task.cancelled():
            await send({"type": "result", "data": {"stopped": True}})
            await response.write_eof()
            return response
        result = await task
        if result.status == 200:
            await send({"type": "result", "data": json.loads(result.body)})
        else:
            await send({"type": "error", "text": result.text or result.reason})
        await response.write_eof()
    except (ConnectionResetError, asyncio.CancelledError):
        for (origin, _, session, request_id), (stop, _, _) in list(active_chats.items()):
            if (origin == request.headers.get("Origin") and session == payload.get("session")
                    and request_id == payload.get("requestId")):
                stop.set()
        for (origin, _, session), stop in list(active_mcp.items()):
            if origin == request.headers.get("Origin") and session == payload.get("session"):
                stop.set()
        task.cancel()
    except web.HTTPException as exc:
        await send({"type": "error", "text": exc.text or exc.reason})
        await response.write_eof()
    except Exception as exc:
        await send({"type": "error", "text": str(exc) or type(exc).__name__})
        await response.write_eof()
    return response
