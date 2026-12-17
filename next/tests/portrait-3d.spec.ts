import { createHash } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { test, expect, type Browser, type Page } from "@playwright/test";
import { angles, createOrbit, tour } from "../app/face/angles";
import { publishedModel } from "../app/face/model-url";

const open = async (page: Page) => {
  await page.goto("/face");
  await expect(page.getByRole("button", { name: "Spin" })).toBeVisible();
  // Sample the portrait itself, excluding focus outlines and floating controls.
  const canvas = page.locator("canvas");
  const box = (await canvas.boundingBox())!;
  const size = Math.min(box.width, box.height) * 0.7;
  const clip = {
    x: box.x + (box.width - size) / 2,
    y: box.y + (box.height - size) / 2,
    width: size,
    height: size,
  };
  const capture = () => page.screenshot({ clip });
  return { capture, canvas };
};

test("the published model decodes to the full, versioned GLB", async ({
  request,
}) => {
  const response = await request.get(publishedModel);
  expect(response.status()).toBe(200);
  expect(response.headers()["content-type"]).toBe("model/gltf-binary");
  expect(response.headers()["content-encoding"]).toBe("br");
  const glb = await response.body();
  expect(glb.toString("ascii", 0, 4)).toBe("glTF");
  expect(glb.readUInt32LE(8)).toBe(glb.length);
  const hash = createHash("sha256").update(glb).digest("hex").slice(0, 12);
  expect(publishedModel).toBe(`/portrait-${hash}.glb.br`);
});

test("a failed portrait download offers a retry", async ({ page }) => {
  const model = /\/(?:face\/model|portrait-[a-f0-9]+\.glb\.br)$/;
  await page.route(model, (route) => route.fulfill({ status: 404 }));
  await page.goto("/face");
  await expect(page.getByRole("main").getByRole("alert")).toContainText(
    "portrait couldn’t download",
  );
  await page.unroute(model);
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByText("Spin", { exact: true })).toBeVisible();
});

test("drag, wheel, spin and full vertical rotation return to the same portrait", async ({
  page,
}) => {
  test.setTimeout(90000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (msg) => {
    if (msg.type() === "error" && /WebGL|shader/i.test(msg.text()))
      errors.push(msg.text());
  });
  const { capture, canvas } = await open(page);
  const front = await capture();
  const reset = async () => {
    await page.getByRole("button", { name: "Reset view" }).click();
    await expect.poll(async () => (await capture()).equals(front)).toBe(true);
  };
  await page.mouse.move(720, 500);
  await page.mouse.down();
  await page.mouse.move(1040, 550, { steps: 5 });
  await page.mouse.up();
  expect((await capture()).equals(front)).toBe(false);
  await reset();
  await page.mouse.move(720, 500);
  await page.mouse.wheel(0, -260);
  await expect.poll(async () => (await capture()).equals(front)).toBe(false);
  await reset();
  await canvas.focus();
  for (let i = 0; i < 4; i++) await page.keyboard.press("ArrowUp");
  const top = await capture();
  for (let i = 0; i < 4; i++) await page.keyboard.press("ArrowUp");
  const inverted = await capture();
  expect(inverted.equals(top)).toBe(false);
  expect(inverted.equals(front)).toBe(false);
  await reset();
  await page.getByText("Spin", { exact: true }).click();
  await expect.poll(async () => (await capture()).equals(front)).toBe(false);
  await page.getByText("Pause", { exact: true }).click();
  const paused = await capture();
  expect((await capture()).equals(paused)).toBe(true);
  await reset();
  await page.getByLabel("Enter fullscreen").click();
  await page.getByLabel("Exit fullscreen").click();
  await expect(page.getByLabel("Enter fullscreen")).toBeEnabled();
  expect(errors).toEqual([]);
});

test("touch rotates and pinches, including on narrow screens", async ({
  browser,
}) => {
  const page = await browser.newPage({
    viewport: { width: 320, height: 568 },
    isMobile: true,
    hasTouch: true,
  });
  const { capture } = await open(page);
  const touch = await page.context().newCDPSession(page);
  const press = (type: "touchStart" | "touchMove" | "touchEnd", xs: number[]) =>
    touch.send("Input.dispatchTouchEvent", {
      type,
      touchPoints: xs.map((x, id) => ({ x, y: 310, id })),
    });
  const front = await capture();
  await press("touchStart", [99]);
  await press("touchMove", [243]);
  await press("touchEnd", []);
  expect((await capture()).equals(front)).toBe(false);
  await page.getByLabel("Reset view").tap();
  expect((await capture()).equals(front)).toBe(true);
  await press("touchStart", [125, 195]);
  await press("touchMove", [80, 240]);
  const hud = page.locator(".zoom-controls");
  await expect(hud).toHaveCSS("opacity", "0");
  await expect(page.getByText("Two fingers to pan")).toBeVisible();
  await press("touchEnd", []);
  await expect(hud).toHaveCSS("opacity", "1");
  expect((await capture()).equals(front)).toBe(false);
  await page.getByText("Spin", { exact: true }).tap();
  await page.getByText("Pause", { exact: true }).tap();
  await page.setViewportSize({ width: 568, height: 320 });
  await page.getByLabel("Reset view").tap();
  const frame = page.locator("[data-portrait-frame]");
  await expect
    .poll(async () => (await frame.boundingBox())!.height)
    .toBeGreaterThan(200);
  const zoom = page.getByLabel("Zoom in", { exact: true });
  expect((await zoom.boundingBox())!.x).toBeGreaterThan(420);
  await zoom.tap();
  await page.getByLabel("Reset view").tap();
  await page.getByRole("link", { name: "2D" }).tap();
  await expect(page).toHaveURL(/\/2D$/);
  const returnToModel = page.getByRole("link", { name: "3D", exact: true });
  await expect(returnToModel).toHaveAttribute("href", "/face");
  await returnToModel.tap();
  await expect(page.getByRole("button", { name: "Spin" })).toBeVisible();
  await page.close();
});

