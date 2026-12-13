"""Register the approved portraits to the sculpt, once, at GLB build time.

Measurements are in the original 512-square studies. The renderer uses the fitted cameras
and the geometry. Each surface point gets one fixed diffuse colour.
"""

from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, map_coordinates

STUDIES = Path(__file__).resolve().parents[1] / "output" / "face-concepts-v2"


def smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def blend(a, b, w):
    return a + (b - a) * np.asarray(w)[..., None]


@lru_cache
def study(index):
    with Image.open(STUDIES / f"angle-{index:02}.png") as img:
        rgb = np.asarray(img.convert("RGB"), np.float32)
    if rgb.shape != (512, 512, 3):
        raise ValueError("The approved portrait studies must be 512 x 512")
    # Remove source stipple before the viewer lays grains on the solid.
    fine = gaussian_filter(rgb, (0.91, 0.91, 0))
    low = gaussian_filter(fine, (2.5, 2.5, 0))
    return np.maximum(0, fine + 0.65 * (fine - low) + 0.12 * (rgb - fine))


def sample(index, u, v):
    rgb = study(index)
    return np.stack(
        [map_coordinates(ch, (v, u), order=1, mode="nearest") for ch in rgb.transpose(2, 0, 1)], -1
    )


def fit_geometry(name, p):
    x, y, z = p.T
    # Match the vertical spacing of the frame, nose, closed lips and chin.
    y -= np.interp(y, [0, 320, 530, 712, 820, 922, 1090, 1290], [5, 17, 23, 30, 31, 32, 10, 21])
    if name in ("Head", "Stubble"):
        # Shape the alae, nasolabial plane and round the chin in profile.
        front = smooth(z, 190, 339)
        z += front * (
            10 * np.exp(-(((y - 736) / 54) ** 2) - (x / 60) ** 2)
            + 6 * np.exp(-(((y - 822) / 43) ** 2) - (x / 63) ** 2)
            + 12 * np.exp(-(((y - 1006) / 81) ** 2) - (x / 115) ** 2)
        )
        # The mandibular contour narrows from the cheekbone to the
        # underside, with a round pad below the lower lip.
        jaw = smooth(z, 55, 235) * smooth(y, 760, 966) * smooth(y, 1138, 1065)
        x *= 1 - 0.042 * jaw
        z -= front * (
            13 * np.exp(-(((y - 872) / 49) ** 2) - (x / 113) ** 4)
            + 9 * np.exp(-(((y - 829) / 102) ** 2) - ((abs(x) - 169) / 82) ** 2)
        )
        pad = smooth(z, 55, 176) * smooth(y, 939, 1053)
        y += pad * (
            10 * np.exp(-((x / 101) ** 2) - ((z - 302) / 82) ** 2)
            - 17 * smooth(abs(x), 84, 195)
            - 19 * smooth(z, 293, 103)
        )
    if name in ("Head", "Curls"):
        # Redistribute the crown outwards from the band into the top curls.
        top = smooth(y, 340, 70) * smooth(abs(z + 75), 60, 142)
        y -= top * 11
        # Keep the band proud of the compressed hair beneath it.
        band = smooth(abs(z + 60), 95, 43)
        y += band * smooth(y, 205, 104) * 8
        # Preserve the compression inside the headband, then raise the
        # adjacent occipital curls into the arc of the crown.
        crest = np.exp(-((x / 267) ** 2)) * smooth(y, 242, 95)
        # The rear of the band sits at z=-91. Its inner edge compresses
        # the locks. The outer edge just skims the crest.
        lift = 39 * np.exp(-(((z + 115) / 38) ** 2)) + 10 * np.exp(-(((z + 174) / 105) ** 2))
        y -= crest * lift
        y += smooth(y, 52, 0) * 13
        x *= 1 + 0.035 * top
    if name == "Headband":
        # The band leans back toward the cups with a curved padded rim.
        z += 26 * smooth(y, 512, 90)
        y += 3 * smooth(y, 395, 110)
    if name in ("Headband", "Ear cushions", "Headphone shells", "Yokes"):
        z += 13
        if name != "Headband":
            x -= np.sign(x) * smooth(abs(x), 315, 481) * 14
            y[:] = 665 + (y + 25 - 665) * 0.986
            z += 0.031 * (z + 120)
    if name == "Head":
        # Match the larger, softer clumps at the fringe and the temples.
        r = np.clip((388 - y) / 100, 0, 1)
        r *= smooth(abs(z + 60), 66, 146)
        z += r * smooth(z, 65, 322) * 17
        x += r * np.sign(x) * smooth(abs(x), 200, 337) * 9
        # Ease the pronounced corners of the beard into the neck.
        neck = smooth(y, 886, 1075) * smooth(z, 270, 94)
        x *= 1 + neck * 0.032
        z += neck * 17 * smooth(z, -91, 125)
        y += neck * 6
        # Allow the nape to curve into the base instead of a straight edge.
        y += smooth(y, 944, 1102) * smooth(z, 16, -280) * 23
        x *= 1 - 0.054 * smooth(y, 1024, 1140) * smooth(y, 1261, 1190)
    if name in ("Amber lenses", "Frames", "Bridge"):
        # A slightly raked lens and softer corners on the bridge.
        z += 0.065 * (612 - y)
        y += 4 * smooth(abs(x), 64, 236)
    return p


