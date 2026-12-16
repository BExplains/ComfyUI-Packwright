import importlib.util
import asyncio
import json
from pathlib import Path
import subprocess
import tempfile
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from aiohttp import web, WSServerHandshakeError, WSMsgType
from aiohttp.test_utils import TestClient, TestServer


class CompanionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        routes = web.RouteTableDef()
        server = SimpleNamespace(PromptServer=SimpleNamespace(instance=SimpleNamespace(routes=routes)))
        path = Path(__file__).resolve().parents[1] / "__init__.py"
        spec = importlib.util.spec_from_file_location("pw_test", path)
        package = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"server": server, "pw_test": package}):
            spec.loader.exec_module(package)
        self.package = package
        app = web.Application()
        app.add_routes(routes)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.origin = str(self.client.make_url("/").origin())

    async def connect(self, token, side):
        ws = await self.client.ws_connect("/packwright/companion", origin=self.origin)
        await ws.send_json({"token": token, "side": side})
        return ws

    async def test_launch_isolation_and_disconnect(self):
        first, second = str(uuid4()), str(uuid4())
        canvas = await self.connect(first, "canvas")
        other_chat = await self.connect(second, "chat")
        chat = await self.connect(first, "chat")
        other_canvas = await self.connect(second, "canvas")
        for window in (chat, other_chat):
            self.assertEqual(await window.receive_json(timeout=2), {"paired": True})
        duplicate = await self.connect(first, "chat")
        self.assertEqual((await duplicate.receive(timeout=2)).type, WSMsgType.CLOSE)
        await chat.send_json({"pwAction": "ready"})
        self.assertEqual(await canvas.receive_json(timeout=2), {"pwAction": "ready"})
        await canvas.send_str("state")
        self.assertEqual(await chat.receive_str(timeout=2), "state")
        await canvas.close()
        self.assertEqual((await chat.receive(timeout=2)).type, WSMsgType.CLOSE)
        await other_canvas.send_str("still live")
        self.assertEqual(await other_chat.receive_str(timeout=2), "still live")
        await other_chat.close()
        self.assertEqual((await other_canvas.receive(timeout=2)).type, WSMsgType.CLOSE)

    async def test_chat_stream_emits_preview_and_final_reply(self):
        headers = {"Origin": self.origin, "X-Packwright": "1"}
        async def provider(prompt, native=None, progress=None):
            self.assertIsNotNone(progress)
            preview = self.package.ReplyPreview(progress)
            preview.add('{"reply":"Hel')
            await __import__("asyncio").sleep(0)
            preview.add('lo"}')
            return '{"reply":"Hello"}'
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package, "codex", side_effect=provider):
            response = await self.client.post("/packwright/chat/stream", headers=headers,
                                              json={"provider": "Codex", "messages": []})
            events = [json.loads(line) async for line in response.content]
        self.assertEqual(response.status, 200)
        self.assertEqual([event["type"] for event in events],
                         ["activity", "preview", "preview", "result"])
        self.assertEqual(events[-1]["data"], {"reply": "Hello"})

    async def test_chat_cancel_stops_provider_and_releases_lock(self):
        headers = {"Origin": self.origin, "X-Packwright": "1"}
        started = asyncio.Event()
        stopped = []
        async def provider(prompt, stop=None, progress=None):
            started.set()
            try:
                while not stop.is_set():
                    await asyncio.sleep(0.01)
                return ""
            finally:
                stopped.append(stop.is_set())
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package, "codex", side_effect=provider):
            response = await self.client.post("/packwright/chat/stream", headers=headers,
                json={"provider": "Codex", "session": "tab", "requestId": "first", "useMcp": False})
            await asyncio.wait_for(started.wait(), 2)
            wrong = await self.client.post("/packwright/chat/cancel", headers=headers,
                json={"session": "tab", "requestId": "other"})
            self.assertEqual(await wrong.json(), {"cancelled": True})
            self.assertTrue(self.package.lock.locked())
            cancel = await self.client.post("/packwright/chat/cancel", headers=headers,
                json={"session": "tab", "requestId": "first"})
            self.assertEqual(await cancel.json(), {"cancelled": True})
            events = [json.loads(line) async for line in response.content]
        self.assertTrue(stopped == [True])
        self.assertEqual(events[-1], {"type": "result", "data": {"stopped": True}})
        self.assertFalse(self.package.lock.locked())
        self.assertFalse(self.package.active_chats)

    async def test_cancel_before_chat_registration_skips_provider(self):
        headers = {"Origin": self.origin, "X-Packwright": "1"}
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package, "codex") as provider:
            cancelled = await self.client.post("/packwright/chat/cancel", headers=headers,
                json={"session": "tab", "requestId": "early"})
            self.assertEqual(await cancelled.json(), {"cancelled": True})
            response = await self.client.post("/packwright/chat", headers=headers,
                json={"provider": "Codex", "session": "tab", "requestId": "early"})
            self.assertEqual(await response.json(), {"stopped": True})
            provider.assert_not_called()
        self.assertFalse(self.package.active_chats)

    async def test_canvas_tool_on_empty_graph_without_mcp(self):
        plan = {"nodes": [{"id": "p", "type": "PreviewImage"}], "links": [], "updates": []}
        answer = {"reply": "Preview", "mcp": {"tool": "packwright_propose_canvas", "arguments": plan}}
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package, "codex", return_value=json.dumps(answer)) as provider, \
                patch.object(self.package.comfy_tools, "invoke") as remote:
            response = await self.client.post("/packwright/chat/stream",
                headers={"Origin": self.origin, "X-Packwright": "1"},
                json={"provider": "Codex", "graph": [], "useMcp": False})
            events = [json.loads(line) async for line in response.content]
        self.assertIn('"packwright_propose_canvas":', provider.call_args.args[0])
        self.assertEqual(events[-1]["data"], {"reply": "Preview", **plan})
        remote.assert_not_called()

    async def test_canvas_proposal_with_missing_final_brace_is_applied_as_proposal(self):
        plan = {"nodes": [{"id": "p", "type": "PreviewImage"}], "links": [], "updates": []}
        answer = {"reply": "Ready", "mcp": {"tool": "packwright_propose_canvas",
                                          "arguments": plan}}
        malformed = json.dumps(answer)[:-1]
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package, "codex", return_value=malformed):
            response = await self.client.post("/packwright/chat", headers={
                "Origin": self.origin, "X-Packwright": "1"}, json={
                    "provider": "Codex", "graph": [], "useMcp": False})
        self.assertEqual(await response.json(), {"reply": "Ready", **plan})

    async def test_incomplete_canvas_proposal_stays_text(self):
        malformed = '{"reply":"Ready","mcp":{"tool":"packwright_propose_canvas","arguments":{"nodes":['
        self.assertEqual(self.package.parse_provider_reply(malformed), {"reply": malformed})

    async def test_only_tool_calls_write_knowledge(self):
        headers = {"Origin": self.origin, "X-Packwright": "1"}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "profile" / "packwright"
            args = {"scope": "personal", "text": "A note"}
            answers = [json.dumps({"mcp": {"tool": "packwright_save_knowledge", "arguments": args}}),
                       json.dumps({"reply": "Done", "knowledge": {**args, "text": "Unrelated metadata"}})]
            with patch.object(self.package, "profile", return_value=("default", root)), \
                    patch.object(self.package, "instructions", return_value="test"), \
                    patch.object(self.package, "codex", side_effect=answers) as provider:
                response = await self.client.post("/packwright/chat", headers=headers,
                    json={"provider": "Codex", "project": "general"})
            self.assertEqual((await response.json())["reply"], "Done")
            self.assertIn('"saved": "personal"', provider.call_args.args[0])
            self.assertEqual(self.package.local_knowledge.read(root, "personal", None), "A note")

    async def test_compatible_provider_streams_reply_and_tool_calls(self):
        async def complete(request):
            body = await request.json()
            self.assertTrue(body["stream"])
            response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await response.prepare(request)
            deltas = ([{"content": '{"reply":"Hel'}, {"content": 'lo"}'}]
                      if "tools" not in body else
                      [{"tool_calls": [{"index": 0, "id": "call-1",
                                        "function": {"name": "nodes", "arguments": '{"action":'}}]},
                       {"tool_calls": [{"index": 0,
                                        "function": {"arguments": '"types"}'}}]}])
            for delta in deltas:
                await response.write(("data: " + json.dumps({"choices": [{"delta": delta}]}) + "\n\n").encode())
            await response.write(b"data: [DONE]\n\n")
            await response.write_eof()
            return response
        app = web.Application()
        app.router.add_post("/v1/chat/completions", complete)
        server = TestServer(app)
        await server.start_server()
        self.addAsyncCleanup(server.close)
        options = {"url": str(server.make_url("/v1")).rstrip("/"), "model": "test"}
        events = []
        reply = await self.package.compatible("OpenAI compatible", options, "system", "query",
                                               progress=events.append)
        self.assertEqual(reply, '{"reply":"Hello"}')
        self.assertEqual(events[-1], {"type": "preview", "text": "Hello"})
        history = []
        calls = await self.package.compatible("OpenAI compatible", options, "system", "query",
                                               tools={"nodes": {"inputSchema": {"type": "object"}}},
                                               history=history, progress=events.append)
        self.assertEqual(calls[0]["function"]["name"], "nodes")
        self.assertEqual(json.loads(calls[0]["function"]["arguments"]), {"action": "types"})
        self.assertEqual(history[0]["tool_calls"], calls)

    async def test_codex_json_events_stream_without_changing_final_reply(self):
        events = []
        def run(cmd, work, prompt, stop, progress):
            self.assertIn("--json", cmd)
            progress(json.dumps({"type": "item.started", "item": {
                "type": "mcp_tool_call", "tool": "search_templates"}}))
            for value in ('{"reply":"Hel', '{"reply":"Hello"}'):
                progress(json.dumps({"type": "item.updated", "item": {
                    "id": "answer", "type": "agent_message", "text": value}}))
            Path(cmd[cmd.index("-o") + 1]).write_text('{"reply":"Hello"}', encoding="utf8")
            return subprocess.CompletedProcess(cmd, 0, b"")
        with patch.object(self.package, "codex_command", return_value=["codex"]), \
                patch.object(self.package.comfy_tools, "native_run", side_effect=run):
            result = await self.package.codex("prompt", __import__("asyncio").Event(),
                                              progress=events.append)
        self.assertEqual(result, '{"reply":"Hello"}')
        self.assertEqual(events[-1], {"type": "preview", "text": "Hello"})
        self.assertEqual(events[0], {"type": "activity", "text": "Using search_templates"})

    async def test_claude_cli_uses_signed_in_session_and_returns_result(self):
        events = []
        def run(cmd, work, prompt, stop, progress):
            self.assertEqual(cmd[:4], ["claude", "-p", "--output-format", "stream-json"])
            self.assertIn("--include-partial-messages", cmd)
            self.assertEqual(cmd[cmd.index("--tools") + 1], "")
            self.assertIn("--strict-mcp-config", cmd)
            self.assertIn("--no-session-persistence", cmd)
            self.assertEqual(cmd[cmd.index("--model") + 1], "sonnet")
            self.assertEqual(prompt, "request")
            for chunk in ('{"reply":"Hel', 'lo"}'):
                progress(json.dumps({"type": "stream_event", "event": {
                    "delta": {"type": "text_delta", "text": chunk}}}))
            progress(json.dumps({"type": "assistant", "message": {"content": [
                {"type": "text", "text": '{"reply":"Hello"}'}]}}))
            progress(json.dumps({"type": "result", "is_error": False,
                                 "result": '{"reply":"Hello"}'}))
            return subprocess.CompletedProcess(cmd, 0, b"")
        with patch.object(self.package.shutil, "which", return_value="claude"), \
                patch.object(self.package.comfy_tools, "native_run", side_effect=run):
            result = await self.package.claude("request", "sonnet", progress=events.append)
        self.assertEqual(result, '{"reply":"Hello"}')
        self.assertEqual(events[-1], {"type": "preview", "text": "Hello"})

    async def test_claude_is_dispatched_by_chat(self):
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package, "claude", return_value='{"reply":"Hello"}') as provider:
            response = await self.client.post("/packwright/chat", headers={
                "Origin": self.origin, "X-Packwright": "1"}, json={
                    "provider": "Claude", "connection": {"model": "sonnet"}, "useMcp": False})
        self.assertEqual((await response.json())["reply"], "Hello")
        self.assertEqual(provider.call_args.args[1], "sonnet")
        self.assertIn('"packwright_propose_canvas":', provider.call_args.args[0])

    async def test_google_clis_use_headless_streams_and_deny_tools(self):
        def run(cmd, work, prompt, stop, progress):
            self.assertEqual(cmd[cmd.index("--model") + 1], "test-model")
            self.assertEqual(cmd[cmd.index("--output-format") + 1], "stream-json")
            if cmd[0] == "agy":
                settings = json.loads(cmd[cmd.index("--settings") + 1])
                self.assertIn("mcp(*)", settings["permissions"]["deny"])
                self.assertIn("command(*)", settings["permissions"]["deny"])
                self.assertEqual(json.loads(prompt)["message"]["content"], "request")
                progress(json.dumps({"event": "step_update", "step_update": {
                    "text_delta": '{"reply":"Hello"}'}}))
                progress(json.dumps({"event": "result", "result": {
                    "status": "SUCCESS", "response": '{"reply":"Hello"}'}}))
            else:
                policy = Path(cmd[cmd.index("--admin-policy") + 1])
                self.assertIn('toolName = "*"', policy.read_text(encoding="utf8"))
                self.assertEqual(prompt, "request")
                progress(json.dumps({"type": "message", "role": "assistant",
                                     "content": '{"reply":"Hello"}'}))
                progress(json.dumps({"type": "result", "status": "success",
                                     "response": '{"reply":"Hello"}'}))
            return subprocess.CompletedProcess(cmd, 0, b"")
        with patch.object(self.package.shutil, "which", side_effect=lambda name: name), \
                patch.object(self.package.comfy_tools, "native_run", side_effect=run):
            for provider in ("Antigravity", "Gemini"):
                events = []
                answer = await self.package.google_cli(provider, "request", "test-model",
                                                       progress=events.append)
                self.assertEqual(answer, '{"reply":"Hello"}')
                self.assertEqual(events[-1], {"type": "preview", "text": "Hello"})

    async def test_google_providers_dispatch_through_chat(self):
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package, "google_cli", return_value='{"reply":"Hello"}') as provider:
            for name in ("Antigravity", "Gemini"):
                response = await self.client.post("/packwright/chat", headers={
                    "Origin": self.origin, "X-Packwright": "1"}, json={
                        "provider": name, "connection": {"model": "test-model"}, "useMcp": False})
                self.assertEqual((await response.json())["reply"], "Hello")
                self.assertEqual(provider.call_args.args[:1], (name,))
                self.assertEqual(provider.call_args.args[2], "test-model")

    async def test_wrong_origin_rejected(self):
        with self.assertRaises(WSServerHandshakeError) as error:
            await self.client.ws_connect("/packwright/companion", origin="https://example.org")
        self.assertEqual(error.exception.status, 403)

    async def test_setup_requires_explicit_local_install(self):
        headers = {"Origin": self.origin, "X-Packwright": "1"}
        tools = self.package.comfy_tools
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(tools, "start_install", return_value={"state": "running", "installed": False}) as install, \
                patch.object(tools, "install_status", return_value={"state": "idle", "installed": False}), \
                patch.object(tools, "discover", return_value={}) as call:
            async def setup(action, auth=headers):
                return await self.client.post("/packwright/mcp", headers=auth, json={"action": action})

            self.assertEqual((await setup("install", {})).status, 403)
            self.assertEqual((await setup("other")).status, 400)
            self.assertEqual(await (await setup("status")).json(), {"state": "idle", "installed": False})
            call.assert_not_called()
            self.assertEqual((await setup("test")).status, 200)
            install.assert_not_called()
            self.assertEqual((await setup("install")).status, 200)
            install.assert_called_once_with(force=False)
            self.assertEqual((await setup("install-local")).status, 200)
            install.assert_called_with(force=True)
            self.assertEqual((await setup("reinstall")).status, 200)
            install.assert_called_with(force=True)
            call.assert_called_with(self.origin)

    async def test_action_is_bound_to_original_profile_tab_and_parameters(self):
        headers = {"Origin": self.origin, "X-Packwright": "1"}
        actions = self.package.mcp_actions
        owner = (self.origin, "default", "tab")
        params = {"action": "cancel", "prompt_id": "job1"}
        ticket = actions.propose(owner, "job", params, None)
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(actions, "execute", return_value="accepted") as execute:
            async def post(session, decision):
                return await self.client.post("/packwright/mcp/action", headers=headers, json={
                    "session": session, "decision": decision, "id": ticket["id"],
                    "params": {"prompt_id": "job2"}})

            self.assertEqual((await post("other", "approve")).status, 400)
            execute.assert_not_called()
            self.assertEqual((await post("tab", "approve")).status, 200)
            self.assertEqual((await post("tab", "approve")).status, 400)
            execute.assert_called_once_with(self.origin, "job", params, None)
            ticket = actions.propose(owner, "job", params, None)
            self.assertEqual((await post("tab", "discard")).status, 200)
            self.assertEqual((await post("tab", "approve")).status, 400)
            ticket = actions.propose(owner, "job", params, None)
            with patch.object(actions, "time", SimpleNamespace(monotonic=lambda: 10**15)):
                self.assertEqual((await post("tab", "approve")).status, 400)
            self.assertEqual(execute.call_count, 1)

    def test_workflow_checks_use_a_temporary_local_copy(self):
        actions = self.package.mcp_actions
        def inspect(origin, name, params, **options):
            self.assertEqual(name, "validate_workflow")
            path = Path(params["workflow_path"])
            self.assertIn("PreviewImage", path.read_text())
            paths.append(path)
            return "checked"
        paths = []
        with patch.object(self.package.comfy_tools, "invoke", side_effect=inspect):
            actions.execute(self.origin, "validate_workflow", {"workflow_path": "@canvas"},
                            {"nodes": [{"type": "PreviewImage"}]})
        self.assertFalse(paths[0].exists())

    async def test_review_passes_discovered_tool_arguments_to_approval(self):
        headers = {"Origin": self.origin, "X-Packwright": "1"}
        params = {"future_option": 42}
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package.comfy_tools, "binaries", return_value=("server", "cli")), \
                patch.object(self.package.comfy_tools, "discover", return_value={"future_tool": {}}), \
                patch.object(self.package, "codex", return_value=json.dumps(
                    {"mcp": {"tool": "future_tool", "arguments": params}})), \
                patch.object(self.package.comfy_tools, "invoke") as invoke:
            response = await self.client.post("/packwright/chat", headers=headers, json={
                "provider": "Codex", "session": "test", "useMcp": True, "mcpMode": "review"})
            self.assertEqual((await response.json())["approval"]["arguments"], params)
            invoke.assert_not_called()

    async def test_full_catalog_supports_new_tools_and_more_than_three_calls(self):
        headers = {"Origin": self.origin, "X-Packwright": "1"}
        body = {"provider": "OpenCode", "session": "test", "useMcp": True, "mcpMode": "full"}
        catalog = {"new_tool": {"inputSchema": {"type": "object"}}}
        answers = [json.dumps({"reply": "", "mcp": {"tool": "new_tool", "arguments": {"number": i}}})
                   for i in range(5)] + ['{"reply":"finished"}']
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package.comfy_tools, "binaries", return_value=("server", "cli")), \
                patch.object(self.package.comfy_tools, "discover", return_value=catalog), \
                patch.object(self.package, "opencode_run", side_effect=answers) as provider, \
                patch.object(self.package.comfy_tools, "invoke", return_value="result") as invoke:
            response = await self.client.post("/packwright/chat", headers=headers, json=body)
            self.assertEqual(await response.json(), {"reply": "finished"})
            self.assertIn("new_tool", provider.call_args_list[0].args[0])
            self.assertEqual(invoke.call_count, 5)
            invoke.assert_called_with(self.origin, "new_tool", {"number": 4}, full=True)
            self.assertFalse(self.package.active_mcp)

    async def test_echoed_server_info_is_retried_and_install_requests_restart(self):
        headers = {"Origin": self.origin, "X-Packwright": "1"}
        catalog = {name: {"inputSchema": {"type": "object"}}
                   for name in ("server_info", "install_node")}
        server = {"workspace": {"path": "C:/ComfyUI", "manager_detected": "venv-package"}}
        installed = {"installed": ["bexplains-refpacks"], "restart_required": True}
        answers = [json.dumps({"mcp": {"tool": "server_info", "arguments": {}}}),
                   "server_info\n" + json.dumps(server, indent=2),
                   json.dumps({"mcp": {"tool": "install_node", "arguments": {
                       "names": ["bexplains-refpacks"], "confirm_install": True}}}),
                   json.dumps({"reply": "Installed the requested pack."})]
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package.comfy_tools, "discover", return_value=catalog), \
                patch.object(self.package, "codex", side_effect=answers) as provider, \
                patch.object(self.package.comfy_tools, "invoke", side_effect=[
                    json.dumps(server), json.dumps(installed)]) as invoke:
            response = await self.client.post("/packwright/chat", headers=headers, json={
                "provider": "Codex", "session": "test", "useMcp": True, "mcpMode": "full"})
            self.assertEqual(await response.json(), {
                "reply": "Installed the requested pack.", "restartRequired": True})
            self.assertEqual(provider.call_count, 4)
            self.assertIn("Do not print tool output", provider.call_args_list[2].args[0])
            self.assertEqual(invoke.call_count, 2)

    async def test_codex_routes_canvas_run_to_browser(self):
        headers = {"Origin": self.origin, "X-Packwright": "1"}
        body = {"provider": "Codex", "session": "test", "useMcp": True, "mcpMode": "full",
                "localWorkflow": {"nodes": [{"id": 1}]}, "messages": [{"role": "user", "text": "Run it"}]}
        catalog = {"run_workflow": {"inputSchema": {"type": "object"}}}
        answers = [json.dumps({"reply": "Starting", "mcp": {"tool": "run_workflow",
                   "arguments": {"workflow_path": "@canvas", "wait": False}}})]
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package.comfy_tools, "binaries", return_value=("server", "cli")), \
                patch.object(self.package.comfy_tools, "discover", return_value=catalog), \
                patch.object(self.package, "codex", side_effect=answers) as provider, \
                patch.object(self.package.comfy_tools, "invoke") as invoke:
            response = await self.client.post("/packwright/chat", headers=headers, json=body)
            self.assertEqual(await response.json(), {"canvasRun": True, "reply": "Starting"})
            invoke.assert_not_called()
            self.assertIn("packwright_run_canvas", provider.call_args.args[0])

    async def test_canvas_run_available_without_mcp(self):
        answer = {"mcp": {"tool": "packwright_run_canvas", "arguments": {}}}
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package, "codex", return_value=json.dumps(answer)), \
                patch.object(self.package.comfy_tools, "invoke") as invoke:
            response = await self.client.post("/packwright/chat", headers={
                "Origin": self.origin, "X-Packwright": "1"}, json={"provider": "Codex", "useMcp": False})
            self.assertEqual(await response.json(), {"canvasRun": True, "reply": ""})
            invoke.assert_not_called()

    async def test_review_mode_routes_canvas_run_without_mcp_approval(self):
        answer = {"mcp": {"tool": "run_workflow", "arguments": {"workflow_path": "@canvas"}}}
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package.comfy_tools, "discover", return_value={"run_workflow": {}}), \
                patch.object(self.package, "codex", return_value=json.dumps(answer)), \
                patch.object(self.package.comfy_tools, "invoke") as invoke:
            response = await self.client.post("/packwright/chat", headers={
                "Origin": self.origin, "X-Packwright": "1"}, json={
                "provider": "Codex", "useMcp": True, "mcpMode": "review", "session": "test"})
            self.assertEqual(await response.json(), {"canvasRun": True, "reply": ""})
            invoke.assert_not_called()

    async def test_native_tool_call_routes_canvas_run_to_browser(self):
        call = [{"id": "call-1", "function": {"name": "packwright_run_canvas",
                 "arguments": "{}"}}]
        async def provider(*args, **kwargs):
            args[5].append({"role": "assistant", "content": ""})
            return call
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package.comfy_tools, "discover", return_value={}), \
                patch.object(self.package, "compatible", side_effect=provider), \
                patch.object(self.package.comfy_tools, "invoke") as invoke:
            response = await self.client.post("/packwright/chat", headers={
                "Origin": self.origin, "X-Packwright": "1"}, json={
                "provider": "OpenAI compatible", "useMcp": True, "mcpMode": "full", "session": "test"})
            self.assertEqual(response.status, 200, await response.text())
            self.assertEqual(await response.json(), {"canvasRun": True, "reply": ""})
            invoke.assert_not_called()

    async def test_separate_workflow_file_still_uses_mcp(self):
        answer = {"mcp": {"tool": "run_workflow", "arguments": {"workflow_path": "other.json"}}}
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", return_value="test"), \
                patch.object(self.package.local_knowledge, "preferences", return_value={}), \
                patch.object(self.package.comfy_tools, "discover", return_value={"run_workflow": {}}), \
                patch.object(self.package, "codex", side_effect=[json.dumps(answer), '{"reply":"Submitted"}']), \
                patch.object(self.package.comfy_tools, "invoke", return_value="job-123") as invoke:
            response = await self.client.post("/packwright/chat", headers={
                "Origin": self.origin, "X-Packwright": "1"}, json={
                "provider": "Codex", "useMcp": True, "mcpMode": "full", "session": "test"})
            self.assertEqual(await response.json(), {"reply": "Submitted"})
            invoke.assert_called_once_with(self.origin, "run_workflow",
                                           {"workflow_path": "other.json"}, full=True)

    def test_full_mode_uses_discovered_schema_and_passes_calls_through(self):
        actions = self.package.mcp_actions
        catalog = {"custom": {"description": "Custom tool", "inputSchema": {"required": ["option"]}}}
        value = actions.full_call(self.origin, catalog, {"describe": "custom"}, None)
        self.assertEqual(json.loads(value), catalog["custom"])
        with patch.object(self.package.comfy_tools, "invoke", return_value="result") as invoke:
            actions.full_call(self.origin, catalog, {"tool": "new_tool"}, None)
            invoke.assert_called_once_with(self.origin, "new_tool", {}, full=True)

    async def test_chat_reaches_provider_with_integration_errors(self):
        with patch.object(self.package, "profile", return_value=("default", None)), \
                patch.object(self.package, "instructions", side_effect=ValueError("missing agent")), \
                patch.object(self.package.local_knowledge, "preferences", side_effect=OSError("notes unavailable")), \
                patch.object(self.package.comfy_tools, "discover", side_effect=OSError("MCP disconnected")), \
                patch.object(self.package, "codex", return_value="provider reply") as provider:
            response = await self.client.post("/packwright/chat/stream",
                headers={"Origin": self.origin, "X-Packwright": "1"},
                json={"provider": "Codex", "useMcp": True, "mcpMode": "full",
                      "messages": [{"role": "user", "text": "hello"}]})
            events = [json.loads(line) async for line in response.content]
        self.assertEqual(events[-1]["data"]["reply"], "provider reply")
        payload = json.loads(provider.call_args.args[0].splitlines()[-1])
        self.assertEqual(payload["integrationErrors"], {"agent": "missing agent",
            "knowledge": "notes unavailable", "mcp": "MCP disconnected"})
        self.assertEqual(payload["messages"][0]["text"], "hello")
