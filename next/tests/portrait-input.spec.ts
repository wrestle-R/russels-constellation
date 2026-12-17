import { expect, test } from "@playwright/test";

test.use({ reducedMotion: "reduce" });

test("2D wheel units give the same magnification and reverse cleanly", async ({ page }) => {
  await page.goto("/2D");
  const portrait = page.locator(".portrait-2d");
  await expect(portrait.locator("canvas")).toBeVisible();
  const width = () =>
    portrait.evaluate((node) =>
      parseFloat(getComputedStyle(node).getPropertyValue("--mouth-width")),
    );
  await expect.poll(width).toBeGreaterThan(0);
  const initial = await width();
  for (const [deltaMode, deltaY] of [[0, -96], [1, -3], [2, -0.96]]) {
    await portrait.dispatchEvent("wheel", { deltaY, deltaMode });
    await expect.poll(async () => (await width()) / initial).toBeCloseTo(Math.exp(0.096), 4);
    await portrait.dispatchEvent("wheel", { deltaY: -deltaY, deltaMode });
    await expect.poll(width).toBeCloseTo(initial, 3);
  }
});

test("view picker type-ahead cannot reset the camera", async ({ page }) => {
  await page.goto("/face");
  const menu = page.getByLabel("Portrait angle");
  await menu.selectOption("19");
  await expect(menu).toHaveValue("19");
  for (const key of ["r", "0", "R"]) {
    const consumed = await menu.evaluate((node, key) =>
      !node.dispatchEvent(new KeyboardEvent("keydown", {
        key, bubbles: true, cancelable: true,
      })), key);
    expect(consumed).toBe(false);
  }
  await expect(menu).toHaveValue("19");
  await page.locator("canvas").press("r");
  await expect(menu).toHaveValue("2");
});
