"""Edifici dei paesi siciliani, generati dalle sagome OSM/Overture.

Ogni casa ha:
- facciate divise in campate (circa 3,5 m) e piani (3,2 m); ogni campata di ogni piano prende una cella
  dell'atlante (export/tex_case.py): portoni, garage e vetrine al piano terra, finestre con persiane o
  tapparelle e colonne di balconi ai piani alti, a volte l'ultimo piano "non finito" in forati;
- uno zoccolo che scende sotto il terreno (nessuna fessura sui pendii) e, sui pendii, piani in più verso
  valle come nei paesi di collina;
- tetto a falde in coppi (a padiglione o a capanna) per le sagome quasi rettangolari, altrimenti terrazza
  con parapetto e cisterne dell'acqua;
- balconi con soletta e ringhiera in ferro.
Chiese: muratura in tufo e tetto a falde. Castelli: pietrame con merli. Capannoni: semplici.
Gli edifici entro 30 m dalla strada hanno i muri solidi (collisione), gli altri sono solo visivi.
Lo sfondo lontano usa una versione semplice (un rettangolo per muro, texture ripetuta).

Quali edifici (select_context): tutti quelli entro 150 m dalla strada, con il dettaglio pieno; più
lontano solo quelli che fanno parte di un paese o di una frazione (almeno 15 edifici a meno di 35 m
l'uno dall'altro), in versione semplice, più chiese e castelli. I casolari isolati lontani non servono a
dare l'idea del luogo e pesano: si tolgono.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import numpy as np
import shapely
from shapely.geometry import Polygon

from export.tex_case import BAY, FLOOR, STYLE_WEIGHTS, STYLES, cell_uv

PARAPET = 0.8
COLLIDE_DIST = 30.0
MIN_AREA = 8.0
MAX_EXTRA = 2          # piani in più verso valle sui pendii (oltre: basamento in pietra)
CASTLE_NEAR = 25.0     # edifici generici a meno di 25 m da un castello: fanno parte del complesso (pietra)
RESIDENTIAL = {"house", "residential", "apartments", "detached", "semidetached_house", "terrace", "farm"}
STYLE_NAMES = [s[0] for s in STYLES]

ONE_FLOOR = {"kiosk", "garage", "garages", "shed", "hut", "roof", "carport", "cabin", "toilets",
             "service", "bunker", "container", "transformer_tower"}
FARM = {"farm_auxiliary", "barn", "stable", "cowshed", "greenhouse", "sty", "agricultural"}
SHED_LIKE = {"industrial", "warehouse", "supermarket", "retail", "commercial", "sports_hall",
             "manufacture", "hangar", "storage_tank"}
PUBLIC = {"school", "public", "hospital", "civic", "office", "government", "university", "college",
          "hotel", "townhall"}
HOUSE = {"house", "detached", "residential", "semidetached_house", "terrace", "farm", "bungalow", "villa"}
CHURCH = {"church", "cathedral", "chapel", "religious", "basilica"}
SHOPS = {"retail", "commercial", "supermarket", "kiosk"}


@dataclass
class Part:
    """Geometria di un edificio per un materiale, in coordinate locali (x est, y nord, z su)."""
    material: str
    pos: np.ndarray
    nrm: np.ndarray
    uv: np.ndarray
    tris: np.ndarray
    collide: bool
    center: np.ndarray
    surface: str = ""        # superficie fisica (es. "ROAD" per l'impalcato dei ponti): nodo 1ROAD_...


DETAIL_DIST = 150.0    # m dalla strada: tutte le case, dettaglio pieno
FOTO_DIST = 40.0       # m dalla strada: case che possono avere la facciata vera dalle foto stradali
TOWN_LINK = 35.0       # m fra edifici dello stesso abitato
TOWN_MIN = 15          # edifici per fare un paese/una frazione (si tiene anche lontano dalla strada)
KEEP_KINDS = {"church", "cathedral", "chapel", "basilica", "castle", "tower", "bell_tower", "monastery"}


def select_context(buildings, frame, road=None, near: float = DETAIL_DIST,
                   town_min: int = TOWN_MIN) -> tuple[list, dict]:
    """Sceglie gli edifici che servono: vicini alla strada (`road`, poligono locale) o nei paesi.
    Restituisce (edifici tenuti, conteggi {"vicini", "paesi", "tolti"})."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    from scipy.spatial import cKDTree
    n = len(buildings)
    if n == 0:
        return [], {"vicini": 0, "paesi": 0, "tolti": 0}
    cll = np.array([[b.geom.centroid.x, b.geom.centroid.y] for b in buildings])
    c = frame.lonlat_array_to_local(cll)
    pairs = cKDTree(c).query_pairs(TOWN_LINK, output_type="ndarray")
    g = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n)) if len(pairs) else         coo_matrix((n, n))
    _, lab = connected_components(g, directed=False)
    size = np.bincount(lab)[lab]
    if road is not None:
        d = shapely.distance(shapely.points(c), road)
        is_near = d <= near
    else:
        is_near = np.zeros(n, bool)
    special = np.array([(b.kind or "").lower() in KEEP_KINDS for b in buildings])
    town = (size >= town_min) | special
    keep = is_near | town
    out = [b for b, k in zip(buildings, keep) if k]
    return out, {"vicini": int(is_near.sum()), "paesi": int((town & ~is_near).sum()),
                 "tolti": int((~keep).sum())}


