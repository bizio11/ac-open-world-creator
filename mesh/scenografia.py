"""Scenografia da rally: elementi solo da vedere (nessuna collisione), fuori dalla banchina.

Lungo il tracciato, ogni 350-650 m circa, una «postazione» a caso:
- pubblico: 2-4 transenne metalliche zincate e dietro 3-8 persone;
- commissario: una persona in tuta arancione con la bandiera gialla (a volte con una sedia pieghevole);
- gomme: 2-3 pile di pneumatici all'esterno di una curva (o dove capita, in rettilineo).
Le postazioni si saltano sui ponti, agli incroci, sulle altre strade, dentro le case e dove il terreno a
lato è troppo ripido.

Solo punto-punto:
Sulle strade di montagna il terreno a lato scende: la partenza sta su una piazzola in piano alla quota della
strada (al massimo 1,6 m sopra il terreno), raccordata al terreno da una scarpata di ghiaia, non da un muro.
- prima della partenza, a lato strada: gazebo bianco, tavolino con tovaglia e sedie, il tabellone del
  cronometro su un treppiede e tre commissari (uno con la bandiera vicino alla linea);
- dopo l'arrivo: (PARKING, spento per ora) un piazzale con 4-5 auto ferme di vari colori.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import shapely

from export.tex_scena import MARSHAL_H, MARSHAL_W, MARSHAL_X, marshal_uv
from export.tex_scena import uv as col_uv
from .edifici import Acc, Part
from .oggetti import Layout, _at
from .strada import SHOULDER, STEP

MAT = "scena"            # tavolozza opaca (persone, tavoli, gomme)
MAT_SHINY = "scena_lucido"   # stessa tavolozza un po' lucida (auto, metallo)
MAT_BARRIER = "transenna"
MAT_CLOCK = "cronometro"
MAT_MARSHAL = "commissario"   # sagome dei commissari (alfa a soglia)
MAT_PAD = "cemento"
MAT_SLOPE = "banchina"   # scarpata di ghiaia e terra attorno alle piazzole
PARKING = False          # parco auto dopo l'arrivo: tolto per ora (le auto a blocchi sembravano finte)

SPOT_EVERY = (350.0, 650.0)
CLOTHES = ("blu", "jeans", "nero", "bianco", "rosso", "verde", "beige", "grigio", "giallo", "azzurro",
           "marrone", "bordeaux")
SKIN = ("pelle1", "pelle2", "pelle3")
HAIR = ("capelli1", "capelli2", "capelli3", "capelli1")
CARS = ("auto_rossa", "auto_blu", "auto_bianca", "auto_nera", "auto_gialla", "auto_argento", "auto_verde",
        "auto_arancio")


@dataclass
class Stats:
    pubblico: int = 0
    commissari: int = 0
    gomme: int = 0
    persone: int = 0
    transenne: int = 0
    auto: int = 0
    partenza: bool = False
    parco: bool = False


# ---------------------------------------------------------------------------
# geometria
# ---------------------------------------------------------------------------

def _face(acc: Acc, mat: str, pts, uvs, out) -> None:
    """Poligono convesso; l'ordine dei vertici si sistema da solo perché la faccia guardi verso `out`."""
    p = np.asarray(pts, float)
    n = np.cross(p[1] - p[0], p[2] - p[0])
    if np.dot(n, out) < 0:
        p = p[::-1]
        uvs = list(uvs)[::-1]
        n = -n
    n = n / max(np.linalg.norm(n), 1e-12)
    tris = [[0, i, i + 1] for i in range(1, len(p) - 1)]
    acc.add(mat, p, np.tile(n, (len(p), 1)), uvs, tris)


