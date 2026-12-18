"""Cartelli automatici per le zone senza dati Mapillary (es. Mussomeli): dalla geometria del tracciato e
dalle strade laterali di OpenStreetMap.

- Curva pericolosa a destra/sinistra: prima delle curve strette (raggio minimo sotto CURVE_R e almeno
  MIN_TURN_DEG di svolta), SIGN_BEFORE metri prima dell'ingresso, sul lato destro di chi arriva; nei due
  sensi di marcia (la strada vera è a doppio senso).
- Incroci: dove una laterale si immette nel tracciato, sulla laterale un cartello Stop (immissione
  obliqua, si vede male) o Dare precedenza; sul tracciato, nei due sensi, il triangolo «intersezione con
  precedenza» JUNCTION_BEFORE metri prima.
- Le curve con il vertice in paese (case entro TOWN_DIST) o dentro un incrocio sono angoli di strada: lì
  niente cartelli di curva né delineatori.
- Delineatori modulari di curva (pannelli bianchi con la freccia nera): sulle curve più secche (raggio
  sotto SHARP_R), sul lato esterno, ogni CHEVRON_STEP metri; dietro al guardrail se c'è (il guardrail sta
  sul bordo della banchina, i pannelli 0,6 m oltre). A doppia faccia: chi arriva dall'altra parte vede la
  freccia girata dall'altra parte.
I lampioni dei paesi li mette già mesh/arredo.py (ogni 30 m dove ci sono case vicine).
Ogni cartello passa dallo stesso aggancio dei cartelli Mapillary (mesh/segnali.py): fuori da carreggiata e
banchina di tutte le strade, mai dentro le case. Niente doppioni: se c'è già un cartello (anche Mapillary)
vicino e rivolto dalla stessa parte, il nuovo non si mette.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import shapely
from scipy.spatial import cKDTree

from .arredo import _curv_sign, _radius
from .edifici import Acc, Part
from .segnali import CLEAR, _sign, _Snap
from .strada import SHOULDER, STEP, track_carriageway

CURVE_R = 70.0           # m: raggio minimo sotto cui la curva ha il cartello di pericolo
CURVE_ZONE_R = 110.0     # m: la curva comincia dove il raggio scende sotto questo valore
MIN_TURN_DEG = 35.0      # svolta minima della curva (gradi)
SIGN_BEFORE = 50.0       # m prima dell'ingresso in curva
SHARP_R = 40.0           # m: curve con i delineatori modulari
CHEVRON_STEP = 12.0      # m fra un pannello e l'altro
CHEVRON_MAX = 7
CHEVRON_Z = 0.9          # m: bordo basso del pannello sopra la strada
JUNCTION_BEFORE = 50.0   # m prima dell'incrocio, sul tracciato
SAME_GAP = 30.0          # m: due cartelli rivolti dalla stessa parte più vicini di così sono un doppione
OBJECT_GAP = 1.2         # m da lampioni e altri pali
TOWN_DIST = 15.0         # m: curve con il vertice così vicino alle case sono angoli di paese (niente cartelli)
MAX_DROP = 3.0           # m: dove il terreno a lato è più basso della strada di così, niente cartello


@dataclass
class Stats:
    curve: int = 0
    incroci: int = 0
    stop: int = 0
    precedenza: int = 0
    chevron: int = 0
    curve_strette: int = 0
    scartati: int = 0
    angoli: int = 0          # curve saltate perché in paese o a un incrocio


class _Placer:
    def __init__(self, net, buildings_fp, existing_signs=None, poles=None):
        self.snap = _Snap(net, buildings_fp)
        self.signs: list[tuple[np.ndarray, np.ndarray]] = [(np.asarray(p, float), np.asarray(f, float))
                                                            for p, f in (existing_signs or [])]
        self.poles = [np.asarray(p, float) for p in (poles or [])]
        self.pole_tree = cKDTree(np.array(self.poles)) if self.poles else None

    def place(self, p, face, gap: float = SAME_GAP):
        """Posizione valida (fuori dalle strade, non doppione) o None."""
        res = self.snap.place(np.asarray(p, float))
        if res is None:
            return None
        q, out, t, _ = res
        face = np.asarray(face, float) / max(np.linalg.norm(face), 1e-9)
        for s, f in self.signs:
            d = float(np.hypot(*(q - s)))
            if d < OBJECT_GAP or (d < gap and float(f @ face) > 0.3):
                return None
        if self.pole_tree is not None and self.pole_tree.query(q)[0] < OBJECT_GAP:
            return None
        return q, out, t, face

    def add(self, q, face):
        self.signs.append((np.asarray(q, float), np.asarray(face, float)))


def curves(xy: np.ndarray, closed: bool, tangent: np.ndarray) -> list[tuple[int, int, int, float, float]]:
    """Curve di una linea: (inizio, fine, punto più stretto, raggio minimo, verso: >0 a sinistra)."""
    R = _radius(xy, closed)
    sg = _curv_sign(xy, closed)
    zone = R < CURVE_ZONE_R
    edges = np.flatnonzero(np.diff(np.r_[0, zone.astype(int), 0]))
    ang = np.unwrap(np.arctan2(tangent[:, 1], tangent[:, 0]))
    out = []
    for i0, i1 in zip(edges[::2], edges[1::2] - 1):
        if i1 - i0 < 2:
            continue
        imin = int(i0 + np.argmin(R[i0:i1 + 1]))
        turn = float(np.degrees(ang[i1] - ang[i0]))
        if R[imin] >= CURVE_R or abs(turn) < MIN_TURN_DEG:
            continue
        out.append((int(i0), int(i1), imin, float(R[imin]), float(np.sign(turn) or sg[imin])))
    return out


def build(net, ground, buildings_fp=None, existing_signs=None, poles=None) -> tuple[list[Part], Stats]:
    st = Stats()
    if net is None or not net.lines:
        return [], st
    acc = Acc()
    pl = _Placer(net, buildings_fp, existing_signs, poles)
    main = [k for k, ln in enumerate(net.lines) if ln.name != "laterale" and len(ln.xy) >= 8]
    lead = int(round(SIGN_BEFORE / STEP))
    jz = getattr(net, "junction_zone", None)
    blds = [p for p, _, _ in buildings_fp or []]
    town = shapely.union_all([b.buffer(TOWN_DIST) for b in blds]) if blds else None
    if town is not None:
        shapely.prepare(town)

    def put(p, face, name, out_hint, t_hint, back=None, z_low=None, gap=SAME_GAP, toward_road=0.25):
        r = pl.place(p, face, gap)
        if r is None:
            st.scartati += 1
            return False
        q, out, t, f = r
        if ground is not None:
            drop = float(net.height(q[None])[0] - ground.height_at(q[None])[0])
            if drop > MAX_DROP:
                st.scartati += 1
                return False
        kw = {"z_low": z_low} if z_low is not None else {}
        _sign(acc, net, q, out, t, name, None, back=back, toward_road=toward_road, face=f, ground=ground, **kw)
        pl.add(q, f)
        return True

    # --- curve pericolose e delineatori ---------------------------------------------------------------
    for k in main:
        ln = net.lines[k]
        o, n = net.offsets[k], len(ln.xy)
        xy, t, w = ln.xy, net.tangent[o:o + n], net.width[o:o + n]
        nrm = np.column_stack([-t[:, 1], t[:, 0]])                      # sinistra nel senso di t
        need = w / 2 + SHOULDER + CLEAR
        for i0, i1, imin, rmin, turn in curves(xy, ln.closed, t):
            # angoli di paese e svolte agli incroci: lì non ci sono cartelli di curva né delineatori
            if jz is not None and jz[o + i0:o + i1 + 1].any():
                st.angoli += 1
                continue
            if town is not None and town.contains(shapely.Point(xy[imin])):
                st.angoli += 1
                continue
            left_turn = turn > 0
            # senso di t: cartello prima dell'inizio, a destra (-nrm), rivolto contro t
            j = i0 - lead
            if ln.closed or j >= 0:
                j %= n
                if put(xy[j] - nrm[j] * need[j], -t[j], "curva_sinistra" if left_turn else "curva_destra",
                       -nrm[j], t[j]):
                    st.curve += 1
            # senso opposto: dopo la fine, a sinistra di t (= destra di chi arriva), rivolto come t
            j = i1 + lead
            if ln.closed or j < n:
                j %= n
                if put(xy[j] + nrm[j] * need[j], t[j], "curva_destra" if left_turn else "curva_sinistra",
                       nrm[j], -t[j]):
                    st.curve += 1
            if rmin >= SHARP_R:
                continue
            st.curve_strette += 1
            R = _radius(xy, ln.closed)
            tight = np.arange(i0, i1 + 1)
            tight = tight[R[tight] < SHARP_R * 1.5]
            step = max(1, int(round(CHEVRON_STEP / STEP)))
            picks = tight[np.abs(tight - imin) % step == 0]
            picks = picks[np.argsort(np.abs(picks - imin))][:CHEVRON_MAX]
            outer = -1.0 if left_turn else 1.0                            # lato esterno (in unità di nrm)
            front = "chevron_sinistra" if left_turn else "chevron_destra"
            back = "chevron_destra" if left_turn else "chevron_sinistra"
            for i in sorted(picks):
                if put(xy[i] + nrm[i] * outer * need[i], -t[i], front, nrm[i] * outer, t[i], back=back,
                       z_low=CHEVRON_Z, gap=3.0, toward_road=0.0):
                    st.chevron += 1

    # --- incroci con le laterali -----------------------------------------------------------------------
    track = track_carriageway(net, SHOULDER + 1.0)
    clear_of_track = track_carriageway(net, SHOULDER + 2.5)
    main_idx = np.flatnonzero(np.isin(net.line_id, main))
    main_tree = cKDTree(net.xy[main_idx]) if len(main_idx) else None
    if track is not None and main_tree is not None:
        for k, ln in enumerate(net.lines):
            if ln.name != "laterale" or len(ln.xy) < 4:
                continue
            o, n = net.offsets[k], len(ln.xy)
            xy, t, w = ln.xy, net.tangent[o:o + n], net.width[o:o + n]
            for end, step in ((0, 1), (n - 1, -1)):
                if not track.contains(shapely.Point(xy[end])):
                    continue
                seq = np.arange(end, end + step * n, step)
                outside = ~shapely.contains_xy(clear_of_track, xy[seq, 0], xy[seq, 1])
                if not outside.any():
                    continue
                i = int(seq[int(np.argmax(outside))])
                d = -t[i] * step                                       # verso dell'incrocio
                right = np.array([d[1], -d[0]])
                jm = int(main_idx[main_tree.query(xy[end])[1]])
                tm = net.tangent[jm]
                skew = abs(float(d[0] * tm[1] - d[1] * tm[0])) < 0.6       # immissione obliqua: si vede male
                name = "stop" if skew else "dare_precedenza"
                if put(xy[i] + right * (w[i] / 2 + SHOULDER + CLEAR), -d, name, right, d):
                    st.stop += int(skew)
                    st.precedenza += int(not skew)
                # sul tracciato, nei due sensi
                km = int(net.line_id[jm])
                mln = net.lines[km]
                mo, mn = net.offsets[km], len(mln.xy)
                jl = jm - mo
                mt = net.tangent[mo:mo + mn]
                mnrm = np.column_stack([-mt[:, 1], mt[:, 0]])
                mneed = net.width[mo:mo + mn] / 2 + SHOULDER + CLEAR
                for jj, sgn in ((jl - int(round(JUNCTION_BEFORE / STEP)), 1), (jl + int(round(JUNCTION_BEFORE / STEP)), -1)):
                    if not mln.closed and not 0 <= jj < mn:
                        continue
                    jj %= mn
                    if put(mln.xy[jj] - mnrm[jj] * sgn * mneed[jj], -mt[jj] * sgn, "incrocio", -mnrm[jj] * sgn,
                           mt[jj] * sgn):
                        st.incroci += 1
    return acc.parts(set(), net.xy.mean(axis=0)), st
