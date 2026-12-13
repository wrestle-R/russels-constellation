"""Register the approved portraits to the sculpt, once, at GLB build time.

Measurements are in the original 512-square studies. The renderer uses the fitted cameras
and the geometry. Each surface point gets one fixed diffuse colour.
"""

import numpy as np


def smooth(x, a, b):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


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
