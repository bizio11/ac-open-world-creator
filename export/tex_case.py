"""Texture procedurali per gli edifici dei paesi dell'entroterra siciliano.

Atlante delle facciate (1024 x 1024, 4 x 4 celle): ogni cella è un modulo largo BAY (3,5 m) e alto un
piano (3,2 m). La geometria degli edifici (mesh/edifici.py) assegna a ogni campata di ogni piano una cella:
così ogni casa ha la sua combinazione di finestre, balconi, porte e garage, invece di un unico motivo.

Celle:
  0 finestra, persiane aperte      1 finestra, persiane chiuse     2 porta-finestra (balcone), persiane
  3 finestra con tapparella        4 muro pieno                    5 finestrella (bagno)
  6 porta-finestra con tapparella  7 finestra con grata (piano terra)
  8 portone in legno               9 saracinesca del garage        10 vetrina / negozio
  11 finestra piano terra con grata e persiane
  12 piano non finito: telaio in cemento e forati     13 non finito con vano finestra
  14 zoccolo (base dell'edificio)  15 cornicione e parapetto (quarto superiore)
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw

from .texture import _rgba, periodic_noise

N = 256              # pixel per cella
BAY, FLOOR = 3.5, 3.2
SX, SY = N / BAY, N / FLOOR

# (nome, intonaco, persiane, tipo di superficie)
STYLES = [
    ("beige", (0.84, 0.77, 0.63), (0.22, 0.34, 0.24), "intonaco"),
    ("ocra", (0.83, 0.65, 0.42), (0.36, 0.24, 0.15), "intonaco"),
    ("crema", (0.90, 0.86, 0.76), (0.30, 0.42, 0.30), "intonaco"),
    ("giallo", (0.88, 0.76, 0.50), (0.42, 0.28, 0.17), "intonaco"),
    ("rosa", (0.86, 0.71, 0.63), (0.86, 0.85, 0.80), "intonaco"),
    ("grigio", (0.76, 0.75, 0.72), (0.20, 0.28, 0.26), "intonaco"),
    ("bianco", (0.93, 0.92, 0.88), (0.40, 0.27, 0.17), "intonaco"),
    ("tufo", (0.78, 0.67, 0.49), (0.36, 0.24, 0.15), "conci"),
]
STYLE_WEIGHTS = (0.18, 0.15, 0.15, 0.10, 0.07, 0.10, 0.13, 0.12)


def _m(x, y):
    """metri (dal bordo sinistro, dall'alto della cella) -> pixel"""
    return x * SX, y * SY


def _rect(d: ImageDraw.ImageDraw, x0, y0, x1, y1, col):
    a, b = _m(x0, y0)
    c, e = _m(x1, y1)
    d.rectangle([a, b, c - 1, e - 1], fill=tuple(int(255 * v) for v in col))


def _crop(arr, seed, n=N):
    rng = np.random.default_rng(seed)
    h, w = arr.shape[:2]
    y, x = int(rng.integers(0, max(1, h - n))), int(rng.integers(0, max(1, w - n)))
    out = arr[y:y + n, x:x + n]
    return out if out.shape[:2] == (n, n) else None


def _plaster_photo(seed):
    """Grana dell'intonaco dalla foto Plaster003 (ambientCG, CC0), media 1, un ritaglio diverso per cella."""
    from . import foto_tex
    d = foto_tex.detail("Plaster003", 192)          # la foto copre circa 2,6 m: grana alla scala vera
    if d is None:
        return None
    c = _crop(np.tile(d, (2, 2)), seed)
    return None if c is None else 1 + (c - 1) * 1.25


def _old_plaster(seed):
    """(colore, maschera) dell'intonaco scrostato (PaintedPlaster016) su alcune celle, ai bordi bassi."""
    from . import foto_tex
    rng = np.random.default_rng(seed + 77)
    if rng.random() > 0.25:
        return None
    c = foto_tex.color("PaintedPlaster016", 384)
    if c is None:
        return None
    c = _crop(c, seed + 5)
    if c is None:
        return None
    g = c.mean(axis=2, keepdims=True)
    c = foto_tex.match_mean(g + (c - g) * 0.7, (0.62, 0.58, 0.50))
    m = periodic_noise(N, 40, seed + 9)
    y = np.linspace(0, 1, N)[:, None] * np.ones((1, N))
    mask = np.clip((m + 0.35 * y - 0.78) / 0.12, 0, 1)
    return c, mask


def _wall(base, kind: str, seed: int) -> np.ndarray:
    """Superficie di base della cella: intonaco con macchie e sporco, oppure conci di tufo."""
    big = periodic_noise(N, 70, seed)
    mid = periodic_noise(N, 14, seed + 1)
    fine = periodic_noise(N, 1.3, seed + 2, 1.0)
    v = 0.90 + 0.09 * big + 0.04 * mid + 0.07 * fine
    ph = _plaster_photo(seed)
    if ph is not None and kind != "conci":
        # intonaco vero dalla foto (grana, rappezzi, toni non uniformi) al posto del rumore generato
        v = (0.94 + 0.06 * big) * ph
    rgb = np.asarray(base)[None, None, :] * v[..., None]
    if ph is not None and kind != "conci":
        old = _old_plaster(seed)
        if old is not None:
            # intonaco vecchio scrostato a chiazze (foto): su circa una cella su quattro
            rgb = rgb * (1 - old[1][..., None]) + old[0] * old[1][..., None]
    if kind == "conci":
        rows = 8
        y = np.arange(N)[:, None] * np.ones((1, N))
        x = np.ones((N, 1)) * np.arange(N)[None, :]
        row = (y // (N / rows)).astype(int)
        offs = (row % 2) * (N / 6)
        col = ((x + offs) // (N / 3)).astype(int)
        rng = np.random.default_rng(seed)
        tint = rng.uniform(0.88, 1.08, size=(rows + 1, 5))[row, col % 5]
        joint = ((y % (N / rows)) < 2.5) | (((x + offs) % (N / 3)) < 2.5)
        rgb = rgb * tint[..., None]
        rgb = np.where(joint[..., None], np.asarray(base) * 0.72, rgb)
    return rgb


def _streaks(rgb, x0, x1, y0, seed, strength=0.10):
    """Colature di sporco sotto davanzali e cornici."""
    h = rgb.shape[0]
    n = periodic_noise(N, 3, seed, 1.0)
    a, _ = _m(x0, 0)
    b, _ = _m(x1, 0)
    yy = int(y0 * SY)
    if yy >= h:
        return rgb
    a, b = int(a), int(b)
    fade = np.linspace(1, 0, h - yy)[:, None] ** 1.5
    mask = fade * (0.5 + 0.5 * n[yy:, a:b])
    rgb[yy:, a:b] *= (1 - strength * mask)[..., None]
    return rgb


def _shutter(w_px, h_px, col, seed, slats=True):
    """Anta di persiana: legno verniciato a lamelle orizzontali, un po' scolorito."""
    rng = np.random.default_rng(seed)
    y = np.arange(h_px)[:, None] * np.ones((1, w_px))
    lam = ((y % 6) < 2).astype(float) if slats else np.zeros((h_px, w_px))
    fade = 0.92 + 0.08 * rng.random()
    rgb = np.asarray(col)[None, None, :] * fade * (1 - 0.28 * lam)[..., None]
    rgb[:2, :] *= 0.6
    rgb[-2:, :] *= 0.6
    rgb[:, :2] *= 0.7
    rgb[:, -2:] *= 0.7
    return rgb


def _glass(w_px, h_px, seed):
    """Vetro scuro con riflesso del cielo e tenda chiara a volte."""
    rng = np.random.default_rng(seed)
    y = np.linspace(0, 1, h_px)[:, None] * np.ones((1, w_px))
    x = np.ones((h_px, 1)) * np.linspace(0, 1, w_px)[None, :]
    # vetro scuro (stanza dietro) con un riflesso del cielo in alto, non più grigio chiaro uniforme
    refl = np.clip(1 - y * 1.6, 0, 1) * (0.6 + 0.4 * rng.random())
    sky = np.stack([0.05 + 0.13 * refl, 0.06 + 0.15 * refl, 0.08 + 0.18 * refl], axis=2)
    if rng.random() < 0.4:   # tenda
        sky = sky * 0.75 + 0.25 * np.array([0.72, 0.70, 0.64])
    # traversa centrale e infissi
    sky[:, w_px // 2 - 1:w_px // 2 + 1] = (0.70, 0.69, 0.65)
    sky[h_px // 3:h_px // 3 + 2, :] = (0.70, 0.69, 0.65)
    # ombra della spalletta: il vano è profondo, la luce viene dall'alto (in alto e a sinistra più scuro)
    sh = np.clip(1 - y / 0.22, 0, 1) * 0.55 + np.clip(1 - x / 0.10, 0, 1) * 0.35
    return sky * (1 - np.clip(sh, 0, 0.7))[..., None]


def _put(rgb, arr, x0, y0):
    a, b = int(round(x0 * SX)), int(round(y0 * SY))
    h, w = arr.shape[:2]
    rgb[b:b + h, a:a + w] = arr[:max(0, min(h, N - b)), :max(0, min(w, N - a))]


def _window(rgb, base, shut, seed, x0, y0, w, h, mode):
    """mode: aperte | chiuse | tapparella | grata"""
    # cornice in pietra / intonaco chiaro
    fr = 0.12
    pad = np.ones((int((h + 2 * fr) * SY), int((w + 2 * fr) * SX), 3)) * (np.asarray(base) * 1.06).clip(0, 1)
    _put(rgb, pad, x0 - fr, y0 - fr)
    wp, hp = int(w * SX), int(h * SY)
    g = _glass(wp, hp, seed)
    if mode == "tapparella":
        k = int(hp * np.random.default_rng(seed).uniform(0.35, 0.85))
        y = np.arange(k)[:, None] * np.ones((1, wp))
        tc = np.array([0.80, 0.78, 0.72]) if seed % 2 else np.array([0.70, 0.66, 0.58])
        g[:k] = tc * (1 - 0.18 * ((y % 5) < 1))[..., None]
        _put(rgb, np.ones((int(0.18 * SY), wp + 6, 3)) * tc * 0.9, x0 - 3 / SX, y0 - 0.18)
    _put(rgb, g, x0, y0)
    if mode == "chiuse":
        lw = wp // 2
        _put(rgb, _shutter(lw, hp, shut, seed), x0, y0)
        _put(rgb, _shutter(wp - lw, hp, shut, seed + 1), x0 + lw / SX, y0)
    elif mode == "aperte":
        lw = wp // 2
        _put(rgb, _shutter(lw, hp, shut, seed), x0 - w / 2 - 0.02, y0)
        _put(rgb, _shutter(lw, hp, shut, seed + 1), x0 + w + 0.02, y0)
    elif mode == "grata":
        a, b = int(x0 * SX), int(y0 * SY)
        sub = rgb[b:b + hp, a:a + wp]
        sub[:, ::9] = (0.12, 0.12, 0.12)
        sub[::12, :] = (0.12, 0.12, 0.12)
    # davanzale in marmo
    sill = np.ones((int(0.07 * SY) + 1, int((w + 0.3) * SX), 3)) * np.array([0.86, 0.85, 0.82])
    _put(rgb, sill, x0 - 0.15, y0 + h)
    _put(rgb, sill * 0.55, x0 - 0.15, y0 + h + 0.07)
    _streaks(rgb, x0 - 0.1, x0 + w + 0.1, y0 + h + 0.1, seed + 7, 0.12)


def _cell(idx: int, base, shut, kind: str, seed: int) -> np.ndarray:
    rgb = _wall(base, kind, seed)
    W = BAY
    if idx in (0, 1, 3):
        mode = {0: "aperte", 1: "chiuse", 3: "tapparella"}[idx]
        _window(rgb, base, shut, seed, (W - 1.1) / 2, 0.80, 1.1, 1.45, mode)
    elif idx in (2, 6):
        mode = "chiuse" if idx == 2 else "tapparella"
        _window(rgb, base, shut, seed, (W - 1.2) / 2, 0.75, 1.2, 2.45, mode)
    elif idx == 5:
        _window(rgb, base, shut, seed, (W - 0.6) / 2, 1.0, 0.6, 0.6, "grata")
    elif idx == 7:
        _window(rgb, base, shut, seed, (W - 1.0) / 2, 1.0, 1.0, 1.2, "grata")
    elif idx == 11:
        _window(rgb, base, shut, seed, (W - 1.0) / 2, 0.9, 1.0, 1.35, "chiuse")
        a, b = int((W - 1.0) / 2 * SX), int(0.9 * SY)
        rgb[b:b + int(1.35 * SY), a:a + int(SX)][:, ::10] = (0.1, 0.1, 0.1)
    elif idx == 8:   # portone in legno con cornice in pietra
        x0, w, y0 = (W - 1.3) / 2, 1.3, 0.55
        frame = np.ones((int((FLOOR - y0 + 0.2) * SY), int((w + 0.36) * SX), 3)) * np.array([0.80, 0.76, 0.66])
        _put(rgb, frame, x0 - 0.18, y0 - 0.18)
        wp, hp = int(w * SX), int((FLOOR - y0) * SY)
        y = np.arange(hp)[:, None] * np.ones((1, wp))
        x = np.ones((hp, 1)) * np.arange(wp)[None, :]
        wood = np.array([0.30, 0.19, 0.11]) * (0.85 + 0.15 * periodic_noise(N, 2, seed)[:hp, :wp])[..., None]
        panel = ((x % (wp // 2)) < 4) | ((y % (hp // 3)) < 4)
        wood[panel] *= 0.7
        wood[:, wp // 2 - 1:wp // 2 + 1] = (0.12, 0.08, 0.05)
        _put(rgb, wood, x0, y0)
    elif idx in (9, 10):   # saracinesca del garage / negozio
        x0, w, y0 = 0.35, W - 0.7, 0.55
        wp, hp = int(w * SX), int((FLOOR - y0) * SY)
        y = np.arange(hp)[:, None] * np.ones((1, wp))
        if idx == 9:
            met = np.array([0.62, 0.62, 0.60]) * (0.9 + 0.1 * periodic_noise(N, 20, seed)[:hp, :wp])[..., None]
            met *= (1 - 0.25 * ((y % 7) < 2))[..., None]
            rust = periodic_noise(N, 6, seed + 3)[:hp, :wp] > 0.8
            met[rust] = met[rust] * 0.6 + np.array([0.45, 0.25, 0.12]) * 0.4
            _put(rgb, met, x0, y0)
        else:
            sign = np.ones((int(0.45 * SY), wp, 3)) * np.array([0.25, 0.32, 0.45])
            _put(rgb, sign, x0, y0)
            g = _glass(wp, hp - sign.shape[0], seed)
            g[:, ::max(1, wp // 3)] = (0.78, 0.78, 0.76)
            _put(rgb, g, x0, y0 + 0.45)
    elif idx in (12, 13):   # non finito: forati e telaio in cemento
        y = np.arange(N)[:, None] * np.ones((1, N))
        x = np.ones((N, 1)) * np.arange(N)[None, :]
        bw, bh = 0.30 * SX, 0.25 * SY
        off = ((y // bh) % 2) * bw / 2
        mort = ((y % bh) < 3) | (((x + off) % bw) < 3)
        rng = np.random.default_rng(seed)
        tint = rng.uniform(0.85, 1.1, size=(40, 40))[(y // bh).astype(int) % 40, ((x + off) // bw).astype(int) % 40]
        brick = np.array([0.70, 0.47, 0.37])[None, None, :] * tint[..., None]
        brick = np.where(mort[..., None], np.array([0.62, 0.60, 0.56]), brick)
        conc = np.array([0.62, 0.61, 0.58])
        brick[:int(0.30 * SY)] = conc * (0.9 + 0.1 * periodic_noise(N, 8, seed)[:int(0.30 * SY), :, None])
        brick[:, :int(0.3 * SX)] = conc
        brick[:, -int(0.3 * SX):] = conc
        if idx == 13:
            a, b = int((W - 1.1) / 2 * SX), int(0.8 * SY)
            brick[b:b + int(1.45 * SY), a:a + int(1.1 * SX)] = (0.10, 0.09, 0.08)
        rgb = brick
    elif idx == 14:   # zoccolo: pietra/intonaco più scuro con umidità di risalita
        t = np.linspace(0, 1, N)[:, None, None]
        rgb = rgb * (1 - 0.18 * t)
        rgb[int(0.55 * N):] *= 0.82
    elif idx == 15:   # cornicione (in alto) e parapetto
        top = int(0.25 * N)
        rgb[:top] = rgb[:top] * 1.02
        rgb[int(0.02 * N):int(0.05 * N)] = np.asarray(base) * 1.08
        rgb[int(0.05 * N):int(0.07 * N)] = np.asarray(base) * 0.65
        rgb[top - 6:top] = np.asarray(base) * 1.06
        rgb[top:top + 5] = np.asarray(base) * 0.6
        _streaks(rgb, 0, BAY, 0.85, seed + 11, 0.08)
    # sporco generale verso il basso (piano terra)
    if idx in (7, 8, 9, 10, 11, 14):
        t = np.linspace(0, 1, N)[:, None, None]
        rgb = rgb * (1 - 0.10 * t ** 3)
    return rgb.clip(0, 1)


def weathered(base) -> tuple:
    """Colore dell'intonaco come appare dopo anni di sole (meno saturo, un po' più scuro): i colori puliti
    delle prime versioni davano un aspetto da cartone animato."""
    b = np.asarray(base, float)
    lum = float(b @ np.array([0.2126, 0.7152, 0.0722]))
    return tuple((lum + (b - lum) * 0.70) * 0.92)


def _weathering(img: np.ndarray, seed: int) -> np.ndarray:
    """Invecchiamento su tutta la cella: chiazze di umidità grigio-verdi, intonaco scolorito a macchie,
    colature verticali, polvere verso il basso. Uguale per tutte le celle di una riga (continuità)."""
    h, w = img.shape[:2]
    n = max(h, w)
    blot = periodic_noise(n, 90, seed)[:h, :w]
    fade = periodic_noise(n, 40, seed + 1)[:h, :w]
    streak_x = periodic_noise(n, 6, seed + 2)[0, :w]
    streaks = np.clip((streak_x - 0.62) * 4, 0, 1)[None, :] * np.linspace(0.3, 1.0, h)[:, None]
    damp = np.clip((blot - 0.62) * 3, 0, 1)
    grey = np.array([0.50, 0.50, 0.45])
    out = img * (1 - 0.30 * damp[..., None]) + grey * (0.30 * damp[..., None])
    out = out * (0.93 + 0.10 * fade[..., None]) * (1 - 0.10 * streaks[..., None])
    return out


def facade_atlas(style: int) -> np.ndarray:
    name, base, shut, kind = STYLES[style]
    base = weathered(base)
    out = np.zeros((4 * N, 4 * N, 3))
    for idx in range(16):
        r, c = divmod(idx, 4)
        cell = _cell(idx, base, shut, kind, 1000 * style + 17 * idx + 3)
        out[r * N:(r + 1) * N, c * N:(c + 1) * N] = _weathering(cell, 77 + 13 * style + idx)
    return _rgba(np.clip(out, 0, 1))


def cell_uv(idx: int) -> tuple[float, float, float, float]:
    """(u0, v0, u1, v1) della cella, con un piccolo margine contro le sbavature delle mipmap."""
    r, c = divmod(idx, 4)
    e = 2.0 / (4 * N)
    return c / 4 + e, r / 4 + e, (c + 1) / 4 - e, (r + 1) / 4 - e


def roof_tiles(n: int = 512, seed: int = 201) -> np.ndarray:
    """Coppi siciliani: canali verticali con ombreggiatura cilindrica, file sovrapposte, coppi più scuri
    o anneriti qua e là. La texture copre 2 m x 2 m (u lungo la gronda, v lungo la falda)."""
    cols, rows = 13, 5
    y = np.arange(n)[:, None] * np.ones((1, n))
    x = np.ones((n, 1)) * np.arange(n)[None, :]
    cw, rh = n / cols, n / rows
    row = (y // rh).astype(int)
    col = ((x + (row % 2) * cw * 0.15) // cw).astype(int)
    fx = ((x + (row % 2) * cw * 0.15) % cw) / cw
    fy = (y % rh) / rh
    shade = 0.55 + 0.45 * np.sin(np.pi * fx)        # forma del coppo
    over = 1 - 0.35 * np.clip((fy - 0.85) / 0.15, 0, 1)   # ombra della fila sopra
    rng = np.random.default_rng(seed)
    tint = rng.uniform(0.80, 1.10, size=(rows + 1, cols + 2))[row % (rows + 1), col % (cols + 2)]
    dark = rng.random(size=(rows + 1, cols + 2))[row % (rows + 1), col % (cols + 2)] < 0.10
    base = np.array([0.60, 0.40, 0.29])
    rgb = base[None, None, :] * (shade * over * tint)[..., None]
    rgb[dark] *= 0.65
    # invecchiamento: chiazze grigie di licheni e sporco
    age = np.clip(periodic_noise(n, 40, seed + 1) * 1.8 - 0.8, 0, 1)
    spots = periodic_noise(n, 3, seed + 3, 1.0) > 0.7
    grey = np.array([0.52, 0.50, 0.44])
    rgb = rgb * (1 - 0.45 * age[..., None]) + grey * (0.45 * age[..., None])
    rgb[spots] = rgb[spots] * 0.75 + grey * 0.25
    fine = periodic_noise(n, 1.3, seed + 2, 1.0)
    return _rgba(rgb * (0.9 + 0.15 * fine[..., None]))


def terrace(n: int = 512, seed: int = 211) -> np.ndarray:
    """Terrazza: guaina grigia o mattonelle in cotto chiaro, con macchie."""
    big = periodic_noise(n, 60, seed)
    fine = periodic_noise(n, 1.3, seed + 1, 1.0)
    y = np.arange(n)[:, None] * np.ones((1, n))
    x = np.ones((n, 1)) * np.arange(n)[None, :]
    grout = ((x % 32) < 1.5) | ((y % 32) < 1.5)
    rgb = np.array([0.70, 0.62, 0.56])[None, None, :] * (0.88 + 0.1 * big + 0.08 * fine)[..., None]
    rgb[grout] *= 0.8
    return _rgba(rgb)


def railing(w: int = 256, h: int = 128) -> np.ndarray:
    """Ringhiera in ferro (con trasparenza): 2 m x 1 m."""
    a = np.zeros((h, w, 4))
    col = np.array([0.10, 0.10, 0.10, 1.0])
    a[0:6] = col
    a[h - 8:h - 3] = col
    a[:, ::16] = col
    a[:, 1::16] = col
    a[:, 2::16] = col
    a[30:33] = col
    return (a * 255).astype(np.uint8)


def stones(n: int, count: int, seed: int, base, mortar, flat: float = 1.6,
           mortar_w: float = 0.06, var: float = 0.18) -> np.ndarray:
    """Muratura a pietrame (ripetibile): celle di Voronoi periodiche, schiacciate in orizzontale, con
    malta fra le pietre, colore variabile per pietra e ombreggiatura ai bordi."""
    from scipy.spatial import cKDTree
    rng = np.random.default_rng(seed)
    p = rng.random((count, 2)) * n
    tiles = np.vstack([p + [dx * n, dy * n] for dx in (-1, 0, 1) for dy in (-1, 0, 1)])
    scale = np.array([1.0, flat])                       # pietre più larghe che alte
    tree = cKDTree(tiles * scale)
    yy, xx = np.mgrid[0:n, 0:n]
    q = np.column_stack([xx.ravel(), yy.ravel()]).astype(float) * scale
    d, i = tree.query(q, k=2)
    edge = (d[:, 1] - d[:, 0]) / (n / np.sqrt(count))   # distanza normalizzata dal bordo della pietra
    owner = i[:, 0] % count
    tint = rng.uniform(1 - var, 1 + var, size=count)[owner]
    warm = rng.uniform(-0.025, 0.025, size=count)[owner]          # pietre un po' più calde o più fredde
    hue = np.column_stack([warm, warm * 0.4, -warm])
    sh = np.clip(edge / 0.35, 0, 1) ** 0.5             # bordi delle pietre più scuri (rilievo)
    rgb = (np.asarray(base)[None, :] + hue) * (tint * (0.72 + 0.28 * sh))[:, None]
    rgb = np.where((edge < mortar_w)[:, None], np.asarray(mortar)[None, :], rgb)
    rgb = rgb.reshape(n, n, 3)
    fine = periodic_noise(n, 1.4, seed + 1, 1.0)
    big = periodic_noise(n, n / 4, seed + 2)
    return rgb * (0.88 + 0.16 * fine[..., None]) * (0.88 + 0.16 * big[..., None])


def castle_stone(n: int = 512, seed: int = 221) -> np.ndarray:
    """Muratura medievale del castello: pietrame di calcare grigio-giallo con malta chiara, colature scure."""
    rgb = stones(n, 160, seed, (0.70, 0.64, 0.52), (0.60, 0.57, 0.50), flat=1.5)
    streak = periodic_noise(n, 6, seed + 5, 1.0)
    col = np.clip(periodic_noise(n, 40, seed + 6) * 1.6 - 0.7, 0, 1)
    rgb *= (1 - 0.18 * (col * (0.6 + 0.4 * streak)))[..., None]
    return _rgba(rgb)


def dry_stone(n: int = 512, seed: int = 231) -> np.ndarray:
    """Muretto a secco: pietre chiare senza malta (fessure scure)."""
    return _rgba(stones(n, 90, seed, (0.72, 0.68, 0.60), (0.22, 0.20, 0.17), flat=1.3, mortar_w=0.05, var=0.22))


def cistern(color=(0.93, 0.93, 0.90), n: int = 64) -> np.ndarray:
    v = 0.9 + 0.1 * periodic_noise(n, 8, 5)
    rgb = np.asarray(color)[None, None, :] * v[..., None]
    rgb[::16] *= 0.85
    return _rgba(rgb)
