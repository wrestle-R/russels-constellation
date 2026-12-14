"""Fit the rigid portrait to the 2D cutout and plant its particles on the visible triangles.

All projection and visibility calculations happen during the local build.
The application receives ordinary 3D coordinates for both the solid and the
dots, so rotation never needs the source photograph or a per-angle texture.
"""

import itertools
import struct
from pathlib import Path

import numpy as np
from portrait_registration import recompute_normals
from portrait_studies import smooth
from scipy.interpolate import PchipInterpolator
from scipy.ndimage import (
    distance_transform_edt,
    gaussian_filter,
    gaussian_filter1d,
    map_coordinates,
    maximum_filter,
)
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

WIDTH, HEIGHT = 1230, 1278
DISTANCE = 13500  # The viewer camera is 2.7 m away, in 0.2 mm sculpt units.
PROJECTION = HEIGHT / (0.96 * 1395)
FACE = {"Head", "Stubble", "Curls", "Eyes", "Eyelids", "Lashes", "Ears"}
GLASSES = {"Frames", "Amber lenses", "Bridge", "Temples", "Hinges"}


def front_landmarks(name, p):
    """Interpolate the measured offsets from the study to the original front.

    Unlike the independent views, the cutout gives precise locations for
    both lower rims, the bridge, the mouth corners, and the bottom of the chin.
    """
    # Work in the pixel coordinates of the centered front cutout.
    x, y, z = p.T / 0.0002
    scale = PROJECTION / (1 - z / DISTANCE)
    u = 615 + x * scale
    v = 639 - y * scale
    wide = abs(u - 615)
    side = np.sign(u - 615)

    def ramp(knots, values, t=v):
        return PchipInterpolator(knots, values)(np.clip(t, knots[0], knots[-1]))

    if name in FACE:
        # Forehead and apple of cheek, taper beneath the ear.
        front = smooth(z, -50, 200)
        pull = ramp(
            [0, 175, 330, 510, 640, 778, 870, 1020, 1075, 1140], [9, 4, 16, 33, 39, 47, 61, 68, 69, 56]
        )
        neck = ramp([0, 270, 550, 760, 880, 975, 1074, 1150, 1235], [15, 4, -2, 5, 15, 16, 21, 25, 26])
        dv = neck + (pull - neck) * front
        # Slightly asymmetric, as in the front portrait.
        dx = ramp([0, 220, 420, 620, 820, 930, 1070, 1235], [0, 1, 2, 3, 6, 10, 10, 5]) * smooth(z, -100, 260)
        lateral = ramp(
            [0, 120, 248, 368, 510, 660, 755, 842, 930, 1005, 1070, 1140],
            [-0.1, -0.095, -0.036, -0.059, -0.034, 0.009, 0.072, 0.067, 0.001, 0.014, 0.00, 0.0],
        )
        nape = ramp(
            [0, 130, 300, 480, 655, 825, 933, 1000, 1085, 1150, 1234],
            [-0.1, -0.059, -0.021, -0.036, -0.024, 0, -0.008, -0.089, -0.057, -0.089, -0.12],
        )
        w = smooth(z, 0, 165)
        width = nape + (lateral - nape) * w
        # Give the jaw a smooth diagonal into the rounded chin pad.
        width -= (
            0.031 * smooth(wide, 152, 219) * smooth(v, 729, 891) * smooth(v, 968, 920) * smooth(z, 21, 176)
        )
        width -= (
            0.023 * smooth(wide, 150, 245) * smooth(v, 715, 890) * smooth(v, 959, 905) * smooth(z, 178, 54)
        )
        width += (
            0.018 * smooth(wide, 125, 193) * smooth(v, 797, 944) * smooth(v, 1114, 961) * smooth(z, 44, -22)
        )
        # Curve the cut up both sides of the throat.
        dv -= (11 + 18 * smooth(wide, 38, 215)) * smooth(v, 1040, 1210) * smooth(z, 160, 65)
        dv += 10 * smooth(wide, 130, 35) * smooth(v, 968, 1064) * smooth(z, 152, 262)
        dx += 5 * smooth(v, 888, 960) * smooth(z, 155, 70)
        width += (
            0.065 * smooth(v, 732, 906) * smooth(v, 1020, 938) * smooth(z, 215, 336) * smooth(wide, 225, 147)
        )
        # Keep the hair inside the headband at the temples.
        dx -= (
            side
            * 26
            * smooth(wide, 223, 332)
            * smooth(v, 258, 371)
            * smooth(v, 545, 450)
            * smooth(z, -48, 66)
        )
        du = dx + width * (u - 615)
        du -= 19 * smooth(u, 745, 954) * smooth(v, 512, 389) * smooth(v, 65, 202)
        du += 7 * smooth(u, 378, 244) * smooth(v, 445, 352)
        dv += 6 * smooth(v, 360, 252) * smooth(wide, 0, 200)
        du += (
            6 * (1 - smooth(wide, 71, 154)) * smooth(z, 290, 410) * smooth(v, 520, 756) * smooth(v, 878, 800)
        )
    elif name in GLASSES:
        t = smooth(z, 45, 300)
        du = t * ramp(
            [303, 325, 351, 450, 510, 573, 610, 654, 710, 795, 870, 898, 950],
            [-12, -26, -21, -4, 4, 10, 12, 8, 13, 20, 31, 35, 11],
            u,
        )
        dv = t * (
            ramp([511, 531, 574, 640, 708], [28, 30, 28, 34, 36])
            + ramp([305, 400, 531, 618, 750, 899], [9, 0, -1, -1, -4, -6], u)
        )
        dv += (1 - t) * 10
        dv += 8 * (1 - smooth(abs(u - 612), 25, 74)) * smooth(v, 558, 580)
    elif name in ("Ear cushions", "Headphone shells", "Yokes", "Headband"):
        dv = ramp([0, 82, 244, 381, 465, 558, 696, 862], [14, 21, 14, 2, 14, 8, 2, -4])
        dv += (1 - smooth(v, 427, 360)) * ramp([150, 366, 813, 1014], [12, 9, -12, -11], u)
        du = ramp(
            [134, 191, 232, 261, 328, 470, 746, 914, 1002, 1051, 1106],
            [5, 5, 2, -3, -11, -7, 2, -5, -11, -11, -13],
            u,
        ) * smooth(v, 330, 570)
        du += side * ramp([23, 119, 275, 386, 474, 555, 846], [-7, -10, -3, 5, 7, 1, 0])
        dv += 17 * smooth(u, 806, 1005) * smooth(v, 594, 820)
        dv -= 10 * smooth(u, 383, 212) * smooth(v, 600, 820)
        du += 13 * smooth(u, 284, 190) * np.exp(-(((v - 527) / 50) ** 2)) - 5 * smooth(u, 318, 130) * np.exp(
            -(((v - 620) / 49) ** 2)
        )
        du += 6 * smooth(u, 330, 135) * smooth(v, 655, 792)
        du -= 8 * smooth(u, 920, 1020) * smooth(v, 405, 282)
    else:
        return p
    return np.stack([x + du / scale, y - dv / scale, z], 1) * 0.0002


