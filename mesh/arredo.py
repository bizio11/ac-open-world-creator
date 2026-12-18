"""Arredo stradale: segnaletica orizzontale, guardrail e paletti segnavia (delineatori).

- Strisce (strade larghe almeno 5,5 m): linee di margine continue a 25 cm dal bordo e linea di mezzeria
  tratteggiata (4,5 m pieno / 7,5 m vuoto), continua nelle curve strette (raggio < 120 m). Sono strisce
  sottili 2 cm sopra l'asfalto, solo visive (la fisica resta quella della strada).
- Guardrail: dove la scarpata a lato strada scende di più di 1,5 m entro 5 m (rilevati, ponti) e
  all'esterno delle curve strette sopra un dislivello. Lame zincate su paletti ogni 2 m, nella banchina;
  le lame sono solide (1WALL).
- Paletti segnavia bianchi con fascia nera e catarifrangente, ogni 50 m in rettilineo e 25 m in curva,
  fuori dai centri abitati e dove non c'è il guardrail.
- Nessun guardrail (né paletto) dentro la carreggiata o la banchina di un'altra strada: prima il guardrail
  di una laterale poteva finire sul tracciato principale.
- Imbocco delle strade laterali: una fila di barriere in plastica bianche e rosse (solide) appena fuori
  dalla banchina del tracciato, così la direzione scelta resta quella.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import shapely
from scipy.ndimage import binary_closing, binary_opening

from .edifici import Acc, Part
from .strada import SHOULDER, STEP, RoadNetwork, track_carriageway

LINE_W = 0.12
LIFT = 0.02


@dataclass
class ArredoStats:
    strisce_m: float = 0.0
    guardrail_m: float = 0.0
    paletti: int = 0
    barriere: int = 0
    lampioni: int = 0
    lampioni_xy: list = field(default_factory=list)
    tratti_guardrail: list = field(default_factory=list)
    # file di barriere per l'editor: {"a": (x, y), "b": (x, y), "za", "zb", "auto": bool, "tolta": bool}
    righe_barriere: list = field(default_factory=list)


def _radius(xy: np.ndarray, closed: bool, h: int = 5) -> np.ndarray:
    """Raggio di curvatura (m) da tre punti a distanza h campioni."""
    n = len(xy)
    idx = np.arange(n)
    a = xy[np.clip(idx - h, 0, n - 1)] if not closed else xy[(idx - h) % n]
    c = xy[np.clip(idx + h, 0, n - 1)] if not closed else xy[(idx + h) % n]
    b = xy
    ab = np.hypot(*(b - a).T)
    bc = np.hypot(*(c - b).T)
    ca = np.hypot(*(a - c).T)
    cr = np.abs((b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0])
    return ab * bc * ca / np.maximum(2 * cr, 1e-9)


def _curv_sign(xy, closed, h=5):
    n = len(xy)
    idx = np.arange(n)
    a = xy[np.clip(idx - h, 0, n - 1)] if not closed else xy[(idx - h) % n]
    c = xy[np.clip(idx + h, 0, n - 1)] if not closed else xy[(idx + h) % n]
    return np.sign((xy - a)[:, 0] * (c - a)[:, 1] - (xy - a)[:, 1] * (c - a)[:, 0])  # >0: curva a sinistra


def _strip(acc: Acc, mat, net: RoadNetwork, xy, nrm, off, width, mask):
    """Striscia sottile parallela all'asse (offset laterale `off`), solo dove mask è vero."""
    n = len(xy)
    off = np.broadcast_to(np.asarray(off, float), (n,))[:, None]
    L = xy + nrm * (off - width / 2)
    R = xy + nrm * (off + width / 2)
    zL = net.height(L) + LIFT
    zR = net.height(R) + LIFT
    # pezzi che si ripiegano su se stessi (striscia interna di una curva più stretta del suo scostamento
    # dall'asse, es. tornanti delle strade laterali): visti dall'alto girano al contrario, si saltano
    e1 = L[1:] - L[:-1]
    e2 = R[1:] - L[:-1]
    e3 = R[:-1] - L[:-1]
    ok1 = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]          # triangolo L[i], L[i+1], R[i+1]
    ok2 = e2[:, 0] * e3[:, 1] - e2[:, 1] * e3[:, 0]          # triangolo L[i], R[i+1], R[i]
    folded = (ok1 <= 1e-6) | (ok2 <= 1e-6)
    for i in range(n - 1):
        if not (mask[i] and mask[i + 1]) or folded[i]:
            continue
        # L è il bordo più a destra (offset minore): avanti su L, poi a sinistra su R = antiorario
        acc.quad(mat, (*L[i], zL[i]), (*L[i + 1], zL[i + 1]), (*R[i + 1], zR[i + 1]), (*R[i], zR[i]),
                 [(0, i * STEP / 4), (0, (i + 1) * STEP / 4), (1, (i + 1) * STEP / 4), (1, i * STEP / 4)],
                 n=np.array([0, 0, 1.0]))


