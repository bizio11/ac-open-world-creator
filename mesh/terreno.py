"""Terreno conformato alla strada.

Si costruisce un'unica triangolazione di Delaunay vincolata (libreria `triangle`) che contiene come
lati obbligati i bordi della carreggiata e delle banchine: strada e terreno condividono gli stessi
vertici lungo i bordi, quindi non ci sono buchi né gradini fra i due.
Densità adattiva: punti ogni pochi metri vicino alla strada, sempre più radi allontanandosi.
Quote: sulla strada quelle del profilo livellato; fuori, il terreno reale raccordato al bordo della
strada con una scarpata (pendenza circa 1:1,5) che si esaurisce entro 40 m.
Ponti (bridge=yes in OpenStreetMap, almeno 6 m, almeno 1,5 m sopra il rilievo): sotto la strada resta il
terreno reale (la valle o il torrente) e l'impalcato si costruisce a parte (mesh/ponti.py).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import shapely
import triangle as tr
from scipy.spatial import cKDTree

from .strada import SHOULDER, STEP, RoadNetwork

BRIDGE_PAD = 0.5        # l'impalcato sporge di 50 cm oltre la banchina
BRIDGE_MIN_LEN = 6.0    # ponti più corti (tombini) restano terrapieni
BRIDGE_MIN_GAP = 1.5    # m fra strada e rilievo reale perché il vuoto sotto il ponte abbia senso
BRIDGE_DECK_T = 1.0     # spessore della trave del ponte (mesh/ponti.py)
BRIDGE_CLEAR = 0.2      # sotto la trave il terreno resta almeno così più in basso

ROAD, SHOULDER, TERRAIN = 0, 1, 2


@dataclass
class Ground:
    xy: np.ndarray          # (V, 2) coordinate locali (m)
    z: np.ndarray           # (V,)
    tris: np.ndarray        # (T, 3) indici, ordine antiorario visto dall'alto
    cls: np.ndarray         # (T,) ROAD / SHOULDER / TERRAIN
    bounds: tuple[float, float, float, float]
    cover: np.ndarray | None = None   # (T,) classe di copertura del suolo (solo per TERRAIN)
    bridges: list | None = None       # campate dei ponti: (linea, primo campione, ultimo campione)
    bridge_zone: object = None        # poligono sotto gli impalcati (lì il terreno è quello reale)
    paved: np.ndarray | None = None   # (T,) marciapiede dei paesi (fra la strada e le case)

    def __getstate__(self):
        d = dict(self.__dict__)
        d.pop("_interp", None)   # interpolatori: si ricreano quando servono
        d.pop("_tri_tree", None)
        return d

    def height_at(self, pts: np.ndarray) -> np.ndarray:
        """Quota della mesh (interpolazione lineare sui triangoli) nei punti xy."""
        from matplotlib.tri import LinearTriInterpolator, Triangulation
        if not hasattr(self, "_interp"):
            try:
                # (il cercatore dei triangoli viene costruito e verificato qui)
                self._interp = LinearTriInterpolator(Triangulation(self.xy[:, 0], self.xy[:, 1], self.tris), self.z)
            except RuntimeError:
                # il cercatore di matplotlib rifiuta alcune mesh valide (sfondo di Mussomeli stazione:
                # nessuna sovrapposizione, nessun punto doppio): si usa la ricerca per triangoli qui sotto
                self._interp = None
        pts = np.atleast_2d(pts)
        if self._interp is None:
            z = self._height_by_triangles(pts)
        else:
            z = np.asarray(self._interp(pts[:, 0], pts[:, 1]).filled(np.nan))
        if np.isnan(z).any():   # fuori dalla mesh: vertice più vicino
            bad = np.isnan(z)
            _, i = cKDTree(self.xy).query(pts[bad])
            z[bad] = self.z[i]
        return z

    def _height_by_triangles(self, pts: np.ndarray) -> np.ndarray:
        """Stessa interpolazione lineare, trovando il triangolo con un indice spaziale (shapely)."""
        import shapely
        if not hasattr(self, "_tri_tree"):
            self._tri_tree = shapely.STRtree(shapely.polygons(self.xy[self.tris]))
        z = np.full(len(pts), np.nan)
        ip, it = self._tri_tree.query(shapely.points(pts), predicate="intersects")
        if len(ip):
            first = np.unique(ip, return_index=True)[1]
            ip, it = ip[first], it[first]
            a, b, c = (self.xy[self.tris[it, k]] for k in range(3))
            p = pts[ip]
            v0, v1, v2 = b - a, c - a, p - a
            den = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
            den = np.where(np.abs(den) < 1e-12, 1e-12, den)
            l1 = (v2[:, 0] * v1[:, 1] - v1[:, 0] * v2[:, 1]) / den
            l2 = (v0[:, 0] * v2[:, 1] - v2[:, 0] * v0[:, 1]) / den
            za, zb, zc = (self.z[self.tris[it, k]] for k in range(3))
            z[ip] = za + l1 * (zb - za) + l2 * (zc - za)
        return z


PAVE_WALL = 3.5      # m: attorno alle case vicine alla strada il suolo è pavimentato
PAVE_ROAD = 7.0      # m dal bordo della carreggiata…
PAVE_NEAR = 14.0     # …se c'è una casa entro questa distanza


def mark_paved(g: Ground, net, footprints) -> int:
    """Marciapiedi: nei paesi il suolo fra la strada e i muri delle case è pavimentato, non terra o erba.
    Triangoli di terreno o banchina entro PAVE_WALL da una casa, oppure entro PAVE_ROAD dal bordo strada con
    una casa entro PAVE_NEAR. Restituisce il numero di triangoli segnati."""
    import shapely
    g.paved = np.zeros(len(g.tris), bool)
    polys = [p for p, _, _ in footprints or []]
    if not polys:
        return 0
    cen = g.xy[g.tris].mean(axis=1)
    cand = g.cls != ROAD
    pts = shapely.points(cen[cand])
    tree = shapely.STRtree(polys)
    near_w = np.zeros(len(pts), bool)
    near_b = np.zeros(len(pts), bool)
    ip, _ = tree.query(pts, predicate="dwithin", distance=PAVE_WALL)
    near_w[ip] = True
    ip, _ = tree.query(pts, predicate="dwithin", distance=PAVE_NEAR)
    near_b[ip] = True
    if net is not None and len(net.xy):
        d_road, i = net._tree.query(cen[cand])
        edge = d_road - net.width[i] / 2
    else:
        edge = np.full(len(pts), np.inf)
    sel = near_w | (near_b & (edge <= PAVE_ROAD))
    if g.bridge_zone is not None:
        sel &= ~shapely.contains_xy(g.bridge_zone, cen[cand][:, 0], cen[cand][:, 1])
    g.paved[np.flatnonzero(cand)[sel]] = True
    return int(sel.sum())


def assign_cover(g: Ground, faces: list | None) -> dict[str, float]:
    """Classe di copertura del suolo per ogni triangolo di terreno, dalla zona che contiene il suo
    baricentro. Restituisce la superficie di ogni classe in ettari (per il registro)."""
    from pipeline.fonti import copertura
    cen = g.xy[g.tris].mean(axis=1)
    cover = np.full(len(g.tris), copertura.GRASS, dtype=object)
    sel = g.cls == TERRAIN
    if faces:
        tree = shapely.STRtree([f for _, f in faces])
        cls = np.array([c for c, _ in faces], dtype=object)
        idx = np.nonzero(sel)[0]
        pi, fi = tree.query(shapely.points(cen[idx]), predicate="within")
        cover[idx[pi]] = cls[fi]
    # pendii molto ripidi (oltre ~40°): roccia o terra nuda, qualunque sia la copertura (rupi, calanchi)
    p3 = np.column_stack([g.xy, g.z])[g.tris]
    fn = np.cross(p3[:, 1] - p3[:, 0], p3[:, 2] - p3[:, 0])
    steep = np.abs(fn[:, 2]) < 0.76 * np.linalg.norm(fn, axis=1)
    cover[sel & steep] = copertura.BARE
    cover[~sel] = ""
    g.cover = cover
    a = g.xy[g.tris]
    area = 0.5 * np.abs((a[:, 1, 0] - a[:, 0, 0]) * (a[:, 2, 1] - a[:, 0, 1]) -
                        (a[:, 1, 1] - a[:, 0, 1]) * (a[:, 2, 0] - a[:, 0, 0]))
    return {c: float(area[sel & (cover == c)].sum() / 1e4) for c in copertura.CLASSES
            if (sel & (cover == c)).any()}


def bridge_spans(net: RoadNetwork, dem, frame) -> list[tuple[int, int, int]]:
    """Campate dei ponti di OpenStreetMap: (linea, primo, ultimo campione) dove la strada passa sopra il
    rilievo reale di almeno BRIDGE_MIN_GAP. Il primo e l'ultimo campione sono le testate (spalle)."""
    out = []
    for k, ln in enumerate(net.lines):
        if not ln.bridge.any() or ln.closed:
            continue
        o, n = net.offsets[k], len(ln.xy)
        b = ln.bridge.astype(int)
        edges = np.flatnonzero(np.diff(np.r_[0, b, 0]))
        for a, e in zip(edges[::2], edges[1::2]):
            # il segno «ponte» si estende di 2 campioni oltre le spalle (vedi _line_from_polyline): si toglie
            a1, e1 = min(a + 1, n - 1), max(e - 2, 0)
            if (e1 - a1) * STEP < BRIDGE_MIN_LEN:
                continue
            zd = dem.sample(ln.xy[a1:e1 + 1, 0] + frame.e0, ln.xy[a1:e1 + 1, 1] + frame.n0)
            if float(np.max(net.z[o + a1:o + e1 + 1] - zd)) < BRIDGE_MIN_GAP:
                continue          # la strada sta già sul terreno: nessun vuoto da mostrare
            out.append((k, a1, e1))
    return out


