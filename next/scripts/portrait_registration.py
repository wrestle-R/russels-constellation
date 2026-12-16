"""Fit the same rigid portrait to the full set of approved camera observations.

Only the generator uses these spatial offsets. Each lattice spans the whole
object so parts sharing a point receive the same displacement. The exported
GLB contains the final vertices, with no animation channels or shape keys.
"""

import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from portrait_studies import STUDIES
from scipy.ndimage import gaussian_filter, map_coordinates, maximum_filter
from scipy.spatial.transform import Rotation

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data/portrait-registration.npz"
# Lattice spacing in sculpt coordinates and step sizes for position and RGB.
# Alternate smaller displacements with direct colour fitting once the
# silhouette has converged. None denotes a colour-only pass.
PASSES = (
    (52, 1.04, 0.8),
    (52, 0.93, 0.65),
    (34, 0.83, 0.69),
    (34, 0.75, 0.57),
    (34, 0.6, 0.58),
    (24, 0.89, 0.85),
    None,
    (24, 0.74, 0.36),
    None,
    None,
)


DETAIL_PASSES = ((24, 1.15, 0.15), (18, 1.0, 0))
LIGHT_PASSES = 5
FINISH_PASSES = 4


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


def register(meshes, render, refit, finish_contours, fair_surfaces, soften_bust):
    if not refit:
        if not CACHE.exists():
            print("No saved registration. Use --refit with the local viewer running for the full fit.")
            finish_contours(meshes)
            soften_bust(meshes)
            return
        with np.load(CACHE, allow_pickle=False) as cached:
            for i, params in enumerate(PASSES):
                if f"step{i}" not in cached:
                    print("Older registration cache. Run --refit for the remaining passes.")
                    break
                if params is None:
                    tint_surface(meshes, cached[f"step{i}"])
                else:
                    apply(meshes, cached[f"step{i}"], *params)
            finish_contours(meshes)
            if "final" in cached:
                tint_surface(meshes, cached["final"])
            if "fill" in cached:
                for i, params in enumerate(DETAIL_PASSES):
                    apply(meshes, cached[f"detail{i}"], *params)
                fair_surfaces(meshes)
                for i in range(LIGHT_PASSES):
                    tint_surface(meshes, cached[f"pigment{i}"])
                soften_bust(meshes)
                for i in range(LIGHT_PASSES, LIGHT_PASSES + FINISH_PASSES):
                    if f"pigment{i}" not in cached:
                        break
                    tint_surface(meshes, cached[f"pigment{i}"])
                return cached["fill"]
        soften_bust(meshes)
        return

    grids = {}
    with tempfile.TemporaryDirectory() as tmp:
        frames = Path(tmp)
        model = frames / "sculpt.glb"

        def capture(fill=None):
            render(meshes, model, fill)
            subprocess.run(
                ["node", str(ROOT / "scripts/capture-portrait-fit.cjs"), model, frames],
                cwd=ROOT,
                check=True,
            )

        for i, params in enumerate(PASSES):
            print(f"Fitting pass {i + 1} of {len(PASSES)}", flush=True)
            capture()
            if params is None:
                offsets = surface_residual(meshes, frames)
                grids[f"step{i}"] = offsets
                tint_surface(meshes, offsets)
                continue
            positions = np.vstack([mesh[0] for mesh in meshes.values()]) / 0.0002
            displacement, delta = estimate(positions, frames, params[0])
            grid = np.concatenate([displacement, delta], axis=3).astype("f")
            grids[f"step{i}"] = grid
            apply(meshes, grid, *params)
        # Recheck visibility after the final sculpt so the new contours
        # retain their own shading rather than that of an adjacent surface.
        finish_contours(meshes)
        capture()
        grids["final"] = surface_residual(meshes, frames)
        tint_surface(meshes, grids["final"])
        for i, params in enumerate(DETAIL_PASSES):
            capture()
            points = np.vstack([mesh[0] for mesh in meshes.values()]) / 0.0002
            move, colour = estimate(points, frames, params[0], detail=True)
            grid = np.concatenate([move, colour], axis=3).astype("f")
            grids[f"detail{i}"] = grid
            apply(meshes, grid, *params)
        fair_surfaces(meshes)
        cameras = json.loads((ROOT / "app/face/cameras.json").read_text())
        fill = None
        for i in range(LIGHT_PASSES + FINISH_PASSES):
            # Refine the light again after rounding the end of the bust.
            # Its normals and the extent of the chin shadow have changed.
            if i == LIGHT_PASSES:
                soften_bust(meshes)
            capture(fill)
            offsets, change = illuminate(meshes, frames, cameras, crop_ratio(frames))
            grids[f"pigment{i}"] = offsets
            tint_surface(meshes, offsets)
            if fill is None:
                fill = change
            else:
                combined = fill.astype("f") + 0.86 * change
                combined /= np.maximum(1, np.linalg.norm(combined, axis=1, keepdims=True) / 120)
                fill = np.rint(combined).astype("i1")
        grids["fill"] = fill
    temp = CACHE.with_suffix(".tmp")
    with temp.open("wb") as out:
        np.savez_compressed(out, **grids)
    temp.replace(CACHE)
    return fill