@dataclass
class BuildStats:
    count: int = 0
    by_source: dict = field(default_factory=dict)
    real_height: int = 0
    clipped: int = 0
    dropped: int = 0
    collide: int = 0
    pitched: int = 0
    balconies: int = 0
    footprints: list = field(default_factory=list)   # (poligono locale, z tetto, z base) per anteprime/controlli


def _rand(key: str) -> np.random.Generator:
    """Numeri casuali ripetibili per edificio (stessa pista -> stessi colori e altezze)."""
    return np.random.default_rng(int(hashlib.md5(key.encode()).hexdigest()[:8], 16))


def estimate_height(kind: str, area: float, height: float | None, levels: float | None,
                    rng: np.random.Generator) -> tuple[float, int, bool]:
    """(altezza in m, numero di piani, altezza reale?). 0 piani = edificio senza piani (chiesa, capannone)."""
    if height and 2.5 <= height <= 80:
        return float(height), max(1, int(round((height - 0.5) / FLOOR))), True
    if levels and 1 <= levels <= 25:
        n = int(round(levels))
        return n * FLOOR + PARAPET, n, True
    k = (kind or "yes").lower()
    if k in CHURCH:
        return (6.5 if k == "chapel" else 13.0), 0, False
    if k == "ruins":
        return 3.0, 0, False
    if k in ONE_FLOOR or area < 25:
        return 3.0, 1, False
    if k in FARM:
        return 4.5, 0, False
    if k in SHED_LIKE or (k in ("yes", "building") and area > 600):
        return 7.0, 0, False
    if k == "apartments":
        n = int(rng.choice([3, 4, 5], p=[0.3, 0.45, 0.25]))
    elif k in PUBLIC:
        n = 3
    elif k in HOUSE:
        n = int(rng.choice([1, 2, 3], p=[0.15, 0.6, 0.25]))
    elif area < 60:
        n = int(rng.choice([1, 2], p=[0.35, 0.65]))
    elif area < 150:
        n = int(rng.choice([2, 3], p=[0.6, 0.4]))
    else:
        n = int(rng.choice([2, 3, 4], p=[0.3, 0.5, 0.2]))
    return n * FLOOR + PARAPET, n, False


# ---------------------------------------------------------------------------
# accumulatore di geometria
# ---------------------------------------------------------------------------

class Acc:
    def __init__(self):
        self.data: dict[str, list] = {}

    def add(self, mat: str, pos, nrm, uv, tris):
        self.data.setdefault(mat, []).append((np.asarray(pos, float), np.asarray(nrm, float),
                                              np.asarray(uv, float), np.asarray(tris, np.int64)))

    def quad(self, mat, a, b, c, d, uv, n=None, double=False):
        """Quadrilatero a-b-c-d (antiorario visto dal lato visibile)."""
        p = np.array([a, b, c, d], float)
        if n is None:
            n = np.cross(p[1] - p[0], p[3] - p[0])
            n = n / max(np.linalg.norm(n), 1e-12)
        nn = np.tile(n, (4, 1))
        self.add(mat, p, nn, uv, [[0, 1, 2], [0, 2, 3]])
        if double:
            self.add(mat, p, -nn, uv, [[0, 2, 1], [0, 3, 2]])

    def quad2(self, mat, a, b, c, d, uv, n):
        """Quadrilatero visibile da entrambi i lati con gli stessi 4 vertici (metà dei vertici di due
        facce separate): per fogliame e ringhiere, dove la normale unica non disturba."""
        p = np.array([a, b, c, d], float)
        self.add(mat, p, np.tile(n, (4, 1)), uv, [[0, 1, 2], [0, 2, 3], [0, 2, 1], [0, 3, 2]])

    def tri(self, mat, a, b, c, uv):
        p = np.array([a, b, c], float)
        n = np.cross(p[1] - p[0], p[2] - p[0])
        n = n / max(np.linalg.norm(n), 1e-12)
        self.add(mat, p, np.tile(n, (3, 1)), uv, [[0, 1, 2]])

    def parts(self, collide_mats: set[str], center) -> list[Part]:
        out = []
        for mat, items in self.data.items():
            off = np.cumsum([0] + [len(i[0]) for i in items[:-1]])
            out.append(Part(mat, np.vstack([i[0] for i in items]), np.vstack([i[1] for i in items]),
                            np.vstack([i[2] for i in items]), np.vstack([i[3] + o for i, o in zip(items, off)]),
                            mat in collide_mats, np.asarray(center, float)))
        return out


