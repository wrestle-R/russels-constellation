import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { brotliDecompressSync } from "node:zlib";
import { isPortraitGlb } from "../app/face/glb";
import { publishedModel } from "../app/face/model-url";

// A mesh-only export is a valid GLB but loses the portrait's point layer.
// Check the exporter layout before accepting a new content-addressed URL.
function inspectPortrait(glb: Buffer) {
  const binary = 20 + glb.readUInt32LE(12);
  if (binary % 4 || binary + 8 > glb.length || glb.readUInt32LE(binary + 4) !== 0x004e4942)
    throw Error("Missing portrait BIN chunk");
  const length = glb.readUInt32LE(binary);
  const model = JSON.parse(glb.toString("utf8", 20, binary));
  if (
    binary + 8 + length !== glb.length ||
    model.buffers?.length !== 1 ||
    model.buffers[0].uri != null ||
    model.buffers[0].byteLength !== length
  )
    throw Error("Expected one complete embedded portrait buffer");

  const index = model.scenes?.[model.scene ?? 0]?.extras?.particleView;
  const points = model.bufferViews?.[index];
  if (!Number.isInteger(index) || !points || points.buffer !== 0)
    throw Error("Missing portrait particle data");
  const offset = points.byteOffset ?? 0;
  // particles.ts reads 12 position bytes, 4 normal/phase and 4 colour/seed.
  if (
    !Number.isSafeInteger(offset) || offset < 0 || offset % 4 ||
    !Number.isSafeInteger(points.byteLength) || points.byteLength <= 0 ||
    points.byteLength % 20 || offset + points.byteLength > length
  )
    throw Error("Invalid portrait particle range or stride");
  return points.byteLength / 20;
}

async function verifyHost(origin: string, glb: Buffer) {
  const request = async (path: string) => {
    const response = await fetch(new URL(path, origin), {
      headers: { "Accept-Encoding": "br" },
      signal: AbortSignal.timeout(90_000),
    });
    if (!response.ok) throw Error(`${path} returned HTTP ${response.status}`);
    return response;
  };
  const page = await request("/face");
  if (!(await page.text()).includes(publishedModel))
    throw Error("The hosted portrait page does not preload this model");
  const model = await request(publishedModel);
  const encoding = model.headers.get("content-encoding");
  const cache = model.headers.get("cache-control");
  if (encoding !== "br" || !model.headers.get("content-type")?.startsWith("model/gltf-binary"))
    throw Error("Expected a Brotli-encoded binary glTF response");
  // Node fetch decodes Content-Encoding before exposing the body.
  if (!glb.equals(new Uint8Array(await model.arrayBuffer())))
    throw Error("Hosted model differs from the local portrait");
  return { host: new URL(page.url).origin, encoding, cache };
}

async function main() {
  const packed = await readFile("public" + publishedModel);
  const glb = brotliDecompressSync(packed);
  const bytes = new Uint8Array(glb).buffer;
  if (!isPortraitGlb(bytes)) throw Error("Invalid packed portrait header");
  const particles = inspectPortrait(glb);
  const sha256 = createHash("sha256").update(glb).digest("hex");
  if (publishedModel !== `/portrait-${sha256.slice(0, 12)}.glb.br`)
    throw Error("Model URL does not match the decoded portrait");

  const source = process.argv[2];
  if (source && !glb.equals(await readFile(source)))
    throw Error("Packed bytes decode to a different portrait");

  const origin = process.env.PORTRAIT_ORIGIN;
  const hosted = origin ? await verifyHost(origin, glb) : undefined;
  console.log(JSON.stringify({
    hosted,
    publishedModel,
    sha256,
    particles,
    packedBytes: packed.length,
    decodedBytes: glb.length,
    sourceCompared: Boolean(source),
  }, null, 2));
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
