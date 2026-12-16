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


def bell(x, mu, r):
    return np.exp(-(((x - mu) / r) ** 2))


def power(x, p=0.525):
    return np.sign(x) * np.abs(x) ** p


def varnish(m, fill, key):
    before = 0
    for name, (pos, n, c, f) in m.items():
        if key == name:
            return fill[before : before + len(pos)]
        before += len(pos)


def band(m, fill, strength=1.0):
    p, _n, c, _f = m["Headband"]
    q = p[:-2].reshape(-1, 40, 3) / 0.0002
    path = q.mean(1)
    # Remove camera-dependent distortions from the fitted headband.
    a = np.linspace(-pi / 2, pi / 2, len(q))
    u = np.arange(40) * pi / 20
    arc = abs(a)
    # A smoothly flattened arch joins the sloped yokes.
    x = 5 + 421 * sin(a) - 11 * sin(2 * a) + 5 * cos(a * 2)
    y = 92 + 512 * cos(a) - 7 * sin(2 * a)
    z = -97 + 63 * cos(a) ** 2 - 5 * sin(2 * a)
    # Follow the average fit around the inset crown.
    regular = np.stack([x, y, z], 1)
    model = smooth_curve(path - regular, 19.0, axis=0, mode="nearest")
    centre = regular + model * [0.86, 0.71, 0.19]
    centre[:, 1] += 6
    # Match the perspective of the attachment points on the temples, and
    # taper the wider forks into a single continuous padded arch.
    centre[:, 0] += 8.0 * sin(a) * smooth(arc, 0.75, 1.34) - 3.5 * bell(a, 1.27, 0.32)
    centre[:, 0] += 4.2 * bell(a, -0.73, 0.26)
    centre[:, 2] -= 2
    # Finish the slider inside the cuff. Keep the end of the padded
    # arch clear of the fork instead of crossing through both surfaces.
    seat = smooth(arc, 1.37, pi / 2)
    centre[:, 1] += seat * (118 + 10 * np.sign(a) - np.where(a < 0, centre[0, 1], centre[-1, 1]))
    centre[:, 0] += 1.2 * np.sign(a) * bell(arc, .77, .27)
    centre[:, 0] += seat * (np.where(a < 0, -418., 448.) - centre[:, 0])
    centre[:, 2] += seat * (-90 - centre[:, 2])
    tangent = unit(np.gradient(centre, axis=0))
    out = unit(np.cross([0, 0, 1], tangent))
    fwd = unit(np.cross(tangent, out))
    # Flat padded inner face, polished outer edge, and adjustment grooves.
    grooves = sum(bell(arc, w, 0.0095) for w in [0.93, 1.04, 1.15])
    lip = sum(bell(arc, w - 0.014, 0.0085) for w in [0.93, 1.04, 1.15])
    slider = smooth(arc, 1.19, 1.235)
    cushion = 1.0 - smooth(arc, 0.64, 0.86)
    radial = 27.5 + 3.2 * cushion - 3.0 * slider - 2.1 * grooves + 1.1 * lip
    forward = 60.0 + 4.3 * cushion - 3.6 * slider - 0.63 * grooves
    radial += (
        (12.4 + 3.9 * sin(a)) * smooth(arc, 0.83, 1.405)
        + 4.9 * bell(a, -0.78, 0.22)
        + 2 * bell(a, 0.95, 0.29)
    )
    radial = radial * (1 - seat) + np.where(a < 0, 38., 29.) * seat
    forward = forward * (1 - seat) + 47 * seat
    radius = radial[:, None] * power(cos(u)) - 0.84 * bell(abs(sin(u))[None, :], 0.884, 0.065)
    section = (
        centre[:, None]
        + out[:, None] * radius[:, :, None]
        + fwd[:, None] * (forward[:, None] * power(sin(u)))[..., None]
    )
    # Anchor both ends at the clips.
    section += out[:, None] * (0.7 * bell(arc, 0.72, 0.19))[:, None, None]
    q += (section - q) * strength
    p[:-2] = q.reshape(-1, 3) * 0.0002
    p[-2:] = q[[0, -1]].mean(1) * 0.0002
    band = c[:-2].reshape(-1, 40, 3)
    colors = band ** (1 / 2.2)
    tone = 0.218 + 0.062 * power(cos(u)) + 0.036 * cushion[:, None] - 0.036 * slider[:, None]
    tone += 0.062 * bell(abs(sin(u)), 0.828, 0.052) - 0.13 * bell(abs(sin(u)), 0.927, 0.034)
    tone += 0.13 * lip[:, None] - 0.184 * grooves[:, None]
    tone -= 0.12 * bell(arc, 1.22, 0.012)[:, None] + 0.07 * bell(arc, 0.79, 0.009)[:, None]
    tone += 0.05 * bell(arc, 1.201, 0.011)[:, None] + 0.089 * bell(arc, 0.764, 0.013)[:, None]
    tint = tone[..., None] * [1.0, 0.986, 1.02]
    band[:] = np.clip(0.13 * smooth_curve(colors, 6, axis=0) + 0.87 * tint, 0.024, 0.95) ** 2.2
    c[-2:] = band[[0, -1]].mean(1)
    var = varnish(m, fill, "Headband")
    var[:-2] = (
        np.rint(0.2 * smooth_curve(var[:-2].reshape(-1, 40, 8).astype("f"), 10, axis=0))
        .astype("i1")
        .reshape(-1, 8)
    )
    var[-2:] = 0


