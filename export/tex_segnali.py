"""Cartelli stradali disegnati dal programma (nessuna immagine esterna), in un atlante 8 × 4 con alfa.

Forme e colori del Codice della strada italiano, senza i pittogrammi dettagliati: stop, dare precedenza,
divieti, limiti di velocità, obblighi (frecce), pericoli (triangolo con il punto esclamativo o la curva),
passaggio pedonale, parcheggio e cartello blu generico. Le ultime celle sono i retri grigi di ogni forma.
Vernice un po' sbiadita e sporca: niente colori puri.
"""
from __future__ import annotations

import numpy as np

CELL = 128
GRID = (8, 4)                  # colonne, righe

# nome -> forma
SIGNS = {
    "stop": "ottagono", "dare_precedenza": "triangolo_giu", "divieto_accesso": "tondo", "divieto": "tondo",
    "limite_30": "tondo", "limite_40": "tondo", "limite_50": "tondo", "limite_60": "tondo",
    "limite_70": "tondo", "limite_90": "tondo", "obbligo_dritto": "tondo", "obbligo_destra": "tondo",
    "obbligo_sinistra": "tondo", "pericolo": "triangolo", "curva_destra": "triangolo",
    "curva_sinistra": "triangolo", "pedonale": "quadrato", "parcheggio": "quadrato", "info": "rettangolo",
    "incrocio": "triangolo",                                   # intersezione con diritto di precedenza
    "chevron_destra": "pannello", "chevron_sinistra": "pannello",   # delineatori modulari di curva
}
SHAPES = ("tondo", "triangolo", "triangolo_giu", "ottagono", "quadrato", "rettangolo", "pannello")
NAMES = list(SIGNS) + [f"retro_{s}" for s in SHAPES]
assert len(NAMES) <= GRID[0] * GRID[1]
# lato in metri coperto dalla cella quadrata, per forma
SIZE_M = {"tondo": 0.64, "triangolo": 0.96, "triangolo_giu": 0.96, "ottagono": 0.64, "quadrato": 0.64,
          "rettangolo": 0.96, "pannello": 0.80}
SPEEDS = (30, 40, 50, 60, 70, 90)

RED = (176, 32, 30)
BLUE = (22, 66, 140)
WHITE = (222, 222, 214)
BLACK = (28, 28, 28)
GREY = (120, 122, 124)


def _shape_pts(shape: str, c: float, r: float) -> list:
    if shape == "tondo":
        return []
    if shape == "triangolo":
        return [(c, c - r), (c + r * 0.98, c + r * 0.72), (c - r * 0.98, c + r * 0.72)]
    if shape == "triangolo_giu":
        return [(c, c + r), (c + r * 0.98, c - r * 0.72), (c - r * 0.98, c - r * 0.72)]
    if shape == "ottagono":
        a = np.deg2rad(22.5 + 45 * np.arange(8))
        return [(c + r * np.cos(t), c + r * np.sin(t)) for t in a]
    if shape == "quadrato":
        return [(c - r * 0.92, c - r * 0.92), (c + r * 0.92, c - r * 0.92), (c + r * 0.92, c + r * 0.92),
                (c - r * 0.92, c + r * 0.92)]
    if shape == "pannello":                                  # 60 × 75 cm in una cella di 80 cm
        return [(c - r * 0.75, c - r * 0.94), (c + r * 0.75, c - r * 0.94), (c + r * 0.75, c + r * 0.94),
                (c - r * 0.75, c + r * 0.94)]
    return [(c - r * 0.95, c - r * 0.62), (c + r * 0.95, c - r * 0.62), (c + r * 0.95, c + r * 0.62),
            (c - r * 0.95, c + r * 0.62)]


def _fill(dr, shape, c, r, col):
    if shape == "tondo":
        dr.ellipse([c - r, c - r, c + r, c + r], fill=col)
    else:
        dr.polygon(_shape_pts(shape, c, r), fill=col)


def _font(size: int):
    from matplotlib import font_manager
    from PIL import ImageFont
    path = font_manager.findfont(font_manager.FontProperties(family="DejaVu Sans", weight="bold"))
    return ImageFont.truetype(path, size)


