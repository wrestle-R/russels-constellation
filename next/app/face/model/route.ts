import { readFile } from "node:fs/promises";
import path from "node:path";

export async function GET(request: Request) {
  if (
    process.env.NODE_ENV !== "development" ||
    !/^(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$/i.test(
      request.headers.get("host") ?? "",
    )
  ) {
    return new Response(null, { status: 404 });
  }
  try {
    const data = await readFile(path.join(process.cwd(), "data/portrait.glb"));
    return new Response(new Uint8Array(data), {
      headers: {
        "Content-Type": "model/gltf-binary",
        "Cache-Control": "private, no-store",
        "Cross-Origin-Resource-Policy": "same-origin",
      },
    });
  } catch {
    return new Response(null, { status: 404 });
  }
}