def build(net: RoadNetwork, ground, built_areas=None, buildings_fp=None,
          open_mouths: np.ndarray | None = None, removed_barriers: np.ndarray | None = None,
          added_barriers=None) -> tuple[list[Part], ArredoStats]:
    """Modifiche dell'editor (coordinate locali): `open_mouths` imbocchi aperti; `removed_barriers` centri
    delle file di barriere automatiche da togliere; `added_barriers` file aggiunte [(xa, ya, xb, yb)]."""
    st = ArredoStats()
    # zone vietate agli oggetti: carreggiata del tracciato (+30 cm) e strade in genere (+35 cm per i pali)
    track_keep = track_carriageway(net, 0.3)
    road_keep = shapely.buffer(net.polygon, 0.35) if net.polygon is not None else None
    if road_keep is not None:
        shapely.prepare(road_keep)
    acc_vis = Acc()
    acc_gr = Acc()
    jz = getattr(net, "junction_zone", np.zeros(len(net.xy), bool))
    near_bld = None
    if buildings_fp:
        near_bld = shapely.union_all([p.buffer(12) for p, _, _ in buildings_fp])
        shapely.prepare(near_bld)
    # carreggiata + banchina di ogni strada: lì non entra l'arredo delle altre strade
    own = [shapely.LineString(ln.xy if not ln.closed else np.vstack([ln.xy, ln.xy[:1]]))
           .buffer(float(ln.width.max()) / 2 + SHOULDER + 0.3) for ln in net.lines]
    own_tree = shapely.STRtree(own)

    def outside_others(k, pts):
        """True per i punti che non stanno sulla carreggiata/banchina di un'altra strada."""
        ok = np.ones(len(pts), bool)
        if len(net.lines) < 2 or not len(pts):
            return ok
        ip, il = own_tree.query(shapely.points(pts), predicate="within")
        ok[ip[il != k]] = False
        return ok

    main_ids = [i for i, ln in enumerate(net.lines) if ln.name != "laterale"]
    main_tree = shapely.STRtree([own[i] for i in main_ids]) if main_ids else None

    def outside_main(k, pts):
        """True per i punti fuori dalla carreggiata/banchina del tracciato scelto (non delle laterali)."""
        ok = np.ones(len(pts), bool)
        if main_tree is None or not len(pts):
            return ok
        ip, il = main_tree.query(shapely.points(pts), predicate="within")
        ok[ip[np.array([main_ids[i] for i in il], dtype=int) != k]] = False
        return ok

    acc_bar = Acc()
    for k, ln in enumerate(net.lines):
        o, n = net.offsets[k], len(ln.xy)
        if n < 4:
            continue
        xy = ln.xy
        t = net.tangent[o:o + n]
        nrm = np.column_stack([-t[:, 1], t[:, 0]])     # sinistra
        w = net.width[o:o + n]
        free = ~jz[o:o + n]
        # niente arredo nei primi/ultimi metri delle strade che finiscono in un incrocio
        R = _radius(xy, ln.closed)
        s = np.arange(n) * STEP
        # ---------------- strisce
        if np.median(w) >= 5.5:
            for side in (-1, 1):
                _strip(acc_vis, "segnaletica", net, xy, nrm, side * (w / 2 - 0.25), LINE_W, free)
            dash = ((s % 12.0) < 4.5) | (R < 120)
            _strip(acc_vis, "segnaletica", net, xy, nrm, np.zeros(n), LINE_W, free & dash)
            st.strisce_m += float(free.sum() * STEP * 2 + (free & dash).sum() * STEP)
        # ---------------- guardrail
        sign = _curv_sign(xy, ln.closed)
        for side in (-1, 1):
            off = w / 2 + SHOULDER - 0.35
            p_edge = xy + nrm * (side * (w / 2))[:, None]
            p_out = xy + nrm * (side * (w / 2 + SHOULDER + 4.0))[:, None]
            z_edge = net.height(p_edge)
            z_out = ground.height_at(p_out)
            drop = z_edge - z_out
            outer = (sign * side) < 0           # lato esterno della curva
            need = (drop > 1.5) | (ln.bridge) | ((R < 60) & outer & (drop > 0.8))
            need &= free
            need = binary_closing(need, np.ones(7, bool))      # unisce tratti vicini (12 m)
            need = binary_opening(need, np.ones(8, bool))      # toglie tratti corti (< 16 m)
            if need.any():
                need = np.convolve(need.astype(int), np.ones(7, int), "same") > 0   # 6 m in più ai capi
                need &= free
            if not need.any():
                # paletti segnavia su questo lato
                _delineators(acc_vis, net, xy, nrm, w, side, R, s, free, near_bld, st,
                             lambda q, k=k: outside_others(k, q))
                continue
            pts = xy + nrm * (side * off)[:, None]
            need &= outside_others(k, pts)
            zg = net.height(pts)
            runs = np.flatnonzero(np.diff(np.r_[0, need.astype(int), 0]))
            for a, b in zip(runs[::2], runs[1::2]):
                if b - a < 2:
                    continue
                _guardrail(acc_vis, acc_gr, pts[a:b], zg[a:b], nrm[a:b] * side, st)
                st.guardrail_m += (b - a) * STEP
                st.tratti_guardrail.append((int(k), float(s[a]), float(s[b - 1]), side))
            # paletti dove non c'è guardrail
            _delineators(acc_vis, net, xy, nrm, w, side, R, s, free & ~need, near_bld, st,
                         lambda q, k=k: outside_others(k, q))
        # ---------------- barriere all'imbocco delle strade laterali
        opened = open_mouths is not None and len(open_mouths) and \
            np.hypot(*(np.asarray(open_mouths) - ln.xy[0]).T).min() < 8.0
        if ln.name == "laterale" and not opened:
            for a, b in _side_barrier_rows(k, xy, w, outside_main):
                mid = (a + b) / 2
                gone = removed_barriers is not None and len(removed_barriers) and                     float(np.hypot(*(np.asarray(removed_barriers) - mid).T).min()) < REMOVE_TOL
                za, zb = (float(v) for v in net.height(np.array([a, b])))
                st.righe_barriere.append({"a": tuple(map(float, a)), "b": tuple(map(float, b)), "za": za, "zb": zb,
                                          "auto": True, "tolta": bool(gone)})
                if not gone:
                    _barrier_row(acc_bar, a, b, lambda q: net.height(q), st, avoid=track_keep)
        # ---------------- lampioni nei paesi (un lato solo, alternato fra una strada e l'altra)
        if near_bld is not None:
            _lamps(acc_vis, net, ground, xy, nrm, w, 1 if k % 2 == 0 else -1, s, free, near_bld, st, road_keep)
    # file di barriere aggiunte dall'utente: appoggiate sul terreno (o sulla strada) dove le ha messe
    for q in added_barriers or ():
        a, b = np.array(q[:2], float), np.array(q[2:4], float)
        if np.hypot(*(b - a)) < 0.5:
            continue
        za, zb = (float(v) for v in ground.height_at(np.array([a, b])))
        st.righe_barriere.append({"a": tuple(map(float, a)), "b": tuple(map(float, b)), "za": za, "zb": zb,
                                  "auto": False, "tolta": False})
        _barrier_row(acc_bar, a, b, lambda p: ground.height_at(p), st)
    parts = acc_vis.parts(set(), net.xy.mean(axis=0)) + acc_gr.parts({"guardrail"}, net.xy.mean(axis=0)) + \
        acc_bar.parts({"barriera_rossa", "barriera_bianca"}, net.xy.mean(axis=0))
    return parts, st


