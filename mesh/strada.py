"""Rete stradale: linee d'asse smussate, larghezze, profilo altimetrico livellato, superficie.

Idea generale
- Ogni strada è una linea d'asse campionata ogni STEP metri. In modalità Percorso c'è una sola
  linea (il tracciato); in modalità Area una linea per ogni tratto fra due incroci.
- Le quote si ottengono dal DEM e poi si livellano risolvendo un sistema lineare sull'intera rete
  (smussatura del secondo ordine): così il profilo è liscio, senza gradini, e agli incroci le strade
  hanno per costruzione la stessa quota. Ponti e gallerie non seguono il terreno (peso nullo).
- La quota di un punto qualsiasi della carreggiata è data da `RoadNetwork.height()`: media pesata dei
  piani locali delle linee vicine (quota + pendenza longitudinale + pendenza trasversale a schiena
  d'asino). È continua anche negli incroci.
- La superficie stradale è un poligono 2D: unione dei quadrilateri fra campioni consecutivi più un
  disco in ogni incrocio. Niente buchi né sovrapposizioni, per costruzione.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import scipy.sparse as sp
import shapely
import shapely.ops
from scipy.ndimage import gaussian_filter1d, maximum_filter1d
from scipy.sparse.linalg import spsolve
from scipy.spatial import cKDTree
from shapely.geometry import LineString, Polygon

from pipeline.fonti.osm import Way, is_drivable

STEP = 2.0              # passo dei campioni lungo l'asse (m)
CROWN = 0.025           # pendenza trasversale (2,5%)
SHOULDER = 1.0          # banchina (m)
DEFAULT_WIDTH = {       # larghezza della carreggiata (m) se OSM non la indica
    # tertiary 6,5 m: misurata sull'ortofoto SITR 2022 (strada provinciale di Mussomeli, 6–7 m) e
    # coerente con la pista Monte Erice (simtraxx), dove l'asfalto è largo in media 6,9 m
    "motorway": 11.0, "trunk": 9.0, "primary": 7.5, "secondary": 7.0, "tertiary": 6.5,
    "unclassified": 5.0, "residential": 5.0, "living_street": 4.0, "road": 5.0,
    "service": 3.5, "track": 3.0,
}


def _parse_width(tags: dict) -> float:
    w = tags.get("width") or tags.get("est_width")
    if w:
        try:
            v = float(str(w).replace(",", ".").replace("m", "").strip().split()[0])
            if 2.0 <= v <= 30.0:
                return v
        except (ValueError, IndexError):
            pass
    hw = tags.get("highway", "")
    base = hw.replace("_link", "")
    lanes = tags.get("lanes")
    if lanes:
        try:
            n = int(float(lanes))
            if 1 <= n <= 6:
                lane_w = 3.5 if base in ("motorway", "trunk", "primary") else 3.0
                return max(n * lane_w, 3.0)
        except ValueError:
            pass
    w = DEFAULT_WIDTH.get(base, 5.0)
    if tags.get("oneway") == "yes" and base in ("residential", "unclassified", "tertiary"):
        w = min(w, 4.0)
    return w


def _is_bridge(tags: dict) -> bool:
    return tags.get("bridge", "no") not in ("no", "") or tags.get("tunnel", "no") not in ("no", "")


@dataclass
class RoadLine:
    xy: np.ndarray            # (n, 2) campioni ogni STEP m
    width: np.ndarray         # (n,)
    bridge: np.ndarray        # (n,) bool
    closed: bool
    start_node: int = -1      # id nodo incrocio (-1 = nessuno)
    end_node: int = -1
    name: str = ""


@dataclass
class RoadNetwork:
    lines: list[RoadLine]
    # campioni appiattiti
    xy: np.ndarray = field(default=None)
    width: np.ndarray = field(default=None)
    z: np.ndarray = field(default=None)
    grade: np.ndarray = field(default=None)
    tangent: np.ndarray = field(default=None)
    line_id: np.ndarray = field(default=None)
    offsets: list[int] = field(default_factory=list)
    junctions: dict[int, list[int]] = field(default_factory=dict)   # nodo -> indici campioni
    polygon: shapely.Geometry | None = None       # carreggiata
    shoulder: shapely.Geometry | None = None      # carreggiata + banchine
    _tree: cKDTree | None = None

    # ------------------------------------------------------------------
    def flatten(self) -> None:
        xs, ws, ts, ids, offs = [], [], [], [], []
        o = 0
        for k, ln in enumerate(self.lines):
            offs.append(o)
            xs.append(ln.xy)
            ws.append(ln.width)
            ts.append(_tangents(ln.xy, ln.closed))
            ids.append(np.full(len(ln.xy), k))
            o += len(ln.xy)
        self.offsets = offs
        self.xy = np.vstack(xs)
        self.width = np.concatenate(ws)
        self.tangent = np.vstack(ts)
        self.line_id = np.concatenate(ids)
        self.junctions = {}
        for k, ln in enumerate(self.lines):
            for node, idx in ((ln.start_node, offs[k]), (ln.end_node, offs[k] + len(ln.xy) - 1)):
                if node >= 0 and not ln.closed:
                    self.junctions.setdefault(node, []).append(idx)
        self._tree = cKDTree(self.xy)
        self._add_crossings()

    def _add_crossings(self) -> None:
        """Strade che si incrociano sulla mappa senza un nodo OSM in comune: se nessuna delle due è un
        ponte o una galleria, l'incrocio diventa un incrocio vero (stessa quota)."""
        bridge = np.concatenate([ln.bridge for ln in self.lines])
        segs, owner = [], []
        for k, ln in enumerate(self.lines):
            o, n = self.offsets[k], len(ln.xy)
            rng = range(n) if ln.closed else range(n - 1)
            for i in rng:
                j = (i + 1) % n
                segs.append(LineString([ln.xy[i], ln.xy[j]]))
                owner.append((k, o + i, o + j))
        self.pending_crossings = []
        self.overpasses = []
        if len(segs) < 2:
            return
        tree = shapely.STRtree(segs)
        pairs = tree.query(segs, predicate="intersects")
        jpos = np.array([self.xy[v[0]] for v in self.junctions.values()]) if self.junctions else np.zeros((0, 2))
        seen = set()
        key = -1
        for a, b in pairs.T:
            ka, ia, ja = owner[a]
            kb, ib, jb = owner[b]
            if ka >= kb:
                continue
            x = segs[a].intersection(segs[b])
            if x.geom_type != "Point":
                continue
            p = np.array(x.coords[0])
            if len(jpos) and np.hypot(*(jpos - p).T).min() < 3.0:
                continue  # è già un incrocio
            sa = ia if np.hypot(*(self.xy[ia] - p)) <= np.hypot(*(self.xy[ja] - p)) else ja
            sb = ib if np.hypot(*(self.xy[ib] - p)) <= np.hypot(*(self.xy[jb] - p)) else jb
            tag = (ka, kb, round(p[0]), round(p[1]))
            if tag in seen:
                continue
            seen.add(tag)
            if bridge[sa] or bridge[sb]:
                # ponte o galleria: si decide dopo, guardando i profili (vedi solve_profile)
                self.pending_crossings.append((sa, sb, p))
                continue
            self.junctions[key] = [sa, sb]
            jpos = np.vstack([jpos, p[None]])
            key -= 1
        # capolinea che toccano un'altra strada senza nodo comune in OSM: si collegano
        member = {i for v in self.junctions.values() if len(v) >= 2 for i in v}
        for k, ln in enumerate(self.lines):
            if ln.closed:
                continue
            o, n = self.offsets[k], len(ln.xy)
            for e in (o, o + n - 1):
                if e in member or bridge[e]:
                    continue
                cand = self._tree.query_ball_point(self.xy[e], float(self.width[e]) / 2 + 2.0)
                cand = [c for c in cand if self.line_id[c] != k and not bridge[c]]
                if not cand:
                    continue
                c = min(cand, key=lambda c: np.hypot(*(self.xy[c] - self.xy[e])))
                if np.hypot(*(self.xy[c] - self.xy[e])) > float(self.width[c]) / 2 + 1.0:
                    continue
                node = next((kk for kk, v in self.junctions.items() if e in v), None)
                if node is None:
                    self.junctions[key] = [e, c]
                    key -= 1
                else:
                    self.junctions[node] = [c] + [x for x in self.junctions[node]]
                member.update((e, c))

    def edges(self) -> np.ndarray:
        e = []
        for k, ln in enumerate(self.lines):
            o, n = self.offsets[k], len(ln.xy)
            a = np.arange(o, o + n - 1)
            e.append(np.column_stack([a, a + 1]))
            if ln.closed and n > 2:
                e.append(np.array([[o + n - 1, o]]))
        if not e:
            return np.zeros((0, 2), dtype=int)
        e = np.vstack(e)
        # i campioni che coincidono in un incrocio sono lo stesso punto: un solo nodo da cui partono i rami
        canon = np.arange(len(self.xy))
        for idxs in self.junctions.values():
            for a in idxs[1:]:
                canon[a] = canon[idxs[0]]
        e = canon[e]
        e = e[e[:, 0] != e[:, 1]]
        return np.unique(np.sort(e, axis=1), axis=0)

    # ------------------------------------------------------------------
    def solve_profile(self, z_raw: np.ndarray, wavelength: float = 60.0, iterations: int = 3,
                      design: float = 0.0) -> None:
        """Livella le quote: min Σ w_i (z_i - z_raw_i)² + μ ||L z||²  (L = laplaciano della rete).

        Ponti e gallerie che incrociano un'altra strada: se dopo una prima soluzione le due quote
        distano meno di 2 m si tratta l'incrocio a raso (dato OSM ambiguo o ponticello); altrimenti è
        un vero sovrappasso, che in questa versione non si può rappresentare e viene segnalato.

        `design` > 0 attiva il profilo "di progetto": livellette a pendenza costante raccordate da archi
        parabolici, come nelle strade vere (vedi `_d3_rows`)."""
        self.design = design
        self._solve(z_raw, wavelength, iterations)
        pend = getattr(self, "pending_crossings", [])
        if pend:
            key = min([k for k in self.junctions if k < 0], default=0) - 1
            for sa, sb, p in pend:
                if abs(self.z[sa] - self.z[sb]) < 2.0:
                    self.junctions[key] = [sa, sb]
                    key -= 1
                else:
                    self.overpasses.append(p)
            self.pending_crossings = []
            self._solve(z_raw, wavelength, iterations)
        self._blend_side_roads()

    def _blend_side_roads(self, length: float = 15.0) -> None:
        """Strade laterali (primi metri delle vie che incrociano il percorso): partono dalla quota e con la
        pendenza che la principale ha nella loro direzione e arrivano al loro profilo con una curva di
        Hermite lunga da `length` a 40 m (più lunga se la pendenza cambia molto). La principale non viene
        toccata (niente piano comune né vincolo di quota con le laterali). Prima una laterale al 6% che
        entrava di sbieco in una strada al 16% faceva uno spigolo di 14 cm all'incrocio."""
        if not any(ln.name == "laterale" for ln in self.lines):
            return
        member = {}
        for v in self.junctions.values():
            for i in v:
                member.setdefault(i, []).extend(x for x in v if x != i)
        is_main = ~np.array([ln.name == "laterale" for ln in self.lines])[self.line_id]
        main_tree = cKDTree(self.xy[is_main])
        main_half = self.width[is_main] / 2 + SHOULDER
        for k, ln in enumerate(self.lines):
            if ln.name != "laterale" or ln.closed:
                continue
            o, n = self.offsets[k], len(ln.xy)
            if n < 5:
                continue
            for end, step in ((o, 1), (o + n - 1, -1)):
                others = [x for x in member.get(end, []) if self.line_id[x] != k]
                if not others:
                    continue
                j = others[0]
                kj = int(self.line_id[j])
                oj, nj = self.offsets[kj], len(self.lines[kj].xy)
                a_, b_ = max(j - 2, oj), min(j + 2, oj + nj - 1)
                if b_ == a_:
                    continue
                t = self.xy[b_] - self.xy[a_]
                L = max(float(np.hypot(*t)), 1e-9)
                g_main = (self.z[b_] - self.z[a_]) / L                # pendenza lungo la principale
                t = t / L
                seq = np.arange(end, end + step * n, step)
                # campioni della laterale che stanno sulla carreggiata/banchina della principale: lì vale la
                # superficie della principale (vedi height); il raccordo parte dal primo campione fuori, con
                # quota e pendenza della superficie vera della principale in quel punto (continuità)
                dm, jm = main_tree.query(self.xy[seq])
                inside = dm <= main_half[jm]
                q0 = int(np.argmax(~inside)) if (~inside).any() else len(seq)
                if q0 + 3 >= len(seq):
                    continue
                self.z[seq[:q0]] = self.height(self.xy[seq[:q0]])
                seq = seq[max(q0 - 1, 0):]
                end = int(seq[0])
                u = self.xy[seq[1]] - self.xy[seq[0]]
                u = u / max(float(np.hypot(*u)), 1e-9)
                zz = self.height(np.array([self.xy[end] - u * 1.0, self.xy[end]]))
                z0, g0 = float(zz[1]), float(zz[1] - zz[0])
                n_ = len(seq)
                # lunghezza del raccordo: più lunga se la pendenza cambia molto (25% -> 25 m), al massimo
                # fin quasi alla fine della laterale
                g_far = (self.z[seq[-1]] - self.z[seq[-3]]) / (2 * STEP)
                Lr = float(np.clip(abs(g_far - g0) * 100.0, length, 40.0))
                mm = int(min(Lr / STEP, n_ - 3))
                if mm < 2:
                    continue
                e_ = seq[mm]
                g1 = (self.z[seq[mm + 1]] - self.z[seq[mm - 1]]) / (2 * STEP)
                idx = seq[:mm + 1]
                sdist = np.r_[0, np.cumsum(np.hypot(*np.diff(self.xy[idx], axis=0).T))]
                Ls = max(float(sdist[-1]), 1e-9)
                tt = sdist / Ls
                # curva di Hermite: quota e pendenza della principale all'inizio, della laterale alla fine
                h00, h10 = 2 * tt ** 3 - 3 * tt ** 2 + 1, tt ** 3 - 2 * tt ** 2 + tt
                h01, h11 = -2 * tt ** 3 + 3 * tt ** 2, tt ** 3 - tt ** 2
                self.z[idx] = h00 * z0 + h10 * Ls * g0 + h01 * self.z[e_] + h11 * Ls * g1
        self.grade = self._grades()

    def _solve(self, z_raw: np.ndarray, wavelength: float, iterations: int) -> None:
        n = len(z_raw)
        e = self.edges()
        if len(e) == 0:
            self.z = z_raw.astype(float)
            self.grade = np.zeros(n)
            return
        A = sp.coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n))
        A = ((A + A.T) > 0).astype(float)
        deg = np.asarray(A.sum(axis=1)).ravel()
        L = sp.diags(deg) - A
        mu = (wavelength / (2 * math.pi * STEP)) ** 4
        # i campioni di incrocio sono vincolati a coincidere: rigidità alta sui loro collegamenti
        J = sp.lil_matrix((n, n))
        for idxs in self.junctions.values():
            if self._is_side_junction(idxs):
                continue          # la laterale segue la principale (_blend_side_roads), non la tira
            for a in idxs[1:]:
                b = idxs[0]
                J[a, a] += 1
                J[b, b] += 1
                J[a, b] -= 1
                J[b, a] -= 1
        J = J.tocsr() * 1e4
        LL = (L.T @ L).tocsr()
        # incroci piani: i campioni vicini a un incrocio (di tutte le strade che vi arrivano) devono
        # stare su un piano comune z = z_centro + g·(p - p_centro), con g incognita (2 valori per incrocio)
        rows, cols, vals = [], [], []
        r_i = 0
        njx = 0
        zone_all = np.zeros(n, dtype=bool)
        for idxs in self.junctions.values():
            if not self._is_real_junction(idxs):
                continue
            c = idxs[0]
            rad = self._core_radius(idxs)
            zone = [i for i in self._tree.query_ball_point(self.xy[c], rad) if i != c]
            if self._is_side_junction(idxs):
                # strada laterale: niente piano comune (piegherebbe il percorso verso una laterale ripida);
                # la laterale si raccorda alla principale in _blend_side_roads
                zone_all[zone] = True
                zone_all[c] = True
                continue
            gx, gy = n + 2 * njx, n + 2 * njx + 1
            njx += 1
            for i in zone:
                d = self.xy[i] - self.xy[c]
                rows += [r_i] * 4
                cols += [i, c, gx, gy]
                vals += [1.0, -1.0, -d[0], -d[1]]
                r_i += 1
            zone_all[zone] = True
            zone_all[c] = True
        self.junction_zone = zone_all
        N = n + 2 * njx
        bridge = np.concatenate([ln.bridge for ln in self.lines])
        w = np.where(bridge, 1e-4, 1.0)
        z = z_raw.astype(float)
        pad = sp.csr_matrix((N - n, N - n))
        base = sp.block_diag([mu * LL + J, pad + sp.identity(N - n) * 1e-2]).tocsr()
        if r_i:
            C = sp.coo_matrix((vals, (rows, cols)), shape=(r_i, N)).tocsr()
            base = base + 100.0 * (C.T @ C)
        design = getattr(self, "design", 0.0)
        D3 = self._d3_rows(n, N, order=2) if design > 0 else None
        omega = None
        for it in range(iterations if design <= 0 else max(iterations, 25)):
            W = sp.block_diag([sp.diags(w), sp.csr_matrix((N - n, N - n))])
            M = W + base
            if D3 is not None and it > 0:
                # minimi quadrati ripesati per la norma L1 della seconda differenza: la pendenza resta
                # costante a tratti (livellette) e cambia in pochi punti; il termine quadratico con
                # lunghezza d'onda corta arrotonda poi i cambi di pendenza (raccordi verticali)
                M = M + D3.T @ sp.diags(omega) @ D3
            sol = spsolve(M.tocsc(), np.r_[w * z_raw, np.zeros(N - n)])
            z = sol[:n]
            r = np.abs(z_raw - z)
            # i campioni molto lontani dal profilo (edifici nel DSM, muri, scarpate) pesano meno
            w = np.where(bridge, 1e-4, np.where(r > 1.5, 1.5 / np.maximum(r, 1e-6), 1.0))
            if D3 is not None:
                omega = design / np.maximum(np.abs(D3 @ sol), 2e-5)
        self.z = z
        self.grade = self._grades()
        self._crown_factor()
        self._lateral_slopes(sol[n:].reshape(-1, 2) if N > n else np.zeros((0, 2)))
        self._superelevation()

    def _superelevation(self, runoff_sigma: float = 12.0) -> None:
        """Pendenza trasversale delle due metà della carreggiata (slope_l, slope_r: variazione di quota per
        metro allontanandosi dall'asse; negativa = scende).

        Rettifilo: schiena d'asino, -2,5% da entrambe le parti. Curva: pendenza unica verso l'interno,
        dal 2,5% (raggio ≥ 437 m) al 7% (raggio ≤ 45 m), interpolata con 1/R come negli abachi del
        DM 5/11/2001. Passaggio graduale (prima ruota la metà esterna, poi tutta la sezione) su ~40 m.
        Negli incroci niente sopraelevazione."""
        n = len(self.xy)
        q = np.zeros(n)
        for k, ln in enumerate(self.lines):
            o, m = self.offsets[k], len(ln.xy)
            if m < 7:
                continue
            kap = signed_curvature(ln.xy, ln.closed)
            R = 1 / np.maximum(np.abs(kap), 1e-9)
            ic = 2.5 + 4.5 * (1 / R - 1 / 437.0) / (1 / 45.0 - 1 / 437.0)
            ic = np.where(R < 437.0, np.clip(ic, 2.5, 7.0), 0.0) / 100.0
            qq = np.sign(kap) * ic                     # > 0: curva a sinistra (interno a sinistra)
            jz = getattr(self, "junction_zone", np.zeros(n, bool))[o:o + m]
            qq[jz] = 0.0
            sig = runoff_sigma / STEP
            q[o:o + m] = gaussian_filter1d(qq, sig, mode="wrap" if ln.closed else "nearest")
        c = CROWN * getattr(self, "crown_fac", np.ones(n))
        a = np.abs(q)
        # metà interna: resta in discesa (-c) finché |q| < c, poi scende con -|q|
        inner = -np.maximum(c, a)
        # metà esterna: da -c ruota fino a +c (|q| fino a c), poi sale con +|q|
        outer = np.where(a <= c, -c + 2 * a, a)
        left_inner = q > 0
        self.slope_l = np.where(left_inner, inner, np.where(q < 0, outer, -c))
        self.slope_r = np.where(left_inner, outer, np.where(q < 0, inner, -c))
        self.superelev = q

    def _d3_rows(self, n: int, N: int, order: int = 3) -> sp.csr_matrix:
        """Differenze di ordine 2 o 3 lungo ogni strada."""
        coef = {2: [1.0, -2.0, 1.0], 3: [-1.0, 3.0, -3.0, 1.0]}[order]
        k_ = len(coef)
        rows, cols, vals = [], [], []
        r = 0
        for k, ln in enumerate(self.lines):
            o, m = self.offsets[k], len(ln.xy)
            if m < k_:
                continue
            rng = range(m) if ln.closed else range(m - k_ + 1)
            for i in rng:
                idx = [o + (i + j) % m for j in range(k_)]
                rows += [r] * k_
                cols += idx
                vals += coef
                r += 1
        return sp.coo_matrix((vals, (rows, cols)), shape=(r, N)).tocsr()

    def _lateral_slopes(self, grads: np.ndarray, ramp: float = 6.0) -> None:
        """Pendenza laterale del piano di ogni incrocio, per ogni campione vicino (usata da height()):
        così, dentro l'incrocio, tutte le strade descrivono lo stesso piano anche fuori dal loro asse."""
        n = len(self.xy)
        nrm = np.column_stack([-self.tangent[:, 1], self.tangent[:, 0]])
        acc_w = np.zeros(n)
        acc_l = np.zeros(n)
        k = 0
        for idxs in self.junctions.values():
            if not self._is_real_junction(idxs) or self._is_side_junction(idxs):
                continue          # stesso elenco (e stesso ordine) dei piani risolti in _solve
            g = grads[k].copy() if k < len(grads) else np.zeros(2)
            k += 1
            gn = float(np.hypot(*g))
            if gn > 0.30:
                g *= 0.30 / gn
            c = idxs[0]
            rad = self._core_radius(idxs)
            zone = np.array(self._tree.query_ball_point(self.xy[c], rad + ramp))
            dist = np.hypot(*(self.xy[zone] - self.xy[c]).T)
            t = np.clip((dist - rad) / ramp, 0.0, 1.0)
            alpha = 1.0 - t * t * (3 - 2 * t)
            acc_w[zone] += alpha
            acc_l[zone] += alpha * (nrm[zone] @ g)
        self.lateral = acc_l / np.maximum(acc_w, 1.0)

    def _is_side_junction(self, idxs: list[int]) -> bool:
        """Incrocio con una strada laterale (primi metri delle vie che incrociano il percorso): niente piano
        comune né vincolo di quota, la laterale si raccorda da sola (_blend_side_roads)."""
        return any(self.lines[int(self.line_id[i])].name == "laterale" for i in idxs)

    def _is_real_junction(self, idxs: list[int]) -> bool:
        """Incrocio vero = almeno tre rami. Due soli rami sono la stessa strada spezzata in OSM
        (o un incrocio fra due strade che si toccano senza nodo comune: due rami ciascuna)."""
        arms = 0
        for i in idxs:
            ln = self.lines[int(self.line_id[i])]
            o = self.offsets[int(self.line_id[i])]
            at_end = i in (o, o + len(ln.xy) - 1) and not ln.closed
            arms += 1 if at_end else 2
        return arms >= 3

    def _core_radius(self, idxs: list[int]) -> float:
        return float(self.width[idxs].max()) / 2 + 1.5

    def _crown_factor(self) -> None:
        """Pendenza trasversale nulla dentro gli incroci, che cresce gradualmente nei 6 m successivi."""
        f = np.ones(len(self.xy))
        for idxs in self.junctions.values():
            if not self._is_real_junction(idxs):
                continue
            c = self.xy[idxs[0]]
            rad = self._core_radius(idxs)
            d = np.hypot(*(self.xy - c).T)
            t = np.clip((d - rad) / 6.0, 0.0, 1.0)
            f = np.minimum(f, t * t * (3 - 2 * t))
        self.crown_fac = f

    def _grades(self) -> np.ndarray:
        g = np.zeros(len(self.z))
        for k, ln in enumerate(self.lines):
            o, n = self.offsets[k], len(ln.xy)
            z = self.z[o:o + n]
            if n < 2:
                continue
            if ln.closed:
                g[o:o + n] = (np.roll(z, -1) - np.roll(z, 1)) / (2 * STEP)
            else:
                g[o:o + n] = np.gradient(z, STEP)
        return g

    # ------------------------------------------------------------------
    def _neighbors(self) -> tuple[np.ndarray, np.ndarray]:
        """Indice del campione precedente e successivo sulla stessa linea (-1 se non esiste)."""
        prev = np.arange(len(self.xy)) - 1
        nxt = np.arange(len(self.xy)) + 1
        for k, ln in enumerate(self.lines):
            o, n = self.offsets[k], len(ln.xy)
            prev[o] = o + n - 1 if ln.closed else -1
            nxt[o + n - 1] = o if ln.closed else -1
        return prev, nxt

    def height(self, pts: np.ndarray, clamp_offset: bool = True, k: int = 8,
               sigma: float = 3.0) -> np.ndarray:
        """Quota della superficie stradale nei punti `pts` (m, coordinate locali).

        Per ogni strada vicina si proietta il punto sull'asse (segmento fra due campioni) e si prende
        la quota lì, meno la pendenza trasversale. Fra strade diverse (incroci) si fa una media pesata
        con la distanza: il risultato è continuo e non mescola i due lati di un tornante."""
        pts = np.atleast_2d(np.asarray(pts, dtype=float))
        if not hasattr(self, "_prev_next"):
            self._prev_next = self._neighbors()
        prev, nxt = self._prev_next
        k = min(k, len(self.xy))
        _, idx = self._tree.query(pts, k=k)
        if k == 1:
            idx = idx[:, None]
        # segmenti candidati: (campione, successivo) e (precedente, campione)
        a = np.concatenate([idx, prev[idx]], axis=1)
        b = np.concatenate([nxt[idx], idx], axis=1)
        valid = (a >= 0) & (b >= 0)
        # all'estremità di una linea aperta il "segmento" si riduce al solo campione
        a = np.where(valid, a, np.concatenate([idx, idx], axis=1))
        b = np.where(valid, b, a)
        pa, pb = self.xy[a], self.xy[b]
        ab = pb - pa
        L2 = (ab ** 2).sum(axis=2)
        t = np.where(L2 > 1e-12, ((pts[:, None, :] - pa) * ab).sum(axis=2) / np.maximum(L2, 1e-12), 0.0)
        t = np.clip(t, 0.0, 1.0)
        foot = pa + ab * t[..., None]
        d = np.hypot(*(pts[:, None, :] - foot).transpose(2, 0, 1))
        zc = self.z[a] * (1 - t) + self.z[b] * t
        half = (self.width[a] * (1 - t) + self.width[b] * t) / 2 + SHOULDER
        aoff = np.minimum(d, half) if clamp_offset else d
        # spostamento con segno rispetto all'asse (> 0 a sinistra)
        L = np.sqrt(np.maximum(L2, 1e-12))
        tx = np.where(L2 > 1e-12, ab[..., 0] / L, self.tangent[a][..., 0])
        ty = np.where(L2 > 1e-12, ab[..., 1] / L, self.tangent[a][..., 1])
        delta = pts[:, None, :] - foot
        soff = delta[..., 0] * -ty + delta[..., 1] * tx
        if clamp_offset:
            soff = np.clip(soff, -half, half)
        sl, sr = getattr(self, "slope_l", None), getattr(self, "slope_r", None)
        if sl is not None:
            # sezione trasversale: schiena d'asino in rettilineo, pendenza unica verso l'interno in curva
            sL = sl[a] * (1 - t) + sl[b] * t
            sR = sr[a] * (1 - t) + sr[b] * t
            zk = zc + np.where(soff > 0, sL, sR) * aoff
        else:
            cf = getattr(self, "crown_fac", None)
            cfac = 1.0 if cf is None else cf[a] * (1 - t) + cf[b] * t
            zk = zc - CROWN * cfac * aoff
        lat = getattr(self, "lateral", None)
        if lat is not None:
            # pendenza laterale del piano dell'incrocio
            zk = zk + (lat[a] * (1 - t) + lat[b] * t) * soff
        line = self.line_id[a]
        # per ogni linea vale solo il segmento più vicino
        dd = d
        same = line[:, :, None] == line[:, None, :]
        closer = (dd[:, None, :] < dd[:, :, None]) | ((dd[:, None, :] == dd[:, :, None]) &
                                                       (np.arange(dd.shape[1])[None, None, :] <
                                                        np.arange(dd.shape[1])[None, :, None]))
        best = ~np.any(same & closer, axis=2) & np.isfinite(dd)
        # media pesata con l'inverso della distanza (potenza 4): sull'asse di una strada vale solo
        # quella strada (quota = profilo livellato); fra due assi il raccordo è dolce.
        wk = np.exp(-(d / 15.0) ** 2) / (d ** 2 + 0.05 ** 2) ** 2
        wk = np.where(best, wk + 1e-30, 0.0)
        # sulla carreggiata (e banchina) del tracciato scelto conta solo il tracciato: le strade laterali
        # non devono piegarlo (dossi e avvallamenti negli incroci); si raccordano fuori dal suo bordo
        if not hasattr(self, "_is_side"):
            self._is_side = np.array([ln.name == "laterale" for ln in self.lines])
        if self._is_side.any():
            side = self._is_side[line]
            on_main = (~side & best & (d <= half)).any(axis=1)
            wk = np.where(side & on_main[:, None], 0.0, wk)
        return (wk * zk).sum(axis=1) / np.maximum(wk.sum(axis=1), 1e-300)

    # ------------------------------------------------------------------
    def build_polygons(self) -> None:
        quads = []
        for k, ln in enumerate(self.lines):
            o, n = self.offsets[k], len(ln.xy)
            xy, t, w = ln.xy, self.tangent[o:o + n], ln.width
            nrm = np.column_stack([-t[:, 1], t[:, 0]])
            left = xy + nrm * (w[:, None] / 2)
            right = xy - nrm * (w[:, None] / 2)
            rng = range(n) if ln.closed else range(n - 1)
            for i in rng:
                j = (i + 1) % n
                quads.append(Polygon([left[i], left[j], right[j], right[i]]))
        discs = []
        for node, idxs in self.junctions.items():
            p = self.xy[idxs[0]]
            r = float(self.width[idxs].max()) / 2
            discs.append(shapely.Point(p).buffer(r * 1.05, quad_segs=8))
        # estremità libere (strade cieche o tagliate dal bordo dell'area): niente da aggiungere
        geoms = [q if q.is_valid else q.buffer(0) for q in quads] + discs
        poly = shapely.union_all(geoms, grid_size=0.01)
        poly = poly.buffer(0.05, join_style="mitre").buffer(-0.05, join_style="mitre")  # chiude fessure
        self.polygon = shapely.simplify(poly, 0.03)
        self.shoulder = shapely.simplify(self.polygon.buffer(SHOULDER, join_style="round", quad_segs=4), 0.03)


