import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const source = await readFile(new URL("../web/packwright.js", import.meta.url), "utf8");
const ask = source.slice(source.indexOf("async function ask("), source.indexOf('window.addEventListener("message"'));

test("stopping a chat records cancellation and ignores its late reply", async () => {
  const messages = [];
  let receive, finish, calls = 0, streams = 0;
  const cancelled = [];
  const env = {
    activeRequest: null, pendingCancel: Promise.resolve(), AbortController,
    crypto: { randomUUID: () => `request-${++calls}` },
    current: { messages, provider: "Antigravity", project: "general" },
    proposal: null, busy: false, draft: "", autoApply: false,
    lastConnectionError: undefined, streamText: "", streamStatus: "", error: "",
    append: (role, text) => messages.push({ role, text }),
    broadcast() {}, app: { graph: {} }, defs: new Map(),
    context: () => ({}), connection: () => ({}), mcp: { enabled: false },
    session: "tab", profile: "default", prepareUpdates: () => [],
    profileRequest: async (route, body) => { cancelled.push({ route, body }); return { cancelled: true }; },
    readChatStream: (_response, onEvent) => {
      if (++streams > 1) return Promise.resolve({ reply: "Second reply" });
      receive = onEvent;
      return new Promise(resolve => { finish = resolve; });
    },
    api: { fetchApi: async () => ({ ok: true }) },
  };
  vm.createContext(env);
  const running = vm.runInContext(ask + '\nask("Build it")', env);
  while (!receive) await new Promise(resolve => setTimeout(resolve, 0));
  vm.runInContext("cancelActiveRequest()", env);
  await env.pendingCancel;
  assert.equal(env.busy, false);
  assert.deepEqual(messages.at(-1), { role: "assistant", text: "Cancelled" });
  assert.equal(cancelled[0].route, "chat/cancel");
  assert.equal(cancelled[0].body.requestId, "request-1");
  receive({ type: "preview", text: "Late reply" });
  finish({ reply: "Late reply" });
  await running;
  assert.equal(messages.length, 2);
  assert.equal(env.streamText, "");
  await vm.runInContext('ask("Again")', env);
  assert.deepEqual(messages.at(-1), { role: "assistant", text: "Second reply" });
  assert.equal(env.busy, false);
});
