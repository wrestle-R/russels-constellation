import { BufferAttribute, type BufferGeometry } from "three";

// _pigment.a records visibility from the camera that acquired the colour.
// Carry observed colour along the mesh. A correction relative to the local
// albedo can overshoot when it reaches a different material under an occluder.
export function carryPigment(geometry: BufferGeometry) {
  const { _pigment: photo, normal, position } = geometry.attributes;
  const triangles = geometry.index?.array;
  if (!triangles || !photo || !normal) throw Error("Missing surface pigment");

  const n = position.count;
  let field = new Float32Array(n * 4);
  let scratch = new Float32Array(field.length);
  const degree = new Float32Array(n);
  const edges = new Float32Array(triangles.length);
  const next = (i: number) => (i % 3 === 2 ? i - 2 : i + 1);

  for (let i = 0; i < n; i++) {
    const confidence = photo.getW(i);
    // Premultiply so that unobserved vertices don't introduce dark fringes.
    for (let j = 0; j < 3; j++)
      field[i * 4 + j] = confidence * photo.getComponent(i, j);
    field[i * 4 + 3] = confidence;
  }
  for (let e = 0; e < triangles.length; e++) {
    const a = triangles[e],
      b = triangles[next(e)];
    let alignment = 0,
      distance = 0;
    for (let j = 0; j < 3; j++) {
      alignment += normal.getComponent(a, j) * normal.getComponent(b, j);
      distance +=
        (position.getComponent(a, j) - position.getComponent(b, j)) ** 2;
    }
    // In metres. Suppress transport over a crease or a long closing face.
    const weight = Math.max(0, alignment) ** 4 / (1 + distance / 0.000025);
    edges[e] = weight;
    degree[a] += weight;
    degree[b] += weight;
  }
  for (let pass = 0; pass < 6; pass++) {
    scratch.fill(0);
    for (let e = 0; e < triangles.length; e++) {
      const a = 4 * triangles[e],
        b = 4 * triangles[next(e)];
      for (let j = 0; j < 4; j++) {
        scratch[a + j] += edges[e] * field[b + j];
        scratch[b + j] += edges[e] * field[a + j];
      }
    }
    for (let i = 0; i < n; i++) {
      const pin = photo.getW(i);
      const transfer = (1 - pin) / (1 + degree[i]);
      for (let j = 4 * i; j < 4 * i + 4; j++)
        scratch[j] = field[j] * pin + (scratch[j] + field[j]) * transfer;
    }
    [scratch, field] = [field, scratch];
  }
  geometry.setAttribute("transport", new BufferAttribute(field, 4));
}