def signed_curvature(xy: np.ndarray, closed: bool, h: int = 5) -> np.ndarray:
    """Curvatura con segno (1/m, > 0 = curva a sinistra) da tre punti a distanza h campioni (10 m)."""
    n = len(xy)
    i = np.arange(n)
    a = xy[(i - h) % n] if closed else xy[np.clip(i - h, 0, n - 1)]
    c = xy[(i + h) % n] if closed else xy[np.clip(i + h, 0, n - 1)]
    b = xy
    ab = np.hypot(*(b - a).T)
    bc = np.hypot(*(c - b).T)
    ca = np.hypot(*(a - c).T)
    cr = (b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]
    return 2 * cr / np.maximum(ab * bc * ca, 1e-9)


def _widen_curves(lines: list[RoadLine]) -> None:
    """Allargamento nei tornanti e nelle curve strette (come nelle strade vere, per far girare i mezzi
    lunghi): fino a 3 m in più, 60/R - 0,5 m, raccordato su una ventina di metri."""
    for ln in lines:
        if len(ln.xy) < 7:
            continue
        R = 1 / np.maximum(np.abs(signed_curvature(ln.xy, ln.closed)), 1e-9)
        extra = np.clip(60.0 / R - 0.5, 0.0, 3.0)
        extra = gaussian_filter1d(extra, 8.0 / STEP, mode="wrap" if ln.closed else "nearest")
        ln.width = ln.width + extra


