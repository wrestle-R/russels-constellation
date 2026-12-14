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


def trim(meshes, amount=1.0):
    def peak(p, at, width):
        return np.exp(-(((p - at) / width) ** 2))

    def shades(key):
        return meshes[key][2] ** (1.0 / 2.2)

    def commit(key, color):
        linear = meshes[key][2]
        tone = (1.0 - amount) * (linear ** (1.0 / 2.2)) + amount * color
        linear[:] = np.rint(65535 * np.clip(tone, 0, 1) ** 2.2) / 65535

    rims = shades("Frames")
    v = meshes["Frames"][0].reshape(2, 22, 162, 3)
    top = smooth(v[:, :, :, 1], -0.008, 0.009)
    rim = np.arange(22)[None, :, None]
    lit = (0.5 + 0.5 * top) * peak(rim, 3.8, 0.87) + (0.40 + 0.28 * (1.0 - top)) * peak(rim, 7.7, 0.79)
    cut = (1.0 - 0.58 * top) * peak(rim, 10.1, 1.4)
    shaped = rims.reshape(v.shape)
    shaped *= 1.0 - 0.34 * cut[:, :, :, None]
    shaped += lit[:, :, :, None] * [0.261, 0.245, 0.228]
    commit("Frames", rims)
    shell = shades("Headphone shells")
    for side in np.split(shell, 2):
        rings = side[1:-1].reshape(-1, 164, 3)
        v = np.linspace(0, 1, len(rings) + 2)[1:-1, None, None]
        theta = (np.arange(164) * 2 * np.pi / 164)[None, :, None]
        upper = 0.5 - 0.48 * np.cos(theta)
        # Follow the seams with a narrow highlight on the side facing the softbox.
        lit = 0.23 + 0.77 * upper
        for seam, edge, radius in [(0.377, 0.406, 0.010), (0.749, 0.727, 0.0105), (0.191, 0.21, 0.009)]:
            rings *= 1.0 - 0.62 * peak(v, seam, 0.012)
            rings += np.array([0.31, 0.293, 0.278]) * peak(v, edge, radius) * lit
        rings += 0.29 * peak(v, 0.793, 0.008) * (0.68 - 0.43 * upper)
        rings += 0.12 * peak(v, 0.625, 0.035) * upper
    commit("Headphone shells", shell)
    band = shades("Headband")
    lines = band[:-2].reshape(-1, 40, 3)
    theta = np.arange(40)[None, :, None]
    lines += 0.175 * peak(theta, 5.3, 1.27) + 0.11 * peak(theta, 34, 1.26)
    arc = abs(np.linspace(-np.pi / 2, np.pi / 2, len(lines)))[:, None, None]
    for groove in [0.93, 1.04, 1.15]:
        lines *= 1.0 - 0.56 * peak(arc, groove, 0.009)
        lines += 0.17 * peak(arc, groove - 0.013, 0.009)
    commit("Headband", band)
