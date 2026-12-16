# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy==2.5.5", "pillow==13.0.0", "scipy==1.18.1"]
# ///
"""Build the private portrait.glb with uv run scripts/build-portrait-3d.py.

Requires data/portrait-reference.png and the approved angle-01.png through
angle-30.png under output/face-concepts-v2. The original point seeds come from
public/portrait.bin. The fitted cameras are shared
with the viewer. Source images are only used at build time.

By default the build reapplies the local registration and lighting caches.
Use --relight for only the final lighting pass after editing the sculpt. To regenerate
the fit, run the local dev server and use
uv run --with opencv-python-headless scripts/build-portrait-3d.py --refit
with Playwright Chromium installed or PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH set.

Sculpt in the front cutout's pixel coordinates. Depth follows the side
photograph, with the shorter, rounded jaw in the approved 07–12 studies.
The output contains indexed solids with vertex colour and directional lighting.
Each vertex carries eight signed coefficients for diffuse studio lighting.
Curls also carry a tangent and gloss for strand highlights. The last lighting passes
account for the changes in reflectance after grooming and shaping the accessories.
There are no images, animation tracks or cameras.
"""

import argparse
import json
import struct
from pathlib import Path

import numpy as np
from numpy import cos, exp, pi, sin, sqrt
from PIL import Image
from portrait_detail import curl_flow, finish_strands, refine_profile, round_neck
from portrait_finish import finish_geometry, quantize, refine_muzzle, trim
from portrait_registration import recompute_normals, register, relight_surface
from portrait_studies import fit_geometry, paint, refine_colours
from portrait_surface import align_front, surface_samples
from scipy.interpolate import CubicSpline, LinearNDInterpolator, PchipInterpolator
from scipy.ndimage import gaussian_filter1d, map_coordinates
from scipy.spatial import cKDTree

DATA = Path(__file__).resolve().parents[1] / "data"
photo = np.asarray(Image.open(DATA / "portrait-reference.png").convert("RGB"))
if photo.shape != (1278, 1230, 3):
    raise ValueError("Expected the original 1230 by 1278 portrait cutout")
rng = np.random.default_rng(492)
field = rng.normal(size=(56, 56, 56))
parts = {}


def noise(x, y, z, scale):
    return map_coordinates(field, np.array([x, y, z]) / scale, mode="grid-wrap", order=1)


def mix(a, b, t):
    w = np.asarray(t)[..., None]
    return a * (1 - w) + b * w


def rgb(color, v):
    return np.asarray(color) * np.asarray(v)[..., None]


def smooth(x, start, end):
    t = np.clip((x - start) / (end - start), 0, 1)
    return t * t * (3 - 2 * t)


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def xyz(*v):
    return np.stack(np.broadcast_arrays(*v), axis=-1)


def curve(t, rows):
    keys = np.asarray(rows)
    return np.moveaxis(PchipInterpolator(keys[:, 0], keys[:, 1:])(t), -1, 0)


def grid(n, m):
    return np.meshgrid(np.arange(n) / n, np.linspace(0, 1, m + 1))


def photo_color(x, y):
    return photo[
        np.clip(np.rint(y).astype(int), 0, 1277), np.clip(np.rint(x + 620).astype(int), 0, 1229)
    ].astype(float)


def solid(name, p, color, loop=False):
    """Connect rings, welding the seam and closing each end with a single pole."""
    h, w = p.shape[:2]
    p = p.reshape(-1, 3).copy()
    c = np.broadcast_to(color, (h, w, 3)).reshape(-1, 3)
    p = fit_geometry(name, p)
    if name in ("Head", "Amber lenses", "Headphone shells", "Ear cushions"):
        c = paint(name, p, c) / 0.69
    p = (p - [0, 640, 0]) * [1, -1, 1]
    ids = np.arange(h * w).reshape(h, w)
    if not loop:
        for row in (0, -1):
            if np.ptp(p[ids[row]], axis=0).max() < 0.01:
                ids[row, :] = ids[row, 0]
            else:
                cap = len(p)
                p = np.vstack((p, p[ids[row]].mean(0)))
                c = np.vstack((c, c[ids[row]].mean(0)))
                end = np.full(w, cap)
                ids = np.vstack((end, ids)) if row == 0 else np.vstack((ids, end))
    else:
        ids = np.vstack((ids, ids[0]))
    a = ids[:-1].ravel()
    b = np.roll(ids[:-1], -1, axis=1).ravel()
    d = ids[1:].ravel()
    e = np.roll(ids[1:], -1, axis=1).ravel()
    f = np.vstack((np.stack((a, b, d), axis=1), np.stack((b, e, d), axis=1)))
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
    used, idx = np.unique(f.ravel(), return_inverse=True)
    f = idx.reshape(-1, 3)
    p, c = p[used], c[used]
    a, b, d = p[f].transpose(1, 0, 2)
    n = np.cross(b - a, d - a)
    if (a * n).sum() < 0:
        f = f[:, ::-1]
        n = -n
    normals = np.zeros_like(p)
    for i in range(3):
        np.add.at(normals, f[:, i], n)
    parts.setdefault(name, []).append((p, unit(normals), c, f))


def tube(name, path, radius, color, sides=9):
    """Sweep a tapered strand along a spatial curve with a transported frame."""
    if name == "Curls":
        curl_sections.append((len(path), sides))
    tangent = unit(np.gradient(path, axis=0))
    v = np.eye(3)[np.argmin(abs(tangent[0]))]
    axes = []
    for t in tangent:
        v = unit(v - t * np.dot(t, v))
        axes.append(v)
    angle = 2 * pi * np.arange(sides) / sides
    frame = (
        np.array(axes)[:, None] * cos(angle)[:, None]
        + np.cross(tangent, axes)[:, None] * sin(angle)[:, None]
    )
    p = path[:, None] + frame * np.asarray(radius)[..., None, None]
    solid(name, p, color)


# The chin turns underneath the mouth and continues down the throat. These
# rings describe the whole bust, including the nape, in a single closed skin.
# t, front y, side y, rear y, half width, front z, side z, rear z
sections = [
    [0, 54, 54, 54, 0, 0, 0, 0],
    [1, 65, 65, 65, 104, 117, -10, -135],
    [2, 105, 105, 105, 217, 247, -31, -238],
    [3, 190, 190, 190, 296, 348, -50, -343],
    [4, 270, 270, 270, 334, 400, -55, -396],
    [5, 340, 340, 340, 346, 398, -54, -425],
    [6, 391, 391, 391, 337, 365, -61, -430],
    [7, 460, 460, 460, 328, 381, -67, -420],
    [8, 531, 531, 531, 316, 393, -76, -411],
    [9, 583, 583, 583, 311, 372, -81, -400],
    [10, 640, 640, 640, 304, 351, -85, -390],
    [11, 710, 710, 710, 298, 352, -85, -373],
    [12, 765, 765, 765, 292, 355, -83, -362],
    [13, 815, 810, 803, 284, 360, -78, -350],
    [14, 872, 856, 834, 276, 363, -62, -340],
    [15, 922, 893, 857, 266, 360, -50, -330],
    [16, 974, 926, 883, 254, 356, -45, -325],
    [17, 1033, 955, 906, 235, 354, -50, -317],
    [18, 1086, 981, 930, 221, 346, -62, -312],
    [19, 1116, 1004, 956, 215, 326, -73, -310],
    [20, 1128, 1027, 976, 212, 280, -82, -311],
    [21, 1126, 1046, 994, 212, 220, -91, -313],
    [22, 1112, 1061, 1011, 213, 160, -100, -316],
    [23, 1111, 1076, 1028, 214, 120, -108, -320],
    [24, 1140, 1091, 1046, 218, 104, -115, -324],
    [25, 1180, 1112, 1062, 227, 88, -121, -331],
    [26, 1232, 1138, 1081, 240, 71, -130, -342],
    [27, 1244, 1150, 1092, 235, 57, -132, -337],
    [28, 1227, 1164, 1121, 168, -1, -136, -285],
    [29, 1174, 1174, 1174, 0, -137, -137, -137],
]


def hairline(x, z):
    return (
        np.interp(
            z,
            [-450, -320, -207, -84, 30, 121, 200, 320, 423],
            [908, 850, 670, 562, 480, 419, 372, 367, 380],
        )
        + 31 * sin(x / 83)
        + 10 * cos(x / 22)
    )