def _tangents(xy: np.ndarray, closed: bool) -> np.ndarray:
    if len(xy) < 2:
        return np.array([[1.0, 0.0]])
    if closed:
        d = np.roll(xy, -1, axis=0) - np.roll(xy, 1, axis=0)
    else:
        d = np.gradient(xy, axis=0)
    n = np.linalg.norm(d, axis=1, keepdims=True)
    return d / np.maximum(n, 1e-9)


def resample(xy: np.ndarray, step: float, closed: bool) -> tuple[np.ndarray, np.ndarray]:
    """Ricampiona la polilinea a passo costante. Restituisce (punti, ascissa curvilinea dei punti originali)."""
    if closed:
        xy = np.vstack([xy, xy[:1]])
    seg = np.hypot(*np.diff(xy, axis=0).T)
    s = np.r_[0, np.cumsum(seg)]
    total = s[-1]
    if total < 1e-6:
        return xy[:1].copy(), s
    n = max(2, int(round(total / step)) + (0 if closed else 1))
    si = np.linspace(0, total, n, endpoint=not closed)
    out = np.column_stack([np.interp(si, s, xy[:, 0]), np.interp(si, s, xy[:, 1])])
    return out, s


def smooth_xy(xy: np.ndarray, sigma_m: float, step: float, closed: bool) -> np.ndarray:
    """Smussa gli spigoli della linea OSM. Le estremità aperte restano ferme (riflessione dispari)."""
    sig = sigma_m / step
    if len(xy) < 4 or sig < 0.3:
        return xy
    if closed:
        return gaussian_filter1d(xy, sig, axis=0, mode="wrap")
    pad = int(4 * sig) + 1
    pad = min(pad, len(xy) - 1)
    head = 2 * xy[0] - xy[pad:0:-1]
    tail = 2 * xy[-1] - xy[-2:-pad - 2:-1]
    ext = np.vstack([head, xy, tail])
    sm = gaussian_filter1d(ext, sig, axis=0, mode="nearest")
    return sm[len(head):len(head) + len(xy)]