def bridge_polygon(net: RoadNetwork, spans) -> shapely.Geometry | None:
    """Area coperta dagli impalcati: fra le due testate, larga carreggiata + banchine + BRIDGE_PAD."""
    polys = []
    for k, a, e in spans:
        ln = net.lines[k]
        half = float(ln.width[a:e + 1].max()) / 2 + SHOULDER + BRIDGE_PAD
        polys.append(shapely.LineString(ln.xy[a:e + 1]).buffer(half, cap_style="flat", join_style="mitre"))
    return shapely.union_all(polys) if polys else None


def _rings(geom) -> list[np.ndarray]:
    out = []
    for p in shapely.get_parts(geom):
        if p.geom_type != "Polygon" or p.is_empty:
            continue
        for ring in [p.exterior, *p.interiors]:
            c = np.asarray(shapely.segmentize(ring, 2.0).coords)[:-1]
            if len(c) >= 3:
                out.append(c)
    return out


def _grid(bounds, step: float) -> np.ndarray:
    x0, y0, x1, y1 = bounds
    xs = np.arange(np.floor(x0 / step) * step, x1 + step, step)
    ys = np.arange(np.floor(y0 / step) * step, y1 + step, step)
    gx, gy = np.meshgrid(xs, ys)
    return np.column_stack([gx.ravel(), gy.ravel()])