def _cell_quad(acc: Acc, mat, a, b, z0, z1, cell, vfrac=(0.0, 1.0)):
    """Quad di facciata da a a b (xy), fra z0 e z1, con la cella dell'atlante (o una sua fascia verticale)."""
    u0, v0, u1, v1 = cell_uv(cell)
    va = v0 + (v1 - v0) * vfrac[0]
    vb = v0 + (v1 - v0) * vfrac[1]
    acc.quad(mat, (a[0], a[1], z0), (b[0], b[1], z0), (b[0], b[1], z1), (a[0], a[1], z1),
             [(u0, vb), (u1, vb), (u1, va), (u0, va)])


# ---------------------------------------------------------------------------
# un edificio
# ---------------------------------------------------------------------------

@dataclass
class Plan:
    style: int
    floors: int
    shutters: str          # persiane | tapparelle
    unfinished: int        # piani non finiti in alto
    roof: str              # terrazza | padiglione | capanna | nessuno
    shop: bool
    kind: str


def _plan(b, area, floors, rect_ratio, rng, simple: bool) -> Plan:
    k = (b.kind or "yes").lower()
    style = int(rng.choice(len(STYLES), p=STYLE_WEIGHTS))
    if k in CHURCH:
        style = STYLE_NAMES.index("tufo")
    roof = "terrazza"
    if k in CHURCH:
        roof = "capanna"
    elif k == "ruins":
        roof = "nessuno"
    elif rect_ratio > 0.86 and area < 400 and rng.random() < (0.55 if simple else 0.45):
        roof = "padiglione" if rng.random() < 0.6 else "capanna"
    unfinished = 0
    if floors >= 2 and k not in CHURCH and k not in PUBLIC and roof == "terrazza" and rng.random() < 0.20:
        unfinished = 1 if rng.random() < 0.7 else min(2, floors - 1)
    return Plan(style, floors, "persiane" if rng.random() < 0.65 else "tapparelle", unfinished, roof,
                k in SHOPS or (rng.random() < 0.08), k)


def _ground_cell(plan: Plan, rng) -> int:
    if plan.shop and rng.random() < 0.6:
        return 10
    return int(rng.choice([8, 9, 11, 7, 4], p=[0.24, 0.30, 0.26, 0.10, 0.10]))


def _upper_cell(plan: Plan, balcony: bool, narrow: bool, rng) -> int:
    if balcony:
        return 2 if plan.shutters == "persiane" else 6
    if narrow:
        return int(rng.choice([5, 4, 1], p=[0.4, 0.3, 0.3]))
    if rng.random() < 0.08:
        return 4
    if plan.shutters == "tapparelle":
        return 3
    return 0 if rng.random() < 0.45 else 1


def _facade(acc: Acc, mat: str, ring: np.ndarray, zb: float, z0: float, plan: Plan, z_top_floors: float,
            zt: float, rng, balconies: list, foto=None) -> None:
    nf = plan.floors
    for a, bpt in zip(ring[:-1], ring[1:]):
        L = float(np.hypot(*(bpt - a)))
        if L < 0.05:
            continue
        if foto is not None:
            # facciata vera dalla foto stradale (mesh/foto_facciate.py), se una foto la inquadra bene
            r = foto.wall(a, bpt, zb, zt)
            if r is not None:
                fmat, (u0, v0, u1, v1) = r
                acc.quad(fmat, (*a, zb), (*bpt, zb), (*bpt, zt), (*a, zt), [(u0, v1), (u1, v1), (u1, v0), (u0, v0)])
                continue
        d = (bpt - a) / L
        out = np.array([d[1], -d[0]])
        # zoccolo (dal fondo nel terreno al piano terra)
        if z0 > zb + 0.01:
            _cell_quad(acc, mat, a, bpt, zb, z0, 14, (0.5, 1.0))
        if L < 1.5 or nf == 0:
            # muro corto o edificio senza piani: intonaco pieno
            _cell_quad(acc, mat, a, bpt, z0, zt, 4)
            if zt - z0 > 2.0:
                _plinth(acc, a, bpt, out, zb, z0 + PLINTH_H)
            continue
        nb = max(1, int(round(L / BAY)))
        bw = L / nb
        narrow = bw < 2.4
        balcony_col = [(not narrow) and nf >= 2 and rng.random() < 0.18 for _ in range(nb)]
        for j in range(nb):
            p0 = a + d * (j * bw)
            p1 = a + d * ((j + 1) * bw)
            for i in range(nf):
                za, zc = z0 + i * FLOOR, z0 + (i + 1) * FLOOR
                if i >= nf - plan.unfinished:
                    cell = 13 if rng.random() < 0.5 else 12
                elif i == 0:
                    cell = _ground_cell(plan, rng)
                    if cell in PLINTH_CELLS:          # muro o finestre alte: zoccolatura (non su porte e vetrine)
                        _plinth(acc, p0, p1, out, zb, z0 + PLINTH_H)
                else:
                    cell = _upper_cell(plan, balcony_col[j], narrow, rng)
                    if cell in (2, 6):
                        balconies.append((p0 + d * bw / 2, d, out, za))
                _cell_quad(acc, mat, p0, p1, za, zc, cell)
        # cornicione / parapetto o gronda
        if zt > z_top_floors + 0.01:
            cell = 12 if plan.unfinished else 15
            h = min(1.0, (zt - z_top_floors) / FLOOR)
            _cell_quad(acc, mat, a, bpt, z_top_floors, zt, cell, (0.0, h))


