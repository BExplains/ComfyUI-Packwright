import test from "node:test";
import assert from "node:assert/strict";
import { applyPlan, stamp } from "../web/graph.mjs";
import { prepareUpdates } from "../web/updates.mjs";

function fixture() {
  const inputs = ["width", "height", "length"].map((name, link) => ({
    name,
    link,
  }));
  const controllers = ["316", "316", "50"].map((value, i) => ({
    id: 16 + i,
    type: "ComfyMathExpression",
    pos: [0, i],
    size: [20, 20],
    widgets: [{ name: "expression", type: "customtext", value }],
  }));
  const graph = {
    _nodes: [
      {
        id: 8,
        type: "BExplainsRefPackToH3",
        inputs,
        pos: [0, 0],
        size: [20, 20],
      },
      ...controllers,
    ],
    links: controllers.map((n) => ({ origin_id: n.id, origin_slot: 1 })),
  };
  const app = { graph, canvas: { ds: { offset: [0, 0] }, setDirty() {} } };
  const values = () => controllers.map((n) => n.widgets[0].value);
  const plan = () => ({
    nodes: [],
    links: [],
    updates: prepareUpdates(graph, [{id:"16", widgets:{expression:"319"}}]),

  });
  return { graph, app, controllers, values, plan };
}
test("a failed later connection rolls the widget changes back", () => {
  const { app, graph, values, plan } = fixture();
  const edit = plan();
  edit.links = [["16", 0, "missing", "image"]];
  assert.throws(
    () => applyPlan(app, {}, edit, { graph, stamp: stamp(graph) }),
    /Missing node/,
  );
  assert.deepEqual(values(), ["316", "316", "50"]);
});
test("apply uses current widget values and undo restores those values", () => {
  const { app, graph, controllers, values, plan } = fixture();
  const edit = plan();
  controllers[0].widgets[0].value = "318";
  const undo = applyPlan(app, {}, edit, { graph, stamp: stamp(graph) });
  assert.deepEqual(values(), ["319", "316", "50"]);
  undo();
  assert.deepEqual(values(), ["318", "316", "50"]);
});
