import { expect, test } from "@playwright/test";
import { portraitDisplayPositions } from "../lib/portrait-detail";

test("spreading the grain preserves song positions, depth and cell centres", () => {
  const width = 1230;
  const height = 1278;
  const points: number[] = [];
  // Use different columns and rows so swapping axes or normalising both
  // by width changes the result. The three samples span one occupied cell.
  for (const offset of [0, 0.7, 1.4]) {
    const x = 2.1 * 100 + offset;
    const y = 2.1 * 431 + 1.4 - offset;
    points.push((x - width / 2) / height, 0.5 - y / height, offset);
  }
  const source = new Float32Array(points);
  const original = source.slice();
  const display = portraitDisplayPositions(source, width, height);
  expect(source).toEqual(original);
  expect(display).toEqual(portraitDisplayPositions(source, width, height));
  expect(display.length).toBe(source.length);
  const x = (i: number) => display[3 * i] * height + width / 2;
  const y = (i: number) => (0.5 - display[3 * i + 1]) * height;
  expect(x(2) - x(0)).toBeCloseTo(2.1, 3);
  expect(y(0) - y(2)).toBeCloseTo(2.1, 3);
  expect((x(0) + x(1) + x(2)) / 3).toBeCloseTo(210.7, 3);
  expect((y(0) + y(1) + y(2)) / 3).toBeCloseTo(905.8, 3);
  for (let i = 2; i < source.length; i += 3) expect(display[i]).toBe(source[i]);
});