def ground_bounds(net: RoadNetwork, dem, frame, margin: float = 300.0) -> tuple[float, float, float, float]:
    """Riquadro del terreno: la strada più un margine, dentro la griglia dell'altimetria."""
    sx0, sy0, sx1, sy1 = net.shoulder.bounds
    g = dem.grid
    dx0, dy1 = g.x0 - frame.e0, g.y1 - frame.n0
    dx1, dy0 = dx0 + g.width * g.res, dy1 - g.height * g.res
    return (max(sx0 - margin, dx0 + g.res), max(sy0 - margin, dy0 + g.res),
            min(sx1 + margin, dx1 - g.res), min(sy1 + margin, dy1 - g.res))


def build_ground(net: RoadNetwork, dem, frame, margin: float = 300.0, near_step: float = 4.0,
                 progress=None, cover_lines: list[np.ndarray] | None = None) -> Ground:
    """`cover_lines`: confini fra zone di copertura del suolo, inseriti come lati obbligati così i
    bordi fra campi, prati e boschi seguono linee morbide e non i triangoli."""
    prog = progress or (lambda f, m="": None)
    R, S = net.polygon, net.shoulder
    spans = bridge_spans(net, dem, frame)
    BZ = bridge_polygon(net, spans)
    sx0, sy0, sx1, sy1 = S.bounds
    bounds = ground_bounds(net, dem, frame, margin)
    x0, y0, x1, y1 = bounds

    # --- vertici e lati obbligati -----------------------------------------
    pts: list[np.ndarray] = []
    segs: list[np.ndarray] = []
    n0 = 0
    for ring in _rings(R) + _rings(S):
        n = len(ring)
        pts.append(ring)
        idx = np.arange(n0, n0 + n)
        segs.append(np.column_stack([idx, np.roll(idx, -1)]))
        n0 += n
    # contorno del dominio
    border = []
    for (ax, ay), (bx, by) in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        L = np.hypot(bx - ax, by - ay)
        k = max(2, int(L / 30))
        t = np.linspace(0, 1, k, endpoint=False)
        border.append(np.column_stack([ax + (bx - ax) * t, ay + (by - ay) * t]))
    border = np.vstack(border)
    idx = np.arange(n0, n0 + len(border))
    pts.append(border)
    segs.append(np.column_stack([idx, np.roll(idx, -1)]))
    n0 += len(border)
    # contorno dei ponti: i triangoli si fermano esattamente sotto le testate
    if BZ is not None:
        for ring in _rings(BZ):
            ring = np.asarray(shapely.segmentize(shapely.LineString(np.vstack([ring, ring[:1]])), 2.0).coords)[:-1]
            n = len(ring)
            pts.append(ring)
            idx = np.arange(n0, n0 + n)
            segs.append(np.column_stack([idx, np.roll(idx, -1)]))
            n0 += n
    # confini della copertura del suolo (lontani almeno 1,5 m dalle banchine e 1 m dal bordo)
    cover_pts: list[np.ndarray] = []
    if cover_lines:
        keep = shapely.box(x0 + 1, y0 + 1, x1 - 1, y1 - 1).difference(S.buffer(1.5))
        cl = shapely.intersection(shapely.MultiLineString([c for c in cover_lines if len(c) >= 2]), keep)
        for ln in shapely.get_parts(cl):
            if ln.geom_type != "LineString" or ln.length < 2.0:
                continue
            # (le linee arrivano già semplificate e "nodate": modificarle qui le farebbe incrociare)
            c = np.asarray(shapely.segmentize(ln, 5.0).coords)
            pts.append(c)
            cover_pts.append(c)
            idx = np.arange(n0, n0 + len(c))
            segs.append(np.column_stack([idx[:-1], idx[1:]]))
            n0 += len(c)
    prog(0.15, "Bordi della strada pronti")

    # --- punti interni alla carreggiata (asse e quarti di carreggiata) ------
    shapely.prepare(R)
    shapely.prepare(S)
    ring_pts = np.vstack(_rings(S) + _rings(R))
    rtree = cKDTree(ring_pts)
    nrm = np.column_stack([-net.tangent[:, 1], net.tangent[:, 0]])
    inner = [net.xy] + [net.xy + nrm * (net.width[:, None] * f) for f in (-0.25, 0.25)]
    # negli incroci le quote cambiano in poco spazio: punti fitti (ogni 0,75 m)
    for idxs in net.junctions.values():
        if len(idxs) < 2:
            continue
        c = net.xy[idxs[0]]
        r = float(net.width[idxs].max()) / 2 + 4.0
        gg = _grid((c[0] - r, c[1] - r, c[0] + r, c[1] + r), 0.75)
        inner.append(gg[np.hypot(*(gg - c).T) <= r])
    inner = np.vstack(inner)
    d_in, _ = rtree.query(inner)
    inner = inner[shapely.contains_xy(R, inner[:, 0], inner[:, 1]) & (d_in > 0.4)]
    if BZ is not None:
        shapely.prepare(BZ)
        inner = inner[~shapely.contains_xy(BZ, inner[:, 0], inner[:, 1])]

    # --- punti del terreno con densità adattiva -----------------------------
    cand = []
    for step, dmin, dmax in ((near_step, 1.2, 50.0), (7.0, 50.0, 150.0), (15.0, 150.0, 1e9)):
        b = (max(x0, sx0 - dmax), max(y0, sy0 - dmax), min(x1, sx1 + dmax), min(y1, sy1 + dmax))
        gp = _grid(b, step)
        gp = gp[(gp[:, 0] > x0 + 1) & (gp[:, 0] < x1 - 1) & (gp[:, 1] > y0 + 1) & (gp[:, 1] < y1 - 1)]
        d, _ = rtree.query(gp)
        cand.append(gp[(d > dmin) & (d <= dmax)])
    terr = np.vstack(cand)
    terr = terr[~shapely.contains_xy(S, terr[:, 0], terr[:, 1])]
    if BZ is not None:
        # sotto i ponti: punti fitti del terreno reale (valle, torrente)
        bx0, by0, bx1, by1 = BZ.bounds
        gb = _grid((bx0, by0, bx1, by1), 1.5)
        gb = gb[shapely.contains_xy(BZ.buffer(-0.4), gb[:, 0], gb[:, 1])]
        terr = np.vstack([terr, gb])
    if cover_pts:
        # punti della griglia troppo vicini ai confini della copertura: tolti
        dc, _ = cKDTree(np.vstack(cover_pts)).query(terr)
        terr = terr[dc > 1.5]
    prog(0.3, f"{len(terr)} punti di terreno")

    allp = np.vstack(pts + [inner, terr])
    allseg = np.vstack(segs)
    # unisce i vertici coincidenti (stessa posizione al millimetro) rimappando i lati
    key = np.round(allp * 1000).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.ravel()
    order = np.argsort(first)
    remap = np.empty_like(order)
    remap[order] = np.arange(len(order))
    uniq = allp[first[order]]
    allseg = remap[inv[allseg]]
    allseg = allseg[allseg[:, 0] != allseg[:, 1]]

    t = tr.triangulate({"vertices": uniq, "segments": allseg}, "p")
    xy = t["vertices"]
    tris = t["triangles"].astype(np.int64)
    # i punti d'incrocio che il triangolatore aggiunge fra lati obbligati (es. contorno dei ponti e bordi
    # della strada) possono cadere a meno di 1 mm da un vertice esistente: si uniscono
    key = np.round(xy * 1000).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    if len(first) < len(xy):
        inv = inv.ravel()
        order = np.argsort(first)
        remap = np.empty_like(order)
        remap[order] = np.arange(len(order))
        xy = xy[first[order]]
        tris = remap[inv[tris]]
        tris = tris[(tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])]
    prog(0.6, f"Triangolazione: {len(xy)} vertici, {len(tris)} triangoli")

    # orientamento antiorario visto dall'alto
    a, b, c = xy[tris[:, 0]], xy[tris[:, 1]], xy[tris[:, 2]]
    cross = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    flip = cross < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    tris = tris[np.abs(cross) > 1e-8]

    cen = xy[tris].mean(axis=1)
    cls = np.full(len(tris), TERRAIN, dtype=np.int8)
    in_s = shapely.contains_xy(S, cen[:, 0], cen[:, 1])
    in_r = shapely.contains_xy(R, cen[:, 0], cen[:, 1])
    cls[in_s] = SHOULDER
    cls[in_r] = ROAD
    if BZ is not None:
        cls[shapely.contains_xy(BZ, cen[:, 0], cen[:, 1])] = TERRAIN     # sotto l'impalcato: terreno reale

    # --- quote ------------------------------------------------------------
    z = np.empty(len(xy))
    on_road = np.zeros(len(xy), dtype=bool)
    on_road[tris[cls != TERRAIN].ravel()] = True
    z[on_road] = net.height(xy[on_road], clamp_offset=True)
    rest = ~on_road
    q = xy[rest]
    z_dem = dem.sample(q[:, 0] + frame.e0, q[:, 1] + frame.n0)
    if BZ is not None:
        # distanza dai soli bordi di strada fuori dai ponti: accanto e sotto un ponte il terreno resta
        # quello reale; vicino alle testate risale alla strada (rilevato delle spalle)
        keep = ~shapely.contains_xy(BZ.buffer(1.0), ring_pts[:, 0], ring_pts[:, 1])
        rtree = cKDTree(ring_pts[keep]) if keep.any() else rtree
    d, _ = rtree.query(q)
    z_edge = net.height(q, clamp_offset=True)
    W = np.clip(1.5 * np.abs(z_dem - z_edge) + 2.0, 3.0, 40.0)
    tt = np.clip(d / W, 0.0, 1.0)
    tt = tt * tt * (3 - 2 * tt)   # smoothstep
    z[rest] = z_edge + (z_dem - z_edge) * tt
    if BZ is not None:
        # sotto l'impalcato il terreno non deve mai arrivare alla strada: vicino alle testate il rilevato
        # risale verso la quota della strada e, dove il terreno vero è più alto della strada (ponte in
        # trincea), sbucava attraverso l'asfalto. Lo si tiene sotto la trave (le spalle lo nascondono).
        under = shapely.contains_xy(BZ, q[:, 0], q[:, 1])
        if under.any():
            cap = net.height(q[under], clamp_offset=True) - BRIDGE_DECK_T - BRIDGE_CLEAR
            zr_ = z[rest]
            zr_[under] = np.minimum(zr_[under], cap)
            z[rest] = zr_
    prog(1.0, "Quote del terreno pronte")
    return Ground(xy, z, tris, cls, bounds, bridges=spans, bridge_zone=BZ)


def vertex_normals(xy: np.ndarray, z: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Normali per vertice (media pesata per area) in coordinate locali (x est, y nord, z su)."""
    p = np.column_stack([xy, z])
    a, b, c = p[tris[:, 0]], p[tris[:, 1]], p[tris[:, 2]]
    fn = np.cross(b - a, c - a)
    n = np.zeros_like(p)
    for k in range(3):
        np.add.at(n, tris[:, k], fn)
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    return n
