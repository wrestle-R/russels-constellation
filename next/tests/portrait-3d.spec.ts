import { test, expect } from "@playwright/test";
import { angles, createOrbit, tour } from "../app/face/angles";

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
