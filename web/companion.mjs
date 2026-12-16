export function companion(token, side, receive, disconnect) {
  const url = new URL("/api/packwright/companion", location.href);
  url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(url);
  let paired = false;
  const pending = new Map();
  function send(data) {
    if (socket.readyState === WebSocket.OPEN)
      socket.send(JSON.stringify(data));
  }
  socket.onopen = () => send({ token, side });
  socket.onclose = () => {
    for (const port of pending.values()) port.close();
    pending.clear();
    disconnect();
  };
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    paired = true;
    if (message.paired && side === "chat") {
      send({ pwAction: "ready" });
    } else if (message.reply && side === "chat") {
      const port = pending.get(message.reply);
      port?.postMessage(message.value);
      port?.close();
      pending.delete(message.reply);
    } else {
      const reply = (value) => send({ reply: message.request, value });
      receive(message, send, reply);
    }
  };
  return {
    close: () => socket.close(),
    postMessage(data, origin, ports = []) {
      if (!paired) return;
      // MessagePorts cannot cross processes. Match the private notes reply by ID.
      if (ports.length) {
        const request = crypto.randomUUID();
        pending.set(request, ports[0]);
        setTimeout(() => {
          pending.get(request)?.close();
          pending.delete(request);
        }, 15000);
        send({ ...data, request });
      } else send(data);
    },
  };
}
