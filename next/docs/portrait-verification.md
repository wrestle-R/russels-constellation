# Verifying the portrait

Run the commands from `next/` with dependencies installed. Use a browser with WebGL 2. Record its version, graphics adapter and device pixel ratio when comparing grain across runs.

## Check the model and production build

```sh
npm run portrait:verify
npm run typecheck -- --incremental false
npm run build
npm run test:production
```

The verifier decompresses the published asset, checks its GLB header and embedded particle range, and matches the filename to the first 12 hex digits of the decoded SHA-256. If you have the private source model, run `npm run portrait:verify -- data/portrait.glb` to compare every byte.

Playwright starts the built app on a fresh loopback port and runs one worker. Set `PORTRAIT_TEST_PORT` to change the default port of 33969. Set `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` to use a system Chrome installation. To run just the portrait specs after building, use `npm run test:production -- portrait-`.

Open the latest HTML report with `npx playwright show-report output/production-tests/report`. Archive this directory and its sibling `results.json` and `artifacts/` before another run. Keep traces, reference images and test reports private.

## Read the comparisons

- The 30-view test reads the private studies `output/face-concepts-v2/angle-01.png` through `angle-30.png`. An absent directory skips this test. Check the skip count. The study attachments show each view, the means and the five largest errors at each resolution. The loop must return to the same pixels.
- The front tests attach matching crops from the live `/2D` and `/face` pages at pixel ratios 1 and 2. Inspect the face, glasses and mouth separately. For comparisons across revisions keep a separate copy of the original reference at the same resolution and framing.
- The zoom tests record the live 2D reference detail and each 3D ratio. A reference at or below 25 stops that comparison before any zoom step. Check the 2D grain test for bands and loss of dot separation.
- For motion, turn slowly through front in both directions and return with Reset. Check the mouth, lens coverage, cheek tone and hairline at normal speed. A pair of identical resting frames cannot rule out shimmer between frames.

## Capture a candidate locally

With `npm run dev` running, choose a fresh output folder for each model and density.

```sh
node scripts/capture-portrait-fit.cjs data/portrait.glb output/fit-1x
node scripts/capture-portrait-fit.cjs data/portrait.glb output/fit-2x --high-dpi
```

The browser intercepts the development model request. Each folder contains 30 views and a `bounds.json` with the model hash, browser version, frame size and pixel ratio. Keep these captures separate from the private studies.

## Check a deployment

Set `PORTRAIT_ORIGIN` to the deployed HTTPS origin and run `npm run portrait:verify` again. This checks the page for the versioned model URL, verifies the response headers and compares the decoded bytes with the local asset. Check the deployment commit separately since renderer changes can share a model. Open both routes on desktop and phone, switch angles, zoom, reset and rotate the phone.
