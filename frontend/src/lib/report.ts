/** Sends errors in this browser to the server's log, so they sit next to everything else. */
const LIMIT = 10; // a broken page can throw on every frame
let sent = 0;

function report(message: string, stack = "") {
  if (sent++ >= LIMIT) return;
  const body = JSON.stringify({ message: message.slice(0, 500), stack: stack.slice(0, 4000), page: location.pathname.slice(0, 100) });
  // Nothing useful can be done if this fails too.
  fetch("/api/logs/browser", { method: "POST", headers: { "Content-Type": "application/json" }, body, keepalive: true }).catch(() => undefined);
}

export function reportErrors() {
  addEventListener("error", (e) => report(e.message || "Unknown error", e.error?.stack));
  addEventListener("unhandledrejection", (e) => report(`Unhandled: ${e.reason?.message ?? e.reason}`, e.reason?.stack));
}