def _line_from_polyline(xy: np.ndarray, widths: np.ndarray, bridge: np.ndarray, closed: bool,
                        smooth_sigma: float | None = None) -> RoadLine:
    """Da polilinea OSM (con attributi per vertice) a RoadLine smussata e ricampionata."""
    dense, s_orig = resample(xy, 0.5, closed)
    # attributi per vertice -> per campione (si prende il tratto che contiene il campione)
    s_dense = np.arange(len(dense)) * (s_orig[-1] / max(len(dense) - (0 if closed else 1), 1))
    seg_idx = np.clip(np.searchsorted(s_orig, s_dense, side="right") - 1, 0, len(widths) - 1)
    w_dense = widths[seg_idx]
    b_dense = bridge[seg_idx]
    sig = smooth_sigma if smooth_sigma is not None else float(np.clip(np.median(w_dense) * 0.8, 2.5, 8.0))
    dense = smooth_xy(dense, sig, 0.5, closed)
    out, _ = resample(dense, STEP, closed)
    # attributi ai campioni finali (vicino più prossimo lungo la linea)
    j = np.clip(np.round(np.linspace(0, len(dense) - 1, len(out))).astype(int), 0, len(dense) - 1)
    w = gaussian_filter1d(w_dense[j].astype(float), 2.5, mode="wrap" if closed else "nearest")
    b = b_dense[j]
    # un ponte si estende di qualche metro oltre le spalle
    if b.any():
        b = maximum_filter1d(b.astype(np.uint8), size=5, mode="wrap" if closed else "nearest") > 0
    return RoadLine(out, w, b, closed)


