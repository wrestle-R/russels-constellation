"""Contour, beard and strand detail after multiview registration.

Each curl bundle consists of five main strands, two flyaways and two fine
companion hairs. Each strand has two end caps after its last ring.
"""

import numpy as np
from numpy import cos, exp, pi, sin
from portrait_registration import recompute_normals
from portrait_studies import smooth
from scipy.ndimage import gaussian_filter1d
from scipy.spatial import cKDTree


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def round_neck(vertices, sides):
    """Roll the throat into the underside before fitting the front silhouette."""
    rings = vertices[1:-1].reshape(-1, sides, 3)[-105:]
    original = rings / 0.0002
    shape = original.copy()
    x, y, z = shape.transpose(2, 0, 1)
    t = np.arange(-len(rings), 0)[:, None]
    angle = np.arange(sides)[None, :] * (2 * pi / sides)
    angle -= 0.44 * sin(angle)
    lateral, front = sin(angle), cos(angle)
    side = smooth(t, -103, -55)
    taper = smooth(t, 0, -27)
    base = smooth(t, -78, -33)
    # Carry the sides of the neck under the ear cushions and round the
    # rear quarter. Keep the centre of the lowest rings on the cap axis.
    x += (
        lateral
        * side
        * taper
        * (6 + 15 * smooth(front, 0.16, -0.50) + 9 * smooth(t, -53, -28))
    )
    x -= 3.2 * side * taper * base
    x += lateral * 7 * exp(-(((t + 70.0) / 24.0) ** 2)) * smooth(front, 0.44, -0.08)
    y += base * taper * (1 + 16 * smooth(front, 0.08, -0.72) - 12 * lateral * lateral)
    y += 11 * base * (1 - taper)
    z += base * taper * (3 + 15 * smooth(front, -0.42, -0.94))
    # Smooth along the circumference and across the profile separately.
    blend = smooth(t, -103, -74) * smooth(t, 0, -17)
    shape = gaussian_filter1d(shape, 4.2, axis=1, mode="wrap")
    fair = gaussian_filter1d(shape, 6.2, axis=0, mode="nearest")
    shape += (fair - shape) * blend[:, :, None] * 0.84
    rings[:] += (shape - original) * 0.0002 * smooth(t, -105, -89)[:, :, None]
    vertices[-1, 1] += 0.0002 * 11


def separate_strands(meshes, curl_sections):
    rng = np.random.default_rng(3625)
    curls = meshes["Curls"][0]
    start = 0
    for i, (count, width) in enumerate(curl_sections):
        end = start + count * width
        ring = curls[start:end].reshape(count, width, 3)
        center = ring.mean(1)
        a = unit(np.gradient(gaussian_filter1d(center, 0.55, axis=0), axis=0))
        lift = unit(center - [0, 0.020, -0.013])
        across = unit(np.cross(a, lift))
        radial = unit(np.cross(across, a))
        t = np.linspace(0, 1, count)
        phase, frequency, amp = rng.uniform([0.0, 6.0, 0.47], [2 * pi, 13.0, 1.3])
        weight = sin(t * pi) ** 0.66
        strand = i % 9
        spread = [1.6, 3.5, 4.6, 5.3, 3.8, 8.0, 7.2, 7.3, 8.6][strand] * amp
        curl = sin(t * frequency + phase) + 0.38 * cos(2.2 * frequency * t + phase)
        bend = cos(0.79 * t * frequency + phase * 0.68)
        drift = (
            (across * curl[:, None] + radial * (0.77 * bend[:, None]))
            * weight[:, None]
            * spread
        )
        # Restrict stray hairs at the boundary of the original cutout.
        drift *= (0.44 + 0.56 * smooth(abs(lift[:, 2]), 0.23, 0.46))[:, None]
        # Keep a broad dark body below finer, splayed strands. Broaden across
        # the scalp, tapering into the existing roots and the ends of each curl.
        variation = [1.32, 1.16, 0.91, 0.90, 0.92, 0.92, 0.98, 0.86, 0.85][
            strand
        ] + 0.11 * weight * bend
        offset = ring - center[:, None]
        distance = (offset * across[:, None]).sum(2, keepdims=True)
        broadening = [1.29, 0.74, 0.36, 0.14, 0.0, 0.0, 0.0, 0.0, 0.0][strand] * weight
        section = (
            offset * variation[:, None, None]
            + distance * across[:, None] * broadening[:, None, None]
        )
        if strand < 3:
            drift += radial * (-[1.9, 0.52, 0.2][strand] * weight[:, None])
        ring[:] = center[:, None] + section + drift[:, None] * 0.0002
        start = end + 2
