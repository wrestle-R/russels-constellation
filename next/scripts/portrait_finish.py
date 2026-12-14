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


def sunlight(meshes, samples=96):
    """Estimate the fraction of a cosine-weighted hemisphere that is unobstructed."""
    p = np.vstack([m[0] for m in meshes.values()]).astype("f") / 0.0002
    n = np.vstack([m[1] for m in meshes.values()]).astype("f")
    n /= np.maximum(0.001, np.linalg.norm(n, axis=1, keepdims=True))
    total = np.zeros(len(p), "f")
    visible = np.zeros(len(p), "f")
    # A spherical Fibonacci sequence supplies the same well-spaced directions to every part.
    resolution = 1024
    for i in range(samples):
        phi = i * np.pi * (3 - np.sqrt(5))
        y = 1 - (2 * i + 1) / samples
        r = np.sqrt(1 - y * y)
        light = np.asarray([r * np.sin(phi), y, r * np.cos(phi)], "f")
        right = np.asarray([np.cos(phi), 0, -np.sin(phi)], "f")
        up = np.cross(light, right)
        x, y, z = np.einsum("ij,kj->ik", np.asarray([right, up, light]), p)
        u = np.rint(x * (resolution / 1515) + resolution / 2).astype("i")
        v = np.rint(y * (resolution / 1515) + resolution / 2).astype("i")
        depth = np.full((resolution, resolution), -850, dtype="f")
        np.maximum.at(depth, (v, u), z)
        # Dilate each splat by 1.5 sculpt units, less than the diameter of a skin grain.
        depth = maximum_filter(depth, size=3)
        w = np.maximum(0, np.einsum("ij,j->i", n, light))
        bias = 1.68 / np.maximum(0.16, w)
        shadow = np.clip((depth[v, u] - z - bias) * 0.43, 0, 1)
        total += w
        visible += w * (1 - shadow)
    return visible / np.maximum(total, 1e-5)


def adjacency(n, faces):
    x = faces.ravel()
    y = faces[:, [1, 2, 0]].ravel()
    graph = csr_matrix((np.ones(len(x), "f"), (x, y)), shape=(n, n))
    degree = graph.sum(1).A1
    return graph.multiply((1 / np.maximum(degree, 1))[:, None]).tocsr()


def laplace(a, mat, n=1):
    for _ in range(n):
        a = 0.5 * (a + mat @ a)
    return a


def shade(meshes, ao, fill, amount=1.0, detail=1.0, accents=1.0):
    cursor = 0
    for name, (p, n, c, tri) in meshes.items():
        count = len(p)
        section = slice(cursor, cursor + count)
        cursor += count
        a = ao[section]
        graph = adjacency(count, tri)
        a = laplace(a, graph, 2)
        tint = np.power(c, 1 / 2.2)
        diff = a - laplace(a, graph, 16)
        narrow = laplace(tint, graph, 2)
        wide = laplace(narrow, graph, 17)
        local = narrow - wide
        x, y, z = p.T / 0.0002
        if name == "Head":
            # Sharpen the light across the brow, nose, smile and chin.
            w = smooth(z, 130.0, 255.0) * smooth(y, -460, -343) * smooth(y, 324, 232)
            w = w * smooth(abs(x), 305, 212)
            # Avoid the hidden eye sockets and regions already shaded by the glasses.
            w *= 1 - smooth(y, -93, -47) * smooth(y, 109, 64) * smooth(abs(x), 59, 108)
            applied = amount * w * (0.47 * diff + 0.215 * (smooth(a, 0.33, 0.94) - 0.89))
            contrast = detail * (w * 0.85 + 0.08)
        elif name == "Curls":
            applied = amount * (0.35 * diff + 0.32 * (smooth(a, 0.1, 0.83) - 0.27))
            contrast = detail * 0.54
        elif name == "Stubble":
            applied = amount * 0.4 * (smooth(a, 0.12, 0.81) - 0.25)
            contrast = detail * 0.22
        elif name in ("Frames", "Amber lenses", "Temples", "Bridge", "Hinges"):
            applied = amount * (0.54 * diff + 0.38 * (smooth(a, 0.23, 0.98) - 0.8))
            contrast = detail * 0.69
        else:
            applied = amount * (0.5 * diff + 0.34 * (smooth(a, 0.25, 0.90) - 0.75))
            contrast = detail * 0.78
        contrast = np.asarray(contrast)
        tint += contrast[..., None] * np.clip(local, -0.12, 0.13)
        tint += applied[:, None] * (0.16 + 0.53 * tint)
        c[:] = np.rint(65535 * np.clip(tint, 0, 1) ** 2.2) / 65535


def contact_shadows(m, fill, ao, strength=0.72):
    # Shape the actual contact shadows, keeping individual specular glints.
    orig = {k: v[2].copy() for k, v in m.items()}
    shade(m, ao, fill, 1, 1)
    for name, (p, n, c, tri) in m.items():
        f = {
            "Head": 0.55,
            "Curls": 0.28,
            "Stubble": 0.42,
            "Amber lenses": 1.13,
            "Bridge": 0.45,
            "Ears": 0,
            "Eyes": 0,
            "Eyelids": 0,
            "Lashes": 0,
        }.get(name, 0.87) * strength
        mix = c ** (1 / 2.2) - orig[name] ** (1 / 2.2)
        c[:] = np.rint(np.clip(orig[name] ** (1 / 2.2) + f * mix, 0, 1) ** 2.2 * 65535) / 65535
