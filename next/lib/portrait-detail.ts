// portrait.bin scatters dots over the first 1.4 pixels of each 2.1px cell.
// The empty strips between cells form a grid as the portrait scales. Spread
// each offset across the full pitch, keeping the original centre of mass.
function spreadOffset(pixel: number) {
  const pitch = 2.1;
  const centre = 0.7 + pitch * Math.round((pixel - 0.7) / pitch);
  return (pixel - centre) * 0.5;
}

export function portraitDisplayPositions(
  positions: Float32Array,
  width: number,
  height: number,
) {
  // Only move the rendered dots. Song assignments, local colour and headset
  // groups still use the original source coordinates.
  const display = positions.slice();
  for (let i = 0; i < display.length; i += 3) {
    const x = positions[i] * height + width / 2;
    const y = (0.5 - positions[i + 1]) * height;
    display[i] += spreadOffset(x) / height;
    display[i + 1] -= spreadOffset(y) / height;
  }
  return display;
}

// Find the local diffuse tone in the original portrait, before any expression
// or motion. Weight only occupied samples so gaps around curls and the frame
// don't turn into bright outlines against the background.
export function portraitDetail(
  positions: Float32Array,
  colors: Float32Array,
  width: number,
  height: number,
) {
  const radius = 18; // source pixels
  const stride = Math.ceil(width / radius) + 2;
  const cells = stride * (Math.ceil(height / radius) + 2);
  const light = new Float32Array(cells);
  const weight = new Float32Array(cells);
  const gain = new Float32Array(positions.length / 3);

  // Deposit luminance on a coarse grid, then interpolate it back at each
  // dot. The two linear filters give a smooth neighbourhood in linear time.
  for (let pass = 0; pass < 2; pass++) {
    for (let i = 0; i < gain.length; i++) {
      const at = i * 3;
      const x = Math.max(0, positions[at] * height + width / 2) / radius;
      const y = ((0.5 - positions[at + 1]) * height) / radius;
      const left = Math.floor(x),
        top = Math.floor(y);
      const dx = x - left,
        dy = y - top;
      const luma =
        0.299 * colors[at] + 0.587 * colors[at + 1] + 0.114 * colors[at + 2];
      let sum = 0,
        total = 0;
      for (let j = 0; j < 4; j++) {
        const cell = (top + (j >> 1)) * stride + left + (j & 1);
        const w = (j & 1 ? dx : 1 - dx) * (j & 2 ? dy : 1 - dy);
        if (pass === 0) {
          light[cell] += w * luma;
          weight[cell] += w;
        } else {
          sum += w * light[cell];
          total += w * weight[cell];
        }
      }
      if (pass === 1) {
        const mean = sum / Math.max(total, 1e-6);
        const detail = (luma - mean) / (0.16 + mean);
        gain[i] = 1 + Math.max(-0.13, Math.min(0.22, detail * 0.55));
      }
    }
  }
  return gain;
}

// The radial falloff below covers 0.3074 * diameter² pixels. Below two
// pixels, share that mass between the four neighbouring pixel centres.
// Opposite smoothstep weights sum to one, including during a slow zoom.
export const dotCoverage = `
  varying float diameter;
  float coverage() {
    vec2 delta = (gl_PointCoord - .5) * max(2., diameter);
    vec2 w = 1. - smoothstep(vec2(0.), vec2(1.), abs(delta));
    float small = w.x * w.y * .3074 * diameter * diameter;
    float disc = 1. - smoothstep(.3, .92, 2. * length(delta) / diameter);
    return min(1., mix(small, disc, smoothstep(1.25, 2.25, diameter)));
  }
`;
