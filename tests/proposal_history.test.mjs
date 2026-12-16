import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import vm from "node:vm";

const source = await readFile(new URL("../web/packwright.js", import.meta.url), "utf8");
const ask = source.slice(source.indexOf("async function ask("), source.indexOf('window.addEventListener("message"'));

test("a later chat turn retains the earlier proposal through serialization", async () => {
  const messages = [];
  const replies = [
    { reply: "Add a preview.", nodes: [{ id: "p", type: "PreviewImage" }], links: [] },
    { reply: "The preview shows the generated image." },
  ];
  const env = {
    current: { messages, provider: "Codex", project: "general" },
    proposal: null, busy: false, draft: "", autoApply: false,
    activeRequest: null, pendingCancel: Promise.resolve(), AbortController,
    lastConnectionError: undefined, streamText: "", streamStatus: "",
    append: (role, text, details = {}) => {
      const message = { role, text, ...details };
      messages.push(message);
      return message;
    },
    broadcast() {}, app: { graph: {} }, stamp: () => "stamp", defs: new Map(),
    context: () => ({}), connection: () => ({}), mcp: { enabled: false },
    session: "test", profile: "test", cleanWidgets() {},
    prepareUpdates: () => [],
    crypto: { randomUUID: () => "proposal-1" },
    readChatStream: async response => response.json(),
    api: { fetchApi: async (_url, options) => {
      const sent = JSON.parse(options.body);
      assert.ok(sent.messages.every(message => Object.keys(message).every(key =>
        key === "role" || key === "text")));
      return { ok: true, json: async () => replies.shift() };
    } },
  };
  vm.createContext(env);
  await vm.runInContext(ask + '\nask("Add a preview")', env);
  await vm.runInContext('ask("What does it show?")', env);
  assert.equal(messages.length, 4);
  const restored = JSON.parse(JSON.stringify(messages));
  assert.equal(restored[1].id, "proposal-1");
  assert.equal(restored[1].proposal.plan.nodes[0].type, "PreviewImage");
  assert.equal(restored[3].text, "The preview shows the generated image.");
});