PLINTH_H = 0.85          # altezza della zoccolatura sopra il piano terra (m)
PLINTH_OUT = 0.04        # sporgenza dal muro (m)
PLINTH_CELLS = (4, 7, 11)


def _plinth(acc: Acc, a, b, out, z0, z1):
    """Zoccolatura: fascia di intonaco scuro in basso sul muro, sporgente di pochi centimetri, con il suo
    bordino superiore (dà ombra e spessore alla base delle case)."""
    if z1 <= z0 + 0.05:
        return
    a2, b2 = a + out * PLINTH_OUT, b + out * PLINTH_OUT
    u = float(np.hypot(*(b - a))) / 1.5
    acc.quad("zoccolo", (*a2, z0), (*b2, z0), (*b2, z1), (*a2, z1), [(0, 1), (u, 1), (u, 0), (0, 0)])
    acc.quad("zoccolo", (*a, z1), (*a2, z1), (*b2, z1), (*b, z1), [(0, 0), (0, 0.03), (u, 0.03), (u, 0)],
             n=np.array([0, 0, 1.0]))


def _balcony(acc: Acc, c, d, out, z):
    """Soletta (1,6 x 0,9 m) e ringhiera su tre lati."""
    w, dep, th, hr = 0.8, 0.9, 0.15, 1.0
    a0, a1 = c - d * w, c + d * w
    b0, b1 = a0 + out * dep, a1 + out * dep
    zt_, zb_ = z, z - th
    m = "balcone"
    uv = [(0, 0), (1, 0), (1, 1), (0, 1)]
    acc.quad(m, (*a0, zt_), (*b0, zt_), (*b1, zt_), (*a1, zt_), uv, n=np.array([0, 0, 1.0]))
    acc.quad(m, (*a0, zb_), (*a1, zb_), (*b1, zb_), (*b0, zb_), uv, n=np.array([0, 0, -1.0]))
    acc.quad(m, (*b0, zb_), (*b1, zb_), (*b1, zt_), (*b0, zt_), uv)
    acc.quad(m, (*a0, zb_), (*b0, zb_), (*b0, zt_), (*a0, zt_), uv)
    acc.quad(m, (*b1, zb_), (*a1, zb_), (*a1, zt_), (*b1, zt_), uv)
    r = "ringhiera"
    i = out * 0.04
    for p, q in ((a0 + i, b0 - i), (b0 - i, b1 - i), (b1 - i, a1 + i)):
        Lr = float(np.hypot(*(q - p))) / 2.0
        acc.quad2(r, (*p, zt_), (*q, zt_), (*q, zt_ + hr), (*p, zt_ + hr),
                  [(0, 1), (Lr, 1), (Lr, 0), (0, 0)], n=np.array([*out, 0.3]) / np.hypot(1, 0.3))


def _flat_roof(acc: Acc, p: Polygon, zr: float, zt: float, plan: Plan, rng, mat: str, tanks: bool):
    tri = shapely.constrained_delaunay_triangles(p)
    for t in shapely.get_parts(tri):
        c = np.asarray(t.exterior.coords)[:3]
        if abs(shapely.area(t)) < 1e-4:
            continue
        cr = (c[1, 0] - c[0, 0]) * (c[2, 1] - c[0, 1]) - (c[1, 1] - c[0, 1]) * (c[2, 0] - c[0, 0])
        if cr < 0:
            c = c[[0, 2, 1]]
        acc.tri("terrazza", *[(x, y, zr) for x, y in c], uv=c / 4.0 * [1, -1])
    # parapetto visto da dentro
    if zt > zr + 0.05:
        u0, v0, u1, v1 = cell_uv(4)
        for ring in [p.exterior, *p.interiors]:
            r = np.asarray(ring.coords)[::-1]
            for a, b in zip(r[:-1], r[1:]):
                if np.hypot(*(b - a)) < 0.05:
                    continue
                acc.quad(mat, (*a, zr), (*b, zr), (*b, zt), (*a, zt), [(u0, v1), (u1, v1), (u1, v0), (u0, v0)])
    # cisterne dell'acqua (tipiche dei tetti siciliani)
    if tanks and p.area > 40:
        inner = p.buffer(-1.2)
        if inner.is_empty:
            return
        for _ in range(int(rng.choice([1, 2, 3], p=[0.5, 0.35, 0.15]))):
            x0, y0, x1, y1 = inner.bounds
            for _try in range(10):
                q = np.array([rng.uniform(x0, x1), rng.uniform(y0, y1)])
                if inner.contains(shapely.Point(q)):
                    _cylinder(acc, "cisterna_" + str(rng.choice(["bianca", "blu", "beige"], p=[0.5, 0.3, 0.2])),
                              q, zr, 0.55, 1.15)
                    break


