"""Texture generate dal programma (nessun materiale scaricato) e scrittura DDS.

Le texture sono ripetibili senza giunte: il rumore è creato filtrando rumore bianco nello spazio
delle frequenze (FFT), che per costruzione è periodico.
"""
from __future__ import annotations

import struct

import numpy as np


# ---------------------------------------------------------------------------
# DDS non compresso (A8R8G8B8) con catena completa di mipmap
# ---------------------------------------------------------------------------

def _mips(rgba: np.ndarray) -> list[np.ndarray]:
    levels = [rgba]
    cur = rgba.astype(np.float32)
    while cur.shape[0] > 1 and cur.shape[1] > 1:
        h, w = cur.shape[0] // 2, cur.shape[1] // 2
        cur = cur[: h * 2, : w * 2].reshape(h, 2, w, 2, 4).mean(axis=(1, 3))
        levels.append(np.clip(cur + 0.5, 0, 255).astype(np.uint8))
    return levels


def dds_bytes(rgba: np.ndarray) -> bytes:
    """rgba: (h, w, 4) uint8. Restituisce un file DDS 32 bit BGRA con mipmap."""
    h, w = rgba.shape[:2]
    levels = _mips(rgba)
    DDSD_CAPS, DDSD_HEIGHT, DDSD_WIDTH, DDSD_PITCH, DDSD_PIXELFORMAT, DDSD_MIPMAPCOUNT = (
        0x1, 0x2, 0x4, 0x8, 0x1000, 0x20000)
    flags = DDSD_CAPS | DDSD_HEIGHT | DDSD_WIDTH | DDSD_PITCH | DDSD_PIXELFORMAT | DDSD_MIPMAPCOUNT
    DDPF_ALPHAPIXELS, DDPF_RGB = 0x1, 0x40
    DDSCAPS_COMPLEX, DDSCAPS_TEXTURE, DDSCAPS_MIPMAP = 0x8, 0x1000, 0x400000
    header = struct.pack(
        "<4s7I44x" "2I4s5I" "4I4x",
        b"DDS ", 124, flags, h, w, w * 4, 0, len(levels),
        32, DDPF_RGB | DDPF_ALPHAPIXELS, b"\0\0\0\0", 32,
        0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000,
        DDSCAPS_COMPLEX | DDSCAPS_TEXTURE | DDSCAPS_MIPMAP, 0, 0, 0,
    )
    assert len(header) == 128
    body = b"".join(lv[..., [2, 1, 0, 3]].tobytes() for lv in levels)  # RGBA -> BGRA
    return header + body


