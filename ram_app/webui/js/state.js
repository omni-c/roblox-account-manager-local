// Pure helpers for the RAM web UI. No DOM, no fetch: `node --test` imports this
// file directly, so anything stateful or browser-specific belongs in ui.js.

export const STATUS_ORDER = { expired: 0, unknown: 1, valid: 2 };

export function initials(name) {
  const text = String(name ?? "").trim();
  if (!text) return "?";
  const parts = text.split(/[\s_.-]+/).filter(Boolean);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export function statusLabel(status) {
  switch (status) {
    case "valid": return "Valid";
    case "expired": return "Expired";
    case "inconclusive":
    case "unknown": return "Not checked";
    default: return "Not checked";
  }
}

/**
 * What this backend can actually do.
 *
 * The Rust core serves the same page but cannot launch a client or re-login yet,
 * and it says so in the snapshot. A missing block means "the full Python build",
 * so an older page and an older backend keep working unchanged.
 */
export function capabilities(state) {
  const caps = (state && state.caps) || {};
  return {
    launch: caps.launch !== false,
    relogin: caps.relogin !== false,
    endSession: caps.end_session !== false,
  };
}

export function counts(accounts, sessions = []) {
  const total = accounts.length;
  const valid = accounts.filter((a) => a.status === "valid").length;
  const expired = accounts.filter((a) => a.status === "expired").length;
  return { total, valid, expired, unknown: total - valid - expired, running: sessions.length };
}

/** Expired first (the rows that need you), then unchecked, then healthy. */
export function sortAccounts(accounts) {
  return [...accounts].sort((a, b) => {
    const rank = (STATUS_ORDER[a.status] ?? 1) - (STATUS_ORDER[b.status] ?? 1);
    if (rank !== 0) return rank;
    return String(a.label ?? "").localeCompare(String(b.label ?? ""));
  });
}

export function filterAccounts(accounts, query) {
  const needle = String(query ?? "").trim().toLowerCase();
  if (!needle) return accounts;
  return accounts.filter((account) =>
    [account.label, account.username, account.description, account.status]
      .filter(Boolean)
      .some((field) => String(field).toLowerCase().includes(needle)),
  );
}

export function relativeTime(iso, now = Date.now()) {
  if (!iso) return "never";
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "never";
  const seconds = Math.max(0, Math.round((now - then) / 1000));
  if (seconds < 45) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return `${days} d ago`;
}

export function formatMemory(kilobytes) {
  const value = Number(kilobytes) || 0;
  if (value <= 0) return "—";
  return value >= 1024 * 1024
    ? `${(value / (1024 * 1024)).toFixed(1)} GB`
    : `${Math.round(value / 1024)} MB`;
}

/** Sessions report uptime as a string ("1:02:03" on Windows, "01:02" on ps).
 *  A single number is read as minutes, which is what `ps` prints for 1h+. */
export function formatUptime(value) {
  const text = String(value ?? "").trim();
  if (!text) return "—";
  const parts = text.split(":").map((part) => Number(part));
  if (parts.some((part) => Number.isNaN(part))) return text;
  const [hours, minutes, seconds] = parts.length === 3
    ? parts
    : [0, parts[0] || 0, parts[1] || 0];
  if (hours > 0) return `${hours}h ${minutes}m`;
  if (minutes > 0) return `${minutes}m ${seconds}s`;
  return `${seconds}s`;
}

export function nextTheme(themes, current) {
  if (!Array.isArray(themes) || themes.length === 0) return current;
  const index = themes.indexOf(current);
  return themes[(index + 1) % themes.length];
}

/** Which way the page transition slides: forward = content moves left. */
export function slideDirection(from, to, order = ["accounts", "sessions", "activity"]) {
  const a = order.indexOf(from);
  const b = order.indexOf(to);
  if (a === -1 || b === -1 || a === b) return "none";
  return b > a ? "forward" : "back";
}

export function logLevelClass(level) {
  return ["error", "warning", "success", "info"].includes(level) ? level : "info";
}

/** Server timestamps are UTC ISO; the log column shows a short local clock. */
export function clockTime(iso) {
  const when = Date.parse(iso);
  if (Number.isNaN(when)) return "--:--";
  return new Date(when).toLocaleTimeString(undefined, {
    hour: "2-digit", minute: "2-digit", hour12: false,
  });
}