def _box(acc: Acc, mat: str, color: str, c, f, hx: float, hy: float, z0: float, z1: float, bottom=False):
    """Parallelepipedo dritto: base centrata in c (xy), hx lungo la direzione f, hy di lato, da z0 a z1."""
    c = np.asarray(c, float)
    f = np.asarray(f, float) / max(np.linalg.norm(f), 1e-9)
    l = np.array([-f[1], f[0]])
    q = [c - f * hx - l * hy, c + f * hx - l * hy, c + f * hx + l * hy, c - f * hx + l * hy]
    # usura: i lati sono più sporchi in basso (la tavolozza va da pulito a sporco dentro ogni riquadro)
    lo = 0.8
    uvc = [col_uv(color, lo), col_uv(color, lo), col_uv(color, 0.0), col_uv(color, 0.0)]
    mid = np.array([*c, (z0 + z1) / 2])
    for k in range(4):
        a, b = q[k], q[(k + 1) % 4]
        pts = [(*a, z0), (*b, z0), (*b, z1), (*a, z1)]
        _face(acc, mat, pts, uvc, np.array([*((a + b) / 2), (z0 + z1) / 2]) - mid)
    _face(acc, mat, [(*p, z1) for p in q], [col_uv(color, 0.2)] * 4, np.array([0, 0, 1.0]))
    if bottom:
        _face(acc, mat, [(*p, z0) for p in q], [col_uv(color, 0.8)] * 4, np.array([0, 0, -1.0]))


def _cyl(acc: Acc, mat: str, color: str, cap: str, c3, axis, r: float, h: float, n: int = 12, wear: float = 0.3):
    """Cilindro di raggio r e lunghezza 2h attorno all'asse (vettore 3D) che passa per c3, con i tappi."""
    c3 = np.asarray(c3, float)
    a = np.asarray(axis, float)
    a /= np.linalg.norm(a)
    u = np.cross(a, [0, 0, 1.0]) if abs(a[2]) < 0.9 else np.cross(a, [1.0, 0, 0])
    u /= np.linalg.norm(u)
    v = np.cross(a, u)
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    ring = np.cos(t)[:, None] * u + np.sin(t)[:, None] * v
    A, B = c3 - a * h + r * ring, c3 + a * h + r * ring
    uvc = [col_uv(color, wear)] * 4
    for i in range(n):
        j = (i + 1) % n
        _face(acc, mat, [A[i], A[j], B[j], B[i]], uvc, (ring[i] + ring[j]))
    uvp = [col_uv(cap, wear)] * n
    _face(acc, mat, B, uvp, a)
    _face(acc, mat, A, uvp, -a)


def _person(acc: Acc, rng, c, f, z: float, kind: str = "pubblico") -> None:
    """Persona in piedi alta 1,65-1,85 m rivolta verso f. kind: pubblico o commissario (tuta arancione)."""
    s = rng.uniform(0.94, 1.06)
    f = np.asarray(f, float) / np.linalg.norm(f)
    l = np.array([-f[1], f[0]])
    skin, hair = SKIN[rng.integers(3)], HAIR[rng.integers(4)]
    if kind == "commissario":
        top = legs = "arancio"
        shoes = "nero"
    else:
        top = CLOTHES[rng.integers(len(CLOTHES))]
        legs = ("jeans", "nero", "beige", "grigio", "blu")[rng.integers(5)]
        shoes = ("nero", "bianco", "marrone")[rng.integers(3)]
    for side in (-1, 1):                                   # gambe e scarpe
        p = c + l * side * 0.10 * s
        _box(acc, MAT, shoes, p + f * 0.04, f, 0.13 * s, 0.055 * s, z, z + 0.08 * s)
        _box(acc, MAT, legs, p, f, 0.075 * s, 0.07 * s, z + 0.08 * s, z + 0.86 * s)
    _box(acc, MAT, top, c, f, 0.12 * s, 0.21 * s, z + 0.84 * s, z + 1.44 * s)          # busto
    if kind == "commissario":                              # fascia catarifrangente
        _box(acc, MAT, "catarifr", c, f, 0.125 * s, 0.215 * s, z + 1.04 * s, z + 1.10 * s)
    for side in (-1, 1):                                   # braccia
        p = c + l * side * 0.27 * s
        _box(acc, MAT, top, p, f, 0.06 * s, 0.055 * s, z + 0.95 * s, z + 1.42 * s)
        _box(acc, MAT, skin, p, f, 0.05 * s, 0.045 * s, z + 0.80 * s, z + 0.95 * s)
    _box(acc, MAT, skin, c, f, 0.05 * s, 0.05 * s, z + 1.44 * s, z + 1.50 * s)         # collo
    _box(acc, MAT, skin, c + f * 0.01, f, 0.10 * s, 0.085 * s, z + 1.50 * s, z + 1.72 * s)
    _box(acc, MAT, hair, c - f * 0.015, f, 0.095 * s, 0.09 * s, z + 1.66 * s, z + 1.76 * s)