def paint(name, p, base):
    x, y, z = p.T
    d = 512 / 1395 / (1 - z / 13500)
    u = 256 + x * d
    v = 256 + (y - 640) * d
    ax = abs(x)
    if name == "Head":
        front = sample(2, u, v)
        # Keep the actual orbital skin beneath the glasses. The whole lens
        # footprint and the frame arms are excluded, including both hinges.
        lower = np.interp(abs(u - 256), [0, 9, 24, 57, 94, 115, 135], [239, 247, 279, 284, 281, 264, 256])
        eye = smooth(v, 196, 211) * smooth(v, lower + 11, lower)
        face = smooth(z, 100, 270) * smooth(y, 1116, 1040) * (1 - eye)
        face *= smooth(abs(u - 256), 120, 103)
        # Protect the undercut from the background below the frontal beard.
        chin = np.interp(abs(u - 256), [0, 26, 47, 76, 95, 117], [422, 417, 403, 377, 350, 316])
        face *= smooth(v, chin + 6, chin - 9)
        pigment = blend(base * 0.69, front, 0.98 * face)
        # Side colours meet the frontal face at the temples. The cap over
        # the earcup is masked to prevent printing audio hardware onto skin.
        lateral = abs(x)
        side_u = 274 - 0.375 * z
        side_v = 255 + (y - 640) * 0.372
        side = np.where((x > 0)[:, None], sample(4, side_u, side_v), sample(6, 512 - side_u, side_v))
        side_weight = smooth(lateral, 135, 245) * smooth(z, -102, 85) * smooth(z, 370, 250)
        side_weight *= 1 - smooth(side_u, 227, 249) * smooth(side_v, 175, 199) * smooth(side_v, 365, 338)
        side_weight *= 1 - smooth(side_v, 182, 210) * smooth(side_v, 254, 224)
        side_weight *= smooth(y, 1050, 945) * smooth(y, 351, 466)
        pigment = blend(pigment, side, 0.96 * side_weight)
        # Nape and neck. The dark underside of the jaw comes from study 23.
        rear = sample(5, 256 - x * 0.36, np.minimum(448, 243 + (y - 640) * 0.37))
        neck = smooth(y, 949, 1085) * smooth(z, 273, 111)
        under = sample(23, 256 + x * 0.41, np.clip(328 + (y - 1080) * 0.62 - (z - 216) * 0.13, 282, 444))
        pigment = blend(pigment, under, 0.71 * neck * smooth(z, -155, 45))
        pigment = blend(pigment, rear, 0.92 * smooth(z, -125, -260) * smooth(ax, 268, 197))
        neck_base = sample(2, np.clip(256 + 0.33 * x, 184, 328), np.clip(434 + (y - 1125) * 0.25, 424, 458))
        pigment = blend(pigment, neck_base, 0.62 * smooth(y, 1089, 1179) * smooth(z, -144, 50))

        hair = hair_colour(x, y, z)
        roots = smooth(y, 379, 333) * smooth(z, 92, 282)
        roots = np.maximum(roots, smooth(y, 468, 376) * smooth(ax, 235, 318))
        roots = np.maximum(roots, smooth(y, 852, 630) * smooth(z, 54, -340))
        roots = np.maximum(roots, smooth(y, 341, 251))
        pigment = blend(pigment, hair, roots)
        # The underside continues in the same warm cut as the neck.
        row = y - 0.37 * (z + 112)
        pigment = blend(pigment, [121, 89, 65], smooth(row, 1074, 1160))
        pigment = blend(pigment, [130, 94, 69], 0.80 * smooth(y, 903, 1020) * smooth(z, 114, -58))
        nose = smooth(z, 356, 400) * smooth(y, 670, 733) * smooth(y, 830, 791)
        nostril = np.exp(-(((abs(x) - 49) / 23) ** 4) - ((y - 773 - 0.08 * (abs(x) - 49)) / 9) ** 4)
        pigment = blend(pigment, [13, 8, 6], 0.99 * nose * nostril)
        pigment = blend(pigment, [151, 96, 73], 0.4 * nose * smooth(y, 757, 740) * smooth(y, 683, 733))
        jaw = smooth(y, 997, 1070) * smooth(y, 1164, 1084) * smooth(z, 25, 172)
        pigment *= 1 - 0.24 * jaw[:, None]
        pigment = blend(
            pigment, [166, 111, 78], 0.18 * smooth(z, 150, 345) * smooth(y, 660, 740) * smooth(y, 895, 782)
        )
        return pigment
    if name == "Amber lenses":
        # Normalize the distance to the rim, keeping frame highlights off
        # the lenses. The same lens stays in place through the whole turn.
        amber = sample(2, 256 + x * 0.363, 246 + (y - 615) * 0.35)
        gradient = 0.76 + 0.24 * smooth(y, 590, 655)
        return blend(base * 0.62, amber, 0.94) * (gradient - 0.16 * smooth(y, 658, 706))[:, None]
    if name in ("Headphone shells", "Ear cushions"):
        center = 663 if x.mean() < 0 else 642
        a = 313 - (z + 120) * 0.365
        b = 265 + (y - center) * 0.365
        side = sample(4, a, b) if x.mean() > 0 else sample(6, 512 - a, b)
        tone = blend(base * 0.58, side, 0.48 * smooth(ax, 328, 451))
        # A separation line at the join of the hard shell and cushion.
        return tone * (1 - 0.34 * np.exp(-(((ax - 359) / 9) ** 2)))[:, None]
    return base * 0.69