def surface_residual(meshes, frames):
    """Estimate residual lighting and detail on the visible side of each solid.

    The coarse lattice cannot distinguish the two sides of a rim or a lock
    of hair from the skin underneath. Accumulate corrections at vertices
    instead. Use local motion only to align the fine detail of the studies.
    """
    import cv2

    cv2.setNumThreads(2)
    cams = json.loads((ROOT / "app/face/cameras.json").read_text())
    points = np.vstack([m[0] for m in meshes.values()]) / 0.0002
    normals = np.vstack([m[1] for m in meshes.values()])
    rgb = np.vstack([m[2] for m in meshes.values()]) ** (1 / 2.2)
    total = np.zeros_like(points)
    count = np.zeros(len(points), dtype="f")
    crop = crop_ratio(frames)
    flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
    flow.setFinestScale(1)
    y, x = np.indices((512, 512), dtype="f")

    def read(path):
        src = cv2.imread(str(path))
        img = cv2.resize(src, (512, 512), interpolation=cv2.INTER_AREA)
        return img[:, :, ::-1].astype("f")

    def blur(img, sigma):
        return cv2.GaussianBlur(img, (0, 0), sigma)

    def gray(img):
        return cv2.cvtColor(img.astype("uint8"), cv2.COLOR_RGB2GRAY)

    for i, (yaw, pitch, roll, dx, dy, m) in enumerate(cams, 1):
        r = Rotation.from_euler("ZXY", [roll, pitch, yaw], degrees=True).as_matrix().astype("f")
        u, v, pz = project(points, r, m, dx, dy, crop)
        ix = np.rint(u).astype(int).clip(0, 511)
        iy = np.rint(v).astype(int).clip(0, 511)
        depth = np.full((512, 512), -990, dtype="f")
        np.maximum.at(depth, (iy, ix), pz)
        front = np.einsum("j,kj->k", r[2], normals)
        gap = maximum_filter(depth, 3)[iy, ix] - pz
        ids = np.flatnonzero((front > 0.14) & (gap < 13))
        file = f"angle-{i:02}.png"
        observed = read(frames / file)
        study = read(STUDIES / file)
        a, b = blur(observed, 1.35), blur(study, 1.35)
        motion = flow.calc(gray(a), gray(b), None)
        scale = 0.78 / (1 + (np.linalg.norm(motion, axis=2) / 13) ** 2)

        def match(img, motion=motion, scale=scale):
            return cv2.remap(img, x + motion[..., 0] * scale, y + motion[..., 1] * scale, cv2.INTER_LINEAR)

        # Preserve edge contrast even when neighbouring views disagree by
        # a few pixels. Only broad lighting follows unaligned observations.
        delta = 0.32 * (b - a) + 0.68 * (match(b) - a)
        delta += 0.55 * (match(blur(study, 0.88) - blur(b, 2.6)) - (a - blur(a, 2.6)))

        def at_vertices(img, u=u, v=v, ids=ids):
            return np.column_stack(
                [
                    map_coordinates(ch, (v[ids], u[ids]), order=1, mode="nearest")
                    for ch in img.transpose(2, 0, 1)
                ]
            )

        correction = at_vertices(delta)
        # Reject silhouettes, wrong correspondences and nearby materials.
        weight = front[ids] ** 2 / (1 + (gap[ids] / 7) ** 2)
        weight /= 1 + (correction.mean(1) / 39) ** 2 + (np.ptp(correction, axis=1) / 32) ** 2
        weight *= np.clip((b[iy[ids], ix[ids]].max(1) - 15) / 14, 0, 1)
        if i == 2:
            weight *= 3
        total[ids] += weight[:, None] * correction.clip(-39, 39)
        count[ids] += weight

    shift = total / (count[:, None] + 0.42)
    neutral = np.ptp(rgb, axis=1) < 0.05
    shift[neutral] = shift[neutral].mean(1, keepdims=True)
    return np.rint(shift / 0.68 * 2).clip(-127, 127).astype("i1")


