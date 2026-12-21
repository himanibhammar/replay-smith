// Demo screen end-to-end (Prompt 41): stored run, mock/paid-gate refusals, fallback banner, leak patterns, axe. NO paid request is ever sent.
// Based on e2e.mjs: End-to-end test against the REAL UI and REAL workspace API, driven over the DevTools protocol of headless Edge (Node >= 22; no npm packages).
// usage: node frontend/e2e/e2e.mjs [baseUrl]    (needs scripts\ui.ps1 running). Exits non-zero on any failed expectation.
import { spawn } from "node:child_process";
import { mkdirSync, mkdtempSync, writeFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const base = process.argv[2] || "http://127.0.0.1:3100";
const root = resolve(import.meta.dirname, "../..");
const edge = process.env.BROWSER_EXE || "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
if (!existsSync(edge)) { console.error("Edge not found; set BROWSER_EXE"); process.exit(2); }
const port = 9333 + Math.floor(Math.random() * 500);
const profile = mkdtempSync(join(tmpdir(), "rs_e2e_"));
const proc = spawn(edge, ["--headless=new", "--disable-gpu", "--hide-scrollbars", `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`, "--window-size=1366,900", "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function getWs() { for (let i = 0; i < 60; i++) { try { const l = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json(); const p = l.find((x) => x.type === "page"); if (p) return p.webSocketDebuggerUrl; } catch {} await sleep(250); } throw new Error("browser did not start"); }
const ws = new WebSocket(await getWs()); await new Promise((r) => (ws.onopen = r));
let id = 0; const pending = new Map();
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); } };
const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pending.set(i, (d) => (d.error ? rej(new Error(JSON.stringify(d.error))) : res(d.result))); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (expr) => { const r = await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true }); if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails).slice(0, 300)); return r.result.value; };
const text = () => ev("document.body.innerText");
const results = []; let failed = 0;
const check = (name, ok, detail = "") => { results.push({ name, ok }); if (!ok) { failed++; console.error("  FAIL", name, detail); } else console.log("  ok  ", name); };
async function waitText(t, ms = 20000) { const end = Date.now() + ms; while (Date.now() < end) { if ((await text()).includes(t)) return true; await sleep(250); } return false; }
async function go(path, settle = 1500) { await send("Page.navigate", { url: base + path }); await sleep(settle); }
async function click(label) { return ev(`(() => { const q=${JSON.stringify(label)}; const e=[...document.querySelectorAll('button,a')].find(x=>(x.textContent.trim().includes(q) || (x.getAttribute('aria-label')||'')===q)); if(!e) return false; e.click(); return true; })()`); }
async function typeInto(selector, value) { await ev(`document.querySelector(${JSON.stringify(selector)}).focus()`); await send("Input.insertText", { text: value }); }
async function upload(selector, file) { const doc = await send("DOM.getDocument", { depth: 0 }); const n = await send("DOM.querySelector", { nodeId: doc.root.nodeId, selector }); await send("DOM.setFileInputFiles", { nodeId: n.nodeId, files: [file] }); }
async function shot(phase, name) {
  const dir = join(root, "docs/ui/screenshots", phase); mkdirSync(dir, { recursive: true });
  const h = await ev("Math.max(document.documentElement.scrollHeight, document.body.scrollHeight)");
  await send("Emulation.setDeviceMetricsOverride", { width: 1366, height: Math.min(h, 5000), deviceScaleFactor: 1, mobile: false }); await sleep(250);
  const r = await send("Page.captureScreenshot", { format: "png" }); for (let i = 0; ; i++) { try { writeFileSync(join(dir, name + ".png"), Buffer.from(r.data, "base64")); break; } catch (e) { if (i >= 4) { console.log("  note screenshot not written (" + name + "): " + e.code); break; } await sleep(400); } }   // a file lock on the PNG (Windows) is not a test failure
  await send("Emulation.setDeviceMetricsOverride", { width: 1366, height: 900, deviceScaleFactor: 1, mobile: false });
}

