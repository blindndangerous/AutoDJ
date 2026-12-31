import { expect, test } from "@playwright/test";
import { focusProblems } from "./visual_audit.mjs";

test("redirects focus into the visible part of a scrolled category editor", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(process.env.AUTODJ_URL || "http://127.0.0.1:8080");
  const tab = page.locator("#tab-library");
  await tab.click();
  await page.evaluate(() => document.querySelectorAll("details").forEach((card) => { card.open = true; }));
  await page.locator("#categories-add").click();
  const name = page.locator("#categories-name");
  await name.fill("Example");
  await page.locator("#categories-query").fill("genre:Pop");
  await page.locator("#categories-not-before").fill("2026-12-26");
  const end = page.locator("#categories-not-after");
  await end.fill("2026-12-01");
  await page.locator("#categories-save").click();
  await expect(end).toBeFocused();
  await expect(end).toHaveAttribute("aria-invalid", "true");
  // Widening the scrolled editor clamps its scroll offset. Redirect focus
  // during that correction, while the first field is still clipped.
  await page.setViewportSize({ width: 320, height: 640 });
  const dialog = page.locator("#categories-form-dialog");
  await page.waitForFunction(() => document.querySelector("#categories-form-dialog").clientWidth < 320);
  await dialog.evaluate((node) => { node.scrollTop = node.scrollHeight; });
  await expect(name).not.toBeInViewport();
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.waitForFunction(() => {
    const dialog = document.querySelector("#categories-form-dialog");
    return dialog.clientWidth > 600 && dialog.scrollTop > 0;
  });
  await tab.evaluate((button) => button.focus());
  await expect(name).toBeFocused();
  await expect(name).toBeInViewport({ ratio: 1, timeout: 2000 });
});

test("waits for the editor to reveal its first field before Tab", async ({ page }) => {
  await page.setContent(`
    <div id="editor" style="height: 40px; overflow: clip">
      <div id="spacer" style="height: 60px"></div>
      <input id="first">
    </div>
    <input id="next">
  `);
  await page.evaluate(() => {
    const spacer = document.getElementById("spacer");
    document.getElementById("first").onfocus = () => setTimeout(() => spacer.remove(), 400);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Tab") document.body.dataset.clippedAtTab = String(spacer.isConnected);
    });
  });
  await focusProblems(page, "#first", { maxStops: 1 });
  await expect(page.locator("body")).toHaveAttribute("data-clipped-at-tab", "false");
});

test("reports a partially clipped Tab stop when walking from the public page body", async ({ page }) => {
  await page.setContent(`
    <style>input:focus { outline: 2px solid black }</style>
    <div style="width: 100px; overflow-x: clip">
      <div style="width: 300px"><input id="wide" style="width: 150px"></div>
    </div>
  `);
  expect(await focusProblems(page, "body", { maxStops: 1 })).toEqual(["#wide not scrolled into view"]);
});

test("reports the offscreen starting control even when Tab wraps back to it", async ({ page }) => {
  await page.setContent('<input id="first" style="position: fixed; left: -500px">');
  await page.locator("#first").evaluate((input) => {
    input.onkeydown = (event) => { if (event.key === "Tab") event.preventDefault(); };
  });
  expect(await focusProblems(page, "#first", { maxStops: 1 })).toEqual(["#first not scrolled into view"]);
});
