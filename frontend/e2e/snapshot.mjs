// Snapshot-mode check: serves frontend/.next-snapshot (built with NEXT_PUBLIC_DATA_MODE=snapshot NEXT_DIST_DIR=.next-snapshot) with NO backend running
// and verifies every panel is a stored result and nothing can be started.  usage: node e2e/snapshot.mjs
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { extname, join, resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");
const dir = join(root, ".next-snapshot");
const MIME = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".woff2": "font/woff2", ".woff": "font/woff", ".txt": "text/plain" };
const srv = createServer((req, res) => {
  let p = decodeURIComponent(new URL(req.url, "http://x").pathname); if (p.endsWith("/")) p = p.slice(0, -1);
  for (const c of [p, p + ".html", p + "/index.html", "/index.html"].map((x) => join(dir, x))) {
    if (c.startsWith(dir) && existsSync(c) && statSync(c).isFile()) { res.writeHead(200, { "Content-Type": MIME[extname(c)] || "application/octet-stream" }); return res.end(readFileSync(c)); }
  }
  res.writeHead(404); res.end("nf");
}).listen(3199, "127.0.0.1");
const base = "http://127.0.0.1:3199";
const edge = process.env.BROWSER_EXE || "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe";
const port = 9333 + Math.floor(Math.random() * 500);
const proc = spawn(edge, ["--headless=new", "--disable-gpu", `--remote-debugging-port=${port}`, `--user-data-dir=${mkdtempSync(join(tmpdir(), "rs_snap_"))}`, "--window-size=1366,900", "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function getWs() { for (let i = 0; i < 60; i++) { try { const l = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json(); const p = l.find((x) => x.type === "page"); if (p) return p.webSocketDebuggerUrl; } catch {} await sleep(250); } throw new Error("no browser"); }
const ws = new WebSocket(await getWs()); await new Promise((r) => (ws.onopen = r));
let id = 0; const pend = new Map(); ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pend.has(d.id)) { pend.get(d.id)(d); pend.delete(d.id); } };
const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pend.set(i, (d) => (d.error ? rej(new Error(JSON.stringify(d.error))) : res(d.result))); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async (e) => (await send("Runtime.evaluate", { expression: e, awaitPromise: true, returnByValue: true })).result.value;
const text = () => ev("document.body.innerText");
let failed = 0; const check = (n, ok) => { console.log(ok ? "  ok  " : "  FAIL", n); if (!ok) failed++; };
async function waitText(t, ms = 8000) { const end = Date.now() + ms; while (Date.now() < end) { if ((await text()).includes(t)) return true; await sleep(250); } return false; }
await send("Page.enable");
try {
  await send("Page.navigate", { url: base + "/" }); await sleep(1500);
  check("banner says snapshot mode, no backend", await waitText("Snapshot mode: no backend is running"));
  check("overview lists the stored analyses", await waitText("ST-BUG001") && (await text()).includes("STORED RESULT"));
  check("pipeline renders from the snapshot", (await ev("document.querySelectorAll('[data-stage]').length")) === 12);
  await send("Page.navigate", { url: base + "/analyses/ST-BUG001/replay" }); await sleep(2000);
  { const t = await text(); check("snapshot replay viewer shows the recorded session and stored fingerprint, no backend", (await ev("document.querySelectorAll('[data-testid=timeline] li').length")) === 9 && t.includes("REPRODUCED") && t.includes("STORED RESULT")); }
  await send("Page.navigate", { url: base + "/analyses/ST-BUG001/workflow" }); await sleep(3500);
  { const t = await text(); check("snapshot workflow graph renders from the file, no backend", (await ev("document.querySelectorAll('[data-testid=wf-graph] [data-node]').length")) === 9 && t.includes("COMPUTED NOW")); }
  await send("Page.navigate", { url: base + "/analyses/ST-BUG001" }); await sleep(1500);
  check("stored analysis opens with stage rows and artifact hashes", await waitText("REPRODUCED") && /sha256 [0-9a-f]{12}/.test(await text()));
  check("no live badge in the stored analysis content", !(await ev("document.querySelector('#main').innerText")).includes("LIVE RUN"));
  await send("Page.navigate", { url: base + "/new" }); await sleep(1500);
  await send("DOM.enable"); const doc = await send("DOM.getDocument", { depth: 0 }); const n = await send("DOM.querySelector", { nodeId: doc.root.nodeId, selector: "[data-testid=har-input]" });
  await send("DOM.setFileInputFiles", { nodeId: n.nodeId, files: [join(root, "..", "apps/backend/tests/fixtures/har/demoshop_coupon_benchmark.har")] });
  check("uploading is refused: read-only", await waitText("Snapshot mode is read-only"));
  check("Start Analysis is disabled", await ev("[...document.querySelectorAll('button')].find(b=>b.textContent.includes('Start Analysis')).disabled"));
  await send("Page.navigate", { url: base + "/settings" }); await sleep(1500);
  check("settings do not claim anything about the environment", await waitText("not inspected (snapshot)"));
  await send("Page.navigate", { url: base + "/research" }); await sleep(1500);
  check("research status present", await waitText("paper/CLAIMS_TO_EVIDENCE.md"));
  for (const [slug, needle, name] of [["algorithms", "Necessity Map", "algorithms"], ["tests", "Generation is not validation", "tests"], ["localization", "Ties are not answers", "localization"], ["repair", "Repair is deferred", "repair"], ["delivery", "DRY-RUN / MOCK", "delivery"], ["report", "Evidence references", "report"]]) {
    await send("Page.navigate", { url: base + `/analyses/ST-BUG001/${slug}` }); await sleep(3000);
    check(`snapshot ${name} screen renders from files, no backend`, (await text()).includes(needle));
  }
  await send("Page.navigate", { url: base + "/analyses/ST-BUG001/algorithms" }); await sleep(3500);
  check("snapshot algorithms embeds the recorded trace player", (await ev("!!document.querySelector('[data-testid=player]')")));
  await send("Page.navigate", { url: base + "/lab" }); await sleep(3500);
  check("snapshot lab shows the comparison and a playable trace", (await text()).includes("Algorithm comparison") && (await ev("!!document.querySelector('[data-testid=player]')")));
  await ev("[...document.querySelectorAll('button')].find(b=>b.getAttribute('aria-label')==='Step forward').click()"); await sleep(300);
  check("snapshot trace steps without a backend", (await text()).includes("candidate 2 of 12"));
  check("snapshot has no download link to a missing API", !(await ev("!!document.querySelector('a[href*=\"127.0.0.1:8100\"]')")));
} catch (e) { failed++; console.error(e); }
ws.close(); proc.kill(); srv.close();
console.log(failed ? `${failed} failed` : "snapshot checks passed"); process.exit(failed ? 1 : 0);
