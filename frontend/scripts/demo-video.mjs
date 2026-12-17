// Records the demo video from the live stack (make up first).
// Usage: node scripts/demo-video.mjs [url] [out-dir]
//
// It drives the real dashboard with Playwright and records the browser. Captions, title cards
// and a visible mouse cursor are drawn as an overlay inside the page, so the video needs no
// editing. Long waits (the model noticing a fault, the assistant thinking) are written to
// skips.json so make-demo-video.sh can cut them out. Nothing in the app is faked: the fault is
// injected into the simulator and everything after it is the real pipeline reacting.
/* global document, window, addEventListener, setTimeout */ // the overlay code runs in the browser
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";

import { chromium } from "@playwright/test";

const env = Object.fromEntries(
  readFileSync(new URL("../../.env", import.meta.url), "utf8")
    .split("\n")
    .filter((line) => line.includes("=") && !line.startsWith("#"))
    .map((line) => [line.slice(0, line.indexOf("=")), line.slice(line.indexOf("=") + 1)]),
);
const url = process.argv[2] ?? "http://127.0.0.1:8080";
const out = process.argv[3] ?? "../docs/demo-video";
const repo = new URL("../../", import.meta.url).pathname;
const W = 1920;
const H = 1080;
const make = (...args) => execFileSync("make", ["-s", "-C", repo, ...args], { stdio: "inherit" });

// ---------- overlay drawn inside the page: caption bar, title cards, cursor ----------
const OVERLAY = () => {
  const install = () => {
    if (document.getElementById("demo-ov")) return;
    // Show the UI 25 % larger so the text is readable in a 1080p video on a laptop screen.
    document.documentElement.style.zoom = "1.25";
    const style = document.createElement("style");
    style.textContent = `
      #demo-cap{position:fixed;left:50%;bottom:36px;transform:translateX(-50%);z-index:2147483646;
        max-width:1400px;padding:16px 28px;border-radius:14px;background:rgba(15,23,42,.92);color:#fff;
        font:500 26px/1.4 system-ui,sans-serif;text-align:center;box-shadow:0 10px 30px rgba(0,0,0,.35);
        transition:opacity .35s;opacity:0;pointer-events:none}
      #demo-cap b{color:#7dd3fc;font-weight:650}
      #demo-card{position:fixed;inset:0;z-index:2147483645;display:none;align-items:center;justify-content:center;
        background:radial-gradient(1200px 700px at 30% 20%,#1e3a5f,#0b1220);color:#e2e8f0;
        font:400 28px/1.5 system-ui,sans-serif}
      #demo-card .in{max-width:1500px;padding:0 80px}
      #demo-card h1{font-size:72px;font-weight:750;color:#fff;margin:0 0 12px;letter-spacing:-1px}
      #demo-card h2{font-size:46px;font-weight:700;color:#fff;margin:0 0 28px}
      #demo-card .sub{font-size:32px;color:#93c5fd;margin-bottom:36px}
      #demo-card ul{margin:0;padding-left:34px} #demo-card li{margin:10px 0}
      #demo-card code{background:rgba(255,255,255,.1);padding:2px 10px;border-radius:6px;font-size:.9em}
      #demo-card img{max-width:100%;max-height:640px;border-radius:12px;display:block;margin:0 auto 20px}
      #demo-card .flow{display:flex;align-items:center;gap:14px;flex-wrap:wrap;font-size:24px}
      #demo-card .box{background:rgba(255,255,255,.08);border:1px solid rgba(147,197,253,.4);border-radius:12px;padding:12px 18px}
      #demo-card .arr{color:#7dd3fc;font-size:30px}
      #demo-cur{position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;width:28px;height:28px;
        transform:translate(-100px,-100px);transition:transform .02s linear}
      #demo-cur .ring{position:absolute;left:-14px;top:-14px;width:28px;height:28px;border-radius:50%;
        border:3px solid #38bdf8;opacity:0}
      #demo-cur.click .ring{animation:demoRing .5s ease-out}
      @keyframes demoRing{from{opacity:1;transform:scale(.4)}to{opacity:0;transform:scale(2)}}`;
    document.head.appendChild(style);
    const ov = document.createElement("div");
    ov.id = "demo-ov";
    ov.innerHTML = `<div id="demo-cap"></div><div id="demo-card"><div class="in"></div></div>
      <div id="demo-cur"><div class="ring"></div><svg width="28" height="28" viewBox="0 0 28 28">
      <path d="M3 2l20 11-9 2-4 9z" fill="#fff" stroke="#0f172a" stroke-width="2" stroke-linejoin="round"/></svg></div>`;
    document.body.appendChild(ov);
    const cur = document.getElementById("demo-cur");
    addEventListener("mousemove", (e) => { cur.style.transform = `translate(${e.clientX - 3}px,${e.clientY - 2}px)`; }, true);
    addEventListener("mousedown", () => { cur.classList.remove("click"); void cur.offsetWidth; cur.classList.add("click"); }, true);
  };
  window.__demo = {
    caption(html) {
      install();
      const c = document.getElementById("demo-cap");
      if (!html) { c.style.opacity = "0"; return; }
      c.innerHTML = html;
      c.style.opacity = "1";
    },
    card(html) {
      install();
      const c = document.getElementById("demo-card");
      c.style.display = html ? "flex" : "none";
      if (html) c.firstElementChild.innerHTML = html;
    },
  };
  if (document.readyState === "loading") addEventListener("DOMContentLoaded", install);
  else install();
};