def sculpt():
    u, v = grid(620, 456)
    # Extra angular resolution in front, particularly around nose and eyelids.
    a = u * 2 * pi - 0.44 * sin(u * 2 * pi)
    t = v * 29
    fy, sy, by, w, front, mid, back = curve(t, sections)
    f = cos(a)
    jaw = smooth(t, 14, 18) * smooth(t, 26, 21)
    y = sy + np.where(f > 0, (fy - sy) * np.maximum(f, 0) ** (1.8 + 0.52 * jaw), (by - sy) * f * f)
    x = w * sin(a)
    # Round the undercut of the jaw and level the cut through the neck.
    y -= smooth(t, 15, 19) * smooth(t, 23, 20) * smooth(abs(x), 102, 211) * 20
    full = smooth(t, 4, 8) * smooth(t, 21, 17)
    z = mid + np.where(f > 0, (front - mid) * np.maximum(f, 0) ** (1 - 0.26 * full), (mid - back) * f)

    def l(cx, cy, sx, sy):
        return exp(-(((abs(x) - cx) / sx) ** 2) - ((y - cy) / sy) ** 2)

    relief = (
        10 * l(145, 537, 98, 50)
        - 17 * l(141, 620, 101, 57)
        + 6 * l(144, 615, 72, 41)
        + 9 * l(147, 663, 78, 29)
        + 19 * l(164, 737, 81, 65)
        - 9 * l(204, 851, 57, 66)
    )
    # Measured sagittal section, broad tip and paired alar wings.
    bridge = curve(
        np.clip(y, 525, 870),
        [
            [525, 394, 52],
            [570, 377, 45],
            [612, 379, 37],
            [660, 407, 39],
            [712, 444, 43],
            [751, 469, 53],
            [776, 475, 59],
            [798, 463, 58],
            [813, 438, 49],
            [822, 414, 37],
            [832, 399, 31],
            [870, 384, 32],
        ],
    )
    relief += (
        (bridge[0] - front)
        * exp(-(abs((x - 4) / bridge[1]) ** 2.25))
        * smooth(y, 522, 562)
        * smooth(y, 887, 846)
    )
    relief += 40 * l(64, 791, 27, 29) - 16 * l(54, 811, 17, 9)
    lip = y + 19 * (x / 140) ** 2
    relief += 16 * l(0, 891, 118, 69) - 6 * l(1, 858, 14, 29)
    relief += exp(-((x / 120) ** 4)) * (
        8 * exp(-(((lip - 905) / 17) ** 2))
        - 4 * exp(-(((lip - 919) / 5) ** 2))
        + 13 * exp(-(((lip - 940) / 23) ** 2))
    )
    relief += -10 * l(137, 901, 25, 22) - 4 * l(0, 991, 96, 28) + 7 * l(0, 1062, 87, 49)
    z += relief * smooth(f, 0.08, 0.48) * smooth(t, 22, 18)
    # Raise the nose tip slightly and roll the alar rim underneath it.
    y -= smooth(z, 380, 445) * exp(-(((y - 779) / 82) ** 2)) * 16
    z += (
        smooth(t, 22, 24)
        * smooth(t, 27, 25)
        * smooth(f, 0.2, 0.7)
        * (13 * l(0, 1163, 38, 43) + 9 * l(95, 1144, 29, 95))
    )
    # Blend the mental fold and upper lip towards the chin. The throat
    # comes forward under the beard instead of dropping behind the jaw.
    z += smooth(f, 0.62, 0.96) * (10 * l(0, 846, 57, 41) + 5 * l(0, 986, 84, 42))
    z += smooth(t, 20, 22.8) * smooth(t, 28, 25) * smooth(f, 0.5, 0.96) * 18
    y -= smooth(t, 17, 20) * smooth(t, 24, 22) * smooth(f, 0.18, 1) * 6
    z += smooth(t, 22, 25) * smooth(z, 15, 95) * 4
    # The closed smile has a rounded upper lip and slight turn at the corners.
    z += (
        smooth(z, 177, 320)
        * exp(-((x / 132) ** 4))
        * np.interp(
            y,
            [779, 809, 826, 840, 861, 883, 900, 918, 938, 965, 985, 1020, 1070, 1120],
            [0, 0, -4, -4, 5, 14, 19, 14, 19, 14, 10, 2, 1, 0],
        )
    )
    z -= smooth(z, 374, 442) * exp(-(((y - 768) / 62) ** 2)) * 14
    z += smooth(z, 295, 362) * l(65, 788, 25, 24) * 9
    y -= smooth(z, 371, 433) * exp(-(((y - 771) / 66) ** 2)) * 6
    # Soften the corners of the jaw while preserving the profile's rounded chin.
    z -= 16 * smooth(t, 14, 18) * smooth(t, 22, 20) * smooth(abs(x), 73, 184) * smooth(f, 0.1, 0.65)
    hair = smooth(y, hairline(x, z) + 10, hairline(x, z) - 24) * smooth(t, 0, 2)
    volume = (17 * noise(x, y, z, 52) + 4 * noise(x, y, z, 24)) * hair * smooth(y, 663, 287)
    x += volume * sin(a)
    z += volume * f
    y -= volume * smooth(y, 340, 90)
    arch = 550 - 471 * sqrt(np.maximum(0, 1 - (x / 401) ** 2))
    y += smooth(abs(z + 92), 93, 49) * np.maximum(0, arch - y) * smooth(y, 398, 145)
    # Submandibular slope from the underside of the chin to the neck.
    y -= smooth(t, 16, 21) * smooth(t, 25, 22) * smooth(f, 0.3, 1) * 11
    z += smooth(t, 21, 23) * smooth(t, 26, 23) * smooth(f, 0.42, 1) * 17
    # Keep the jaw's shadow above the neckline, with a soft oval front.
    y += smooth(t, 17, 19) * smooth(t, 24, 21) * smooth(f, 0.5, 0.98) * 9
    x *= 1 - 0.029 * smooth(t, 15, 18) * smooth(t, 22, 19) * smooth(f, 0.02, 0.4)
    x *= 1 - 0.02 * smooth(t, 23, 26)
    x *= 1 - 0.018 * smooth(t, 13, 16) * smooth(t, 20, 17)
    y -= smooth(t, 13, 16) * smooth(t, 20, 18) * smooth(abs(x), 165, 243) * 5
    # Reduce creases at the back of the skull and eliminate a flat ledge
    # at the base. Filter along rings only, away from facial features.
    coords = xyz(x, y, z)
    coords = mix(
        coords,
        gaussian_filter1d(coords, 5.5, axis=0, mode="nearest"),
        0.92 * smooth(t, 11, 17) * smooth(t, 27, 24) * smooth(f, 0.7, -0.25),
    )
    # Round only the underside: leave the front silhouette, mouth and
    # chin pad intact. Ease the change in direction into the throat.
    under = smooth(t, 18.7, 21.6) * smooth(t, 25.8, 23.5) * smooth(f, 0.1, 0.93)
    coords[..., 1] += 9 * under
    coords[..., 2] += 8 * under
    coords = mix(coords, gaussian_filter1d(coords, 10, axis=0), under)
    # The approved profiles have a continuous slope from the base of the
    # nose to the lips. Fill the philtrum and roll the chin towards the neck.
    lower = smooth(f, 0.36, 0.9) * smooth(t, 21, 18)
    coords[..., 2] += lower * (
        6 * l(0, 836, 88, 36)
        + 10 * l(0, 931, 121, 108)
        + 16 * l(111, 885, 75, 95)
        + 9 * l(0, 1025, 104, 65)
        + 9 * l(63, 785, 37, 27)
    )
    coords[..., 1] -= lower * (9 * l(0, 922, 170, 100) + 12 * l(120, 1036, 130, 90))
    jaw = smooth(t, 14, 19) * smooth(t, 24, 21) * smooth(f, 0.14, 0.85)
    coords[..., 1] -= jaw * (23 + 29 * smooth(abs(x), 45, 180))
    coords[..., 2] += jaw * (7 - 30 * smooth(abs(x), 78, 176))
    # An oval, angled neckline seen in both the front study and the profiles.
    coords[..., 0] *= 1 + 0.063 * smooth(t, 22, 26)
    coords[..., 1] -= 12 * smooth(t, 15, 16) * smooth(t, 24, 21) * smooth(f, 0.20, 0.96)
    # Round the tip and turn the nostril edge back under the nose.
    nose = smooth(z, 340, 410) * exp(-((x / 103) ** 6))
    coords[..., 1] += nose * (19 * l(0, 756, 77, 49) + 10 * l(60, 786, 32, 27))
    coords[..., 2] += nose * (15 * l(0, 765, 64, 42) - 10 * l(49, 803, 21, 11))
    coords[..., 2] -= smooth(z, 290, 380) * l(0, 499, 203, 83) * 9
    # Give the nape a longer fade and take the flare out of the back
    # where it meets the cut plane.
    coords[..., 0] *= 1 - 0.045 * smooth(t, 13, 17) * smooth(t, 22, 18) * smooth(f, 0.4, -0.17)
    # Relax the rear contour from below the cushions into the nape.
    back = smooth(z, 45, -95) * smooth(t, 10, 14) * smooth(t, 25, 20)
    coords[..., 0] *= 1 - 0.088 * back
    coords = mix(coords, gaussian_filter1d(coords, 10, axis=0), back)
    # Close the neck on one oblique plane. The final rings round the
    # perimeter without changing the slope between front, sides and rear.
    c = np.clip(t, 23, 29)
    width, depth, drop = curve(
        c,
        [
            [23, 213, 224, -95],
            [24, 217, 221, -70],
            [25, 228, 224, -36],
            [26, 240, 224, -11],
            [26.65, 244, 225, -4],
            [27, 242, 223, 0],
            [28, 168, 161, 19],
            [29, 0, 0, 29],
        ],
    )
    end_z = -112 + depth * f
    end = xyz(width * sin(a), 1198 + 0.37 * (end_z + 112) + drop, end_z)
    # Match the lift at the corners of the closed smile.
    coords[..., 1] -= 7 * l(117, 901, 48, 47) * smooth(z, 199, 330)
    # Shorten the lower face evenly, retaining the undercut. Round the
    # projecting nose tip into the alae instead of sharpening its profile.
    coords[..., 1] -= lower * (10 * l(0, 928, 175, 87) + 9 * l(0, 1065, 167, 82))
    coords[..., 2] += lower * (8 * l(0, 893, 98, 52) - 7 * l(0, 1054, 123, 59))
    coords[..., 2] += nose * (9 * l(0, 789, 52, 25) - 7 * l(0, 750, 45, 28))
    return mix(coords, end, smooth(t, 23, 26))


