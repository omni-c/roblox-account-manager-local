// Thin client for the local bridge. The token comes from the window URL and is
// sent as a header, never in a query string the UI could leak into a referrer.

const TOKEN = new URLSearchParams(location.search).get("t") || "";

class BridgeError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "BridgeError";
    this.status = status;
  }
}

async function request(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "X-RAM-Token": TOKEN, "Content-Type": "application/json", ...(options.headers || {}) },
    cache: "no-store",
    credentials: "omit",
  });
  const text = await response.text();
  let payload = null;
  try { payload = text ? JSON.parse(text) : null; } catch { payload = null; }
  if (!response.ok) {
    throw new BridgeError((payload && payload.error) || `HTTP ${response.status}`, response.status);
  }
  return payload ?? {};
}

export function getState() {
  return request("api/state");
}

export function act(action, payload = {}) {
  return request("api/action", { method: "POST", body: JSON.stringify({ action, ...payload }) });
}

export { BridgeError, TOKEN };