def _arrow(dr, c, s, ang, col):
    """Freccia bianca larga s, ruotata di ang gradi (0 = in su)."""
    pts = np.array([(-0.18, 0.55), (0.18, 0.55), (0.18, -0.05), (0.42, -0.05), (0, -0.60), (-0.42, -0.05),
                    (-0.18, -0.05)]) * s
    t = np.deg2rad(ang)
    R = np.array([[np.cos(t), -np.sin(t)], [np.sin(t), np.cos(t)]])
    dr.polygon([tuple(c + R @ p) for p in pts], fill=col)


def sign(name: str, n: int = CELL * 2) -> np.ndarray:
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    c, r = n / 2, n / 2 - 3
    if name.startswith("retro_"):
        _fill(dr, name[6:], c, r, GREY + (255,))
        return np.asarray(im)
    shape = SIGNS[name]
    if name.startswith("chevron"):
        # pannello bianco con la punta di freccia nera verso dove gira la curva
        _fill(dr, shape, c, r, WHITE + (255,))
        sx = 1 if name.endswith("destra") else -1
        a, b = r * 0.45, r * 0.62
        pts = [(c - sx * a * 0.9, c - b), (c - sx * a * 0.9 + sx * r * 0.34, c - b), (c + sx * a, c),
               (c - sx * a * 0.9 + sx * r * 0.34, c + b), (c - sx * a * 0.9, c + b), (c + sx * a * 0.25, c)]
        dr.polygon(pts, fill=BLACK)
        return np.asarray(im)
    if name == "stop":
        _fill(dr, shape, c, r, WHITE + (255,))
        _fill(dr, shape, c, r * 0.92, RED + (255,))
        dr.text((c, c), "STOP", font=_font(int(n * 0.24)), fill=WHITE, anchor="mm")
    elif shape in ("triangolo", "triangolo_giu"):
        _fill(dr, shape, c, r, RED + (255,))
        _fill(dr, shape, c + 0, r * 0.68, WHITE + (255,))
        if name == "pericolo":
            dr.text((c, c + r * 0.12), "!", font=_font(int(n * 0.36)), fill=BLACK, anchor="mm")
        elif name == "incrocio":
            dr.rectangle([c - n * 0.035, c - r * 0.42, c + n * 0.035, c + r * 0.52], fill=BLACK)
            dr.rectangle([c - r * 0.36, c + r * 0.04 - n * 0.02, c + r * 0.36, c + r * 0.04 + n * 0.02], fill=BLACK)
        elif name.startswith("curva"):
            sx = 1 if name.endswith("destra") else -1
            pts = [(c - sx * n * 0.10, c + r * 0.45), (c - sx * n * 0.10, c), (c + sx * n * 0.08, c - r * 0.18)]
            dr.line(pts, fill=BLACK, width=int(n * 0.06), joint="curve")
            tip = np.array(pts[-1])
            dr.polygon([tuple(tip + np.array([sx * n * 0.07, -n * 0.06])), tuple(tip + np.array([-sx * n * 0.04, -n * 0.08])),
                        tuple(tip + np.array([sx * n * 0.03, n * 0.04]))], fill=BLACK)
    elif name == "divieto_accesso":
        _fill(dr, shape, c, r, RED + (255,))
        dr.rectangle([c - r * 0.68, c - r * 0.17, c + r * 0.68, c + r * 0.17], fill=WHITE)
    elif name == "divieto" or name.startswith("limite"):
        _fill(dr, shape, c, r, RED + (255,))
        _fill(dr, shape, c, r * 0.78, WHITE + (255,))
        if name.startswith("limite"):
            dr.text((c, c), name.split("_")[1], font=_font(int(n * 0.36)), fill=BLACK, anchor="mm")
    elif name.startswith("obbligo"):
        _fill(dr, shape, c, r, WHITE + (255,))
        _fill(dr, shape, c, r * 0.94, BLUE + (255,))
        ang = {"obbligo_dritto": 0, "obbligo_destra": 135, "obbligo_sinistra": -135}[name]
        _arrow(dr, np.array([c, c]), r * 1.2, ang, WHITE)
    else:                                                   # cartelli blu quadrati e rettangolari
        _fill(dr, shape, c, r, WHITE + (255,))
        _fill(dr, shape, c, r * 0.93, BLUE + (255,))
        if name == "parcheggio":
            dr.text((c, c), "P", font=_font(int(n * 0.55)), fill=WHITE, anchor="mm")
        elif name == "pedonale":
            dr.polygon(_shape_pts("triangolo", c, r * 0.62), fill=WHITE)
            dr.ellipse([c - n * 0.05, c - r * 0.25, c + n * 0.05, c - r * 0.25 + n * 0.10], fill=BLACK)
            dr.line([(c, c - r * 0.1), (c - n * 0.06, c + r * 0.3)], fill=BLACK, width=int(n * 0.04))
            dr.line([(c, c - r * 0.1), (c + n * 0.07, c + r * 0.3)], fill=BLACK, width=int(n * 0.04))
        else:
            for k in range(3):
                y = c - r * 0.3 + k * r * 0.3
                dr.rectangle([c - r * 0.7, y - n * 0.02, c + r * (0.7 - 0.25 * k), y + n * 0.02], fill=WHITE)
    return np.asarray(im)


