// Bootstrap: poll the bridge, render, and route every user action through it.
// The bridge owns all Roblox/DPAPI work; this file never sees a cookie.
import { act, getState, BridgeError } from "./api.js";
import { nextTheme } from "./state.js";
import {
  applyMotion, applyTheme, bubbleBurst, closeDialog, el, openDialog,
  renderAccounts, renderLog, renderSessions, setError, showPage, toast,
} from "./ui.js";

const POLL_MS = 1500;
const THEMES = ["midnight", "aurora", "catppuccin", "forest", "sunset", "light"];
const LANGUAGES = [["en", "English"], ["vi", "Tiếng Việt"], ["ja", "日本語"], ["ko", "한국어"], ["zh", "中文"]];

let state = { accounts: [], sessions: [], log: [], prefs: {}, busy: {} };
let pollTimer = null;
let lastStateJson = "";

/* ---------------------------------------------------------------- actions */

async function run(action, payload, done) {
  try {
    const result = await act(action, payload);
    if (result && result.message) toast(result.message, result.level || "info");
    await refresh({ force: true });
    if (done) done(result);
    return result;
  } catch (error) {
    const message = error instanceof BridgeError ? error.message : "The bridge did not answer";
    toast(message, "error");
    return null;
  }
}

const actions = {
  async check(id) { await run("check", { id }); },
  async launch(account) {
    $("launch-who").textContent = `Launching as ${account.label || account.username || "this account"}.`;
    $("form-launch").dataset.id = account.id;
    setError("launch-error", "");
    openDialog("dlg-launch");
  },
  async remove(account) {
    const name = account.label || account.username || "this account";
    confirmAsk(`Remove ${name}? Its cookie and settings are deleted from this PC.`, async () => {
      await run("remove", { id: account.id });
    });
  },
  async endSession(session) {
    confirmAsk(`End the Roblox client with pid ${session.pid}? Any unsaved game progress in it is lost.`, async () => {
      await run("end_session", { pid: session.pid });
    });
  },
};

const $ = (id) => document.getElementById(id);

function confirmAsk(message, onYes) {
  $("confirm-text").textContent = message;
  const yes = $("confirm-yes");
  const clone = yes.cloneNode(true);
  yes.replaceWith(clone);
  clone.addEventListener("click", async () => {
    closeDialog("dlg-confirm");
    await onYes();
  });
  openDialog("dlg-confirm");
}

/* ---------------------------------------------------------------- refresh */

function render() {
  applyTheme(state.prefs && state.prefs.theme);
  applyMotion(!(state.prefs && state.prefs.animations === false));
  renderAccounts(state, actions);
  renderSessions(state, actions);
  renderLog(state);
  const save = $("settings-save");
  if (save) save.disabled = false;
}

async function refresh({ force = false } = {}) {
  try {
    const payload = await getState();
    const json = JSON.stringify(payload);
    if (!force && json === lastStateJson) return;
    lastStateJson = json;
    state = payload;
    render();
  } catch (error) {
    if (error instanceof BridgeError && error.status === 401) {
      toast("The bridge rejected this window. Restart the app.", "error", 8000);
      return;
    }
    toast("Lost contact with the app process…", "warning", 2500);
  }
}

function startPolling() {
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(() => {
    if (document.hidden) return;
    refresh();
  }, POLL_MS);
}

/* ---------------------------------------------------------------- wiring */

function wireNavigation() {
  for (const button of document.querySelectorAll(".rail-btn[data-goto]")) {
    button.addEventListener("click", () => showPage(button.dataset.goto));
  }
  document.addEventListener("click", (event) => {
    if (event.target.closest(".pill, .rail-btn, .ghost")) bubbleBurst(event);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      // closeDialog() falls back when an engine has no <dialog>.close().
      for (const dialog of document.querySelectorAll("dialog[open]")) {
        closeDialog(dialog.id);
      }
    }
    if (event.ctrlKey && event.key.toLowerCase() === "k") {
      event.preventDefault();
      $("search").focus();
      $("search").select();
    }
  });
}