def _cylinder(acc: Acc, mat, c, z0, r, h, sides=10):
    ang = np.linspace(0, 2 * np.pi, sides + 1)
    ring = c + r * np.column_stack([np.cos(ang), np.sin(ang)])
    for k in range(sides):
        a, b = ring[k], ring[k + 1]
        nrm = np.array([*((a + b) / 2 - c), 0.0])
        nrm /= np.linalg.norm(nrm)
        acc.quad(mat, (*a, z0), (*b, z0), (*b, z0 + h), (*a, z0 + h),
                 [(k / sides, 1), ((k + 1) / sides, 1), ((k + 1) / sides, 0), (k / sides, 0)], n=nrm)
    for k in range(sides):
        acc.tri(mat, (*c, z0 + h), (*ring[k], z0 + h), (*ring[k + 1], z0 + h), uv=[(0.5, 0.5), (0, 0), (1, 0)])


def _pitched_roof(acc: Acc, p: Polygon, ze: float, kind: str, wall_mat: str, rect=None):
    """Tetto a falde sul rettangolo minimo della sagoma, con 35 cm di gronda. Pendenza circa 30%."""
    mrr = rect if rect is not None else shapely.minimum_rotated_rectangle(p)
    c = np.asarray(mrr.exterior.coords)[:4]
    e0, e1 = c[1] - c[0], c[2] - c[1]
    if np.hypot(*e0) < np.hypot(*e1):
        e0, e1 = e1, e0
    La, Lb = float(np.hypot(*e0)), float(np.hypot(*e1))
    ua, ub = e0 / La, e1 / Lb
    if ua[0] * ub[1] - ua[1] * ub[0] < 0:   # base destrorsa: v a sinistra di u
        ub = -ub
    ctr = c.mean(axis=0)
    a, b = La / 2 + 0.35, Lb / 2 + 0.35      # gronda di 35 cm
    rise = 0.30 * b
    ze = ze - 0.30 * 0.35                     # così sul filo dei muri il tetto poggia esattamente sul muro
    zr = ze + rise
    k_sl = float(np.hypot(1.0, 0.30))
    gable = kind == "capanna"
    r = a if gable else max(a - b, 0.0)      # semilunghezza del colmo
    # falde lunghe: u lungo la gronda, v (texture) dalla gronda verso il colmo; 2 m per ripetizione
    for s in (-1, 1):
        q = [(-a, s * b), (a, s * b), (r, 0.0), (-r, 0.0)]
        if s > 0:
            q = [q[1], q[0], q[3], q[2]]
        pts = [(*(ctr + ua * u + ub * v), ze if v else zr) for u, v in q]
        uv = [(u / 2.0, -(b - abs(v)) * k_sl / 2.0) for u, v in q]
        acc.quad("coppi", *pts, uv=uv)
    if gable:
        # timpani in muratura sul filo dei muri
        aw, bw_ = La / 2, Lb / 2
        u0, v0, u1, v1 = cell_uv(4)
        for s in (-1, 1):
            t = [(s * aw, -bw_), (s * aw, bw_)]
            if s < 0:
                t = t[::-1]
            pts = [(*(ctr + ua * u + ub * v), ze + 0.30 * 0.35) for u, v in t] + [(*(ctr + ua * s * aw), zr)]
            acc.tri(wall_mat, *pts, uv=[(u0, v1), (u1, v1), ((u0 + u1) / 2, v0)])
    else:
        # falde di testata (padiglione)
        for s in (-1, 1):
            t = [(s * a, -b), (s * a, b)]
            if s < 0:
                t = t[::-1]
            pts = [(*(ctr + ua * u + ub * v), ze) for u, v in t] + [(*(ctr + ua * s * r), zr)]
            uv = [((v + b) / 2.0, 0.0) for _, v in t] + [(b / 2.0, -(a - r) * k_sl / 2.0)]
            acc.tri("coppi", *pts, uv=uv)


