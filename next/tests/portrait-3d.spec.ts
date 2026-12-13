import { existsSync } from "node:fs";
import { test, expect } from "@playwright/test";
import { angles, createOrbit, tour } from "../app/face/angles";

const local = existsSync("data/portrait.glb");

test("the downloadable GLB has rigid mesh parts without morphs or image layers", async ({
  request,
}) => {
  test.skip(!local, "Requires the private model");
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
    }
  }
});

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
