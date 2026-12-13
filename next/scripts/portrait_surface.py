"""Fit the rigid portrait to the 2D cutout and plant its particles on the visible triangles.

All projection and visibility calculations happen during the local build.
The application receives ordinary 3D coordinates for both the solid and the
dots, so rotation never needs the source photograph or a per-angle texture.
"""

import numpy as np
from portrait_registration import recompute_normals
from portrait_studies import smooth
from scipy.interpolate import PchipInterpolator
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
