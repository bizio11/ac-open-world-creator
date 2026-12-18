"""Texture della scenografia (mesh/scenografia.py): tavolozza di colori, cronometro finto, transenna metallica.

La tavolozza è una griglia 8 × 8 di riquadri a tinta unita (con un filo di grana): ogni faccia dei pupazzi,
delle auto e dei tavolini prende il colore dal centro del suo riquadro. Così tutta la scenografia usa una
sola texture e pochi materiali.
"""
from __future__ import annotations

import numpy as np

from .texture import _rgba, periodic_noise

GRID = 8
CELL = 32

PALETTE = {
    # pelle e capelli
    "pelle1": (0.80, 0.62, 0.50), "pelle2": (0.66, 0.48, 0.36), "pelle3": (0.50, 0.36, 0.27),
    "capelli1": (0.10, 0.08, 0.07), "capelli2": (0.32, 0.22, 0.14), "capelli3": (0.55, 0.52, 0.50),
    # vestiti del pubblico
    "blu": (0.16, 0.24, 0.42), "jeans": (0.24, 0.30, 0.42), "nero": (0.09, 0.09, 0.10),
    "bianco": (0.82, 0.82, 0.80), "rosso": (0.62, 0.12, 0.10), "verde": (0.22, 0.36, 0.22),
    "beige": (0.66, 0.58, 0.44), "grigio": (0.42, 0.42, 0.43), "giallo": (0.84, 0.70, 0.16),
    "azzurro": (0.40, 0.58, 0.76), "marrone": (0.34, 0.24, 0.16), "bordeaux": (0.40, 0.10, 0.14),
    # commissari
    "arancio": (0.92, 0.42, 0.08), "catarifr": (0.78, 0.80, 0.72),
    # bandiere
    "band_gialla": (0.95, 0.82, 0.10), "band_blu": (0.12, 0.30, 0.72), "band_rossa": (0.80, 0.08, 0.07),
    # gomme e attrezzi
    "gomma": (0.085, 0.082, 0.08), "gomma_fianco": (0.15, 0.145, 0.14), "metallo": (0.55, 0.56, 0.57),
    "metallo_scuro": (0.26, 0.27, 0.28), "legno": (0.48, 0.34, 0.22), "tovaglia": (0.80, 0.80, 0.77),
    "plastica_bianca": (0.80, 0.80, 0.77), "plastica_rossa": (0.70, 0.10, 0.08), "telo": (0.80, 0.80, 0.77),
    # auto
    "auto_rossa": (0.62, 0.06, 0.05), "auto_blu": (0.08, 0.18, 0.48), "auto_bianca": (0.86, 0.86, 0.85),
    "auto_nera": (0.05, 0.05, 0.06), "auto_gialla": (0.88, 0.70, 0.06), "auto_argento": (0.62, 0.63, 0.65),
    "auto_verde": (0.08, 0.28, 0.16), "auto_arancio": (0.86, 0.34, 0.05), "vetro": (0.06, 0.08, 0.10),
    "fanale": (0.92, 0.90, 0.82), "stop": (0.60, 0.04, 0.04), "cerchio": (0.48, 0.49, 0.50),
    "numero": (0.95, 0.95, 0.93),
}
NAMES = list(PALETTE)
assert len(NAMES) <= GRID * GRID


DIRT = (0.30, 0.26, 0.20)      # polvere e fango che salgono dal basso
DIRT_MAX = 0.28                 # quanto sporco in fondo alla cella


def uv(name: str, t: float = 0.0) -> tuple[float, float]:
    """Punto del riquadro del colore: t = 0 pulito (in alto nella cella), t = 1 sporco (in basso)."""
    i = NAMES.index(name)
    r, c = divmod(i, GRID)
    return (c + 0.5) / GRID, (r + 0.2 + 0.6 * float(np.clip(t, 0, 1))) / GRID