def _bc1_blocks(rgb: np.ndarray) -> bytes:
    """Compressione BC1/DXT1 (8 byte ogni 4x4 pixel). Estremi lungo l'asse principale dei colori del
    blocco, poi ogni pixel prende il più vicino dei 4 colori della tavolozza."""
    h, w = rgb.shape[:2]
    H, W = max(4, (h + 3) // 4 * 4), max(4, (w + 3) // 4 * 4)
    if (H, W) != (h, w):
        rgb = np.pad(rgb, ((0, H - h), (0, W - w), (0, 0)), mode="edge")
    b = rgb.reshape(H // 4, 4, W // 4, 4, 3).transpose(0, 2, 1, 3, 4).reshape(-1, 16, 3).astype(np.float32)
    mean = b.mean(axis=1, keepdims=True)
    d = b - mean
    cov = np.einsum("nki,nkj->nij", d, d)
    ax = np.ones((len(b), 3), np.float32)
    for _ in range(6):   # iterazione delle potenze: asse principale
        ax = np.einsum("nij,nj->ni", cov, ax)
        ax /= np.maximum(np.linalg.norm(ax, axis=1, keepdims=True), 1e-6)
    t = np.einsum("nki,ni->nk", d, ax)
    c0 = mean[:, 0] + ax * t.max(axis=1, keepdims=True)
    c1 = mean[:, 0] + ax * t.min(axis=1, keepdims=True)

    def to565(c):
        c = np.clip(np.round(c), 0, 255).astype(np.int32)
        return ((c[:, 0] >> 3) << 11) | ((c[:, 1] >> 2) << 5) | (c[:, 2] >> 3)

    def from565(v):
        r = (v >> 11) & 31
        g = (v >> 5) & 63
        bl = v & 31
        return np.stack([(r << 3) | (r >> 2), (g << 2) | (g >> 4), (bl << 3) | (bl >> 2)], axis=1).astype(np.float32)

    e0, e1 = to565(c0), to565(c1)
    swap = e0 < e1
    e0, e1 = np.where(swap, e1, e0), np.where(swap, e0, e1)
    p0, p1 = from565(e0), from565(e1)
    pal = np.stack([p0, p1, (2 * p0 + p1) / 3, (p0 + 2 * p1) / 3], axis=1)   # (n, 4, 3)
    dist = ((b[:, :, None, :] - pal[:, None, :, :]) ** 2).sum(axis=3)
    idx = dist.argmin(axis=2).astype(np.uint32)
    idx[e0 == e1] = 0
    bits = (idx << (2 * np.arange(16, dtype=np.uint32))).sum(axis=1).astype(np.uint32)
    out = np.zeros(len(b), dtype=[("c0", "<u2"), ("c1", "<u2"), ("i", "<u4")])
    out["c0"], out["c1"], out["i"] = e0, e1, bits
    return out.tobytes()


def dds_dxt1(rgba: np.ndarray) -> bytes:
    """DDS compresso DXT1 (senza trasparenza), con mipmap: 1/8 della dimensione del formato non compresso."""
    h, w = rgba.shape[:2]
    levels = _mips(rgba)
    DDSD = 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000 | 0x80000   # caps, h, w, pixelformat, mipmapcount, linearsize
    header = struct.pack(
        "<4s7I44x" "2I4s5I" "4I4x",
        b"DDS ", 124, DDSD, h, w, max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * 8, 0, len(levels),
        32, 0x4, b"DXT1", 0, 0, 0, 0, 0,
        0x8 | 0x1000 | 0x400000, 0, 0, 0,
    )
    return header + b"".join(_bc1_blocks(lv[..., :3]) for lv in levels)


# ---------------------------------------------------------------------------
# generatori
# ---------------------------------------------------------------------------

def periodic_noise(n: int, scale: float, seed: int, power: float = 2.0) -> np.ndarray:
    """Rumore periodico n x n normalizzato a [0, 1]; `scale` = dimensione tipica in pixel."""
    rng = np.random.default_rng(seed)
    white = rng.standard_normal((n, n))
    fy = np.fft.fftfreq(n)[:, None]
    fx = np.fft.fftfreq(n)[None, :]
    f = np.sqrt(fx ** 2 + fy ** 2)
    f0 = 1.0 / max(scale, 1.0)
    filt = 1.0 / (1.0 + (f / f0) ** power)
    out = np.real(np.fft.ifft2(np.fft.fft2(white) * filt))
    out -= out.min()
    return out / max(out.max(), 1e-9)


def _rgba(rgb: np.ndarray) -> np.ndarray:
    rgb = np.clip(rgb, 0, 1)
    a = np.ones(rgb.shape[:2] + (1,))
    return (np.concatenate([rgb, a], axis=2) * 255 + 0.5).astype(np.uint8)


def _mix(c0, c1, t):
    t = t[..., None]
    return np.asarray(c0) * (1 - t) + np.asarray(c1) * t


def asphalt(n: int = 1024, seed: int = 1) -> np.ndarray:
    """Asfalto di strada provinciale (la texture copre 8 m): inerti chiari, macchie d'olio, rappezzi più
    scuri e crepe sigillate col bitume."""
    rng = np.random.default_rng(seed)
    fine = periodic_noise(n, 1.4, seed, 1.0)
    mid = periodic_noise(n, 14, seed + 1)
    big = periodic_noise(n, 160, seed + 2)
    v = 0.22 + 0.09 * fine + 0.04 * mid + 0.06 * big
    stones = (periodic_noise(n, 1.1, seed + 3, 1.0) > 0.80) * 0.07
    v = v + stones
    # rappezzi irregolari, appena più scuri e lisci (bordi dal rumore, non rettangoli)
    patch = periodic_noise(n, 70, seed + 6) > 0.72
    v = np.where(patch, v * 0.88 + 0.004, v)
    v = 0.25 + (v - 0.25) * 0.75        # meno contrasto fra inerti e bitume
    crack = np.abs(periodic_noise(n, 60, seed + 4) - 0.5) < 0.003
    crack &= periodic_noise(n, 30, seed + 7) > 0.55
    v = np.where(crack, v * 0.55, v)
    rgb = np.stack([v * 1.0, v * 1.0, v * 1.03], axis=2)
    return _rgba(rgb)


def dry_grass(n: int = 1024, seed: int = 11) -> np.ndarray:
    """Pascolo e incolto (la texture copre 30 m): erba secca paglierina, ciuffi più verdi e terra."""
    huge = periodic_noise(n, 300, seed + 3)
    big = periodic_noise(n, 90, seed)
    mid = periodic_noise(n, 12, seed + 1)
    fine = periodic_noise(n, 1.4, seed + 2, 1.0)
    straw, ochre, olive, earth = (0.68, 0.62, 0.45), (0.60, 0.52, 0.36), (0.48, 0.49, 0.32), (0.55, 0.47, 0.37)
    rgb = _mix(_mix(straw, ochre, mid), olive, np.clip(big * 1.5 - 0.6, 0, 1) * 0.8)
    rgb = _mix(rgb, earth, np.clip(huge * 2 - 1.2, 0, 1) * 0.6)
    rgb = rgb * (0.82 + 0.28 * fine[..., None])
    return _rgba(rgb)


def gravel(n: int = 512, seed: int = 21) -> np.ndarray:
    """Banchina: terra battuta e ghiaietto con ciuffi d'erba secca (non più la fascia chiara uniforme)."""
    fine = periodic_noise(n, 1.6, seed, 1.0)
    mid = periodic_noise(n, 14, seed + 1)
    tufts = periodic_noise(n, 4, seed + 2) > 0.62
    v = 0.40 + 0.16 * fine + 0.08 * mid
    rgb = np.stack([v * 1.05, v * 0.95, v * 0.80], axis=2)
    grass = np.array([0.55, 0.50, 0.30]) * (0.8 + 0.3 * fine[..., None])
    rgb = np.where(tufts[..., None], grass, rgb)
    return _rgba(rgb)


def road_line(n: int = 64, seed: int = 301) -> np.ndarray:
    """Vernice bianca consumata e sporca: grigio chiaro un po' caldo, mai bianco puro."""
    w = periodic_noise(n, 3, seed, 1.0)
    v = 0.66 + 0.10 * w
    return _rgba(np.stack([v, v * 0.99, v * 0.95], axis=2))


def guardrail(w: int = 256, h: int = 64, seed: int = 311) -> np.ndarray:
    """Lama zincata a doppia onda (4 m di lunghezza per ripetizione), con bulloni alle giunzioni: zinco
    opaco grigio neutro con la grana a fiori della zincatura, chiazze ossidate e sporco in basso."""
    y = np.linspace(0, 1, h)[:, None] * np.ones((1, w))
    wave = 0.74 + 0.14 * np.cos(y * 2 * np.pi * 2)          # due onde: luce e ombra orizzontali
    spot = periodic_noise(w, 30, seed)[:h, :w]
    spangle = periodic_noise(w, 2.5, seed + 1, 1.0)[:h, :w]   # fiori di zinco
    v = wave * (0.88 + 0.16 * spot) * (0.93 + 0.10 * spangle)
    dirt = np.clip((y - 0.55) * 1.6, 0, 1) * (0.6 + 0.4 * periodic_noise(w, 12, seed + 2)[:h, :w])
    v = v * (1 - 0.22 * dirt)
    rgb = np.stack([v * 0.64, v * 0.635, v * 0.61], axis=2)
    rgb = rgb * (1 - 0.15 * dirt[..., None]) + dirt[..., None] * 0.15 * np.array([0.36, 0.31, 0.25])
    rgb[:, :3] *= 0.6
    for x in (8, w - 10):
        rgb[h // 2 - 3:h // 2 + 3, x - 2:x + 2] *= 0.5
    return _rgba(rgb)


def delineator(n: int = 64) -> np.ndarray:
    """Paletto segnavia: bianco, fascia nera in alto con catarifrangente arancione (v=0 in cima)."""
    rgb = np.ones((n, n, 3)) * 0.88
    a, b = int(0.03 * n), int(0.22 * n)
    rgb[a:b] = 0.08
    rgb[a + 3:a + 9, n // 3:2 * n // 3] = (0.95, 0.55, 0.10)
    rgb[int(0.75 * n):] *= 0.75        # parte bassa sporca
    return _rgba(rgb)


def stone_wall(n: int = 512, seed: int = 31) -> np.ndarray:
    """Muro a secco: blocchi irregolari chiari di pietra calcarea."""
    rows = 8
    y = np.arange(n)[:, None] * np.ones((1, n))
    x = np.ones((n, 1)) * np.arange(n)[None, :]
    row = (y // (n / rows)).astype(int)
    offs = (row % 2) * (n / 8)
    col = ((x + offs) // (n / 4)).astype(int)
    rng = np.random.default_rng(seed)
    tint = rng.uniform(0.85, 1.1, size=(rows + 1, 6))[row, col % 6]
    joints = ((y % (n / rows)) < 3) | (((x + offs) % (n / 4)) < 3)
    fine = periodic_noise(n, 2.0, seed + 1, 1.0)
    v = (0.62 + 0.18 * fine) * tint
    v = np.where(joints, 0.35, v)
    rgb = np.stack([v * 1.02, v * 0.97, v * 0.86], axis=2)
    return _rgba(rgb)


def stubble_field(n: int = 1024, seed: int = 41) -> np.ndarray:
    """Campi dell'entroterra (la texture copre 40 m): stoppie color paglia, chiazze di terra arata
    bruna e di erba secca, file leggere. Colori spenti, come d'estate in collina."""
    huge = periodic_noise(n, 400, seed + 3)
    big = periodic_noise(n, 120, seed)
    mid = periodic_noise(n, 25, seed + 1)
    fine = periodic_noise(n, 1.3, seed + 2, 1.0)
    rows = 0.5 + 0.5 * np.sin(np.arange(n)[None, :] * 2 * np.pi * 110 / n) * np.ones((n, 1))
    straw, pale, soil, dry = (0.72, 0.64, 0.47), (0.78, 0.72, 0.58), (0.52, 0.43, 0.33), (0.60, 0.56, 0.40)
    rgb = _mix(straw, pale, mid)
    rgb = _mix(rgb, dry, np.clip(big * 1.6 - 0.6, 0, 1) * 0.6)
    rgb = _mix(rgb, soil, np.clip(huge * 2.2 - 1.3, 0, 1) * 0.9)
    rgb = rgb * (0.92 + 0.05 * rows[..., None] + 0.12 * fine[..., None])
    return _rgba(rgb)


def forest_floor(n: int = 512, seed: int = 51) -> np.ndarray:
    """Sottobosco: terra scura, foglie e chiazze verdi (gli alberi veri arrivano con la tappa 4)."""
    big = periodic_noise(n, 60, seed)
    mid = periodic_noise(n, 10, seed + 1)
    fine = periodic_noise(n, 1.5, seed + 2, 1.0)
    green, dark, litter = (0.34, 0.36, 0.22), (0.25, 0.25, 0.17), (0.48, 0.42, 0.30)
    rgb = _mix(_mix(green, dark, mid), litter, np.clip(big * 1.5 - 0.6, 0, 1))
    return _rgba(rgb * (0.80 + 0.35 * fine[..., None]))


def scrub(n: int = 512, seed: int = 61) -> np.ndarray:
    """Macchia mediterranea: cespugli verde scuro su terra chiara."""
    bush = periodic_noise(n, 6, seed)
    big = periodic_noise(n, 80, seed + 1)
    fine = periodic_noise(n, 1.5, seed + 2, 1.0)
    ground, bushc = (0.62, 0.54, 0.38), (0.30, 0.35, 0.18)
    t = np.clip((bush + 0.35 * big - 0.55) * 4, 0, 1)
    return _rgba(_mix(ground, bushc, t) * (0.82 + 0.3 * fine[..., None]))


def built_ground(n: int = 512, seed: int = 71) -> np.ndarray:
    """Zone costruite: cortili, piazzali e terra battuta, grigio-beige."""
    big = periodic_noise(n, 70, seed)
    mid = periodic_noise(n, 12, seed + 1)
    fine = periodic_noise(n, 1.5, seed + 2, 1.0)
    conc, dirt = (0.62, 0.60, 0.56), (0.60, 0.52, 0.40)
    rgb = _mix(conc, dirt, np.clip(big * 1.4 - 0.2, 0, 1))
    return _rgba(rgb * (0.85 + 0.12 * mid[..., None] + 0.2 * fine[..., None]))


def rock(n: int = 512, seed: int = 81) -> np.ndarray:
    """Roccia calcarea affiorante: blocchi fratturati, strati orizzontali, colature scure, licheni."""
    big = periodic_noise(n, 90, seed)
    mid = periodic_noise(n, 18, seed + 1)
    fine = periodic_noise(n, 1.3, seed + 2, 1.0)
    y = np.arange(n)[:, None] * np.ones((1, n))
    warp = periodic_noise(n, 50, seed + 3)
    strata = 0.5 + 0.5 * np.sin(y / n * 2 * np.pi * 9 + 6 * warp)
    v = 0.46 + 0.22 * big + 0.10 * mid + 0.07 * fine + 0.10 * strata
    # fratture: creste sottili del rumore, più marcate in orizzontale (giunti di strato)
    crack = (np.abs(periodic_noise(n, 25, seed + 4) - 0.5) < 0.012) | (np.abs(strata - 0.5) < 0.03) & (mid > 0.55)
    v = np.where(crack, v * 0.55, v)
    streak = periodic_noise(n, 4, seed + 5, 1.0)
    dark = np.clip(periodic_noise(n, 35, seed + 6) * 2 - 1.1, 0, 1)
    v = v * (1 - 0.45 * dark * (0.5 + 0.5 * streak))
    rgb = np.stack([v * 1.0, v * 0.96, v * 0.87], axis=2)
    veg = np.clip(periodic_noise(n, 22, seed + 8) * 2.2 - 1.5, 0, 1)      # ciuffi di vegetazione nelle fessure
    rgb = rgb * (1 - veg[..., None]) + np.array([0.36, 0.38, 0.24]) * veg[..., None]
    lich = periodic_noise(n, 3, seed + 7, 1.0) > 0.80
    rgb[lich] = rgb[lich] * 0.8 + np.array([0.56, 0.56, 0.44]) * 0.2
    return _rgba(rgb)


def water(n: int = 256, seed: int = 91) -> np.ndarray:
    big = periodic_noise(n, 40, seed)
    v = 0.85 + 0.15 * big
    return _rgba(np.stack([0.22 * v, 0.33 * v, 0.36 * v], axis=2))


# ---------------------------------------------------------------------------
# edifici
# ---------------------------------------------------------------------------

# intonaci tipici dei paesi siciliani dell'interno
PLASTER = {
    "beige": (0.83, 0.76, 0.62), "ocra": (0.82, 0.67, 0.45), "crema": (0.90, 0.86, 0.76),
    "grigio": (0.72, 0.71, 0.68), "rosa": (0.84, 0.70, 0.62), "tufo": (0.74, 0.64, 0.48),
}
SHUTTERS = [(0.20, 0.33, 0.22), (0.40, 0.28, 0.18), (0.55, 0.55, 0.52), (0.30, 0.30, 0.28)]


def facade(color: str, n: int = 256, seed: int = 101) -> np.ndarray:
    return facade_rgb(PLASTER[color], n, seed + sum(map(ord, color)))


def facade_rgb(base, n: int = 256, seed: int = 101) -> np.ndarray:
    """Un modulo di facciata (una campata larga 3,5 m per un piano alto 3,2 m): intonaco con
    finestra a persiane al centro e fascia marcapiano in basso. Si ripete su tutto l'edificio
    (usato per le case lontane dello sfondo)."""
    rng = np.random.default_rng(seed + int(sum(base) * 1000))
    base = np.asarray(base)
    big = periodic_noise(n, 60, seed)
    fine = periodic_noise(n, 1.5, seed + 1, 1.0)
    stain = periodic_noise(n, 20, seed + 2)
    rgb = base[None, None, :] * (0.88 + 0.10 * big[..., None] + 0.08 * fine[..., None])
    # sporco che cola dall'alto (righe verticali più scure)
    rgb *= (1 - 0.06 * np.clip(stain * 2 - 1, 0, 1))[..., None]
    y = np.arange(n)[:, None] / n   # 0 in alto (v = 0), 1 in basso
    x = np.arange(n)[None, :] / n
    # finestra: larga 1,1 m su 3,5 (0,31), alta 1,5 m su 3,2 (0,47), davanzale a 0,95 m da terra
    wx0, wx1 = 0.5 - 0.155, 0.5 + 0.155
    wy1 = 1 - 0.95 / 3.2
    wy0 = wy1 - 0.47
    win = (x >= wx0) & (x <= wx1) & (y >= wy0) & (y <= wy1)
    frame_ = (x >= wx0 - 0.02) & (x <= wx1 + 0.02) & (y >= wy0 - 0.02) & (y <= wy1 + 0.03)
    sh = np.asarray(SHUTTERS[rng.integers(len(SHUTTERS))])
    slats = 0.85 + 0.15 * ((np.arange(n)[:, None] // 3) % 2) * np.ones((1, n))
    gap = np.abs(x - 0.5) < 0.006
    window = sh[None, None, :] * slats[..., None]
    window = np.where(gap[..., None], 0.12, window)
    sill = (np.abs(y - wy1 - 0.035) < 0.02) & (x >= wx0 - 0.04) & (x <= wx1 + 0.04)
    band = (y > 0.975)
    rgb = np.where(frame_[..., None], base * 1.04, rgb)
    rgb = np.where(win[..., None], window, rgb)
    rgb = np.where((sill | band)[..., None], base * 0.80, rgb)
    return _rgba(rgb)


def flat_roof(n: int = 256, seed: int = 111) -> np.ndarray:
    """Terrazza: guaina/battuto grigio con chiazze."""
    big = periodic_noise(n, 50, seed)
    fine = periodic_noise(n, 1.5, seed + 1, 1.0)
    v = 0.52 + 0.12 * big + 0.10 * fine
    return _rgba(np.stack([v * 1.0, v * 0.97, v * 0.93], axis=2))


def solid(rgb=(1.0, 1.0, 1.0), n: int = 8) -> np.ndarray:
    return _rgba(np.ones((n, n, 3)) * np.asarray(rgb))


def checker(n: int = 64, seed: int = 331) -> np.ndarray:
    """Scacchi bianchi e neri: 2 × 2 quadrati per ripetizione (vernice un po' consumata)."""
    i = np.arange(n)
    q = ((i[:, None] // (n // 2)) + (i[None, :] // (n // 2))) % 2
    w = periodic_noise(n, 3, seed, 1.0)
    v = np.where(q == 0, 0.82 + 0.10 * w, 0.07 + 0.04 * w)
    return _rgba(np.stack([v, v, v * 0.98], axis=2))


def banner(text: str, w: int = 1024, h: int = 128, bg=(0.62, 0.08, 0.07)) -> np.ndarray:
    """Striscione: scritta bianca su fondo rosso, con una fascia a scacchi a ciascun lato."""
    from matplotlib import font_manager
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (w, h), tuple(int(c * 255) for c in bg))
    dr = ImageDraw.Draw(im)
    sq = h // 4
    for x0 in (0, w - 2 * sq):
        for r in range(4):
            for c in range(2):
                if (r + c) % 2 == 0:
                    dr.rectangle([x0 + c * sq, r * sq, x0 + (c + 1) * sq - 1, (r + 1) * sq - 1], fill=(235, 235, 230))
                else:
                    dr.rectangle([x0 + c * sq, r * sq, x0 + (c + 1) * sq - 1, (r + 1) * sq - 1], fill=(20, 20, 20))
    path = font_manager.findfont(font_manager.FontProperties(family="DejaVu Sans", weight="bold"))
    size = int(h * 0.62)
    font = ImageFont.truetype(path, size)
    while dr.textlength(text, font=font) > w - 5 * sq and size > 10:
        size -= 2
        font = ImageFont.truetype(path, size)
    dr.text((w / 2, h / 2), text, font=font, fill=(245, 245, 240), anchor="mm")
    a = np.asarray(im).astype(np.float32) / 255
    return _rgba(a)


def concrete(n: int = 256, seed: int = 341) -> np.ndarray:
    """Cemento a vista un po' invecchiato: grana fine, macchie d'acqua scure, giunti dei casseri ogni 1/2."""
    fine = periodic_noise(n, 1.5, seed, 1.0)
    mid = periodic_noise(n, 20, seed + 1)
    stain = periodic_noise(n, 60, seed + 2)
    v = 0.50 + 0.07 * fine + 0.06 * mid - 0.10 * np.clip(stain - 0.55, 0, 1)
    y = np.arange(n)[:, None] * np.ones((1, n))
    v = np.where((y % (n // 2)) < 2, v * 0.85, v)            # giunto orizzontale dei casseri
    return _rgba(np.stack([v * 1.02, v * 1.0, v * 0.96], axis=2))


def plastic_barrier(rgb, n: int = 64, seed: int = 351) -> np.ndarray:
    """Barriera in plastica (rossa o bianca) un po' sporca di polvere in basso."""
    fine = periodic_noise(n, 2.0, seed, 1.0)
    y = np.linspace(0, 1, n)[:, None] * np.ones((1, n))
    dust = np.clip((y - 0.6) / 0.4, 0, 1) * 0.18                 # in basso (v = 1) più polvere
    base = np.asarray(rgb, float)[None, None, :] * (0.92 + 0.10 * fine[..., None])
    dirt = np.array([0.55, 0.50, 0.42])[None, None, :]
    return _rgba(base * (1 - dust[..., None]) + dirt * dust[..., None])


# ---------------------------------------------------------------------------------------------------
# Asfalto «fotografico» per lo shader ksPerPixelMultiMap_NMDetail (parametri letti dallo shader del gioco:
# txDiffuse con alfa = quanto dettaglio applicare, txNormal, txMaps R=lucido G=nitidezza B=riflesso,
# txDetail moltiplica il colore ripetuta detailUVMultiplier volte, txNormalDetail rilievo fine).
# ---------------------------------------------------------------------------------------------------

def _height_to_normal(h: np.ndarray, strength: float) -> np.ndarray:
    """Mappa delle normali (spazio tangente, RGB 0-1) da una mappa di altezze periodica."""
    dx = (np.roll(h, -1, axis=1) - np.roll(h, 1, axis=1)) * strength
    dy = (np.roll(h, -1, axis=0) - np.roll(h, 1, axis=0)) * strength
    n = np.stack([-dx, dy, np.ones_like(h)], axis=2)
    n /= np.linalg.norm(n, axis=2, keepdims=True)
    return n * 0.5 + 0.5


def _thin_lines(f: np.ndarray, width_px: float) -> np.ndarray:
    """Linee sottili continue lungo il livello 0,5 di un rumore (larghezza costante in pixel)."""
    gy, gx = np.gradient(f)
    g = np.hypot(gx, gy) + 1e-9
    return np.abs(f - 0.5) / g < width_px / 2


def asphalt_macro(n: int = 1024, seed: int = 401) -> tuple[np.ndarray, np.ndarray]:
    """Grande scala (8 m per ripetizione): tono del bitume, rappezzi, sigillature, crepe e macchie d'olio,
    con alfa 0 (dettaglio fine pieno ovunque). Restituisce (colore RGBA, normali RGBA)."""
    big = periodic_noise(n, 220, seed)
    mid = periodic_noise(n, 40, seed + 1)
    v = (0.36 + 0.05 * (big - 0.5) + 0.025 * (mid - 0.5)) / DETAIL_MEAN
    patch_f = periodic_noise(n, 140, seed + 2)
    patch = np.clip((patch_f - 0.80) * 25, 0, 1)                          # pochi rappezzi, bordi morbidi
    v = v * (1 - 0.12 * patch)
    seal = _thin_lines(periodic_noise(n, 200, seed + 3), 2.4) & (periodic_noise(n, 150, seed + 7) > 0.70)
    v = np.where(seal, v * 0.60, v)                                         # sigillature di bitume
    crack = _thin_lines(periodic_noise(n, 110, seed + 4), 1.2) & (periodic_noise(n, 120, seed + 5) > 0.74)
    v = np.where(crack, v * 0.55, v)
    oil = np.clip(periodic_noise(n, 45, seed + 6) - 0.80, 0, 1) * 4.0      # rare macchie d'olio sfumate
    v = v * (1 - 0.25 * np.clip(oil, 0, 1))
    rgb = np.stack([v * 0.99, v * 1.0, v * 1.03], axis=2)
    col = np.concatenate([np.clip(rgb, 0, 1), np.zeros((n, n, 1))], axis=2)
    h = 0.6 * big + 0.4 * mid - 0.3 * patch - 1.0 * crack
    nrm = np.concatenate([_height_to_normal(h, 2.0), np.ones((n, n, 1))], axis=2)
    return (col * 255 + 0.5).astype(np.uint8), (nrm * 255 + 0.5).astype(np.uint8)


def asphalt_maps(n: int = 256, seed: int = 411) -> np.ndarray:
    """txMaps: lucido moderato (R) che varia un poco, nitidezza bassa (G), nessun riflesso ambiente (B)."""
    r = 0.35 + 0.25 * periodic_noise(n, 40, seed)
    g = 0.25 + 0.10 * periodic_noise(n, 30, seed + 1)
    return _rgba(np.stack([r, g, np.zeros_like(r)], axis=2))


DETAIL_MEAN = 0.70     # media della grana fine: il colore di base è schiarito di 1/0,70 (tono finale invariato)


def asphalt_detail(n: int = 512, seed: int = 421) -> tuple[np.ndarray, np.ndarray]:
    """Grana fine (50 cm per ripetizione, ~1 mm per pixel): inerti chiari di calcare e scuri di basalto nel
    bitume, piccoli vuoti. Moltiplica il colore (media DETAIL_MEAN). Alfa = lucentezza degli inerti.
    Restituisce (colore, normali)."""
    fine = periodic_noise(n, 1.5, seed, 1.0)
    grain = periodic_noise(n, 7.0, seed + 1, 1.0)
    grain2 = periodic_noise(n, 7.0, seed + 4, 1.0)
    lo, hi = np.percentile(grain, [22, 78])
    stones_light = grain > hi
    stones_dark = grain2 < np.percentile(grain2, 15)
    v = 0.62 + 0.10 * (fine - 0.5)                                  # bitume con sabbia
    v = np.where(stones_light, 0.92 + 0.08 * fine, v)               # inerti chiari
    v = np.where(stones_dark & ~stones_light, 0.42 + 0.06 * fine, v)
    pores = periodic_noise(n, 2.0, seed + 2, 1.0) < 0.10
    v = np.where(pores, v * 0.5, v)
    v = v * (DETAIL_MEAN / max(float(v.mean()), 1e-6))
    tint = 1.0 + 0.05 * (periodic_noise(n, 4.0, seed + 3, 1.0) - 0.5)
    rgb = np.clip(np.stack([v * tint, v, v * (2 - tint)], axis=2), 0, 1)
    a = np.where(stones_light, 1.0, 0.55)[..., None]
    col = np.concatenate([rgb, a], axis=2)
    h = 1.0 * stones_light + 0.5 * stones_dark + 0.3 * grain - 0.8 * pores
    nrm = np.concatenate([_height_to_normal(h.astype(float), 1.2), np.ones((n, n, 1))], axis=2)
    return (col * 255 + 0.5).astype(np.uint8), (nrm * 255 + 0.5).astype(np.uint8)


MACRO_CONTRAST = 0.6      # contrasto dei rappezzi e delle macchie a grande scala dell'asfalto
PHOTO_LOW_KEEP = 0.15     # quota delle variazioni lente (nuvole) della foto dell'asfalto


def asphalt_baked(n: int = 2048) -> np.ndarray:
    """Asfalto per lo shader semplice ksPerPixel (quello di tutta la pista): grande scala (rappezzi, crepe,
    sigillature) e grana degli inerti in un'unica texture che copre 8 m (4 mm per pixel). Tono medio 0,30:
    lo shader a dettaglio separato in gioco dava un asfalto quasi bianco."""
    from PIL import Image
    from . import foto_tex
    from scipy.ndimage import gaussian_filter
    macro, _ = asphalt_macro(1024)
    m = np.asarray(Image.fromarray(macro[..., :3]).resize((n, n), Image.BILINEAR), float) / 255
    mm = m.mean(axis=(0, 1))
    m = mm + (m - mm) * MACRO_CONTRAST                       # rappezzi e macchie più tenui
    ph = foto_tex.detail("Asphalt025C", n // 4)
    if ph is not None:
        # grana vera dalla foto (asfalto consumato, 2 m per ripetizione), sopra rappezzi e crepe a grande scala.
        # Le «nuvole» chiare della foto (oltre ~4 cm) restano al 15%: ripetute ogni 2 m si vedevano a macchie
        low = gaussian_filter(ph, 10, mode="wrap")
        ph = (1 + (ph / np.maximum(low, 0.05) - 1) * 1.15) * (1 + (low / low.mean() - 1) * PHOTO_LOW_KEEP)
        d = np.tile(ph, (4, 4))[..., None]
    else:
        det, _ = asphalt_detail(512)
        tile = n // 16                                        # 16 ripetizioni = 50 cm ciascuna
        d = np.asarray(Image.fromarray(det[..., :3]).resize((tile, tile), Image.LANCZOS), float) / 255
        d = np.tile(d, (16, 16, 1))
    rgb = m * d
    rgb = rgb * (0.30 / max(float(rgb.mean()), 1e-6))
    return _rgba(np.clip(rgb, 0, 1))


def pavement(n: int = 512, seed: int = 361) -> np.ndarray:
    """Marciapiede dei paesi: lastre grigie di cemento 40 x 40 cm (5 per lato in 2 m) con fughe scure,
    lastre di tono un poco diverso, macchie d'acqua e sporco."""
    fine = periodic_noise(n, 1.4, seed, 1.0)
    mid = periodic_noise(n, 18, seed + 1)
    stain = periodic_noise(n, 70, seed + 2)
    tiles = 5
    cell = n // tiles
    y, x = np.mgrid[0:n, 0:n]
    rng = np.random.default_rng(seed + 3)
    tone = rng.normal(0, 0.022, (tiles, tiles))[y // cell % tiles, x // cell % tiles]
    v = 0.40 + tone + 0.06 * fine + 0.05 * mid - 0.10 * np.clip(stain - 0.55, 0, 1)
    joint = ((x % cell) < 2) | ((y % cell) < 2)
    v = np.where(joint, v * 0.80, v)
    return _rgba(np.stack([v * 1.00, v * 0.99, v * 0.95], axis=2))


def plinth(n: int = 256, seed: int = 371) -> np.ndarray:
    """Zoccolatura in basso sui muri delle case: intonaco grigio scuro più ruvido, con schizzi di terra e
    umidità che sale dal basso (v = 1 è il fondo)."""
    fine = periodic_noise(n, 1.5, seed, 1.0)
    mid = periodic_noise(n, 16, seed + 1)
    y = np.linspace(0, 1, n)[:, None] * np.ones((1, n))
    damp = np.clip((y - 0.35) / 0.65, 0, 1) * (0.6 + 0.4 * periodic_noise(n, 30, seed + 2))
    v = 0.44 + 0.08 * fine + 0.05 * mid - 0.14 * damp
    return _rgba(np.stack([v * 1.03, v * 1.0, v * 0.94], axis=2))



# ---------------------------------------------------------------------------------------------------
# texture fotografiche (ambientCG, CC0) con ripiego sulle versioni generate se la foto non c'è
# ---------------------------------------------------------------------------------------------------

def _photo(aid: str, size: int, mean, fallback, saturation: float = 1.0):
    from . import foto_tex

    def f():
        c = foto_tex.color(aid, size)
        if c is None:
            return fallback()
        if saturation != 1.0:
            g = c.mean(axis=2, keepdims=True)
            c = g + (c - g) * saturation
        return foto_tex.rgba(foto_tex.match_mean(c, mean))
    return f


def photo_normal(aid: str, size: int = 1024, tile: int = 1):
    """Mappa delle normali della foto (DirectX, come vuole AC); piatta se manca. `tile`: ripetizioni per lato
    (deve combaciare con la texture del colore)."""
    from . import foto_tex

    def f():
        nm = foto_tex._load(aid, "NormalDX", size)
        if nm is None:
            return foto_tex.rgba(np.full((8, 8, 3), (0.5, 0.5, 1.0), np.float32))
        foto_tex.USED.add(aid)
        if tile > 1:
            nm = np.tile(nm, (tile, tile, 1))
        return foto_tex.rgba(nm)
    return f
