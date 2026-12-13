// Render calibration frames locally, without replacing the live portrait.
const { chromium } = require("playwright");
const { join } = require("node:path");
const { writeFile } = require("node:fs/promises");

async function capture() {
  const [model, directory, resolution] = process.argv.slice(2);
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
    await page.route("**/face/model", (route) =>
      route.fulfill({ path: model, contentType: "model/gltf-binary" }),
    );
    await page.goto("http://127.0.0.1:3000/face");
    await page.getByText("Spin", { exact: true }).waitFor();
    // The canvas extends behind the controls when zoomed in. The optical
    // frame determines the model's scale independently of that extra space.
    const box = await page.locator("[data-portrait-frame]").boundingBox();
    const crop = 680;
    if (box.height < crop || box.width / box.height < 1130 / 1395)
      throw Error("The portrait no longer fits the calibration viewport.");
    await writeFile(
      join(directory, "bounds.json"),
      JSON.stringify({ canvasHeight: Math.round(box.height), crop }),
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