def _marshal(acc: Acc, rng, c, f, z: float, variant: str) -> None:
    """Commissario: sagoma disegnata (export/tex_scena.py, pettorina opaca, bandiera mossa) su un piano
    verticale rivolto verso f, visibile dai due lati. Le normali tendono verso l'alto e un po' in avanti, come
    per gli alberi: niente facce piatte arancioni che si accendono al sole."""
    f = np.asarray(f, float)
    f = f / max(np.linalg.norm(f), 1e-9)
    l = np.array([-f[1], f[0]])                         # destra di chi guarda il commissario
    s = rng.uniform(0.95, 1.05)
    W, H, X = MARSHAL_W * s, MARSHAL_H * s, MARSHAL_X * s
    a, b = c - l * X, c + l * (W - X)
    u0, u1 = marshal_uv(variant)
    p = np.array([(*a, z - 0.02), (*b, z - 0.02), (*b, z - 0.02 + H), (*a, z - 0.02 + H)])
    side = np.array([[-1.0], [1.0], [1.0], [-1.0]]) * np.r_[l, 0.0][None] * 0.35
    nrm = np.r_[f, 0.0][None] * 0.55 + np.array([0, 0, 0.85]) + side
    nrm = nrm / np.linalg.norm(nrm, axis=1, keepdims=True)
    acc.add(MAT_MARSHAL, p, nrm, [(u0, 1), (u1, 1), (u1, 0), (u0, 0)], [[0, 1, 2], [0, 2, 3], [0, 2, 1], [0, 3, 2]])


def _flag(acc: Acc, c, f, z: float, color: str = "band_gialla") -> None:
    """Bandiera tenuta in mano (asta e drappo di 60 × 45 cm)."""
    f = np.asarray(f, float) / np.linalg.norm(f)
    l = np.array([-f[1], f[0]])
    p = c + l * 0.32 + f * 0.10
    _box(acc, MAT, "legno", p, f, 0.012, 0.012, z + 0.9, z + 1.95)
    a, b = p + l * 0.01, p + l * 0.61
    uvc = [col_uv(color)] * 4
    acc.quad(MAT, (*a, z + 1.5), (*b, z + 1.5), (*b, z + 1.95), (*a, z + 1.95), uvc, double=True)


def _tyre_stack(acc: Acc, c, z: float, n: int) -> None:
    for k in range(n):
        # gomme vecchie: impolverate in modo diverso l'una dall'altra, più sporche in basso
        _cyl(acc, MAT, "gomma", "gomma_fianco", (*c, z + 0.11 + 0.22 * k), (0, 0, 1.0), 0.31, 0.11, 12,
             wear=float(np.clip(0.9 - 0.25 * k + 0.3 * ((k * 0.618 + c[0]) % 1 - 0.5), 0, 1)))


def _barrier(acc: Acc, a, b, za: float, zb: float) -> None:
    """Transenna metallica fra a e b (circa 2 m), alta 1,1 m, con i piedi a T."""
    d = (b - a) / max(np.linalg.norm(b - a), 1e-9)
    acc.quad(MAT_BARRIER, (*a, za + 0.06), (*b, zb + 0.06), (*b, zb + 1.12), (*a, za + 1.12),
             [(0, 1), (1, 1), (1, 0), (0, 0)], double=True)
    for p, z in ((a + d * 0.05, za), (b - d * 0.05, zb)):
        _box(acc, MAT_SHINY, "metallo", p, np.array([-d[1], d[0]]), 0.28, 0.02, z, z + 0.05)


def _chair(acc: Acc, c, f, z: float, color: str = "plastica_bianca") -> None:
    f = np.asarray(f, float) / np.linalg.norm(f)
    _box(acc, MAT, color, c, f, 0.21, 0.21, z + 0.42, z + 0.46)
    _box(acc, MAT, color, c - f * 0.19, f, 0.02, 0.21, z + 0.46, z + 0.88)
    l = np.array([-f[1], f[0]])
    for sx in (-1, 1):
        for sy in (-1, 1):
            _box(acc, MAT, color, c + f * sx * 0.18 + l * sy * 0.18, f, 0.015, 0.015, z, z + 0.42)


