import { expect, test } from "@playwright/test";

// A failed mesh program can leave the particle cloud visible and the UI
// interactive. Page errors alone don't tell us whether each program linked.
for (const path of ["/face", "/2D"]) {
  test(`${path} links every WebGL program it renders`, async ({ page }) => {
    await page.addInitScript(() => {
      const links: string[] = [];
      Object.assign(window, { portraitLinks: links });
      const gl = WebGL2RenderingContext.prototype;
      const link = gl.linkProgram;
      gl.linkProgram = function (program: WebGLProgram) {
        link.call(this, program);
        links.push(this.getProgramParameter(program, this.LINK_STATUS)
          ? "linked"
          : this.getProgramInfoLog(program) || "link failed");
      };
    });
    await page.goto(path);
    await expect(page.locator("canvas").first()).toBeVisible();
    await expect(page.locator(".scene-loading")).toHaveCount(0);
    if (path === "/face") {
      await page.getByLabel("Portrait angle").selectOption("19");
    } else {
      await page.getByRole("button", { name: "Make a cheeky face" }).click();
    }
    const programs = () => page.evaluate(() =>
      (window as Window & { portraitLinks?: string[] }).portraitLinks ?? [],
    );
    await expect.poll(async () => (await programs()).length).toBeGreaterThan(0);
    expect((await programs()).filter((result) => result !== "linked")).toEqual([]);
  });
}
