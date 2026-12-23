// DOM layer: everything that touches the document lives here. Text always goes
// in through textContent (never innerHTML), so an account label can contain
// anything without becoming markup.
import {
  capabilities, clockTime, counts, filterAccounts, formatMemory, formatUptime, initials,
  logLevelClass, relativeTime, slideDirection, sortAccounts, statusLabel,
} from "./state.js";

const PAGE_TITLES = {
  accounts: ["Accounts", "Your sessions, one window"],
  sessions: ["Running sessions", "What Roblox clients are open right now"],
  activity: ["Activity", "Redacted local events"],
};

export function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "html") node.innerHTML = value; // only for inline, static SVG
    else if (key.startsWith("on") && typeof value === "function") {
      node.addEventListener(key.slice(2), value);
    } else if (key === "dataset") Object.assign(node.dataset, value);
    else if (value === true) node.setAttribute(key, "");
    else node.setAttribute(key, String(value));
  }
  for (const child of [].concat(children)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

const $ = (id) => document.getElementById(id);

/* ------------------------------------------------------------------ pages */

// Starts empty so the first showPage() call also fills in the title and the rail,
// even though the markup already says "accounts".
let currentPage = "";

// The page re-renders only when the snapshot actually changed, but a poll can
// still arrive with the same rows. Rebuilding them would restart the entry
// animation under the user's cursor, so each list remembers what it drew.
const lastKey = { accounts: "", sessions: "", log: "" };

export function showPage(next, { animate = true } = {}) {
  if (next === currentPage) return;
  const direction = slideDirection(currentPage, next);
  const leaving = $(`page-${currentPage}`);
  const entering = $(`page-${next}`);
  if (!entering) return;

  if (leaving) {
    leaving.classList.add("is-leaving");
    leaving.classList.remove("is-active");
    if (animate) {
      leaving.style.setProperty("--slide", direction === "back" ? "22px" : "-22px");
      setTimeout(() => leaving.classList.remove("is-leaving"), 460);
    } else {
      leaving.classList.remove("is-leaving");
    }
  }
  entering.style.setProperty("--slide", direction === "back" ? "-26px" : "26px");
  // Force a frame so the entering page starts from its offset before it moves.
  void entering.offsetWidth;
  entering.classList.remove("is-leaving");
  entering.classList.add("is-active");

  currentPage = next;
  document.documentElement.dataset.page = next;
  const [title, sub] = PAGE_TITLES[next] || PAGE_TITLES.accounts;
  $("page-title").textContent = title;
  $("page-sub").textContent = sub;
  for (const btn of document.querySelectorAll(".rail-btn[data-goto]")) {
    btn.classList.toggle("is-active", btn.dataset.goto === next);
  }
}

/* ------------------------------------------------------------------ stats */

export function renderStats(state) {
  const totals = counts(state.accounts || [], state.sessions || []);
  $("stat-total").textContent = String(totals.total);
  $("stat-valid").textContent = String(totals.valid);
  $("stat-expired").textContent = String(totals.expired);
  $("stat-running").textContent = String(totals.running);
  $("net").textContent = state.net ? `net ${state.net}` : "net ?";
  const relogin = $("relogin-expired");
  // Hidden when there is nothing to fix, and when this backend cannot re-login at
  // all: a button that answers "not built yet" is worse than no button.
  if (relogin) relogin.hidden = totals.expired === 0 || !capabilities(state).relogin;
}

/* ------------------------------------------------------------------ rows */

function statusBadge(account) {
  const status = account.status === "unknown" ? "unknown" : account.status;
  return el("span", { class: `badge ${status}`, text: statusLabel(account.status) });
}

function accountRow(account, index, actions, caps) {
  const busy = Boolean(account.busy);
  const name = account.label || account.username || "Account";
  const details = [
    account.username ? `@${account.username}` : "",
    `checked ${relativeTime(account.last_check)}`,
    account.last_pid ? `pid ${account.last_pid}` : "",
  ].filter(Boolean).join(" · ");

  const row = el("li", {
    class: `row${busy ? " is-busy" : ""}`,
    dataset: { id: account.id },
    style: `--i:${index}`,
  }, [
    el("div", { class: "avatar", text: initials(name), "aria-hidden": "true" }),
    el("div", { class: "who" }, [
      el("b", { text: name, title: name }),
      el("small", { text: details }),
      el("div", { class: "badges" }, [
        statusBadge(account),
        busy ? el("span", { class: "badge busy", text: "working" }) : null,
        account.description ? el("span", { class: "muted", text: account.description }) : null,
      ]),
    ]),
    el("div", { class: "actions" }, [
      el("button", {
        class: "pill glass", type: "button", text: busy ? "Checking…" : "Check",
        disabled: busy, onclick: () => actions.check(account.id),
      }),
      el("button", {
        class: "pill solid", type: "button", text: "Launch",
        disabled: busy || !caps.launch,
        title: caps.launch ? "" : "Launch is not available in this build (Rust core).",
        onclick: () => actions.launch(account),
      }),
      el("button", {
        class: "pill danger", type: "button", text: "Remove",
        disabled: busy, onclick: () => actions.remove(account),
      }),
    ]),
  ]);
  return row;
}

export function renderAccounts(state, actions) {
  const query = $("search").value;
  const caps = capabilities(state);
  const accounts = sortAccounts(filterAccounts(state.accounts || [], query));
  const key = JSON.stringify([query, caps, accounts.map((a) => [
    a.id, a.label, a.username, a.description, a.status, a.busy,
    a.last_check, a.last_launch, a.last_pid,
  ])]);
  if (key !== lastKey.accounts) {
    lastKey.accounts = key;
    $("account-list").replaceChildren(
      ...accounts.map((account, index) => accountRow(account, index, actions, caps)),
    );
  }
  // An empty list means one of two different things, and saying the wrong one
  // makes a filter look like a broken window.
  const empty = $("accounts-empty");
  const total = (state.accounts || []).length;
  empty.hidden = accounts.length > 0;
  const message = empty.querySelector("p");
  if (message) {
    message.textContent = total === 0
      ? "No accounts yet."
      : `No account matches “${query.trim()}”.`;
  }
  const addFirst = empty.querySelector("[data-action]");
  if (addFirst) addFirst.hidden = total > 0;
  const checkAll = $("check-all");
  checkAll.disabled = (state.accounts || []).length === 0 || Boolean(state.busy && state.busy.check);
  renderStats(state);
  renderBanner(state);
}

function renderBanner(state) {
  const banner = $("banner");
  if (!state.network_changed) {
    banner.hidden = true;
    banner.replaceChildren();
    return;
  }
  banner.hidden = false;
  banner.replaceChildren(
    el("span", { text: "The network changed since these sessions were verified." }),
    el("span", { class: "muted", text: "Roblox can end a session used from a new address — sign in again where you will stay." }),
  );
}

/* ------------------------------------------------------------------ sessions */

export function renderSessions(state, actions) {
  const sessions = state.sessions || [];
  $("sessions-empty").hidden = sessions.length > 0;
  $("sessions-summary").textContent = sessions.length === 0
    ? "No scan yet"
    : `${sessions.length} client(s) · ${sessions.filter((s) => s.account_id).length} matched · ${formatMemory(sessions.reduce((sum, s) => sum + (s.memory_kb || 0), 0))}`;
  const key = JSON.stringify(sessions.map((s) => [
    s.pid, s.account_id, s.account_label, s.image, s.memory_kb, s.uptime,
  ]));
  if (key === lastKey.sessions) return;
  lastKey.sessions = key;
  $("session-list").replaceChildren(...sessions.map((session, index) => el("li", {
    class: "row", style: `--i:${index}`,
  }, [
    el("div", { class: "avatar", text: String(session.pid).slice(-2), "aria-hidden": "true" }),
    el("div", { class: "who" }, [
      el("b", { text: session.account_label || "Unknown account" }),
      el("small", { text: `${session.image || "RobloxPlayerBeta.exe"} · pid ${session.pid} · ${formatUptime(session.uptime)} · ${formatMemory(session.memory_kb)}` }),
      el("div", { class: "badges" }, [
        el("span", { class: `badge ${session.account_id ? "valid" : "pid"}`, text: session.account_id ? "matched" : "unmatched" }),
      ]),
    ]),
    el("div", { class: "actions" }, [
      el("button", {
        class: "pill danger", type: "button", text: "End client",
        onclick: () => actions.endSession(session),
      }),
    ]),
  ])));
}

/* ------------------------------------------------------------------ log */

export function renderLog(state) {
  const entries = (state.log || []).slice(-80).reverse();
  const key = JSON.stringify(entries.map((e) => [e.stamp, e.level, e.text]));
  if (key === lastKey.log) return;
  lastKey.log = key;
  $("log-list").replaceChildren(...entries.map((entry, index) => el("li", { style: `--i:${Math.min(index, 12)}` }, [
    el("time", { text: clockTime(entry.stamp) }),
    el("span", { class: `level ${logLevelClass(entry.level)}`, text: entry.level }),
    el("span", { text: entry.text }),
  ])));
}

/* ------------------------------------------------------------------ toasts */

export function toast(message, kind = "info", ttl = 4200) {
  const node = el("div", { class: `toast ${kind}`, role: "status", text: String(message).slice(0, 320) });
  $("toasts").append(node);
  setTimeout(() => {
    node.classList.add("is-out");
    node.addEventListener("animationend", () => node.remove(), { once: true });
    setTimeout(() => node.remove(), 600);
  }, ttl);
}

/* ------------------------------------------------------------------ bubbles */

export function bubbleBurst(event) {
  if (document.body.classList.contains("no-motion")) return;
  // Keyboard activation reports (0, 0); a burst in the corner is just noise.
  if (!event.clientX && !event.clientY) return;
  const host = $("bubbles");
  const x = event.clientX;
  const y = event.clientY;
  for (let i = 0; i < 3; i += 1) {
    const bubble = el("span", { class: "bubble-burst" });
    bubble.style.left = `${x + (i - 1) * 7}px`;
    bubble.style.top = `${y + (i - 1) * 5}px`;
    bubble.style.animationDelay = `${i * 45}ms`;
    host.append(bubble);
    bubble.addEventListener("animationend", () => bubble.remove(), { once: true });
  }
}

/* ------------------------------------------------------------------ dialogs */

export function openDialog(id) {
  const dialog = $(id);
  if (!dialog) return null;
  if (typeof dialog.showModal === "function") dialog.showModal();
  else dialog.setAttribute("open", "");
  const first = dialog.querySelector("input, textarea, select, button");
  if (first) setTimeout(() => first.focus(), 40);
  return dialog;
}

export function closeDialog(id) {
  const dialog = $(id);
  if (!dialog) return;
  if (typeof dialog.close === "function") dialog.close();
  else dialog.removeAttribute("open");
}

export function setError(id, message) {
  const node = $(id);
  if (!node) return;
  node.hidden = !message;
  node.textContent = message || "";
}

export function applyTheme(name) {
  document.documentElement.dataset.theme = name || "midnight";
}

export function applyMotion(enabled) {
  document.body.classList.toggle("no-motion", !enabled);
}

export function currentPageName() {
  return currentPage;
}