def align_front(meshes):
    """Keep the scan depth and adjust contours in the plane of the cutout.

    Least-squares rigid pose from the visible surfaces. Moving the whole
    head first minimizes local corrections to the profile and the nape.
    """
    rotation = Rotation.from_euler("ZXY", [0.515724085, 3.682257703, 0.629274272], degrees=True).as_matrix()
    offset = np.array([0.629445909, -5.503357327, 0]) * (1395 / 512)
    for name, (vertices, normals, _, faces) in meshes.items():
        origin = vertices / 0.0002
        target = front_landmarks(name, vertices).astype("f") / 0.0002
        x, y, z = origin.T
        ax = abs(x)
        rigid = origin @ rotation.T * 1.0239965415 + offset
        goal = target[:, :2] / (1 - target[:, 2:] / DISTANCE)
        local = goal * (1 - rigid[:, 2:] / DISTANCE)
        if name in FACE:
            front = smooth(z, -102, 110)
            cheek = smooth(ax, 111, 235) * smooth(y, -130, -204) * smooth(y, -440, -275)
            skull = smooth(y, 139, 352)
            neck = smooth(-y, 265, 443) * smooth(z, 196, 95)
            parts = np.maximum.reduce([front, neck, skull])
            weight = parts * (
                0.56
                + 0.44 * np.maximum.reduce([smooth(ax, 115, 253), smooth(y, 300, 498), smooth(-y, 156, 410)])
            )
            weight = np.maximum(weight, cheek * smooth(z, -75, 67)) * 0.7
            weight = np.maximum(weight, neck * 0.95)
            # Project the displacement onto the ray at the chin.
            dz = -np.sum((local - rigid[:, :2]) * goal, axis=1) / DISTANCE
            dz += smooth(z, 28, 207) * smooth(-y, 140, 330) * 6
            rigid[:, 2] += dz * weight
            local = goal * (1 - rigid[:, 2:] / DISTANCE)
        elif name in GLASSES:
            weight = smooth(z, 52, 300) * 0.96
        else:
            weight = (0.60 + 0.28 * smooth(z, -130, 28)) * 0.7
        rigid[:, :2] += (local - rigid[:, :2]) * weight[:, None]
        vertices[:] = rigid * 0.0002
        if name in ("Head", "Stubble"):
            refine_features(vertices)
        recompute_normals(vertices, normals, faces)