test("a close inspection can pan across a profile without rotating it", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const { capture } = await open(page);
  const menu = page.getByLabel("Portrait angle");
  await menu.selectOption("12");
  for (let i = 0; i < 4; i++) await page.getByLabel("Zoom in").click();
  const profile = await capture();
  await expect(page.getByText("Shift + drag to pan")).toBeVisible();
  await page.keyboard.down("Shift");
  await page.mouse.move(700, 510);
  await page.mouse.down();
  await page.mouse.move(700, 375, { steps: 4 });
  expect((await capture()).equals(profile)).toBe(false);
  await expect(menu).toHaveValue("12");
  await page.mouse.move(700, 510, { steps: 4 });
  await page.mouse.up();
  await page.keyboard.up("Shift");
  expect((await capture()).equals(profile)).toBe(true);
  const canvas = page.locator("canvas");
  await expect(canvas).toHaveCSS("outline-style", "none");
  for (const button of ["right", "middle"] as const) {
    await page.mouse.down({ button });
    await page.mouse.move(835, 510, { steps: 4 });
    expect((await capture()).equals(profile)).toBe(false);
    await expect(menu).toHaveValue("12");
    await page.mouse.move(700, 510, { steps: 4 });
    await page.mouse.up({ button });
    expect((await capture()).equals(profile)).toBe(true);
  }
  await page.getByLabel("Reset view").click();
  await expect(page.getByText("Shift + drag to pan")).toBeHidden();
});

test("wheel bursts, horizontal turns and Ctrl-scroll preserve their separate controls", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const { canvas, capture } = await open(page);
  const menu = page.getByLabel("Portrait angle");
  const front = await capture();
  // Multiple events in the same animation frame must not drop notches.
  const scroll = (deltaY: number, count: number) =>
    canvas.evaluate(
      (el, { deltaY, count }) => {
        for (let n = 0; n < count; n++)
          el.dispatchEvent(
            new WheelEvent("wheel", { deltaY, cancelable: true }),
          );
      },
      { deltaY, count },
    );
  await scroll(60, 30);
  await expect(menu).toHaveValue(String(tour[18]));
  await scroll(60, 20);
  await expect(menu).toHaveValue("2");
  await expect.poll(async () => (await capture()).equals(front)).toBe(true);
  await canvas.hover();
  await page.mouse.wheel(100, 0);
  await expect(menu).toHaveValue("");
  expect((await capture()).equals(front)).toBe(false);
  await page.mouse.wheel(-100, 0);
  await expect.poll(async () => (await capture()).equals(front)).toBe(true);
  await page.getByLabel("Reset view").click();
  await canvas.hover();
  await page.keyboard.down("Control");
  await page.mouse.wheel(0, -100);
  await page.keyboard.up("Control");
  await expect(page.getByText("Shift + drag to pan")).toBeVisible();
  await expect(menu).toHaveValue("2");
  expect((await capture()).equals(front)).toBe(false);
  await page.mouse.wheel(0, 100);
  await expect(menu).toHaveValue("10");
});

test("pinching above or below the glasses keeps the chosen feature under the fingers", async ({
  browser,
}) => {
  const page = await browser.newPage({
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
    reducedMotion: "reduce",
    deviceScaleFactor: 1,
  });
  try {
    const { capture } = await open(page);
    const front = await capture();
    const touch = await page.context().newCDPSession(page);
    async function pinch(y: number) {
      for (const radius of [50, 75, 100, 0]) {
        await touch.send("Input.dispatchTouchEvent", {
          type: !radius
            ? "touchEnd"
            : radius === 50
              ? "touchStart"
              : "touchMove",
          touchPoints: radius
            ? [195 - radius, 195 + radius].map((x, id) => ({ x, y, id }))
            : [],
        });
      }
      // At 2x a 120px change in anchor should translate the image by
      // exactly 120px in the opposite direction, without changing pose.
      return page.screenshot({
        clip: { x: 110, y: 820 - y, width: 170, height: 80 },
      });
    }
    const hair = await pinch(370);
    await page.getByLabel("Reset view").tap();
    expect((await capture()).equals(front)).toBe(true);
    const mouth = await pinch(490);
    const error = await page.evaluate(
      async (sources) => {
        const ctx = new OffscreenCanvas(170, 80).getContext("2d")!;
        const [a, b] = await Promise.all(
          sources.map(async (src) => {
            const img = new Image();
            img.src = "data:image/png;base64," + src;
            await img.decode();
            ctx.drawImage(img, 0, 0);
            return ctx.getImageData(0, 0, 170, 80).data;
          }),
        );
        return a.reduce((sum, v, i) => sum + Math.abs(v - b[i]), 0) / a.length;
      },
      [hair.toString("base64"), mouth.toString("base64")],
    );
    expect(error).toBeLessThan(2);
  } finally {
    await page.close();
  }
});