def _merlons(acc: Acc, ring: np.ndarray, ztop, mat: str, w=0.7, gap=0.6, h=0.9, inset=0.0):
    """Merli sul coronamento: piccoli blocchi lungo il perimetro (ztop: quota unica o per vertice)."""
    ztop = np.broadcast_to(np.asarray(ztop, float), (len(ring),))
    for k, (a, b) in enumerate(zip(ring[:-1], ring[1:])):
        L = float(np.hypot(*(b - a)))
        if L < w:
            continue
        d = (b - a) / L
        out = np.array([d[1], -d[0]])
        s = gap / 2
        while s + w <= L:
            zt = float(ztop[k] + (ztop[k + 1] - ztop[k]) * (s + w / 2) / L)
            p0, p1 = a + d * s, a + d * (s + w)
            q0, q1 = p0 - out * 0.6, p1 - out * 0.6
            uv = [(0, 0.25), (0.2, 0.25), (0.2, 0), (0, 0)]
            acc.quad(mat, (*p0, zt), (*p1, zt), (*p1, zt + h), (*p0, zt + h), uv)
            acc.quad(mat, (*q1, zt), (*q0, zt), (*q0, zt + h), (*q1, zt + h), uv)
            acc.quad(mat, (*q0, zt), (*p0, zt), (*p0, zt + h), (*q0, zt + h), uv)
            acc.quad(mat, (*p1, zt), (*q1, zt), (*q1, zt + h), (*p1, zt + h), uv)
            acc.quad(mat, (*p0, zt + h), (*p1, zt + h), (*q1, zt + h), (*q0, zt + h), uv, n=np.array([0, 0, 1.0]))
            s += w + gap


def _stone_walls(acc: Acc, ring: np.ndarray, zg: np.ndarray, ztop: np.ndarray, mat: str, scale=(4.0, 4.0)):
    """Muri a texture ripetuta (castello, capannoni, case lontane) da zg-0,5 a ztop, per vertice."""
    su, sv = scale if isinstance(scale, tuple) else (scale, scale)
    zref = float(np.max(ztop))
    s = 0.0
    for k, (a, b) in enumerate(zip(ring[:-1], ring[1:])):
        L = float(np.hypot(*(b - a)))
        if L < 0.05:
            continue
        za, zb_ = zg[k] - 0.5, zg[k + 1] - 0.5
        ta, tb = ztop[k], ztop[k + 1]
        acc.quad(mat, (*a, za), (*b, zb_), (*b, tb), (*a, ta),
                 [(s / su, (zref - za) / sv), ((s + L) / su, (zref - zb_) / sv),
                  ((s + L) / su, (zref - tb) / sv), (s / su, (zref - ta) / sv)])
        s += L


# ---------------------------------------------------------------------------

def build(buildings, frame, ground, net, progress=None, landmarks=None, walls=None,
          simple: bool = False, domain=None, keep_out=None, foto=None) -> tuple[list[Part], BuildStats]:
    """Geometria di tutti gli edifici. `simple=True`: versione leggera per lo sfondo lontano.
    `landmarks`: poligoni (lon/lat, tag) di castelli e fortificazioni; `walls`: linee OSM barrier."""
    prog = progress or (lambda f, m="": None)
    st = BuildStats()
    parts: list[Part] = []
    if domain is None:
        x0, y0, x1, y1 = ground.bounds
        domain = shapely.box(x0 + 3, y0 + 3, x1 - 3, y1 - 3)
    if keep_out is None and net is not None:
        keep_out = net.shoulder.buffer(0.3)
    if keep_out is not None:
        shapely.prepare(keep_out)
    road = net.polygon if net is not None else None
    if road is not None:
        shapely.prepare(road)
    castle_areas = []
    for lm in landmarks or []:
        g = shapely.transform(lm.geom, lambda c: frame.lonlat_array_to_local(c))
        castle_areas.append(g.buffer(0))
    castle_union = shapely.union_all(castle_areas) if castle_areas else None
    castle_near = castle_union.buffer(CASTLE_NEAR) if castle_union is not None else None
    n = len(buildings)
    inside_castle = []
    for i, b in enumerate(buildings):
        if i % 200 == 0:
            prog(i / max(n, 1), f"Edifici: {i}/{n}")
        g = shapely.transform(b.geom, lambda c: frame.lonlat_array_to_local(c))
        if not g.is_valid:
            g = g.buffer(0)
        if g.is_empty or not domain.contains(g.centroid):
            continue
        g = g.intersection(domain)
        area0 = g.area
        if keep_out is not None and keep_out.intersects(g):
            g = g.difference(keep_out)
            if g.area < 0.5 * area0:
                st.dropped += 1
                continue
            st.clipped += 1
        g = shapely.simplify(g, 0.2)
        polys = [p for p in shapely.get_parts(g) if p.geom_type == "Polygon" and p.area >= MIN_AREA]
        if not polys:
            continue
        rng = _rand(b.id)
        is_castle = castle_union is not None and (
            castle_union.contains(g.centroid)
            or ((b.kind or "yes").lower() not in RESIDENTIAL and castle_near.contains(g.centroid)))
        dist = road.distance(g) if road is not None else np.inf
        collide = dist < COLLIDE_DIST
        far = dist > DETAIL_DIST          # oltre 150 m dalla strada: versione semplice (più leggera)
        st.count += 1
        st.collide += int(collide)
        st.by_source[b.source] = st.by_source.get(b.source, 0) + 1
        for p in polys:
            p = shapely.geometry.polygon.orient(p, 1.0)
            if is_castle:
                inside_castle.append(p)
                _castle_building(parts, p, ground, b, collide, st)
                continue
            h, floors, real = estimate_height(b.kind, area0, b.height, b.levels, rng)
            st.real_height += int(real)
            _house(parts, p, ground, b, h, floors, rng, collide, simple or far, st,
                   foto if (foto is not None and dist < FOTO_DIST) else None)
    # castelli mappati solo come area (senza edifici dentro): la sagoma stessa diventa il mastio
    for ca in castle_areas:
        if not any(ca.intersects(p) for p in inside_castle) and domain.contains(ca.centroid):
            for p in shapely.get_parts(ca):
                if p.geom_type == "Polygon" and p.area > MIN_AREA:
                    from types import SimpleNamespace
                    _castle_building(parts, shapely.geometry.polygon.orient(p, 1.0), ground,
                                     SimpleNamespace(height=None, id="castello"), True, st)
    # mura del castello e muretti di campagna
    for w in walls or []:
        _barrier(parts, w, frame, ground, domain, keep_out, road)
    prog(1.0, f"Edifici: {st.count}")
    return parts, st