def refine_features(vertices):
    """Match the measured smile and alar rims without moving the chin."""
    x, y, z = (vertices / 0.0002).T
    wide = abs(x - 8)
    # The recessed seam of the lips sat up to 4.2 mm above the original
    # crease. Lower it through the centre, preserving the lifted corners.
    drop = 21 - 6.3 * smooth(wide, 16, 64) + 2 * smooth(wide, 64, 97) + 1.65 * np.tanh((x - 8) * 0.039)
    mouth = smooth(z, 271, 351) * smooth(wide, 182, 102)
    y -= mouth * drop * smooth(-y, 173, 254) * smooth(-y, 398, 294)
    seam = -y - 288.2 + 23 * ((x - 8) / 144) ** 2
    z -= mouth * (2.7 * np.exp(-((seam / 5.6) ** 2)) + 1.7 * np.exp(-(((seam - 14) / 14) ** 2)))

    # Recess the paired openings along their oblique axes. A rounded rim
    # remains visible when the camera moves below the tip of the nose.
    wing = abs(x - 5) - 46
    radius = np.hypot(wing / 21, (z - 439 + 0.68 * wing - 0.042 * x) / 19)
    underside = smooth(-y, 144, 162) * smooth(-y, 201, 181)
    recess = (12 * np.exp(-1.65 * radius**2) - 1.55 * np.exp(-(((radius - 1.08) / 0.34) ** 2))) * underside
    y += recess
    z -= 0.33 * recess
    throat = smooth(-y, 302, 420) * smooth(-y, 610, 488) * smooth(z, 202, 112)
    x -= (x - 8) * 0.0225 * throat
    vertices[:] = np.column_stack((x, y, z)) * 0.0002


