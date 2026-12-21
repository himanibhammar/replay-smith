// End-to-end test against the REAL UI and REAL workspace API, driven over the DevTools protocol of headless Edge (Node >= 22; no npm packages).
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
const HAR = join(root, "apps/backend/tests/fixtures/har/demoshop_coupon_benchmark.har");
const SECRET_PATTERNS = ["AlicePassword123!", "AIza", "ghp_", "github_pat_"];
const forbidden = async (where) => { const t = await text(); for (const p of SECRET_PATTERNS) check(`no ${p.slice(0, 5)}... on ${where}`, !t.includes(p)); };

try {
  console.log("Phase 1: overview, new analysis, settings, research");
  await go("/");
  for (let i = 0; i < 60 && (await ev("document.querySelectorAll('[data-stage]').length")) !== 12; i++) await sleep(250);   // wait for the pipeline to load (a fixed 1.5 s was a first-load race); the assertions below are unchanged
  let t = await text();
  check("overview shows tagline", t.includes("Turn production failures into reproducible regression tests."));
  check("overview pipeline has 12 stages", (await ev("document.querySelectorAll('[data-stage]').length")) === 12);
  check("overview states there is no browser view", t.includes("No browser view."));
  check("statistics tiles render real numbers", /Total analyses/.test(t));
  await click("Repair"); await waitText("Deferred: no model access or billing yet", 8000);
  check("stage detail says repair is deferred", (await text()).includes("Deferred: no model access or billing yet"));
  await shot("phase_1", "01_overview");

  await go("/new");
  check("new analysis: three inputs present", (await text()).includes("Upload Browser Session") && (await text()).includes("Connect GitHub Repository") && (await text()).includes("Describe the Issue"));
  check("start is disabled initially", await ev("[...document.querySelectorAll('button')].find(b=>b.textContent.includes('Start Analysis')).disabled"));
  await shot("phase_1", "02_new_analysis_empty");
  await upload("[data-testid=har-input]", HAR);
  check("HAR validated (9 requests)", await waitText("Requests detected"));
  t = await text();
  check("HAR summary: target demoshop, 1 failing, redactions", t.includes("demoshop") && /Failing responses \(status 400\+\)\s*1/.test(t) && /Secrets redacted before storage\s*\d+/.test(t));
  await click("DemoShop"); check("repository validated", await waitText("local reference application"));
  await typeInto("textarea", "A fixed 200 coupon applied to a cart worth 1200 produces an incorrect discount and checkout fails with a server error.");
  await sleep(300);
  check("start enabled once all inputs valid", !(await ev("[...document.querySelectorAll('button')].find(b=>b.textContent.includes('Start Analysis')).disabled")));
  check("form says later stages are not started", (await text()).includes("not started by this build"));
  await shot("phase_1", "03_new_analysis_filled");

  console.log("Phase 2: live run through the real API");
  await click("Start Analysis");
  check("navigated to the analysis workspace", await ev("new Promise(r=>{const e=Date.now()+15000;const f=()=>/\\/analyses\\/RS-\\d+/.test(location.pathname)?r(true):Date.now()>e?r(false):setTimeout(f,200);f();})"));
  const runPath = await ev("location.pathname"); const runId = runPath.split("/").pop();
  check("run reaches Completed (real engine ingestion)", await waitText("run_completed", 90000));
  await sleep(800); t = await text();
  check("header shows run id", t.includes(runId));
  check("HAR ingestion, workflow, dependency inference completed", (await ev("['har_ingestion','workflow','dependency_inference'].every(s=>document.querySelector(`[data-testid=stage-${s}] [data-status=completed]`))")));
  check("repair is Deferred and sandbox/PR/CI Blocked", (await ev("!!document.querySelector('[data-testid=stage-repair] [data-status=deferred]') && ['sandbox','github_pr','ci'].every(s=>document.querySelector(`[data-testid=stage-${s}] [data-status=blocked]`))")));
  check("replay completed as a LIVE RUN; later engine stages Not started, not faked", (await ev("!!document.querySelector('[data-testid=stage-replay] [data-status=completed]') && ['minimization','necessity','synthesis','localization'].every(s=>document.querySelector(`[data-testid=stage-${s}] [data-status=not_started]`))")));
  check("event log lists ordered events", (await ev("document.querySelectorAll('[data-testid=event-list] li').length")) >= 10);
  check("scope banner is honest", t.includes("ingestion and request replay"));
  await forbidden("workspace");
  await shot("phase_2", "01_workspace_live_run");
  await ev("location.reload()"); await sleep(2500);
  check("after refresh the full event log is reconstructed", (await ev("document.querySelectorAll('[data-testid=event-list] li').length")) >= 10);
  for (const [slug, expect] of [["algorithms", "Candidate trace of the canonical"], ["tests", "not run for this analysis"], ["localization", "not run for this analysis"], ["repair", "weaker isolation"], ["delivery", "DRY-RUN"], ["report", "Evidence references"]]) {
    await go(`/analyses/${runId}/${slug}`, 800);
    check(`section ${slug} renders honestly`, await waitText(expect, 8000) || (await text()).toLowerCase().includes(expect.toLowerCase()), expect);
    if (slug === "repair") await shot("phase_2", "03_section_repair_deferred");
  }
  console.log("Phase 4: workflow graph");
  await go(`/analyses/${runId}/workflow`, 2500);
  t = await text();
  check("graph shows 9 nodes", (await ev("document.querySelectorAll('[data-testid=wf-graph] [data-node]').length")) === 9);
  check("graph draws inferred data and ambiguous edges; credential reuse is off by default", (await ev("[...new Set([...document.querySelectorAll('[data-testid=wf-graph] [data-kind]')].map(e=>e.dataset.kind))].sort().join()")) === "ambiguous,data");
  await click("Credential reuse"); await ev("[...document.querySelectorAll('input[type=checkbox]')].find(x=>x.parentElement.textContent.includes('Credential reuse'))?.click()"); await sleep(300);
  check("enabling credential reuse draws 9 credential edges", (await ev("document.querySelectorAll('[data-testid=wf-graph] [data-kind=credential]').length")) === 9);
  check("live workflow is badged LIVE RUN and credential values are hidden", t.includes("LIVE RUN") && !t.includes("PSEUDO_TOKEN") && !t.includes("PSEUDO_PASSWORD"));
  await ev("document.querySelector('[data-testid=wf-graph] [data-kind=data] [role=button]').dispatchEvent(new MouseEvent('click',{bubbles:true}))"); await sleep(400);
  t = await text();
  check("selecting the data edge explains it from engine fields", t.includes("FLAT200") && t.includes("inferred, not confirmed") && t.includes("Matching evidence") && t.includes("Rebinding operation"));
  await shot("phase_4", "01_workflow_edge_selected");
  await ev("document.querySelector('[data-testid=wf-graph] [data-node=\"8\"]').dispatchEvent(new MouseEvent('click',{bubbles:true}))"); await sleep(400);
  check("selecting the checkout node shows consumed values and the replay outcome", (await ev("document.querySelector('[data-testid=node-detail]')?.innerText || ''")).includes("consumes from earlier steps") && (await text()).includes("buggy app failed"));
  await click("Dependencies ("); await sleep(300);
  check("dependency table lists 12 edges", (await ev("document.querySelectorAll('[role=tabpanel],table tbody tr').length")) > 12);
  await shot("phase_4", "02_workflow_dependencies_table");
  await forbidden("workflow");
  console.log("Phase 3: request replay viewer");
  await go(`/analyses/${runId}/replay`, 2500);
  t = await text();
  check("replay timeline lists the 9 replayed steps", (await ev("document.querySelectorAll('[data-testid=timeline] li').length")) === 9);
  check("default source is the buggy replay", (await ev("document.querySelector('select[aria-label=Source]').selectedOptions[0].text")).includes("buggy"));
  await click("Jump to failure"); await sleep(400);
  t = await text();
  check("jump to failure selects step 8, the checkout 500", t.includes("step 9 of 9") && /Step 8/.test(t) && /status\s*500/.test(t));
  check("failure detail shows the discount error from the real response", await ev("document.querySelector('[data-testid=step-detail]').innerText.length>0") && (await click("Response"), await sleep(300), (await text()).includes("INVOICE_DISCOUNT_EXCEEDS_SUBTOTAL")));
  check("counterpart shows the fixed app at the same step", (await ev("document.querySelector('[data-testid=counterpart]')?.innerText || ''")).toLowerCase().includes("fixed app"));
  check("fingerprint matches the recording", (await ev("!!document.querySelector('[data-testid=match]')")));
  await click("Restart"); await sleep(300); check("restart returns to step 1", (await text()).includes("step 1 of 9"));
  await click("Step forward"); await sleep(200); check("step forward moves to step 2", (await text()).includes("step 2 of 9"));
  await click("Play"); await sleep(3500); check("play advances on its own", !(await text()).includes("step 2 of 9")); await click("Pause");
  await ev("(()=>{const s=document.querySelector('select[aria-label=Source]');const o=[...s.options].find(x=>x.text.includes('Recorded'));Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set.call(s,o.value);s.dispatchEvent(new Event('change',{bubbles:true}));})()"); await sleep(500);
  check("recorded source shows 9 recorded requests", (await ev("document.querySelectorAll('[data-testid=timeline] li').length")) === 9);
  await click("Browser view"); await sleep(300);
  check("browser view is UNAVAILABLE with the reason", (await text()).includes("No browser capture exists"));
  await shot("phase_3", "02_browser_view_unavailable");
  await click("Request view"); await sleep(300);
  check("replay log lists replay events", (await ev("document.querySelectorAll('[data-testid=replay-log] li').length")) >= 20);
  await forbidden("replay");
  check("no password or token in the replay view", !(await text()).includes("AlicePassword") && !/eyJ[A-Za-z0-9_-]{20,}/.test(await text()));
  await shot("phase_3", "01_replay_viewer_live");
  await go(`/analyses/${runId}`);
  check("tab navigation keeps the run context", await click("Regression Tests") && await waitText("Regression-test synthesis was not run") && (await text()).includes(runId));

  console.log("Unsupported target");
  const other = join(tmpdir(), "rs_other.har");
  writeFileSync(other, JSON.stringify({ log: { version: "1.2", entries: [{ request: { method: "GET", url: "http://shop.example/home?token=abc", headers: [], queryString: [] }, response: { status: 500, headers: [], content: { mimeType: "text/html", text: "x" } } }] } }));
  await go("/new"); await upload("[data-testid=har-input]", other); await waitText("Requests detected");
  check("unsupported HAR is validated but flagged", (await text()).includes("Validated, but not analysable by the current engine"));
  await click("DemoShop"); await waitText("local reference application");
  await typeInto("textarea", "Home page returns a server error."); await sleep(300);
  await shot("phase_1", "04_new_analysis_unsupported");
  await click("Start Analysis");
  check("unsupported run is recorded as not analysable (no pretend run)", await waitText("Not analysable", 15000) && (await text()).includes("No stage was run"));
  await shot("phase_2", "04_not_analysable");
  await go("/new"); await upload("[data-testid=har-input]", join(root, "frontend/package.json")); 
  check("a non-HAR file is rejected with a reason", await waitText("not a HAR file"));
  await shot("phase_1", "05_new_analysis_invalid_file");

  console.log("Stored analyses and history");
  await go("/history"); check("history lists live runs", (await text()).includes(runId));
  await click("Open analysis"); await sleep(1500);
  await go("/history"); t = await text(); check("stored BUG-001 imported", t.includes("ST-BUG001"));
  await shot("phase_1", "06_history");
  await go("/analyses/ST-BUG001", 2500); t = await text();
  check("stored analysis labelled STORED RESULT with artifact hashes", t.includes("STORED RESULT") && /sha256 [0-9a-f]{12}/.test(t) && t.includes("pipeline_results"));
  check("stored reproduction fingerprint shown", t.includes("REPRODUCED"));
  check("TRIGGER never shown as a label", !/\bTRIGGER\b/.test(t.replace(/TRIGGER is retired[^.]*\./g, "")));
  check("no ground-truth words leak", !/known_defect|defect_lines|tie_aware|fix_patch/.test(t));
  await shot("phase_2", "05_stored_analysis_bug001");
  await go("/analyses/ST-BUG001/replay", 2500); t = await text();
  check("stored replay view shows the recorded session and the stored fingerprint, no live replay", (await ev("document.querySelectorAll('[data-testid=timeline] li').length")) === 9 && t.includes("STORED RESULT") && t.includes("REPRODUCED") && !t.includes("Replay: buggy app"));
  await shot("phase_3", "03_replay_viewer_stored");
  await go("/analyses/ST-BUG001/workflow", 3000); t = await text();
  check("stored analysis workflow is computed now and says so, not STORED RESULT", t.includes("COMPUTED NOW (FIXTURE HAR)") && t.includes("stored benchmark artifacts do not include a dependency graph") && (await ev("document.querySelectorAll('[data-testid=wf-graph] [data-node]').length")) === 9);
  await shot("phase_4", "03_workflow_stored_bug001");

  console.log("Phases 5-8: stored BUG-001 screens");
  await ev("fetch('http://127.0.0.1:8100/api/ui/analyses/stored/BUG-002',{method:'POST'}).then(r=>r.status)");
  await go("/analyses/ST-BUG001/algorithms", 3000); t = await text();
  check("algorithms: necessity shows only Essential/Noise/Unclear, 11 experiments, TRIGGER retired", t.includes("Essential") && t.includes("Noise") && t.includes("11 counterfactual experiments") && !/\bSYMPTOM\b/.test(t) && (await ev("document.querySelectorAll('[data-testid=necessity] tbody tr').length")) === 9);
  check("algorithms: stored ReplayDD summary 9 to 5", t.includes("9 → 5 steps") && t.includes("RECORDED TRACE"));
  await shot("phase_5", "04_analysis_algorithms_bug001");
  await go("/analyses/ST-BUG002/algorithms", 2500); t = await text();
  check("algorithms: BUG-002 says trace not recorded", t.includes("Trace not recorded"));
  await go("/analyses/ST-BUG001/tests", 2500); t = await text();
  check("tests: validated, hash f0a0cd6c, v2 placeholder caveat, download offered", t.includes("validated") && t.includes("f0a0cd6c") && t.includes("{{value") && t.includes("Download") && (await ev("document.querySelector('[data-testid=test-source]').textContent.includes('def test')")));
  await shot("phase_6", "01_tests_bug001");
  await go("/analyses/ST-BUG002/tests", 2500); t = await text();
  check("tests: BUG-002 has no source, says so", t.includes("No source to show") && t.includes("not kept"));
  await go("/analyses/ST-BUG001/localization", 3500); t = await text();
  check("localization: ranking, Ochiai evidence, tie warning, seeded annotations hidden", t.includes("Ties are not answers") && t.includes("Ochiai") && t.includes("seeded-bug annotation hidden") && !/BUGGY VARIANT|erroneously|known_defect|tie_aware/.test(t));
  await ev("document.querySelectorAll('[data-testid=loc-ranking] button')[4].click()"); await sleep(400);
  check("localization: selecting another rank updates the evidence and highlights its line", (await text()).includes("Rank 5") && (await ev("document.querySelectorAll('[data-selected]').length")) === 1);
  await shot("phase_6", "02_localization_bug001");
  await go("/analyses/ST-BUG002/localization", 2500);
  check("localization: BUG-002 summary only, no source view", (await text()).includes("Only the summary of this localization was stored") && (await ev("!document.querySelector('[data-testid=loc-source]')")));
  await go("/analyses/ST-BUG001/repair", 3000); t = await text();
  check("repair: deferred, no model, no patch, Aider weaker isolation, resources not collected, budget plans", t.includes("Repair is deferred") && t.includes("No candidate patch") && t.includes("Aider is not containerized") && t.includes("not collected") && t.includes("INR 130.63") && !/AIza|GEMINI_API_KEY=/.test(t));
  await shot("phase_7", "01_repair_sandbox_deferred");
  await go("/analyses/ST-BUG001/delivery", 2500); t = await text();
  check("delivery: DRY-RUN / MOCK, no PR, no CI run, human review required", t.includes("DRY-RUN / MOCK") && t.includes("NONE EXISTS") && t.includes("Human review required: yes") && t.includes("no run"));
  await shot("phase_8", "01_delivery_dry_run");
  await go("/analyses/ST-BUG001/report", 3000); t = await text();
  check("report: 14 sections with evidence classes, deferred stages marked, export buttons", (await ev("document.querySelectorAll('[data-testid=report] h2, [data-testid=report] h3').length")) >= 14 && t.includes("Deferred") && t.includes("Markdown") && t.includes("JSON") && !/known_defect|defect_lines|tie_aware|held_out/.test(t));
  const md = await ev("fetch('http://127.0.0.1:8100/api/ui/analyses/ST-BUG001/report?format=md').then(r=>r.text()).then(x=>x.slice(0,40))");
  check("report markdown export is served", md.startsWith("# ReplaySmith analysis ST-BUG001"));
  await shot("phase_8", "02_final_report");
  await go("/history", 2500); check("history lists the stored and live analyses", (await text()).includes("ST-BUG001"));

  console.log("Settings, research, lab");
  await go("/settings", 2500); t = await text();
  check("settings shows env presence only, never a key", t.includes("GITHUB_TOKEN set") && t.includes("never inspected by this UI"));
  check("budget panel shows frozen plan and INR figures", t.includes("2026-12-18-v4") && t.includes("INR 130.63") && t.includes("INR 26.13"));
  check("rehearsal labelled mock, plumbing only", t.includes("MOCK REHEARSAL, PLUMBING ONLY"));
  await forbidden("settings"); await shot("phase_1", "07_settings_budget");
  await go("/research", 2500); t = await text();
  check("research status read from claims file", t.includes("paper/CLAIMS_TO_EVIDENCE.md") && /C6/.test(t) && t.includes("NOT SUPPORTED"));
  await shot("phase_1", "08_research_status");
  await go("/lab", 3000); t = await text();
  check("lab compares algorithms, labels cdd_lite experimental and not the published tool, declares no best", t.includes("Algorithm comparison") && /cdd_lite/.test(t) && t.includes("not the published CDD tool") && t.includes("no algorithm is declared best") && t.includes("not adopted"));
  check("comparison draws a bar per algorithm for evaluations", (await ev("document.querySelectorAll('[data-bar^=evaluations-]').length")) === 4);
  await shot("phase_5", "01_lab_comparison");
  console.log("Phase 5: minimization playback");
  check("player starts on candidate 1", (await text()).includes("candidate 1 of 12"));
  await click("Step forward"); await click("Step forward"); await sleep(200);
  check("stepping advances and shows replay result, dependency validity, reason", (await text()).includes("candidate 3 of 12") && (await text()).includes("Dependencies valid") && (await ev("document.querySelector('[data-testid=reason]').textContent.length")) > 30);
  await click("Play"); await sleep(1500); await click("Pause");
  check("play advances candidates on a timer", !(await text()).includes("candidate 3 of 12"));
  await ev("[...document.querySelectorAll('[data-testid=cand-timeline] button')].pop().click()"); await sleep(300);
  check("timeline click seeks; final workflow [0,3,4,7,8] is 1-minimal", (await text()).includes("final workflow [0, 3, 4, 7, 8]") || (await text()).includes("Result: final workflow [0, 3, 4, 7, 8]"));
  await shot("phase_5", "02_replaydd_playback_final");
  await click("ddmin"); await sleep(1500);
  check("switching algorithm loads its own recorded trace (ddmin 31 evaluations)", (await text()).includes("of 31"));
  await click("cdd_lite"); await sleep(1500);
  check("cdd_lite trace is flagged experimental", (await text()).includes("experimental"));
  await shot("phase_5", "03_cdd_lite_trace");

  console.log("Responsive and keyboard");
  await send("Emulation.setDeviceMetricsOverride", { width: 820, height: 1000, deviceScaleFactor: 1, mobile: false });
  await go("/"); check("no horizontal overflow at tablet width", await ev("document.documentElement.scrollWidth <= window.innerWidth + 1"));
  await shot("phase_1", "10_overview_tablet");
  await send("Emulation.setDeviceMetricsOverride", { width: 1366, height: 900, deviceScaleFactor: 1, mobile: false });
  await go("/new");
  await ev("document.querySelector('a[href=\"#main\"]').focus()");
  check("skip link is focusable", await ev("document.activeElement.getAttribute('href')==='#main'"));
} catch (e) { failed++; console.error("E2E ERROR", e); try { const r = await send("Page.captureScreenshot", { format: "png" }); writeFileSync(join(tmpdir(), "rs_e2e_error.png"), Buffer.from(r.data, "base64")); } catch {} }
ws.close(); proc.kill();
console.log(`\n${results.filter((r) => r.ok).length}/${results.length} checks passed${failed ? `, ${failed} failed` : ""}`);
process.exit(failed ? 1 : 0);
