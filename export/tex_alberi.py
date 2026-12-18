"""Atlante degli alberi (con trasparenza): 4 sagome da 256 x 512 pixel.

  0 olivo: chioma larga e irregolare grigio-verde, tronco corto e contorto
  1 latifoglia (quercia, carrubo, eucalipto): chioma tonda verde
  2 pino domestico: chioma a ombrello su tronco alto
  3 cipresso: sagoma stretta a fiamma, verde scuro
Ogni chioma è fatta di tanti ciuffi tondi ombreggiati (luce dall'alto a sinistra) con bordi frastagliati.
Se ci sono le foto CC0 di ambientCG (export/foto_tex.py) la chioma è ricoperta di foglie vere (LeafSet009) e il
tronco ha la corteccia fotografata (Bark012); altrimenti resta il disegno semplice.
"""
from __future__ import annotations

import numpy as np

from functools import lru_cache

from . import foto_tex
from .texture import periodic_noise

W, H = 256, 512
KINDS = ("olivo", "latifoglia", "pino", "cipresso")
# larghezza / altezza della sagoma nella cella (per costruire i piani alla giusta proporzione)
ASPECT = {"olivo": 1.0, "latifoglia": 0.85, "pino": 0.95, "cipresso": 0.32}


@lru_cache(maxsize=1)
def _leaves() -> tuple:
    """Le foglie della foto LeafSet009 ritagliate una per una: (dettaglio di luminanza, opacità) a 64 px,
    in 4 rotazioni e specchiate."""
    col = foto_tex.color("LeafSet009", 1024, ao=False)
    op = foto_tex.opacity("LeafSet009", 1024)
    if col is None or op is None:
        return ()
    from scipy import ndimage
    from PIL import Image
    lab, _ = ndimage.label(op > 0.5)
    lum = col @ np.array([0.30, 0.59, 0.11], np.float32)
    out = []
    for sl in ndimage.find_objects(lab):
        h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if h < 100 or w < 100:
            continue
        o = op[sl]
        l = lum[sl]
        l = l / max(float(l[o > 0.5].mean()), 1e-4)
        side = max(h, w)
        po, pl = np.zeros((side, side), np.float32), np.ones((side, side), np.float32)
        y0, x0 = (side - h) // 2, (side - w) // 2
        po[y0:y0 + h, x0:x0 + w], pl[y0:y0 + h, x0:x0 + w] = o, l
        po = np.asarray(Image.fromarray(po).resize((64, 64), Image.BILINEAR))
        pl = np.asarray(Image.fromarray(pl).resize((64, 64), Image.BILINEAR))
        for k in range(4):
            for f in (False, True):
                a, b = np.rot90(po, k), np.rot90(pl, k)
                if f:
                    a, b = a[:, ::-1], b[:, ::-1]
                out.append((np.ascontiguousarray(b), np.ascontiguousarray(a)))
    return tuple(out)


def _resize(a: np.ndarray, n: int) -> np.ndarray:
    idx = (np.arange(n) * a.shape[0] / n).astype(int)
    return a[idx][:, idx]