def cups(m, fill, strength=0.82):
    # Recover the circular lathed construction while retaining the fit and tilt.
    phi = 2 * pi * np.arange(164) / 164
    t = np.linspace(0, 1, 139)[1:-1]
    for key in ("Ear cushions", "Headphone shells"):
        p, _n, c, _f = m[key]
        for side, color, sh, sign in zip(
            np.split(p, 2), np.split(c, 2), np.split(varnish(m, fill, key), 2), (-1, 1)
        ):
            ring = side[1:-1].reshape(-1, 164, 3)
            profile = ring / 0.0002
            axis = profile.mean(1)
            # Orthogonal harmonics for each ring of the driver.
            cs = np.stack([cos(phi), sin(phi)], 1)
            basis = 2.0 * np.einsum("rsj,sk->rkj", profile, cs) / 164
            basis = smooth_curve(basis, 0.86, axis=0)
            if key == "Headphone shells":
                # Small convex centre instead of the inward dent from the fitted rear view.
                raise_x = 2 + 14.0 * smooth(t, 0.72, 1.0)
                top = (1.0 + 0.075 * bell(t, 0.56, 0.38) + 0.012 * bell(t, 0.34, 0.2))[:, None, None]
                axis[:, 0] += sign * raise_x
                axis[:, 1] += bell(t, 0.5, 0.6) * 1.4
                basis *= top
                axis[:, 2] -= 5.0 * smooth(t, 0.42, 1)
            else:
                basis *= 1.026
            shape = axis[:, None] + np.einsum("rkj,sk->rsj", basis, cs)
            profile += (shape - profile) * strength
            ring[:] = profile * 0.0002
            # Keep the poles on the revolution axis.
            if key == "Headphone shells":
                side[-1, 0] += sign * 0.0002 * 16 * strength
                side[-1, 2] -= 0.0002 * 5 * strength
            raw = color[1:-1].reshape(-1, 164, 3) ** (1 / 2.2)
            tone = raw.mean(1)
            line = smooth_curve(raw, 4, axis=1, mode="wrap")
            bend = np.maximum(0, -cos(phi))
            if key == "Headphone shells":
                lobe = 0.61 + 0.39 * bend[None, :]
                trim = (
                    0.18 * bell(t, 0.406, 0.0095) + 0.09 * bell(t, 0.725, 0.010) + 0.10 * bell(t, 0.21, 0.009)
                )
                light = (0.052 * bell(t, 0.57, 0.17))[:, None] * bend[None, :]
                line = 0.54 * line + 0.46 * tone[:, None]
                line += ((trim[:, None] * lobe + light)[..., None]) * [1.0, 0.965, 0.942]
                line *= 1.0 - (0.37 * bell(t, 0.378, 0.012) + 0.51 * bell(t, 0.749, 0.010))[:, None, None]
                mix = 0.16
            else:
                line = 0.67 * line + 0.33 * tone[:, None]
                line += 0.037 * bell(t, 0.454, 0.145)[:, None, None] * bend[None, :, None]
                mix = 0.29
            color[1:-1] = (np.clip(mix * raw + (1 - mix) * line, 0, 1) ** 2.2).reshape(-1, 3)
            sh[1:-1] = (
                np.rint(
                    0.60 * smooth_curve(sh[1:-1].reshape(-1, 164, 8).astype("f"), 5.6, axis=1, mode="wrap")
                )
                .astype("i1")
                .reshape(-1, 8)
            )


