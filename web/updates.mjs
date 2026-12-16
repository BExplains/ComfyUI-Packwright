const sensitive = /password|secret|api.?key|token|credential|authorization/i;

export function prepareUpdates(g, updates) {
  return updates.flatMap(({ id, widgets }) => {
    const node = g._nodes.find(n => String(n.id) === String(id));
    return Object.entries(widgets).map(([key, value]) => ({
      id: String(id), type: node?.type, key, before: node?.widgets?.find(w => w.name === key)?.value, value,
    }));
  });
}

export function writeSettings(g, changes, restore) {
  for (const change of changes) {
    const n = g._nodes.find((n) => String(n.id) === change.id);
    const w = n?.widgets?.find((w) => w.name === change.key);
    if (
      !w || sensitive.test(change.key) ||
      n.type !== change.type ||
      n.inputs?.some((i) => i.name === change.key && i.link != null)
    )
      throw Error(
        "The control on node " +
          change.id +
          " is unavailable.",
      );
    if (w.value === change.value) continue;
    const before = w.value;
    const set = (v) => {
      w.value = v;
      if (w.inputEl) w.inputEl.value = v;
      n.setDirtyCanvas?.(true, true);
    };
    restore.push(() => set(before));
    set(change.value);
    if (w.value !== change.value)
      throw Error("Node " + change.id + " rejected " + change.key);
  }
}
