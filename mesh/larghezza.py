"""Larghezza vera della carreggiata dove serve: nei paesi e nei tratti stretti.

La larghezza di partenza resta quella standard (tag OSM o tabella DEFAULT_WIDTH di mesh/strada.py). Si
restringe solo dove i dati dicono che la strada è più stretta:
- case ai due lati (OSM): la carreggiata non può essere più larga dello spazio fra le facciate;
- ortofoto (dove c'è): si misura la striscia d'asfalto grigio di traverso alla strada, ogni 2 m, e si prende
  la mediana su 50 m (ombre, auto e alberi danno misure sbagliate isolate, la mediana le scarta).
Non si allarga mai oltre lo standard: piazze e parcheggi sembrerebbero strada.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import gaussian_filter1d, maximum_filter1d, median_filter

from .strada import STEP, RoadLine, _tangents

MIN_WIDTH = 3.2          # m: una macchina passa sempre
WALL_GAP = 0.3           # m fra il bordo dell'asfalto e la facciata
IGNORE_NEAR = 1.2        # case a meno di 1,2 m dall'asse: errore di OSM (o portico), non contano
LOOK = 11.0              # m di ricerca ai lati
ORTHO_MAX_CUT = 2.0      # l'ortofoto da sola restringe al massimo di 2 m
ORTHO_WINDOW = 25        # campioni (50 m) per la mediana delle misure dall'ortofoto


@dataclass
class Raster:
    img: np.ndarray       # (H, W) bool oppure (H, W, 3) uint8, righe da nord a sud
    bounds: tuple[float, float, float, float]
    res: float

    def sample(self, pts: np.ndarray):
        x0, y0, x1, y1 = self.bounds
        c = np.floor((pts[..., 0] - x0) / self.res).astype(int)
        r = np.floor((y1 - pts[..., 1]) / self.res).astype(int)
        H, W = self.img.shape[:2]
        ok = (c >= 0) & (c < W) & (r >= 0) & (r < H)
        out = self.img[np.clip(r, 0, H - 1), np.clip(c, 0, W - 1)]
        return out, ok


@dataclass
class Stats:
    km_edifici: float = 0.0
    km_ortofoto: float = 0.0
    minima: float = 0.0


def _offsets(step: float = 0.25) -> np.ndarray:
    return np.arange(step, LOOK + 1e-6, step)


def wall_limit(xy: np.ndarray, normal: np.ndarray, walls: Raster) -> np.ndarray:
    """Larghezza massima consentita dalle case ai lati (inf dove non ci sono case vicine)."""
    off = _offsets()
    out = np.full(len(xy), np.inf)
    dist = []
    for side in (1.0, -1.0):
        pts = xy[:, None, :] + side * normal[:, None, :] * off[None, :, None]
        hit, ok = walls.sample(pts)
        hit = hit & ok & (off[None, :] >= IGNORE_NEAR)
        first = np.where(hit.any(axis=1), off[np.argmax(hit, axis=1)], np.inf)
        dist.append(first)
    dl, dr = dist
    both = np.isfinite(dl) & np.isfinite(dr)
    # se l'asse OSM non è al centro fra le facciate, l'asfalto (centrato sull'asse) deve stare fra le due
    out[both] = np.minimum(dl[both] + dr[both], 2 * np.minimum(dl[both], dr[both]) + 1.0) - 2 * WALL_GAP
    one = np.isfinite(dl) ^ np.isfinite(dr)
    d1 = np.minimum(dl, dr)[one]
    out[one] = 2 * (d1 - WALL_GAP) + 0.6
    return out


def ortho_width(xy: np.ndarray, normal: np.ndarray, ortho: Raster) -> np.ndarray:
    """Larghezza della striscia d'asfalto vista dall'ortofoto per ogni campione (nan se non misurabile)."""
    off = np.arange(-LOOK, LOOK + 1e-6, 0.5)
    pts = xy[:, None, :] + normal[:, None, :] * off[None, :, None]
    col, ok = ortho.sample(pts)
    col = col.astype(np.float32)
    mid = np.abs(off) <= 1.0
    ref = np.median(col[:, mid], axis=1)                                  # colore dell'asfalto all'asse
    sat = ref.max(axis=1) - ref.min(axis=1)
    lum = ref.mean(axis=1)
    good_ref = (sat < 28) & (lum > 35) & (lum < 175) & ok[:, mid].all(axis=1)
    d = np.sqrt(((col - ref[:, None, :]) ** 2).sum(axis=2))
    csat = col.max(axis=2) - col.min(axis=2)
    road = (d < 30) & (csat < 34) & ok
    c0 = len(off) // 2
    out = np.full(len(xy), np.nan)
    for i in np.nonzero(good_ref)[0]:
        rr = road[i]
        # due pixel di fila non-asfalto = bordo (un pixel solo può essere una riga o una macchia)
        stop = ~rr[1:] & ~rr[:-1]
        right = np.nonzero(stop[c0:])[0]
        left = np.nonzero(stop[:c0][::-1])[0]
        if len(right) == 0 or len(left) == 0:
            continue                                                       # bordo oltre 11 m: non si sa
        out[i] = (right[0] + left[0] + 1) * 0.5
    return out


def _window_median(v: np.ndarray, closed: bool) -> np.ndarray:
    n = len(v)
    out = np.full(n, np.nan)
    h = ORTHO_WINDOW // 2
    for i in range(n):
        idx = np.arange(i - h, i + h + 1)
        idx = idx % n if closed else idx[(idx >= 0) & (idx < n)]
        w = v[idx]
        w = w[np.isfinite(w)]
        if len(w) >= 0.6 * len(idx):
            out[i] = np.median(w)
    return out


def narrow(lines: list[RoadLine], walls: Raster | None, ortho: Raster | None) -> Stats:
    """Restringe la carreggiata delle linee del tracciato (non le laterali) dove case e ortofoto lo chiedono."""
    st = Stats()
    mins = []
    for ln in lines:
        if ln.name == "laterale" or len(ln.xy) < 5:
            continue
        t = _tangents(ln.xy, ln.closed)
        nrm = np.column_stack([-t[:, 1], t[:, 0]])
        std = ln.width.astype(float).copy()
        lim = np.full(len(std), np.inf)
        if walls is not None:
            wl = wall_limit(ln.xy, nrm, walls)
            # una casa sola fra tante no: serve che il restringimento duri qualche metro
            wl = median_filter(wl, size=5, mode="wrap" if ln.closed else "nearest")
            st.km_edifici += float((wl < std - 0.3).sum()) * STEP / 1000
            lim = np.minimum(lim, wl)
        if ortho is not None:
            ow = _window_median(ortho_width(ln.xy, nrm, ortho), ln.closed)
            ow = np.where(np.isfinite(ow), np.maximum(ow, std - ORTHO_MAX_CUT), np.inf)
            st.km_ortofoto += float((ow < std - 0.5).sum()) * STEP / 1000
            lim = np.minimum(lim, np.where(ow < std - 0.5, ow, np.inf))
        new = np.clip(np.minimum(std, lim), MIN_WIDTH, None)
        new = np.minimum(new, std)
        cut = std - new
        mode = "wrap" if ln.closed else "nearest"
        # raccordo: il punto più stretto resta stretto, poi si torna allo standard in una decina di metri
        cut = gaussian_filter1d(maximum_filter1d(cut, size=5, mode=mode), 2.0, mode=mode)
        ln.width = std - cut
        mins.append(float(ln.width.min()))
    st.minima = min(mins) if mins else 0.0
    return st