# ---------------------------------------------------------------------------
# costruzione della rete
# ---------------------------------------------------------------------------

@dataclass
class DriveLine:
    """Linea di guida: il tracciato nell'ordine di percorrenza (per partenze, tempi, mappa)."""
    xy: np.ndarray
    closed: bool
    z: np.ndarray | None = None
    tangent: np.ndarray | None = None
    width: np.ndarray | None = None

    def finish(self, net: "RoadNetwork") -> None:
        self.tangent = _tangents(self.xy, self.closed)
        self.z = net.height(self.xy)
        _, i = net._tree.query(self.xy)
        self.width = net.width[i]


def _widen(lines: list[RoadLine], extra: float) -> None:
    """Allargamento richiesto dall'utente (m in più per ogni strada). Si applica dopo la smussatura,
    così l'asse delle curve resta quello della strada reale."""
    if extra:
        for ln in lines:
            ln.width = ln.width + float(extra)


def network_from_route(route_xy: np.ndarray, point_ways: np.ndarray | None, ways: dict[int, Way],
                       closed: bool, extra_width: float = 0.0,
                       stubs: list[tuple[np.ndarray, int]] | None = None,
                       narrow=None) -> tuple[RoadNetwork, DriveLine]:
    """Rete dei tratti di strada percorsi (ognuno una volta sola, anche se il percorso ci passa due
    volte) + linea di guida nell'ordine di percorrenza. `stubs`: primi metri delle strade laterali
    (polilinea locale che parte dal percorso, way OSM), così gli incroci hanno la loro forma vera.
    `narrow(lines)`: restringe la carreggiata dove case e ortofoto lo chiedono (mesh/larghezza.py); si chiama
    prima delle laterali (che partono dal bordo vero) e di nuovo dopo l'allargamento nelle curve."""
    xy = np.asarray(route_xy, dtype=float)
    pw = np.full(len(xy), -1, dtype=np.int64) if point_ways is None else np.asarray(point_ways)
    if closed and np.hypot(*(xy[0] - xy[-1])) < 0.1:
        xy, pw = xy[:-1], pw[:-1]
    n = len(xy)
    # nodi: posizioni arrotondate al centimetro
    keys = [tuple(np.round(p * 100).astype(np.int64)) for p in xy]
    node_of: dict[tuple, int] = {}
    nid = np.array([node_of.setdefault(k, len(node_of)) for k in keys])
    pos = np.zeros((len(node_of), 2))
    pos[nid] = xy
    # lati unici (non orientati) con la way OSM del tratto
    edges: dict[tuple[int, int], int] = {}
    rng = range(n) if closed else range(n - 1)
    for i in rng:
        j = (i + 1) % n
        a, b = int(nid[i]), int(nid[j])
        if a == b:
            continue
        edges.setdefault((min(a, b), max(a, b)), int(pw[j]))
    adj: dict[int, list[int]] = {}
    for a, b in edges:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    junction = {v for v, nb in adj.items() if len(nb) != 2}
    used: set[tuple[int, int]] = set()
    lines: list[RoadLine] = []

    def chain_from(start: int, nxt: int) -> list[int]:
        ch = [start, nxt]
        used.add((min(start, nxt), max(start, nxt)))
        while ch[-1] not in junction and ch[-1] != ch[0]:
            cur, prev = ch[-1], ch[-2]
            cand = [v for v in adj[cur] if v != prev and (min(cur, v), max(cur, v)) not in used]
            if not cand:
                break
            used.add((min(cur, cand[0]), max(cur, cand[0])))
            ch.append(cand[0])
        return ch

    chains = []
    for v in sorted(junction):
        for w in adj[v]:
            if (min(v, w), max(v, w)) not in used:
                chains.append(chain_from(v, w))
    for (a, b) in list(edges):
        if (a, b) not in used:  # anello senza incroci
            chains.append(chain_from(a, b))
    for ch in chains:
        is_loop = ch[0] == ch[-1] and ch[0] not in junction
        nodes = ch[:-1] if is_loop else ch
        pxy = pos[nodes]
        ew = [edges[(min(a, b), max(a, b))] for a, b in zip(ch[:-1], ch[1:])]
        ew = np.array(ew + [ew[-1]]) if not is_loop else np.array(ew)
        widths = np.array([_parse_width(ways[w].tags) if w in ways else 5.0 for w in ew])
        bridge = np.array([_is_bridge(ways[w].tags) if w in ways else False for w in ew])
        if len(pxy) < 2 or (is_loop and len(pxy) < 3):
            continue
        ln = _line_from_polyline(pxy, widths, bridge, is_loop)
        if not is_loop:
            ln.start_node = int(ch[0]) if ch[0] in junction else -1
            ln.end_node = int(ch[-1]) if ch[-1] in junction else -1
        lines.append(ln)
    if narrow is not None:
        narrow(lines)
    w_med = float(np.median(np.concatenate([ln.width for ln in lines]))) if lines else 5.0
    main_xy = np.vstack([ln.xy for ln in lines]) if lines else np.zeros((0, 2))
    main_w = np.concatenate([ln.width for ln in lines]) if lines else np.zeros(0)
    main_tree = cKDTree(main_xy) if len(main_xy) else None
    for sxy, w in stubs or []:
        sxy = np.asarray(sxy, float)
        if len(sxy) < 2 or main_tree is None:
            continue
        # la laterale comincia al bordo della strada principale (30 cm dentro): se partisse dall'asse le
        # due superfici si sovrapporrebbero per metà carreggiata con quote un po' diverse (spigolo)
        _, j = main_tree.query(sxy[0])
        cut = max(float(main_w[j]) / 2 - 0.3, 0.0)
        ls = LineString(sxy)
        if ls.length - cut < 3 * STEP:
            continue
        sxy = np.asarray(shapely.ops.substring(ls, cut, ls.length).coords)
        tags = ways[w].tags if w in ways else {}
        n_ = len(sxy)
        ln = _line_from_polyline(sxy, np.full(n_, _parse_width(tags)), np.full(n_, _is_bridge(tags)), False)
        ln.name = "laterale"
        lines.append(ln)
    _widen(lines, extra_width)
    _widen_curves(lines)
    if narrow is not None:
        narrow(lines)
    net = RoadNetwork(lines)
    net.flatten()
    # linea di guida: il percorso nell'ordine, smussato come le strade
    dense, _ = resample(xy, 0.5, closed)
    dense = smooth_xy(dense, float(np.clip(w_med * 0.8, 2.5, 8.0)), 0.5, closed)
    drive, _ = resample(dense, STEP, closed)
    return net, DriveLine(drive, closed)