def _guardrail(acc_vis: Acc, acc_gr: Acc, pts, zg, out, st):
    """Lama a doppia onda alta 0,75 m su paletti ogni 2 m (un paletto per campione)."""
    h0, h1 = 0.42, 0.75
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(pts, axis=0).T))]
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        za, zb = zg[i], zg[i + 1]
        u0, u1 = s[i] / 4.0, s[i + 1] / 4.0
        uv = [(u0, 1), (u1, 1), (u1, 0), (u0, 0)]
        # le due facce della lama (stesso piano, orientamenti opposti; normali calcolate dalla geometria)
        acc_gr.quad("guardrail", (*a, za + h0), (*b, zb + h0), (*b, zb + h1), (*a, za + h1), uv)
        acc_gr.quad("guardrail", (*b, zb + h0), (*a, za + h0), (*a, za + h1), (*b, zb + h1),
                    [uv[1], uv[0], uv[3], uv[2]])
    for i in range(len(pts)):
        c = pts[i] + out[i] * 0.10
        _post(acc_vis, "paletto_guardrail", c, out[i], zg[i] - 0.4, zg[i] + h1 - 0.02, 0.06, 0.10)


def _post(acc: Acc, mat, c, out, z0, z1, hw, hd, uv_v=(1.0, 0.0)):
    """Parallelepipedo verticale (sezione 2hw x hd) orientato con `out`."""
    d = np.array([out[1], -out[0]])
    p = [c - d * hw, c + d * hw, c + d * hw + out * hd, c - d * hw + out * hd]
    v0, v1 = uv_v
    for k in range(4):
        a, b = p[k], p[(k + 1) % 4]
        acc.quad(mat, (*a, z0), (*b, z0), (*b, z1), (*a, z1), [(0, v0), (1, v0), (1, v1), (0, v1)])
    acc.quad(mat, (*p[0], z1), (*p[1], z1), (*p[2], z1), (*p[3], z1), [(0, 0)] * 4, n=np.array([0, 0, 1.0]))