def skin(p):
    x, y, z = p.transpose(2, 0, 1)
    n = noise(x, y, z, 5)
    front = smooth(z, 81, 223)
    side = smooth(abs(x), 229, 290)
    skin = rgb([209, 141, 103], 0.94 + 0.08 * noise(x, y, z, 63) + 0.07 * n)
    edge = 997 - 0.53 * abs(x) + 17 * noise(x, y, z, 18)
    beard = smooth(y, edge - 42, edge + 77) * smooth(z, -215, 37)
    skin = mix(skin, rgb([68, 46, 36], 1 + 0.48 * n), beard)
    hair = smooth(y, hairline(x, z) + 46, hairline(x, z) - 15)
    base = mix(skin, rgb([49, 43, 43], 0.86 + 0.34 * n + 0.33 * noise(x, y, z, 33)), hair)
    # Remove all pixels occupied by the original spectacles before sampling.
    # The orbit, lids and brows are sculpted independently of the lenses.
    socket = smooth(y, 501, 559) * smooth(y, 804, 744) * smooth(abs(x), 8, 45)
    socket = np.maximum(socket, smooth(y, 526, 561) * smooth(y, 693, 630))
    socket = np.maximum(socket, smooth(abs(x), 4, 41) * smooth(y, 507, 560) * smooth(y, 807, 752))
    socket = np.maximum(socket, smooth(abs(x), 239, 281) * smooth(y, 496, 544) * smooth(y, 823, 731))
    shade = exp(-(((abs(x) - 142) / 117) ** 2) - ((y - 620) / 82) ** 2)
    base = mix(base, rgb([213, 146, 111], 1 - 0.28 * shade + 0.035 * n), socket * smooth(z, 140, 235))
    brow = exp(-(((y - 532 - 0.0021 * (abs(x) - 164) ** 2) / 16) ** 2) - ((abs(x) - 148) / 112) ** 4)
    base = rgb(base, 1 - 0.70 * brow * smooth(z, 111, 234))
    image_y = (
        y + smooth(z, 376, 437) * exp(-(((y - 760) / 82) ** 2)) * 5 + 8 * exp(-(((y - 913) / 53) ** 2))
    )
    raw = photo_color(x, image_y)
    weight = front * (1 - side) * (1 - socket)
    # Stop projecting the frontal stubble as the surface turns underneath.
    row = np.linspace(0, 29, len(x))[:, None]
    weight *= smooth(row, 19.25, 17.65)
    weight *= smooth(z, 130, 244)
    weight *= 1 - 0.63 * hair * smooth(y, 389, 279)
    color = mix(base, raw, weight)
    # Shade the bridge continuously through the formerly hidden area.
    bridge = exp(-((x / 37) ** 2) - ((y - 686) / 47) ** 2)
    color = mix(color, [238, 167, 139], 0.72 * bridge * smooth(z, 291, 363))
    brow = exp(-(((y - 538 - 0.002 * (abs(x) - 155) ** 2) / 17) ** 2) - ((abs(x) - 148) / 105) ** 4)
    color = rgb(color, 1 - 0.16 * brow * smooth(z, 124, 228))
    corner = exp(-(((abs(x) - 137) / 101) ** 4) - ((y - 614) / 41) ** 2)
    color = rgb(color, 1 - 0.24 * corner * smooth(z, 175, 242))
    color = rgb(color, 1 - 0.14 * smooth(y, 287, 353) * smooth(y, 467, 388) * smooth(z, 154, 295))
    color = rgb(
        color, 1 - 0.18 * exp(-(((y - 933) / 71) ** 2)) * smooth(abs(x), 137, 240) * smooth(z, 10, 193)
    )
    moustache = exp(-(((y - 862 - 0.0024 * x * x) / 29) ** 2) - (x / 147) ** 6)
    color = rgb(color, 1 - 0.32 * moustache * smooth(z, 206, 332))
    color = rgb(color, 1 - 0.21 * smooth(y, 897, 985) * smooth(abs(x), 111, 171) * smooth(z, 55, 210))
    # Fade the underside of the beard into the neck rather than stretching
    # the frontal beard or exposing a painted edge at the nape.
    stubble = rgb([67, 45, 34], 1 + 0.58 * noise(x, y, z, 3) + 0.17 * noise(x, y, z, 12))
    color = mix(color, stubble, 0.63 * smooth(row, 16.8, 19.4) * smooth(z, 76, 189))
    throat = rgb(
        [195, 128, 86],
        (0.6 + 0.37 * smooth(y, 963, 1197) + 0.06 * n)
        * (1 - 0.43 * smooth(row, 25.6, 22) * smooth(z, -95, 66)),
    )
    throat = mix(throat, rgb([46, 36, 33], 1 + 0.3 * n), smooth(z, -160, -294) * smooth(y, 1020, 867))
    color = mix(color, throat, smooth(row, 19 + 2 * smooth(z, -55, 100), 22 + 2 * smooth(z, -55, 100)))
    color = rgb(color, 1 - 0.79 * smooth(row, 26.65, 27.45))
    fade = smooth(y, 783, 885) * smooth(z, 30, -150)
    color = mix(color, rgb([166, 106, 71], 0.94 + 0.12 * n), 0.18 * fade * smooth(y, 978, 877))
    color = rgb(color, 1 + 0.09 * smooth(z, -116, 120) * smooth(row, 21, 25))
    # A shallow crease and shadow in the orbit behind the lower lid.
    color = rgb(
        color, 1 - 0.06 * exp(-(((y - 644) / 22) ** 2) - ((abs(x) - 134) / 66) ** 4) * smooth(z, 182, 255)
    )
    color = rgb(color, 1 + 0.025 * exp(-(((y - 942) / 28) ** 2) - (x / 117) ** 4) * smooth(z, 203, 320))
    # Soft sideburns and a graded shadow under the cheek and lower lip.
    cheek = smooth(abs(x), 67, 174) * smooth(z, -75, 126) * smooth(row, 19, 15)
    color = rgb(color, 1 - 0.14 * cheek * smooth(y, 692, 846))
    color = rgb(color, 1 - 0.18 * smooth(z, -119, 71) * smooth(abs(x), 205, 300) * smooth(y, 884, 726))
    color = rgb(color, 1 + 0.06 * exp(-(((y - 930) / 36) ** 2) - (x / 118) ** 4) * smooth(z, 254, 330))
    # Paired nostril openings sit on the underside. Darken the narrow
    # recess behind the rim and retain the rounded highlight at the tip.
    tip = smooth(z, 375, 424) * exp(-((x / 74) ** 4) - ((y - 781) / 24) ** 2)
    wing = exp(-(((abs(x) - 64) / 34) ** 2) - ((y - 784) / 23) ** 2) * smooth(z, 351, 389)
    color = mix(color, [202, 138, 94], wing * 0.73)
    color = mix(color, [222, 159, 113], tip * 0.7)
    aperture = exp(-(((abs(x) - 49) / 20) ** 4) - ((y - 803 - 0.12 * (abs(x) - 49)) / 6.8) ** 4)
    color = mix(color, [22, 12, 8], aperture * smooth(z, 361, 391))
    color = rgb(color, 1 - 0.10 * smooth(y, 560, 469) * smooth(z, 240, 335))
    lip = y + 23 * (x / 140) ** 2
    color = mix(
        color,
        [225, 137, 124],
        0.92 * exp(-(((lip - 930) / 17) ** 2) - (x / 121) ** 6) * smooth(z, 270, 349),
    )
    color = mix(
        color, [32, 17, 11], 0.93 * exp(-(((lip - 912) / 4.9) ** 2) - (x / 148) ** 8) * smooth(z, 205, 320)
    )
    color = rgb(color, 1 - 0.27 * exp(-(((y - 970) / 25) ** 2) - (x / 111) ** 4) * smooth(z, 240, 344))
    color = rgb(color, 1 + 0.23 * smooth(row, 20, 23) - 0.28 * smooth(row, 24, 27))
    color = rgb(color, 1 - 0.45 * smooth(z, -20, -180) * smooth(row, 23, 16))
    color = rgb(color, 1 + 0.08 * smooth(z, 80, 250) * smooth(row, 14, 16) * smooth(row, 21, 18))
    color = rgb(color, 1 - 0.08 * smooth(y, 412, 514) * smooth(y, 576, 522) * smooth(z, 252, 360))
    color = mix(
        color, [183, 109, 96], 0.52 * exp(-(((lip - 898) / 10) ** 2) - (x / 115) ** 4) * smooth(z, 230, 320)
    )
    # Preserve warm cheek planes on the shadow side of the portrait.
    cheek_plane = exp(-(((abs(x) - 165) / 101) ** 2) - ((y - 781) / 124) ** 2) * smooth(z, 77, 245)
    color = rgb(color, 1 + 0.095 * cheek_plane)
    color = mix(
        color, [103, 67, 47], 0.48 * exp(-(((y - 974) / 18) ** 2) - (x / 61) ** 4) * smooth(z, 271, 360)
    )
    color = mix(color, [30, 28, 26], smooth(row, 26.7, 27.3))
    return color


head = sculpt()
solid("Head", head, skin(head))


def stubble():
    """Scatter tapered, short beard hairs along the surface of the jaw."""
    pts = head.reshape(-1, 3)
    x, y, z = pts.T
    n = unit(np.cross(np.gradient(head, axis=1), np.gradient(head, axis=0))).reshape(-1, 3)
    # Orient the normal away from the centre, also under the jaw.
    n *= np.sign((n * (pts - [0, 796, -35])).sum(1))[:, None]
    roots = np.where(
        (y > 984 - 0.54 * abs(x)) & (y < 1110) & (z > 48) & (abs(x) < 271) & ((abs(x) > 153) | (y > 962))
    )[0]
    strand_rng = np.random.default_rng(34)
    t = np.linspace(0, 1, 4)
    for i in strand_rng.choice(roots, 1900, replace=False):
        length = strand_rng.uniform(5, 13)
        tangent = unit([strand_rng.normal(-pts[i, 0] * 0.002, 0.37), 1, strand_rng.normal(-0.2, 0.32)])
        path = (
            pts[i]
            + (length * t[:, None]) * tangent
            + n[i] * (length * (0.72 * t - 0.3 * t * t) - 2)[:, None]
        )
        shade = strand_rng.choice([33, 53, 88, 162, 224], p=[0.46, 0.29, 0.15, 0.076, 0.024])
        tube("Stubble", path, [0.6, 0.88, 0.53, 0.09], [shade, shade * 0.91, shade * 0.82], 4)