def intersections(projected, triangles, samples, width=WIDTH, height=HEIGHT):
    """Find the front triangle and barycentric coordinates at each sample."""
    x, y = np.floor(samples).astype(np.int32).T
    cell = np.clip(y, 0, height - 1) * width + np.clip(x, 0, width - 1)
    order = np.argsort(cell, kind="stable")
    ends = np.zeros(width * height + 1, np.int32)
    ends[1:] = np.cumsum(np.bincount(cell, minlength=width * height))
    inside = (x >= 0) & (x < width) & (y >= 0) & (y < height)
    # Work in bounded chunks. A full dense array over all triangle boxes
    # is much larger than the geometry or the sample set.
    tri_id = np.full(len(samples), -1, dtype=np.int32)
    depth = np.full(len(samples), -999.0, dtype=np.float32)
    uv = np.zeros((len(samples), 2), dtype=np.float32)
    bins = np.floor(projected[:, :2]).astype(np.int32)
    bins = np.clip(bins, 0, np.array([width - 1, height - 1], np.int32))
    ab = projected[triangles[:, 1]] - projected[triangles[:, 0]]
    ac = projected[triangles[:, 2]] - projected[triangles[:, 0]]
    signed = ab[:, 0] * ac[:, 1] - ab[:, 1] * ac[:, 0]
    face = np.flatnonzero(signed < -1.0e-8).astype("i")
    lo = bins[triangles[face]].min(1)
    dims = bins[triangles[face]].max(1) - lo + 1
    size = dims[:, 0] * dims[:, 1]
    total = np.cumsum(size)
    breaks = np.r_[0, np.searchsorted(total, np.arange(380000, total[-1], 380000)), len(face)]
    for start, end in itertools.pairwise(breaks):
        span = size[start:end]
        t = np.repeat(np.arange(start, end, dtype="i"), span)
        d = np.arange(len(t), dtype="i") - (np.cumsum(span, dtype="i") - span)[t - start]
        slot = lo[t, 0] + d % dims[t, 0] + (lo[t, 1] + d // dims[t, 0]) * width
        count = ends[slot + 1] - ends[slot]
        filled = count > 0
        if not filled.any():
            continue
        t, slot, count = t[filled], slot[filled], count[filled]
        i = np.repeat(face[t], count)
        idx = np.arange(len(i), dtype="i") + np.repeat(ends[slot + 1] - np.cumsum(count, dtype="i"), count)
        j = order[idx]
        base = projected[triangles[i, 0]]
        dx, dy = (samples[j] - base[:, :2]).T
        inv = 1.0 / signed[i]
        u = (dx * ac[i, 1] - dy * ac[i, 0]) * inv
        v = (ab[i, 0] * dy - ab[i, 1] * dx) * inv
        z = base[:, 2] + u * ab[i, 2] + v * ac[i, 2]
        valid = (u >= 0) & (v >= 0) & (u + v <= 1) & inside[j] & (z > depth[j])
        j, i, u, v, z = [a[valid] for a in (j, i, u, v, z)]
        np.maximum.at(depth, j, z)
        mask = z == depth[j]
        tri_id[j[mask]] = i[mask]
        uv[j[mask], 0] = u[mask]
        uv[j[mask], 1] = v[mask]
    return tri_id, depth, uv


def project_front(pos):
    x, y, z = pos.T
    # Depth needs the same divide as x and y to be linear across the triangle.
    w = 1 - z / DISTANCE
    scale = PROJECTION / w
    return np.stack([WIDTH / 2 + x * scale, HEIGHT / 2 - y * scale, z / w], axis=-1)


def contour_fit(pos, triangles, alpha):
    """Move the projected outline toward the cutout, preserving physical depth.

    Compare two signed distance fields. The force at the outline extends a
    short distance into the solid and is shared by all neighbouring parts.
    This keeps the frame, cups and hair together even when they overlap.
    """
    grid = np.indices(alpha.shape, dtype="f")[::-1].reshape(2, -1).T

    def distance(mask):
        return (distance_transform_edt(mask) - distance_transform_edt(~mask)).astype("f")

    target = distance(gaussian_filter(alpha.astype("f") / 255, 1.7) > 0.46)
    scale = PROJECTION / (1 - pos[:, 2] / DISTANCE)
    for sigma in (20, 12, 8):
        xy = project_front(pos)
        hits, _, _ = intersections(xy, triangles, grid)
        mask = (hits >= 0).reshape(alpha.shape)
        edge = distance(gaussian_filter(mask.astype("f"), 1.75) > 0.43)
        gy, gx = np.gradient(gaussian_filter(edge, 3))
        weight = np.exp(-0.5 * (edge / 2.6) ** 2)
        force = -(target - edge + 0.75).clip(-16, 16) * weight
        mass = gaussian_filter(weight, sigma) + 0.014

        for axis, gradient in enumerate((gx, -gy)):
            field = gaussian_filter(force * gradient, sigma) / mass
            offset = map_coordinates(field, (xy[:, 1], xy[:, 0]), order=1)
            pos[:, axis] += 0.82 * offset / scale


def close_gaps(pos, triangles, dots):
    """Fit fine silhouette edges that fall between the smoothing kernels."""
    scale = PROJECTION / (1 - pos[:, 2] / DISTANCE)
    for radius in (16, 12, 8, 6):
        xy = project_front(pos)
        hits, _, _ = intersections(xy, triangles, dots)
        outside = dots[hits < 0]
        if not len(outside):
            return
        # Only trace small neighbourhoods around the rays that missed.
        # Use the nearest solid interior, ignoring thin isolated flyaways.
        nearby = np.zeros((HEIGHT, WIDTH), bool)
        u, v = np.rint(outside).astype("i").T
        nearby[v.clip(0, HEIGHT - 1), u.clip(0, WIDTH - 1)] = True
        grid = np.argwhere(maximum_filter(nearby, 41))[:, ::-1]
        inside, _, _ = intersections(xy, triangles, grid.astype("f"))
        mask = np.zeros_like(nearby)
        mask[tuple(grid[inside >= 0, ::-1].T)] = True
        pixels = np.argwhere(distance_transform_edt(mask) > 1.7)[:, ::-1]
        if not len(pixels):
            break
        roots = pixels[cKDTree(pixels).query(outside)[1]]
        delta = outside - roots
        # Average overlapping corrections and bound the displacement to
        # less than the neighbourhood radius, so the surface stays smooth.
        tree = cKDTree(roots)
        uv = xy[:, :2]
        selected = np.flatnonzero(tree.query(uv, distance_upper_bound=3 * radius)[0] < 3 * radius)
        weights = cKDTree(uv[selected]).sparse_distance_matrix(tree, 3 * radius, output_type="coo_matrix")
        confidence = np.linalg.norm(delta, axis=1) ** 1.4
        weights.data = np.exp(-0.5 * (weights.data / radius) ** 2) * confidence[weights.col]
        shift = weights.dot(delta) / (np.asarray(weights.sum(axis=1)) + 1.1)
        length = np.maximum(0.01, np.linalg.norm(shift, axis=1))
        shift *= np.minimum(0.96, 0.58 * radius / length)[:, None]
        pos[selected, 0] += shift[:, 0] / scale[selected]
        pos[selected, 1] -= shift[:, 1] / scale[selected]


def fill_locks(vertices, sections, outside, amount):
    """Close pinholes in the curls by thickening nearby strands radially.

    The roots, tips and paths of the hairs are fixed. Each section is the
    sequence of rings emitted by tube(), followed by its two end caps.
    """
    points = project_front(vertices / 0.0002)
    distances = cKDTree(outside).query(points[:, :2])[0]
    weights = np.exp(-0.5 * (distances / 7) ** 2) * amount
    start = 0
    for count, sides in sections:
        end = start + count * sides
        rings = vertices[start:end].reshape(count, sides, 3)
        width = weights[start:end].reshape(count, sides).max(1)
        start = end + 2
        if width.max() < 1.0e-5:
            continue
        width = gaussian_filter1d(width, 0.85) * np.sin(np.linspace(0, np.pi, count)) ** 0.42
        radial = rings - rings.mean(1, keepdims=True)
        radius = np.linalg.norm(radial, axis=-1).mean(1) / 0.0002
        rings += radial * np.minimum(1.25, width / np.maximum(0.15, radius))[:, None, None]


def shape_bridge(vertices):
    """Ease the acetate saddle into the inside of each rim in cutout coordinates."""
    rings = vertices[:-2].reshape(-1, 30, 3)
    t = np.linspace(-1, 1, len(rings))
    side, u = np.sign(t), abs(t)
    # The shallow top bevel and the arch over the nose meet the slightly
    # asymmetric rims at different heights. Hide each cap inside the frame.
    top = PchipInterpolator([0, 0.26, 0.55, 0.77, 0.90, 1], [43, 44.5, 48.5, 53.8, 56.5, 53.5])(u)
    bottom = PchipInterpolator([0, 0.17, 0.32, 0.46, 0.64, 0.82, 1], [21, 19.5, 14, 11, 29, 41, 49])(u)
    top += side * 2.1 * u
    bottom += side * 3.1 * u
    angle = np.arange(30) * 2 * np.pi / 30
    taper = 1 - 0.93 * np.clip((u - 0.67) / 0.33, 0, 1) ** 1.65
    mid = (top + bottom) / 2
    depth = 424.0 - 3.9 * u * u
    rings[:, :, 0] = (6 + side * u * (49.0 + side * 0.8))[:, None] * 0.0002
    rings[:, :, 1] = (mid[:, None] - 0.5 * (top - bottom)[:, None] * np.sin(angle)) * 0.0002
    rings[:, :, 2] = (depth[:, None] + (10.0 * taper)[:, None] * np.cos(angle)) * 0.0002
    vertices[-2:] = rings[[0, -1]].mean(axis=1)


def unfold_surface(vertices, normals, faces):
    """Relax individual folds left by fitting the outline and curling the hair.

    A thin strip can double back on itself at a tight turn, exposing the
    wrong side of a triangle as the light moves. Constrain its signed area
    along the local surface normal, without smoothing the whole lock.
    """
    def projected_area(points, directions, triangles):
        a, b, c = points[triangles].transpose(1, 0, 2)
        cross = np.cross(b - a, c - a)
        guide = directions[triangles].sum(axis=1)
        guide /= np.maximum(1e-12, np.linalg.norm(guide, axis=1, keepdims=True))
        return np.einsum("ij,ij->i", cross, guide), np.linalg.norm(cross, axis=1), guide

    for _ in range(6):
        signed, area, _ = projected_area(vertices, normals, faces)
        folded = signed < 0.046 * area
        if not folded.any():
            return
        # Revisit all neighbouring triangles. Two further rings of faces
        # supply complete vertex normals at the edge of the working patch.
        active = np.zeros(len(vertices), bool)
        active[faces[folded]] = True
        interior = faces[active[faces].any(axis=1)]
        patch = interior
        for _ in range(2):
            active[patch] = True
            patch = faces[active[faces].any(axis=1)]
        ids, local = np.unique(patch, return_inverse=True)
        points = vertices[ids].astype(float) / 0.0002
        directions = normals[ids].astype(float)
        triangles = np.searchsorted(ids, interior)
        for _ in range(22):
            recompute_normals(points, directions, local.reshape(-1, 3))
            signed, area, guide = projected_area(points, directions, triangles)
            folded = signed < 0.065 * area
            if not folded.any():
                break
            tri = triangles[folded]
            a, b, c = points[tri].transpose(1, 0, 2)
            gradient = np.cross(np.stack([b - c, c - a, a - b], 1), guide[folded, None])
            norm = np.sum(gradient * gradient, axis=(1, 2))
            # A small area floor relative to edge length keeps a sliver from
            # collapsing to zero as it turns back towards the surface.
            step = (0.42 * area[folded] + 0.007 * norm - signed[folded]) / np.maximum(1e-10, norm)
            delta = np.zeros_like(points)
            np.add.at(delta, tri, gradient * step[:, None, None])
            count = np.bincount(tri.ravel(), minlength=len(points))
            points += delta * 1.08 / np.maximum(1, count[:, None] ** 0.76)
        vertices[ids] = points * 0.0002
        recompute_normals(vertices, normals, faces)


def fit_cutout(meshes, triangles, offsets, alpha, dots, curl_sections):
    points = [part[0] for part in meshes.values()]
    pos = np.vstack(points) / 0.0002
    contour_fit(pos, triangles, alpha)
    close_gaps(pos, triangles, dots)
    for vertices, start in zip(points, offsets):
        vertices[:] = pos[start : start + len(vertices)] * 0.0002
    for amount in (1.75, 1.6, 1.5):
        xy = project_front(np.vstack(points) / 0.0002)
        hits, _, _ = intersections(xy, triangles, dots)
        if (hits >= 0).all():
            break
        fill_locks(meshes["Curls"][0], curl_sections, dots[hits < 0], amount)
    shape_bridge(meshes["Bridge"][0])
    for vertices, normals, _, faces in meshes.values():
        recompute_normals(vertices, normals, faces)
        unfold_surface(vertices, normals, faces)


def surface_samples(meshes, photo, curl_sections, *, fit=True):
    """Return the surface pigment and a compact array of 3D points.

    Each ray is traced against the entire assembled head. A dot on a lens
    can never be assigned to the eyelid, or to a second surface behind it.
    """
    source = (Path(__file__).resolve().parents[1] / "public" / "portrait.bin").read_bytes()
    width, height, count = struct.unpack_from("<III", source)
    if (width, height) != (WIDTH, HEIGHT) or len(source) != 12 + count * 8:
        raise ValueError("Expected the 2D portrait particle data for this cutout")
    samples = np.frombuffer(source, dtype="u1", offset=12).reshape(count, 8)
    coords = samples[:, :4].copy().view("<u2") * np.float32([width, height]) / 65535
    points, normals, _, faces = zip(*meshes.values())
    offsets = np.cumsum([0] + [len(p) for p in points[:-1]])
    triangles = np.vstack([f + n for f, n in zip(faces, offsets)]).astype("i")
    if fit:
        fit_cutout(meshes, triangles, offsets, photo[:, :, 3], coords, curl_sections)
    owners = np.repeat(np.arange(len(meshes)), [len(f) for f in faces])
    pos = np.vstack(points) / 0.0002
    xy = project_front(pos)
    z = pos[:, 2]
    w = 1 - z / DISTANCE
    # Trace the original dots and the mesh vertices through the same bins.
    hits, depth, uv = intersections(xy, triangles, np.vstack((coords, xy[:, :2])))
    visible = hits[:count] >= 0
    if not fit and not visible.all():
        # A narrower joint or tapered lock can uncover a few source rays.
        # Only move the local contour, never delete or shift the source dots.
        close_gaps(pos, triangles, coords[~visible])
        for (vertices, part_normals, _, faces), start in zip(meshes.values(), offsets):
            patch = pos[start : start + len(vertices)]
            if np.any(patch != vertices / 0.0002):
                vertices[:] = patch * 0.0002
                recompute_normals(vertices, part_normals, faces)
                unfold_surface(vertices, part_normals, faces)
        pos = np.vstack(points) / 0.0002
        xy = project_front(pos)
        z = pos[:, 2]
        w = 1 - z / DISTANCE
        hits, depth, uv = intersections(xy, triangles, np.vstack((coords, xy[:, :2])))
        visible = hits[:count] >= 0
    if not fit and not visible.all():
        raise ValueError(f"{count - visible.sum()} source particles fall outside the finished portrait near {coords[~visible][:5]}")
    uv = uv[:count][visible]
    anchors = triangles[hits[:count][visible]]
    # Screen barycentrics need reciprocal depth correction on curved surfaces.
    weights = np.column_stack((1 - uv.sum(1), uv))
    weights /= w[anchors]
    weights /= weights.sum(1, keepdims=True)
    positions = np.einsum("ijk,ij->ik", pos[anchors], weights)
    directions = np.einsum("ijk,ij->ik", np.vstack(normals)[anchors], weights)
    directions /= np.maximum(1.0e-6, np.linalg.norm(directions, axis=1, keepdims=True))
    packed = np.zeros((len(anchors), 4), dtype="i1")
    packed[:, :3] = np.rint(directions * 127)
    # In the 2D asset each point is jittered over the first 1.4 pixels
    # of its 2.1-pixel cell. Save that phase for filtering where the cell
    # projects to a single pixel. Two 15-level offsets fit in the padding
    # byte of the normal. The position stays exactly on its triangle.
    phase = np.remainder(coords[visible] + 0.015, 2.1) - 0.715
    dx, dy = np.rint(phase * 10).clip(-7, 7).T
    packed[:, 3] = dx + 15 * dy
    # The buffer contains three contiguous attributes. Four-byte alignment
    # lets the loader create typed array views without copying each point.
    particles = (
        (positions * 0.0002).astype("<f4").tobytes() + packed.tobytes() + samples[visible, 4:].tobytes()
    )
    # Mark vertices hidden by other parts. At silhouette edges use
    # premultiplied colours so the black surround cannot bleed into the skin.
    nearest = depth[count:]
    distance = nearest / (1 + nearest / DISTANCE) - z
    coverage = smooth(distance, 3, 0.25)
    coverage[hits[count:] < 0] = 0
    mesh_id = np.repeat(np.arange(len(meshes)), [len(p) for p in points])
    coverage[(owners[hits[count:]] != mesh_id) & (distance > 0.01)] = 0
    rgba = photo.astype("f")
    rgba[:, :, :3] *= rgba[:, :, 3:] / 255
    blurred = gaussian_filter(rgba, (2.0, 2.0, 0))
    pigment = np.column_stack(
        [map_coordinates(c, (xy[:, 1], xy[:, 0]), order=1) for c in blurred.transpose(2, 0, 1)]
    )
    coverage *= smooth(pigment[:, 3], 45, 215)
    colour = pigment[:, :3] * 255 / (pigment[:, 3:] + 0.001)
    source_colour = np.column_stack((np.clip(colour, 0, 255), np.rint(coverage * 255))).astype("u1")
    print(f"{len(positions):,} of {count:,} portrait particles attached to the surface")
    return source_colour, particles
