"""Aggancio dei punti cliccati al grafo stradale OSM e calcolo del percorso.

Tra due punti consecutivi si prende il percorso più breve sulle strade percorribili in auto.
I sensi unici sono ignorati di proposito (sulla pista non c'è traffico).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import networkx as nx
import numpy as np
import shapely
from shapely.geometry import LineString, Polygon

from pipeline.fonti.osm import Way, is_drivable

from .proiezione import LocalFrame

MAX_SNAP_M = 200.0
LOOP_CLOSE_M = 40.0


class RouteError(ValueError):
    pass


@dataclass
class Snap:
    seg: int
    t: float
    xy: np.ndarray
    dist: float


@dataclass
class Route:
    xy: np.ndarray                 # (n, 2) coordinate locali
    lonlat: np.ndarray             # (n, 2)
    length_m: float
    closed: bool
    way_ids: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    snapped_points: list[list[float]] = field(default_factory=list)  # [lat, lon] dei punti agganciati
    point_ways: np.ndarray | None = None   # way OSM del tratto che arriva a ciascun punto di xy


class RoadGraph:
    def __init__(self, highways: list[Way], frame: LocalFrame, include_extra: bool = False):
        self.frame = frame
        self.G = nx.Graph()
        self.pos: dict[int, np.ndarray] = {}
        self.ways: dict[int, Way] = {}
        seg_a, seg_b, seg_u, seg_v, seg_w = [], [], [], [], []
        for w in highways:
            if not is_drivable(w.tags, include_extra):
                continue
            self.ways[w.id] = w
            xy = frame.lonlat_array_to_local(w.lonlat)
            for k, nid in enumerate(w.node_ids):
                self.pos.setdefault(int(nid), xy[k])
            for k in range(len(w.node_ids) - 1):
                u, v = int(w.node_ids[k]), int(w.node_ids[k + 1])
                if u == v:
                    continue
                L = float(np.hypot(*(xy[k + 1] - xy[k])))
                if self.G.has_edge(u, v) and self.G[u][v]["length"] <= L:
                    continue
                self.G.add_edge(u, v, length=L, way=w.id)
                seg_a.append(xy[k])
                seg_b.append(xy[k + 1])
                seg_u.append(u)
                seg_v.append(v)
                seg_w.append(w.id)
        if not seg_a:
            raise RouteError("Nessuna strada percorribile in questa zona")
        self.seg_a = np.array(seg_a)
        self.seg_b = np.array(seg_b)
        self.seg_u = np.array(seg_u, dtype=np.int64)
        self.seg_v = np.array(seg_v, dtype=np.int64)
        self.seg_w = np.array(seg_w, dtype=np.int64)
        self.tree = shapely.STRtree(shapely.linestrings(np.stack([self.seg_a, self.seg_b], axis=1)))

    # -- aggancio -----------------------------------------------------------
    def snap(self, x: float, y: float) -> Snap:
        i = int(self.tree.query_nearest(shapely.points(x, y))[0])
        a, b = self.seg_a[i], self.seg_b[i]
        d = b - a
        L2 = float(d @ d) or 1e-9
        t = float(np.clip(((np.array([x, y]) - a) @ d) / L2, 0.0, 1.0))
        p = a + t * d
        return Snap(i, t, p, float(np.hypot(*(p - np.array([x, y])))))

    def _leg(self, s0: Snap, s1: Snap) -> tuple[list[np.ndarray], list[int], list[int]]:
        if s0.seg == s1.seg:
            w = int(self.seg_w[s0.seg])
            return [s0.xy, s1.xy], [w], [w, w]
        G = self.G
        A, B = "_A", "_B"
        for name, s in ((A, s0), (B, s1)):
            u, v = int(self.seg_u[s.seg]), int(self.seg_v[s.seg])
            L = G[u][v]["length"]
            G.add_edge(name, u, length=s.t * L, way=int(self.seg_w[s.seg]))
            G.add_edge(name, v, length=(1 - s.t) * L, way=int(self.seg_w[s.seg]))
        try:
            # la strada più breve fra due punti consecutivi: è l'utente, con i punti, a decidere
            path = nx.shortest_path(G, A, B, weight="length")
        except nx.NetworkXNoPath as e:
            raise RouteError("Due punti non sono collegati da strade percorribili") from e
        finally:
            G.remove_nodes_from([A, B])
        pts = [s0.xy] + [self.pos[n] for n in path[1:-1]] + [s1.xy]
        w0, w1 = int(self.seg_w[s0.seg]), int(self.seg_w[s1.seg])
        # way del tratto che arriva a ogni punto (il primo punto usa la way del suo segmento)
        pw = [w0, w0] + [self.G[a][b]["way"] for a, b in zip(path[1:-2], path[2:-1])] + [w1]
        ways = []
        for w in pw:
            if not ways or ways[-1] != w:
                ways.append(w)
        return pts, ways, pw

    # -- tratti scelti dall'utente (nessun calcolo di percorso) -------------------------------
    def _chains(self) -> list[list[int]]:
        """Tutti i tratti fra due incroci o capolinea (calcolati una volta per grafo)."""
        if getattr(self, "_chain_cache", None) is not None:
            return self._chain_cache
        G = self.G

        def kind(a, b):
            w = self.ways.get(G[a][b]["way"])
            t = w.tags if w else {}
            return (t.get("highway"), t.get("name") or t.get("ref"))

        def is_end(n):
            # incrocio, capolinea, oppure punto dove cambia strada (tipo o nome): l'utente sceglie anche lì
            if G.degree(n) != 2:
                return True
            a, b = list(G[n])
            return kind(n, a) != kind(n, b)
        seen: set = set()
        chains = []

        def walk(a, b):
            ch = [a, b]
            seen.add(frozenset((a, b)))
            while not is_end(ch[-1]) and ch[-1] != ch[0]:
                nxt = [v for v in G[ch[-1]] if v != ch[-2] and frozenset((ch[-1], v)) not in seen]
                if not nxt:
                    break
                seen.add(frozenset((ch[-1], nxt[0])))
                ch.append(nxt[0])
            return ch
        for a in G.nodes:
            if is_end(a):
                for b in G[a]:
                    if frozenset((a, b)) not in seen:
                        chains.append(walk(a, b))
        for a in G.nodes:                             # anelli senza incroci (rotatorie isolate)
            for b in G[a]:
                if frozenset((a, b)) not in seen:
                    chains.append(walk(a, b))
        self._chain_cache = chains
        self._chain_box = np.array([[*np.min([self.pos[n] for n in c], axis=0),
                                     *np.max([self.pos[n] for n in c], axis=0)] for c in chains])             if chains else np.zeros((0, 4))
        return chains

    def segments(self, bbox_ll, limit: int = 6000) -> list[dict]:
        """Tratti di strada fra due incroci (o capolinea) che entrano nel riquadro lon/lat: sono quelli
        che l'utente clicca sulla mappa. Ogni tratto: nodi OSM in ordine, coordinate, tipo, nome."""
        chains = self._chains()
        lon0, lat0, lon1, lat1 = bbox_ll
        (xa, xb), (ya, yb) = zip(self.frame.to_local(lon0, lat0), self.frame.to_local(lon1, lat1))
        x0, x1, y0, y1 = min(xa, xb), max(xa, xb), min(ya, yb), max(ya, yb)
        bx = self._chain_box
        sel = np.flatnonzero((bx[:, 0] <= x1) & (bx[:, 2] >= x0) & (bx[:, 1] <= y1) & (bx[:, 3] >= y0))
        out: list[dict] = []
        for i in sel[:limit]:
            chain = chains[i]
            w = self.ways.get(self.G[chain[0]][chain[1]]["way"])
            tags = w.tags if w else {}
            xy = np.array([self.pos[n] for n in chain])
            lon, lat = self.frame.to_lonlat(xy[:, 0], xy[:, 1])
            out.append({"nodi": [int(n) for n in chain],
                        "coordinate": [[round(float(la), 7), round(float(lo), 7)] for lo, la in zip(lon, lat)],
                        "tipo": tags.get("highway", ""), "nome": tags.get("name", tags.get("ref", "")),
                        "lunghezza_m": round(float(np.hypot(*np.diff(xy, axis=0).T).sum()), 1)})
        return out

    def route_from_nodes(self, nodes: list[int], loop: bool) -> Route:
        """Percorso esattamente lungo i nodi OSM scelti (tratti cliccati dall'utente, in ordine)."""
        nodes = [int(n) for n in nodes]
        if len(nodes) < 2:
            raise RouteError("Scegli almeno un tratto di strada")
        G = self.G
        for a, b in zip(nodes[:-1], nodes[1:]):
            if a not in G or b not in G or not G.has_edge(a, b):
                raise RouteError("I tratti scelti non sono collegati fra loro (o i dati delle strade sono cambiati)")
        closed = nodes[0] == nodes[-1]
        if loop and not closed:
            raise RouteError("Per un anello l'ultimo tratto deve tornare al punto di partenza")
        xy = np.array([self.pos[n] for n in nodes])
        pw = [int(G[nodes[0]][nodes[1]]["way"])] + [int(G[a][b]["way"]) for a, b in zip(nodes[:-1], nodes[1:])]
        if closed:
            xy, pw = xy[:-1], pw[:-1]
        length = float(np.hypot(*np.diff(np.vstack([xy, xy[:1]]) if closed else xy, axis=0).T).sum())
        lon, lat = self.frame.to_lonlat(xy[:, 0], xy[:, 1])
        ways = []
        for w in pw:
            if not ways or ways[-1] != w:
                ways.append(w)
        warnings = []
        n_back = count_reversals(xy)
        if n_back:
            warnings.append(f"Il percorso torna indietro su se stesso in {n_back} punto/i")
        ends = [[float(lat[0]), float(lon[0])], [float(lat[-1]), float(lon[-1])]]
        return Route(xy, np.column_stack([lon, lat]), length, closed, ways, warnings, ends,
                     np.asarray(pw, dtype=np.int64))

    def route(self, points_lonlat: list[tuple[float, float]], loop: bool) -> Route:
        if len(points_lonlat) < 2:
            raise RouteError("Servono almeno due punti")
        ll = np.asarray(points_lonlat, dtype=float)
        xy = self.frame.lonlat_array_to_local(ll)
        snaps = [self.snap(*p) for p in xy]
        warnings = []
        for k, s in enumerate(snaps):
            if s.dist > MAX_SNAP_M:
                raise RouteError(f"Il punto {k + 1} è a {s.dist:.0f} m dalla strada più vicina: "
                                 "avvicinalo a una strada")
            if s.dist > 50:
                warnings.append(f"Punto {k + 1} spostato di {s.dist:.0f} m sulla strada più vicina")
        # se l'ultimo punto coincide col primo, l'anello è già chiuso dal clic
        if loop and len(snaps) > 2 and np.hypot(*(snaps[-1].xy - snaps[0].xy)) < LOOP_CLOSE_M:
            snaps[-1] = snaps[0]
        elif loop:
            snaps.append(snaps[0])
        pts: list[np.ndarray] = []
        pways: list[int] = []
        ways: list[int] = []
        for s0, s1 in zip(snaps[:-1], snaps[1:]):
            leg, lw, pw = self._leg(s0, s1)
            pts.extend(leg if not pts else leg[1:])
            pways.extend(pw if not pways else pw[1:])
            for w in lw:
                if not ways or ways[-1] != w:
                    ways.append(w)
        arr, keep = _dedupe(np.array(pts), return_index=True)
        point_ways = np.asarray(pways, dtype=np.int64)[keep]
        arr, point_ways, removed = remove_spurs(arr, point_ways, loop)
        if removed >= 5.0:          # i pochi metri dovuti all'aggancio dei punti alla strada non contano
            warnings.append(f"Tolti {removed:.0f} m in cui il percorso entrava in una strada e tornava "
                            "indietro (inversione a U)")
        if len(arr) < 2:
            raise RouteError("Il percorso è troppo corto")
        length = float(np.sum(np.hypot(*np.diff(arr, axis=0).T)))
        n_back = count_reversals(arr)
        if n_back:
            warnings.append(f"Il percorso torna indietro su se stesso in {n_back} punto/i: "
                            "controlla di non aver cliccato oltre un incrocio")
        lon, lat = self.frame.to_lonlat(arr[:, 0], arr[:, 1])
        snapped = []
        for s in snaps[: len(points_lonlat)]:
            slon, slat = self.frame.to_lonlat(s.xy[0], s.xy[1])
            snapped.append([float(slat), float(slon)])
        return Route(arr, np.column_stack([lon, lat]), length, loop, ways, warnings, snapped, point_ways)