def _delineators(acc, net, xy, nrm, w, side, R, s, mask, near_bld, st, outside=None):
    """Paletti segnavia: ogni 50 m in rettilineo, 25 m in curva (raggio < 250 m), fuori dai paesi."""
    last = -1e9
    for i in range(len(xy)):
        if not mask[i]:
            continue
        step = 25.0 if R[i] < 250 else 50.0
        if s[i] - last < step:
            continue
        c = xy[i] + nrm[i] * side * (w[i] / 2 + SHOULDER - 0.25)
        if near_bld is not None and near_bld.contains(shapely.Point(c)):
            continue
        if outside is not None and not outside(c[None])[0]:
            continue
        last = s[i]
        z = float(net.height(c[None])[0])
        out = nrm[i] * side
        # la faccia con il catarifrangente guarda verso chi arriva: il paletto è ruotato lungo la strada
        _post(acc, "delineatore", c, out, z - 0.4, z + 1.05, 0.05, 0.10, uv_v=(1.0, 0.0))
        st.paletti += 1


LAMP_STEP = 30.0      # m fra un lampione e l'altro nei paesi
LAMP_H = 7.0          # altezza del palo
LAMP_ARM = 1.6        # sbraccio verso la strada


def _lamps(acc, net, ground, xy, nrm, w, side, s, mask, near_bld, st, road_keep=None):
    """Lampioni stradali: palo grigio alto 7 m con braccio e armatura sopra la carreggiata, ogni 30 m,
    solo dove ci sono case (centri abitati). Solo visivi, come i paletti."""
    last = -1e9
    for i in range(len(xy)):
        if not mask[i] or s[i] - last < LAMP_STEP:
            continue
        c = xy[i] + nrm[i] * side * (w[i] / 2 + SHOULDER + 0.35)
        if not near_bld.contains(shapely.Point(c)):
            continue
        # nelle curve (e vicino ad altre strade) il punto può cadere sull'asfalto: si allontana un poco
        out_dir = nrm[i] * side
        for _ in range(5):
            if road_keep is None or not road_keep.contains(shapely.Point(c)):
                break
            c = c + out_dir * 0.4
        else:
            continue
        last = s[i]
        lamp(acc, net, ground, c, nrm[i] * side)
        st.lampioni += 1
        st.lampioni_xy.append(tuple(c))


