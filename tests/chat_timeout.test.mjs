import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const source = await readFile(new URL("../web/packwright.js", import.meta.url), "utf8");
const ask = source.slice(source.indexOf("async function ask("), source.indexOf('window.addEventListener("message"'));

test("chat requests opt out of ComfyUI's short fetch timeout", async () => {
  const messages = [], previews = [];
  const env = {
    current: { messages, provider: "OpenCode", project: "general" },
    proposal: null, busy: false, draft: "", autoApply: false,
    activeRequest: null, pendingCancel: Promise.resolve(), AbortController,
    crypto: { randomUUID: () => "request-1" },
    lastConnectionError: undefined, streamText: "", streamStatus: "",
    append: (role, text) => messages.push({ role, text }),
    broadcast: () => previews.push(env.streamText), app: { graph: {} }, stamp: () => "stamp", defs: new Map(),
    context: () => ({}), connection: () => ({}), mcp: { enabled: false },
    session: "test", profile: "test", cleanWidgets() {},
    prepareUpdates: () => [],
    readChatStream: async (response, onEvent) => {
      onEvent({ type: "preview", text: "Rea" });
      onEvent({ type: "preview", text: "Ready." });
      return response.json();
    },
    api: { fetchApi: async (url, options) => {
      assert.equal(url, "/packwright/chat/stream");
      assert.equal(options.timeoutMs, null);
      return { ok: true, json: async () => ({ reply: "Ready." }) };
    } },
  };
  vm.createContext(env);
  await vm.runInContext(ask + '\nask("Explain this workflow")', env);
  assert.equal(messages.at(-1).text, "Ready.");
  assert.ok(previews.includes("Rea"));
  assert.equal(env.busy, false);
});