def _route_samples(net: RoadNetwork, drive_xy: np.ndarray, s: float, radius: float):
    """Campioni del tracciato (non delle laterali) vicini al punto a `s` metri lungo il percorso, con la loro
    distanza lungo la linea da quel punto."""
    i = int(np.clip(round(s / STEP), 0, len(drive_xy) - 1))
    p = drive_xy[i]
    main = np.flatnonzero(~np.array([ln.name == "laterale" for ln in net.lines])[net.line_id])
    if not len(main):
        return np.zeros(0, int), np.zeros(0)
    j = main[int(np.argmin(np.hypot(*(net.xy[main] - p).T)))]
    k = int(net.line_id[j])
    o, n = net.offsets[k], len(net.lines[k].xy)
    idx = np.arange(o, o + n)
    along = np.abs(idx - j) * STEP
    if net.lines[k].closed:
        along = np.minimum(along, n * STEP - along)
    sel = along <= radius
    return idx[sel], along[sel]


def apply_edits(net: RoadNetwork, drive_xy: np.ndarray, correzioni=(), ponti_manuali=(), senza_ponte=()) -> None:
    """Modifiche dell'editor: correzioni di quota (raccordo a coseno di 30 m per lato) e tratti segnati
    o tolti come ponte, prima del calcolo del profilo (i ponti) e dopo (le quote)."""
    for c in ponti_manuali or ():
        for s in np.arange(c["da"], c["a"] + STEP, STEP):
            idx, _ = _route_samples(net, drive_xy, s, 0.0)
            for i in idx:
                k = int(net.line_id[i])
                net.lines[k].bridge[i - net.offsets[k]] = True
    for c in senza_ponte or ():
        for s in np.arange(c["da"], c["a"] + STEP, STEP):
            idx, _ = _route_samples(net, drive_xy, s, 0.0)
            for i in idx:
                k = int(net.line_id[i])
                net.lines[k].bridge[i - net.offsets[k]] = False