def _stamp_leaves(rgb, alpha, m, deep, light, base, leaf_px, rng, density: float = 0.12) -> bool:
    """Copre la zona `m` di foglie fotografate (dimensione circa leaf_px), colorate con `base` e la luce del volume."""
    leaves = _leaves()
    if not leaves:
        return False
    ys, xs = np.nonzero(m)
    if len(ys) == 0:
        return False
    H, W = m.shape
    cov = np.zeros((H, W), bool)
    det = np.ones((H, W), np.float32)
    tone = np.ones((H, W), np.float32)
    n = int(len(ys) / (leaf_px * leaf_px * density))
    cache = {}
    for i in rng.integers(0, len(ys), n):
        s = int(leaf_px * rng.uniform(0.75, 1.3))
        j = int(rng.integers(len(leaves)))
        if (j, s) not in cache:
            l, o = leaves[j]
            cache[(j, s)] = (_resize(l, s), _resize(o, s) > 0.5)
        l, o = cache[(j, s)]
        y0, x0 = int(ys[i]) - s // 2, int(xs[i]) - s // 2
        a0, b0 = max(0, x0), max(0, y0)
        a1, b1 = min(W, x0 + s), min(H, y0 + s)
        if a1 <= a0 or b1 <= b0:
            continue
        oo = o[b0 - y0:b1 - y0, a0 - x0:a1 - x0]
        ll = l[b0 - y0:b1 - y0, a0 - x0:a1 - x0]
        cov[b0:b1, a0:a1] |= oo
        det[b0:b1, a0:a1][oo] = ll[oo]
        tone[b0:b1, a0:a1][oo] = rng.uniform(0.82, 1.12)
    # dentro la chioma, dove non cade una foglia, si vede l'ombra fra i rami
    inner = deep & ~cov
    rgb[inner] = (np.asarray(base)[None, None, :] * (light * 0.35)[..., None])[inner]
    alpha[inner] = 1.0
    d = np.clip(1 + (det - 1) * 0.9, 0.35, 1.6)
    col = np.asarray(base)[None, None, :] * (light * d * tone)[..., None]
    rgb[cov] = col[cov]
    alpha[cov] = 1.0
    return True


def _crown(rgb, alpha, cx, cy, rx, ry, base, n, rng, lumpy=0.25, leaf=1.0, leaf_px=10):
    """Chioma: molti ciuffi piccoli dentro un ellissoide, ombreggiati come un unico volume
    (luce dall'alto a sinistra), con fogliame rumoroso e buchi verso i bordi."""
    yy, xx = np.mgrid[0:H, 0:W]
    ex, ey = (xx - cx) / rx, (yy - cy) / ry
    e2 = ex ** 2 + ey ** 2
    vol = np.sqrt(np.clip(1 - e2, 0, 1))
    shade_vol = np.clip(0.45 + 0.55 * (-0.45 * ex - 0.55 * ey + 0.7 * vol), 0.15, 1.15)
    clump = np.zeros((H, W))
    for _ in range(n):
        ang = rng.uniform(0, 2 * np.pi)
        rr = np.sqrt(rng.uniform(0, 1)) ** 0.8
        px = cx + np.cos(ang) * rr * rx * 0.88
        py = cy + np.sin(ang) * rr * ry * 0.88
        r = rng.uniform(0.09, 0.17) * min(rx, ry) * 2 * (1 + lumpy * rng.uniform(-1, 1))
        a0, a1 = int(max(0, px - r)), int(min(W, px + r + 1))
        b0, b1 = int(max(0, py - r)), int(min(H, py + r + 1))
        if a1 <= a0 or b1 <= b0:
            continue
        d2 = ((xx[b0:b1, a0:a1] - px) ** 2 + (yy[b0:b1, a0:a1] - py) ** 2) / r ** 2
        sub = np.sqrt(np.clip(1 - d2, 0, 1))
        clump[b0:b1, a0:a1] = np.maximum(clump[b0:b1, a0:a1], sub)
    leafn = periodic_noise(H, 1.6, int(rng.integers(1e6)), 1.0)[:, :W]
    leafm = periodic_noise(H, 6, int(rng.integers(1e6)))[:, :W]
    m = clump > 0.05
    # buchi fra le foglie, più frequenti vicino al bordo della chioma
    hole_thr = 0.22 * leaf + 0.35 * np.clip(e2 - 0.45, 0, 1) - 0.25 * clump
    m &= leafn > hole_thr
    light = shade_vol * (0.70 + 0.30 * clump) * (0.80 + 0.35 * leafn) * (0.9 + 0.2 * leafm)
    # sulle foto le foglie stanno un po' dentro il bordo: i ciuffi le portano fuori in modo irregolare
    if _stamp_leaves(rgb, alpha, m & (e2 < 0.8 + 0.5 * leafn), m & (e2 < 0.45), light, base, leaf_px, rng):
        return
    col = np.asarray(base)[None, None, :] * light[..., None]
    col[..., 1] *= 1 + 0.06 * (leafm - 0.5)
    rgb[m] = col[m]
    alpha[m] = 1.0


