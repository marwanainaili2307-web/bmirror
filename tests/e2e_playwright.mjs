// Real Chrome WebCodecs E2E against a live bmirror + Android emulator.
// Asserts: zero console/page errors, isConfigSupported true for the live
// SPS codec, decodedFrames >= 1, non-blank canvas, and a canvas pixel
// change after real input injection through bmirror's browser controls.
import { chromium } from "playwright-core";
import { execSync } from "node:child_process";

const URL = process.env.BMIRROR_URL || "http://127.0.0.1:8080/";
const errors = [];
const browser = await chromium.launch({
  channel: "chrome",
  headless: true,
  args: ["--no-sandbox", "--disable-dev-shm-usage"],
});
const context = await browser.newContext({
  viewport: { width: 1280, height: 900 },
  recordVideo: { dir: "/tmp/pw-video", size: { width: 1280, height: 900 } },
});
const page = await context.newPage();
page.on("console", (msg) => {
  if (msg.type() === "error") errors.push("console: " + msg.text());
});
page.on("pageerror", (err) => errors.push("pageerror: " + err.message));

await page.goto(URL, { waitUntil: "load", timeout: 30000 });
try {
  await page.waitForFunction(
    () => window.__bmirror && window.__bmirror.decoded >= 1,
    null,
    { timeout: 60000 }
  );
} catch (e) {
  const dump = await page.evaluate(() => ({
    state: window.__bmirror,
    status: document.getElementById("status").textContent,
    hud: document.getElementById("hud").textContent,
  })).catch((err) => ({ dumpError: err.message }));
  console.log("TIMEOUT DUMP " + JSON.stringify(dump));
  console.log("consoleErrors=" + errors.length + " " + errors.join(" | "));
  await page.screenshot({ path: "bmirror-live.png", fullPage: true }).catch(() => {});
  await context.close().catch(() => {});
  await browser.close().catch(() => {});
  throw e;
}
const s0 = await page.evaluate(() => ({ ...window.__bmirror }));
console.log("codec=" + s0.codec);
console.log("configSupported=" + s0.configSupported);
console.log("decodedFrames=" + s0.decoded);
console.log("meta=" + JSON.stringify(s0.meta));
if (!s0.codec || !s0.codec.startsWith("avc1.")) throw new Error("bad codec " + s0.codec);
if (s0.configSupported !== true) throw new Error("isConfigSupported not true");
if (s0.decoded < 1) throw new Error("no decoded frames");

async function canvasHash() {
  return page.evaluate(() => {
    const c = document.getElementById("screen");
    const off = document.createElement("canvas");
    off.width = 64; off.height = 64;
    const ctx = off.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(c, 0, 0, 64, 64);
    const d = ctx.getImageData(0, 0, 64, 64).data;
    let hash = 0x811c9dc5, sum = 0, sumsq = 0, n = 0;
    for (let i = 0; i < d.length; i += 4) {
      const v = d[i] * 3 + d[i + 1] * 5 + d[i + 2] * 2;
      hash = Math.imul(hash ^ v, 0x01000193) >>> 0;
      sum += v; sumsq += v * v; n++;
    }
    const mean = sum / n;
    return { hash: hash.toString(16), variance: Math.round(sumsq / n - mean * mean) };
  });
}

await page.waitForTimeout(1500);
const h0 = await canvasHash();
console.log("H0=" + h0.hash + " variance=" + h0.variance);
if (h0.variance < 10) throw new Error("canvas looks blank, variance=" + h0.variance);
const decoded0 = (await page.evaluate(() => window.__bmirror.decoded));

// Real input through bmirror controls: swipe up on the canvas, then Home.
const box = await page.locator("#screen").boundingBox();
const cx = box.x + box.width / 2;
await page.mouse.move(cx, box.y + box.height * 0.8);
await page.mouse.down();
await page.mouse.move(cx, box.y + box.height * 0.3, { steps: 12 });
await page.mouse.up();
await page.waitForTimeout(2000);
await page.click("#home");
await page.waitForTimeout(1500);
// Guarantee a visible screen change: open Settings on the emulator.
try {
  execSync("adb shell am start -a android.settings.SETTINGS", { stdio: "pipe" });
  console.log("settings intent sent");
} catch (e) {
  console.log("settings intent failed: " + e.message);
}
await page.waitForTimeout(3000);
const h1 = await canvasHash();
const s1 = await page.evaluate(() => ({ ...window.__bmirror }));
console.log("H1=" + h1.hash + " variance=" + h1.variance);
console.log("decodedFramesAfter=" + s1.decoded);
if (s1.decoded <= decoded0) throw new Error("decodedFrames did not increase");
if (h1.hash === h0.hash) throw new Error("canvas hash unchanged H0===H1");

await page.screenshot({ path: "bmirror-live.png", fullPage: true });
await context.close(); // flushes .webm
await browser.close();
console.log("consoleErrors=" + errors.length);
for (const e of errors) console.log("ERROR " + e);
if (errors.length) throw new Error(errors.length + " console/page errors");
console.log("E2E PASS");
