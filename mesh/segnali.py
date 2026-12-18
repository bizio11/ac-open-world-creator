"""Cartelli stradali, lampioni e pali presi dagli oggetti riconosciuti da Mapillary (map features).

Il GPS delle foto ha qualche metro di errore: ogni oggetto viene agganciato FUORI dalla carreggiata.
- Si cerca il punto più vicino dell'asse di una strada (tracciato o laterali). Se l'oggetto è più vicino
  all'asse di mezza carreggiata + banchina + CLEAR, lo si sposta di traverso fino a quella distanza, sul
  suo stesso lato.
- Poi si controlla che non tocchi nessuna strada (carreggiata e banchine di tutta la rete, con un margine):
  se tocca, si allontana ancora a passi di 0,5 m (al massimo 4 m); se non basta l'oggetto si scarta.
- Si scartano anche gli oggetti dentro le case, quelli lontani dalle strade (oltre MAX_DIST) e i lampioni
  troppo vicini a quelli già messi dal programma nei paesi.
Solo visivi (nessuna collisione). Senza chiave Mapillary o senza oggetti nella zona non si aggiunge nulla.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import shapely
from scipy.spatial import cKDTree

from export import tex_segnali

from .arredo import _post, lamp
from .edifici import Acc, Part
from .strada import SHOULDER

CLEAR = 0.6              # m oltre la banchina
ROAD_MARGIN = 0.3        # m: margine dal bordo di carreggiata e banchina di qualunque strada
MAX_PUSH = 4.0           # m: spostamento massimo in più per uscire da una strada vicina
MAX_DIST = 25.0          # m dall'asse: più lontano non serve (e il GPS non è affidabile)
MERGE = 2.5              # m: due oggetti dello stesso tipo più vicini sono lo stesso
LAMP_NEAR = 12.0         # m: lampione Mapillary troppo vicino a un lampione del programma
SIGN_Z = 1.6             # m: bordo basso del cartello sopra la strada
POLE_H = 8.0             # palo della luce o del telefono
MAT_SIGN = "cartello"
MAT_POLE = "paletto_guardrail"
MAT_UTILITY = "cemento"


@dataclass
class Stats:
    trovati: int = 0
    cartelli: int = 0
    lampioni: int = 0
    pali: int = 0
    spostati: int = 0
    scartati: int = 0
    tipi: dict = field(default_factory=dict)
    cartelli_xy: list = field(default_factory=list)     # (posizione, verso della faccia)
    pali_xy: list = field(default_factory=list)         # lampioni e pali messi


def kind_of(value: str, object_type: str) -> tuple[str, str | None] | None:
    """("cartello", nome) / ("lampione", None) / ("palo", None) oppure None se non si disegna."""
    if value == "object--street-light":
        return "lampione", None
    if value in ("object--support--utility-pole", "object--support--pole"):
        return "palo", None
    if object_type == "traffic_sign" or value.split("--")[0] in ("regulatory", "warning", "information"):
        name = tex_segnali.classify(value)
        return ("cartello", name) if name else None
    return None


class _Snap:
    def __init__(self, net, buildings_fp):
        self.net = net
        self.tree = cKDTree(net.xy)
        self.roads = shapely.buffer(net.shoulder, ROAD_MARGIN) if net.shoulder is not None else None
        if self.roads is not None:
            shapely.prepare(self.roads)
        blds = [p for p, _, _ in buildings_fp or []]
        self.blds = shapely.union_all([b.buffer(0.3) for b in blds]) if blds else None
        if self.blds is not None:
            shapely.prepare(self.blds)

    def _on_road(self, p) -> bool:
        return self.roads is not None and self.roads.contains(shapely.Point(p))

    def place(self, p) -> tuple[np.ndarray, np.ndarray, np.ndarray, bool] | None:
        """(posizione, verso l'esterno della strada, tangente, spostato?) oppure None se va scartato."""
        dist, i = self.tree.query(p)
        if dist > MAX_DIST:
            return None
        t = self.net.tangent[i]
        n = np.array([-t[1], t[0]])
        v = p - self.net.xy[i]
        across = float(v @ n)
        side = 1.0 if across >= 0 else -1.0
        need = self.net.width[i] / 2 + SHOULDER + CLEAR
        moved = False
        q = np.asarray(p, float).copy()
        if abs(across) < need:
            q = self.net.xy[i] + t * float(v @ t) + n * side * need
            moved = True
        step = 0.0
        while self._on_road(q):
            step += 0.5
            if step > MAX_PUSH:
                return None
            q = q + n * side * 0.5
            moved = True
        if self.blds is not None and self.blds.contains(shapely.Point(q)):
            return None
        return q, n * side, t, moved


def _sign(acc: Acc, net, c, out, t, name: str, direction: float | None, back: str | None = None,
          z_low: float = SIGN_Z, toward_road: float = 0.25, face=None, ground=None) -> np.ndarray:
    """Palo grigio e cartello (davanti dipinto, dietro grigio o `back`), rivolto verso chi arriva.
    `face`: direzione della faccia già decisa (altrimenti da `direction` o dal senso di marcia)."""
    shape = tex_segnali.SIGNS[name]
    size = tex_segnali.SIZE_M[shape]
    if face is not None:
        face = np.asarray(face, float)
    elif direction is not None:
        a = np.deg2rad(direction)
        face = np.array([np.sin(a), np.cos(a)])          # bussola: x = est, y = nord
    else:
        # traffico a destra: un cartello sul lato destro (out = -sinistra) guarda contro il senso di t
        left = np.array([-t[1], t[0]])
        face = -t if out @ left < 0 else t
    face = face - out * toward_road                       # un poco girato verso la strada
    face = face / max(np.linalg.norm(face), 1e-9)
    zr = float(net.height(c[None])[0])
    z0 = zr + z_low
    zb = min(zr, float(ground.height_at(c[None])[0])) if ground is not None else zr   # palo fino a terra
    _post(acc, MAT_POLE, c - face * 0.04, face, zb - 0.4, z0 + size * 0.9, 0.03, 0.06)
    r = np.array([face[1], -face[0]])                     # sinistra di chi guarda il cartello
    p0 = c + face * 0.03
    a, b = p0 - r * size / 2, p0 + r * size / 2
    u0, v0, u1, v1 = tex_segnali.cell_uv(name)
    # (ordine dei vertici da destra a sinistra: così la faccia visibile guarda davvero verso `face`)
    acc.quad(MAT_SIGN, (*b, z0), (*a, z0), (*a, z0 + size), (*b, z0 + size), [(u0, v1), (u1, v1), (u1, v0), (u0, v0)],
             n=np.array([*face, 0.0]))
    u0, v0, u1, v1 = tex_segnali.cell_uv(back or f"retro_{shape}")
    a2, b2 = a - face * 0.01, b - face * 0.01
    acc.quad(MAT_SIGN, (*a2, z0), (*b2, z0), (*b2, z0 + size), (*a2, z0 + size), [(u0, v1), (u1, v1), (u1, v0), (u0, v0)],
             n=np.array([*(-face), 0.0]))
    return face


def _utility_pole(acc: Acc, net, ground, c, out) -> None:
    zg = float(min(ground.height_at(c[None])[0], net.height(c[None])[0]))
    _post(acc, MAT_UTILITY, c, out, zg - 0.4, zg + POLE_H, 0.11, 0.22)


def build(features, frame, net, ground, buildings_fp=None, lamps_xy=None) -> tuple[list[Part], Stats]:
    st = Stats(trovati=len(features))
    if not features or net is None or len(net.xy) == 0:
        return [], st
    snap = _Snap(net, buildings_fp)
    acc = Acc()
    lamp_tree = cKDTree(np.asarray(lamps_xy, float)) if lamps_xy else None
    placed: dict[str, list] = {}
    ll = np.array([f.lonlat for f in features], float)
    xy = frame.lonlat_array_to_local(ll)
    for f, p in zip(features, xy):
        k = kind_of(f.value, f.kind)
        if k is None:
            continue
        kind, name = k
        if kind == "lampione" and lamp_tree is not None and lamp_tree.query(p)[0] < LAMP_NEAR:
            continue
        res = snap.place(p)
        if res is None:
            st.scartati += 1
            continue
        q, out, t, moved = res
        key = f"{kind}:{name}"
        if any(np.hypot(*(q - o)) < MERGE for o in placed.get(key, [])):
            continue
        placed.setdefault(key, []).append(q)
        st.spostati += int(moved)
        if kind == "cartello":
            face = _sign(acc, net, q, out, t, name, f.direction, ground=ground)
            st.cartelli_xy.append((q, face))
            st.cartelli += 1
            st.tipi[name] = st.tipi.get(name, 0) + 1
        elif kind == "lampione":
            lamp(acc, net, ground, q, out)
            st.pali_xy.append(q)
            st.lampioni += 1
        else:
            _utility_pole(acc, net, ground, q, out)
            st.pali_xy.append(q)
            st.pali += 1
    return acc.parts(set(), net.xy.mean(axis=0)), st
