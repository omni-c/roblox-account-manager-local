#!/usr/bin/env node
// Optional end-to-end check of the animated window's JavaScript.
//
// jsdom cannot run ES modules, so the real files are bundled with esbuild and
// evaluated as a classic script against the real index.html, with the demo bridge
// (tools/preview_webui.py) as the backend. It catches what unit tests cannot:
// null lookups, wrong ids, handlers that break after `await`, dialogs that never
// close, a button that does nothing.
//
// Not part of CI (it needs two npm packages); run it before touching js/*.js:
//
//   cd tools && npm install --no-save jsdom esbuild
//   node tools/smoke_webui.mjs
//
// jsdom cannot validate CSS layout, animation feel or WebView2 quirks — those are
// hand checks on Windows.
import { spawn } from "node:child_process";
import { readFileSync, writeFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, "..");
const work = mkdtempSync(join(tmpdir(), "ram-smoke-"));

async function load(name) {
  try {
    return await import(name);
  } catch {
    console.error(`Missing ${name}. Run: cd tools && npm install --no-save jsdom esbuild`);
    process.exit(2);
  }
}

const { JSDOM, VirtualConsole } = await load("jsdom");
const esbuild = await load("esbuild");

// ---- 1. bundle the page's modules -----------------------------------------
const bundlePath = join(work, "bundle.js");
await esbuild.build({
  entryPoints: [join(repo, "ram_app/webui/js/main.js")],
  bundle: true, format: "iife", target: "chrome110", outfile: bundlePath,
  logLevel: "silent",
});
const bundle = readFileSync(bundlePath, "utf8");

// ---- 2. start a fresh demo bridge -----------------------------------------
const python = spawn(
  process.env.PYTHON || "python3",
  [join(repo, "tools/preview_webui.py"), "--host", "127.0.0.1", "--port", "0"],
  { cwd: repo, stdio: ["ignore", "pipe", "inherit"] },
);
const base = await new Promise((resolveBase, reject) => {
  const timer = setTimeout(() => reject(new Error("preview server did not start")), 20000);
  python.stdout.on("data", (chunk) => {
    const match = /http:\/\/[\d.]+:(\d+)\//.exec(String(chunk));
    if (match) {
      clearTimeout(timer);
      resolveBase(`http://127.0.0.1:${match[1]}/`);
    }
  });
});

const report = [];
const problems = [];
const check = (name, ok, extra = "") =>
  report.push(`${ok ? "PASS" : "FAIL"} ${name}${ok ? "" : ` — ${extra}`}`);

