import { defineConfig } from "@playwright/test";
import base from "./playwright.config";

const port = Number(process.env.PORTRAIT_TEST_PORT ?? 33969);
if (!Number.isInteger(port) || port < 1 || port > 65535)
  throw Error("Invalid PORTRAIT_TEST_PORT");
const baseURL = `http://127.0.0.1:${port}`;
const output = "output/production-tests";

// Always launch the build under test. A running dev server can serve a
// different model and development-only controls.
export default defineConfig({
  ...base,
  outputDir: `${output}/artifacts`,
  reporter: [
    ["list"],
    ["json", { outputFile: `${output}/results.json` }],
    ["html", { outputFolder: `${output}/report`, open: "never" }],
  ],
  use: {
    ...base.use,
    baseURL,
    trace: "retain-on-failure",
    launchOptions: {
      executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined,
      args: ["--enable-gpu", "--use-gl=angle", "--use-angle=gl"],
    },
  },
  webServer: {
    command: `npm run start -- --hostname 127.0.0.1 --port ${port}`,
    url: baseURL,
    reuseExistingServer: false,
    timeout: 60000,
  },
});