test("the crown and chin clear both edges throughout a diagonal phone swipe", async ({
  browser,
}) => {
  const page = await browser.newPage({
    viewport: { width: 390, height: 844 },
    deviceScaleFactor: 2,
    isMobile: true,
    hasTouch: true,
    reducedMotion: "reduce",
  });
  try {
    const { canvas } = await open(page);
    const session = await page.context().newCDPSession(page);
    const swipe = async () => {
      await session.send("Input.dispatchTouchEvent", {
        type: "touchStart",
        touchPoints: [{ x: 62, y: 568, id: 0 }],
      });
      for (let i = 1; i <= 32; i++) {
        await session.send("Input.dispatchTouchEvent", {
          type: "touchMove",
          touchPoints: [{ x: 62 + i * 8.3, y: 568 - i * 6.5, id: 0 }],
        });
      }
      await session.send("Input.dispatchTouchEvent", {
        type: "touchEnd",
        touchPoints: [],
      });
    };
    const frames = await canvas.evaluateHandle((node: HTMLCanvasElement) => {
      // Read the side strips and the centre after each touch move, before
      // WebGL clears. A blank buffer is not evidence of a clear margin.
      const strip = Math.round(4 * devicePixelRatio);
      const ctx = new OffscreenCanvas(strip, node.height).getContext("2d", {
        willReadFrequently: true,
      })!;
      const occupied = (x: number) => {
        ctx.clearRect(0, 0, strip, node.height);
        ctx.drawImage(node, -x, 0);
        const { data } = ctx.getImageData(0, 0, strip, node.height);
        for (let i = 3; i < data.length; i += 4) if (data[i]) return true;
        return false;
      };
      const samples: boolean[] = [];
      node.addEventListener("pointermove", () =>
        requestAnimationFrame(() => {
          if (occupied(Math.floor(node.width / 2)))
            samples.push(occupied(0) || occupied(node.width - strip));
        }),
      );
      return samples;
    });
    await swipe();
    const clipped = await frames.jsonValue();
    expect(clipped.length).toBeGreaterThan(12);
    expect(clipped).not.toContain(true);
  } finally {
    await page.close();
  }
});

test("the downloadable GLB has rigid mesh parts without morphs or image layers", async ({
  request,
}) => {
  const response = await request.get("/face/model");
  expect(response.status()).toBe(200);
  expect(response.headers()["content-type"]).toBe("model/gltf-binary");
  const glb = await response.body();
  expect(glb.toString("ascii", 0, 4)).toBe("glTF");
  expect(glb.readUInt32LE(4)).toBe(2);
  expect(glb.readUInt32LE(8)).toBe(glb.byteLength);
  const model = JSON.parse(glb.toString("utf8", 20, 20 + glb.readUInt32LE(12)));
  expect(model.images).toBeUndefined();
  expect(model.textures).toBeUndefined();
  expect(model.animations).toBeUndefined();
  expect(model.skins).toBeUndefined();
  expect(model.nodes.map((node: { name: string }) => node.name)).toEqual(
    expect.arrayContaining([
      "Head",
      "Eyes",
      "Eyelids",
      "Frames",
      "Amber lenses",
      "Headband",
      "Ear cushions",
    ]),
  );
  for (const mesh of model.meshes) {
    for (const primitive of mesh.primitives) {
      expect(primitive.mode ?? 4).toBe(4);
      expect(primitive.targets).toBeUndefined();
      const vertex = model.accessors[primitive.attributes.POSITION];
      for (let axis = 0; axis < 3; axis++)
        expect(vertex.max[axis] - vertex.min[axis]).toBeGreaterThan(0);
      expect(model.accessors[primitive.indices].count % 3).toBe(0);
      if (mesh.name === "Frames") {
        // Both closed rims have holes for the lenses. With two triangles
        // per vertex their Euler characteristic is zero, unlike capped discs.
        expect(model.accessors[primitive.indices].count).toBe(6 * vertex.count);
      }
      expect(model.accessors[primitive.attributes.NORMAL].count).toBe(
        vertex.count,
      );
      expect(model.accessors[primitive.attributes.COLOR_0].count).toBe(
        vertex.count,
      );
      expect(model.accessors[primitive.attributes._PIGMENT].count).toBe(
        vertex.count,
      );
    }
  }

  // Every original particle lands on a surface at its own depth. Project
  // the result back to the source to catch dropped or misplaced samples.
  const source = readFileSync("public/portrait.bin");
  const width = source.readUInt32LE(0);
  const height = source.readUInt32LE(4);
  const count = source.readUInt32LE(8);
  const view = model.bufferViews[model.scenes[model.scene].extras.particleView];
  const start = 28 + glb.readUInt32LE(12) + view.byteOffset;
  expect(view.byteLength).toBe(count * 20);
  let altered = 0,
    maxError = 0,
    nearest = -Infinity,
    farthest = Infinity;
  for (let i = 0; i < count; i++) {
    const input = 12 + i * 8;
    // The last four bytes of each sample are its sRGB colour and seed.
    if (
      source.readUInt32LE(input + 4) !==
      glb.readUInt32LE(start + count * 16 + i * 4)
    )
      altered++;
    const pos = start + 12 * i;
    const z = glb.readFloatLE(pos + 8);
    const scale = height / (0.96 * 1395 * 0.0002 * (1 - z / 2.7));
    const dx =
      width * (0.5 - source.readUInt16LE(input) / 65535) +
      scale * glb.readFloatLE(pos);
    const dy =
      height * (0.5 - source.readUInt16LE(input + 2) / 65535) -
      scale * glb.readFloatLE(pos + 4);
    maxError = Math.max(maxError, Math.hypot(dx, dy));
    nearest = Math.max(nearest, z);
    farthest = Math.min(farthest, z);
  }
  expect(altered).toBe(0);
  expect(maxError).toBeLessThan(0.01);
  expect(nearest - farthest).toBeGreaterThan(0.1);
});

