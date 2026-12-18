"""Sovrappassi: strade e ferrovie che OpenStreetMap segna come ponte (bridge=*, layer >= 1) sopra il
tracciato scelto. Il tracciato passa sotto (sottopasso) e il ponte viene costruito sopra.

- Quota dell'impalcato: quella del rilievo reale (DEM) agli appoggi, cioè alle due estremità del ponte in
  OSM, raccordata in linea retta; sopra il tracciato almeno CLEARANCE metri liberi (se gli appoggi dicono
  meno, l'impalcato si alza con un raccordo dolce verso il centro).
- Impalcato in cemento con parapetti, spalle alle estremità fino al terreno, pilastri ogni ~30 m dove sotto
  c'è almeno 2 m di vuoto, mai sulla carreggiata o sulla banchina del tracciato (i pilastri sono solidi).
- Solo da guardare (non si guida sopra): niente fisica di strada.
"""
from __future__ import annotations

import numpy as np
import shapely

from .edifici import Acc, Part
from .strada import SHOULDER
from .traguardo import _box

CLEARANCE = 5.0          # m liberi sopra il tracciato (franco dei sottopassi stradali)
DECK_T = 1.2
PARAPET_H = 1.0
PIER_STEP = 30.0
WIDTH = {"motorway": 12.0, "trunk": 11.0, "primary": 10.0, "secondary": 9.0, "tertiary": 8.0}
RAIL = {"rail", "light_rail", "narrow_gauge", "subway", "tram", "disused", "abandoned", "preserved"}


def _is_bridge(tags: dict) -> bool:
    b = tags.get("bridge")
    try:
        layer = int(str(tags.get("layer", "0")).split(";")[0])
    except ValueError:
        layer = 0
    return b not in (None, "no") and layer >= 0


def _width(tags: dict) -> float:
    w = tags.get("width")
    try:
        return float(str(w).replace(",", ".").split()[0]) + 1.5
    except (TypeError, ValueError):
        pass
    if tags.get("railway") in RAIL:
        return 6.0 if tags.get("railway") == "rail" else 5.0
    return WIDTH.get(tags.get("highway"), 7.5)


def find(ways, frame, net, route_way_ids) -> list[tuple[object, np.ndarray]]:
    """(way OSM, polilinea locale) dei ponti di altre vie che attraversano il tracciato."""
    main = [ln for ln in net.lines if ln.name != "laterale"]
    if not main:
        return []
    route_lines = shapely.MultiLineString([ln.xy for ln in main if len(ln.xy) >= 2])
    skip = set(int(w) for w in route_way_ids)
    from scipy.spatial import cKDTree
    rtree = cKDTree(np.vstack([ln.xy for ln in main]))
    out = []
    for w in ways:
        t = w.tags
        if int(w.id) in skip or not _is_bridge(t):
            continue
        if not (t.get("highway") or t.get("railway") in RAIL):
            continue
        xy = frame.lonlat_array_to_local(w.lonlat)
        if len(xy) < 2 or not shapely.LineString(xy).intersects(route_lines):
            continue
        try:
            layer = int(str(t.get("layer", "0")).split(";")[0])
        except ValueError:
            layer = 0
        if layer < 1 and (rtree.query(xy)[0] < 1.0).any():
            continue          # ha un nodo sul tracciato: incrocio a raso, non un ponte sopra
        out.append((w, xy))
    return out