await send("Page.enable"); await send("DOM.enable"); await send("Emulation.setDeviceMetricsOverride", { width: 1366, height: 900, deviceScaleFactor: 1, mobile: false });
const api = "http://127.0.0.1:8100";
const SECRET_PATTERNS = ["AIza", "ghp_", "github_pat_", "AlicePassword123!", "C:\\Users"];
const AXE = (await import("node:fs")).readFileSync(join(root, "frontend/node_modules/axe-core/axe.min.js"), "utf8");
async function clickText(label, sel = "button") { return ev(`(() => { const e=[...document.querySelectorAll('${sel}')].find(x=>x.textContent.trim().startsWith(${JSON.stringify(label)})); if(!e||e.disabled) return false; e.click(); return true; })()`); }
async function pick(mode) { for (let i = 0; i < 40; i++) { if (await ev(`(() => { const e = document.querySelector('input[name=mode][value=${mode}]'); if (!e) return false; e.click(); return true; })()`)) return true; await sleep(250); } return false; }
async function axe(where) { await ev(AXE); const v = await ev(`axe.run(document, { runOnly: { type: "tag", values: ["wcag2a","wcag2aa","wcag21a","wcag21aa","best-practice"] } }).then(r => r.violations.map(v => v.impact + ":" + v.id + " " + v.nodes.map(n => n.target.join(" ")).join(" | ")))`); check(`axe: 0 violations on ${where}`, v.length === 0, JSON.stringify(v)); }
try {
  console.log("Repair demo: stored run (default, offline)");
  await go("/demo", 2500);
  check("pre-flight loads", await waitText("Ready for a paid run", 30000));            // the runner computes it in a subprocess (Docker check), a few seconds
  check("page title", (await text()).includes("Repair demo"));
  check("honesty banner", (await text()).includes("makes no claim that ReplaySmith evidence improves repair success"));
  check("pre-flight shows key presence as yes/no only", /Model key present \(yes\/no only\)\s*(yes|no)/i.test((await text()).replace(/\n/g, " ")));
  const t0 = await text();
  for (const t of ["Usable budget remaining", "Demo spend", "Demo requests used", "Docker", "Price entry valid until"]) check(`pre-flight row: ${t}`, t0.includes(t));
  check("stored mode is selected by default", await ev("document.querySelector('input[name=mode][value=stored]').checked"));
  check("no password/key/token input anywhere", await ev("document.querySelectorAll('input[type=password]').length === 0 && ![...document.querySelectorAll('input,textarea')].some(i => /key|token|secret/i.test(i.name + i.id + (i.getAttribute('aria-label')||'')))"));
  await shot("phase_3", "demo_01_idle");
  check("start stored run", await clickText("Start stored run"));
  check("run completes at the approval gate", await waitText("Awaiting human approval", 20000));
  const t1 = await text();
  const origins = await ev("[...new Set(performance.getEntriesByType('resource').map(r => new URL(r.name).origin))]");
  check("stored mode loads nothing from outside this machine (resource origins: " + origins.join(", ") + ")", origins.length > 0 && origins.every((o) => /^http:\/\/127\.0\.0\.1:(3100|8100)$/.test(o)), JSON.stringify(origins));
  const tl = await ev("document.querySelector('[data-testid=timeline]').innerText");        // the sidebar legend also names every badge, so only the timeline is checked
  check("every stage shows STORED RESULT or FIXTURE, never LIVE RUN", tl.includes("STORED RESULT") && tl.includes("FIXTURE") && !tl.includes("LIVE RUN") && !tl.includes("MOCK"), tl.slice(0, 300));
  check("CI row is DEFERRED", t1.includes("CI verification") && t1.includes("DEFERRED"));
  check("merge never automatic stated", t1.includes("ReplaySmith never merges"));
  check("seven validation stages", await (async () => { for (let i = 0; i < 3; i++) { await clickText("Validation", "[role=tab]"); if (await waitText("independent suite", 6000)) break; } const t = await text(); return ["patch inspection", "static checks", "visible test", "demoshop suite", "failure reproduction", "final tree secret scan", "independent suite"].every((x) => t.includes(x)); })());
  await shot("phase_3", "demo_02_stored_validation");
  await clickText("Patch", "[role=tab]"); await sleep(1200);
  const tp = await text();
  check("patch tab shows the diff, local only", tp.includes("diff --git") && tp.includes("Local, 127.0.0.1 only"));
  await shot("phase_3", "demo_03_stored_patch");
  await clickText("Evidence package", "[role=tab]"); await sleep(1000);
  check("evidence package text shown", (await text()).includes("BUG REPORT"));
  await clickText("Necessity and localization", "[role=tab]"); await sleep(1000);
  const ta = await text();
  check("necessity and localization shown, TRIGGER retired", ta.includes("Necessity labels") && ta.includes("Localization") && !/\bTRIGGER\s*[:0-9]/.test(ta.replace("TRIGGER label is retired", "")));
  await clickText("Regression test", "[role=tab]"); await sleep(1000);
  check("regression test shown", (await text()).includes("def test_"));
  await clickText("PR body", "[role=tab]"); await sleep(1000);
  check("PR body says AI-generated, needs human review, dry run", /Needs human review/i.test(await text()) && /Dry run/i.test(await text()));
  for (const p of SECRET_PATTERNS) check(`no ${p.slice(0, 6)}... on the demo page`, !(await text()).includes(p));
  await shot("phase_3", "demo_04_stored_pr");
  await axe("/demo (stored run, all tabs visited)");

  console.log("Paid gate: nothing is sent without the typed word");
  const before = await (await fetch(api + "/api/ui/demo/preflight")).json();
  await go("/demo", 2500);
  await pick("real"); await sleep(800);
  const g = await text();
  check("paid gate shows scenario, estimate, worst case, remaining, caps", ["Paid step: one real model request", "Estimated cost", "Worst-case reservation", "Budget remaining", "Demo caps"].every((t) => g.includes(t)));
  check("start paid run is disabled before typing", await ev("[...document.querySelectorAll('button')].find(b => b.textContent.includes('Start paid run')).disabled"));
  await typeInto("#confirm", "approv"); await sleep(300);
  check("still disabled with a partial word", await ev("[...document.querySelectorAll('button')].find(b => b.textContent.includes('Start paid run')).disabled"));
  await shot("phase_3", "demo_05_paid_gate");
  await axe("/demo (paid gate open)");
  const r = await fetch(api + "/api/ui/demo/runs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scenario: "hb002", mode: "real" }) });
  check("API refuses a real run with no confirmation (400)", r.status === 400);
  const r2 = await fetch(api + "/api/ui/demo/runs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scenario: "hb002", mode: "real", confirm: "yes" }) });
  check("API refuses a wrong confirmation word (400)", r2.status === 400);
  const after = await (await fetch(api + "/api/ui/demo/preflight")).json();
  check("ledger unchanged: demo requests and spend are the same after the refusals", before.demo_requests === after.demo_requests && before.demo_spent_inr === after.demo_spent_inr, JSON.stringify([before.demo_requests, after.demo_requests]));

  if (process.env.DEMO_LIVE) {                    // runner subprocesses: needs Docker; costs nothing (mock upstream, no model)
    console.log("Live replay + stored repair, then mock rehearsal");
    await go("/demo", 2500);
    await pick("live_replay"); await sleep(400);
    check("start live replay", await clickText("Start live replay"));
    const waitTl = async (re, ms) => { const end = Date.now() + ms; while (Date.now() < end) { const t = await ev("(document.querySelector('[data-testid=timeline]')||{innerText:''}).innerText"); if (re.test(t)) return true; await sleep(1500); } return false; };
    check("live replay completes (replay is LIVE and the last stage is done)", await waitTl(/Replay confirmation[\s\S]*?LIVE RUN[\s\S]*Human approval gate\s*\n?Completed/, 240000));
    const live = await ev("document.querySelector('[data-testid=timeline]').innerText");
    check("replay is LIVE RUN, repair is STORED RESULT", /Replay confirmation[\s\S]*?LIVE RUN/.test(live) && /Repair agent[\s\S]*?STORED RESULT/.test(live), live.slice(0, 400));
    await shot("phase_3", "demo_06_live_replay");
    await pick("mock"); await sleep(400);
    check("start mock rehearsal", await clickText("Start mock rehearsal"));
    check("mock rehearsal completes (the last stage is MOCK)", await waitTl(/Human approval gate\s*\n?Completed\s*\n?MOCK/, 360000));
    await sleep(2500);
    const mk = await ev("document.querySelector('[data-testid=timeline]').innerText");
    check("repair and validation are MOCK, never STORED or LIVE", /Repair agent[\s\S]*?MOCK/.test(mk) && /Independent validation[\s\S]*?MOCK/.test(mk) && !/Repair agent\s*\n?[^\n]*STORED RESULT/.test(mk), mk.slice(0, 500));
    check("final panel says MOCK as the source", (await text()).includes("Source of this result: MOCK"));
    await clickText("Patch", "[role=tab]"); await sleep(1200);
    check("mock run shows no diff and says why", (await text()).includes("A MOCK run carries no diff"));
    await shot("phase_3", "demo_07_mock_run");
  }
  console.log("Responsive");
  for (const w of [1280, 1024]) { await send("Emulation.setDeviceMetricsOverride", { width: w, height: 800, deviceScaleFactor: 1, mobile: false }); await go("/demo", 2000); check(`no horizontal overflow at ${w}`, await ev("document.documentElement.scrollWidth <= window.innerWidth + 1")); }
} catch (e) { failed++; console.error("E2E ERROR", e); }
ws.close(); proc.kill();
console.log(`\n${results.filter((r) => r.ok).length}/${results.length} checks passed${failed ? `, ${failed} failed` : ""}`);
process.exit(failed ? 1 : 0);
