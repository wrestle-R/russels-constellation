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
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByLabel("Portrait angle")).toHaveValue("2");
});