def lamp(acc, net, ground, c, out) -> None:
    """Un lampione in c, con il braccio verso la strada (out = verso l'esterno della strada)."""
    zr = float(net.height(c[None])[0])
    zg = float(ground.height_at(c[None])[0])
    z0 = min(zr, zg) - 0.3
    _post(acc, "lampione", c, out, z0, zr + LAMP_H, 0.07, 0.14)
    # braccio verso la strada e armatura
    a = c - out * LAMP_ARM
    t = np.array([out[1], -out[0]])
    za = zr + LAMP_H - 0.25
    q = [c + t * 0.05, a + t * 0.05, a - t * 0.05, c - t * 0.05]
    for e0, e1 in ((0, 1), (2, 3)):                   # fianchi del braccio (visibili dai due lati)
        acc.quad("lampione", (*q[e0], za), (*q[e1], za), (*q[e1], za + 0.1), (*q[e0], za + 0.1),
                 [(0, 0), (1, 0), (1, 1), (0, 1)], double=True)
    acc.quad("lampione", (*q[0], za + 0.1), (*q[1], za + 0.1), (*q[2], za + 0.1), (*q[3], za + 0.1),
             [(0, 0)] * 4, double=True)
    head = a - out * 0.25
    _post(acc, "armatura", head, -out, za - 0.15, za + 0.12, 0.22, 0.5)


BARRIER_LEN = 1.2     # lunghezza di un elemento di barriera (m)
BARRIER_H = 0.8
BARRIER_D = 0.5


REMOVE_TOL = 4.0     # m: una fila automatica è "quella tolta" se il suo centro è così vicino al punto salvato


def _side_barrier_rows(k, xy, w, outside_others) -> list[tuple[np.ndarray, np.ndarray]]:
    """Estremi (sinistra, destra) della fila di barriere di traverso alla laterale, appena fuori dalla banchina
    della strada principale (all'estremità della laterale che tocca un'altra strada)."""
    rows = []
    n = len(xy)
    for end, step in ((0, 1), (n - 1, -1)):
        if outside_others(k, xy[end][None])[0]:
            continue                                  # questa estremità non tocca un'altra strada
        seq = np.arange(end, end + step * n, step)
        free = outside_others(k, xy[seq])
        if not free.any():
            continue
        i = int(seq[int(np.argmax(free))])          # primo campione fuori dall'altra strada
        j = int(np.clip(i + step, 0, n - 1))
        d = (xy[j] - xy[i]) * step
        d = d / max(float(np.hypot(*d)), 1e-9)
        c = xy[i] + d * 1.0                          # un metro più in là
        left = np.array([-d[1], d[0]])
        half = float(w[i]) / 2 + SHOULDER
        rows.append((c - left * half, c + left * half))
    return rows


def _barrier_row(acc, a, b, zfun, st, avoid=None):
    """Fila di elementi di barriera bianchi e rossi da `a` a `b`; `zfun(punti)` dà la quota d'appoggio.
    `avoid`: zona vietata (carreggiata del tracciato con margine): gli elementi che la toccano si saltano."""
    from .traguardo import _box
    a, b = np.asarray(a, float), np.asarray(b, float)
    length = float(np.hypot(*(b - a)))
    u = (b - a) / max(length, 1e-9)
    d = np.array([u[1], -u[0]])                      # profondità dell'elemento (perpendicolare alla fila)
    nb = max(2, int(np.ceil(length / BARRIER_LEN)))
    centers = a + u * ((np.arange(nb) + 0.5) * length / nb)[:, None]
    zs = np.asarray(zfun(centers), float)
    for j, (q, z) in enumerate(zip(centers, zs)):
        if not np.isfinite(z):
            continue
        mat = "barriera_rossa" if j % 2 == 0 else "barriera_bianca"
        hl = length / nb / 2 * 0.96
        if avoid is not None:
            corners = np.array([q + u * sx * hl + d * sy * BARRIER_D / 2 for sx in (-1, 1) for sy in (-1, 1)])
            if shapely.contains_xy(avoid, corners[:, 0], corners[:, 1]).any():
                continue
        # elemento: base larga, sommità più stretta (sagoma tipo New Jersey in plastica)
        _box(acc, mat, q, d, BARRIER_D / 2, hl, z - 0.05, z + BARRIER_H * 0.35)
        _box(acc, mat, q, d, BARRIER_D / 4, hl, z + BARRIER_H * 0.35, z + BARRIER_H)
        st.barriere += 1
