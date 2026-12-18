"""Ponti: impalcato sopra la valle reale.

Solo dove OpenStreetMap segna un ponte (bridge=yes) e la strada passa davvero sopra il rilievo (vedi
terreno.bridge_spans): lì il terreno resta quello reale e qui si costruisce l'impalcato.
- Piano stradale alla quota del profilo della strada (la stessa delle parti a terra, senza gradini alle
  testate), con la fisica di strada (nodi 1ROAD_): carreggiata in asfalto, cordoli laterali in cemento fino
  a 50 cm oltre la banchina.
- Trave in cemento spessa 1 m (fianchi e intradosso), spalle alle due testate fino al terreno.
- Pilastri sull'asse ogni ~18 m nei ponti più lunghi di 22 m, dove sotto c'è almeno 1 m di vuoto.
I guardrail sui ponti li mette già l'arredo stradale (mesh/arredo.py).
"""
from __future__ import annotations

import numpy as np

from .edifici import Acc, Part
from .strada import SHOULDER
from .terreno import BRIDGE_DECK_T, BRIDGE_PAD
from .traguardo import _box

DECK_T = BRIDGE_DECK_T  # spessore della trave
PIER_SPAN = 18.0        # distanza fra i pilastri
PIER_MIN_LEN = 22.0     # sotto questa lunghezza: una sola campata
ASFALTO_UV = 8.0        # stessa scala dell'asfalto a terra (export/pista.py)


def _normals(xy: np.ndarray) -> np.ndarray:
    """Normale a sinistra in ogni campione; agli estremi perpendicolare al primo/ultimo segmento, come le
    testate piatte del poligono del ponte (terreno.bridge_polygon): così i bordi coincidono."""
    t = np.gradient(xy, axis=0)
    t[0], t[-1] = xy[1] - xy[0], xy[-1] - xy[-2]
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
    return np.column_stack([-t[:, 1], t[:, 0]])


def build(net, ground) -> tuple[list[Part], int]:
    spans = getattr(ground, "bridges", None) or []
    top_road, top_curb, conc = Acc(), Acc(), Acc()
    for k, a, e in spans:
        ln = net.lines[k]
        xy = ln.xy[a:e + 1]
        w = ln.width[a:e + 1]
        n = _normals(xy)
        hd = float(w.max()) / 2 + SHOULDER + BRIDGE_PAD
        # sezione: bordo destro, carreggiata (5 punti), bordo sinistro (offset > 0 = sinistra)
        offs = np.stack([-np.full(len(w), hd), -w / 2, -w / 4, 0 * w, w / 4, w / 2, np.full(len(w), hd)], axis=1)
        P = xy[:, None, :] + n[:, None, :] * offs[..., None]                  # (m, 7, 2)
        Z = net.height(P.reshape(-1, 2)).reshape(P.shape[:2])
        m = len(xy)
        for i in range(m - 1):
            for j in range(6):
                q = [(*P[i, j], Z[i, j]), (*P[i + 1, j], Z[i + 1, j]), (*P[i + 1, j + 1], Z[i + 1, j + 1]),
                     (*P[i, j + 1], Z[i, j + 1])]
                uv = [(x / ASFALTO_UV, -y / ASFALTO_UV) for x, y, _ in q]
                (top_road if 1 <= j <= 4 else top_curb).quad("asfalto" if 1 <= j <= 4 else "cemento", *q, uv)
            # fianchi e intradosso della trave
            for side, j in ((-1, 0), (1, 6)):
                a0 = (*P[i, j], Z[i, j] - DECK_T)
                a1 = (*P[i + 1, j], Z[i + 1, j] - DECK_T)
                b1 = (*P[i + 1, j], Z[i + 1, j])
                b0 = (*P[i, j], Z[i, j])
                L = float(np.hypot(*(P[i + 1, j] - P[i, j])))
                uv = [(0, 1), (L / 3, 1), (L / 3, 0), (0, 0)]
                if side < 0:    # lato destro: guarda verso destra
                    conc.quad("cemento", a0, a1, b1, b0, uv)
                else:
                    conc.quad("cemento", a1, a0, b0, b1, uv)
            r0, r1 = P[i, 0], P[i + 1, 0]
            l0, l1 = P[i, 6], P[i + 1, 6]
            conc.quad("cemento", (*l0, Z[i, 6] - DECK_T), (*l1, Z[i + 1, 6] - DECK_T),
                      (*r1, Z[i + 1, 0] - DECK_T), (*r0, Z[i, 0] - DECK_T),
                      [(0, 0), (1, 0), (1, 1), (0, 1)])                     # intradosso: guarda in giù
        # spalle: muro dalla trave fino al terreno, alle due testate, verso l'interno del ponte
        for i, inward in ((0, 1), (m - 1, -1)):
            r, l = P[i, 0], P[i, 6]
            zr, zl = Z[i, 0] - DECK_T, Z[i, 6] - DECK_T
            g = ground.height_at(np.array([r, l])) - 0.5
            if max(zr - g[0], zl - g[1]) < 0.3:
                continue
            low_r, low_l = min(g[0], zr), min(g[1], zl)
            uv = [(0, 1), (hd * 2 / 3, 1), (hd * 2 / 3, 0), (0, 0)]
            if inward > 0:
                conc.quad("cemento", (*r, low_r), (*l, low_l), (*l, zl), (*r, zr), uv)
            else:
                conc.quad("cemento", (*l, low_l), (*r, low_r), (*r, zr), (*l, zl), uv)
        # pilastri
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
        length = float(s[-1])
        if length >= PIER_MIN_LEN:
            npier = int(np.ceil(length / PIER_SPAN)) - 1
            for q_ in range(1, npier + 1):
                sp = length * q_ / (npier + 1)
                c = np.array([np.interp(sp, s, xy[:, 0]), np.interp(sp, s, xy[:, 1])])
                i = int(np.clip(np.searchsorted(s, sp) - 1, 0, m - 2))
                d = xy[i + 1] - xy[i]
                d = d / max(float(np.hypot(*d)), 1e-9)
                zdeck = float(net.height(c[None])[0]) - DECK_T
                zg = float(ground.height_at(c[None])[0])
                if zdeck - zg < 1.0:
                    continue
                _box(conc, "cemento", c, d, 0.5, float(w[i]) * 0.3, zg - 0.8, zdeck)
    center = net.xy.mean(axis=0)
    parts = top_road.parts(set(), center) + top_curb.parts(set(), center)
    for p_ in parts:
        p_.surface = "ROAD"
    return parts + conc.parts(set(), center), len(spans)
