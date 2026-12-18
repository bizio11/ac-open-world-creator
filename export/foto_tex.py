"""Texture fotografiche CC0 di ambientCG (https://ambientcg.com, licenza CC0 1.0: uso libero, anche senza
citazione; le citiamo comunque nei CREDITS).

I file stanno in cache/ambientcg/<Materiale>/ (scaricati una volta). Se mancano, le funzioni restituiscono None
e il programma usa le texture generate come prima.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent / "cache" / "ambientcg"
CREDIT = "Texture fotografiche: ambientCG.com (CC0 1.0)"
USED: set[str] = set()       # materiali usati nella pista in corso (per i crediti)


def _file(aid: str, kind: str) -> Path | None:
    d = ROOT / aid
    if not d.is_dir():
        return None
    for f in sorted(d.glob(f"{aid}_*_{kind}.jpg")):
        return f
    return None


def available(aid: str) -> bool:
    return _file(aid, "Color") is not None


@lru_cache(maxsize=32)
def _load(aid: str, kind: str, size: int | None) -> np.ndarray | None:
    f = _file(aid, kind)
    if f is None:
        return None
    im = Image.open(f)
    im = im.convert("L" if kind in ("AmbientOcclusion", "Opacity", "Roughness", "Displacement") else "RGB")
    if size and im.size[0] != size:
        im = im.resize((size, size), Image.LANCZOS)
    return np.asarray(im, np.float32) / 255.0


def color(aid: str, size: int | None = None, ao: bool = True) -> np.ndarray | None:
    """Colore (H, W, 3) 0-1, moltiplicato per l'occlusione ambientale se c'è (dà profondità alle fughe)."""
    c = _load(aid, "Color", size)
    if c is None:
        return None
    USED.add(aid)
    out = c.copy()
    if ao:
        a = _load(aid, "AmbientOcclusion", size)
        if a is not None:
            out *= (0.35 + 0.65 * a)[..., None]
    return out


def opacity(aid: str, size: int | None = None) -> np.ndarray | None:
    return _load(aid, "Opacity", size)


def detail(aid: str, size: int | None = None) -> np.ndarray | None:
    """Luminanza normalizzata a media 1 (grana della foto da moltiplicare per un colore)."""
    c = color(aid, size)
    if c is None:
        return None
    lum = c @ np.array([0.30, 0.59, 0.11], np.float32)
    return lum / max(float(lum.mean()), 1e-6)


def tinted(aid: str, rgb, size: int | None = None, contrast: float = 1.0) -> np.ndarray | None:
    """La grana della foto con il colore medio `rgb` (per intonaci dei vari colori, pietre, ecc.)."""
    d = detail(aid, size)
    if d is None:
        return None
    d = 1 + (d - 1) * contrast
    return np.clip(np.asarray(rgb, np.float32)[None, None, :] * d[..., None], 0, 1)


def rgba(rgb: np.ndarray, alpha: np.ndarray | None = None) -> np.ndarray:
    rgb = np.clip(rgb, 0, 1)
    a = np.ones(rgb.shape[:2], np.float32) if alpha is None else np.clip(alpha, 0, 1)
    return (np.dstack([rgb, a]) * 255 + 0.5).astype(np.uint8)


def match_mean(rgb: np.ndarray, target) -> np.ndarray:
    """Riporta il colore medio della foto a `target` (r, g, b): stessa luce delle altre texture della pista."""
    m = rgb.reshape(-1, 3).mean(axis=0)
    return np.clip(rgb * (np.asarray(target, np.float32) / np.maximum(m, 1e-4))[None, None, :], 0, 1)
