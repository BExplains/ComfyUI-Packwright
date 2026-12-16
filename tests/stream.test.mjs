import test from "node:test";
import assert from "node:assert/strict";
import { readChatStream } from "../web/stream.mjs";

function response(chunks) {
  const encoder = new TextEncoder();
  return { ok: true, body: new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  }) };
}

test("stream reader handles split lines and keeps the final result", async () => {
  const events = [];
  const answer = await readChatStream(response([
    '{"type":"preview","text":"Hel',
    'lo"}\n{"type":"activity","text":"Using nodes"}\n',
    '{"type":"result","data":{"reply":"Hello"}}\n',
  ]), event => events.push(event));
  assert.deepEqual(answer, { reply: "Hello" });
  assert.deepEqual(events.map(event => event.type), ["preview", "activity"]);
});

test("stream reader reports provider errors", async () => {
  await assert.rejects(readChatStream(response([
    '{"type":"error","text":"Provider failed"}\n',
  ]), () => {}), /Provider failed/);
});