def tint_surface(meshes, offsets):
    """Bake a fixed RGB correction, stored in half sRGB levels per vertex."""
    if offsets.shape != (sum(len(m[0]) for m in meshes.values()), 3):
        raise ValueError("Mesh topology changed. Run --refit to regenerate the colour corrections.")
    start = 0
    for _, _, colours, _ in meshes.values():
        end = start + len(colours)
        rgb = colours ** (1 / 2.2) + offsets[start:end].astype("f") / 510
        colours[:] = np.rint(rgb.clip(0, 1) ** 2.2 * 65535) / 65535
        start = end


def illuminate(meshes, frames, cameras, crop_scale, y_offset=0):
    import cv2

    cv2.setNumThreads(2)
    p = np.vstack([m[0] for m in meshes.values()]) / 0.0002
    normal = np.vstack([m[1] for m in meshes.values()])
    pigment = np.vstack([m[2] for m in meshes.values()]) ** (1 / 2.2)
    hessian = np.zeros((len(p), 9, 9), "f")
    rhs = np.zeros((len(p), 9), "f")
    tint = np.zeros_like(p)

    def blur(im, sigma):
        return cv2.GaussianBlur(im, (0, 0), sigma)

    def read(src):
        a = cv2.imread(str(src))
        return cv2.resize(a, (512, 512), interpolation=cv2.INTER_AREA)[:, :, ::-1].astype("f")

    for i, (yaw, pitch, roll, dx, dy, m) in enumerate(cameras, 1):
        r = Rotation.from_euler("ZXY", [roll, pitch, yaw], degrees=True).as_matrix().astype("f")
        u, v, pz = project(p, r, m, dx, dy, crop_scale)
        v -= y_offset
        ix, iy = np.rint(u).astype(int).clip(0, 511), np.rint(v).astype(int).clip(0, 511)
        depth = np.full((512, 512), -990, dtype="f")
        np.maximum.at(depth, (iy, ix), pz)
        front = np.einsum("j,kj->k", r[2], normal)
        gap = depth[iy, ix] - pz
        margin = maximum_filter(depth, 3)[iy, ix] - pz
        ids = np.flatnonzero((front > 0.04) & (gap < 8) & (margin < 22))
        file = f"angle-{i:02}.png"
        shot, study = read(frames / file), read(STUDIES / file)
        a, b = blur(shot, 1.15), blur(study, 1.15)
        # Keep mid-frequency contrast, without baking a second field of particles.
        residual = b - a
        residual += 0.25 * (blur(study, 0.86) - blur(b, 3.2))
        residual -= 0.12 * (a - blur(a, 3.2))
        correction = np.column_stack(
            [map_coordinates(ch, (v[ids], u[ids]), order=1) for ch in residual.transpose(2, 0, 1)]
        )
        weight = (0.15 + front[ids] ** 1.3) / (1 + (gap[ids] / 5) ** 2 + (margin[ids] / 13) ** 2)
        weight *= np.clip((b[iy[ids], ix[ids]].max(1) - 13) / 12, 0.12, 1)
        weight /= 1 + (correction.mean(1) / 51) ** 2 + (np.ptp(correction, axis=1) / 47) ** 2
        if i == 2:
            weight *= 2.8
        # Real spherical harmonics through degree two, with unit length
        # per degree. Incident light is expressed in the model frame.
        x, y, z = r[2]
        k = np.sqrt(3.0)
        coeff = np.array(
            [1, x, y, z, k * x * y, k * y * z, k * z * x, k * 0.5 * (x * x - y * y), 1.5 * z * z - 0.5], "f"
        )
        luma = correction.mean(1)
        hessian[ids] += weight[:, None, None] * np.outer(coeff, coeff)
        rhs[ids] += (weight * luma.clip(-44, 44))[:, None] * coeff
        tint[ids] += (correction - luma[:, None]).clip(-16, 16) * weight[:, None]
    # Regularize the ambient, linear and quadratic lighting terms separately.
    # Penalize large swings where few views see this part of the surface.
    count = hessian[:, 0, 0].copy()
    ambient = 0.12 + 0.016 * count
    slope = 0.19 + 0.03 * count
    hessian[:, 0, 0] += ambient
    for k in (1, 2, 3):
        hessian[:, k, k] += slope
    for k in range(4, 9):
        hessian[:, k, k] += 0.31 + 0.045 * count
    solution = np.linalg.solve(hessian, rhs[:, :, None])[:, :, 0]
    direction = solution[:, 1:]
    direction /= np.maximum(1, np.linalg.norm(direction, axis=1, keepdims=True) / 35)
    tint /= count[:, None] + 0.5
    tint[np.ptp(pigment, axis=1) < 0.05] = 0
    return np.rint((tint + solution[:, 0:1]) * (2 / 0.68)).clip(-127, 127).astype("i1"), np.rint(
        direction * 3
    ).astype("i1")