def atlas() -> np.ndarray:
    from PIL import Image
    from scipy.ndimage import gaussian_filter

    from .texture import periodic_noise
    W, H = GRID[0] * CELL, GRID[1] * CELL
    out = np.zeros((H, W, 4), np.uint8)
    for i, name in enumerate(NAMES):
        r, c = divmod(i, GRID[0])
        img = Image.fromarray(sign(name)).resize((CELL, CELL), Image.LANCZOS)
        out[r * CELL:(r + 1) * CELL, c * CELL:(c + 1) * CELL] = np.asarray(img)
    # vernice sbiadita, polvere e qualche alone
    rgb = out[..., :3].astype(np.float32) / 255
    dirt = gaussian_filter(periodic_noise(W, 6, 451, 1.0)[:H, :W], 1.0)
    rgb = rgb * (0.80 + 0.12 * dirt[..., None]) + np.array([0.06, 0.055, 0.045]) * 0.6
    out[..., :3] = (np.clip(rgb, 0, 1) * 255 + 0.5).astype(np.uint8)
    out[..., 3] = np.where(out[..., 3] > 110, 255, 0)
    return out


def cell_uv(name: str) -> tuple[float, float, float, float]:
    """(u0, v0, u1, v1) della cella, v0 in alto."""
    i = NAMES.index(name)
    r, c = divmod(i, GRID[0])
    e = 1.0 / (GRID[0] * CELL)
    return c / GRID[0] + e, r / GRID[1] + e, (c + 1) / GRID[0] - e, (r + 1) / GRID[1] - e


def classify(value: str) -> str | None:
    """Nome del cartello per un valore Mapillary (es. «regulatory--stop--g1»); None se non si disegna."""
    parts = value.split("--")
    if len(parts) < 2:
        return None
    cat, what = parts[0], parts[1]
    if cat == "regulatory":
        if what.startswith("stop") and "signals" not in what:
            return "stop"
        if what.startswith("yield"):
            return "dare_precedenza"
        if what == "no-entry":
            return "divieto_accesso"
        if what.startswith("maximum-speed-limit"):
            try:
                v = int(what.rsplit("-", 1)[1])
            except ValueError:
                return "divieto"
            return f"limite_{min(SPEEDS, key=lambda s: abs(s - v))}"
        if "right" in what and ("keep" in what or "turn" in what):
            return "obbligo_destra"
        if "left" in what and ("keep" in what or "turn" in what):
            return "obbligo_sinistra"
        if what.startswith(("go-straight", "pass-")):
            return "obbligo_dritto"
        return "divieto"
    if cat == "warning":
        if "curve-right" in what or "winding-road-to-right" in what:
            return "curva_destra"
        if "curve-left" in what or "winding-road-to-left" in what:
            return "curva_sinistra"
        return "pericolo"
    if cat == "information":
        if "pedestrians-crossing" in what:
            return "pedonale"
        if what.startswith("parking"):
            return "parcheggio"
        return "info"
    return None                       # complementary (pannelli integrativi piccoli): non si disegnano