def _car(acc: Acc, c, f, z: float, paint: str) -> None:
    """Auto da rally ferma: scocca, abitacolo con vetri scuri, ruote, fari e numero sulla portiera."""
    f = np.asarray(f, float) / np.linalg.norm(f)
    l = np.array([-f[1], f[0]])
    _box(acc, MAT_SHINY, paint, c, f, 2.0, 0.88, z + 0.22, z + 0.72)                    # scocca
    _box(acc, MAT_SHINY, paint, c + f * 1.45, f, 0.55, 0.86, z + 0.72, z + 0.80)        # cofano
    _box(acc, MAT_SHINY, "vetro", c - f * 0.20, f, 0.95, 0.80, z + 0.72, z + 1.18)      # abitacolo (vetri)
    _box(acc, MAT_SHINY, paint, c - f * 0.25, f, 0.80, 0.81, z + 1.18, z + 1.26)        # tetto
    for sy in (-1, 1):                                                                  # numero sulle porte
        _box(acc, MAT, "numero", c + l * sy * 0.87 - f * 0.1, f, 0.32, 0.015, z + 0.35, z + 0.65)
        _box(acc, MAT, "fanale", c + f * 1.98 + l * sy * 0.62, f, 0.03, 0.14, z + 0.52, z + 0.64)
        _box(acc, MAT, "stop", c - f * 1.98 + l * sy * 0.64, f, 0.03, 0.14, z + 0.56, z + 0.68)
    for sx in (-1.3, 1.3):
        for sy in (-1, 1):
            w = np.array([*(c + f * sx + l * sy * 0.80), z + 0.31])
            _cyl(acc, MAT, "gomma", "cerchio", w, (*l, 0.0), 0.31, 0.10, 12)


def _clock_stand(acc: Acc, c, face_dir, z: float) -> None:
    """Tabellone del cronometro (1,2 × 0,45 m) su treppiede, con la faccia verso face_dir."""
    f = np.asarray(face_dir, float) / np.linalg.norm(face_dir)
    l = np.array([-f[1], f[0]])
    for ang in (0, 2.1, 4.2):
        q = c + 0.35 * (np.cos(ang) * f + np.sin(ang) * l)
        _box(acc, MAT_SHINY, "metallo_scuro", (q + c) / 2, q - c, 0.18, 0.015, z, z + 0.05)
    _box(acc, MAT_SHINY, "metallo_scuro", c, f, 0.025, 0.025, z, z + 1.75)
    _box(acc, MAT, "nero", c, f, 0.07, 0.62, z + 1.72, z + 2.22)
    p = c + f * 0.075
    a, b = p + l * 0.60, p - l * 0.60          # da sinistra a destra visto da davanti (chi guarda va verso -f)
    _face(acc, MAT_CLOCK, [(*a, z + 1.75), (*b, z + 1.75), (*b, z + 2.19), (*a, z + 2.19)],
          [(0, 1), (1, 1), (1, 0), (0, 0)], np.array([*f, 0.0]))


def _gazebo(acc: Acc, c, f, z: float, size: float = 3.0) -> None:
    f = np.asarray(f, float) / np.linalg.norm(f)
    l = np.array([-f[1], f[0]])
    h = size / 2
    for sx in (-1, 1):
        for sy in (-1, 1):
            _box(acc, MAT_SHINY, "metallo", c + f * sx * h + l * sy * h, f, 0.025, 0.025, z, z + 2.3)
    _box(acc, MAT, "telo", c, f, h + 0.05, h + 0.05, z + 2.3, z + 2.42, bottom=True)
    q = [c + f * h + l * h, c - f * h + l * h, c - f * h - l * h, c + f * h - l * h]
    top = np.array([*c, z + 3.0])
    uvc = [col_uv("telo")] * 3
    for k in range(4):
        a, b = q[k], q[(k + 1) % 4]
        _face(acc, MAT, [(*a, z + 2.42), (*b, z + 2.42), top], uvc,
              np.array([*((a + b) / 2 - c), 0.5]))