stubble()

# Fit the eyes to the actual socket surface so the outer corners follow the
# temple, with the inner corners meeting the nasal bridge.
orbital = head[(head[:, :, 1] > 468) & (head[:, :, 1] < 766) & (head[:, :, 2] > 107)]
socket_depth = LinearNDInterpolator(orbital[:, :2], orbital[:, 2])


def eye(sign):
    # The exposed cornea is convex across both axes. Each lid follows its
    # margin, then falls back to the socket independently of the glasses.
    def rims(t):
        x = sign * (136 + 63 * t)
        line = 623 - 3 * t + 1.4 * cos(pi * t)
        arc = np.maximum(0, 1 - t * t) ** 0.74
        upper = line - 24 * arc * (1 - 0.20 * t)
        lower = line + 14 * arc * (1 + 0.10 * t)
        return x, upper, lower

    def cornea(t, y):
        return (1 - t * t) * (14 + 3 * t - 0.006 * (y - 623) ** 2)

    u, v = grid(92, 68)
    t = 2 * v - 1
    x, upper, lower = rims(t)
    y = (upper + lower) / 2 + sin(2 * pi * u) * (lower - upper) / 2
    front = smooth(cos(2 * pi * u), -0.42, 0.19)
    z = socket_depth(x, y) + front * cornea(t, y) - (1 - front) * 18 * (1 - t * t)
    # Centre both irises on the lid openings. Keep a single light source
    # in world space, with the same catchlight offset in both eyes.
    iris_x = sign * 136
    iris_y = 619
    dx, dy = x - iris_x, y - iris_y
    radius = np.hypot(dx, dy)
    # Around each iris, use the same forward-facing corneal curvature.
    # Fade back to the individual socket before reaching either eyelid.
    apex = socket_depth(iris_x, iris_y) + 14
    dome = apex - radius**2 / 165
    margin = smooth(np.minimum(y - upper, lower - y), 0, 10)
    z += (dome - z) * front * margin * smooth(radius, 43, 18)
    # Limbal ring and radial iris fibers, darkened by the upper lid.
    c = rgb(
        [144, 117, 98],
        0.81 - 0.42 * t**2 - 0.34 * exp(-(((y - upper) / 11) ** 2)) - 0.23 * exp(-(((y - lower) / 7) ** 2)),
    )
    theta = np.arctan2(dy, dx * sign)
    iris = rgb(
        [89, 49, 26],
        0.77 + 0.17 * noise(x, y, z, 2) + 0.09 * cos(theta * 31) - 0.51 * smooth(radius, 16, 22),
    )
    c = mix(c, iris, smooth(radius, 25, 21))
    c = mix(c, [16, 10, 8], smooth(radius, 12, 9))
    c = mix(c, [251, 239, 215], exp(-(((dx + 6) / 4.6) ** 2) - ((dy + 6) / 4.2) ** 2))
    c = mix(c, [116, 67, 51], smooth(abs(t), 0.68, 1))
    solid("Eyes", xyz(x, y, z), c)
    a, v = grid(40, 82)
    q = v * 2 - 1
    x, upper, lower = rims(q)
    for i, edge in enumerate((upper, lower)):
        span = (1 - q * q) ** 0.62
        h = 0.5 - 0.5 * cos(2 * pi * a)
        width = 53 if i == 0 else 38
        overlap = 2.3 if i == 0 else 1.2
        y = edge + (-1 if i == 0 else 1) * span * (width * h - overlap)
        relief = cornea(q, edge) * (1 - h) ** 2 + span * (
            2 + 3 * exp(-(((h - 0.18) / 0.20) ** 2)) - 2 * exp(-(((h - 0.57) / 0.13) ** 2)) - 4 * h
        )
        if i == 1:
            # Follow the cornea at the waterline, then roll directly into
            # the cheek without repeating the upper lid's fold underneath.
            relief = (cornea(q, edge) + 1.8 * span) * (1 - h) ** 2.5 - 3 * h * span
        z = socket_depth(x, y) + relief - 34 * span * smooth(sin(2 * pi * a), 0.04, -0.39)
        tint = mix([89, 44, 29] if not i else [155, 83, 61], [173, 105, 76], smooth(h, 0, 0.26))
        tint = mix(tint, [159, 101, 73] if not i else [189, 126, 94], smooth(h, 0.33, 0.83))
        tint = rgb(
            tint,
            1 - (0.30 if not i else 0.05) * exp(-(((h - 0.55) / 0.11) ** 2)) + 0.04 * noise(x, y, z, 6),
        )
        tint = rgb(tint, 0.84 if i == 0 else 0.98)
        ambient = 1 - 0.28 * exp(-(((abs(x) - 142) / 117) ** 2) - ((y - 620) / 82) ** 2)
        ambient *= 1 - 0.24 * exp(-(((abs(x) - 137) / 101) ** 4) - ((y - 614) / 41) ** 2)
        tint = mix(tint, rgb([213, 146, 111], ambient), smooth(h, 0.15, 0.79))
        solid("Eyelids", xyz(x, y, z), tint)
        if not i:
            lid_y = upper[:, 0] + span[:, 0] * 2
            tube(
                "Lashes",
                xyz(x[:, 0], lid_y, socket_depth(x[:, 0], lid_y) + cornea(q[:, 0], lid_y) + 3 * span[:, 0]),
                0.12 + 2.1 * span[:, 0],
                [53, 27, 19],
                7,
            )


def ear(sign):
    # Concha bowl, rounded lobe, helix, antihelix and tragus.
    u, v = grid(84, 54)
    a = 2 * pi * u
    b = (v - 0.5) * pi
    z = -150 + 76 * cos(b) * sin(a) - 23 * sin(b)
    y = 674 + 117 * sin(b)
    x = 280 + 59 * cos(b) * cos(a) - 13 * sin(b) - 0.13 * (z + 150)
    radial = np.hypot((z + 150 + 0.196 * (y - 674)) / 76, (y - 674) / 117)
    bowl = exp(-(((z + 135) / 37) ** 2) - ((y - 685) / 45) ** 2)
    rim = exp(-(((radial - 0.83) / 0.13) ** 2))
    x += cos(b) * smooth(cos(a), 0, 0.44) * (19 * rim - 14 * bowl)
    solid("Ears", xyz(sign * x, y, z), rgb([190, 120, 85], 0.86 + 0.14 * rim - 0.38 * bowl))
    # Ridges are swept along the surface of the pinna.
    t = np.linspace(0, 1, 72)
    b = -0.92 * pi + 1.48 * pi * t
    y = 662 + 89 * sin(b)
    z = -159 - 55 * cos(b) - 0.16 * (y - 663)
    x = 325 - 12 * sin(b) - 0.17 * (z + 150)
    tube("Ears", xyz(x * sign, y, z), 0.7 + 13 * sin(pi * t) ** 0.53, [191, 121, 89], 12)
    b = -1.2 + 2.7 * t
    tube(
        "Ears",
        xyz((332 - 12 * sin(b)) * sign, 671 + 60 * sin(b), -143 - 32 * cos(b)),
        0.4 + 9 * sin(pi * t),
        [184, 110, 80],
    )
    tube(
        "Ears",
        xyz((314 + 6 * sin(pi * t)) * sign, 665 + 44 * t, -104 - 8 * sin(pi * t)),
        0.5 + 12 * sin(pi * t),
        [177, 106, 78],
    )


for sign in (-1, 1):
    eye(sign)
    ear(sign)


# Vertex spans for the main strands. Flyaways are shaded individually.
curl_spans = []
curl_sections = []


