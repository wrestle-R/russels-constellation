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
