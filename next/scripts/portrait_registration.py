"""Fit the same rigid portrait to the full set of approved camera observations.

Only the generator uses these spatial offsets. Each lattice spans the whole
object so parts sharing a point receive the same displacement. The exported
GLB contains the final vertices, with no animation channels or shape keys.
"""

import json
from pathlib import Path

import numpy as np
from portrait_studies import STUDIES
from scipy.ndimage import gaussian_filter, map_coordinates, maximum_filter
from scipy.spatial.transform import Rotation

ROOT = Path(__file__).resolve().parents[1]


def crop_ratio(frames):
    # The square is cropped from the renderer's canvas. Projection must
    # still use the height of the entire canvas at the time of capture.
    bounds = json.loads((frames / "bounds.json").read_text())
    return bounds["canvasHeight"] / bounds["crop"]


def project(points, rotation, m, dx, dy, ratio):
    px, py, pz = np.einsum("ij,kj->ik", rotation, points) * m
    scale = ratio / (1 - pz / 13500)
    u = 255.5 + (px * (512 / 1395) + dx) * scale
    v = 255.5 + (-py * (512 / 1395) + dy) * scale
    return u, v, pz


def estimate(positions, frames, spacing, detail=False):
    import cv2

    cv2.setNumThreads(2)
    cams = json.loads((ROOT / "app/face/cameras.json").read_text())
    shape = np.array({52: [25, 31, 25], 34: [35, 43, 35], 24: [49, 61, 49], 18: [65, 81, 65]}[spacing])
    shift = shape // 2
    transport = 0.29 if detail else (1 if spacing == 52 else 0.45)
    y, x = np.indices((512, 512), dtype=np.float32)
    system = np.zeros((*shape, 3, 3))
    rhs = np.zeros((*shape, 3))
    colour_sum = np.zeros((*shape, 3))
    weight = np.zeros(tuple(shape))

    def images(directory, index):
        a = cv2.imread(str(directory / f"angle-{index:02}.png"))
        raw = cv2.resize(a, (512, 512), interpolation=cv2.INTER_AREA)
        c = cv2.GaussianBlur(raw, (0, 0), 1.8)
        gray = cv2.cvtColor(c, cv2.COLOR_BGR2GRAY)
        contrast = cv2.addWeighted(gray, 1.3, cv2.GaussianBlur(gray, (0, 0), 8), -0.35, 0)
        return contrast, c[:, :, ::-1].astype("f")

    crop = crop_ratio(frames)
    flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    flow.setFinestScale(1)
    for i, (yaw, pitch, roll, dx, dy, m) in enumerate(cams, 1):
        r = Rotation.from_euler("ZXY", [roll, pitch, yaw], degrees=True).as_matrix().astype("f")
        u, v, pz = project(positions, r, m, dx, dy, crop)
        ix = np.rint(u).astype(int).clip(0, 511)
        iy = np.rint(v).astype(int).clip(0, 511)
        zbuf = np.full((512, 512), -990, dtype="f")
        np.maximum.at(zbuf, (iy, ix), pz)
        zbuf = maximum_filter(zbuf, 3)
        render, a = images(frames, i)
        ref, c = images(STUDIES, i)
        # Forward/backward agreement downweights occlusion and ambiguous grain.
        f = flow.calc(render, ref, None)
        back = flow.calc(ref, render, None)
        xx = x + f[:, :, 0]
        yy = y + f[:, :, 1]
        rev = cv2.remap(back, xx, yy, cv2.INTER_LINEAR)
        residual = (
            cv2.remap(c, x + transport * f[:, :, 0], y + transport * f[:, :, 1], cv2.INTER_LINEAR) - a
        )
        err = np.linalg.norm(f + rev, axis=2)
        mag = np.linalg.norm(f, axis=2)
        gx = cv2.Sobel(render, cv2.CV_32F, 1, 0)
        gy = cv2.Sobel(render, cv2.CV_32F, 0, 1)
        grad = np.hypot(gx, gy)
        w = (0.22 + np.minimum(1, grad / 58)) / (1 + (err / 5) ** 2 + (mag / (17 if detail else 24)) ** 4)
        # Unproject each match to the visible surface, in model coordinates.
        rows, cols = np.where((render > 18) & (zbuf > -960))
        z = zbuf[rows, cols]
        sx = (cols - 255.5) * (1 - z / 13500) / crop - dx
        sy = (255.5 - rows) * (1 - z / 13500) / crop + dy
        q = np.stack([sx * (1395 / 512), sy * (1395 / 512), z], axis=1) @ r / m
        ind = np.rint(q / spacing + shift).astype(int)
        ids = np.ravel_multi_index(ind.T, shape, mode="clip")
        wt = w[rows, cols]
        if spacing < 52 and i in (16, 17, 18, 22, 23, 24):
            wt *= 1.65
        proj = r[:2] * np.array([1, -1])[:, None] * m * (512 / 1395) * crop

        def bins(values, ids=ids, wt=wt):
            return np.bincount(ids, weights=wt * values, minlength=shape.prod()).reshape(tuple(shape))

        mass = bins(1)
        weight += mass
        # Add the two projected constraints to the shared 3D normal equations.
        system += mass[..., None, None] * (proj.T @ proj)
        rhs += np.stack([bins(f[rows, cols, k]) for k in range(2)], axis=-1) @ proj
        colour_sum += np.stack([bins(residual[rows, cols, k].clip(-32, 32)) for k in range(3)], axis=-1)

    def smooth(data, sigma):
        return gaussian_filter(data, (sigma,) * 3 + (0,) * (data.ndim - 3))

    sigma = 1.01 if detail else 1.12
    hh = smooth(system, sigma)
    reg = (1.8 if detail else 4) + np.trace(hh, axis1=-2, axis2=-1) * 0.08
    result = np.linalg.solve(hh + reg[..., None, None] * np.eye(3), smooth(rhs, sigma)[..., None])[..., 0]
    colour = smooth(colour_sum, 0.62) / (smooth(weight, 0.62)[..., None] + 8)
    return result, colour


def recompute_normals(vertices, normals, faces):
    a, b, c = vertices[faces].transpose(1, 0, 2)
    cross = np.cross(b - a, c - a)
    normals.fill(0)
    for col in faces.T:
        np.add.at(normals, col, cross)
    normals /= np.linalg.norm(normals, axis=1, keepdims=True)


def apply(meshes, grid, spacing, strength, tint):
    # Both the position and the colour correction are sampled at the original
    # point, before moving it. No corrections depend on a viewing direction.
    positions = np.vstack([mesh[0] for mesh in meshes.values()]) / 0.0002
    coords = (positions / spacing + np.array(grid.shape[:3]) // 2).T
    values = np.column_stack(
        [map_coordinates(channel, coords, order=3, mode="nearest") for channel in np.moveaxis(grid, -1, 0)]
    )
    cursor = 0
    for vertices, normals, colours, faces in meshes.values():
        section = slice(cursor, cursor + len(vertices))
        cursor += len(vertices)
        vertices[:] = (positions[section] + values[section, :3] * strength) * 0.0002
        recompute_normals(vertices, normals, faces)
        # Do not tint the black frame and cushions with nearby skin samples.
        correction = values[section, 3:] * tint / (0.68 * 255)
        srgb = colours ** (1 / 2.2)
        neutral = np.ptp(srgb, axis=1) < 0.045
        correction[neutral] = correction[neutral].mean(axis=1, keepdims=True)
        srgb += correction
        colours[:] = np.rint(srgb.clip(0, 1) ** 2.2 * 65535) / 65535
