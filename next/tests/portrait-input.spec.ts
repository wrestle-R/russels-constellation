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