def _house(parts, p, ground, b, h, floors, rng, collide, simple, st, foto=None):
    ext = np.asarray(p.exterior.coords)
    zg = ground.height_at(ext[:-1])
    zmin, zmax = float(zg.min()), float(zg.max())
    zb = zmin - 0.6
    mrr = shapely.minimum_rotated_rectangle(p)
    ratio = p.area / max(mrr.area, 1e-9)
    acc = Acc()
    if floors == 0:
        # chiese, capannoni, ruderi: muri alti senza piani
        k = (b.kind or "").lower()
        if k in CHURCH:
            mat = "facciata_tufo"
            plan = Plan(STYLE_NAMES.index("tufo"), 0, "persiane", 0, "capanna", False, k)
        else:
            mat = "capannone" if k != "ruins" else "pietra"
            plan = Plan(0, 0, "persiane", 0, "terrazza" if k != "ruins" else "nessuno", False, k)
        zt = max(zmin + h, zmax + 2.6)
        if mat == "facciata_tufo":
            _facade(acc, mat, ext, zb, zmin, plan, zt, zt, rng, [])
        else:
            _stone_walls(acc, ext, np.r_[zg, zg[:1]], np.full(len(ext), zt), mat)
        if plan.roof == "capanna" and ratio > 0.75:
            _pitched_roof(acc, p, zt, "capanna", mat, mrr)
            st.pitched += 1
        elif plan.roof != "nessuno":
            _flat_roof(acc, p, zt, zt, plan, rng, mat, tanks=False)
    else:
        # sui pendii: al massimo MAX_EXTRA piani in più verso valle; il resto del dislivello è un basamento
        # in pietra (come le case costruite sui terreni ripidi). Prima un edificio su una rupe di 29 m
        # diventava un condominio di 12 piani accanto al castello.
        extra = int((zmax - zmin) / FLOOR + 0.35)
        base = 0.0
        if extra > MAX_EXTRA:
            base = (extra - MAX_EXTRA) * FLOOR
            extra = MAX_EXTRA
        plan = _plan(b, p.area, floors + extra, ratio, rng, simple)
        mat = ("lontano_" if simple else "facciata_") + STYLE_NAMES[plan.style]
        z0 = zmin + 0.1 + base
        zf = zb                      # piede della facciata
        if base > 0:
            # a monte il terreno è più alto del basamento: lì il muro resta sottoterra (mai capovolto)
            _stone_walls(acc, ext, np.minimum(np.r_[zg, zg[:1]] - 0.6, z0 - 0.6), np.full(len(ext), z0 - 0.3),
                         "pietra")
            zf = z0 - 0.3
        ztf = z0 + plan.floors * FLOOR
        pitched = plan.roof in ("padiglione", "capanna")
        zt = ztf + (0.3 if pitched or plan.unfinished else PARAPET)
        balconies = []
        if simple:
            foot = np.r_[zg, zg[:1]] - 0.1 if base == 0 else np.full(len(ext), zf)
            _stone_walls(acc, ext, foot, np.full(len(ext), zt - 0.3), mat, scale=(BAY, FLOOR))
        else:
            for k_, ring in enumerate([p.exterior, *p.interiors]):
                _facade(acc, mat, np.asarray(ring.coords), zf, z0, plan, ztf, zt, rng, balconies,
                        foto if k_ == 0 else None)
            for c, d, out, z in balconies:
                _balcony(acc, c, d, out, z)
            st.balconies += len(balconies)
        if pitched:
            _pitched_roof(acc, p, zt, plan.roof, mat, mrr)
            st.pitched += 1
        else:
            _flat_roof(acc, p, zt - (0.3 if plan.unfinished else PARAPET) + 0.05, zt, plan, rng, mat,
                       tanks=not simple and plan.kind not in PUBLIC)
    walls_mats = {k for k in acc.data if k.startswith(("facciata_", "capannone", "pietra", "foto_facciata_"))}
    parts.extend(acc.parts(walls_mats if collide else set(), np.asarray(p.centroid.coords[0])))
    st.footprints.append((p, float(zt), zb))