def hair_colour(x, y, z):
    # The fringe is resolved from the front, the crown from overhead.
    # Weight the sources by position on the scalp, independently of camera.
    u = 256 + 0.372 * x
    v = 256 + 0.369 * (y - 640)
    # Continue the fine curls into the sides without extruding the last
    # row of forehead pixels when a strand falls below the hairline.
    fringe = sample(2, np.clip(u, 133, 380), np.where(v > 154, 308 - v, v).clip(22, 154))
    crown = sample(
        17, np.clip(256 + x * 0.37, 118, 394), np.clip(248 + 0.273 * (y - 640) + 0.256 * z, 77, 271)
    )
    back = sample(5, np.clip(256 - x * 0.37, 131, 380), np.clip(254 + 0.36 * (y - 640), 26, 350))
    # Choose the temporal regions from the matching side. The gimbal and
    # headband in the source are outside the hair sampling regions.
    profile = 269 - 0.36 * z
    border = np.interp(profile, [90, 150, 240, 290, 340, 420], [99, 123, 156, 157, 174, 231])
    vu = np.maximum(40, border - abs(v - border))
    hu = np.clip(profile, 141, 411)
    side = np.where((x > 0)[:, None], sample(4, hu, vu), sample(6, 512 - hu, vu))
    side = blend(side, side * 0.45, smooth(hu, 286, 315) * smooth(hu, 369, 345))
    mid = blend(fringe, side, smooth(abs(x), 194, 318))
    mid = blend(mid, back, smooth(z, -103, -303))
    crown_weight = smooth(y, 283, 97) * smooth(z, -115, 5) * smooth(z, 420, 277) * smooth(abs(x), 331, 207)
    mid = blend(mid, crown, crown_weight)
    # Deep hair immediately next to the band sits in its shadow.
    shadow = smooth(y, 241, 80) * smooth(abs(z + 40), 144, 48)
    mid *= 1 - 0.46 * shadow[:, None]
    return np.clip(1.41 * mid - 14, 4, 216) * (1 - 0.19 * smooth(z, -113, -353))[:, None]


