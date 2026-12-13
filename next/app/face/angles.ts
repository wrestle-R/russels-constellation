import angles from "./orbit.json";
// Numbering follows the approved studies. The continuous tour starts at
// the front, circles behind the head, then passes above and below the face.
// Yaw, elevation and roll in degrees, then principal point offsets
// in the 512 px camera gate and relative magnification.
export { angles };
export const tour = [
  2, 10, 3, 11, 12, 6, 30, 29, 28, 5, 27, 26, 25, 4, 9, 8, 1, 7, 14, 15, 18, 17,
  16, 13, 19, 22, 23, 24, 21, 20,
];

// Each wheel notch goes to the next study, even when two profiles are
// only a few degrees apart. Limit each Hermite tangent to the harmonic
// mean of its neighbouring steps. A long step then cannot push a short
// one past its endpoint or make the head turn back during a forward scroll.
export function createOrbit(poses = angles) {
  const keys = tour.map((id) => poses[id - 1]);
  const count = keys.length;
  const steps = keys.map((key, i) =>
    key.map((value, axis) => {
      const delta = keys[(i + 1) % count][axis] - value;
      return axis === 0 ? delta - 360 * Math.round(delta / 360) : delta;
    }),
  );
  const slopes = steps.map((step, i) =>
    step.map((next, axis) => {
      const previous = steps[(i + count - 1) % count][axis];
      return previous * next > 0
        ? (2 * previous * next) / (previous + next)
        : 0;
    }),
  );
  return (position: number) => {
    const index = Math.floor(position);
    const i = ((index % count) + count) % count;
    const next = (i + 1) % count;
    const t = position - index;
    if (t === 0) return keys[i];
    return keys[i].map(
      (value, j) =>
        value +
        t * t * (3 - 2 * t) * steps[i][j] +
        t * (1 - t) * ((1 - t) * slopes[i][j] - t * slopes[next][j]),
    );
  };
}

export function angleLabel(index: number) {
  const [yaw, pitch] = angles[index];
  const name =
    index === 4
      ? "Back"
      : [1, 13, 16, 19, 22].includes(index)
        ? "Front"
        : (yaw < 0 ? "Left " : "Right ") + Math.round(Math.abs(yaw)) + "°";
  return (
    String(index + 1).padStart(2, "0") +
    " · " +
    name +
    (Math.abs(pitch) >= 10
      ? (pitch > 0 ? " from above" : " from below") +
        " " +
        Math.round(Math.abs(pitch)) +
        "°"
      : "")
  );
}
