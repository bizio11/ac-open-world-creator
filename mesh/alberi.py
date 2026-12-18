"""Alberi: due piani incrociati con la sagoma dell'atlante (export/tex_alberi.py), shader ksTree, solo visivi.

Dove (dalla copertura del suolo WorldCover):
- boschi ("alberi"): pini, latifoglie ed eucalipti, uno ogni ~70 m²;
- macchia: cespugli bassi, uno ogni ~50 m²;
- campi e prati: uliveti e mandorleti a macchie (rumore a grande scala), più qualche albero isolato;
- zone costruite: qualche albero nei giardini, cipressi.
Mai sulla carreggiata o in banchina (3 m di distanza) né dentro gli edifici.
"""
from __future__ import annotations

import numpy as np
import shapely

from export.tex_alberi import ASPECT, VARIANTS, cell_uv
from export.texture import periodic_noise

from .edifici import Acc, Part

# classe di copertura -> (m² per albero, [(specie, probabilità, altezza min, altezza max)])
RULES = {
    "alberi": (70.0, [("pino", 0.35, 9, 16), ("latifoglia", 0.45, 7, 13), ("olivo", 0.10, 4, 6),
                      ("cipresso", 0.10, 9, 15)]),
    "macchia": (50.0, [("latifoglia", 0.7, 1.5, 3.5), ("olivo", 0.3, 2.5, 4)]),
    "campo": (0.0, []),       # uliveti a macchie, vedi sotto
    "prato": (0.0, []),
    "costruito": (900.0, [("latifoglia", 0.4, 5, 9), ("cipresso", 0.3, 8, 14), ("pino", 0.3, 8, 14)]),
}
GROVE = [("olivo", 0.8, 4, 6.5), ("latifoglia", 0.2, 4, 7)]   # uliveti e mandorleti


def _pick(rng, specs):
    p = np.array([s[1] for s in specs])
    s = specs[int(rng.choice(len(specs), p=p / p.sum()))]
    return s[0], rng.uniform(s[2], s[3])


CROWN = {"olivo": 0.55, "latifoglia": 0.60, "pino": 0.78, "cipresso": 0.50}   # quota del centro chioma (× h)
UP_BLEND = 0.9           # quanto le normali tendono verso l'alto (0 = sfera pura)


def _tree_quads(acc: Acc, rng, c, zz, h, kind: str, mat: str) -> None:
    """Due piani incrociati con normali «a sfera»: ogni vertice punta via dal centro della chioma (più un
    po' verso l'alto). I due lati di un piano condividono i vertici, quindi la luce non cambia girando
    attorno all'albero e sparisce la riga scura dove i piani si incrociano."""
    w = h * ASPECT[kind] * rng.uniform(0.85, 1.15)
    u0, u1 = cell_uv(kind, int(rng.integers(VARIANTS)))
    if rng.random() < 0.5:
        u0, u1 = u1, u0                                   # sagoma specchiata
    zb = zz - 0.3
    ctr = np.array([c[0], c[1], zb + h * CROWN[kind]])
    ang = rng.uniform(0, np.pi)
    for a in (ang, ang + np.pi / 2):
        d = np.array([np.cos(a), np.sin(a)]) * w / 2
        p = np.array([(*(c - d), zb), (*(c + d), zb), (*(c + d), zb + h), (*(c - d), zb + h)])
        v = (p - ctr) / np.array([w / 2, w / 2, h / 2])     # ellissoide della chioma
        v = v / np.linalg.norm(v, axis=1, keepdims=True) + np.array([0, 0, UP_BLEND])
        nrm = v / np.linalg.norm(v, axis=1, keepdims=True)
        acc.add(mat, p, nrm, [(u0, 1), (u1, 1), (u1, 0), (u0, 0)], [[0, 1, 2], [0, 2, 3], [0, 2, 1], [0, 3, 2]])


def build(faces, ground, net, buildings_fp, domain, seed: int = 7, max_trees: int = 15000,
          density: float = 1.0) -> tuple[list[Part], dict]:
    rng = np.random.default_rng(seed)
    keep_out = net.shoulder.buffer(3.0) if net is not None else None
    blds = shapely.union_all([p.buffer(1.5) for p, _, _ in buildings_fp]) if buildings_fp else None
    forbid = shapely.union_all([g for g in (keep_out, blds) if g is not None]) if (keep_out or blds) else None
    if forbid is not None:
        shapely.prepare(forbid)
    pts, kinds, heights = [], [], []
    x0, y0, x1, y1 = domain.bounds
    grove_noise = periodic_noise(256, 18, seed)            # macchie di uliveti (cella ~ 20 m)
    for cls, poly in faces or []:
        if cls in ("acqua", "roccia"):
            continue
        poly = poly.intersection(domain)
        if poly.is_empty:
            continue
        per, specs = RULES.get(cls, (0.0, []))
        A = poly.area
        if cls in ("campo", "prato"):
            per, specs = 220.0, GROVE      # densità dentro gli uliveti, poi filtrata dal rumore
        if per <= 0 or not specs:
            continue
        n = int(A / per * density)
        if n <= 0:
            continue
        bx0, by0, bx1, by1 = poly.bounds
        cand = np.column_stack([rng.uniform(bx0, bx1, n * 2), rng.uniform(by0, by1, n * 2)])
        cand = cand[shapely.contains_xy(poly, cand[:, 0], cand[:, 1])][:n]
        if cls in ("campo", "prato"):
            gx = ((cand[:, 0] / 20.0) % 256).astype(int)
            gy = ((cand[:, 1] / 20.0) % 256).astype(int)
            g = grove_noise[gy, gx]
            keep = (g > 0.68) | (rng.random(len(cand)) < 0.02)    # uliveti + alberi isolati
            cand = cand[keep]
            # negli uliveti gli alberi sono in file: si aggancia la posizione a una griglia di 7 m
            cand = np.round(cand / 7.0) * 7.0 + rng.normal(0, 0.4, cand.shape)
        for c in cand:
            k, h = _pick(rng, specs)
            pts.append(c)
            kinds.append(k)
            heights.append(h)
    if not pts:
        return [], {"alberi": 0}
    pts = np.array(pts)
    if forbid is not None:
        ok = ~shapely.contains_xy(forbid, pts[:, 0], pts[:, 1])
        pts = pts[ok]
        kinds = [k for k, o in zip(kinds, ok) if o]
        heights = [h for h, o in zip(heights, ok) if o]
    if len(pts) > max_trees:
        sel = rng.choice(len(pts), max_trees, replace=False)
        pts, kinds, heights = pts[sel], [kinds[i] for i in sel], [heights[i] for i in sel]
    z = ground.height_at(pts)
    # un gruppo per riquadro di 250 m (meno mesh lontane da disegnare)
    tiles: dict[tuple, Acc] = {}
    tones = ("albero", "albero", "albero_scuro", "albero_chiaro")
    for c, k, h, zz in zip(pts, kinds, heights, z):
        key = tuple(np.floor(c / 250.0).astype(int))
        acc = tiles.setdefault(key, Acc())
        _tree_quads(acc, rng, c, zz, h, k, tones[int(rng.integers(len(tones)))])
    parts = []
    for key, acc in tiles.items():
        parts += acc.parts(set(), (np.array(key) + 0.5) * 250.0)
    counts = {k: kinds.count(k) for k in set(kinds)}
    return parts, {"alberi": len(pts), **counts}