async function checkLandscapePortrait(
  browser: Browser,
  deviceScaleFactor: number,
) {
  const page = await browser.newPage({
    viewport: { width: 568, height: 320 },
    deviceScaleFactor,
    isMobile: true,
    hasTouch: true,
    reducedMotion: "reduce",
    colorScheme: "dark",
  });
  try {
    const centre = { x: 244, y: 135, width: 80, height: 96 };
    const brightness = async () => {
      const pixels = await page.screenshot({ clip: centre });
      return page.evaluate(async (png) => {
        const image = new Image();
        image.src = "data:image/png;base64," + png;
        await image.decode();
        const ctx = new OffscreenCanvas(image.width, image.height).getContext(
          "2d",
        )!;
        ctx.drawImage(image, 0, 0);
        const data = ctx.getImageData(0, 0, image.width, image.height).data;
        let total = 0;
        for (let i = 0; i < data.length; i += 4)
          total += 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
        return (total * 4) / data.length;
      }, pixels.toString("base64"));
    };
    await page.goto("/2D");
    await expect(page.locator(".portrait-2d canvas").first()).toBeVisible();
    await expect(page.locator(".scene-loading")).toHaveCount(0);
    const reference = await brightness();
    expect(reference).toBeGreaterThan(100);
    await open(page);
    const frame = (await page.locator("[data-portrait-frame]").boundingBox())!;
    const cy =
      frame.y + frame.height / 2 - Math.round((frame.height * 10) / 512);
    expect(Math.abs(cy - 183)).toBeLessThan(3);
    expect(Math.abs((await brightness()) / reference - 1)).toBeLessThan(0.1);

    // Three stops take the dots past their minimum diameter on this phone.
    // Reversing the zoom must restore the same grain without a reset.
    const crop = () => page.screenshot({ clip: centre });
    const front = await crop();
    for (let i = 0; i < 3; i++) await page.getByLabel("Zoom in").tap();
    await expect.poll(async () => (await crop()).equals(front)).toBe(false);
    for (let i = 0; i < 3; i++) await page.getByLabel("Zoom out").tap();
    await expect.poll(async () => (await crop()).equals(front)).toBe(true);
  } finally {
    await page.close();
  }
}

test("the face stays centred and bright when the phone is sideways", async ({
  browser,
}) => {
  await checkLandscapePortrait(browser, 2);
});

for (const density of [1, 3]) {
  test(`sideways portrait brightness and zoom return at ${density}×`, async ({
    browser,
  }) => {
    await checkLandscapePortrait(browser, density);
  });
}

test("the particle portrait has only camera controls and preserves zoom across views", async ({
  page,
}) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  const { capture } = await open(page);
  const viewport = page.getByRole("main");
  await expect(viewport.getByRole("combobox")).toHaveCount(1);
  await expect(viewport.getByRole("button")).toHaveCount(4);
  await expect(viewport.getByRole("link")).toHaveCount(0);
  const menu = page.getByLabel("Portrait angle");
  await menu.selectOption("6");
  const side = await capture();
  await page.getByLabel("Zoom in").click();
  const enlarged = await capture();
  expect(enlarged.equals(side)).toBe(false);
  await menu.selectOption("2");
  expect((await capture()).equals(enlarged)).toBe(false);
  await menu.selectOption("6");
  expect((await capture()).equals(enlarged)).toBe(true);
  await page.getByLabel("Zoom out").click();
  expect((await capture()).equals(side)).toBe(true);
});

for (const input of ["buttons", "keyboard"]) {
  test(`zoom ${input} retrace both limits and return to the original scale`, async ({
    page,
  }) => {
    await page.emulateMedia({ reducedMotion: "reduce" });
    const { canvas, capture } = await open(page);
    const front = await capture();
    const button = (inward: boolean) =>
      page.getByRole("button", { name: inward ? "Zoom in" : "Zoom out" });
    const step = (inward: boolean) =>
      input === "buttons"
        ? button(inward).click()
        : page.keyboard.press(inward ? "+" : "-");

    for (const inward of [true, false]) {
      const stops = [front];
      const count = inward ? 7 : 3;
      for (let i = 0; i < count; i++) {
        await expect(button(inward)).toBeEnabled();
        await step(inward);
        const current = await capture();
        expect(current.equals(stops[i])).toBe(false);
        stops.push(current);
      }
      await expect(button(inward)).toBeDisabled();
      // Repeated input at the end must not accumulate hidden steps.
      if (input === "buttons") await button(inward).click({ force: true });
      else await step(inward);
      expect((await capture()).equals(stops[count])).toBe(true);
      for (let i = count - 1; i >= 0; i--) {
        await step(!inward);
        expect((await capture()).equals(stops[i]), `return stop ${i}`).toBe(true);
      }

      // A small continuous move lands between 1× and the first full stop.
      await canvas.hover();
      await page.keyboard.down("Control");
      await page.mouse.wheel(0, inward ? -50 : 50);
      await page.keyboard.up("Control");
      await expect.poll(async () => (await capture()).equals(front)).toBe(false);
      expect((await capture()).equals(stops[1])).toBe(false);
      await step(!inward);
      await expect.poll(async () => (await capture()).equals(front)).toBe(true);
    }
  });
}

test("fractional wheel steps never overshoot a pose, including across the back", () => {
  const orbit = createOrbit();
  for (let i = 0; i < tour.length; i++) {
    const start = angles[tour[i] - 1];
    const end = angles[tour[(i + 1) % tour.length] - 1];
    expect(orbit(i)).toEqual(start);
    let prev = start;
    // Test one arc at a time. The guided tour intentionally turns back
    // for the high and low poses, but never in the middle of a step.
    const delta = (value: number, axis: number) =>
      axis === 0 ? value - 360 * Math.round(value / 360) : value;
    let worst = 0;
    for (let step = 1; step <= 48; step++) {
      const point = orbit(i + step / 48);
      for (let j = 0; j < start.length; j++) {
        const travel = delta(end[j] - start[j], j);
        const change = delta(point[j] - prev[j], j);
        worst = Math.max(
          worst,
          travel ? -Math.sign(travel) * change : Math.abs(change),
        );
      }
      prev = point;
    }
    expect(worst, "reversal leaving view " + tour[i]).toBeLessThan(1e-8);
  }
  expect(orbit(-1)).toEqual(orbit(tour.length - 1));
  expect(orbit(tour.length)).toEqual(orbit(0));
});