// ---------- helpers ----------
const t0 = Date.now();
const now = () => (Date.now() - t0) / 1000;
const skips = []; // [start, end] seconds of dead time to cut from the video
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let page;
const caption = (html, ms = 0) => page.evaluate((h) => window.__demo.caption(h), html).then(() => sleep(ms));
const card = (html, ms = 0) => page.evaluate((h) => window.__demo.card(h), html).then(() => sleep(ms));

async function moveTo(x, y, steps = 28) {
  await page.mouse.move(x, y, { steps });
}
async function click(locator, pause = 700) {
  await locator.scrollIntoViewIfNeeded();
  const b = await locator.boundingBox();
  await moveTo(b.x + b.width / 2, b.y + b.height / 2);
  await sleep(250);
  await page.mouse.down();
  await page.mouse.up();
  await sleep(pause);
}
async function type(locator, text) {
  await click(locator, 200);
  await locator.pressSequentially(text, { delay: 45 });
}
// Waits for a promise; if the wait is long, the middle of it is marked for cutting.
async function waitCut(promise, keep = 2.5) {
  const start = now();
  await promise;
  const end = now();
  if (end - start > 2 * keep + 1) skips.push([start + keep, end - keep]);
}
async function scrollTo(locator) {
  await locator.evaluate((el) => el.scrollIntoView({ behavior: "smooth", block: "center" }));
  await sleep(900);
}

// ---------- the story ----------
mkdirSync(out, { recursive: true });
console.log("Clearing any earlier faults so every motor starts healthy…");
for (const m of ["motor-1", "motor-2", "motor-3"]) {
  try { make("repair", `MOTOR=${m}`); } catch { /* no fault on that motor */ }
}

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: W, height: H },
  colorScheme: "light",
  // The dashboard's Content Security Policy (correctly) blocks injected styles; the recording
  // turns it off for its own overlay only. The app and its headers are unchanged.
  bypassCSP: true,
  recordVideo: { dir: out, size: { width: W, height: H } },
});
await context.addInitScript(OVERLAY);
page = await context.newPage();
await page.goto(url);
await page.getByLabel("Username").waitFor();

// 1. Title and architecture
await card(`<h1>IIoT Data Hub</h1>
  <div class="sub">Edge protocols · predictive maintenance · agentic AI · vision quality</div>
  <ul><li>Simulated factory motors speak <b>MQTT, Modbus TCP and OPC UA</b></li>
  <li>ML predicts the fault, its severity and the time to failure</li>
  <li>An AI assistant answers questions and drafts work orders a person approves</li>
  <li>A vision model checks every product photo</li></ul>`, 7000);
