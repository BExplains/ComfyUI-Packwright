"""Translate provider requests to bounded Comfy MCP calls and one-use approvals."""
import asyncio
import json
import secrets
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from . import comfy_tools

NATIVE_GUIDE = """
The connected Comfy MCP tools are available as functions.
"""


async def lookup_result(origin, catalog, lookup, workflow):
    try:
        value = await asyncio.to_thread(full_call, origin, catalog, lookup, workflow)
    except Exception as exc:
        value = json.dumps({"error": str(exc) or type(exc).__name__}, ensure_ascii=False)
    return value


FULL_GUIDE = """
Available tool calls use the following JSON format.
Return JSON {"reply":"","mcp":{"tool":"name","arguments":{...}}} for each call.
Use the exact server argument schema. To see a full tool description return
{"reply":"","mcp":{"describe":"name"}}. Use workflow_path "@canvas" for the current
workflow snapshot or a real path supplied by the user.
mcpResults contains the results of earlier calls.
Available tools and input schemas:
"""


def full_guide(catalog):
    specs = {name: {"summary": (spec.get("description") or "").split("\n")[0],
                    "arguments": spec.get("inputSchema", {})} for name, spec in catalog.items()}
    return FULL_GUIDE + json.dumps(specs, ensure_ascii=False, separators=(",", ":")) + "\n"


def full_call(origin, catalog, request, workflow):
    describe = request.get("describe")
    name = describe or request.get("tool")
    if describe:
        return json.dumps(catalog[name], ensure_ascii=False)
    params = request.get("arguments", {})
    return execute(origin, name, params, workflow)


def restart_required(name, value):
    if name != "install_node":
        return False
    try:
        result = json.loads(value)
    except (TypeError, ValueError):
        return False
    return isinstance(result, dict) and result.get("restart_required") is True


def execute(origin, name, params, workflow):
    if isinstance(params, dict) and params.get("workflow_path") == "@canvas":
        return canvas_call(origin, name, params, workflow, full=True)
    return comfy_tools.invoke(origin, name, params, full=True)


def canvas_call(origin, name, params, workflow, *, full=False):
    with TemporaryDirectory(prefix="packwright-") as directory:
        path = Path(directory) / "canvas.json"
        path.write_text(json.dumps(workflow, ensure_ascii=False), encoding="utf8")
        result = comfy_tools.invoke(origin, name, {**params, "workflow_path": str(path)}, full=full)
        return result.replace(json.dumps(str(path))[1:-1], "active workflow")


# Only the server holds executable arguments. The browser returns a single-use ID.
_pending = {}


def propose(owner, name, params, workflow):
    now = time.monotonic()
    for key, entry in list(_pending.items()):
        if entry[0] <= now or entry[1] == owner:
            del _pending[key]
    if params.get("workflow_path") != "@canvas":
        workflow = None
    token = secrets.token_urlsafe(24)
    _pending[token] = (now + 300, owner, name, params, workflow)
    asyncio.get_running_loop().call_later(300, _pending.pop, token, None)
    return {"id": token, "title": name, "arguments": params, "canvas": workflow is not None}


def consume(owner, token):
    item = _pending.get(token)
    if not item or item[1] != owner or item[0] <= time.monotonic():
        raise ValueError("This action expired or was already handled. Ask again.")
    del _pending[token]
    return item[2:]
