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


def refine_profile(meshes, curl_sections):
    """Shape the fitted profile before projecting the original front particles."""

    def bell(t, at, width):
        return exp(-(((t - at) / width) ** 2))

    for key in ("Head", "Stubble"):
        vertices = meshes[key][0]
        x, y, z = vertices.T / 0.0002
        t = -y
        radius = abs(x - 8)
        near = smooth(z, 285, 380) * (1 - smooth(radius, 54, 157))
        # Separate the tip, the wings of the nose and upper lip.
        bridge = bell(t, 153, 48) * smooth(z, 397, 478) * (1 - smooth(radius, 32, 75))
        y += 5 * bridge
        z += (
            (2 * bell(t, 125, 21) - 2 * bell(t, 153, 15) + 7 * bell(t, 175, 14))
            * smooth(z, 431, 481)
            * (1 - smooth(radius, 30, 72))
        )
        ala = bell(t, 172, 20) * bell(radius, 65, 22) * smooth(z, 384, 425)
        y -= 6 * ala
        z += 10 * ala
        z -= (8 * bell(t, 219, 30) + 1 * bell(t, 199, 24)) * near
        # Round the lips with a narrower crease and a depression below the lower lip.
        lip = t - 288.2 + 23 * ((x - 8) / 144) ** 2
        z += (
            3.2 * bell(lip, -20, 14)
            - 1.45 * bell(lip, 0, 6)
            + 1.7 * bell(lip, 17, 14)
            - 5 * bell(lip, 49, 25)
        ) * near
        # Roll a fuller chin into the underside of the jaw and move stubble with it.
        chin = smooth(z, 154, 326) * (1 - smooth(radius, 39, 182))
        z += (11 * bell(t, 412, 51) + 3 * bell(t, 461, 49)) * chin
        y += 6 * bell(t, 479, 53) * chin
        z -= (
            (16 * bell(t, 278, 128) + 8 * bell(t, 429, 95))
            * smooth(z, 185, 360)
            * (1 - smooth(radius, 92, 208))
        )
        x += (x - 8) * 0.048 * bell(t, 419, 66) * smooth(z, 179, 305)
        vertices[:] = np.stack((x, y, z), axis=1) * 0.0002
    groom_beard(meshes)
    separate_strands(meshes, curl_sections)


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


def finish_strands(meshes, fill, curl_sections):
    rng = np.random.default_rng(994)
    col = meshes["Curls"][2]
    start = 0
    for i, (count, width) in enumerate(curl_sections):
        end = start + count * width
        t = np.linspace(0, 1, count)
        k = i % 9
        phase = rng.uniform(0, 2 * pi)
        v = sin(phase + t * rng.uniform(6.0, 14.0))
        value = (
            rng.uniform(0.83, 1.12)
            * [0.52, 0.72, 0.83, 1.0, 1.05, 0.91, 1.23, 1.12, 0.97][k]
        )
        variation = value * (0.94 + 0.23 * v + 0.08 * cos(phase + 19 * t))
        c = col[start:end].reshape(count, width, 3)
        c[:] = np.minimum(1, c * variation[:, None, None] ** 2.2)
        start = end + 2
    beard = meshes["Stubble"][2].reshape(-1, 18, 3)
    origin = meshes["Stubble"][0].reshape(-1, 18, 3).mean(1) / 0.0002
    upper = (-origin[:, 1] < 297) & (origin[:, 2] > 315) & (abs(origin[:, 0] - 8) < 153)
    values = rng.choice(
        [0.072, 0.11, 0.165, 0.24, 0.47, 0.78],
        upper.sum(),
        p=[0.17, 0.35, 0.29, 0.11, 0.06, 0.02],
    )
    beard[upper] = np.minimum(
        1.0, (values[:, None, None] * np.array([1.0, 0.87, 0.78])) ** 2.2
    )
    start = len(meshes["Head"][0])
    if fill is not None:
        fill[start : start + 18 * len(beard)].reshape(-1, 18, 8)[upper] = 0


