"""Linee di partenza e arrivo visibili, con un portale sopra la strada.

- Punto-punto: alla partenza una linea bianca larga 50 cm e un portale con lo striscione «PARTENZA»;
  all'arrivo una fascia a scacchi (2 file di quadrati da 50 cm) e lo striscione «ARRIVO».
- Anello: una sola fascia a scacchi sulla linea del giro, striscione «PARTENZA · ARRIVO».
- Le strisce sono dipinte 2,5 cm sopra l'asfalto e seguono la sua forma (bombatura, pendenza laterale):
  sono solo da vedere, la fisica resta quella della strada.
- I pali del portale stanno oltre la banchina e sono solidi (1WALL), come i guardrail; la trave e lo
  striscione stanno a 5 m di altezza.
"""
from __future__ import annotations

import numpy as np

from .edifici import Acc, Part
from .oggetti import Layout, _at
from .strada import SHOULDER, STEP

LIFT = 0.025          # vernice sopra l'asfalto (le strisce normali sono a 2 cm: così non si sovrappongono)
LINE_DEPTH = 0.5      # profondità della linea bianca di partenza (m)
CHECK = 0.5           # lato dei quadrati della fascia a scacchi (m)
POST_OUT = 0.6        # distanza dei pali dal bordo esterno della banchina (m)
POST_HW = 0.15        # mezza larghezza dei pali (m)
BEAM_Z = (4.9, 5.3)   # trave (sopra il piano stradale)
BANNER_Z = (5.3, 6.3) # striscione


def _band(acc: Acc, mat: str, net, c, d, half: float, depth: float, uv_scale: float, n_across: int = 12):
    """Fascia dipinta trasversale centrata in c (direzione di marcia d), larga 2*half e profonda depth.
    Divisa in n_across pezzi per seguire la forma della strada."""
    left = np.array([-d[1], d[0]])
    a = np.linspace(-half, half, n_across + 1)
    back, front = c - d * depth / 2, c + d * depth / 2
    P0 = back[None] + left[None] * a[:, None]
    P1 = front[None] + left[None] * a[:, None]
    z0 = net.height(P0) + LIFT
    z1 = net.height(P1) + LIFT
    for i in range(n_across):
        u0, u1 = (a[i] + half) / uv_scale, (a[i + 1] + half) / uv_scale
        v1 = depth / uv_scale
        # da sinistra a destra lungo «back», poi avanti: visto dall'alto è antiorario
        acc.quad(mat, (*P0[i + 1], z0[i + 1]), (*P0[i], z0[i]), (*P1[i], z1[i]), (*P1[i + 1], z1[i + 1]),
                 [(u1, 0), (u0, 0), (u0, v1), (u1, v1)], n=np.array([0, 0, 1.0]))


def _box(acc: Acc, mat: str, c, d, hw_x: float, hw_y: float, z0: float, z1: float):
    """Parallelepipedo con base centrata in c: hw_x lungo d (marcia), hw_y di lato."""
    left = np.array([-d[1], d[0]])
    p = [c - d * hw_x - left * hw_y, c + d * hw_x - left * hw_y,
         c + d * hw_x + left * hw_y, c - d * hw_x + left * hw_y]       # antiorario visto dall'alto
    for k in range(4):
        a, b = p[k], p[(k + 1) % 4]
        L = float(np.hypot(*(b - a)))
        acc.quad(mat, (*a, z0), (*b, z0), (*b, z1), (*a, z1), [(0, z0), (L, z0), (L, z1), (0, z1)])
    acc.quad(mat, (*p[0], z1), (*p[1], z1), (*p[2], z1), (*p[3], z1), [(0, 0), (1, 0), (1, 1), (0, 1)],
             n=np.array([0, 0, 1.0]))


def _gantry(acc_vis: Acc, acc_solid: Acc, ground, net, c, d, half_road: float, banner: str):
    left = np.array([-d[1], d[0]])
    off = half_road + SHOULDER + POST_OUT
    zr = float(net.height(c[None])[0])
    top = zr + BEAM_Z[1]
    for side in (-1, 1):
        q = c + left * side * off
        zg = float(ground.height_at(q[None])[0])
        _box(acc_solid, "portale", q, d, POST_HW, POST_HW, min(zg, zr) - 0.5, top)
    # trave (da palo a palo) e striscione appeso sopra
    a, b = c - left * (off + POST_HW), c + left * (off + POST_HW)
    mid, span = (a + b) / 2, off + POST_HW
    _box(acc_vis, "portale", mid, d, 0.12, span, zr + BEAM_Z[0], zr + BEAM_Z[1])
    w = min(span * 2 - 1.0, 14.0) / 2
    p, q = mid - left * w, mid + left * w                                # p a destra, q a sinistra
    z0, z1 = zr + BANNER_Z[0], zr + BANNER_Z[1]
    # faccia verso chi arriva (guarda indietro, -d): da sinistra a destra vista da davanti
    f = mid - d * 0.03
    pf, qf = f - left * w, f + left * w
    acc_vis.quad(banner, (*qf, z0), (*pf, z0), (*pf, z1), (*qf, z1), [(0, 1), (1, 1), (1, 0), (0, 0)])
    # retro: a scacchi (si vede nello specchietto e da chi guida al contrario)
    r = mid + d * 0.03
    pr, qr = r - left * w, r + left * w
    acc_vis.quad("scacchi", (*pr, z0), (*qr, z0), (*qr, z1), (*pr, z1),
                 [(0, 0), (2 * w, 0), (2 * w, 1.0), (0, 1.0)])


def build(layout: Layout, drive, net, ground) -> list[Part]:
    """Parti visive (linee, trave, striscione) e solide (pali) di partenza e arrivo."""
    acc_vis, acc_solid = Acc(), Acc()
    closed = drive.closed and layout.finish_s is None
    items = [(layout.start_s, "loop" if closed else "start")]
    if layout.finish_s is not None:
        items.append((layout.finish_s, "finish"))
    for s, kind in items:
        c, _, d = _at(drive.xy, drive.z, drive.tangent, s, closed)
        i = int(np.clip(round(s / STEP), 0, len(drive.xy) - 1)) if not closed else int(round(s / STEP)) % len(drive.xy)
        half = float(drive.width[i]) / 2
        if kind == "start":
            _band(acc_vis, "linea_partenza", net, c, d, half - 0.15, LINE_DEPTH, 1.0)
            banner = "striscione_partenza"
        else:
            _band(acc_vis, "scacchi", net, c, d, half - 0.15, 2 * CHECK, 2 * CHECK)
            banner = "striscione_arrivo" if kind == "finish" else "striscione_giro"
        _gantry(acc_vis, acc_solid, ground, net, c, d, half, banner)
    center = drive.xy.mean(axis=0)
    return acc_vis.parts(set(), center) + acc_solid.parts({"portale"}, center)
