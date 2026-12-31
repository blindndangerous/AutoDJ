import { expect, test } from "@playwright/test";
import { focusProblems } from "./visual_audit.mjs";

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
