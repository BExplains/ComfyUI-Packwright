import { writeSettings } from "./updates.mjs";
const privateName = /password|secret|api.?key|token|credential|authorization/i;
const safe = (v) =>
  typeof v === "string"
    ? v.slice(0, 350)
    : ["number", "boolean"].includes(typeof v)
      ? v
      : undefined;
const check = (ok, msg) => {
  if (!ok) throw Error(msg);
};
const nodes = (g) => g._nodes;
export const stamp = (g) =>
  JSON.stringify(
    nodes(g).map((n) => [
      n.id,
      n.type,
      n.mode,
      n.title,
      n.pos[0],
      n.pos[1],
      n.inputs?.map((i) => [i.name, i.link]),
      n.outputs?.map((o) => o.links),
      n.widgets?.map((w) => [
        w.name,
        typeof w.value === "string" ? w.value : safe(w.value),
      ]),
    ]),
  );

export function context(app, defs, text, lookup = []) {
  const g = app.graph;
  check(
    !app.canvas.graph || app.canvas.graph === g,
    "Open the main workflow before asking about this graph.",
  );
  const selected = new Set(Object.values(app.canvas.selected_nodes || {}));
  const visible = [...nodes(g)]
    .sort((a, b) => Number(selected.has(b)) - Number(selected.has(a)))
    .slice(0, 80);
  const graph = visible.map((n) => ({
    id: String(n.id),
    type: n.type,
    selected: selected.has(n),
    inputs: n.inputs?.map((s) => {
      const l = g.links[s.link];
      return [s.name, s.type, l ? [String(l.origin_id), l.origin_slot] : null];
    }),
    outputs: n.outputs?.map((s) => s.type),
    widgets: Object.fromEntries(
      (n.widgets || [])
        .filter((w) => !privateName.test(w.name))
        .map((w) => [w.name, safe(w.value)]),
    ),
  }));
  const requested = new Set(lookup.map(type => type.toLowerCase()));
  const activeTypes = new Set(visible.map(n => n.type));
  const ranked = [...defs].sort(([a], [b]) =>
    Number(requested.has(b.toLowerCase())) - Number(requested.has(a.toLowerCase())) ||
    Number(activeTypes.has(b)) - Number(activeTypes.has(a)) ||
    a.localeCompare(b));
  const definitions = {};
  for (const [type, d] of ranked.slice(0, Math.max(32, requested.size))) {
    const inputs = {};
    for (const [name, [kind, opt]] of Object.entries({
      ...d.input?.required,
      ...d.input?.optional,
    }).slice(0, 45)) {
      if (privateName.test(name)) continue;
      const choices = Array.isArray(kind) ? kind : opt?.options;
      inputs[name] = Array.isArray(choices)
        ? choices.slice(0, 40)
        : [kind, safe(opt?.default)];
    }
    definitions[type] = { inputs, outputs: d.output };
  }
  return {
    graph,
    totalNodes: nodes(g).length,
    definitions,
    requestedDefinitions: lookup,
    available: [...defs.keys()].sort(),
  };
}

export async function runCanvas(app, api) {
  check(
    !app.canvas.graph || app.canvas.graph === app.graph,
    "Open the main workflow before running this graph.",
  );
  check(api.clientId, "The canvas is disconnected from ComfyUI. Reconnect it before running.");
  return await app.queuePrompt(0);
}

export function applyPlan(app, lite, plan, expected, retry = false) {
  const g = app.graph;
  check(
    !app.canvas.graph || app.canvas.graph === g,
    "Open the main workflow before applying this edit.",
  );
  const { nodes: add, links } = plan;
  const refs = new Map(nodes(g).map((n) => [String(n.id), n]));
  const retained = new Map();
  const created = [],
    attached = [];
  let x = Math.max(
    -app.canvas.ds.offset[0] + 50,
    ...nodes(g).map((n) => n.pos[0] + n.size[0] + 90),
  );
  const y = -app.canvas.ds.offset[1] + 90;
  const restore = [];
  const rollback = () => {
    for (const { to, slot } of attached.slice().reverse())
      to.disconnectInput(slot);
    for (const reset of restore.slice().reverse()) reset();
    for (const n of created.slice().reverse()) if (n.graph === g) g.remove(n);
    app.canvas.setDirty(true, true);
  };
  g.beforeChange?.();
  try {
    writeSettings(g, plan.updates || [], restore);
    for (const [i, item] of add.entries()) {
      check(
        typeof item.id === "string" && !refs.has(item.id),
        "Duplicate or invalid node ID.",
      );
      check(
        Object.hasOwn(lite.registered_node_types, item.type),
        "Node unavailable: " + item.type,
      );
      const memberId = expected.memberIds?.[item.id];
      const previous = retry && memberId != null &&
        nodes(g).find(n => String(n.id) === String(memberId));
      if (previous && nodes(g).includes(previous)) {
        refs.set(item.id, previous);
        retained.set(item.id, previous);
        continue;
      }
      const n = lite.createNode(item.type);
      retained.set(item.id, n);
      check(n, "Could not create " + item.type);
      created.push(n);
      n.pos = [x, y];
      g.add(n);
      x += n.size[0] + 80;
      refs.set(item.id, n);
      for (const [key, value] of Object.entries(item.widgets || {})) {
        const w = n.widgets?.find((w) => w.name === key);
        check(w && !privateName.test(key), "Unavailable widget: " + key);
        w.value = value;
      }
    }
    for (const [source, out, target, input] of links) {
      const from = refs.get(String(source)),
        to = refs.get(String(target));
      const slot = to?.inputs?.findIndex((s) => s.name === input);
      check(
        from &&
          to &&
          from !== to &&
          Number.isInteger(out) &&
          from.outputs?.[out] &&
          slot >= 0,
        "Missing node or socket for " + input,
      );
      const existing = to.inputs[slot].link != null && g.links?.[to.inputs[slot].link];
      if (existing && String(existing.origin_id) === String(from.id) &&
          existing.origin_slot === out)
        continue;
      if (existing) {
        const oldFrom = nodes(g).find(n => String(n.id) === String(existing.origin_id));
        if (oldFrom)
          restore.push(() => oldFrom.connect(existing.origin_slot, to, slot));
      }
      check(
        lite.isValidConnection(from.outputs[out].type, to.inputs[slot].type),
        "Incompatible input: " + input,
      );
      check(
        from.connect(out, to, slot) && to.inputs[slot].link != null,
        "Connection failed: " + input,
      );
      attached.push({ to, slot });
    }
  } catch (e) {
    rollback();
    throw e;
  } finally {
    g.afterChange?.();
  }
  expected.memberIds = Object.fromEntries([...retained].map(([id, n]) => [id, n.id]));
  if (!created.length && !attached.length && !restore.length) return null;
  if (created.length) app.canvas.centerOnNode(created[0]);
  app.canvas.setDirty(true, true);
  const after = stamp(g);
  return () => {
    check(
      g === app.graph && stamp(g) === after,
      "The workflow changed. Use ComfyUI history to protect later edits.",
    );
    g.beforeChange?.();
    try {
      rollback();
    } finally {
      g.afterChange?.();
    }
  };
}