def yokes(m, fill):
    p, _n, c, _f = m["Yokes"]
    for sign, v, color in zip((-1, 1), np.split(p, 2), np.split(c, 2)):
        # Shape the moving fork and a close-fitting cuff at its junction with the band.
        arm, clip = v[:3232].reshape(101, 32, 3), v[3234:-2].reshape(39, 32, 3)
        u = np.linspace(-1.0, 1.0, 101)
        a = u * 1.42
        t = np.arange(32) * pi / 16
        y0 = -20 + 9 * sign
        y = y0 + 160 * cos(a) + 14 * sin(a) * -1
        z = -96 + 157 * sin(a) + 12 * cos(a)
        x = sign * (407 + 15.0 * bell(u, 0.15, 0.64) + 0.233 * (y - y0) + 0.154 * (z + 96))
        shift = sign * (21.5 * power(sin(t)) - 2 * power(cos(t)))
        r = 16.5 * power(cos(t))
        pos = np.stack(
            [x[:, None] + shift, y[:, None] + r * cos(a)[:, None], z[:, None] + r * sin(a)[:, None]], 2
        )
        # Seat the ends in the cup rather than leaving an open arc.
        pos[:, :, 0] -= sign * 16 * smooth(abs(u), 0.55, 1.0)[:, None]
        arm[:] = pos * 0.0002
        v[3232:3234] = arm[[0, -1]].mean(1)
        h = np.linspace(0, 1, 39)
        t = np.arange(32) * pi / 16
        # Cuff hugs the headband and tapers out to meet the outer yoke.
        c0 = 434 + 31 * smooth(h, 0.0, 1.0)
        x = sign * (c0[:, None] + power(cos(t)) * (24 + 10 * (1.0 - h[:, None])))
        y = 191 + 4 * sign - 81 * h[:, None] + 0.0 * x
        z = -96 + 16 * h[:, None] + power(sin(t)) * (63.0 - 10 * h[:, None])
        pos = np.stack([x, y, z], axis=2)
        clip[:] = pos * 0.0002
        v[-2:] = clip[[0, -1]].mean(1)
        tone = (
            0.223
            + 0.031 * power(cos(t))
            - 0.086 * bell(h, 0.077, 0.033)[:, None]
            + 0.064 * bell(h, 0.148, 0.036)[:, None]
        )
        color[3234:-2] = np.clip((tone[:, :, None] * [1.0, 0.982, 1.01]) ** 2.2, 0, 1).reshape(-1, 3)
    varnish(m, fill, "Yokes")[:] = 0
    for key in ["Headphone shells", "Yokes"]:
        v = m[key][0]
        x, y, z = v.T / 0.0002
        width = smooth(abs(x), 416.0, 453.0)
        v[:, 0] += 0.0002 * np.sign(x) * width * (5.5 * bell(y, 90.0, 42.0) + 2.4 * bell(y, -221.0, 44.0))
        v[:, 1] -= 0.0002 * 2.2 * bell(y, -216.0, 31.0)


def correct(m, names):
    for k in names:
        v, n, _c, f = m[k]
        recompute_normals(v, n, f)
        unfold_surface(v, n, f)