def _dedupe(p: np.ndarray, tol: float = 0.05, return_index: bool = False):
    keep = [0]
    for i in range(1, len(p)):
        if np.hypot(*(p[i] - p[keep[-1]])) > tol:
            keep.append(i)
    return (p[keep], np.array(keep)) if return_index else p[keep]


MAX_SPUR_M = 150.0


def remove_spurs(p: np.ndarray, ways: np.ndarray, loop: bool, tol: float = 0.5,
                 max_len: float = MAX_SPUR_M):
    """Toglie i brevi tratti di andata e ritorno (… a, b, c, b, a … -> … a …).

    Succede quando un punto è cliccato appena dentro una traversa: il percorso ci entra e torna
    indietro. Si tolgono solo i ritorni lunghi al massimo `max_len` metri (andata)."""
    pts = np.asarray(p, dtype=float)
    wl = np.asarray(ways, dtype=np.int64)
    closed = loop and len(pts) > 3 and np.hypot(*(pts[0] - pts[-1])) < tol
    if closed:
        pts, wl = pts[:-1], wl[:-1]
    total_removed = 0.0
    while len(pts) > 3:
        n = len(pts)
        seg = np.hypot(*(np.roll(pts, -1, axis=0) - pts).T)   # seg[i] = da i a i+1 (circolare)
        same = lambda a, b: np.hypot(*(pts[a % n] - pts[b % n])) < tol  # noqa: E731
        cands = []
        for i in range(n):
            # primo ritorno nello stesso punto entro max_len lungo il percorso
            acc = 0.0
            j = i
            while True:
                if not closed and j + 1 >= n:
                    break
                acc += seg[j % n]
                j += 1
                if acc > max_len or j - i >= n:
                    break
                if same(j, i):
                    cands.append((acc, i, j))
                    break
        best = None
        for acc, i, j in sorted(cands):
            # estende il ritorno finché anche i punti prima e dopo coincidono (andata e ritorno lungo)
            while (closed or (i - 1 >= 0 and j + 1 < n)) and (j - i) + 2 < n and same(i - 1, j + 1):
                acc += seg[(i - 1) % n] + seg[j % n]
                i -= 1
                j += 1
            if acc <= max_len:
                best = (i, j, acc)
                break
        if best is None:
            break
        i, j, acc = best
        drop = np.array([(i + k) % n for k in range(1, j - i + 1)])
        mask = np.ones(n, dtype=bool)
        mask[drop] = False
        pts, wl = pts[mask], wl[mask]
        total_removed += acc
    if closed:
        pts = np.vstack([pts, pts[:1]])
        wl = np.r_[wl, wl[:1]]
    return pts, wl, total_removed