def hair():
    # Clusters of tapered helical locks, rooted on the scalp. Their plane
    # varies with the skull normal so the waves continue over the crown.
    pts = head.reshape(-1, 3)
    x, y, z = pts.T
    candidates = pts[(y < np.minimum(hairline(x, z) - 24, 594)) & (y > 47) & (abs(z + 93) > 64)]
    roots = []
    for p in rng.permutation(candidates)[:2800]:
        if roots and np.min(np.sum((np.array(roots) - p) ** 2, axis=1)) < 51**2:
            continue
        roots.append(p)
    # Project the locks onto the local scalp, retaining the actual height
    # of the curls without exposing the ends where the scalp curves away.
    scalp = pts[y < 690]
    tree = cKDTree(scalp)
    fibers = np.random.default_rng(613)
    start_vertex = 0
    for root in roots:
        normal = unit((root - [0, 503, -17]) * [1.23, 1, 1])
        east = unit(np.cross(normal, [0.2, 1, 0.1]))
        north = np.cross(east, normal)
        start = rng.uniform(0, 2 * pi)
        length = rng.uniform(3.7, 6.2)
        rx, ry = rng.uniform(30, 65, 2)
        tint = rng.uniform(0.72, 1.30)
        t = np.linspace(0, 1, 25)
        a = start + t * length
        # Curl diameter changes along its length. Vary the pitch of the
        # lock as it leaves the root and unwraps into the trailing strands.
        radius = 1 + 0.10 * sin(3 * a + start) + 0.17 * sin(a * 0.75 + rx) + 0.10 * (t - 0.5)
        a += 0.21 * sin(2 * pi * t + start) * sin(pi * t)
        guide = root + xyz(rx * radius * cos(a), ry * radius * sin(a), np.zeros_like(t)) @ np.array(
            [east, north, normal]
        )
        dist, ids = tree.query(guide, 10)
        weights = 1 / (1 + dist**2)
        center = np.sum(scalp[ids] * weights[:, :, None], axis=1) / weights.sum(1, keepdims=True)
        center = gaussian_filter1d(center, 0.83, axis=0, mode="nearest")
        normal = unit((center - [0, 503, -17]) * [1.23, 1, 1])
        transverse = unit(np.cross(normal, np.gradient(center, axis=0)))
        start_piece = len(parts.get("Curls", []))
        for k in range(5):
            s = sin(pi * t)
            p = (
                center
                + normal
                * ((19 + k * 2.4 + 6 * sin(a + start) + 2.5 * cos(start)) * s - 20 * (1 - s) ** 3)[:, None]
            )
            p += transverse * ((k - 2) * 4.3 + 3.1 * sin(a * 2 + k) + 1.4 * sin(a * 4 + k))[:, None]
            x, y, z = p.T
            arch = 550 - 478 * sqrt(np.maximum(0, 1 - (x / 402) ** 2))
            y += smooth(abs(z + 95), 96, 52) * np.maximum(0, arch + 8 - y)
            hue = rgb(
                [43, 38, 35], tint * (0.42 + 3.85 * sin(1.2 * a + start + 0.075 * k) ** 8) + 0.085 * k
            )
            # Each lock has a full, dark core and thinner strands that
            # share a broad reflection as they wind around it.
            crest = sin(a + start + 0.045 * k) ** 12
            hue = hue * 0.70 + rgb([77, 73, 70], crest * tint)
            tube("Curls", p, 0.18 + [5.8, 3.8, 2.4, 1.6, 1.1][k] * s**0.78, hue[:, None, :], 5)

        end_vertex = start_vertex + sum(len(piece[0]) for piece in parts["Curls"][start_piece:])
        curl_spans.append((slice(start_vertex, end_vertex), len(t), 5))

        # A few fine flyaways catch light around each grouped lock.
        for k in (-1, 1):
            s = sin(pi * t)
            p = center + normal * ((32 + 7 * k + 6 * cos(2 * a)) * s - 16 * (1 - s) ** 2)[:, None]
            p += transverse * ((7 * k + 9 * sin(a * 1.7 + k)) * s)[:, None]
            highlight = sin(a + start + k * 0.23) ** 8
            hue = rgb([99, 96, 91], tint * (0.46 + 1.82 * highlight))
            tube("Curls", p, 0.15 + 0.83 * s, hue[:, None, :], 4)

        # Fine companion hairs run parallel for part of a lock, then fan
        # out over the silhouette. Give each bundle one shared highlight.
        s = sin(pi * t)
        lift = fibers.uniform(28, 42)
        phase = fibers.uniform(0, 2 * pi)
        for offset in (-1, 1):
            arc = lift + 5 * sin(a * 1.6 + phase) + offset * 1.8
            strand = center + normal * (arc * s - 18 * (1 - s) ** 2)[:, None]
            strand += transverse * (s * (10 * sin(a + phase) + offset * (2.8 + 1.75 * cos(a * 2))))[:, None]
            shine = (0.20 + 1.55 * cos(a + phase + offset * 0.10) ** 10) * tint
            color = rgb([134, 132, 129], shine)
            tube("Curls", strand, 0.13 + 0.70 * s**0.75, color[:, None, :], 4)
        start_vertex += sum(len(piece[0]) for piece in parts["Curls"][start_piece:])


hair()


def rounded(x, power=0.58):
    return np.sign(x) * abs(x) ** power


def lens_z(x):
    return 412 - 0.00132 * x * x


def glasses(sign):
    outline = [
        [36, 621],
        [48, 594],
        [92, 574],
        [161, 564],
        [234, 562],
        [278, 579],
        [288, 625],
        [270, 684],
        [226, 716],
        [149, 728],
        [91, 719],
        [55, 689],
        [36, 621],
    ]
    spline = CubicSpline(np.arange(len(outline)), outline, bc_type="periodic")
    u, v = grid(150, 58)
    x, y = np.moveaxis(spline(12 * u), -1, 0)
    # Two convex faces meet at a rolled edge inside the acetate rim.
    r = sin(v * pi)
    x = sign * (161 + (x - 161) * r)
    y = 641 + (y - 641) * r - 4 * sign
    z = lens_z(x) + 6 * (1 - r * r) + 3.5 * cos(v * pi)
    # Amber smoked glass with a warm lower edge. There is no image of an eye
    # on either lens, including along the outer edge visible in profile.
    c = mix([47, 36, 15], [112, 48, 20], smooth(y, 585, 738))
    c = rgb(c, 1 + 0.27 * exp(-(((abs(x) - 224) / 68) ** 2)) - 0.21 * smooth(abs(x), 135, 44))
    stripe = exp(-(((y + abs(x) * 0.31 - 668) / 24) ** 2))
    c = rgb(c, 1 + 0.25 * stripe + 0.14 * noise(x, y, z, 61) + 0.11 * exp(-(((x + 198) / 66) ** 2)))
    # Warm amber at the lower rim with a subdued reflected horizon.
    cloud = noise(x, y, z, 29) + 0.34 * noise(x, y, z, 10)
    c = rgb(c, 1 + 0.22 * cloud + 0.10 * smooth(y, 656, 680) - 0.22 * smooth(y, 660, 603))
    c = mix(c, [126, 74, 37], 0.41 * smooth(y, 665, 725) * smooth(x, -93, -196))
    horizon = exp(-(((y - 593 - 0.18 * abs(x)) / 15) ** 2)) * smooth(abs(x), 65, 143)
    c = rgb(c, 1 + 0.40 * horizon + 0.15 * noise(x, y, z, 18))
    c = mix(c, [131, 70, 19], 0.51 * smooth(abs(x), 205, 287) * smooth(y, 603, 696))
    c = mix(c, [165, 78, 14], 0.37 * smooth(y, 650, 721) * smooth(abs(x), 53, 117))
    c = rgb(c, 1 - 0.32 * exp(-(((y - 618) / 38) ** 2) - ((abs(x) - 161) / 88) ** 2))
    solid("Amber lenses", xyz(x, y, z), c)
    u, v = grid(162, 22)
    v = v[:-1] * 2 * pi
    x, y = np.moveaxis(spline(12 * u[:-1]), -1, 0)
    dx, dy = np.moveaxis(spline(12 * u[:-1], 1), -1, 0)
    r = 5.5 + 4.5 * smooth(y, 666, 566) + 6 * smooth(x, 246, 282)
    out = r * (0.55 + cos(v))
    x = sign * (x + dy / np.hypot(dx, dy) * out)
    y -= dx / np.hypot(dx, dy) * out + sign * 4
    z = lens_z(x) + (12 - 4 * smooth(y, 645, 708)) * sin(v)
    shine = exp(-(((v - 1.04) / 0.32) ** 2)) * smooth(y, 601, 564)
    # Both axes of the rim are periodic. Stitch the last cross-section
    # back to the first so no cap triangles cross the amber glass.
    solid(
        "Frames",
        xyz(x, y, z),
        rgb([93, 82, 75], 0.56 + 0.45 * smooth(y, 638, 549) + 0.19 * sin(v) + 0.62 * shine),
        loop=True,
    )
    u, v = grid(28, 64)
    a = 2 * pi * u
    x = sign * (299 + 24 * sin(pi * v) + 10 * rounded(cos(a)))
    y = 591 + 13 * v - 7 * sin(pi * v) + (24 - 6 * smooth(v, 0, 0.28)) * rounded(sin(a))
    z = lens_z(295) + 15 - 448 * v
    solid(
        "Temples",
        xyz(x, y, z),
        rgb([89, 77, 68], 0.86 + 0.31 * cos(a) + 0.33 * exp(-(((y - 583) / 4) ** 2))),
    )
    # Hinge pin and end plate.
    solid("Hinges", xyz(sign * (306 + 6 * cos(a)), 592 + 14 * sin(a), 285 - 25 * v), [141, 128, 116])


for sign in (-1, 1):
    glasses(sign)
u, v = grid(30, 44)
x = (v - 0.5) * 108
a = u * 2 * pi
y = 594 + (12 + 7 * (x / 54) ** 2) * sin(a) - 9 * (x / 54) ** 2
solid("Bridge", xyz(x, y, lens_z(x) + 12 * cos(a)), rgb([104, 89, 82], 1 + 0.22 * cos(a) - 0.23 * sin(a)))


def band():
    u, v = grid(40, 340)
    a = (v - 0.5) * pi
    t = u * 2 * pi
    grooves = np.maximum.reduce([exp(-(((abs(a) - edge) / 0.008) ** 2)) for edge in [0.93, 1.04, 1.15]])
    rim = 26 * rounded(cos(t)) - 5 * grooves
    x = (392 + rim) * sin(a)
    y = 550 - (498 + rim) * cos(a)
    z = -140 + 56 * rounded(sin(t)) + 66 * cos(a)
    color = rgb([76, 74, 79], 0.9 + 0.24 * cos(t) - 0.81 * grooves)
    solid("Headband", xyz(x, y, z), color)