def atlas() -> np.ndarray:
    n = GRID * CELL
    img = np.zeros((n, n, 3), np.float32)
    grain = periodic_noise(n, 2.0, 77, 1.0)
    for i, name in enumerate(NAMES):
        r, c = divmod(i, GRID)
        img[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL] = PALETTE[name]
    img *= (0.94 + 0.12 * grain)[..., None]
    # usura: dentro ogni riquadro, dall'alto (pulito) al basso (sporco), con chiazze irregolari
    yy = (np.arange(n) % CELL) / CELL
    g = np.clip((yy - 0.2) / 0.6, 0, 1)[:, None] ** 1.3 * (0.7 + 0.6 * periodic_noise(n, 3.0, 78, 1.0))
    g = np.clip(g, 0, 1.2)[..., None] * DIRT_MAX
    img = img * (1 - g) + np.array(DIRT, np.float32) * g * 0.8
    return _rgba(np.clip(img, 0, 1))


def clock(text: str = "0:00.000", w: int = 512, h: int = 192) -> np.ndarray:
    """Tabellone del cronometro: cifre rosse luminose su fondo nero, scritta «TEMPO» in alto."""
    from matplotlib import font_manager
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (w, h), (12, 12, 14))
    dr = ImageDraw.Draw(im)
    dr.rectangle([4, 4, w - 5, h - 5], outline=(70, 70, 74), width=4)
    small = ImageFont.truetype(font_manager.findfont(font_manager.FontProperties(family="DejaVu Sans",
                                                                                  weight="bold")), 26)
    dr.text((w / 2, 26), "TEMPO", font=small, fill=(200, 200, 200), anchor="mm")
    path = font_manager.findfont(font_manager.FontProperties(family="DejaVu Sans Mono", weight="bold"))
    size = 110
    font = ImageFont.truetype(path, size)
    while dr.textlength(text, font=font) > w - 40 and size > 20:
        size -= 4
        font = ImageFont.truetype(path, size)
    dr.text((w / 2, h * 0.60), text, font=font, fill=(255, 40, 20), anchor="mm")
    return _rgba(np.asarray(im).astype(np.float32) / 255)