def _table(acc: Acc, c, f, z: float) -> None:
    f = np.asarray(f, float) / np.linalg.norm(f)
    l = np.array([-f[1], f[0]])
    _box(acc, MAT, "tovaglia", c, f, 0.40, 0.80, z + 0.50, z + 0.76, bottom=True)
    for sx in (-1, 1):
        for sy in (-1, 1):
            _box(acc, MAT_SHINY, "metallo", c + f * sx * 0.35 + l * sy * 0.74, f, 0.02, 0.02, z, z + 0.50)
    _box(acc, MAT, "nero", c + l * 0.3, f, 0.12, 0.17, z + 0.76, z + 0.78)          # cartellina
    _box(acc, MAT, "metallo_scuro", c - l * 0.35, f, 0.08, 0.05, z + 0.76, z + 0.80)   # radio


# ---------------------------------------------------------------------------
# posizionamento
# ---------------------------------------------------------------------------

class _Site:
    def __init__(self, drive, net, ground, buildings_fp):
        self.drive, self.net, self.ground = drive, net, ground
        self.block = net.shoulder.buffer(0.6)
        if buildings_fp:
            self.block = shapely.union_all([self.block] + [p.buffer(0.8) for p, *_ in buildings_fp])
        shapely.prepare(self.block)
        self.bridge = np.concatenate([np.asarray(ln.bridge, bool) for ln in net.lines])
        self.jz = getattr(net, "junction_zone", np.zeros(len(net.xy), bool))

    def free(self, pts) -> bool:
        pts = np.atleast_2d(pts)
        return not shapely.intersects(self.block, shapely.points(pts)).any()

    def z(self, pts) -> np.ndarray:
        return self.ground.height_at(np.atleast_2d(np.asarray(pts, float)))

    def flat(self, pts, tol: float) -> bool:
        z = self.z(pts)
        return bool(np.all(np.isfinite(z))) and float(z.max() - z.min()) <= tol

    def road_ok(self, p) -> bool:
        _, i = self.net._tree.query(p)
        lo, hi = max(0, i - 6), i + 7
        return not (self.bridge[lo:hi].any() or self.jz[lo:hi].any())


def _frame(drive, s: float, closed: bool):
    c, z, d = _at(drive.xy, drive.z, drive.tangent, s, closed)
    n = len(drive.xy)
    i = int(round(s / STEP)) % n if closed else int(np.clip(round(s / STEP), 0, n - 1))
    return c, z, d, np.array([-d[1], d[0]]), float(drive.width[i]) / 2


def _spot(acc: Acc, site: _Site, drive, s: float, closed: bool, rng, st: Stats) -> bool:
    c, zr, d, left, hw = _frame(drive, s, closed)
    if not site.road_ok(c):
        return False
    # curva: si sta all'esterno (si vede arrivare l'auto); in rettilineo un lato a caso
    _, _, d2 = _at(drive.xy, drive.z, drive.tangent, s + 20, closed)
    turn = d[0] * d2[1] - d[1] * d2[0]
    side = (-1.0 if turn > 0 else 1.0) if abs(turn) > 0.05 else float(rng.choice([-1, 1]))
    kind = rng.choice(["pubblico", "commissario", "gomme"], p=[0.45, 0.30, 0.25])
    if kind == "gomme" and abs(turn) <= 0.05 and rng.random() < 0.5:
        kind = "pubblico"
    out = left * side
    base = hw + SHOULDER
    face = -out                                          # le persone guardano la strada
    if kind == "pubblico":
        n = int(rng.integers(2, 5))
        L = 2.0 * n
        a0 = c - d * L / 2 + out * (base + 1.4)
        ends = [a0 + d * 2.0 * k for k in range(n + 1)]
        crowd = [c + d * rng.uniform(-L / 2 + 0.3, L / 2 - 0.3) + out * (base + rng.uniform(2.0, 3.4))
                 for _ in range(int(rng.integers(3, 9)))]
        pts = np.array(ends + crowd)
        if not site.free(pts) or not site.flat(pts, 2.0):
            return False
        zs = site.z(np.array(ends))
        for k in range(n):
            _barrier(acc, ends[k], ends[k + 1], zs[k], zs[k + 1])
        zc = site.z(np.array(crowd))
        for p, z in zip(crowd, zc):
            f = face + d * rng.uniform(-0.6, 0.6)            # guardano un po' verso dove arrivano le auto
            _person(acc, rng, p, f, float(z))
        st.pubblico += 1
        st.transenne += n
        st.persone += len(crowd)
    elif kind == "commissario":
        p = c + out * (base + 1.3)
        q = p + d * 0.8 + out * 0.4
        if not site.free(np.array([p, q])) or not site.flat(np.array([p, q]), 1.0):
            return False
        z = float(site.z(p)[0])
        f = face - d * 0.5                                   # guarda verso chi arriva
        _marshal(acc, rng, p, f, z, ("gialla_tesa", "gialla_alzata")[int(rng.integers(2))])
        if rng.random() < 0.5:
            _chair(acc, q, face, float(site.z(q)[0]), "plastica_rossa")
        st.commissari += 1
        st.persone += 1
    else:
        stacks = [c + d * (k - 1) * 0.66 + out * (base + 0.6) for k in range(int(rng.integers(2, 4)))]
        pts = np.array(stacks)
        if not site.free(pts) or not site.flat(pts, 1.0):
            return False
        for p, z in zip(stacks, site.z(pts)):
            _tyre_stack(acc, p, float(z), int(rng.integers(3, 5)))
        st.gomme += 1
    return True