def locks(m, fill, curl_spans, amount=1.0, arrange=0.65):
    p, _n, c, _f = m["Curls"]
    rng = np.random.default_rng(1874)
    start = 0
    sh = varnish(m, fill, "Curls")
    phases = rng.uniform(0, pi * 2, len(curl_spans))
    t = np.linspace(0.0, 1.0, 25)
    weight = np.maximum(0.0, sin(pi * t)) ** 0.82
    # Read the backbone of each bundle from its fitted paths.
    band = m["Headband"][0][:-2].reshape(-1, 40, 3).mean(1) / 0.0002
    tree = cKDTree(band)
    for (span, count, sides), phase in zip(curl_spans, phases):
        tube = p[span].reshape(5, -1, 3)[:, :-2].reshape(5, count, sides, 3) / 0.0002
        center = tube.mean((0, 2))
        guide = smooth_curve(center, 1.05, axis=0, mode="nearest")
        tangent = unit(np.gradient(guide, axis=0))
        outward = unit((guide - [1, 145, -25]) * [1.2, 0.93, 1.1])
        side = unit(np.cross(tangent, outward))
        radial = unit(np.cross(side, tangent))
        lift = smooth(guide[:, 1], 40.0, 275.0)
        back = smooth(guide[:, 2], 92.0, -239.0)
        clearance = smooth(tree.query(guide)[0], 64.0, 108.0)
        inside = smooth(abs(radial[:, 2]), 0.08, 0.53)
        coverage = weight * (0.30 + 0.70 * inside) * (0.67 + 0.33 * clearance)
        # Vary the height and pitch at which the ringlets break through the crown.
        arch = (0.65 + 0.35 * sin(phase)) * (0.83 + 0.17 * cos(7 * t + phase))
        bulk = coverage * (0.52 + 0.48 * lift) * arch
        # Group nearby locks into broad crests. Keep flyaway tips and
        # the roots under the headband on their existing paths.
        # Draw adjacent guides towards the same curved parting. Offset
        # whole sections together to retain the cross-section of each fibre.
        parting = guide[:, 0] / 31 + 1.4 * sin(guide[:, 2] / 54) + .5 * sin(guide[:, 1] / 39)
        crest = 0.5 + 0.5 * cos(parting)
        grouping = lift * clearance * weight
        # Broaden each curl around its own centre in the scalp tangent
        # plane. Keep its roots and the portion under the band stationary.
        span_offset = guide - guide.mean(axis=0)
        spread = span_offset - outward * (span_offset * outward).sum(axis=1)[:, None]
        # Let a few broader locks break the surface while neighbouring
        # curls sit below them. Keep all strands on the same guide.
        prominence = smooth(cos(phase), -.57, .54)
        spread *= ((.19 + .17 * prominence) * grouping)[:, None]
        gather = -6.5 * grouping * sin(parting)
        rise = amount * bulk * (5 + 10 * back) + grouping * (8 * crest - 4)
        rise -= 17 * (1 - prominence) * grouping
        wave = sin(7 * t + phase) * 2.1 + sin(4 * t + 0.7 * phase) * 2.7
        bright = sin(1.25 * pi * t + phase) ** 4
        bright = bright * (1 - .16 * grouping) + .16 * grouping * crest**2
        warm = rng.uniform(0.8, 1.19)
        for k, (sides, radius) in enumerate(
            zip([5] * 5 + [4] * 4, [17, 11, 7, 4, 2.15, 2.7, 1.56, 1.75, 1.28])
        ):
            end = start + sides * count
            section = p[start:end].reshape(count, sides, 3)
            rings = section / 0.0002
            path = rings.mean(1)
            offset = rings - path[:, None]
            v = path - guide
            strength = [0.67, 0.86, 1.0, 1.0, 1.0, 0.8, 0.49, 0.68, 0.75][k]
            across = [-2.0, 6.0, -10.0, -7.3, 12.8, 14.8, -14.4, 4.0, 10.0][k]
            high = [-1, -1, 4.0, 8.0, 4.0, 7.0, 14.0, 15.0, 15.0][k]
            shift = across + wave + 1.3 * sin(t * 13 + phase + 0.81 * k)
            height = high + 1.8 * cos(7 * t + phase + k * 0.64)
            bias = (side * shift[:, None] + radial * height[:, None]) * weight[:, None]
            motion = (bias - v) * (arrange * strength * coverage[:, None])
            motion += radial * rise[:, None]
            motion[:, 0] += gather
            motion += spread
            width = np.linalg.norm(offset, axis=2).mean(1)
            # Thicker grouped locks emerge out of a dark mass. Retain fine tips.
            thicken = 1.0 + amount * weight * (0.62 + 0.38 * inside) * (0.86 + 0.14 * lift) * (
                np.clip(radius * weight / np.maximum(width, 0.01), 1.0, 2.84) - 1.0
            )
            # Ease the lower edge of the locks into the side fade.
            fade = (1.0 - lift) * smooth(abs(guide[:, 0]), 176., 318.) * weight
            origin = path + motion - outward * (15.0 * fade[:, None])
            if k < 3:
                thicken *= 1 + grouping * (.06 * crest - .055)
            adjusted = offset * thicken[:, None, None]
            if k < 3:
                breadth = np.einsum("ijk,ik->ij", offset, side)
                adjusted += side[:, None] * breadth[:, :, None] * (0.25 * amount * weight)[:, None, None]
                depth = np.einsum("ijk,ik->ij", offset, radial)
                adjusted += radial[:, None] * depth[:, :, None] * (0.21 * weight)[:, None, None]
            section[:] = (origin[:, None] + adjusted) * 0.0002
            # Give fibres sharing a lock common broad specular crests.
            curve = c[start:end].reshape(count, sides, 3)
            old = curve ** (1 / 2.2)
            # Warm tip and cool grazing reflection on a softly lit base.
            peak = smooth_curve(old.mean((1, 2)), 1.5)
            sheen = warm * (0.054 + 0.115 * bright + 0.13 * peak) * (0.81 + 0.19 * lift)
            glow = (0.125 + 0.64 * peak + 0.31 * bright) * weight
            value = [0.96, 1.04, 1.12, 1.12, 1.0, 1.05, 0.86, 0.88, 0.96][k]
            body = (sheen + 0.114 * glow) * value
            body *= 1 + grouping * (.29 * crest - .14 + .19 * (prominence - .6))
            shared = body[:, None] * np.array([1.0, 0.918, 0.853])
            silk = 0.63 if k < 5 else 0.42
            tone = old * (1 - silk) + shared[:, None] * silk
            curve[:] = np.minimum(1, tone) ** 2.2
            sh[start:end] = (
                np.rint(smooth_curve(sh[start:end].reshape(count, sides, 8).astype("f"), 0.9, axis=0) * 0.49)
                .astype("i1")
                .reshape(-1, 8)
            )
            start = end + 2


