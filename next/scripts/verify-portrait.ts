import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { brotliDecompressSync } from "node:zlib";
import { isPortraitGlb } from "../app/face/glb";
import { publishedModel } from "../app/face/model-url";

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
    packedBytes: packed.length,
    decodedBytes: glb.length,
    sourceCompared: Boolean(source),
  }, null, 2));
}

main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
});