def earcup(sign):
    u, v = grid(164, 138)
    a = 2 * pi * u

    def section(name, keys):
        d, r, tone = curve(v, keys)
        z = 172 * r * sin(a)
        y = 191 * r * cos(a)
        x = sign * (d - 0.147 * y + 0.18 * z)
        pos = xyz(x, 660 + 21 * (1 - sign) / 2 + y + 0.13 * (d - 380), z - 138)
        glint = exp(-(((d - 414) / 32) ** 2)) * smooth(y, 10, -125)
        c = rgb([1, 0.98, 1.025], tone * (1 + 0.19 * noise(*pos.transpose(2, 0, 1), 3) + 0.87 * glint))
        if name == "Ear cushions":
            folds = sin(72 * a + noise(*pos.transpose(2, 0, 1), 17)) * smooth(r, 0.78, 0.99)
            pos[..., 2] += 1.4 * folds * sin(a)
            pos[..., 1] += 1.4 * folds * cos(a)
            c = rgb(c, 1 + 0.2 * folds)
        if name == "Headphone shells":
            # Chamfer and joint between the dark outer shell and cushion.
            bevel = exp(-(((d - 389) / 3) ** 2))
            lip = exp(-(((d - 393) / 3.4) ** 2))
            c = rgb(c, 1 - 0.60 * bevel + 0.41 * lip)
            # A machined inset around the central grille. Keep a dark
            # gasket next to the bevel, even when lit edge-on.
            gasket = exp(-(((v - 0.755) / 0.014) ** 2))
            edge = exp(-(((v - 0.735) / 0.009) ** 2))
            pos[..., 0] -= sign * 5 * gasket
            c = rgb(c, 1 - 0.90 * gasket + 1.38 * edge)
            c = rgb(c, 1 + 0.37 * exp(-(((d - 452) / 15) ** 2)) * smooth(y, -60, -148))
        solid(name, pos, c)

    section(
        "Ear cushions",
        [
            [0, 265, 0, 23],
            [0.12, 265, 0.76, 27],
            [0.29, 282, 0.96, 44],
            [0.44, 305, 1, 56],
            [0.56, 335, 0.995, 46],
            [0.68, 346, 0.94, 24],
            [1, 346, 0, 26],
        ],
    )
    section(
        "Headphone shells",
        [
            [0, 344, 0, 34],
            [0.14, 344, 0.9, 25],
            [0.18, 350, 0.97, 39],
            [0.21, 355, 0.98, 100],
            [0.25, 361, 0.98, 58],
            [0.31, 383, 0.974, 66],
            [0.38, 388, 0.95, 23],
            [0.43, 392, 0.945, 65],
            [0.54, 417, 0.909, 58],
            [0.63, 446, 0.813, 77],
            [0.73, 464, 0.718, 64],
            [0.76, 461, 0.68, 12],
            [0.79, 469, 0.657, 94],
            [0.85, 474, 0.59, 41],
            [0.91, 484, 0.42, 53],
            [1, 491, 0, 42],
        ],
    )
    # The fork wraps around the upper half of the cup. Its inner
    # lip casts a narrow shadow along the seam with the swivelling shell.
    u, v = grid(32, 100)
    a = 2 * pi * u
    sweep = (v - 0.5) * 2.84
    radius = 0.88 + 0.082 * rounded(cos(a))
    y = -191 * radius * cos(sweep)
    z = 172 * radius * sin(sweep)
    d = 424 + 22 * rounded(sin(a)) - 27 * (radius - 0.88)
    x = sign * (d - 0.147 * y + 0.18 * z)
    shade = 0.38 + 0.62 * smooth(radius, 0.806, 0.843) + 0.52 * exp(-(((a - 2.37) / 0.26) ** 2))
    solid(
        "Yokes",
        xyz(x, 660 + 21 * (1 - sign) / 2 + y + 0.13 * (d - 380), z - 138),
        rgb([64, 63, 67], shade),
    )
    u, v = grid(32, 38)
    a = 2 * pi * u
    solid(
        "Yokes",
        xyz(sign * (391 + 69 * v + 23 * rounded(cos(a))), 453 + 65 * v, -138 + 56 * rounded(sin(a))),
        [64, 62, 66],
    )


band()
earcup(-1)
earcup(1)


def prepare():
    fitted = refine_colours(parts)
    meshes = {}
    for name, chunks in parts.items():
        pos, normals, _, faces = zip(*chunks)
        offsets = np.cumsum([0] + [len(p) for p in pos[:-1]])
        f = np.vstack([indices + n for indices, n in zip(faces, offsets)])
        p = np.vstack(pos) * 0.0002
        n = np.vstack(normals)
        colors = fitted[name]
        c = np.clip(colors / 255, 0, 1)
        linear = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
        meshes[name] = (p.astype("f"), n.astype("f"), np.rint(linear * 65535).astype("f") / 65535, f)
    return meshes


def finish_contours(meshes):
    """Preserve the expression and rounded chin across the fitted views."""
    for name, (vertices, normals, colours, faces) in meshes.items():
        x, height, z = vertices.T / 0.0002
        y = 640 - height
        ax = abs(x)
        if name in ("Head", "Stubble"):
            # Round out the underside instead of bringing the beard to a
            # point. Apply the same movement to the stubble and its roots.
            jaw = smooth(y, 870, 1020) * smooth(y, 1160, 1105) * smooth(z, 44, 245)
            x *= 1 + 0.075 * jaw
            y -= jaw * (4 + 13 * exp(-((x / 109) ** 2)))
            z += jaw * (8 * exp(-(((ax - 115) / 75) ** 2)) - 4 * exp(-((ax / 60) ** 2)))
            # Tuck up the corners and roll the lower lip forward.
            front = smooth(z, 235, 345)
            smile = front * exp(-(((ax - 129) / 60) ** 2) - ((y - 869) / 42) ** 2)
            y -= 12 * smile
            z += 6 * front * exp(-((x / 96) ** 4) - ((y - 892) / 23) ** 2)
            # Shorten the tip and recess the two nostrils on the underside.
            tip = smooth(z, 443, 490) * exp(-(((y - 746) / 43) ** 2))
            opening = exp(-(((ax - 42) / 20) ** 2) - ((z - 441 + 0.47 * (ax - 42)) / 21) ** 2)
            opening *= smooth(y, 746, 763) * smooth(y, 790, 775)
            y += 4 * tip - 6 * opening
            z -= 9 * tip + 3 * opening
            # Smooth the cut at the neck. No high-frequency colour bands
            # from the different neck lengths in the low-angle studies.
            if name == "Head":
                neck = smooth(y - 0.37 * (z + 112), 1000, 1135) * smooth(z, 211, 118)
                rings = colours[1:-1].reshape(-1, head.shape[1], 3)
                softened = gaussian_filter1d(rings, 4, axis=0, mode="nearest")
                rings[:] = mix(rings, softened, (0.88 * neck[1:-1]).reshape(-1, head.shape[1]))
            if name == "Stubble":
                colours[:] = np.minimum(1, colours * 1.65)
        elif name in ("Frames", "Amber lenses", "Hinges", "Temples", "Bridge"):
            wrap = smooth(ax, 195, 302) * smooth(z, 161, 285)
            z -= 8 * wrap
            x *= 1 - 0.013 * wrap
            if name == "Amber lenses":
                colours *= [1.14, 1.10, 1.05]
                np.minimum(colours, 1, out=colours)
        elif name in ("Headphone shells", "Ear cushions", "Yokes", "Headband"):
            z += 9 * smooth(y, 180, 495)
        else:
            continue
        # Match the colour precision seen by the last calibration render.
        colours[:] = np.rint(colours * 65535) / 65535
        vertices[:] = xyz(x, 640 - y, z) * 0.0002
        recompute_normals(vertices, normals, faces)


def fair_surfaces(meshes):
    """Keep manufactured edges smooth after fitting the head and hardware together."""
    for name, (vertices, normals, colours, faces) in meshes.items():
        p = vertices / 0.0002
        x, h, z = p.T
        if name == "Headband":
            band = p[:-2].reshape(-1, 40, 3)
            # Smooth each rail along the arch, retaining the slider detents.
            t = np.linspace(-np.pi / 2, np.pi / 2, len(band))
            grooves = np.maximum.reduce(
                [np.exp(-(((abs(t) - edge) / 0.009) ** 2)) for edge in [0.93, 1.04, 1.15]]
            )
            rail = gaussian_filter1d(band, 8.5, axis=0, mode="nearest")
            fade = smooth(np.abs(t), 1.56, 1.35)
            band[:] += (rail - band) * fade[:, None, None]
            band[:, :, 0] -= (np.sin(t) * grooves * 5)[:, None]
            band[:, :, 1] -= (np.cos(t) * grooves * 5)[:, None]
            # Bring the band above the crown without lifting the sides.
            band[:, :, 1] += (7 * np.cos(t) ** 4)[:, None]
            band[:, :, 0] *= (1.0 - 0.036 * smooth(np.abs(t), 0.74, 1.4))[:, None]
            p[-2:] = band[[0, -1]].mean(axis=1)
        elif name in ("Headphone shells", "Ear cushions"):
            for side in np.split(p, 2):
                rings = side[1:-1].reshape(-1, 164, 3)
                # Keep the actual diameters and tilt, suppress the dents from
                # conflicting poses. Allow more folds on the soft cushions.
                a = np.arange(164) * (2 * np.pi / 164)
                basis = np.array([np.ones_like(a), np.sin(a), np.cos(a)]).T
                ellipse = basis @ (np.linalg.pinv(basis) @ rings)
                rings[:] += (ellipse - rings) * (0.64 if name == "Headphone shells" else 0.38)
            z += 3
            h += 3
        elif name == "Yokes":
            z += 3
            h += 3
        elif name in ("Head", "Stubble"):
            # Roll the point under the beard up into a shallower, rounder arc.
            face = smooth(z, 50, 260)
            chin = smooth(-h, 283, 427) * face
            h += chin * (6 + 7 * smooth(abs(x), 116, 0))
            z += chin * (9 * smooth(abs(x), 54, 96) - 5)
            x *= 1 + 0.021 * chin
            # Soften the tip and restore projection to the closed lips.
            tip = smooth(z, 441, 480) * np.exp(-(((h + 109) / 40) ** 2))
            z -= 3 * tip
            h -= 3 * tip
            z += 6 * face * np.exp(-((x / 102) ** 4) - ((h + 231) / 46) ** 2)
            if name == "Head":
                # Terminate the nape on one tilted oval. The final rings
                # round the cut without a step where it meets the throat.
                neck = p[1:-1].reshape(-1, head.shape[1], 3)[-79:]
                a = np.arange(head.shape[1]) * 2 * np.pi / head.shape[1]
                a -= 0.44 * np.sin(a)
                t = np.linspace(0, 1, len(neck) + 1)[:-1, None]
                rad = np.interp(
                    t, [0, 0.31, 0.51, 0.57, 0.6, 0.64, 1], [0.88, 0.94, 0.99, 1, 0.996, 0.97, 0]
                )
                drop = np.interp(t, [0, 0.21, 0.44, 0.55, 0.6, 0.64, 1], [-113, -65, -24, -8, -3, 0, 7])
                end = np.empty_like(neck)
                end[:, :, 0] = 257 * rad * np.sin(a)
                # Lift the throat slightly into the jaw. The front should
                # meet the cut without a flared point in either profile.
                throat = 17 * (1 - smooth(t, 0.33, 0.64)) * smooth(np.cos(a), 0.25, 0.90)
                end[:, :, 2] = -119 + 216 * rad * np.cos(a) + throat
                end[:, :, 1] = -546 - drop - 0.305 * (end[:, :, 2] + 119)
                # Blend at the perimeter only. Keep the taper of the fitted throat.
                neck[:] += (end - neck) * (0.69 * smooth(t, 0, 0.52)[:, :, None])
                p[-1] = [0, -559, -122]
                # Gently blend the first rings into the existing nape.
                neck[:40] += (gaussian_filter1d(neck, 4, axis=0, mode="nearest")[:40] - neck[:40]) * smooth(
                    t[:40], 0, 0.15
                )[:, :, None]
        elif name in ("Frames", "Amber lenses", "Temples", "Hinges", "Bridge"):
            # Rake the frame towards the temples. Level the lower lens edge.
            outer = smooth(abs(x), 139, 280) * smooth(z, 104, 322)
            h += 3 * outer + 3 * smooth(-h, 6, 68) * smooth(z, 184, 294)
            x *= 1 - 0.016 * outer
        else:
            continue
        vertices[:] = p * 0.0002
        recompute_normals(vertices, normals, faces)