await card(`<h2>How the data flows</h2>
  <div class="flow"><span class="box">3 motor simulators<br><small>MQTT · Modbus · OPC UA</small></span><span class="arr">→</span>
  <span class="box">Edge Device Layer<br><small>one data format</small></span><span class="arr">→</span>
  <span class="box">Feature Service<br><small>windows, FFT, RMS</small></span><span class="arr">→</span>
  <span class="box">ML Service<br><small>fault · severity · RUL · health</small></span></div>
  <div class="flow" style="margin-top:22px"><span class="box">InfluxDB 3</span><span class="arr">↔</span>
  <span class="box">API Gateway<br><small>login, roles, live stream</small></span><span class="arr">→</span>
  <span class="box">Dashboard</span><span class="box">AI agent + MCP tools</span><span class="box">CMMS (tickets, parts)</span><span class="box">Vision service</span></div>
  <p style="margin-top:34px;font-size:24px;color:#94a3b8">12 containers, started with one command: <code>make up</code></p>`, 9000);
await card(null);

// 2. Sign in
await caption("Every user signs in. Roles decide who can read and who can approve changes.");
await type(page.getByLabel("Username"), "maintenance");
await type(page.getByLabel("Password"), env.MAINTENANCE_PASSWORD);
await click(page.getByRole("button", { name: "Sign in" }), 300);
await page.getByRole("table").waitFor();
await sleep(2500);

// 3. Overview
await caption("Three motors, three industrial protocols. The edge layer turns them into <b>one live data stream</b>.", 4500);
await moveTo(700, 420);
await caption("Each row shows live readings, a <b>health score</b> from the ML model, and its predicted time to failure.", 5000);
const motor2 = page.getByRole("button", { name: /Motor 2/ }).first();
await click(motor2, 1500);
await scrollTo(page.locator("#detail-heading"));
await caption("Vibration is plotted against the <b>ISO 10816</b> severity zones. Motor 2 is healthy right now.", 5000);

// 4. Inject a fault
await card(`<h2>Now let's break something</h2>
  <p>We tell the simulator that Motor 2's bearing starts to wear out:</p>
  <p><code>make fault MOTOR=motor-2 FAULT=bearing_wear</code></p>
  <p style="color:#94a3b8;font-size:24px">The simulator only changes the physics. Detection, diagnosis and advice are all done by the real pipeline.</p>`, 6000);
make("fault", "MOTOR=motor-2", "FAULT=bearing_wear", "RAMP=180");
// If anything below fails, don't leave the plant broken: repair motor 2 on the way out.
let repaired = false;
process.on("exit", () => {
  if (!repaired) make("repair", "MOTOR=motor-2");
});
await card(null);
await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));

// 5. While the bearing degrades: product quality
await caption("While the bearing wears, a look at product quality…", 2500);
await click(page.getByRole("link", { name: "Quality" }), 1200);
await page.getByRole("heading", { name: "Defect mix" }).waitFor();
await caption("Every finished part is photographed and checked by the <b>vision service</b>.", 4000);
const failed = page.locator('.thumb[data-verdict="fail"]').first();
if (await failed.count()) {
  await click(failed, 1500);
  await caption("Failed parts show <b>where</b> the defect is: a scratch, a spot or a crack.", 5000);
}
await caption(null);
const heatmaps = `${repo}docs/design/screenshots/vision-visa-pcb-heatmaps.png`;
if (existsSync(heatmaps)) {
  await card(`<img src="data:image/png;base64,${readFileSync(heatmaps).toString("base64")}">
  <p style="text-align:center;font-size:24px">Benchmarked on <b>real photos</b>: PatchCore on VisA circuit boards, mean image AUROC <b>0.969</b>; MVTec AD up to 0.999.</p>`, 7000);
  await card(null);
}

// 6. Back to the motors: the model has noticed
await click(page.getByRole("link", { name: "Overview" }), 800);
await click(page.getByRole("button", { name: /Motor 2/ }).first(), 600);
await caption("Back on the overview, waiting for the model to notice…");
await waitCut(page.getByText("Bearing wear").first().waitFor({ timeout: 300_000 }));
await sleep(1500);
await caption("The model spots <b>bearing wear</b> early: status <b>Watch</b>, and a <b>time to failure</b> appears.", 5500);
await caption("As the bearing gets worse…");
const motor2Status = page.locator("tr", { has: page.getByRole("button", { name: /Motor 2/ }) }).locator(".status");
await waitCut(motor2Status.and(page.locator('[data-status="critical"]')).waitFor({ timeout: 300_000 }));
await sleep(1200);
await caption("…health falls and the status turns to <b>Act now</b>.", 5000);
await scrollTo(page.getByText("Why the model thinks so"));
await caption("It also explains <b>why</b>: the measurements that pushed the score the most.", 5500);
await scrollTo(page.locator("#detail-heading"));
await caption("Vibration has climbed into the warning zones.", 4000);

