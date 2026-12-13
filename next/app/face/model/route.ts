import { readFile } from "node:fs/promises";
import path from "node:path";
import { redirect } from "next/navigation";
import { publishedModel } from "../model-url";

export async function GET(request: Request) {
  // Only local development can preview a newly fitted, unpublished mesh.
  if (process.env.NODE_ENV !== "development") redirect(publishedModel);
  if (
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
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === "ENOENT")
      redirect(publishedModel);
    return new Response(null, { status: 404 });
  }
}