test("one wheel notch passes through intermediate angles at constant scale", async ({
  page,
}) => {
  const { canvas } = await open(page);
  await canvas.hover();
  // Read each drawn frame before WebGL clears its drawing buffer. The alpha
  // silhouette lets us distinguish a turn from a zoom or an instant cut.
  const samples = await canvas.evaluate(async (node: HTMLCanvasElement) => {
    const ctx = new OffscreenCanvas(160, 160).getContext("2d", {
      willReadFrequently: true,
    })!;
    const dim = Math.min(node.width, node.height);
    const frames: number[][] = [];
    node.dispatchEvent(
      new WheelEvent("wheel", { deltaY: 100, cancelable: true }),
    );
    const start = performance.now();
    do {
      await new Promise(requestAnimationFrame);
      ctx.clearRect(0, 0, 160, 160);
      ctx.drawImage(
        node,
        (node.width - dim) / 2,
        (node.height - dim) / 2,
        dim,
        dim,
        0,
        0,
        160,
        160,
      );
      const data = ctx.getImageData(0, 0, 160, 160).data;
      let area = 0,
        sum = 0,
        top = 160,
        bottom = 0;
      for (let i = 0; i < data.length; i += 4)
        if (data[i + 3] > 128) {
          const y = Math.floor(i / 640);
          top = Math.min(y, top);
          bottom = Math.max(y, bottom);
          area++;
          sum += (i / 4) % 160;
        }
      if (area) frames.push([sum / area, bottom - top]);
    } while (performance.now() - start < 950);
    return frames;
  });
  expect(samples.length).toBeGreaterThan(4);
  const xs = samples.map(([x]) => x);
  expect(Math.max(...xs) - Math.min(...xs)).toBeGreaterThan(0.35);
  const heights = samples.map(([, h]) => h);
  expect(Math.max(...heights) - Math.min(...heights)).toBeLessThan(6);
  const menu = page.getByLabel("Portrait angle");
  await expect(menu).toHaveValue("10");
  await page.mouse.wheel(0, -100);
  await expect(menu).toHaveValue("2");
  await page.mouse.down();
  await page.mouse.move(842, 500, { steps: 5 });
  await page.mouse.up();
  await expect(menu).toHaveValue("");
  await page.mouse.wheel(0, 100);
  await expect(menu).not.toHaveValue("");
});

test("fine dots move continuously in a slow drag at normal and close zoom", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1100, height: 950 });
  // Give each equal pointer step its own frame without time-based easing.
  // The lens should travel the same screen distance at both zoom levels.
  await page.emulateMedia({ reducedMotion: "reduce" });
  const { canvas } = await open(page);
  for (const close of [false, true]) {
    if (close) {
      await page.getByLabel("Reset view").click();
      for (let i = 0; i < 6; i++) await page.getByLabel("Zoom in").click();
    }
    await page.mouse.move(550, 510);
    await page.mouse.down();
    const result = await canvas.evaluate(async (node: HTMLCanvasElement) => {
      const side = 256;
      const ctx = new OffscreenCanvas(side, side).getContext("2d", {
        willReadFrequently: true,
      })!;
      let previous: Float32Array | undefined, before: Float32Array | undefined;
      let first: Float32Array | undefined;
      let jumps = 0,
        change = 0,
        detail = 0,
        samples = 0;
      const dx = 0.13;
      for (let step = 1; step <= 20; step++) {
        node.dispatchEvent(
          new PointerEvent("pointermove", {
            pointerId: 1,
            clientX: 550 + step * dx,
            clientY: 510,
            buttons: 1,
          }),
        );
        await new Promise(requestAnimationFrame);
        ctx.clearRect(0, 0, side, side);
        ctx.drawImage(
          node,
          Math.floor((side - node.width) / 2),
          Math.floor((side - node.height) / 2),
        );
        const pixels = ctx.getImageData(0, 0, side, side).data;
        const frame = new Float32Array(side * side);
        for (let i = 0; i < frame.length; i++) {
          const j = i * 4;
          const light = (frame[i] =
            (pixels[j] + pixels[j + 1] + pixels[j + 2]) / 3);
          if (!before || !previous || i % side === 0) continue;
          // A point moving across a pixel can change its brightness quickly.
          // Compare successive changes to detect abrupt flashes and dropouts.
          const delta = light - previous[i];
          if (Math.abs(delta - (previous[i] - before[i])) > 32) jumps++;
          change += Math.abs(delta);
          detail += Math.abs(light - frame[i - 1]);
          samples++;
        }
        before = previous;
        previous = frame;
        first ??= frame;
      }
      // Match the two lens edges and the bridge over a horizontal shift.
      // If close-up rotation is too sensitive, the best offset will grow
      // in proportion to the zoom even while the motion looks smooth.
      const costs = Array.from({ length: 20 }, (_, shift) => {
        let error = 0;
        for (let y = 0; y < side / 2; y++) {
          for (let x = 20; x < side - 20; x++) {
            const i = y * side + x;
            error += Math.abs(first![i] - previous![i + shift]);
          }
        }
        return error;
      });
      return {
        travel: costs.indexOf(Math.min(...costs)),
        jumps: jumps / samples,
        motion: change / samples,
        detail: detail / samples,
      };
    });
    await page.mouse.up();
    const label = close ? "close up" : "normal size";
    expect.soft(result.travel, label).toBeGreaterThanOrEqual(2);
    expect.soft(result.travel, label).toBeLessThanOrEqual(4);
    // A frozen frame or a blurry render would also suppress flashes.
    expect.soft(result.motion, label).toBeGreaterThan(4);
    expect.soft(result.detail, label).toBeGreaterThan(35);
    expect.soft(result.jumps, label).toBeLessThan(0.1);
  }
});