def groom_beard(meshes):
    # Fit to the finished jaw. Some short hairs otherwise end inside
    # the cheek when the common sculpt is registered to the front.
    points, normals, _, f = meshes["Head"]
    recompute_normals(points, normals, f)
    head = points / 0.0002
    hairs = meshes["Stubble"][0].reshape(-1, 18, 3)
    tree = cKDTree(head)
    roots = hairs[:, -2] / 0.0002
    _, idx = tree.query(roots)
    delta = roots - head[idx]
    lift = (delta * normals[idx]).sum(1)
    hairs -= ((lift + 1.65)[:, None] * normals[idx])[:, None] * 0.0002
    # Use the most recessed strands to form the two halves of the moustache.
    ids = np.argsort(lift)[:520]
    rng = np.random.default_rng(349)
    x, y, z = head.T
    dist = abs(x - 8)
    mask = (
        (z > 313)
        & (-y > 199 + 0.0022 * dist**2)
        & (-y < 249 + 0.0009 * dist**2)
        & (dist < 135)
        & (dist > 5)
    )
    samples = rng.choice(np.flatnonzero(mask), len(ids), replace=False)
    root = head[samples]
    N = normals[samples]
    direction = np.column_stack(
        [
            np.sign(root[:, 0] - 8) * rng.uniform(0.23, 1.1, len(ids)),
            -np.ones(len(ids)),
            rng.uniform(-0.25, 0.25, len(ids)),
        ]
    )
    T = unit(direction - N * (direction * N).sum(1, keepdims=True))
    t = np.linspace(0, 1, 4)
    length = rng.uniform(9.0, 21.0, (len(ids), 1))
    path = (
        root[:, None]
        + T[:, None] * (length * t)[:, :, None]
        + N[:, None] * (length * (0.92 * t - 0.55 * t * t) - 1.5)[:, :, None]
    )
    e1 = unit(np.cross(N, T))
    e2 = np.cross(e1[:, None], unit(np.gradient(path, axis=1)))
    angle = np.arange(4) * pi / 2
    ring = (
        e1[:, None, None] * cos(angle)[None, None, :, None]
        + e2[:, :, None] * sin(angle)[None, None, :, None]
    )
    hairs[ids, :16] = (
        (
            path[:, :, None]
            + ring * np.array([0.62, 0.86, 0.54, 0.12])[None, :, None, None]
        )
        * 0.0002
    ).reshape(-1, 16, 3)
    hairs[ids, 16:] = path[:, [0, -1]] * 0.0002


def curl_flow(positions, curl_sections, curl_spans):
    """Quantised strand direction and local gloss, in model coordinates."""
    flow = np.zeros((len(positions), 4), dtype="f")
    rng = np.random.default_rng(4152)
    sections = iter(curl_sections)
    for span, count, sides in curl_spans:
        core = (
            positions[span]
            .reshape(-1, count * sides + 2, 3)[:, :-2]
            .reshape(-1, count, sides, 3)
        )
        p = core.mean((0, 2))
        tangent = unit(np.gradient(gaussian_filter1d(p, 1.35, axis=0), axis=0))
        t = np.linspace(0, 1, count)
        tint = rng.uniform(0.74, 1.14)
        depth = smooth(p[:, 1], -0.04, 0.065)
        shine = tint * (0.32 + 0.68 * depth) * sin(t * pi) ** 0.52
        start = span.start
        for i, strength in enumerate(
            [0.31, 0.56, 0.61, 0.76, 0.83, 0.96, 0.90, 0.82, 1.0]
        ):
            n, w = next(sections)
            end = start + n * w
            center = positions[start:end].reshape(n, w, 3).mean(1)
            strand = unit(np.gradient(gaussian_filter1d(center, 0.6, axis=0), axis=0))
            blend = rng.uniform(0.34, 0.65) if i < 5 else rng.uniform(0.64, 0.91)
            guide = unit(tangent * (1 - blend) + strand * blend)
            weight = (
                strength
                * shine
                * (
                    0.9
                    + 0.22 * cos(rng.uniform(6.0, 14.0) * t + rng.uniform(0, 2 * pi))
                )
            )
            values = np.column_stack((guide, weight))
            flow[start:end] = np.repeat(values, w, axis=0)
            flow[end : end + 2] = values[[0, -1]]
            start = end + 2
    return np.rint(127 * np.clip(flow, -1, 1)).astype("i1")