PAD_MAX_DROP = 1.6      # m: la piazzola sta al massimo 1,6 m sopra il terreno più basso sotto di lei
PAD_MAX_DROP_STEEP = 3.0   # secondo tentativo se lungo la strada non c'è un posto così piano
PAD_SLOPE = 1.5         # scarpata: 1,5 m in orizzontale per ogni metro di dislivello (niente muri alti)


def _platform(acc: Acc, site: _Site, c, d, out, near: float, depth: float, length: float, zp: float,
              max_drop: float = PAD_MAX_DROP):
    """Piazzola piana a quota zp fra near e near+depth dall'asse (lato out), lunga `length`, raccordata al
    terreno sui tre lati esterni da una scarpata in pendenza (non un muro verticale). None se il terreno sale
    sopra la piazzola o se scende più di PAD_MAX_DROP."""
    na, nb = max(2, int(round(depth / 2))), max(2, int(round(length / 2)))
    A = np.linspace(near, near + depth, na + 1)
    B = np.linspace(-length / 2, length / 2, nb + 1)
    G = c[None, None] + out[None, None] * A[:, None, None] + d[None, None] * B[None, :, None]
    Zg = site.z(G.reshape(-1, 2)).reshape(na + 1, nb + 1)
    if not np.all(np.isfinite(Zg)) or Zg.max() > zp + 0.15 or zp - Zg.min() > max_drop:
        return None
    for i in range(na):
        for j in range(nb):
            pts = [(*G[i, j], zp), (*G[i, j + 1], zp), (*G[i + 1, j + 1], zp), (*G[i + 1, j], zp)]
            _face(acc, MAT_PAD, pts, [(q[0] / 4, q[1] / 4) for q in pts], np.array([0, 0, 1.0]))
    # bordo esterno e due fianchi: scarpata verso l'esterno fino a 20 cm sotto il terreno
    edges = [[(na, j) for j in range(nb + 1)], [(i, 0) for i in range(na + 1)], [(i, nb) for i in range(na + 1)]]
    dirs = {}
    for e, v in zip(edges, (out, -d, d)):
        for k in e:
            dirs[k] = dirs.get(k, np.zeros(2)) + v
    foot = {}
    for k, v in dirs.items():
        top = G[k]
        drop = max(zp - float(Zg[k]), 0.0) + 0.2
        p = top + v * drop * PAD_SLOPE                     # (agli angoli la scarpata va in diagonale)
        zf = float(site.z(p[None])[0])
        if not np.isfinite(zf):
            zf = float(Zg[k])
        foot[k] = (p, min(zf, float(Zg[k])) - 0.2)
    mid = c + out * (near + depth / 2)
    for e in edges:
        for k0, k1 in zip(e[:-1], e[1:]):
            a, b = G[k0], G[k1]
            (fa, za), (fb, zb) = foot[k0], foot[k1]
            L = float(np.hypot(*(b - a)))
            _face(acc, MAT_SLOPE, [(*fa, za), (*fb, zb), (*b, zp), (*a, zp)],
                  [(0, 0), (L / 3, 0), (L / 3, 1), (0, 1)], np.array([*((a + b) / 2 - mid), 0.6]))
    return zp


