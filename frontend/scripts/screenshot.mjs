// Screenshots of the running dashboard in light and dark mode, for design review.
// Usage: node scripts/screenshot.mjs [url] [out-dir]
import { chromium } from "@playwright/test";

const url = process.argv[2] ?? "http://127.0.0.1:8080";
const out = process.argv[3] ?? "../docs/design/screenshots";
const browser = await chromium.launch();
for (const theme of ["light", "dark"]) {
  for (const [name, width] of [["desktop", 1440], ["phone", 390]]) {
    const page = await browser.newPage({ viewport: { width, height: 900 }, colorScheme: theme });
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
  await page.goto(`${url}/#maintenance`);
  await page.getByRole("heading", { name: "Spare parts" }).waitFor();
  await page.waitForTimeout(3000);
  await page.screenshot({ path: `${out}/maintenance-${theme}-desktop.png`, fullPage: true });
  await page.close();
}

// The assistant view (shows the "not configured" hint when no API key is set)
for (const theme of ["light", "dark"]) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: theme });
  await page.goto(`${url}/#assistant`);
  await page.getByRole("button", { name: /current status of Motor 3/ }).click();
  await page.waitForTimeout(theme === "light" ? 8000 : 1500);
  await page.screenshot({ path: `${out}/assistant-${theme}-desktop.png`, fullPage: true });
  await page.close();
}
await browser.close();
console.log(`saved to ${out}`);
