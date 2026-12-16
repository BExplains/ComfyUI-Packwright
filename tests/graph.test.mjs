import test from "node:test";
import assert from "node:assert/strict";
import { applyPlan, context, runCanvas, stamp } from "../web/graph.mjs";

function setup() {
  const original = {
    id: 1,
    type: "Source",
    pos: [0, 0],
    size: [100, 100],
    widgets: [{ name: "api_key", value: "secret" }],
    outputs: [{ type: "IMAGE" }],
    connect(i, to, j) {
      if (to.inputs[j].link != null) delete graph.links[to.inputs[j].link];
      to.inputs[j].link = 42;
      graph.links[42] = { origin_id: this.id, origin_slot: i };
      return true;
    },
  };
  const graph = {
    _nodes: [original],
    links: {},
    add(n) {
      n.id ??= Math.max(...this._nodes.map(item => item.id)) + 1;
      n.graph = this;
      this._nodes.push(n);
    },
    remove(n) {
      this._nodes.splice(this._nodes.indexOf(n), 1);
    },
  };
  const canvas = {
    selected_nodes: { 1: original },
    ds: { offset: [0, 0] },
    setDirty() {},
    centerOnNode() {},
  };
  const lite = {
    registered_node_types: { Preview: {} },
    createNode(type) {
      return {
        type,
        inputs: [{ name: "image", type: "IMAGE" }],
        pos: [],
        size: [10, 10],
        disconnectInput(i) {
          delete graph.links[this.inputs[i].link];
          this.inputs[i].link = null;
        },
      };
    },
    isValidConnection: (a, b) => a === b,
  };
  const plan = {
    nodes: [{ id: "new", type: "Preview" }],
    links: [["1", 0, "new", "image"]],
  };
  const app = { graph, canvas };
  const expected = { graph, stamp: stamp(graph) };
  return {
    graph,
    app,
    original,
    plan,
    expected,
    apply: (retry = false) => applyPlan(app, lite, plan, expected, retry),
  };
}
test("selected context omits credential widgets", () => {
  const { app } = setup();
  const data = context(app, new Map(), "explain");
  assert.equal(data.graph[0].selected, true);
  assert.ok(!JSON.stringify(data).includes("secret"));
});
test("canvas run uses the active tab's queue and requires its connection", async () => {
  const { app } = setup();
  const calls = [];
  app.queuePrompt = async (number) => { calls.push(number); return true; };
  await assert.rejects(runCanvas(app, {}), /disconnected/);
  assert.equal(await runCanvas(app, { clientId: "canvas-client" }), true);
  assert.deepEqual(calls, [0]);
  app.canvas.graph = {};
  await assert.rejects(runCanvas(app, { clientId: "canvas-client" }), /main workflow/);
  assert.deepEqual(calls, [0]);
});
test("a failure after wiring rolls back the new node", () => {
  const { graph, plan, apply, original } = setup();
  plan.links.push(["1", 0, "missing", "image"]);
  assert.throws(apply, /Missing node/);
  assert.deepEqual(graph._nodes, [original]);
});
test("undo protects subsequent user edits", () => {
  const { apply, original } = setup();
  const undo = apply();
  original.pos[0] = 42;
  assert.throws(undo, /workflow changed/);
});
test("a proposal can apply after unrelated canvas changes", () => {
  const { apply, original, graph } = setup();
  original.title = "new name";
  const undo = apply();
  assert.equal(graph._nodes.length, 2);
  undo();
  assert.deepEqual(graph._nodes, [original]);
});
test("retry repairs and replaces connections after serialization", () => {
  const { apply, graph, expected } = setup();
  apply();
  expected.memberIds = JSON.parse(JSON.stringify(expected.memberIds));
  const preview = graph._nodes[1];
  preview.pos = [900, 400];
  preview.inputs[0].link = null;
  delete graph.links[42];
  const undoRepair = apply(true);
  assert.equal(graph._nodes.length, 2);
  assert.deepEqual(preview.pos, [900, 400]);
  assert.equal(preview.inputs[0].link, 42);
  assert.equal(apply(true), null);
  undoRepair();
  assert.equal(preview.inputs[0].link, null);
  const other = { id: 9, type: "Other", pos: [0, 0], size: [10, 10],
    outputs: [{ type: "IMAGE" }],
    connect(slot, to, input) {
      if (to.inputs[input].link != null) delete graph.links[to.inputs[input].link];
      to.inputs[input].link = 77;
      graph.links[77] = { origin_id: this.id, origin_slot: slot };
      return true;
    } };
  graph.add(other);
  other.connect(0, preview, 0);
  const undoReplace = apply(true);
  assert.equal(preview.inputs[0].link, 42);
  undoReplace();
  assert.equal(preview.inputs[0].link, 77);
});
