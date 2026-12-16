export async function readChatStream(response, onEvent) {
  if (!response.ok) throw Error((await response.text()).slice(0, 350));
  if (!response.body) throw Error("The provider stream is unavailable.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let pending = "";
  let result;
  const receive = (line) => {
    if (!line.trim()) return;
    const event = JSON.parse(line);
    if (event.type === "error") throw Error(event.text || "Packwright: Preview Edition request failed.");
    if (event.type === "result") result = event.data;
    else onEvent(event);
  };
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      pending += decoder.decode(value, { stream: true });
      let split;
      while ((split = pending.indexOf("\n")) >= 0) {
        receive(pending.slice(0, split));
        pending = pending.slice(split + 1);
      }
    }
    pending += decoder.decode();
    receive(pending);
  } catch (error) {
    await reader.cancel();
    throw error;
  } finally {
    reader.releaseLock();
  }
  if (!result) throw Error("Packwright: Preview Edition stream ended without a reply.");
  return result;
}