// Sample the one-pixel particles at high DPI before reducing to the
// approved 512px studies. A single screen sample per fleck aliases when
// rescaled. The native display comparison below checks the unscaled result.
test.describe("high-resolution reference comparison", () => {
  test.use({ deviceScaleFactor: 2 });

  for (const viewport of [
    { width: 1100, height: 950 },
    { width: 390, height: 844 },
  ]) {
    test(`forehead particles stay distinct through the first 20° at ${viewport.width}px`, async ({
      page,
    }) => {
      await page.setViewportSize(viewport);
      await page.emulateMedia({ reducedMotion: "reduce" });
      const { canvas } = await open(page);
      const start = viewport.width / 2;
      await page.mouse.move(start, 460);
      await page.mouse.down();
      const samples = await canvas.evaluate(
        async (node: HTMLCanvasElement, start) => {
          const frame = node.parentElement!.getBoundingClientRect();
          const box = node.getBoundingClientRect();
          const ratio = node.width / box.width;
          const centre =
            frame.y -
            box.y +
            frame.height / 2 -
            Math.round((frame.height * 10) / 512);
          const scale =
            ratio * Math.min(box.width / 1280, (frame.height - 2) / 1395);
          const w = Math.round(144 * scale),
            h = Math.round(65 * scale);
          const ctx = new OffscreenCanvas(w, h).getContext("2d", {
            willReadFrequently: true,
          })!;
          const samples = [];
          for (let i = 0; i <= 20; i++) {
            // A small initial move requests a fresh WebGL frame for the baseline.
            const angle = i || 0.2;
            const dx = (angle * Math.min(frame.width, frame.height)) / 243;
            node.dispatchEvent(
              new PointerEvent("pointermove", {
                pointerId: 1,
                clientX: start + dx,
                clientY: 460,
                buttons: 1,
              }),
            );
            await new Promise(requestAnimationFrame);
            // Project one fixed landmark just above the glasses, following the
            // same patch of skin instead of sampling the background or hairline.
            const theta = (angle * Math.PI) / 180;
            const c = Math.cos(theta),
              s = Math.sin(theta);
            const pitch = scale / (1 - (320 * c + 43 * s) / 13500);
            const x = node.width / 2 + pitch * (320 * s - 43 * c);
            const y = centre * ratio - 166 * pitch;
            ctx.drawImage(node, Math.round(w / 2 - x), Math.round(h / 2 - y));
            const px = ctx.getImageData(0, 0, w, h).data;
            const gray = (i: number) => (px[i] + px[i + 1] + px[i + 2]) / 3;
            let sum = 0,
              squares = 0,
              white = 0,
              detail = 0;
            for (let j = w; j < w * h; j++) {
              if (j % w === 0) continue;
              const p = j * 4;
              const value = gray(p);
              // Count bright dots that have lost their warm tint. A white
              // reflection can preserve contrast while washing out the turn.
              if (value > 185 && px[p] - px[p + 2] < 42) white++;
              sum += value;
              squares += value * value;
              detail +=
                Math.abs(value - gray(p - 4)) +
                Math.abs(value - gray(p - w * 4));
            }
            // Normalise by brightness so the moving key light doesn't mask a
            // drop in either dot contrast or high-frequency detail.
            const count = (w - 1) * (h - 1);
            samples.push({
              angle,
              glare: white / count,
              brightness: sum / count,
              contrast: Math.sqrt((count * squares) / (sum * sum) - 1),
              detail: detail / (2 * sum),
            });
          }
          return samples;
        },
        start,
      );
      await page.mouse.up();
      for (const sample of samples) {
        expect(sample.glare, `white glare at ${sample.angle}°`).toBeLessThan(
          0.025,
        );
        expect(
          sample.brightness,
          `lit forehead at ${sample.angle}°`,
        ).toBeGreaterThan(65);
        for (const key of ["contrast", "detail"] as const) {
          const ratio = sample[key] / samples[0][key];
          expect(ratio, `${key} at ${sample.angle}°`).toBeGreaterThan(0.88);
          expect(ratio, `${key} at ${sample.angle}°`).toBeLessThan(1.12);
        }
      }
    });
  }

  // The approved portraits stay outside the app. Compare the rendered canvas
  // at the reference resolution as well as at low frequency. Report exact
  // pixel differences separately so a silhouette pass cannot imply identity.
  test("scrolling the complete rigid portrait stays within all 30 image tolerances and loops back", async ({
    page,
  }, testInfo) => {
    const folder = "output/face-concepts-v2";
    // Chromium delivers Playwright wheel distances in device pixels.
    const step = 100 * (await page.evaluate(() => window.devicePixelRatio));
    test.skip(!existsSync(folder), "Requires the private angle studies");
    test.setTimeout(120000);
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.setViewportSize({ width: 1280, height: 820 });
    const { canvas } = await open(page);
    const box = (await page.locator("[data-portrait-frame]").boundingBox())!;
    // Use the same centred field of view as capture-portrait-fit.cjs.
    const side = 680;
    expect(box.height).toBeGreaterThanOrEqual(side);
    const clip = {
      x: Math.round(box.x + (box.width - side) / 2),
      y: Math.round(box.y + (box.height - side) / 2),
      width: side,
      height: side,
    };
    await canvas.hover();
    const capture = () => page.screenshot({ clip });
    const first = await capture();
    const results = [];
    const seen = new Set<number>();
    for (let i = 0; i < 30; i++) {
      const menu = page.getByLabel("Portrait angle");
      const id = Number(await menu.inputValue());
      expect(id).toBeGreaterThanOrEqual(1);
      expect(seen.has(id)).toBe(false);
      seen.add(id);
      const name = "angle-" + String(id).padStart(2, "0") + ".png";
      const actual = await capture();
      const expected = readFileSync(folder + "/" + name);
      const score = await page.evaluate(
        async ([a, b]) => {
          const sample = async (png: string, side: number) => {
            const img = new Image();
            img.src = "data:image/png;base64," + png;
            await img.decode();
            const ctx = new OffscreenCanvas(side, side).getContext("2d")!;
            ctx.imageSmoothingQuality = "high";
            ctx.drawImage(img, 0, 0, side, side);
            return ctx.getImageData(0, 0, side, side).data;
          };
          const x = await sample(a, 64),
            y = await sample(b, 64);
          const render = await sample(a, 512),
            approved = await sample(b, 512);
          // A blurred face can score well on colour and outline alone. Measure
          // local contrast without requiring every fleck to land on the same
          // pixel as a dot in an independently drawn reference.
          function grain(pixels: Uint8ClampedArray) {
            const stride = 512 * 4;
            let total = 0,
              count = 0;
            for (let y = 1; y < 511; y++) {
              for (let x = 1; x < 511; x++) {
                const i = y * stride + x * 4;
                const nearby =
                  (pixels[i - 4] +
                    pixels[i + 4] +
                    pixels[i - stride] +
                    pixels[i + stride]) /
                  4;
                if (nearby <= 36) continue;
                total += Math.abs(pixels[i] - nearby);
                count++;
              }
            }
            return total / count;
          }
          let different = 0,
            nativeError = 0,
            count = 0;
          for (let i = 0; i < render.length; i += 4) {
            const difference =
              Math.abs(render[i] - approved[i]) +
              Math.abs(render[i + 1] - approved[i + 1]) +
              Math.abs(render[i + 2] - approved[i + 2]);
            if (difference) different++;
            // Exclude the black surround, which would inflate similarity.
            if (render[i] > 24 || approved[i] > 24) {
              nativeError += difference;
              count++;
            }
          }
          // Hair and earcups include pixels as dark as the background.
          // Trace the outside edges of each scanline to include these shadows.
          function silhouette(pixels: Uint8ClampedArray) {
            const mask = new Uint8Array(64 * 64);
            const threshold = pixels[0] + 9;
            for (let row = 0; row < 64; row++) {
              let start = 64,
                end = -1;
              for (let col = 0; col < 64; col++) {
                if (pixels[4 * (row * 64 + col)] > threshold) {
                  start = Math.min(start, col);
                  end = col;
                }
              }
              if (end >= start)
                mask.fill(1, row * 64 + start, row * 64 + end + 1);
            }
            return mask;
          }
          const left = silhouette(x),
            right = silhouette(y);
          let overlap = 0,
            area = 0,
            error = 0;
          for (let j = 0; j < left.length; j++) {
            if (!left[j] && !right[j]) continue;
            area++;
            if (left[j] && right[j]) overlap++;
            for (let k = 0; k < 3; k++)
              error += Math.abs(x[j * 4 + k] - y[j * 4 + k]);
          }
          return {
            overlap: overlap / area,
            error: error / (3 * area),
            nativeError: nativeError / (3 * count),
            grainRatio: grain(render) / grain(approved),
            different,
          };
        },
        [actual.toString("base64"), expected.toString("base64")],
      );
      results.push({ id, ...score });
      await page.mouse.wheel(0, step);
      await expect(menu).not.toHaveValue(String(id));
    }
    await testInfo.attach("study comparisons", {
      body: JSON.stringify(results),
      contentType: "application/json",
    });

    expect((await capture()).equals(first)).toBe(true);
    // The mean catches widespread regressions that stay below the per-view
    // ceiling. A single easy angle must not compensate for a poor profile.
    const averageError =
      results.reduce((sum, result) => sum + result.error, 0) / results.length;
    const meanNativeError =
      results.reduce((sum, result) => sum + result.nativeError, 0) /
      results.length;
    const meanGrain =
      results.reduce((sum, result) => sum + result.grainRatio, 0) /
      results.length;
    // Keep all measurements even when one of the averages fails first.
    // A soft failure still fails the test and leaves the other views visible.
    await testInfo.attach("study summary", {
      body: JSON.stringify({
        averageError,
        meanNativeError,
        meanGrain,
        worstByError: [...results].sort((a, b) => b.error - a.error).slice(0, 5),
        worstByNativeError: [...results].sort((a, b) => b.nativeError - a.nativeError).slice(0, 5),
      }),
      contentType: "application/json",
    });
    expect.soft(averageError, "mean 64px error").toBeLessThan(9);
    expect.soft(meanNativeError, "mean 512px error").toBeLessThan(20.5);
    expect.soft(meanGrain).toBeGreaterThan(0.7);
    expect.soft(meanGrain).toBeLessThan(1.3);
    for (const result of results) {
      expect
        .soft(result.grainRatio, "grain in view " + result.id)
        .toBeGreaterThan(0.5);
      expect
        .soft(result.grainRatio, "grain in view " + result.id)
        .toBeLessThan(1.5);
      expect.soft(result.overlap, "view " + result.id).toBeGreaterThan(0.82);
      expect.soft(result.error, "view " + result.id).toBeLessThan(13);
      expect
        .soft(result.nativeError, "512px view " + result.id)
        .toBeLessThan(24);
    }
  });
});

