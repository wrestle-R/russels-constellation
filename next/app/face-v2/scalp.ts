import { BufferAttribute, MathUtils, type BufferGeometry } from "three";

// Both meshes use the same model coordinates. The swept curls taper back
// into the scalp at both ends, where their packed gloss falls to zero.
// Rasterize their contact shadows once so a turn cannot slide the hairline.
export function rootCoverage(head: BufferGeometry, curls: BufferGeometry) {
  const hair = curls.attributes.position;
  const flow = curls.attributes._flow;
  const skin = head.attributes.position;
  const coverage = new Float32Array(skin.count);
  const radius = 7;
  curls.computeBoundingBox();
  const bounds = curls.boundingBox!.clone();
  // Use 3 mm cells on the fitted model, with a bound on the volume if
  // the asset is rescaled. Pad every axis before flattening grid indices
  // so even the outermost root can write its entire shadow kernel.
  const span = Math.max(
    bounds.max.x - bounds.min.x,
    bounds.max.y - bounds.min.y,
    bounds.max.z - bounds.min.z,
  );
  const cell = Math.max(0.003, span / 80);
  bounds.expandByScalar(cell * (radius + 1));
  const { min, max } = bounds;
  const nx = Math.ceil((max.x - min.x) / cell) + 1;
  const ny = Math.ceil((max.y - min.y) / cell) + 1;
  const nz = Math.ceil((max.z - min.z) / cell) + 1;
  const plane = nx * ny;
  const field = new Float32Array(plane * nz);
  const roots = new Set<number>();
  const falloff = Array.from(
    { length: radius ** 2 + 1 },
    (_, d2) => 1 - MathUtils.smoothstep(Math.sqrt(d2), 3, radius),
  );

  for (let i = 0; i < hair.count; i++) {
    if (flow.getW(i) !== 0) continue;
    const root =
      Math.round((hair.getX(i) - min.x) / cell) +
      nx * Math.round((hair.getY(i) - min.y) / cell) +
      plane * Math.round((hair.getZ(i) - min.z) / cell);
    // Multiple fibres of a lock often share one root cell.
    if (roots.has(root)) continue;
    roots.add(root);
    for (let z = -radius; z <= radius; z++) {
      for (let y = -radius; y <= radius; y++) {
        const row = root + z * plane + y * nx;
        for (let x = -radius; x <= radius; x++) {
          const d2 = x * x + y * y + z * z;
          if (d2 < falloff.length)
            field[row + x] = Math.max(field[row + x], falloff[d2]);
        }
      }
    }
  }

  for (let i = 0; i < skin.count; i++) {
    const x = (skin.getX(i) - min.x) / cell;
    const y = (skin.getY(i) - min.y) / cell;
    const z = (skin.getZ(i) - min.z) / cell;
    if (x < 0 || y < 0 || z < 0 || x >= nx - 1 || y >= ny - 1 || z >= nz - 1)
      continue;
    const ix = Math.floor(x),
      iy = Math.floor(y),
      iz = Math.floor(z);
    const index = ix + iy * nx + iz * plane;
    const dx = x - ix,
      dy = y - iy,
      dz = z - iz;
    for (let j = 0; j < 8; j++) {
      const at = index + (j & 1) + (j & 2 ? nx : 0) + (j & 4 ? plane : 0);
      coverage[i] +=
        field[at] *
        (j & 1 ? dx : 1 - dx) *
        (j & 2 ? dy : 1 - dy) *
        (j & 4 ? dz : 1 - dz);
    }
  }
  return new BufferAttribute(coverage, 1);
}