def soften_bust(meshes):
    """Roll the visible ends of the neck and chin into the underside."""
    for name in ("Head", "Stubble"):
        p, n, c, f = meshes[name]
        x, h, z = (p / 0.0002).T
        jaw = smooth(-h, 332, 425) * smooth(z, 139, 298)
        h += 9 * jaw * smooth(abs(x), 107, 0)
        z -= 5 * jaw * smooth(abs(x), 93, 0)
        p[:] = xyz(x, h, z) * 0.0002
        if name == "Head":
            neck = p[1:-1].reshape(-1, head.shape[1], 3)[-68:]
            t = np.linspace(0, 1, len(neck) + 1)[:-1, None]
            # Ease the contour through the perimeter. A shallow, domed
            # underside continues the neck without a hard crease or flat cap.
            fall = smooth(t, 0.10, 0.51)
            soft = gaussian_filter1d(neck, 6, axis=0, mode="nearest")
            neck[:] += (soft - neck) * (fall * smooth(t, 0.96, 0.64))[:, :, None]
            neck[:, :, 1] -= 0.0002 * 28 * smooth(t, 0.39, 0.99)
            # Blend the throat into the oval along one continuous tangent.
            # The front rings would otherwise pinch in above the lower lip
            # of the cut, which also creates a false shadow in low views.
            throat = p[1:-1].reshape(-1, head.shape[1], 3)[-109:]
            x, h, z = np.moveaxis(throat, -1, 0) / 0.0002
            along = -h - 0.30 * (z + 119)
            blend = smooth(np.arange(len(throat))[:, None], 0, 21)
            front = blend * smooth(z, -64, 81) * smooth(along, 317, 446) * smooth(along, 557, 536)
            oval = -119 + 216 * np.sqrt(np.clip(1 - (x / 268) ** 2, 0, 1))
            target = oval + 0.30 * (497 - along)
            throat[:, :, 2] += 0.0002 * (target - z) * front * 0.94
            # Gently flare the sides, with a narrower transition at the nape.
            throat[:, :, 0] *= (
                1
                + 0.041 * smooth(along, 438, 538)
                - 0.028 * blend * smooth(along, 298, 404) * smooth(along, 502, 432)
            )
            p[-1, 1] -= 28 * 0.0002
            tint = c[1:-1].reshape(-1, head.shape[1], 3)[-68:]
            tint[:] += (gaussian_filter1d(tint, 5, axis=0, mode="nearest") - tint) * fall[:, :, None]
            # Keep the same colour precision used by the calibration render.
            tint[:] = np.rint(tint * 65535) / 65535
        recompute_normals(p, n, f)


def ease_nape(meshes):
    """Ease the hollow between the back of the jaw and the flared neck."""
    vertices, normals, _, faces = meshes["Head"]
    x, h, z = vertices.T / 0.0002
    # Support the neck behind both ears. The top and bottom silhouettes
    # otherwise cross when the head is seen obliquely from below.
    rear = smooth(z, -36, -138) * smooth(z, -301, -226)
    hollow = exp(-(((h + 427) / 53) ** 2))
    x *= 1 + 0.148 * rear * hollow
    vertices[:] = xyz(x, h, z) * 0.0002
    rings = vertices[1:-1].reshape(-1, head.shape[1], 3)
    blend = (rear * hollow)[1:-1].reshape(rings.shape[:2])
    fair = gaussian_filter1d(rings, 9, axis=0, mode="nearest")
    rings[:] = mix(rings, fair, 0.82 * blend)
    recompute_normals(vertices, normals, faces)


def restore_edges(meshes):
    """Retain the narrow seams and strand highlights lost in light fitting."""
    band = meshes["Headband"][2][:-2].reshape(-1, 40, 3)
    arc = abs(np.linspace(-pi / 2, pi / 2, len(band)))
    for centre in (0.93, 1.04, 1.15):
        groove = exp(-(((arc - centre) / 0.009) ** 2))
        edge = exp(-(((arc - centre - 0.013) / 0.008) ** 2))
        band *= (1 - 0.86 * groove + 0.56 * edge)[:, None, None]
    for section in np.split(meshes["Headphone shells"][2], 2):
        rings = section[1:-1].reshape(-1, 164, 3)
        v = np.linspace(0, 1, len(rings) + 2)[1:-1]
        for centre, width in [(0.375, 0.023), (0.755, 0.014), (0.187, 0.012)]:
            groove = exp(-(((v - centre) / width) ** 2))
            edge = exp(-(((v - centre - width * 1.45) / (width * 0.65)) ** 2))
            rings *= (1 - 0.88 * groove + 1.14 * edge)[:, None, None]
    for name in ("Headphone shells", "Headband"):
        np.minimum(meshes[name][2], 1, out=meshes[name][2])

    # Average across the core strands of each lock. Restore the sheen
    # along their common curve, preserving dark gaps between locks.
    positions, _, colours, _ = meshes["Curls"]
    for span, samples, sides in curl_spans:
        # Exclude the two cap vertices on each strand.
        strands = colours[span].reshape(-1, samples * sides + 2, 3)[:, :-2]
        tuft = strands.reshape(-1, samples, sides, 3)
        signal = tuft ** (1 / 2.2)
        crest = gaussian_filter1d(signal.mean(axis=(0, 2, 3)), 1.15)
        strength = smooth(positions[span, 1].mean(), 0.035, 0.083)
        highlight = smooth(crest, 0.194, 0.39) * strength
        dark = 1 - smooth(crest, 0.13, 0.25)
        signal *= 1 - 0.16 * dark[None, :, None, None]
        signal += np.array([0.135, 0.128, 0.122]) * highlight[None, :, None, None]
        tuft[:] = np.minimum(1, signal) ** 2.2