// 7. Prescription
await click(page.getByRole("link", { name: "Maintenance" }), 1200);
await page.getByRole("heading", { name: "Spare parts" }).waitFor();
await sleep(1500);
await caption("A rule-based <b>prescription</b>: urgency, steps, downtime, and the parts it needs.", 5500);
await scrollTo(page.locator("#parts-heading"));
await caption("Spare parts come from the mock CMMS, with live stock levels.", 4000);
await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));

// 8. The assistant (SKIP_ASSISTANT=1 for a test run without an API key)
if (!process.env.SKIP_ASSISTANT) {
await click(page.getByRole("link", { name: "Assistant" }), 1000);
await caption("The AI assistant answers from <b>live data</b>, using read-only tools over MCP.", 3500);
const log = page.locator('[role="log"]');
const answers = page.locator('.chat-msg[data-role="assistant"]');
await click(page.getByRole("button", { name: /Which motor needs attention/ }), 400);
await caption("Asking: which motor needs attention, and why?");
await waitCut(log.and(page.locator('[aria-busy="false"]')).waitFor({ timeout: 120_000 }));
await sleep(800);
await scrollTo(answers.last());
await caption("It names Motor 2, quotes live numbers, and shows <b>which tools</b> it called.", 9000);
await type(page.getByPlaceholder(/Why is Motor 2 flagged/), "Please create a maintenance ticket for it.");
await click(page.getByRole("button", { name: "Ask" }), 400);
await caption("Asking it to create a ticket…");
await waitCut(page.getByRole("button", { name: "Approve" }).first().waitFor({ timeout: 120_000 }));
await sleep(800);
await scrollTo(page.getByRole("button", { name: "Approve" }).first());
await caption("The agent can only <b>propose</b> a change. Nothing is written until a person approves.", 6000);
await click(page.getByRole("button", { name: "Approve" }).first(), 2000);
await caption("Approved. The approval is logged with the user's name in the audit log.", 4000);

}

// 9. The ticket exists
await click(page.getByRole("link", { name: "Maintenance" }), 1200);
await scrollTo(page.locator("#tickets-heading"));
await caption("The ticket is now in the CMMS, with its parts reserved.", 5000);

// 10. Repair
await caption("The technician replaces the bearing…", 1500);
make("repair", "MOTOR=motor-2");
repaired = true;
await click(page.getByRole("link", { name: "Overview" }), 600);
await click(page.getByRole("button", { name: /Motor 2/ }).first(), 600);
const motor2Row = page.locator("tr", { has: page.getByRole("button", { name: /Motor 2/ }) });
await caption("The technician replaces the bearing…");
await waitCut(motor2Row.locator('.status[data-status="healthy"]').waitFor({ timeout: 300_000 }));
await caption("…and Motor 2 goes back to healthy.", 4000);
await caption(null);

// 11. Engineering
await card(`<h2>How it is built</h2><ul>
  <li><b>Tests at every level</b>: unit, contract, integration against the running stack, LLM evals</li>
  <li><b>CI</b>: lint, strict type checks, tests, container builds, vulnerability and secret scans, SBOM</li>
  <li><b>Security</b>: login with roles, per-service MQTT logins with ACLs, agent guardrails and audit log, threat model</li>
  <li><b>Models checked on real data</b>: NASA C-MAPSS turbofan RUL (RMSE 11.3 on FD001), VisA and MVTec photos</li>
  <li><b>18 architecture decision records</b>, runbooks and a demo script</li></ul>`, 10000);
await card(`<h1>IIoT Data Hub</h1><div class="sub">github.com/Zami878/iiot-data-hub</div>
  <p>Run it yourself: <code>git clone … && make up</code></p>`, 5000);

const videoPath = await page.video().path();
await context.close();
await browser.close();
writeFileSync(`${out}/skips.json`, JSON.stringify({ video: videoPath, skips }, null, 2));
console.log(`raw video: ${videoPath}\nskips: ${JSON.stringify(skips)}`);