def neck(m, strength=1.0):
    p, _n, _c, _f = m["Head"]
    ring = p[1:-1].reshape(-1, 620, 3)[-121:]
    v = ring / 0.0002
    # Smooth the side into the base on both sides and lift the flat cap.
    # Use the same local axis as the neck, tipped forwards 19 degrees.
    x, y, z = v.transpose(2, 0, 1)
    a = np.arange(620)[None, :] * 2 * pi / 620
    a = a - 0.44 * sin(a)
    index = np.arange(-len(ring), 0)[:, None]
    side = sin(a)
    back = smooth(-cos(a), 0.06, 0.68)
    weight = smooth(index, -120, -71) * smooth(index, 0, -24)
    oval = 0.75 * bell(index, -54, 29.0) + 0.25 * bell(index, -83, 15.0)
    # Smooth the neck in place before rounding under the chin.
    frame = smooth_curve(v, 7.0, axis=1, mode="wrap")
    fair = smooth_curve(frame, 7.0, axis=0, mode="nearest")
    left = np.maximum(0, (fair[:, :, 0] - x) * side)
    x += (
        strength * weight * side * (left + 0.85 + 6.8 * bell(index, -67, 15.0) + 4.0 * bell(index, -39, 12.0))
    )
    # Sculpt the back and sides with a longer roll below the jaw.
    x += strength * weight * side * (5.0 * back) * oval
    y += strength * smooth(index, -102, -76) * (fair[:, :, 1] - y) * smooth(index, 0, -24) * 0.71
    z += strength * smooth(index, -102, -76) * (fair[:, :, 2] - z) * smooth(index, 0, -27) * 0.68
    t = smooth(index, -89, -38)
    # Bring the base down slightly behind the original silhouette. Soft
    # oval underside follows a continuous tangent out of the sides.
    y -= strength * t * (4.9 + 15.0 * smooth(index, -38, -8) + 3.0 * side**2)
    x += strength * t * side * (3.8 * bell(index, -27, 18.0))
    z -= strength * t * (3.0 * smooth(index, -28, -10))
    # Lift only the nape, fading to zero before the central pole and front edge.
    y += 29.0 * back * smooth(index, -108, -43) * smooth(index, -3, -29)
    # Carry the curvature of the neck wall into the underside.
    bevel = bell(index, -23, 11.0) * smooth(index, -1, -12)
    v += 0.64 * bevel[:, :, None] * (smooth_curve(v, 4, axis=0, mode="nearest") - v)
    # Carry the wall farther below the jaw, including the closing pole.
    extension = strength * smooth(index, -116, -26)
    y -= 13.0 * extension
    x += (x - 6.) * (.043 - .034 * back) * extension
    # Recess the middle of the underside into the curved outer wall.
    cup = smooth(index, -37, -1)
    y += 12.0 * strength * cup
    z += 5.0 * smooth(z, -95., 56.) * bell(index, -84, 23.) * strength
    ring[:] = v * 0.0002
    p[-1, 1] -= strength * 0.0002 * 22.4
    p[-1, 2] -= strength * 0.0002 * 3.0


