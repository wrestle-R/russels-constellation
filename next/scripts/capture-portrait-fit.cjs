// Render calibration frames locally, without replacing the live portrait.
const { chromium } = require("playwright");
const { join } = require("node:path");
const { createHash } = require("node:crypto");
const { mkdir, readFile, writeFile } = require("node:fs/promises");

async function capture() {
  const [model, directory, resolution] = process.argv.slice(2);
  if (!model || !directory)
    throw Error("Usage: node capture-portrait-fit.cjs model.glb directory [--high-dpi]");
  const bytes = await readFile(model);
  const modelHash = createHash("sha256").update(bytes).digest("hex");
  const port = process.env.PORTRAIT_DEV_PORT || "3000";
  const url = new URL("http://127.0.0.1/");
  url.port = port;
  await mkdir(directory, { recursive: true });
  const browser = await chromium.launch({
    executablePath:
      process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
    args: ["--enable-gpu", "--use-gl=angle", "--use-angle=gl"],
  });
  try {
    const page = await browser.newPage({
      viewport: { width: 1280, height: 820 },
      reducedMotion: "reduce",
      deviceScaleFactor: resolution === "--high-dpi" ? 2 : 1,
    });
    let served = false;
    await page.route("**/face/model", async (route) => {
      served = true;
      await route.fulfill({ body: bytes, contentType: "model/gltf-binary" });
    });
    await page.goto(new URL("/face", url).href);
    await page.getByText("Spin", { exact: true }).waitFor();
    if (!served) throw Error("Calibration requires the local development model route");
    // The canvas extends behind the controls when zoomed in. The optical
    // frame determines the model's scale independently of that extra space.
    const box = await page.locator("[data-portrait-frame]").boundingBox();
    const crop = 680;
    if (box.height < crop || box.width / box.height < 1440 / 1395)
      throw Error("The portrait no longer fits the calibration viewport.");
    await writeFile(
      join(directory, "bounds.json"),
      JSON.stringify({
        canvasHeight: Math.round(box.height),
        crop,
        modelHash,
        browser: browser.version(),
        pixelRatio: await page.evaluate(() => devicePixelRatio),
      }),
    );
    const menu = page.getByLabel("Portrait angle");
    for (let id = 1; id <= 30; id++) {
      await menu.selectOption(String(id));
      await page.evaluate(
        () =>
          new Promise((done) =>
            requestAnimationFrame(() => requestAnimationFrame(() => done())),
          ),
      );
      await page.screenshot({
        path: join(directory, "angle-" + String(id).padStart(2, "0") + ".png"),
        // Keep button outlines and captions out of the lighting solve.
        style: "[data-portrait-frame] ~ * { visibility: hidden !important; }",
        clip: {
          x: Math.round(box.x + (box.width - crop) / 2),
          y: Math.round(box.y + (box.height - crop) / 2),
          width: crop,
          height: crop,
        },
      });
    }
  } finally {
    await browser.close();
  }
}
capture().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