def apply_height_corrections(net: RoadNetwork, drive_xy: np.ndarray, correzioni=(), radius: float = 30.0) -> None:
    for c in correzioni or ():
        idx, along = _route_samples(net, drive_xy, c["s"], radius)
        w = 0.5 + 0.5 * np.cos(np.pi * np.clip(along / radius, 0, 1))
        net.z[idx] += c["dz"] * w
    if correzioni:
        net.grade = net._grades()


def drive_from_line(net: RoadNetwork, k: int) -> DriveLine:
    ln = net.lines[k]
    return DriveLine(ln.xy.copy(), ln.closed)


def network_from_area(highways: list[Way], poly_local: Polygon, frame, include_extra: bool,
                      extra_width: float = 0.0) -> RoadNetwork:
    """Tutte le strade percorribili dentro il poligono, spezzate agli incroci."""
    sel = [w for w in highways if is_drivable(w.tags, include_extra)]
    count: dict[int, int] = {}
    for w in sel:
        ids = w.node_ids
        for nid in set(ids.tolist()):
            count[nid] = count.get(nid, 0) + 1
        for nid in (int(ids[0]), int(ids[-1])):
            count[nid] = count.get(nid, 0) + 1
    shapely.prepare(poly_local)
    pieces: list[dict] = []
    for w in sel:
        xy = frame.lonlat_array_to_local(w.lonlat)
        ids = w.node_ids
        cut = [i for i in range(len(ids)) if i in (0, len(ids) - 1) or count.get(int(ids[i]), 0) >= 2]
        width = _parse_width(w.tags)
        br = _is_bridge(w.tags)
        for a, b in zip(cut[:-1], cut[1:]):
            piece = xy[a:b + 1]
            if len(piece) < 2:
                continue
            ls = LineString(piece)
            if not poly_local.intersects(ls):
                continue
            inside = poly_local.contains(ls)
            parts = [ls] if inside else [g for g in getattr(ls.intersection(poly_local), "geoms",
                                                             [ls.intersection(poly_local)])
                                         if g.geom_type == "LineString" and g.length > 1.0]
            for g in parts:
                pxy = np.asarray(g.coords)
                if g.length < 3.0:
                    continue
                n = len(pxy)
                # il nodo di incrocio vale solo se l'estremità non è stata tagliata dal poligono
                sn = int(ids[a]) if np.hypot(*(pxy[0] - xy[a])) < 0.05 else -1
                en = int(ids[b]) if np.hypot(*(pxy[-1] - xy[b])) < 0.05 else -1
                pieces.append({"xy": pxy, "w": np.full(n, width), "b": np.full(n, br), "s": sn, "e": en,
                               "name": w.tags.get("name", "")})
    pieces = _merge_pieces(pieces)
    lines: list[RoadLine] = []
    for pc in pieces:
        closed = pc["s"] >= 0 and pc["s"] == pc["e"] and len(pc["xy"]) > 3
        xyp = pc["xy"][:-1] if closed else pc["xy"]
        ln = _line_from_polyline(xyp, pc["w"][:len(xyp)], pc["b"][:len(xyp)], closed)
        ln.name = pc["name"]
        if not closed:
            ln.start_node, ln.end_node = pc["s"], pc["e"]
        lines.append(ln)
    if not lines:
        raise ValueError("Nessuna strada percorribile nell'area")
    _widen(lines, extra_width)
    _widen_curves(lines)
    net = RoadNetwork(lines)
    net.flatten()
    return net