def count_reversals(p: np.ndarray, angle_deg: float = 170.0) -> int:
    """Conta le inversioni a U (angolo tra segmenti consecutivi oltre `angle_deg`)."""
    if len(p) < 3:
        return 0
    d = np.diff(p, axis=0)
    n = np.linalg.norm(d, axis=1)
    ok = n > 1e-6
    d = d[ok] / n[ok, None]
    cos = np.sum(d[:-1] * d[1:], axis=1)
    return int(np.sum(cos < np.cos(np.radians(angle_deg))))


def roads_in_polygon(highways: list[Way], poly_lonlat: Polygon, frame: LocalFrame,
                     include_extra: bool = False) -> tuple[list[np.ndarray], float]:
    """Strade percorribili dentro il poligono: (lista di polilinee lon/lat, lunghezza totale m)."""
    out: list[np.ndarray] = []
    total = 0.0
    shapely.prepare(poly_lonlat)
    for w in highways:
        if not is_drivable(w.tags, include_extra):
            continue
        line = LineString(w.lonlat)
        if not poly_lonlat.intersects(line):
            continue
        clipped = line.intersection(poly_lonlat)
        for g in getattr(clipped, "geoms", [clipped]):
            if g.geom_type != "LineString" or g.is_empty:
                continue
            ll = np.asarray(g.coords)
            out.append(ll)
            xy = frame.lonlat_array_to_local(ll)
            total += float(np.sum(np.hypot(*np.diff(xy, axis=0).T)))
    return out, total