def _trunk(rgb, alpha, x, y0, y1, w0, w1, col, rng, bend=0.0):
    bark = foto_tex.detail("Bark012", 128)      # corteccia fotografata (None se manca)
    for y in range(int(y0), int(y1)):
        t = (y - y0) / max(1, y1 - y0)
        w = w0 + (w1 - w0) * t
        cx = x + bend * np.sin(t * 3.0) * 8
        a, b = int(cx - w / 2), int(cx + w / 2)
        n = max(1, b - a)
        # tronco tondo: chiaro a sinistra (luce), scuro a destra
        sh = 0.55 + 0.45 * np.sin(np.linspace(0.25, np.pi - 0.1, n)) * np.linspace(1.1, 0.6, n)
        if bark is not None:
            u = (np.arange(n) * 64 // max(n, 1) + int(x)) % 128
            sh = sh * np.clip(1 + (bark[(y * 2) % 128, u] - 1) * 1.1, 0.3, 1.7)
        rgb[y, a:b] = np.asarray(col) * sh[:, None]
        alpha[y, a:b] = 1.0


# ---------------------------------------------------------------------------
# alberi «veri»: tronco, rami che si dividono e ciuffi di foglie staccati fra loro
# ---------------------------------------------------------------------------
# Ogni sagoma si disegna su una tela con le proporzioni reali (larghezza = altezza × ASPECT) e poi si
# stringe alla cella 256 × 512: così le foglie non risultano schiacciate. Luce dall'alto e uguale a destra e
# a sinistra (i due piani si incrociano: un lato più scuro faceva vedere una riga scura sull'incrocio).
# Fra i ciuffi restano spiragli trasparenti dove si vedono i rami e il cielo.

SPEC = {
    #            tronco: altezza biforcazione (frazione dal basso), larghezza px, curva
    #            rami: n iniziali, angolo min-max (gradi da orizzontale), lunghezza, livelli, apertura
    #            ciuffi: raggio min-max, schiacciamento verticale, foglia px, colore
    "olivo": dict(fork=0.30, trunk_w=26, bend=1.2, n0=(3, 5), ang=(25, 155), length=80, depth=3, spread=45,
                  r=(18, 30), flat=0.85, leaf=8, base=(0.50, 0.55, 0.41), bark=(0.40, 0.37, 0.32)),
    "latifoglia": dict(fork=0.36, trunk_w=20, bend=0.4, n0=(3, 4), ang=(40, 140), length=80, depth=3,
                       spread=45, r=(20, 32), flat=0.9, leaf=10, base=(0.31, 0.42, 0.20),
                       bark=(0.32, 0.27, 0.22)),
    "pino": dict(fork=0.72, trunk_w=16, bend=0.6, n0=(4, 6), ang=(15, 165), length=110, depth=3, spread=30,
                 r=(20, 32), flat=0.5, leaf=7, base=(0.24, 0.33, 0.17), bark=(0.44, 0.32, 0.23)),
}


def _branches(x, y, ang, length, width, depth, spread, rng, segs, tips, flat_top=None):
    a = np.radians(ang)
    x2, y2 = x + np.cos(a) * length, y - np.sin(a) * length
    if flat_top is not None and y2 < flat_top:       # pino: i rami si fermano sotto l'ombrello
        y2 = flat_top + rng.uniform(0, 12)
    segs.append((x, y, x2, y2, width))
    # foglie lungo l'ultimo tratto e in punta
    if depth <= 1:
        for t in (0.3, 0.65, 1.0):
            tips.append((x + (x2 - x) * t, y + (y2 - y) * t))
    elif depth == 2:
        tips.append((x2, y2))
    if depth == 0:
        return
    for _ in range(int(rng.integers(2, 5))):
        na = ang + rng.uniform(-spread, spread)
        na = float(np.clip(na, 8, 172))
        _branches(x2, y2, na, length * rng.uniform(0.6, 0.85), width * 0.62, depth - 1, spread, rng, segs, tips,
                  flat_top)


def _draw_wood(rgb, alpha, segs, bark_col, rng):
    """Rami e tronco con la corteccia fotografata (o tinta unita) e ombra sul lato in basso."""
    from PIL import Image, ImageDraw
    H, W = alpha.shape
    im = Image.new("L", (W, H), 0)
    dr = ImageDraw.Draw(im)
    for x0, y0, x1, y1, w in segs:
        dr.line([(x0, y0), (x1, y1)], fill=255, width=max(2, int(round(w))))
        rr = max(1, int(w / 2))
        dr.ellipse([x1 - rr, y1 - rr, x1 + rr, y1 + rr], fill=255)
    m = np.asarray(im) > 127
    bark = foto_tex.detail("Bark012", 128)
    yy, xx = np.nonzero(m)
    tex = np.ones(len(yy))
    if bark is not None:
        tex = np.clip(1 + (bark[(yy * 2) % 128, (xx * 2) % 128] - 1) * 1.1, 0.4, 1.6)
    # bordo dei rami più scuro (sembrano tondi)
    from scipy.ndimage import distance_transform_edt
    d = distance_transform_edt(m)
    round_ = np.clip(0.55 + 0.25 * d[yy, xx], 0.55, 1.05)
    rgb[yy, xx] = np.asarray(bark_col)[None, :] * (tex * round_)[:, None]
    alpha[yy, xx] = 1.0


def _clusters(shape, tips, spec, rng, crown_top, crown_bot):
    """Maschera dei ciuffi di foglie attorno alle punte dei rami, e luce di ogni pixel."""
    H, W = shape
    m = np.zeros(shape, bool)
    deep = np.zeros(shape, bool)
    light = np.zeros(shape, np.float32)
    noise = periodic_noise(max(H, W), 5, int(rng.integers(1e6)), 1.0)[:H, :W]
    for (cx, cy) in tips:
        r = rng.uniform(*spec["r"])
        ry = r * spec["flat"]
        a0, a1 = int(max(0, cx - r * 1.3)), int(min(W, cx + r * 1.3 + 1))
        b0, b1 = int(max(0, cy - ry * 1.3)), int(min(H, cy + ry * 1.3 + 1))
        if a1 <= a0 or b1 <= b0:
            continue
        yy, xx = np.mgrid[b0:b1, a0:a1]
        d = np.sqrt(((xx - cx) / r) ** 2 + ((yy - cy) / ry) ** 2)
        edge = 0.75 + 0.5 * noise[b0:b1, a0:a1]                   # bordo frastagliato
        inside = d < edge
        m[b0:b1, a0:a1] |= inside
        deep[b0:b1, a0:a1] |= d < 0.35
        # luce: in alto nel ciuffo più chiaro, in basso più scuro; i ciuffi alti della chioma più chiari
        top = np.clip((cy - yy) / ry, -1, 1)
        g = 1 - np.clip((cy - crown_top) / max(crown_bot - crown_top, 1), 0, 1)
        lv = (0.62 + 0.30 * top) * (0.80 + 0.35 * g) * (1.0 - 0.25 * np.clip(d, 0, 1) ** 2)
        cur = light[b0:b1, a0:a1]
        light[b0:b1, a0:a1] = np.where(inside, np.maximum(cur, lv), cur)
    return m, deep, light


def _tree(kind: str, seed: int) -> tuple[np.ndarray, np.ndarray]:
    spec = SPEC[kind]
    rng = np.random.default_rng(seed + KINDS.index(kind) * 101)
    Wc = int(round(H * ASPECT[kind]))
    rgb = np.zeros((H, Wc, 3), np.float32)
    alpha = np.zeros((H, Wc), np.float32)
    segs, tips = [], []
    # tronco (un po' storto) fino alla biforcazione
    y_fork = H * (1 - spec["fork"])
    n_seg = 8
    x = Wc / 2
    pts = []
    for k in range(n_seg + 1):
        t = k / n_seg
        pts.append((Wc / 2 + spec["bend"] * 10 * np.sin(t * 2.6 + seed), H - (H - y_fork) * t))
    for k in range(n_seg):
        w = spec["trunk_w"] * (1 - 0.35 * k / n_seg)
        segs.append((*pts[k], *pts[k + 1], w))
    fx, fy = pts[-1]
    flat_top = H * 0.13 if kind == "pino" else None
    n0 = int(rng.integers(spec["n0"][0], spec["n0"][1] + 1))
    angs = np.linspace(spec["ang"][0], spec["ang"][1], n0) + rng.uniform(-10, 10, n0)
    for a in angs:
        _branches(fx, fy, float(a), spec["length"] * rng.uniform(0.8, 1.1), spec["trunk_w"] * 0.6,
                  spec["depth"], spec["spread"], rng, segs, tips, flat_top)
    if kind == "pino":
        # ombrello: altri ciuffi sparsi in una fascia piatta in alto
        xs = [t[0] for t in tips]
        for _ in range(18):
            tips.append((rng.uniform(min(xs), max(xs)), H * rng.uniform(0.10, 0.25)))
    # tutto dentro la tela (margine per il raggio dei ciuffi)
    mr = spec["r"][1]
    tips = [(float(np.clip(x, mr, Wc - mr)), float(np.clip(y, mr * spec["flat"], H * 0.8))) for x, y in tips]
    segs = [(np.clip(a, 2, Wc - 2), np.clip(b, 2, H - 1), np.clip(c, 2, Wc - 2), np.clip(d, 2, H - 1), w)
            for a, b, c, d, w in segs]
    _draw_wood(rgb, alpha, segs, spec["bark"], rng)
    ys = [t[1] for t in tips]
    m, deep, light = _clusters((H, Wc), tips, spec, rng, min(ys), max(ys))
    # meno foglie per area: restano spiragli fra le foglie dove si vedono rami e cielo
    if not _stamp_leaves(rgb, alpha, m, deep, light, spec["base"], spec["leaf"], rng, density=0.30):
        col = np.asarray(spec["base"])[None, None, :] * light[..., None]
        rgb[m], alpha[m] = col[m], 1.0
    return rgb, alpha


def _cypress(seed: int) -> tuple[np.ndarray, np.ndarray]:
    """Cipresso: fiamma stretta fatta di tanti ciuffi piccoli lungo l'asse, bordo frastagliato."""
    rng = np.random.default_rng(seed + 303)
    Wc = int(round(H * ASPECT["cipresso"]))
    rgb = np.zeros((H, Wc, 3), np.float32)
    alpha = np.zeros((H, Wc), np.float32)
    _draw_wood(rgb, alpha, [(Wc / 2, H, Wc / 2, H * 0.90, 10)], (0.34, 0.27, 0.21), rng)
    tips = []
    for _ in range(260):
        t = rng.uniform(0.02, 0.93)                       # 0 in cima, 1 alla base
        half = Wc * 0.40 * np.sin(np.clip(t, 0, 1) * np.pi * 0.98) ** 0.7 * (0.30 + 0.70 * t)
        tips.append((Wc / 2 + rng.uniform(-1, 1) * half * 0.8, H * t))
    spec = dict(r=(7, 13), flat=1.1)
    m, deep, light = _clusters((H, Wc), tips, spec, rng, 0, H * 0.93)
    if not _stamp_leaves(rgb, alpha, m, deep, light, (0.17, 0.25, 0.14), 6, rng, density=0.22):
        col = np.asarray((0.17, 0.25, 0.14))[None, None, :] * light[..., None]
        rgb[m], alpha[m] = col[m], 1.0
    return rgb, alpha


def _to_cell(rgb, alpha) -> np.ndarray:
    from PIL import Image
    im = Image.fromarray((np.clip(rgb, 0, 1) * 255).astype(np.uint8)).resize((W, H), Image.LANCZOS)
    a = Image.fromarray((alpha * 255).astype(np.uint8)).resize((W, H), Image.BILINEAR)
    a = (np.asarray(a) > 110).astype(np.uint8) * 255
    return np.dstack([np.asarray(im), a])


def sprite(kind: str, seed: int = 0) -> np.ndarray:
    if _leaves():
        rgb, alpha = _cypress(seed) if kind == "cipresso" else _tree(kind, seed)
        return _to_cell(rgb, alpha)
    return sprite_simple(kind, seed)


def sprite_simple(kind: str, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed + KINDS.index(kind) * 101)
    rgb = np.zeros((H, W, 3))
    alpha = np.zeros((H, W))
    bark = (0.30, 0.25, 0.20)
    if kind == "olivo":
        _trunk(rgb, alpha, W / 2, H * 0.60, H, 30, 24, (0.38, 0.35, 0.30), rng, bend=1.0)
        _crown(rgb, alpha, W / 2, H * 0.55, W * 0.44, H * 0.27, (0.50, 0.55, 0.41), 260, rng, 0.35, 1.2)
    elif kind == "latifoglia":
        _trunk(rgb, alpha, W / 2, H * 0.55, H, 20, 16, bark, rng)
        _crown(rgb, alpha, W / 2, H * 0.42, W * 0.45, H * 0.36, (0.31, 0.42, 0.20), 320, rng, 0.25)
    elif kind == "pino":
        _trunk(rgb, alpha, W / 2, H * 0.22, H, 12, 17, (0.42, 0.31, 0.22), rng, bend=0.6)
        _crown(rgb, alpha, W / 2, H * 0.19, W * 0.48, H * 0.12, (0.24, 0.33, 0.17), 260, rng, 0.2)
    else:  # cipresso
        yy, xx = np.mgrid[0:H, 0:W]
        t = yy / H
        n = periodic_noise(H, 3, seed + 7, 1.0)[:, :W]
        nv = periodic_noise(H, 12, seed + 8)[:, :W]
        half = W * 0.40 * np.sin(np.clip(t, 0, 1) * np.pi * 0.98) ** 0.7 * (0.30 + 0.70 * t) * (0.85 + 0.3 * nv)
        m = (np.abs(xx - W / 2) < half) & (yy < H * 0.96) & (n > 0.18 + 0.4 * (np.abs(xx - W / 2) / np.maximum(half, 1)) ** 4)
        light = (0.55 + 0.45 * np.clip(1 - (xx - W / 2 + half * 0.3) / np.maximum(2 * half, 1), 0, 1)) * (0.8 + 0.35 * n)
        rgb[m] = (np.array([0.17, 0.25, 0.14])[None, None, :] * light[..., None])[m]
        alpha[m] = 1.0
    a = (alpha > 0.5).astype(float)
    return (np.dstack([np.clip(rgb, 0, 1), a]) * 255 + 0.5).astype(np.uint8)


VARIANTS = 2        # sagome diverse per specie: alberi vicini non sono cloni


def atlas() -> np.ndarray:
    """Atlante 2048 × 512: per ogni specie VARIANTS sagome (seme diverso), una cella 256 × 512 ciascuna."""
    return np.concatenate([sprite(k, v * 37) for k in KINDS for v in range(VARIANTS)], axis=1)


def cell_uv(kind: str, variant: int = 0) -> tuple[float, float]:
    n = len(KINDS) * VARIANTS
    i = KINDS.index(kind) * VARIANTS + variant % VARIANTS
    e = 1.5 / (n * W)
    return i / n + e, (i + 1) / n - e