try {
  // ---- 3. load the real page ---------------------------------------------
  const html = await (await fetch(base)).text();
  const virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", (error) => {
    // jsdom does not implement requestSubmit(); a real browser does.
    if (String(error.message).includes("requestSubmit")) return;
    problems.push(`jsdomError: ${error.message}`);
  });
  virtualConsole.on("error", (...args) => problems.push(`console.error: ${args.join(" ")}`));

  const dom = new JSDOM(html.replace(/<script[^>]*><\/script>/, ""), {
    url: base,
    runScripts: "dangerously",
    pretendToBeVisual: true,
    virtualConsole,
    beforeParse(window) {
      window.fetch = (input, init) => fetch(new URL(input, base), init);
      window.HTMLElement.prototype.focus = function focus() {};
      window.addEventListener("error", (event) => problems.push(`window.error: ${event.message}`));
      window.addEventListener("unhandledrejection", (event) => {
        problems.push(`unhandled rejection: ${event.reason}`);
      });
    },
  });

  const { window } = dom;
  const $ = (id) => window.document.getElementById(id);
  const click = (node) => node.dispatchEvent(new window.MouseEvent("click", { bubbles: true }));
  const wait = (ms) => new Promise((done) => setTimeout(done, ms));
  const rows = () => $("account-list").children.length;
  const state = async () => (await fetch(`${base}api/state`)).json();

  window.eval(bundle);
  await wait(1200);

  // ---- 4. first paint -----------------------------------------------------
  check("rows rendered", rows() === 5, `${rows()} rows`);
  check("total stat", $("stat-total").textContent === "5", $("stat-total").textContent);
  check("expired stat", $("stat-expired").textContent === "2", $("stat-expired").textContent);
  check("expired rows come first",
    $("account-list").children[0].querySelector("b").textContent.includes("Alt"),
    $("account-list").children[0].textContent.slice(0, 40));
  check("theme applied", window.document.documentElement.dataset.theme === "midnight",
    window.document.documentElement.dataset.theme);
  check("net code shown", $("net").textContent.startsWith("net "), $("net").textContent);
  check("sessions listed", $("session-list").children.length === 3, `${$("session-list").children.length}`);
  check("log listed", $("log-list").children.length === 6, `${$("log-list").children.length}`);
  check("network banner visible", !$("banner").hidden);
  check("re-login offered for expired rows", !$("relogin-expired").hidden);

  // ---- 5. navigation ------------------------------------------------------
  click(window.document.querySelector('.rail-btn[data-goto="sessions"]'));
  await wait(80);
  check("page switched", window.document.documentElement.dataset.page === "sessions",
    window.document.documentElement.dataset.page);
  check("page title updated", $("page-title").textContent === "Running sessions",
    $("page-title").textContent);
  check("rail marks the page",
    window.document.querySelector('.rail-btn[data-goto="sessions"]').classList.contains("is-active"));

  // ---- 6. add an account --------------------------------------------------
  click(window.document.querySelector('[data-action="add"]'));
  await wait(80);
  check("add dialog opens", $("dlg-add").hasAttribute("open"));
  const addForm = $("form-add");
  addForm.querySelector('input[name="label"]').value = "Fresh";
  addForm.querySelector('textarea[name="cookie"]').value = "_|WARNING:-demo-cookie";
  addForm.dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true }));
  await wait(900);
  check("account added", rows() === 6, `${rows()} rows`);
  check("add dialog closed", !$("dlg-add").hasAttribute("open"));
  check("add confirmed with a toast", $("toasts").textContent.includes("Account added"),
    $("toasts").textContent);
  check("form emptied for next time",
    addForm.querySelector('textarea[name="cookie"]').value === "",
    addForm.querySelector('textarea[name="cookie"]').value);

  const emptySubmit = $("form-add");
  emptySubmit.dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true }));
  await wait(200);
  check("empty cookie refused in the page",
    !$("add-error").hidden && $("add-error").textContent.includes("empty"),
    $("add-error").textContent);
  window.document.getElementById("dlg-add").removeAttribute("open");

  // ---- 7. theme cycling ---------------------------------------------------
  const before = window.document.documentElement.dataset.theme;
  click($("theme-btn"));
  await wait(700);
  check("theme cycled", window.document.documentElement.dataset.theme !== before,
    window.document.documentElement.dataset.theme);
  check("theme persisted", (await state()).prefs.theme === window.document.documentElement.dataset.theme);

  // ---- 8. check all -------------------------------------------------------
  click($("check-all"));
  await wait(300);
  check("rows show they are working", window.document.querySelectorAll(".row.is-busy").length > 0,
    `${window.document.querySelectorAll(".row.is-busy").length}`);
  await wait(1800);
  check("busy clears", window.document.querySelectorAll(".row.is-busy").length === 0,
    `${window.document.querySelectorAll(".row.is-busy").length}`);
  check("check-all button re-enabled", !$("check-all").disabled);

  // ---- 9. launch ----------------------------------------------------------
  const launchButton = window.document.querySelector("#account-list .pill.solid");
  click(launchButton);
  await wait(80);
  check("launch dialog opens", $("dlg-launch").hasAttribute("open"));
  $("form-launch").dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true }));
  await wait(700);
  check("empty place refused", !$("launch-error").hidden && $("launch-error").textContent.length > 0,
    $("launch-error").textContent);
  $("form-launch").querySelector('input[name="place"]').value = "4483381587";
  $("form-launch").dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true }));
  await wait(800);
  check("network guard explained", $("launch-error").textContent.includes("network changed"),
    $("launch-error").textContent);
  check("dialog stays open on a refusal", $("dlg-launch").hasAttribute("open"));
  $("form-launch").dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true }));
  await wait(900);
  check("launch succeeds after the guard", !$("dlg-launch").hasAttribute("open"),
    $("launch-error").textContent);

  // ---- 10. settings -------------------------------------------------------
  click(window.document.querySelector('[data-action="settings"]'));
  await wait(80);
  check("settings dialog opens", $("dlg-settings").hasAttribute("open"));
  check("all themes offered", $("set-theme").options.length === 6,
    `${$("set-theme").options.length}`);
  check("languages offered", $("set-language").options.length === 5,
    `${$("set-language").options.length}`);
  $("set-theme").value = "forest";
  $("set-animations").checked = false;
  click($("settings-save"));
  await wait(800);
  check("theme from settings applied", window.document.documentElement.dataset.theme === "forest",
    window.document.documentElement.dataset.theme);
  check("animations off is honoured", window.document.body.classList.contains("no-motion"));
  $("set-animations").checked = true;
  window.document.getElementById("dlg-settings").removeAttribute("open");
  await wait(600);
  click(window.document.querySelector('[data-action="settings"]'));
  await wait(80);
  $("set-animations").checked = true;
  click($("settings-save"));
  await wait(600);
  check("animations back on", !window.document.body.classList.contains("no-motion"));

  // ---- 11. confirm dialog -------------------------------------------------
  click(window.document.querySelector("#account-list .pill.danger"));
  await wait(80);
  check("confirm dialog opens", $("dlg-confirm").hasAttribute("open"));
  check("confirm names the account", $("confirm-text").textContent.length > 10,
    $("confirm-text").textContent);
  click($("confirm-no"));
  await wait(80);
  check("No closes the dialog", !$("dlg-confirm").hasAttribute("open"));
  check("No removed nothing", rows() === 6, `${rows()} rows`);

  click(window.document.querySelector("#account-list .pill.danger"));
  await wait(80);
  click($("confirm-yes"));
  await wait(900);
  check("Yes removes the account", rows() === 5, `${rows()} rows`);

  // ---- 12. end a client ---------------------------------------------------
  click(window.document.querySelector('.rail-btn[data-goto="sessions"]'));
  await wait(80);
  click(window.document.querySelector("#session-list .pill.danger"));
  await wait(80);
  click($("confirm-yes"));
  await wait(900);
  check("client ended", $("session-list").children.length === 2,
    `${$("session-list").children.length}`);

  // ---- 13. search ---------------------------------------------------------
  click(window.document.querySelector('.rail-btn[data-goto="accounts"]'));
  await wait(80);
  $("search").value = "nephew";
  $("search").dispatchEvent(new window.Event("input", { bubbles: true }));
  await wait(80);
  check("search filters the list", rows() === 1, `${rows()} rows`);
  $("search").value = "zzzz";
  $("search").dispatchEvent(new window.Event("input", { bubbles: true }));
  await wait(80);
  check("no match says so", !$("accounts-empty").hidden);
  check("no match renders nothing", rows() === 0, `${rows()} rows`);
  $("search").value = "";
  $("search").dispatchEvent(new window.Event("input", { bubbles: true }));

  // ---- 14. dialogs close on Escape ---------------------------------------
  click(window.document.querySelector('[data-action="add"]'));
  await wait(80);
  window.document.dispatchEvent(new window.KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  await wait(120);
  check("Escape closes a dialog", !$("dlg-add").hasAttribute("open"));
} finally {
  python.kill();
}

console.log(report.join("\n"));
console.log(`\n${report.filter((line) => line.startsWith("PASS")).length}/${report.length} checks passed`);
console.log(`runtime problems: ${problems.length ? `\n${problems.join("\n")}` : "none"}`);
process.exit(report.some((line) => line.startsWith("FAIL")) || problems.length ? 1 : 0);