def finish_materials(meshes):
    """Restore details finer than the blur used for multiview lighting.

    These accents follow the actual strand paths, machining and frame rims.
    They are fixed vertex colours, including when the head is turned over.
    """
    def peak(t, centre, width):
        return exp(-(((t - centre) / width) ** 2))

    def tint(name):
        return meshes[name][2] ** (1 / 2.2)

    def commit(name, colour):
        meshes[name][2][:] = np.clip(colour, 0, 1) ** 2.2

    # The broad reflection runs across neighbouring strands perpendicular
    # to each lock's tangent. Leave the fine flyaways independently lit.
    curls = tint("Curls")
    glints = np.random.default_rng(17)
    # The five core strands and four flyaways share the same guide curve.
    reflectance = [0.10, 0.18, 0.23, 0.065, 0.11, 0.23, 0.29, 0.40, 0.21]
    sections = iter(curl_sections)
    for span, samples, sides in curl_spans:
        def bundle(values, span=span, samples=samples, sides=sides):
            sections = values[span].reshape(-1, samples * sides + 2, 3)
            return sections[:, :-2].reshape(-1, samples, sides, 3)

        path = bundle(meshes["Curls"][0]).mean(axis=(0, 2))
        tangent = unit(np.gradient(gaussian_filter1d(path, 1, axis=0), axis=0))
        gloss = peak(tangent @ [-0.32, 0.69, 0.64], 0.01, 0.35)
        light = smooth(path[:, 1], -0.014, 0.082) * (0.39 + 0.61 * smooth(path[:, 2], -0.105, -0.029))
        strands = bundle(curls)
        crest = gaussian_filter1d(strands.mean(axis=(0, 2, 3)), 1.3)
        shine = light * (0.197 * gloss + 0.136 * smooth(crest, 0.2, 0.43))
        strands *= (1 - 0.377 * light)[None, :, None, None]
        strands += shine[None, :, None, None] * [1, 0.87, 0.75]
        # Thin warm highlights follow the sweep instead of breaking up
        # across individual triangles on the crown and the far side.
        crest = peak(tangent @ [-0.43, 0.73, 0.537], 0.05, 0.39)
        shade = smooth(path[:, 1], 0.003, 0.081) * (0.54 + 0.46 * smooth(path[:, 2], -0.086, -0.006))
        crest *= sin(np.linspace(0, pi, samples)) ** 0.6
        stroke = shade * glints.uniform(0.3, 1.2) * (0.35 + 1.5 * crest)
        start = span.start
        for strength in reflectance:
            count, width = next(sections)
            end = start + count * width
            strand = curls[start:end].reshape(count, width, 3)
            strand *= (1 - 0.20 * shade)[:, None, None]
            strand += (0.71 * strength * stroke)[:, None, None] * [1, 0.785, 0.622]
            start = end + 2
    commit("Curls", curls)

    beard = tint("Stubble")
    hairs = beard.reshape(-1, 18, 3)
    bright = smooth(hairs.mean(axis=(1, 2)), 0.35, 0.64)
    hairs *= np.where(bright > 0.1, 1.3, 0.81)[:, None, None]
    hairs += 0.15 * bright[:, None, None]
    commit("Stubble", beard)

    frames = tint("Frames")
    rims = frames.reshape(2, 22, 162, 3)
    top = smooth(meshes["Frames"][0][:, 1], -0.0092, 0.0112).reshape(rims.shape[:-1])
    rim = np.arange(22)[None, :, None]
    glint = peak(rim, 3.5, 1.1) * top + peak(rim, 7.7, 1) * (1 - top)
    rims *= 0.80
    rims += ((0.27 + 0.12 * top) * glint)[..., None] * [1, 0.96, 0.93]
    commit("Frames", frames)

    glass = tint("Amber lenses")
    for side in np.split(glass, 2):
        rings = side[1:-1].reshape(-1, 150, 3)
        rings *= (1 - 0.30 * smooth(np.arange(len(rings)), 27, 38))[:, None, None]
    commit("Amber lenses", glass)

    # Thin gasket and chamfer on either side of the driver housing.
    shells = tint("Headphone shells")
    for side in np.split(shells, 2):
        rings = side[1:-1].reshape(-1, 164, 3)
        v = np.linspace(0, 1, len(rings) + 2)[1:-1, None, None]
        top = (0.48 - 0.46 * cos(np.arange(164) * 2 * pi / 164))[None, :, None]
        for seam, edge, strength in [(0.754, 0.731, 0.49), (0.381, 0.416, 0.47), (0.184, 0.207, 0.43)]:
            rings *= 1 - 0.90 * peak(v, seam, 0.018)
            rings += strength * (0.30 + 0.70 * top) * peak(v, edge, 0.012)
        rings += 0.145 * top * peak(v, 0.63, 0.11)
    commit("Headphone shells", shells)

    cushions = tint("Ear cushions")
    for side in np.split(cushions, 2):
        rings = side[1:-1].reshape(-1, 164, 3)
        v = np.linspace(0, 1, len(rings) + 2)[1:-1, None, None]
        rings *= 1 - 0.86 * peak(v, 0.586, 0.023)
        rings += 0.15 * peak(v, 0.542, 0.018)
    commit("Ear cushions", cushions)

    band = tint("Headband")
    arch = band[:-2].reshape(-1, 40, 3)
    arc = abs(np.linspace(-pi / 2, pi / 2, len(arch)))[:, None, None]
    edge = np.arange(40)[None, :, None]
    arch *= 0.88
    arch += 0.02 + 0.05 * peak(arc, 0.62, 0.31)
    arch += 0.17 * peak(edge, 7, 1.2) + 0.11 * peak(edge, 33, 1.25)
    for groove in (0.93, 1.04, 1.15):
        arch *= 1 - 0.95 * peak(arc, groove, 0.012)
        arch += 0.18 * peak(arc, groove + 0.014, 0.008)
    commit("Headband", band)


def export(meshes, path, fill=None, surface=None):
    """Write interoperable glTF solids in meters, with linear vertex colors."""
    model = {
        "asset": {"version": "2.0", "generator": "Portrait sculptor"},
        "scene": 0,
        "scenes": [{"name": "Portrait", "nodes": []}],
        "meshes": [],
        "nodes": [],
        "materials": [],
        "accessors": [],
        "bufferViews": [],
    }
    data = bytearray()

    def accessor(values, dtype, kind, component):
        array = np.ascontiguousarray(values, dtype)
        if not np.isfinite(array).all():
            raise ValueError("Invalid coordinates")
        view = {
            "buffer": 0,
            "byteOffset": len(data),
            "byteLength": array.nbytes,
            "target": 34963 if kind == "SCALAR" else 34962,
        }
        data.extend(array.tobytes())
        data.extend(bytes(-len(data) % 4))
        desc = {
            "bufferView": len(model["bufferViews"]),
            "componentType": component,
            "count": len(array),
            "type": kind,
        }
        if kind == "VEC3":
            desc.update(min=array.min(0).tolist(), max=array.max(0).tolist())
        if kind == "VEC4":
            desc.update(normalized=True)
        model["bufferViews"].append(view)
        model["accessors"].append(desc)
        return len(model["accessors"]) - 1

    cursor = 0
    triangles = 0
    for name, (p, n, linear, f) in meshes.items():
        rgba = np.column_stack((linear, np.ones(len(p))))
        attrs = {
            "POSITION": accessor(p, "<f4", "VEC3", 5126),
            "NORMAL": accessor(n, "<f4", "VEC3", 5126),
            "COLOR_0": accessor(np.rint(rgba * 65535), "<u2", "VEC4", 5123),
        }
        if name == "Curls" and surface is not None:
            attrs["_FLOW"] = accessor(curl_flow(p, curl_sections, curl_spans), "i1", "VEC4", 5120)
        if fill is not None:
            # Pack the low-order light response into two aligned attributes.
            light = fill[cursor : cursor + len(p)]
            attrs["_FILL"] = accessor(light[:, :4], "i1", "VEC4", 5120)
            attrs["_BOUNCE"] = accessor(light[:, 4:], "i1", "VEC4", 5120)
        if surface is not None:
            attrs["_PIGMENT"] = accessor(surface[0][cursor : cursor + len(p)], "u1", "VEC4", 5121)
        cursor += len(p)
        idx = accessor(f.ravel(), "<u4", "SCALAR", 5125)
        glasses = name in ("Amber lenses", "Frames", "Temples", "Hinges", "Bridge")
        audio = name in ("Ear cushions", "Headphone shells", "Headband", "Yokes")
        tag = "glasses" if glasses else "headphones" if audio else "head"
        rough = 0.25 if glasses else 0.48 if audio else 0.84
        material = {
            "name": name,
            "pbrMetallicRoughness": {"metallicFactor": 0.19 if audio else 0, "roughnessFactor": rough},
        }
        if name == "Amber lenses":
            material["alphaMode"] = "BLEND"
            material["pbrMetallicRoughness"]["baseColorFactor"] = [1, 1, 1, 0.93]
        i = len(model["meshes"])
        model["materials"].append(material)
        model["meshes"].append(
            {"name": name, "primitives": [{"attributes": attrs, "indices": idx, "material": i}]}
        )
        model["nodes"].append({"name": name, "mesh": i, "extras": {"part": tag}})
        model["scenes"][0]["nodes"].append(i)
        triangles += len(f)
    if surface is not None:
        # Store the optional point attributes alongside the standard indexed
        # solids. Editors that ignore scene extras still load the entire head.
        block = surface[1]
        model["scenes"][0]["extras"] = {"particleView": len(model["bufferViews"])}
        model["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(block)})
        data.extend(block)
    model["buffers"] = [{"byteLength": len(data)}]
    header = json.dumps(model, separators=(",", ":")).encode()
    header += b" " * (-len(header) % 4)
    with path.with_suffix(".tmp").open("wb") as out:
        out.write(struct.pack("<4sIIII", b"glTF", 2, 28 + len(header) + len(data), len(header), 0x4E4F534A))
        out.write(header)
        out.write(struct.pack("<II", len(data), 0x004E4942))
        out.write(data)
    path.with_suffix(".tmp").replace(path)
    print(f"{len(parts)} mesh parts · {triangles:,} triangles · {path.stat().st_size:,} bytes")


parser = argparse.ArgumentParser()
parser.add_argument(
    "--refit", action="store_true", help="Estimate the shared corrections from 30 live camera views"
)
parser.add_argument(
    "--relight", action="store_true", help="Recalibrate lighting from renders of the final rigid surface"
)
parser.add_argument(
    "--finish-frames", type=Path, help="Fit one final lighting correction from aligned high-DPI captures"
)
args = parser.parse_args()
meshes = prepare()
fill = register(meshes, export, args.refit, finish_contours, fair_surfaces, soften_bust)
ease_nape(meshes)
restore_edges(meshes)
align_front(meshes)
refine_profile(meshes, curl_sections)
round_neck(meshes["Head"][0], head.shape[1])
with Image.open(DATA / "portrait-reference.png") as cutout:
    source_rgba = np.asarray(cutout.convert("RGBA"))
surface = surface_samples(meshes, source_rgba, curl_sections)
fill = relight_surface(meshes, fill, surface, export, args.refit or args.relight)
finish_materials(meshes)
finish_strands(meshes, fill, curl_sections)
# Correct residual light after grooming and adding directional highlights.
recalibrate = args.refit or args.relight
fill = relight_surface(meshes, fill, surface, export, recalibrate, stage="detail")
quantize(meshes)
refine_muzzle(meshes)
trim(meshes, 1.26)
if recalibrate:
    surface = surface_samples(meshes, source_rgba, curl_sections, fit=False)
fill = relight_surface(meshes, fill, surface, export, recalibrate, stage="trim")
finish_geometry(meshes, fill, curl_spans)
# Retrace every point on the finished mesh without flattening the new profiles.
surface = surface_samples(meshes, source_rgba, curl_sections, fit=False)
fill = relight_surface(meshes, fill, surface, export, recalibrate, stage="finish", captures=args.finish_frames)
# The two corneas share one light source. Preserve the authored iris and
# reflection rather than fitting asymmetric highlights from the spectacles.
eye_rgb = np.vstack([chunk[2] for chunk in parts["Eyes"]]) / 255.0
meshes["Eyes"][2][:] = np.clip(eye_rgb, 0, 1) ** 2.2
export(meshes, DATA / "portrait.glb", fill, surface)