def build(found, net, ground, dem, frame) -> tuple[list[Part], int]:
    conc, solid = Acc(), Acc()
    main = [ln for ln in net.lines if ln.name != "laterale"]
    keep_clear = shapely.union_all([shapely.LineString(ln.xy).buffer(float(ln.width.max()) / 2 + SHOULDER + 1.5)
                                    for ln in main if len(ln.xy) >= 2])
    shapely.prepare(keep_clear)
    route_lines = shapely.MultiLineString([ln.xy for ln in main if len(ln.xy) >= 2])
    n_built = 0
    for w, xy in found:
        ls = shapely.LineString(xy)
        L = ls.length
        if L < 4.0:
            continue
        s = np.linspace(0, L, max(3, int(np.ceil(L / 2.0)) + 1))
        P = np.array([ls.interpolate(v).coords[0] for v in s])
        zend = dem.sample(P[[0, -1], 0] + frame.e0, P[[0, -1], 1] + frame.n0)
        z = zend[0] + (zend[1] - zend[0]) * s / L                       # appoggi reali, in linea retta
        # franco sopra il tracciato: piano alla quota necessaria per tutta la larghezza della strada sotto
        # (più 4 m per lato), raccordo dolce verso gli appoggi
        x = ls.intersection(route_lines)
        for pt in shapely.get_parts(x):
            if pt.geom_type != "Point":
                continue
            sc = ls.project(pt)
            c = np.array(pt.coords[0])
            probe = c[None] + np.linspace(-1, 1, 9)[:, None] * (P[-1] - P[0]) / max(L, 1e-9) * 10.0
            need = float(np.max(net.height(probe))) + CLEARANCE + DECK_T
            flat = 10.0                                          # mezza larghezza del piano
            dist = np.abs(s - sc)
            ramp = np.clip((dist - flat) / max(max(sc, L - sc) - flat, 1e-6), 0, 1)
            w_ = 0.5 + 0.5 * np.cos(np.pi * ramp)                # 1 sul piano, 0 agli appoggi
            z = np.maximum(z, z + (need - z) * w_)
        t = np.gradient(P, axis=0)
        t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
        nrm = np.column_stack([-t[:, 1], t[:, 0]])
        hw = _width(w.tags) / 2
        Lp, Rp = P + nrm * hw, P - nrm * hw
        top, bot = z, z - DECK_T
        m = len(P)
        for i in range(m - 1):
            uvl = [(0, 0), (1, 0), (1, 1), (0, 1)]
            # piano (si vede dall'alto), intradosso, fianchi
            conc.quad("cemento", (*Rp[i], top[i]), (*Rp[i + 1], top[i + 1]), (*Lp[i + 1], top[i + 1]),
                      (*Lp[i], top[i]), uvl)
            conc.quad("cemento", (*Lp[i], bot[i]), (*Lp[i + 1], bot[i + 1]), (*Rp[i + 1], bot[i + 1]),
                      (*Rp[i], bot[i]), uvl)
            conc.quad("cemento", (*Rp[i], bot[i]), (*Rp[i + 1], bot[i + 1]), (*Rp[i + 1], top[i + 1] + PARAPET_H),
                      (*Rp[i], top[i] + PARAPET_H), uvl)
            conc.quad("cemento", (*Lp[i + 1], bot[i + 1]), (*Lp[i], bot[i]), (*Lp[i], top[i] + PARAPET_H),
                      (*Lp[i + 1], top[i + 1] + PARAPET_H), uvl)
            # lato interno dei parapetti
            Ri, Li = Rp + nrm * 0.25, Lp - nrm * 0.25
            conc.quad("cemento", (*Ri[i + 1], top[i + 1]), (*Ri[i], top[i]), (*Ri[i], top[i] + PARAPET_H),
                      (*Ri[i + 1], top[i + 1] + PARAPET_H), uvl)
            conc.quad("cemento", (*Li[i], top[i]), (*Li[i + 1], top[i + 1]), (*Li[i + 1], top[i + 1] + PARAPET_H),
                      (*Li[i], top[i] + PARAPET_H), uvl)
        # spalle alle estremità
        for i, inward in ((0, 1), (m - 1, -1)):
            g = ground.height_at(np.array([Rp[i], Lp[i]])) - 0.5
            if bot[i] - max(g) < 0.3:
                continue
            a, b = (Rp[i], Lp[i]) if inward > 0 else (Lp[i], Rp[i])
            ga, gb = (g[0], g[1]) if inward > 0 else (g[1], g[0])
            conc.quad("cemento", (*a, min(ga, bot[i])), (*b, min(gb, bot[i])), (*b, bot[i]), (*a, bot[i]),
                      [(0, 1), (1, 1), (1, 0), (0, 0)])
        # pilastri
        npier = int(L // PIER_STEP)
        for q in range(1, npier + 1):
            sp = L * q / (npier + 1)
            c = np.array(ls.interpolate(sp).coords[0])
            if keep_clear.contains(shapely.Point(c)):
                # spostato fuori dal tracciato, sul lato più vicino
                for dsp in (6, -6, 12, -12, 18, -18):
                    c2 = np.array(ls.interpolate(np.clip(sp + dsp, 2, L - 2)).coords[0])
                    if not keep_clear.contains(shapely.Point(c2)):
                        c, sp = c2, float(np.clip(sp + dsp, 2, L - 2))
                        break
                else:
                    continue
            zb = float(np.interp(sp, s, bot))
            zg = float(ground.height_at(c[None])[0])
            if zb - zg < 2.0:
                continue
            i = int(np.clip(np.searchsorted(s, sp) - 1, 0, m - 2))
            d = P[i + 1] - P[i]
            d = d / max(float(np.hypot(*d)), 1e-9)
            _box(solid, "cemento", c, d, 0.6, hw * 0.55, zg - 0.8, zb)
        n_built += 1
    center = net.xy.mean(axis=0)
    return conc.parts(set(), center) + solid.parts({"cemento"}, center), n_built
