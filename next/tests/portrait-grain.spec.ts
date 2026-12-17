import { expect, test } from "@playwright/test";

test.use({
  viewport: { width: 1280, height: 820 },
  deviceScaleFactor: 1,
  reducedMotion: "reduce",
});

test("zoomed 2D grain stays distinct without horizontal or vertical bands", async ({
  page,
}) => {
  await page.goto("/2D");
  const portrait = page.locator(".portrait-2d");
  const mouth = page.getByRole("button", { name: "Make a cheeky face" });
  await expect(page.locator(".scene-loading")).toHaveCount(0);
  await expect(mouth).toBeVisible();
  const width = async () => (await mouth.boundingBox())!.width;
  const original = await width();
  await portrait.dispatchEvent("wheel", { deltaY: -1000 * Math.log(1.58) });
  await expect
    .poll(async () => (await width()) / original)
    .toBeCloseTo(1.58, 2);

  // At this scale the original grid repeats every 2.4 display pixels.
  // Average across the forehead to separate aligned stripes from fine grain.
  const crop = await page.screenshot({
    clip: { x: 500, y: 270, width: 300, height: 72 },
  });
  const { grain, stripes } = await page.evaluate(async (png) => {
    const image = new Image();
    image.src = "data:image/png;base64," + png;
    await image.decode();
    const { width, height } = image;
    const ctx = new OffscreenCanvas(width, height).getContext("2d")!;
    ctx.drawImage(image, 0, 0);
    const { data } = ctx.getImageData(0, 0, width, height);
    const rows = new Float64Array(height);
    const columns = new Float64Array(width);
    let variation = 0;
    for (let y = 0; y < height; y++) {
      let previous = 0;
      for (let x = 0; x < width; x++) {
        const i = 4 * (y * width + x);
        const light =
          0.2126 * data[i] + 0.7152 * data[i + 1] + 0.0722 * data[i + 2];
        rows[y] += light / width;
        columns[x] += light / height;
        if (x) variation += Math.abs(light - previous);
        previous = light;
      }
    }
    function bandAmplitude(profile: Float64Array) {
      let real = 0,
        imaginary = 0;
      for (let i = 0; i < profile.length; i++) {
        const angle = (2 * Math.PI * i) / 2.4;
        real += profile[i] * Math.cos(angle);
        imaginary += profile[i] * Math.sin(angle);
      }
      return (2 * Math.hypot(real, imaginary)) / profile.length;
    }
    return {
      grain: variation / (height * (width - 1)),
      stripes: Math.max(bandAmplitude(rows), bandAmplitude(columns)),
    };
  }, crop.toString("base64"));
  expect(grain).toBeGreaterThan(20);
  expect(stripes).toBeLessThan(10);
});

test.describe("high-density phone", () => {
  test.use({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });

  test("2D preserves native resolution and framing across orientation changes", async ({ page }) => {
    await page.goto("/2D");
    const canvas = page.locator(".portrait-2d canvas");
    await expect(canvas).toBeVisible();
    const scale = () =>
      canvas.evaluate((node: HTMLCanvasElement) => [
        node.width / node.clientWidth,
        node.height / node.clientHeight,
      ]);
    await expect.poll(scale).toEqual([2, 2]);
    const portrait = page.locator(".portrait-2d");
    const width = () => portrait.evaluate((node) =>
      parseFloat(getComputedStyle(node).getPropertyValue("--mouth-width")),
    );
    await expect.poll(width).toBeGreaterThan(0);
    const initial = await width();
    await portrait.dispatchEvent("wheel", { deltaY: -1000 });
    await expect.poll(async () => (await width()) / initial).toBeCloseTo(1.6, 3);
    await page.setViewportSize({ width: 844, height: 390 });
    await expect.poll(width).toBeLessThan(initial * 1.55);
    await expect.poll(scale).toEqual([2, 2]);
    await page.setViewportSize({ width: 390, height: 844 });
    await expect.poll(async () => (await width()) / initial).toBeCloseTo(1.6, 3);
    await expect.poll(scale).toEqual([2, 2]);
  });
});