def crowd_barrier(w: int = 256, h: int = 128) -> np.ndarray:
    """Transenna metallica zincata (2 m × 1 m): telaio in tubo e sbarre verticali, il resto trasparente."""
    rgb = np.zeros((h, w, 3), np.float32) + np.array([0.60, 0.61, 0.62], np.float32)
    a = np.zeros((h, w), np.float32)
    t = 5                                     # tubo del telaio (circa 4 cm)
    a[:t] = a[-t:] = 1
    a[:, :t] = a[:, -t:] = 1
    a[h // 2 - 4:h // 2 + 4] = 0             # (nessuna traversa a metà: come le transenne vere)
    for x in np.arange(t + 10, w - t - 4, 14):
        a[:, x:x + 3] = 1                     # sbarre da 2 cm ogni 11 cm
    # ombreggiatura del tubo (sembra tondo), zinco opaco a chiazze, fango in basso e qualche punto di ruggine
    shade = 0.85 + 0.25 * np.abs(np.sin(np.linspace(0, np.pi * w / 3, w)))[None, :]
    rgb *= shade[..., None] * (0.86 + 0.20 * periodic_noise(w, 6, 91)[:h, :w])[..., None]
    y = np.linspace(0, 1, h)[:, None]
    mud = np.clip((y - 0.6) * 2.2, 0, 1) * (0.5 + 0.5 * periodic_noise(w, 10, 92)[:h, :w])
    rgb = rgb * (1 - 0.45 * mud[..., None]) + np.array([0.33, 0.28, 0.21]) * 0.45 * mud[..., None]
    rust = np.clip((periodic_noise(w, 4, 93)[:h, :w] - 0.78) * 6, 0, 1)
    rgb = rgb * (1 - 0.6 * rust[..., None]) + np.array([0.42, 0.24, 0.12]) * 0.6 * rust[..., None]
    return np.dstack([(np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8), (a * 255).astype(np.uint8)])


# ---------------------------------------------------------------------------
# commissari: sagome disegnate (alfa a soglia) su un piano rivolto verso la strada
# ---------------------------------------------------------------------------
MARSHAL_W, MARSHAL_H = 1.6, 3.2          # metri coperti da una cella (la bandiera sporge di lato)
MARSHAL_CELL = (256, 512)
MARSHAL_VARIANTS = ("gialla_tesa", "rossa_tesa", "senza", "gialla_alzata")
MARSHAL_X = 0.36                          # m: asse del corpo dal bordo sinistro della cella


def _marshal_img(variant: str, seed: int) -> np.ndarray:
    """Commissario di gara visto di fronte: pantaloni scuri, giacca blu, pettorina arancione opaca con due
    fasce catarifrangenti, testa con capelli o berretto; bandiera su asta con il drappo un po' mosso."""
    from PIL import Image, ImageDraw
    from scipy.ndimage import distance_transform_edt, gaussian_filter
    rng = np.random.default_rng(seed)
    S = 2                                              # si disegna al doppio e poi si riduce
    w, h = MARSHAL_CELL[0] * S, MARSHAL_CELL[1] * S
    k = w / MARSHAL_W                                  # pixel per metro
    def P(x, y):                                       # metri (x dal bordo sinistro, y da terra) -> pixel
        return (x * k, h - 4 * S - y * k)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    cx = MARSHAL_X
    sc = rng.uniform(0.96, 1.04)
    def poly(pts, col):
        dr.polygon([P(cx + x * sc, y * sc) for x, y in pts], fill=tuple(int(c * 255) for c in col) + (255,))
    def limb(x0, y0, x1, y1, r, col):
        a, b = np.array(P(cx + x0 * sc, y0 * sc)), np.array(P(cx + x1 * sc, y1 * sc))
        d = b - a
        n = np.array([-d[1], d[0]]) / max(np.hypot(*d), 1e-6) * r * k * sc
        dr.polygon([tuple(a + n), tuple(b + n * 0.85), tuple(b - n * 0.85), tuple(a - n)],
                   fill=tuple(int(c * 255) for c in col) + (255,))
        rr = r * k * sc * 0.85
        dr.ellipse([b[0] - rr, b[1] - rr, b[0] + rr, b[1] + rr], fill=tuple(int(c * 255) for c in col) + (255,))
    trousers = (0.13, 0.14, 0.17) if rng.random() < 0.6 else (0.20, 0.21, 0.22)
    jacket = (0.12, 0.16, 0.26)
    vest = (0.74, 0.38, 0.13)                         # arancione opaco, non «plastica»
    skin = PALETTE[("pelle1", "pelle2", "pelle3")[rng.integers(3)]]
    hair = PALETTE[("capelli1", "capelli2", "capelli3")[rng.integers(3)]]
    # gambe e scarpe (leggermente divaricate)
    for sx in (-1, 1):
        limb(sx * 0.09, 0.86, sx * 0.12, 0.07, 0.075, trousers)
        poly([(sx * 0.12 - 0.07, 0.0), (sx * 0.12 + 0.07, 0.0), (sx * 0.12 + 0.06, 0.08), (sx * 0.12 - 0.06, 0.08)],
             (0.07, 0.07, 0.07))
    # busto con spalle arrotondate
    poly([(-0.17, 0.84), (0.17, 0.84), (0.20, 1.30), (0.18, 1.40), (0.08, 1.45), (-0.08, 1.45), (-0.18, 1.40),
          (-0.20, 1.30)], jacket)
    poly([(-0.16, 0.86), (0.16, 0.86), (0.18, 1.30), (0.10, 1.42), (0.04, 1.30), (-0.04, 1.30), (-0.10, 1.42),
          (-0.18, 1.30)], vest)                       # pettorina con lo scollo a V
    for y0 in (0.98, 1.14):
        poly([(-0.165, y0), (0.168, y0), (0.170, y0 + 0.045), (-0.168, y0 + 0.045)], (0.70, 0.71, 0.66))
    # braccia: sinistra lungo il fianco, destra secondo la variante (la bandiera è a destra)
    limb(-0.19, 1.38, -0.24, 0.95, 0.055, jacket)
    limb(-0.24, 0.95, -0.25, 0.80, 0.045, skin)
    if variant == "senza":
        limb(0.19, 1.38, 0.24, 0.95, 0.055, jacket)
        limb(0.24, 0.95, 0.25, 0.80, 0.045, skin)
        hand = None
    elif variant == "gialla_alzata":
        limb(0.19, 1.38, 0.30, 1.70, 0.055, jacket)
        limb(0.30, 1.70, 0.33, 1.86, 0.045, skin)
        hand = (0.33, 1.86)
    else:
        limb(0.19, 1.38, 0.34, 1.10, 0.055, jacket)
        limb(0.34, 1.10, 0.42, 0.98, 0.045, skin)
        hand = (0.42, 0.98)
    # collo e testa (a volte con il berretto)
    poly([(-0.045, 1.43), (0.045, 1.43), (0.045, 1.52), (-0.045, 1.52)], skin)
    hx, hy = P(cx, 1.62 * sc)
    rx, ry = 0.095 * k * sc, 0.12 * k * sc
    dr.ellipse([hx - rx, hy - ry, hx + rx, hy + ry], fill=tuple(int(c * 255) for c in skin) + (255,))
    if rng.random() < 0.5:
        cap = (0.10, 0.12, 0.20) if rng.random() < 0.5 else vest
        dr.chord([hx - rx * 1.05, hy - ry * 1.15, hx + rx * 1.05, hy + ry * 0.5], 180, 360,
                 fill=tuple(int(c * 255) for c in cap) + (255,))
    else:
        dr.chord([hx - rx * 1.05, hy - ry * 1.12, hx + rx * 1.05, hy + ry * 0.7], 175, 365,
                 fill=tuple(int(c * 255) for c in hair) + (255,))
    # bandiera: asta di legno inclinata e drappo di 60 × 45 cm che ondeggia
    if hand is not None:
        col = PALETTE["band_rossa" if variant.startswith("rossa") else "band_gialla"]
        top = (hand[0] + 0.10, hand[1] + 0.75) if variant == "gialla_alzata" else (hand[0] + 0.18, hand[1] + 0.55)
        bot = (hand[0] - 0.03, hand[1] - 0.10)
        limb(bot[0], bot[1], top[0], top[1], 0.012, (0.42, 0.30, 0.18))
        n = 24
        t = np.linspace(0, 1, n)
        L, Hf = 0.58, 0.44
        wave = 0.035 * np.sin(t * np.pi * 2.2 + rng.uniform(0, 6)) * t
        xs = top[0] + 0.012 + t * L * 0.96
        upper = top[1] + wave - t * 0.05
        lower = upper - Hf * (1 - 0.06 * t)
        pts = [P(cx + (x - 0.0) * sc, y * sc) for x, y in zip(xs, upper)] + \
              [P(cx + x * sc, y * sc) for x, y in zip(xs[::-1], lower[::-1])]
        flag = Image.new("L", (w, h), 0)
        ImageDraw.Draw(flag).polygon(pts, fill=255)
        fm = np.asarray(flag) > 0
        # pieghe del drappo: luce e ombra in verticale
        gx = np.clip((np.arange(w) / k - cx - (top[0] + 0.012)) / L, 0, 1)
        fold = 0.82 + 0.18 * np.cos(gx * np.pi * 4.4 + 1.0)
        arr = np.asarray(im).copy()
        fc = (np.array(col)[None, None, :] * fold[None, :, None] * 255).clip(0, 255)
        arr[..., :3] = np.where(fm[..., None], np.broadcast_to(fc, (h, w, 3)), arr[..., :3])
        arr[..., 3] = np.where(fm, 255, arr[..., 3])
        im = Image.fromarray(arr)
    a = np.asarray(im).astype(np.float32) / 255
    rgb, al = a[..., :3], a[..., 3]
    # volume: bordi della sagoma un po' più scuri, luce dall'alto, grana della stoffa
    d = distance_transform_edt(al > 0.5)
    rgb = rgb * (0.72 + 0.28 * np.clip(d / (0.05 * k), 0, 1))[..., None]
    yy = np.linspace(1.05, 0.85, h)[:, None, None]
    rgb = rgb * yy * (0.94 + 0.10 * gaussian_filter(rng.random((h, w)), 1.5)[..., None])
    out = Image.fromarray((np.dstack([np.clip(rgb, 0, 1), al]) * 255 + 0.5).astype(np.uint8))
    out = np.asarray(out.resize(MARSHAL_CELL, Image.LANCZOS)).copy()
    out[..., 3] = np.where(out[..., 3] > 110, 255, 0)
    return out


def marshals() -> np.ndarray:
    """Atlante dei commissari (una cella per variante, affiancate)."""
    return np.concatenate([_marshal_img(v, 500 + i) for i, v in enumerate(MARSHAL_VARIANTS)], axis=1)


def marshal_uv(variant: str) -> tuple[float, float]:
    i = MARSHAL_VARIANTS.index(variant)
    n = len(MARSHAL_VARIANTS)
    e = 1.5 / (n * MARSHAL_CELL[0])
    return i / n + e, (i + 1) / n - e
