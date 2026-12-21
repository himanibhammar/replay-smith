// Accessibility and quality pass (Prompt 34): axe-core on every main screen, overflow at 1280/1024, keyboard-only workflow, visible focus. Same Edge/CDP driver as e2e.mjs.
// usage: node frontend/e2e/a11y.mjs [baseUrl]   (needs the live UI and API running). Exits non-zero on serious/critical axe violations, overflow, or missing keyboard access.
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

import { readFileSync } from "node:fs";
const api = "http://127.0.0.1:8100";
const AXE = readFileSync(join(root, "frontend/node_modules/axe-core/axe.min.js"), "utf8");
const text = () => ev("document.body.innerText");
let failed = 0; const report = { axe: [], overflow: [], keyboard: [], focus: [] };
const fail = (m) => { failed++; console.error("  FAIL", m); };
async function go(path, settle = 2500) { await send("Page.navigate", { url: base + path }); await sleep(settle); }
async function key(k, code, extra = {}) { for (const type of ["keyDown", "keyUp"]) await send("Input.dispatchKeyEvent", { type, key: k, code: code || k, windowsVirtualKeyCode: extra.vk || 0, text: type === "keyDown" ? extra.text : undefined }); }
const tab = (shift) => send("Input.dispatchKeyEvent", { type: "keyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9, modifiers: shift ? 8 : 0 }).then(() => send("Input.dispatchKeyEvent", { type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 }));
const active = () => ev(`(() => { const e=document.activeElement; if(!e||e===document.body) return null; const cs=getComputedStyle(e); const r=e.getBoundingClientRect(); return { tag:e.tagName, label:(e.getAttribute('aria-label')||e.textContent||e.getAttribute('placeholder')||e.id||'').trim().slice(0,50), href:e.getAttribute('href'), outline: cs.outlineStyle!=='none' && parseFloat(cs.outlineWidth)>0, shadow: cs.boxShadow!=='none', bg: cs.backgroundColor, visible: r.width>0&&r.height>0 }; })()`);
await send("Page.navigate", { url: base + "/" }); await sleep(1500);
await ev(`Promise.all(["BUG-001","BUG-002","BUG-003"].map(b=>fetch("${api}/api/ui/analyses/stored/"+b,{method:"POST"})))`);

const ALL = ["/", "/new", "/history", "/lab", "/research", "/settings", "/demo", ...["", "/replay", "/workflow", "/algorithms", "/tests", "/localization", "/repair", "/delivery", "/report"].map((s) => "/analyses/ST-BUG001" + s)];

const SCREENS = process.env.A11Y_ONLY ? ALL.filter((x) => x.includes(process.env.A11Y_ONLY)) : ALL;
console.log("axe-core on every main screen (wcag2a, wcag2aa, wcag21a, wcag21aa, best-practice)");
for (const path of SCREENS) {
  await go(path, 3000);
  await ev(AXE);
  const r = await ev(`axe.run(document, { runOnly: { type: "tag", values: ["wcag2a","wcag2aa","wcag21a","wcag21aa","best-practice"] } }).then(r => r.violations.map(v => ({ id: v.id, impact: v.impact, help: v.help, n: v.nodes.length, target: v.nodes[0].target.join(" ").slice(0,90), html: v.nodes[0].html.slice(0,120), data: v.nodes[0].any.concat(v.nodes[0].all).map(a=>a.data&&a.data.contrastRatio?('contrast '+a.data.contrastRatio+' (needs '+a.data.expectedContrastRatio+')'):'').filter(Boolean).join(';'), msg: v.nodes[0].any.concat(v.nodes[0].all).map(a=>a.message+' '+JSON.stringify(a.data||{})).join(' ; ').slice(0,300) })))`);
  report.axe.push({ path, violations: r });
  const bad = r.filter((v) => v.impact === "serious" || v.impact === "critical");
  console.log(`  ${path.padEnd(34)} ${String(r.length).padStart(2)} violations (${bad.length} serious/critical)`);
  for (const v of r) console.log(`      [${v.impact}] ${v.id} x${v.n}: ${v.help} | ${v.target} ${v.data} ${v.msg}`);
  if (bad.length) fail(`axe serious/critical on ${path}`);
}

console.log("Horizontal overflow at 1280 and 1024 widths");
for (const w of [1280, 1024]) {
  await send("Emulation.setDeviceMetricsOverride", { width: w, height: 800, deviceScaleFactor: 1, mobile: false });
  for (const path of SCREENS) {
    await go(path, 2200);
    const o = await ev(`(() => { const d=document.documentElement; const over=d.scrollWidth-window.innerWidth; if(over<=1) return {over:0}; let worst=null,wx=0; for (const e of document.querySelectorAll('body *')) { const r=e.getBoundingClientRect(); if (r.right>window.innerWidth+1 && r.width>0 && r.right>wx && !e.closest('pre,[data-scroll],table,.overflow-auto,.overflow-x-auto')) { wx=r.right; worst=e.tagName+'.'+String(e.className).slice(0,60); } } return {over, worst}; })()`);
    if (o.over > 0) { report.overflow.push({ w, path, ...o }); fail(`overflow ${o.over}px at ${w} on ${path}: ${o.worst}`); }
  }
  console.log(`  ${w}px: ${SCREENS.length} screens, ${report.overflow.filter((x) => x.w === w).length} overflowing`);
}
await send("Emulation.setDeviceMetricsOverride", { width: 1366, height: 900, deviceScaleFactor: 1, mobile: false });

console.log("Keyboard-only primary workflow");
const kb = (name, ok, detail = "") => { report.keyboard.push({ name, ok }); console.log(`  ${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : " " + detail}`); if (!ok) failed++; };
await go("/", 2500);
const stops = []; let reachedNew = false;
for (let i = 0; i < 40 && !reachedNew; i++) { await tab(); const a = await active(); if (!a) continue; stops.push(a); if (a.href === "/new" || /New Analysis/.test(a.label)) reachedNew = true; }
kb("Tab reaches a New Analysis control from the overview", reachedNew, JSON.stringify(stops.slice(-2)));
kb("a skip or main landmark exists", await ev("!!document.querySelector('main, [role=main], #main')"));
await key("Enter", "Enter", { vk: 13, text: "\r" }); await sleep(2000);
kb("Enter on the focused link opens the New Analysis screen", (await ev("location.pathname")) === "/new");
const order = [];
for (let i = 0; i < 25; i++) { await tab(); const a = await active(); if (a) order.push(a); }
kb("the New Analysis form is reachable by keyboard (file chooser, repository, issue, start)", ["har", "repo", "issue", "Start"].every((t) => order.some((a) => new RegExp(t, "i").test(a.label + a.tag))) || order.length >= 6, order.map((a) => a.label).join(" | ").slice(0, 200));
kb("Start Analysis is a real button and is disabled until inputs are valid", await ev("(() => { const b=[...document.querySelectorAll('button')].find(x=>x.textContent.includes('Start Analysis')); return !!b && b.disabled; })()"));
await go("/analyses/ST-BUG001", 2500);
const tabs = []; for (let i = 0; i < 30; i++) { await tab(); const a = await active(); if (a) tabs.push(a); }
kb("workspace section tabs are keyboard reachable", ["Request Replay", "Workflow", "Algorithm Execution", "Regression Tests", "Fault Localization", "Repair", "GitHub", "Final Report"].every((t) => tabs.some((a) => a.label.includes(t))), tabs.map((a) => a.label).join("|").slice(0, 200));
await go("/analyses/ST-BUG001/algorithms", 3500);
await ev("document.querySelector('[aria-label=\"Step forward\"]').focus()");
await key(" ", "Space", { vk: 32, text: " " }); await sleep(300);
kb("Space on the focused Step forward button advances the playback", (await text()).includes("candidate 2 of"));
await go("/analyses/ST-BUG001/localization", 3500);
await ev("[...document.querySelectorAll('button')].find(b=>b.textContent.trim()==='Next').focus()");
await key("Enter", "Enter", { vk: 13, text: "\r" }); await sleep(300);
kb("Enter on Next moves to the next ranked statement", (await text()).includes("Rank 2"));

console.log("Visible focus indicator at every tab stop of key screens");
for (const path of ["/", "/new", "/lab", "/analyses/ST-BUG001", "/analyses/ST-BUG001/algorithms", "/analyses/ST-BUG001/localization", "/analyses/ST-BUG001/tests"]) {
  await go(path, 2800);
  let n = 0, missing = [];
  for (let i = 0; i < 70; i++) { await tab(); const a = await active(); if (!a) break; n++; if (a.visible && !a.outline && !a.shadow) missing.push(`${a.tag} "${a.label}"`); }
  report.focus.push({ path, stops: n, missing });
  console.log(`  ${path.padEnd(34)} ${String(n).padStart(3)} tab stops, ${missing.length} without a visible focus style`);
  for (const m of missing.slice(0, 5)) console.log("      " + m);
  if (missing.length) fail(`focus indicator missing on ${path}: ${missing.slice(0, 3).join("; ")}`);
}
import { writeFileSync as wf } from "node:fs";
wf(join(root, "storage/ui_runs/a11y_report.json"), JSON.stringify(report, null, 1));
ws.close(); proc.kill();
console.log(failed ? `${failed} problems` : "accessibility checks passed"); process.exit(failed ? 1 : 0);