for (const [width, height] of [
  [1100, 950],
  [1280, 820],
]) {
  test(`3D preserves fine 2D particle detail through zoom at ${width}×${height}`, async ({
    page,
  }, testInfo) => {
    await page.emulateMedia({ reducedMotion: "reduce", colorScheme: "dark" });
    await page.setViewportSize({ width, height });

    // Sample the centre of the face at display resolution. Wide, blurry
    // stipples can pass a silhouette comparison but lose adjacent-pixel detail.
    async function detail(selector: string) {
      const box = (await page.locator(selector).first().boundingBox())!;
      const clip = {
        x: Math.round(box.x + box.width / 2 - 180),
        y: Math.round(box.y + box.height / 2 - 180),
        width: 360,
        height: 360,
      };
      const png = await page.screenshot({ clip });
      return page.evaluate(async (data) => {
        const img = new Image();
        img.src = "data:image/png;base64," + data;
        await img.decode();
        const { width, height } = img;
        const ctx = new OffscreenCanvas(width, height).getContext("2d")!;
        ctx.drawImage(img, 0, 0);
        const pixels = ctx.getImageData(0, 0, width, height).data;
        const light = (i: number) =>
          (pixels[i] + pixels[i + 1] + pixels[i + 2]) / 3;
        let contrast = 0;
        for (let y = 1; y < height; y++) {
          for (let x = 1; x < width; x++) {
            const i = 4 * (y * width + x);
            contrast += Math.abs(light(i) - light(i - 4));
            contrast += Math.abs(light(i) - light(i - 4 * width));
          }
        }
        return contrast / (2 * (width - 1) * (height - 1));
      }, png.toString("base64"));
    }

    await page.goto("/2D");
    await expect(page.locator(".portrait-2d canvas").first()).toBeVisible();
    await expect(page.locator(".scene-loading")).toHaveCount(0);
    const reference = await detail(".portrait-2d canvas");
    await testInfo.attach("2D reference detail", {
      body: JSON.stringify({ width, height, reference }),
      contentType: "application/json",
    });
    expect(reference).toBeGreaterThan(25);
    await open(page);
    for (let step = 0; step <= 5; step++) {
      if (step) await page.getByLabel("Zoom in", { exact: true }).click();
      const measured = await detail("[data-portrait-frame]");
      const ratio = measured / reference;
      await testInfo.attach(`3D zoom step ${step}`, {
        body: JSON.stringify({ step, measured, reference, ratio }),
        contentType: "application/json",
      });
      expect(ratio, "particle contrast at zoom step " + step).toBeGreaterThan(
        0.74,
      );
      expect(ratio, "particle contrast at zoom step " + step).toBeLessThan(
        1.25,
      );
    }
  });
}

