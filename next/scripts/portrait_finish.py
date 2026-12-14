"""Finish the registered portrait in model space before the final ray trace.

The contour fit is shared by all parts. Reconstruct the manufactured sections
after it, so the crown padding, arm and earcups retain their cross-sections.
Coordinates in the fitting functions use 0.2 mm sculpt units.
"""

import numpy as np
from numpy import cos, pi, sin
from portrait_detail import unit
from portrait_registration import recompute_normals
from portrait_studies import smooth
from portrait_surface import unfold_surface
from scipy.ndimage import gaussian_filter1d as smooth_curve
from scipy.ndimage import maximum_filter
from scipy.sparse import csr_matrix
from scipy.spatial import cKDTree


def refine_muzzle(meshes, amount=1):
    def peak(d, r):
        return np.exp(-((d / r) ** 2))

    for name in ["Head", "Stubble"]:
        vertices, normals, _, faces = meshes[name]
        x, y, z = vertices.T / 0.0002
        t = -y
        wide = abs(x - 8)
        tip = peak(wide, 55) * smooth(z, 411, 469)
        # A rounder tip at the lower edge where the septum meets the wings.
        delta = tip * (8.3 * peak(t - 159, 16) - 3.8 * peak(t - 126, 21) - 1.8 * peak(t - 102, 35))
        delta += peak(wide - 60, 24) * smooth(z, 371, 425) * 3.9 * peak(t - 171, 17)
        # Restore lip projection with a distinct line at the closed smile.
        face = smooth(z, 290, 364) * (1 - smooth(wide, 90, 154))
        lip = t - 288.2 + 23 * ((x - 8) / 144) ** 2
        delta += face * (
            6.0 * peak(lip + 26, 19)
            + 4.4 * peak(lip - 14, 14)
            - 3.0 * peak(lip, 5.8)
            - 3.2 * peak(lip - 45, 17)
        )
        delta += face * (2.2 * peak(t - 404, 37) - 5.2 * peak(t - 448, 35))
        delta += peak(wide - 125, 38) * smooth(z, 290, 350) * (3.0 * peak(lip + 7, 20) - 6.0 * peak(lip, 8))
        delta *= amount
        # The source is perspective projected. Moving along its rays
        # preserves every front landmark while refining the profile.
        ratio = 1.0 - delta / (13500 - z)
        vertices[:, 0] *= ratio
        vertices[:, 1] *= ratio
        vertices[:, 2] += delta * 0.0002
        recompute_normals(vertices, normals, faces)


def round_profile(meshes, amount=1.0):
    # Gentle correction to the diagonal profile of the tip and philtrum.
    for name in ["Head", "Stubble"]:
        vertices, normals, _, faces = meshes[name]
        x, y, z = vertices.T / 0.0002
        t = -y
        width = abs(x - 8)

        def bell(d, r):
            return np.exp(-((d / r) ** 2))

        front = smooth(z, 375, 464)
        tip = bell(width, 50) * front
        delta = tip * (5.5 * bell(t - 131, 18) - 10.8 * bell(t - 158, 11.6) + 6.5 * bell(t - 176, 11))
        delta += bell(width - 72, 18) * smooth(z, 374, 433) * (3 * bell(t - 160, 14) - 5 * bell(t - 171, 11))
        delta -= bell(width, 34) * smooth(z, 377, 431) * bell(t - 218, 17) * 8
        lip = t - 288.2 + 23 * ((x - 8) / 144) ** 2
        zone = smooth(z, 323, 381) * (1 - smooth(width, 60, 122))
        delta += zone * (6.0 * bell(lip + 40, 18.2) - 6.3 * bell(lip + 21, 13.0) - 2.1 * bell(lip + 8, 6.5))
        delta *= amount
        ratio = 1.0 - delta / (13500 - z)
        vertices[:, 0] *= ratio
        vertices[:, 1] *= ratio
        vertices[:, 2] += delta * 0.0002
        recompute_normals(vertices, normals, faces)
