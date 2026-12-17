import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { brotliDecompressSync } from "node:zlib";
import { isPortraitGlb } from "../app/face/glb";
import { publishedModel } from "../app/face/model-url";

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

  console.log(JSON.stringify({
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