for (const density of [1, 2]) {
  test.describe(`Original portrait at ${density}× pixel density`, () => {
    test.use({
      viewport: { width: 1100, height: 950 },
      deviceScaleFactor: density,
      reducedMotion: "reduce",
      colorScheme: "dark",
    });

    test("the front matches the original glasses, expression and colours", async ({
      page,
    }, testInfo) => {
      await page.goto("/2D");
      await expect(
        page.getByRole("link", { name: "3D", exact: true }),
      ).toHaveAttribute("href", "/");
      const original = page.locator(".portrait-2d canvas").first();
      await expect(original).toBeVisible();
      await expect(page.locator(".scene-loading")).toHaveCount(0);
      await page.mouse.move(1, 1);
      // Align the two optical centres. Compare identical CSS pixels spanning
      // the forehead through the chin, without resizing either portrait.
      const captureFace = async (centre: number) =>
        page.screenshot({
          clip: { x: 350, y: centre - 184, width: 400, height: 464 },
        });
      const source = (await original.boundingBox())!;
      const reference = await captureFace(source.y + source.height / 2 - 5);
      await open(page);
      const box = (await page.locator("[data-portrait-frame]").boundingBox())!;
      const actual = await captureFace(
        box.y + box.height / 2 - Math.round((box.height * 10) / 512),
      );
      const stats = await page.evaluate(
        async (pngs) => {
          const samples = await Promise.all(
            pngs.map(async (png) => {
              const image = new Image();
              image.src = "data:image/png;base64," + png;
              await image.decode();
              const ctx = new OffscreenCanvas(100, 116).getContext("2d")!;
              ctx.imageSmoothingQuality = "high";
              ctx.drawImage(image, 0, 0, 100, 116);
              return ctx.getImageData(0, 0, 100, 116).data;
            }),
          );
          // Compare local detail as well as average colour. A global brightness
          // score could hide a missing smile or the wrong shape of the frames.
          function region(x: number, y: number, width: number, height: number) {
            let sum = 0,
              ref = 0,
              live = 0,
              rr = 0,
              ll = 0,
              cross = 0;
            const [a, b] = samples;
            const count = width * height;
            for (let row = y; row < y + height; row++) {
              for (let col = x; col < x + width; col++) {
                const i = 4 * (row * 100 + col);
                for (let c = 0; c < 3; c++)
                  sum += Math.abs(a[i + c] - b[i + c]);
                const u = a[i] + a[i + 1] + a[i + 2],
                  v = b[i] + b[i + 1] + b[i + 2];
                ref += u;
                live += v;
                rr += u * u;
                ll += v * v;
                cross += u * v;
              }
            }
            return {
              error: sum / (3 * count),
              correlation:
                (cross - (ref * live) / count) /
                Math.sqrt(
                  (rr - (ref * ref) / count) * (ll - (live * live) / count),
                ),
            };
          }
          return {
            face: region(0, 0, 100, 116),
            glasses: region(3, 30, 94, 32),
            mouth: region(25, 78, 50, 22),
          };
        },
        [reference, actual].map((image) => image.toString("base64")),
      );
      await testInfo.attach("2D reference", { body: reference, contentType: "image/png" });
      await testInfo.attach("3D front", { body: actual, contentType: "image/png" });
      await testInfo.attach("front regions", {
        body: JSON.stringify({ density, stats }),
        contentType: "application/json",
      });
      for (const [name, score] of Object.entries(stats)) {
        expect.soft(score.error, name).toBeLessThan(7);
        expect.soft(score.correlation, name).toBeGreaterThan(0.9);
      }
    });
  });
}