def _start_area(acc: Acc, site: _Site, drive, s: float, rng, st: Stats) -> None:
    """Gazebo, tavolino, cronometro e commissari accanto alla linea di partenza, su una piazzola in piano."""
    for max_drop, back, side in ((m, b, sd) for m in (PAD_MAX_DROP, PAD_MAX_DROP_STEEP)
                                 for b in (4.0, 10.0, 18.0, 28.0, 40.0, 55.0) for sd in (1.0, -1.0)):
        c, zr, d, left, hw = _frame(drive, s - back, False)
        out = left * side
        near = hw + SHOULDER + 0.8
        corners = [c + out * a + d * b for a in (near, near + 4.2) for b in (-3.0, 3.0)]
        if not site.free(np.array(corners)):
            continue
        z = _platform(acc, site, c, d, out, near, 4.2, 6.0, float(zr) - 0.05, max_drop)
        if z is None:
            continue
        g = c + out * (near + 2.3)
        _gazebo(acc, g, d, z)
        _table(acc, g + out * 0.3, -out, z)
        for k in (-0.45, 0.45):
            _chair(acc, g + out * 1.0 + d * k, -out, z)
        _marshal(acc, rng, g + out * 1.0 + d * 1.1, -out, z, "senza")
        _marshal(acc, rng, g - out * 0.6 - d * 0.9, -out - d * 0.3, z, "senza")
        clock = c + out * (near + 0.5) + d * 2.6
        _clock_stand(acc, clock, -d - out * 0.6, z)               # verso l'auto in partenza
        flagman = c + out * (near + 0.5) - d * 2.2
        _marshal(acc, rng, flagman, -out + d * 0.2, z, "rossa_tesa")
        st.partenza = True
        st.persone += 3
        return


def _parking(acc: Acc, site: _Site, drive, s: float, rng, st: Stats) -> None:
    """Piazzale con le auto già arrivate, a lato strada dopo il traguardo (o poco prima se non c'è posto)."""
    total = (len(drive.xy) - 1) * STEP
    for s0 in (s + 2.0, s - 10.0, s - 22.0, s - 35.0, s - 50.0):
        if s0 < 0:
            continue
        for side in (1.0, -1.0):
            c, zr, d, left, hw = _frame(drive, min(s0, total), False)
            out = left * side
            near, depth, length = hw + SHOULDER + 0.8, 7.0, 22.0
            P = [c + out * a + d * b for a in (near, near + depth) for b in (-length / 2, 0, length / 2)]
            if not site.free(np.array(P)):
                continue
            zp = _platform(acc, site, c, d, out, near, depth, length, float(zr) - 0.05)
            if zp is None:
                continue
            n = int(rng.integers(4, 6))
            paints = rng.permutation(len(CARS))[:n]
            for k in range(n):
                b = -length / 2 + 2.6 + k * (length - 5.2) / max(n - 1, 1)
                p = c + out * (near + depth / 2 + 0.3) + d * b
                _car(acc, p, out * 0.85 + d * 0.5, zp, CARS[paints[k]])     # in diagonale, muso verso fuori
            for k in range(2):
                q = c + out * (near + 0.6) + d * (-length / 2 + 4 + k * 9)
                _person(acc, rng, q, -out + d * 0.4, zp)
            st.auto += n
            st.persone += 2
            st.parco = True
            return


def build(layout: Layout, drive, net, ground, buildings_fp=None, point_to_point: bool = False,
          seed: int = 0) -> tuple[list[Part], Stats]:
    st = Stats()
    acc = Acc()
    rng = np.random.default_rng(seed + 9173)
    site = _Site(drive, net, ground, buildings_fp)
    closed = drive.closed and not point_to_point
    total = len(drive.xy) * STEP if closed else (len(drive.xy) - 1) * STEP
    a = layout.start_s + 120.0
    b = (layout.finish_s - 80.0) if layout.finish_s is not None else layout.start_s + total - 120.0
    s = a + rng.uniform(0, SPOT_EVERY[0])
    while s < b:
        for tries in range(6):                                   # se il posto non va, qualche metro più in là
            if _spot(acc, site, drive, s + tries * 15.0, closed, rng, st):
                break
        s += rng.uniform(*SPOT_EVERY)
    if point_to_point and layout.finish_s is not None:
        _start_area(acc, site, drive, layout.start_s, rng, st)
        if PARKING:
            _parking(acc, site, drive, layout.finish_s, rng, st)
    return acc.parts(set(), drive.xy.mean(axis=0)), st