def sweep(m, fill, strength=0.84):
    # Match the swept-back corner of the frame, both lens edges and the hinges.
    for key in ["Amber lenses", "Frames", "Bridge", "Hinges", "Temples"]:
        p, _, _, _ = m[key]
        x, y, z = p.T / 0.0002
        radius = abs(x - 4.0)
        wing = 45.0 * smooth(radius, 197.0, 320.0)
        if key in ["Hinges", "Temples"]:
            wing *= smooth(z, -108.0, 356.0)
        if key == "Bridge":
            angles = 2.0 * pi * np.arange(30)[None, :] / 30.0
            saddle = 1.0 - smooth(abs(x[:-2].reshape(45, 30) - 5.0), 26.0, 48.0)
            # Round the acetate seat over the nose.
            wing[:-2] += (13.0 * np.maximum(0, -cos(angles)) ** 1.6 * saddle).ravel()
        if key == "Frames":
            # Keep the return close to the front lip at oblique angles.
            rim = p.reshape(2, 22, 162, 3)
            z0 = rim[:, :, :, 2].mean(1, keepdims=True) / 0.0002
            back = smooth(z0 - rim[:, :, :, 2] / 0.0002, -5.0, 14.0)
            edge = smooth(radius, 154.0, 303.0) * smooth(y, -46.0, 48.0)
            wing += back.ravel() * (1.5 + 6.0 * edge)
        change = -strength * wing
        p[:, :2] *= 1.0 - change[:, None] / (13500 - z[:, None])
        p[:, 2] += change * 0.0002
    p, _n, c, _f = m["Temples"]
    sh = varnish(m, fill, "Temples")
    for sign, part, colors, light in zip((-1, 1), np.split(p, 2), np.split(c, 2), np.split(sh, 2)):
        arm = part[:-2].reshape(-1, 28, 3)
        t = np.linspace(0, 1, len(arm))
        q = arm / 0.0002
        path = q.mean(1)
        z = path[:, 2]
        x = sign * (315.0 - 1.5 * sin(pi * t) + 7.0 * smooth(t, 0.56, 0.75))
        x += 2.0 * smooth(z, -80.0, 250.0)
        y = (51.0 + 2 * sign) + 3.0 * sin(pi * t) - 4.0 * t + sign * 6.0 * smooth(t, 0.46, 0.78) * (-1.0)
        blend = smooth(t, 0.0, 0.17) * smooth(t, 1.0, 0.71)
        center = path.copy()
        center[:, 0] += blend * (x - path[:, 0]) * 0.73
        center[:, 1] += blend * (y - path[:, 1]) * 0.86
        # Turn the tips inward and down into the cushion.
        tip = smooth(t, 0.68, 0.96)
        center[:, 0] -= sign * 10.0 * tip
        center[:, 1] -= 8.0 * tip
        center = smooth_curve(center, 1.65, axis=0, mode="nearest")
        # Form the slender straight run into the ear cushion.
        a = np.arange(28) * 2 * pi / 28.0
        section = q - path[:, None]
        section *= np.array([.96, .88, 1.0]) * (1 - .24 * tip[:, None, None])
        smoothsection = smooth_curve(section, 2.7, axis=0)
        arm[:] = (center[:, None] + smoothsection) * 0.0002
        part[-2:] = arm[[0, -1]].mean(1)
        tone = colors[:-2].reshape(-1, 28, 3) ** (1 / 2.2)
        old = smooth_curve(tone, 4.0, axis=0)
        accent = 0.135 * bell(a, 5.2, 0.34) + 0.07 * bell(a, 4.13, 0.32)
        seam = 0.3 * bell(t, 0.127, 0.012) + 0.48 * bell(t, 0.17, 0.014)
        trim = 0.062 * bell(t, 0.148, 0.015)
        base = (0.218 + 0.045 * cos(a) - 0.075 * sin(a) + accent)[None, :] * (1.0 - seam[:, None]) + trim[
            :, None
        ]
        tone = np.clip(0.24 * old + 0.76 * base[..., None] * [1.0, 0.925, 0.874], 0, 1) ** 2.2
        colors[:-2] = tone.reshape(-1, 3)
        light[:] = np.rint(0.39 * light)