def refine_colours(parts):
    """Robust multiview estimation on the vertices of the finished sculpt.

    Reject samples on the far side and limit the influence of disagreeing
    observations. One RGB value survives per vertex. No angular colour keys.
    """
    import json

    from scipy.ndimage import maximum_filter
    from scipy.spatial.transform import Rotation

    cameras = json.loads((STUDIES.parents[1] / "app/face/cameras.json").read_text())
    positions = []
    normals = []
    colours = {}
    weights = []
    for name, chunks in parts.items():
        pts, ns, cs, _ = zip(*chunks)
        pts = np.vstack(pts)
        positions.append(pts)
        normals.append(np.vstack(ns))
        base = np.vstack(cs)
        if name == "Curls":
            x, y, z = pts.T
            # Retain fine strands over the broad light and shade of the curl.
            base = hair_colour(x, 640 - y, z) * 1.17 + (base - 37) * .77
        colours[name] = np.clip(base, 0, 255)
        weight = {
            "Curls": 0.34,
            "Head": 0.84,
            "Amber lenses": 0.36,
            "Headband": 0.6,
            "Ear cushions": 0.67,
            "Headphone shells": 0.82,
        }.get(name, 0.0)
        weights.append(np.full(len(base), weight, dtype=np.float32))

    p = np.vstack(positions).astype("f")
    n = np.vstack(normals).astype("f")
    base = np.vstack(list(colours.values())).astype("f")
    prior = np.concatenate(weights)
    _, y, z = p.T
    # Preserve recessed detail and the individually registered frontal
    # features. No reflected hardware can contribute to the orbital skin.
    head = slice(0, len(colours["Head"]))
    front = smooth(z[head], 229, 353) * smooth(y[head], -445, -334)
    prior[head] *= 1 - 0.73 * front
    prior[head] *= 1 - smooth(y[head], -119, -88) * smooth(y[head], 138, 110) * smooth(z[head], 102, 210)
    correction = np.zeros_like(base)
    count = np.full(len(p), 0.6, dtype="f")
    for index, (yaw, pitch, roll, dx, dy, scale) in enumerate(cameras, 1):
        r = Rotation.from_euler("ZXY", [roll, pitch, yaw], degrees=True).as_matrix().astype("f")
        px, py, pz = np.einsum("ij,kj->ik", r, p) * scale
        scale2 = 1 / (1 - pz / 13500)
        u = 256 + (px * (512 / 1395) + dx) * scale2
        v = 256 + (-py * (512 / 1395) + dy) * scale2
        ix = np.rint(u).astype(int).clip(0, 511)
        iy = np.rint(v).astype(int).clip(0, 511)
        depth = np.full((512, 512), -850, dtype="f")
        np.maximum.at(depth, (iy, ix), pz)
        depth = maximum_filter(depth, 3)
        nz = np.einsum("j,kj->k", r[2], n)
        live = np.where((nz > 0.17) & (depth[iy, ix] - pz < 13) & (prior > 0))[0]
        obs = sample(index, u[live], v[live])
        # Use channel ratios as well as luminance to reject unrelated
        # colours along silhouette edges and around the accessory rims.
        expected = 0.70 * base[live]
        delta = obs - expected
        chroma = delta[:, 0] - delta[:, 2]
        w = (nz[live] ** 1.4) / (1 + (delta.mean(1) / 37) ** 2 + (chroma / 28) ** 2)
        w *= smooth(obs.max(1), 16, 32)
        correction[live] += w[:, None] * delta.clip(-47, 47)
        count[live] += w
    updated = base + correction * (prior / (0.70 * count))[:, None]
    start = 0
    for name, vertices in zip(parts, positions):
        colours[name] = updated[start : start + len(vertices)]
        start += len(vertices)
    return colours