function wireTopbar() {
  $("search").addEventListener("input", () => renderAccounts(state, actions));
  $("theme-btn").addEventListener("click", async () => {
    const next = nextTheme(THEMES, (state.prefs && state.prefs.theme) || "midnight");
    applyTheme(next); // paint immediately, persist behind the scenes
    await run("set_pref", { key: "theme", value: next });
  });
  $("check-all").addEventListener("click", () => run("check_all"));
  $("relogin-expired").addEventListener("click", () => run("relogin_expired"));
  $("sessions-refresh").addEventListener("click", () => run("refresh_sessions"));
  for (const node of document.querySelectorAll('[data-action="add"]')) {
    node.addEventListener("click", () => {
      setError("add-error", "");
      openDialog("dlg-add");
    });
  }
  for (const node of document.querySelectorAll('[data-action="settings"]')) {
    node.addEventListener("click", () => {
      $("set-theme").value = (state.prefs && state.prefs.theme) || "midnight";
      $("set-language").value = (state.prefs && state.prefs.language) || "en";
      $("set-animations").checked = !(state.prefs && state.prefs.animations === false);
      openDialog("dlg-settings");
    });
  }
  for (const node of document.querySelectorAll("[data-close]")) {
    node.addEventListener("click", () => {
      const dialog = node.closest("dialog");
      if (dialog) closeDialog(dialog.id);
    });
  }
  $("confirm-no").addEventListener("click", () => closeDialog("dlg-confirm"));
  for (const dialog of document.querySelectorAll("dialog")) {
    // Clicking the backdrop (the dialog box itself, outside its body) closes it.
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) closeDialog(dialog.id);
    });
  }
}

function wireForms() {
  $("form-add").addEventListener("submit", async (event) => {
    event.preventDefault();
    // `event.currentTarget` is null once this handler awaits, so keep the form.
    const form = event.currentTarget;
    const data = new FormData(form);
    const cookie = String(data.get("cookie") || "").trim();
    if (!cookie) {
      setError("add-error", "The cookie is empty.");
      return;
    }
    const submit = $("add-submit");
    submit.disabled = true;
    const result = await run("add", {
      label: String(data.get("label") || "").trim(),
      cookie,
      verify: data.get("verify") === "on",
    });
    submit.disabled = false;
    if (result && result.ok) {
      form.reset();
      toast("Account added", "success");
      closeDialog("dlg-add");
    } else {
      setError("add-error", (result && result.error) || "The account was not added.");
    }
  });

  $("form-launch").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const submit = $("launch-submit");
    submit.disabled = true;
    const result = await run("launch", {
      id: form.dataset.id,
      place: String(data.get("place") || "").trim(),
      job: String(data.get("job") || "").trim(),
      data: String(data.get("data") || "").trim(),
    });
    submit.disabled = false;
    if (result && result.ok) {
      toast("Launch queued", "success");
      closeDialog("dlg-launch");
    } else {
      setError("launch-error", (result && result.error) || "Launch failed.");
    }
  });

  $("settings-save").addEventListener("click", async () => {
    await run("set_prefs", {
      theme: $("set-theme").value,
      language: $("set-language").value,
      animations: $("set-animations").checked,
    });
    closeDialog("dlg-settings");
  });
}

function fillThemeOptions() {
  const select = $("set-theme");
  select.replaceChildren(...THEMES.map((name) => el("option", { value: name, text: name[0].toUpperCase() + name.slice(1) })));
  const language = $("set-language");
  language.replaceChildren(...LANGUAGES.map(([code, label]) => el("option", { value: code, text: label })));
}

export async function boot() {
  fillThemeOptions();
  wireNavigation();
  wireTopbar();
  wireForms();
  const initial = await getState().catch(() => null);
  if (initial) {
    state = initial;
    lastStateJson = JSON.stringify(initial);
    render();
  }
  showPage((initial && initial.prefs && initial.prefs.page) || "accounts", { animate: false });
  startPolling();
}

boot();
