import { expect, test } from "@playwright/test";
import { isPortraitGlb } from "../app/face/glb";

test("the model header rejects stale formats and truncated chunks", () => {
  const data = new Uint32Array([0x46546c67, 2, 24, 4, 0x4e4f534a, 0x20207d7b]);
  expect(isPortraitGlb(data.buffer)).toBe(true);
  for (const index of [0, 1, 2, 3, 4]) {
    const broken = data.slice();
    broken[index] = 0;
    expect(isPortraitGlb(broken.buffer)).toBe(false);
  }
  data[3] = 8;
  expect(isPortraitGlb(data.buffer)).toBe(false);
  expect(isPortraitGlb(data.buffer.slice(0, 12))).toBe(false);
});

test("retry recovers when the 3D model URL returns an HTML page", async ({ page }) => {
  const asset = /\/(?:face\/model|portrait-[a-f0-9]+\.glb\.br)$/;
  await page.route(asset, (route) =>
    route.fulfill({ contentType: "text/html", body: "<html>offline</html>" }),
  );
  await page.goto("/face");
  await expect(page.getByRole("main").getByRole("alert")).toContainText(
    "portrait couldn’t download",
  );
  await page.unroute(asset);
  await page.getByRole("button", { name: "Retry" }).press("Enter");
  await expect(page.locator("canvas")).toBeFocused();
  await expect(page.getByLabel("Portrait angle")).toHaveValue("2");
});

for (const file of ["portrait.bin", "portrait-expressions.bin"]) {
  test(`a short ${file} response can be retried without reloading`, async ({ page }) => {
    const path = "**/" + file;
    const downloads: string[] = [];
    page.on("request", (request) => {
      if (request.url().endsWith("/" + file)) downloads.push(request.url());
    });
    await page.route(path, (route) =>
      route.fulfill({ status: 200, body: Buffer.from([0, 1, 2]) }),
    );
    await page.goto("/2D");
    const retry = page.getByRole("button", { name: "Try again" });
    await expect(retry).toBeVisible();
    const before = downloads.length;
    await page.unroute(path);
    await retry.click();
    await expect(page.locator(".portrait-2d canvas")).toBeVisible();
    await expect(retry).toHaveCount(0);
    expect(downloads.length).toBeGreaterThan(before);
  });
}