STUB_M = 50.0     # metri di strada laterale costruiti a ogni incrocio del percorso


def side_stubs(graph: "RoadGraph", route_xy: np.ndarray, closed: bool, length: float = STUB_M
               ) -> list[tuple[np.ndarray, int]]:
    """Primi `length` metri di ogni strada che esce dal percorso (incroci reali, non solo il tracciato).
    Restituisce [(polilinea locale che parte dal punto d'incrocio sul percorso, way OSM)]."""
    from scipy.spatial import cKDTree
    ids = list(graph.pos)
    P = np.array([graph.pos[i] for i in ids])
    tree = cKDTree(P)
    d, k = tree.query(np.asarray(route_xy, float))
    on = {ids[j] for dd, j in zip(d, k) if dd < 0.05}          # nodi OSM toccati dal percorso
    # lati del percorso (coppie di nodi consecutivi sul tracciato)
    seq = [ids[j] if dd < 0.05 else None for dd, j in zip(d, k)]
    used = set()
    for a, b in zip(seq[:-1], seq[1:]):
        if a is not None and b is not None:
            used.add(frozenset((a, b)))
    if closed and seq and seq[0] is not None and seq[-1] is not None:
        used.add(frozenset((seq[-1], seq[0])))
    G = graph.G
    rline = shapely.LineString(np.vstack([route_xy, route_xy[:1]]) if closed else route_xy)
    out = []
    for v in on:
        if not isinstance(v, (int, np.integer)) or v not in G:
            continue
        for u in G[v]:
            if frozenset((v, u)) in used:
                continue
            # il primo tratto non deve correre sul percorso (succede dove il percorso inizia o finisce a
            # metà di una strada): 3 m più in là la laterale deve già essere fuori dall'asse
            d = graph.pos[u] - graph.pos[v]
            L = float(np.hypot(*d))
            probe = graph.pos[v] + d * min(3.0, L / 2) / max(L, 1e-9)
            if rline.distance(shapely.Point(probe)) < 0.5:
                continue
            way = G[v][u]["way"]
            pts, total, prev, cur = [graph.pos[v]], 0.0, v, u
            while True:
                seg = float(np.hypot(*(graph.pos[cur] - pts[-1])))
                if total + seg >= length:
                    t = (length - total) / max(seg, 1e-9)
                    pts.append(pts[-1] + (graph.pos[cur] - pts[-1]) * t)
                    break
                pts.append(graph.pos[cur])
                total += seg
                if cur in on:                     # rientra nel percorso: collegamento corto, intero
                    break
                nxt = [w for w in G[cur] if w != prev and G[cur][w]["way"] == way]
                if not nxt:
                    nxt = [w for w in G[cur] if w != prev] if G.degree(cur) == 2 else []
                if not nxt:
                    break
                prev, cur = cur, nxt[0]
            xy = np.array(pts)
            if np.sum(np.hypot(*np.diff(xy, axis=0).T)) >= 8.0:
                out.append((xy, int(way)))
    # un collegamento corto fra due punti del percorso viene trovato dai due lati: uno solo
    seen, uniq = set(), []
    for xy, w in out:
        key = frozenset((tuple(np.round(xy[0], 1)), tuple(np.round(xy[-1], 1))))
        if key in seen:
            continue
        seen.add(key)
        uniq.append((xy, w))
    return uniq
