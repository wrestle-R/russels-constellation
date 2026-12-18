import { MathUtils, type BufferGeometry } from "three";

// The frontal fit includes frame shadows in both the Head's colour and
// its directional lighting. Reconstruct the broad shadow along the skin
// before rendering grain, leaving the glasses and their depth untouched.
export function restoreContactColor(geometry: BufferGeometry) {
  const { position, color, _pigment: photo, _fill, _bounce } = geometry.attributes;
  const index = geometry.index?.array;
  if (!index || !photo || !color) return;

  const smooth = MathUtils.smoothstep;
  const mix = new Float32Array(position.count);
  const active: number[] = [];
  for (let i = 0; i < position.count; i++) {
    // Same 0.2 mm model coordinates as the skin shader.
    const y = position.getY(i) / 0.0002;
    if (y < -146 || y > 111) continue;
    const x = Math.abs(position.getX(i) / 0.0002 - 7);
    const z = position.getZ(i) / 0.0002;
    const arm = smooth(x, 176, 232) * smooth(z, -135, -45) *
      (1 - smooth(Math.abs(y - 20), 48, 91));
    const rim = smooth(z, 150, 245) * smooth(x, 12, 59) *
      (1 - smooth(Math.abs(y + 60), 46, 86));
    const bridge = smooth(z, 305, 366) * (1 - smooth(x, 44, 86)) *
      (1 - smooth(Math.abs(y + 12), 38, 79));
    const contact = Math.max(arm, rim, bridge);
    if (contact <= 0) continue;
    // The bridge casts a dark stripe even on fully sampled skin. Retain
    // the observed photo itself, but remove its imprint from the base.
    const observed = smooth(photo.getW(i), 0.1, 1);
    mix[i] = contact * (1 - 0.82 * observed * (1 - bridge));
    active.push(i);
  }

  // Each interior edge belongs to two opposite triangles. Accumulate
  // only outgoing neighbours of the active vertices. The fixed boundary
  // supplies colour without transporting it across gaps to other meshes.
  const edges: number[] = [];
  const degree = new Uint16Array(position.count);
  for (let t = 0; t < index.length; t += 3) {
    for (let j = 0; j < 3; j++) {
      const a = index[t + j];
      if (!mix[a]) continue;
      edges.push(a, index[t + ((j + 1) % 3)]);
      degree[a]++;
    }
  }

  let field = new Float32Array(position.count);
  let next = new Float32Array(position.count);
  function diffuse(steps: number) {
    next.set(field);
    for (let step = 0; step < steps; step++) {
      for (const i of active) next[i] = field[i];
      for (let e = 0; e < edges.length; e += 2)
        next[edges[e]] += field[edges[e + 1]];
      for (const i of active) next[i] /= 1 + degree[i];
      [field, next] = [next, field];
    }
  }

  for (let c = 0; c < 3; c++) {
    for (let i = 0; i < position.count; i++)
      field[i] = color.getComponent(i, c) ** 0.4545;
    diffuse(32);
    for (const i of active) {
      const base = color.getComponent(i, c) ** 0.4545;
      const value = MathUtils.lerp(base, field[i], mix[i]);
      color.setComponent(i, c, value ** (1 / 0.4545));
    }
  }

  // Filter the signed lighting coefficients in their linear domain.
  // Leave the renderer's analytic contact shadow in place and retain
  // part of the broad fitted response as the light moves over the skin.
  for (const light of [_fill, _bounce]) {
    if (!light) continue;
    for (let c = 0; c < light.itemSize; c++) {
      for (let i = 0; i < position.count; i++) field[i] = light.getComponent(i, c);
      diffuse(12);
      for (const i of active) {
        const value = MathUtils.lerp(light.getComponent(i, c), 0.6 * field[i], mix[i]);
        light.setComponent(i, c, value);
      }
    }
  }
}
