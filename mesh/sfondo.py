"""Sfondo: terreno lontano (solo visivo) intorno alla zona guidabile, con paese e alberi semplificati.

Il terreno dello sfondo è un anello: il bordo interno usa esattamente i vertici e le quote del bordo del
terreno guidabile (nessuna fessura), quello esterno è un rettangolo più grande. Densità: 25 m vicino,
50 m lontano. Quote dall'altimetria a 10 m.
"""
from __future__ import annotations

import numpy as np
import shapely
import triangle as tr
from scipy.spatial import cKDTree

from .terreno import TERRAIN, Ground, _grid


def _border_ring(g: Ground) -> np.ndarray:
    """Indici dei vertici sul bordo rettangolare del terreno guidabile, in ordine antiorario."""
    x0, y0, x1, y1 = g.bounds
    tol = 0.01
    on = (np.abs(g.xy[:, 0] - x0) < tol) | (np.abs(g.xy[:, 0] - x1) < tol) | \
         (np.abs(g.xy[:, 1] - y0) < tol) | (np.abs(g.xy[:, 1] - y1) < tol)
    idx = np.nonzero(on)[0]
    # parametro lungo il perimetro (antiorario partendo dall'angolo in basso a sinistra)
    W, H = x1 - x0, y1 - y0
    x, y = g.xy[idx, 0], g.xy[idx, 1]
    t = np.where(np.abs(y - y0) < tol, x - x0,
        np.where(np.abs(x - x1) < tol, W + (y - y0),
        np.where(np.abs(y - y1) < tol, W + H + (x1 - x), 2 * W + H + (y1 - y))))
    return idx[np.argsort(t)]


def build_far_ground(g: Ground, far_bounds, dem, frame, cover_lines=None) -> Ground:
    X0, Y0, X1, Y1 = far_bounds
    x0, y0, x1, y1 = g.bounds
    ring = _border_ring(g)
    inner = g.xy[ring]
    pts = [inner]
    n0 = len(inner)
    segs = [np.column_stack([np.arange(n0), np.roll(np.arange(n0), -1)])]
    # rettangolo esterno
    outer = []
    for (ax, ay), (bx, by) in (((X0, Y0), (X1, Y0)), ((X1, Y0), (X1, Y1)), ((X1, Y1), (X0, Y1)), ((X0, Y1), (X0, Y0))):
        k = max(2, int(np.hypot(bx - ax, by - ay) / 60))
        t = np.linspace(0, 1, k, endpoint=False)
        outer.append(np.column_stack([ax + (bx - ax) * t, ay + (by - ay) * t]))
    outer = np.vstack(outer)
    idx = np.arange(n0, n0 + len(outer))
    pts.append(outer)
    segs.append(np.column_stack([idx, np.roll(idx, -1)]))
    n = n0 + len(outer)
    inner_box = shapely.box(x0, y0, x1, y1)
    # confini della copertura del suolo
    cpts = []
    if cover_lines:
        keep = shapely.box(X0 + 1, Y0 + 1, X1 - 1, Y1 - 1).difference(inner_box.buffer(12, join_style="mitre"))
        cl = shapely.intersection(shapely.MultiLineString([c for c in cover_lines if len(c) >= 2]), keep)
        for ln in shapely.get_parts(cl):
            if ln.geom_type != "LineString" or ln.length < 5:
                continue
            c = np.asarray(shapely.segmentize(shapely.simplify(ln, 2.0), 20.0).coords)
            pts.append(c)
            cpts.append(c)
            i = np.arange(n, n + len(c))
            segs.append(np.column_stack([i[:-1], i[1:]]))
            n += len(c)
    # griglia
    gp = np.vstack([_grid((X0, Y0, X1, Y1), 50.0), _grid((x0 - 600, y0 - 600, x1 + 600, y1 + 600), 25.0)])
    gp = gp[(gp[:, 0] > X0 + 5) & (gp[:, 0] < X1 - 5) & (gp[:, 1] > Y0 + 5) & (gp[:, 1] < Y1 - 5)]
    gp = gp[~((gp[:, 0] > x0 - 8) & (gp[:, 0] < x1 + 8) & (gp[:, 1] > y0 - 8) & (gp[:, 1] < y1 + 8))]
    if cpts:
        d, _ = cKDTree(np.vstack(cpts)).query(gp)
        gp = gp[d > 6.0]
    gp = np.unique(np.round(gp, 3), axis=0)
    allp = np.vstack(pts + [gp])
    key = np.round(allp * 1000).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.ravel()
    order = np.argsort(first)
    remap = np.empty_like(order)
    remap[order] = np.arange(len(order))
    uniq = allp[first[order]]
    allseg = remap[inv[np.vstack(segs)]]
    allseg = allseg[allseg[:, 0] != allseg[:, 1]]
    hole = np.array([[(x0 + x1) / 2, (y0 + y1) / 2]])
    t = tr.triangulate({"vertices": uniq, "segments": allseg, "holes": hole}, "p")
    xy = t["vertices"]
    tris = t["triangles"].astype(np.int64)
    a, b, c = xy[tris[:, 0]], xy[tris[:, 1]], xy[tris[:, 2]]
    cr = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    tris[cr < 0] = tris[cr < 0][:, [0, 2, 1]]
    tris = tris[np.abs(cr) > 0.1]   # niente triangoli sottilissimi (si capovolgono in precisione float32)
    z = dem.sample(xy[:, 0] + frame.e0, xy[:, 1] + frame.n0).astype(float)
    # bordo interno: stesse quote del terreno guidabile
    d, i = cKDTree(g.xy[ring]).query(xy)
    same = d < 1e-3
    z[same] = g.z[ring[i[same]]]
    # raccordo morbido nei primi 60 m (l'altimetria lontana è a 10 m, quella vicina a 2 m)
    dist_in = np.maximum.reduce([x0 - xy[:, 0], xy[:, 0] - x1, y0 - xy[:, 1], xy[:, 1] - y1, np.zeros(len(xy))])
    near_ring = (dist_in < 60) & ~same
    if near_ring.any():
        zr = g.height_at(np.column_stack([np.clip(xy[near_ring, 0], x0, x1), np.clip(xy[near_ring, 1], y0, y1)]))
        zd = z[near_ring]
        z_edge_dem = dem.sample(np.clip(xy[near_ring, 0], x0, x1) + frame.e0,
                                np.clip(xy[near_ring, 1], y0, y1) + frame.n0)
        w = np.clip(dist_in[near_ring] / 60.0, 0, 1)
        z[near_ring] = zd + (zr - z_edge_dem) * (1 - w * w * (3 - 2 * w))
    return Ground(xy, z, tris, np.full(len(tris), TERRAIN, np.int8), (X0, Y0, X1, Y1))