def _merge_pieces(pieces: list[dict]) -> list[dict]:
    """Unisce i pezzi di strada che si continuano in un nodo dove arrivano solo loro due (OSM spezza le
    vie in punti qualsiasi): così curve e tornanti vengono smussati come un'unica strada."""
    changed = True
    while changed:
        changed = False
        count: dict[int, list[int]] = {}
        for k, pc in enumerate(pieces):
            for node in (pc["s"], pc["e"]):
                if node >= 0:
                    count.setdefault(node, []).append(k)
        for node, ks in count.items():
            if len(ks) != 2 or ks[0] == ks[1]:
                continue
            a, b = pieces[ks[0]], pieces[ks[1]]

            def oriented(pc, at_end):  # restituisce il pezzo orientato in modo che `node` sia alla fine
                if (pc["e"] == node) == at_end:
                    return pc
                return {"xy": pc["xy"][::-1], "w": pc["w"][::-1], "b": pc["b"][::-1],
                        "s": pc["e"], "e": pc["s"], "name": pc["name"]}
            a = oriented(a, True)
            b = oriented(b, False)
            merged = {"xy": np.vstack([a["xy"], b["xy"][1:]]), "w": np.r_[a["w"], b["w"][1:]],
                      "b": np.r_[a["b"], b["b"][1:]], "s": a["s"], "e": b["e"],
                      "name": a["name"] or b["name"]}
            pieces = [pc for k, pc in enumerate(pieces) if k not in ks] + [merged]
            changed = True
            break
    return pieces


def sample_dem(net: RoadNetwork, dem, frame) -> np.ndarray:
    return dem.sample(net.xy[:, 0] + frame.e0, net.xy[:, 1] + frame.n0)


def main_line(net: RoadNetwork) -> int:
    """Indice della linea più lunga (in modalità Area serve per partenza e cronometraggio)."""
    return int(np.argmax([len(ln.xy) for ln in net.lines]))


def track_carriageway(net: "RoadNetwork", grow: float = 0.0):
    """Carreggiata del solo tracciato (senza le laterali), allargata di `grow` metri (negativo = ristretta).
    Serve per tenere gli oggetti fuori dall'asfalto e per controllarlo."""
    geoms = []
    for ln in net.lines:
        if ln.name == "laterale" or len(ln.xy) < 2:
            continue
        xy = np.vstack([ln.xy, ln.xy[:1]]) if ln.closed else ln.xy
        w = np.r_[ln.width, ln.width[:1]] if ln.closed else ln.width
        segs = shapely.linestrings(np.stack([xy[:-1], xy[1:]], axis=1))
        r = np.maximum(np.minimum(w[:-1], w[1:]) / 2 + grow, 0.3)
        geoms.append(shapely.union_all(shapely.buffer(segs, r)))
    out = shapely.union_all(geoms) if geoms else None
    if out is not None:
        shapely.prepare(out)
    return out