def _castle_building(parts, p, ground, b, collide, st):
    """Castello su rupe: muri in pietrame che seguono il terreno (alti h sopra la roccia in ogni punto,
    come le mura medievali che scalano la rupe), con merli sul coronamento. Senza tetto se il dislivello è
    forte (corte aperta), altrimenti terrazza."""
    ext = np.asarray(p.exterior.coords)
    zg = ground.height_at(ext[:-1])
    h = max(b.height, 4.0) if getattr(b, "height", None) else 10.0
    zz = np.r_[zg, zg[:1]]
    top = np.maximum(zz + h, float(zg.max()) + 2.5 - 0.0 * zz)
    top = np.minimum(top, zz + h + 6.0)   # sul lato a valle al massimo 6 m in più
    acc = Acc()
    _stone_walls(acc, ext, zz, top, "pietra_castello")
    if np.ptp(top) < 1.0:
        _flat_roof(acc, p, float(top.mean()) - 0.05, float(top.mean()), None, None, "pietra_castello", tanks=False)
    _merlons(acc, ext, top, "pietra_castello")
    parts.extend(acc.parts({"pietra_castello"} if collide else set(), np.asarray(p.centroid.coords[0])))
    st.footprints.append((p, float(top.max()), float(zg.min()) - 0.5))


WALL_MIN_LEN = 5.0      # m: muri e muretti più corti non si costruiscono


def _barrier(parts, w, frame, ground, domain, keep_out, road):
    """Mura (city_wall: 7 m con merli), muri e muretti a secco (1-1,5 m) lungo le linee OSM."""
    kind = w.tags.get("barrier", "")
    if kind not in ("city_wall", "wall", "retaining_wall"):
        return
    line = shapely.LineString(frame.lonlat_array_to_local(w.lonlat))
    line = line.intersection(domain)
    if keep_out is not None:
        line = line.difference(keep_out.buffer(0.5))
    for ln in shapely.get_parts(line):
        if ln.geom_type != "LineString" or ln.length < WALL_MIN_LEN:
            continue                      # spezzoni corti (resti del taglio vicino alla strada): sembrano pilastri
        c = np.asarray(shapely.segmentize(ln, 4.0).coords)
        zg = ground.height_at(c)
        if kind == "city_wall":
            h, th, mat = 7.0, 1.2, "pietra_castello"
        else:
            h, th, mat = (1.1 if kind == "wall" else 1.5), 0.45, "muretto"
        acc = Acc()
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(c, axis=0).T))]
        top = zg + h
        sc = 2.0 if mat == "muretto" else 4.0
        for k in range(len(c) - 1):
            # lati calcolati sulla direzione del singolo tratto: con la direzione media dei vertici, nelle
            # svolte strette i due lati si incrociavano e qualche faccia risultava girata al contrario
            d = c[k + 1] - c[k]
            ln_ = np.hypot(*d)
            if ln_ < 1e-3:
                continue
            nk = np.array([d[1], -d[0]]) / ln_ * th / 2
            right = {k: c[k] + nk, k + 1: c[k + 1] + nk}
            left = {k: c[k] - nk, k + 1: c[k + 1] - nk}
            for A, B, sgn in ((right[k], right[k + 1], 1), (left[k + 1], left[k], -1)):
                za, zb_ = (zg[k] - 0.4, zg[k + 1] - 0.4) if sgn > 0 else (zg[k + 1] - 0.4, zg[k] - 0.4)
                ta, tb = (top[k], top[k + 1]) if sgn > 0 else (top[k + 1], top[k])
                s0, s1 = (s[k], s[k + 1]) if sgn > 0 else (s[k + 1], s[k])
                acc.quad(mat, (*A, za), (*B, zb_), (*B, tb), (*A, ta),
                         [(s0 / sc, -za / sc + 10), (s1 / sc, -zb_ / sc + 10), (s1 / sc, -tb / sc + 10),
                          (s0 / sc, -ta / sc + 10)])
            acc.quad(mat, (*right[k], top[k]), (*right[k + 1], top[k + 1]), (*left[k + 1], top[k + 1]),
                     (*left[k], top[k]), [(0, 0), (s[k + 1] - s[k], 0), (s[k + 1] - s[k], th), (0, th)])
        if kind == "city_wall":
            _merlons(acc, c, top, mat, w=0.8, gap=0.7, h=0.9)
        near = road is not None and road.distance(ln) < 20
        parts.extend(acc.parts({mat} if near else set(), c.mean(axis=0)))
