// Screenshots of the running dashboard in light and dark mode, for design review.
// Usage: node scripts/screenshot.mjs [url] [out-dir]
import { readFileSync } from "node:fs";

import { chromium } from "@playwright/test";

// Sign in as the maintenance demo user (ADR-016); the password is read from the local .env file.
const env = Object.fromEntries(
  readFileSync(new URL("../../.env", import.meta.url), "utf8")
    .split("\n")
    .filter((line) => line.includes("=") && !line.startsWith("#"))
    .map((line) => [line.slice(0, line.indexOf("=")), line.slice(line.indexOf("=") + 1)]),
);

const url = process.argv[2] ?? "http://127.0.0.1:8080";
const out = process.argv[3] ?? "../docs/design/screenshots";
const browser = await chromium.launch();

// The sign-in page itself, before any session exists
{
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: "light" });
  await page.goto(url);
  await page.getByLabel("Username").waitFor();
  await page.screenshot({ path: `${out}/signin-light-desktop.png` });
  await page.close();
}

const context = await browser.newContext();
const login = await context.request.post(`${url}/api/v1/auth/login`, {
  data: { username: "maintenance", password: env.MAINTENANCE_PASSWORD },
});
if (!login.ok()) throw new Error(`sign-in failed: ${login.status()}`);
const cookies = await context.cookies();
for (const theme of ["light", "dark"]) {
  for (const [name, width] of [["desktop", 1440], ["phone", 390]]) {
    const page = await browser.newPage({ viewport: { width, height: 900 }, colorScheme: theme });
    await page.context().addCookies(cookies);
    await page.goto(url);
    await page.getByRole("table").waitFor();
    await page.waitForTimeout(2500); // let charts and sparklines load
    await page.screenshot({ path: `${out}/dashboard-${theme}-${name}.png`, fullPage: true });
    await page.close();
  }
}
// The quality view (camera inspections; waits until a failed part is in the recent strip)
for (const theme of ["light", "dark"]) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: theme });
  await page.context().addCookies(cookies);
  await page.goto(`${url}/#quality`);
  await page.getByRole("heading", { name: "Defect mix" }).waitFor();
  await page.waitForTimeout(2500);
  const failed = page.locator('.thumb[data-verdict="fail"]').first();
  if (await failed.count()) await failed.click();
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${out}/quality-${theme}-desktop.png`, fullPage: true });
  await page.close();
}

// The maintenance view (prescriptions appear for motors that need attention)
for (const theme of ["light", "dark"]) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: theme });
  await page.context().addCookies(cookies);
  await page.goto(`${url}/#maintenance`);
  await page.getByRole("heading", { name: "Spare parts" }).waitFor();
  await page.waitForTimeout(3000);
  await page.screenshot({ path: `${out}/maintenance-${theme}-desktop.png`, fullPage: true });
  await page.close();
}

// The alerts and edge views (Edge waits two polls so the rates are filled in)
for (const view of ["alerts", "edge"]) {
  for (const theme of ["light", "dark"]) {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: theme });
    await page.context().addCookies(cookies);
    await page.goto(`${url}/#${view}`);
    await page.getByRole("heading", { level: 1 }).waitFor();
    await page.waitForTimeout(7000);
    await page.screenshot({ path: `${out}/${view}-${theme}-desktop.png`, fullPage: true });
    await page.close();
  }
}

// The assistant view: waits for the real answer (or the "not configured" hint without a key)
for (const theme of ["light", "dark"]) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: theme });
  await page.context().addCookies(cookies);
  await page.goto(`${url}/#assistant`);
  await page.getByRole("button", { name: /current status of Motor 3/ }).click();
  await page.locator('[role="log"][aria-busy="false"] .chat-msg[data-role="assistant"]').waitFor({ timeout: 120_000 });
  await page.waitForTimeout(800);
  await page.screenshot({ path: `${out}/assistant-${theme}-desktop.png`, fullPage: true });
  await page.close();
}
await browser.close();
console.log(`saved to ${out}`);