def relight_surface(meshes, fill, surface, render, refit, *, stage="base", captures=None):
    """Calibrate the final solid at display resolution with the original dots present."""
    filename, rounds = {
        "base": ("portrait-lighting.npz", 6),
        "detail": ("portrait-detail-lighting.npz", 9),
        "trim": ("portrait-trim-lighting.npz", 2),
        "finish": ("portrait-finish-lighting.npz", 6),
    }[stage]
    cache = CACHE.with_name(filename)
    if not refit:
        if not cache.exists() and captures is None:
            return fill
        with np.load(cache, allow_pickle=False) as saved:
            for key in saved.files:
                if key.startswith("tint"):
                    tint_surface(meshes, saved[key])
            fill = saved["fill"]
            if captures is None:
                return fill
            corrections = {key: saved[key] for key in saved.files if key.startswith("tint")}
    else:
        corrections = {}

    cameras = json.loads((ROOT / "app/face/orbit.json").read_text())
    with tempfile.TemporaryDirectory() as temp:
        frames = captures or Path(temp)
        model = Path(temp) / "portrait.glb"
        if captures:
            rounds = 1
        for step in range(rounds):
            print(f"Refining particle lighting {step + 1}/{rounds}", flush=True)
            if captures is None:
                render(meshes, model, fill, surface)
                subprocess.run(
                    ["node", str(ROOT / "scripts/capture-portrait-fit.cjs"), model, frames, "--high-dpi"],
                    cwd=ROOT,
                    check=True,
                )
            # The renderer centres the glasses above the midpoint of the stage.
            bounds = json.loads((frames / "bounds.json").read_text())
            height, side = bounds["canvasHeight"], bounds["crop"]
            if isinstance(side, dict):
                if side["width"] != side["height"]:
                    raise ValueError("Portrait lighting requires square capture bounds")
                side = side["width"]
            changes, light = illuminate(
                meshes, frames, cameras, (height - 2) / side, round(height * 10 / 512) * 512 / side
            )
            corrections[f"tint{len(corrections)}"] = changes
            tint_surface(meshes, changes)
            combined = fill.astype("f") + 0.89 * light
            combined /= np.maximum(1, np.linalg.norm(combined, axis=1, keepdims=True) / 120)
            fill = np.rint(combined).astype("i1")
    temp_cache = cache.with_suffix(".tmp")
    with temp_cache.open("wb") as out:
        np.savez_compressed(out, fill=fill, **corrections)
    temp_cache.replace(cache)
    return fill