def quantize(meshes):
    """Use the same colour precision as the glTF lighting calibration."""
    for _, _, c, _ in meshes.values():
        c[:] = np.rint(np.clip(c, 0, 1) * 65535) / 65535


def finish_geometry(meshes, fill, curl_spans):
    visibility = sunlight(meshes)
    round_profile(meshes, 0.85)
    contact_shadows(meshes, fill, visibility, 0.73)
    band(meshes, fill)
    cups(meshes, fill)
    yokes(meshes, fill)
    correct(meshes, ["Headband", "Yokes", "Headphone shells", "Ear cushions"])
    locks(meshes, fill, curl_spans, 1.46, 1.04)
    # Compress the locks beneath the padded arch along its local radius.
    # Ease out at the front and back so the tips still lift off the scalp.
    arch = meshes["Headband"][0][:-2].reshape(-1, 40, 3) / 0.0002
    path = arch.mean(1)
    locks_xyz = meshes["Curls"][0]
    pts = locks_xyz / 0.0002
    # Lift the rear curls outward without moving the roots by the ears.
    pts[:, 0] *= 1 + .029 * smooth(-pts[:, 2], 85., 260.) * smooth(pts[:, 1], 95., 235.)
    distance, idx = cKDTree(path[:, :2]).query(pts[:, :2])
    outward = unit((path - [0, 92, 0]) * [1.0, .84, 0.0])
    depth = np.sum((pts - path[idx]) * outward[idx], axis=1)
    band_mask = smooth(abs(pts[:, 2] - path[idx, 2]), 103., 62.) * smooth(distance, 98., 48.)
    band_mask *= smooth(abs(pts[:, 0]), 175., 278.)
    inset = np.logaddexp(0., (depth + 36.) / 5.) * 5. * band_mask
    locks_xyz[:] = (pts - outward[idx] * inset[:, None]) * 0.0002
    correct(meshes, ["Curls"])
    neck(meshes)
    # Fill the hollow between the jaw angle and throat. Move the beard
    # with the skin so the roots stay attached in profile.
    for part in ("Head", "Stubble"):
        vertices = meshes[part][0]
        x, y, z = vertices.T / .0002
        support = bell(y, -385., 90.) * bell(z, 65., 166.) * smooth(abs(x), 74., 183.)
        vertices[:, 0] *= 1 + .063 * support
    correct(meshes, ["Head", "Stubble"])
    sweep(meshes, fill)
    correct(meshes, ["Amber lenses", "Frames", "Bridge", "Hinges", "Temples"])
    quantize(meshes)
