"""Controlli sulla geometria e sul kn5 generato (si possono fare senza il gioco)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from matplotlib.tri import LinearTriInterpolator, Triangulation

from export import kn5
from mesh.strada import RoadNetwork
from mesh.terreno import ROAD, SHOULDER, TERRAIN, Ground, vertex_normals


def _areas(xy, tris):
    a, b, c = xy[tris[:, 0]], xy[tris[:, 1]], xy[tris[:, 2]]
    return 0.5 * ((b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0]))


def check_ground(g: Ground, net: RoadNetwork) -> dict:
    out: dict = {"problemi": [], "avvisi": []}
    ar = _areas(g.xy, g.tris)
    x0, y0, x1, y1 = g.bounds
    dom = (x1 - x0) * (y1 - y0)
    out["area_dominio_m2"] = round(dom)
    out["area_triangoli_m2"] = round(float(ar.sum()))
    if (ar <= 0).any():
        out["problemi"].append(f"{int((ar <= 0).sum())} triangoli capovolti o degeneri")
    if abs(ar.sum() - dom) > dom * 1e-6 + 1:
        out["problemi"].append("La triangolazione non copre esattamente la zona: possibili buchi o sovrapposizioni")
    road_area = float(ar[g.cls == ROAD].sum())
    poly = net.polygon
    bz = getattr(g, "bridge_zone", None)
    if bz is not None:
        poly = poly.difference(bz)          # sopra i ponti la strada è l'impalcato (mesh/ponti.py)
        out["ponti"] = len(getattr(g, "bridges", None) or [])
    out["area_strada_m2"] = round(road_area)
    out["area_poligono_strada_m2"] = round(poly.area)
    if abs(road_area - poly.area) > max(1.0, poly.area * 0.002):
        out["problemi"].append("La superficie stradale ha buchi o parti in più rispetto al disegno della strada")
    n = vertex_normals(g.xy, g.z, g.tris)
    road_v = np.unique(g.tris[g.cls == ROAD])
    if len(road_v) and n[road_v, 2].min() < 0.8:
        j = road_v[int(np.argmin(n[road_v, 2]))]
        out["avvisi"].append(f"Strada molto inclinata in qualche punto (normale minima {n[road_v, 2].min():.2f} "
                             f"in x={g.xy[j, 0]:.0f}, y={g.xy[j, 1]:.0f})")
    # pendenze del terreno (triangoli quasi verticali = scarpate innaturali)
    p = np.column_stack([g.xy, g.z])
    a, b, c = p[g.tris[:, 0]], p[g.tris[:, 1]], p[g.tris[:, 2]]
    fn = np.cross(b - a, c - a)
    fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-12)
    steep = (fn[:, 2] < 0.5) & (g.cls == TERRAIN)
    out["triangoli_terreno_oltre_60_gradi"] = int(steep.sum())
    if (fn[:, 2] <= 0).any():
        out["problemi"].append(f"{int((fn[:, 2] <= 0).sum())} triangoli rivolti verso il basso")
    # vertici duplicati
    key = np.round(g.xy * 1000).astype(np.int64)
    dup = len(key) - len(np.unique(key, axis=0))
    if dup:
        out["problemi"].append(f"{dup} vertici duplicati")
    out.update(_profile_check(g, net))
    pos = out["gradino_posizione"] or {}
    where = f"x={pos.get('x')}, y={pos.get('y')}" if pos else ""
    if out["gradino_max_cm"] > 10.0:
        out["problemi"].append(f"Gradino sulla strada: {out['gradino_max_cm']:.1f} cm ({where})")
    elif out["gradino_max_cm"] > 3.0:
        out["avvisi"].append(f"Irregolarità sulla strada di {out['gradino_max_cm']:.1f} cm ({where}), di solito "
                             "in un incrocio fra strade molto ripide: da migliorare nella tappa 5")
    elif out["gradino_max_cm"] > 1.5:
        out["avvisi"].append(f"Piccola irregolarità sulla strada: {out['gradino_max_cm']:.1f} cm")
    for p in getattr(net, "overpasses", []):
        out["avvisi"].append(f"Sovrappasso/sottopasso in x={p[0]:.0f}, y={p[1]:.0f}: in questa versione le due "
                             "strade si sovrappongono alla stessa quota del terreno")
    out["ok"] = not out["problemi"]
    return out


def _profile_check(g: Ground, net: RoadNetwork) -> dict:
    """Percorre ogni asse ogni 0,5 m leggendo la quota dalla mesh vera (interpolazione sui triangoli)."""
    sel = g.cls != TERRAIN
    used = np.unique(g.tris[sel])
    remap = -np.ones(len(g.xy), dtype=np.int64)
    remap[used] = np.arange(len(used))
    T = Triangulation(g.xy[used, 0], g.xy[used, 1], remap[g.tris[sel]])
    interp = LinearTriInterpolator(T, g.z[used])
    max_step = 0.0
    max_grade = 0.0
    off_road = 0
    where = None
    for k, ln in enumerate(net.lines):
        if ln.name == "laterale":
            continue          # strade laterali: chiuse dalle barriere, non si guidano
        xy = np.vstack([ln.xy, ln.xy[:1]]) if ln.closed else ln.xy
        seg = np.hypot(*np.diff(xy, axis=0).T)
        s = np.r_[0, np.cumsum(seg)]
        si = np.arange(0, s[-1], 0.5)
        q = np.column_stack([np.interp(si, s, xy[:, 0]), np.interp(si, s, xy[:, 1])])
        zq = interp(q[:, 0], q[:, 1])
        mask = np.ma.getmaskarray(zq)
        off_road += int(mask.sum())
        z = np.asarray(zq.filled(np.nan))
        if len(z) < 5:
            continue
        # gradino = scarto della quota dalla retta per i due punti vicini (seconda differenza)
        d2 = np.abs(z[2:] - 2 * z[1:-1] + z[:-2])
        if np.isfinite(d2).any():
            i = int(np.nanargmax(d2))
            if d2[i] > max_step:
                max_step = float(d2[i])
                where = {"tratto": k, "metri_dall_inizio": round(float(si[i + 1])),
                         "x": round(float(q[i + 1, 0]), 1), "y": round(float(q[i + 1, 1]), 1)}
        gr = np.abs(np.diff(z)) / 0.5
        gr = gr[~np.isnan(gr)]
        # pendenza su 10 m
        if len(z) > 21:
            g10 = np.abs(z[20:] - z[:-20]) / 10.0
            g10 = g10[~np.isnan(g10)]
            if g10.size:
                max_grade = max(max_grade, float(g10.max()))
    return {"gradino_max_cm": round(max_step * 100, 2), "gradino_posizione": where,
            "pendenza_max_pct_10m": round(max_grade * 100, 1), "punti_asse_fuori_strada": off_road}


REQUIRED_LOOP = ["AC_START_0", "AC_PIT_0", "AC_HOTLAP_START_0", "AC_TIME_0_L", "AC_TIME_0_R"]
REQUIRED_AB = ["AC_START_0", "AC_PIT_0", "AC_HOTLAP_START_0", "AC_AB_START_L", "AC_AB_START_R",
               "AC_AB_FINISH_L", "AC_AB_FINISH_R"]


def check_buildings(footprints, net: RoadNetwork) -> dict:
    """Nessun edificio deve occupare la carreggiata; i muri devono avere un'altezza sensata."""
    import shapely
    out: dict = {"problemi": [], "avvisi": [], "edifici": len(footprints)}
    road = net.polygon
    shapely.prepare(road)
    on_road = [p for p, _, _ in footprints if road.intersection(p).area > 0.05]
    if on_road:
        c = on_road[0].centroid
        out["problemi"].append(f"{len(on_road)} edifici sulla carreggiata (es. x={c.x:.0f}, y={c.y:.0f})")
    h = np.array([zt - zb for _, zt, zb in footprints]) if footprints else np.zeros(0)
    if h.size and (h.min() < 2.5 or h.max() > 120):
        out["avvisi"].append(f"altezze dei muri fuori dal normale: da {h.min():.1f} a {h.max():.1f} m")
    out["altezza_muri_m"] = [round(float(h.min()), 1), round(float(np.median(h)), 1),
                             round(float(h.max()), 1)] if h.size else []
    out["ok"] = not out["problemi"]
    return out


def _dds_has_alpha(data: bytes) -> bool:
    """True se il DDS ha un vero canale alfa (32 bit con alfa, DXT3/DXT5); False per DXT1 e RGB senza alfa."""
    if len(data) < 128 or data[:4] != b"DDS ":
        return False
    flags = int.from_bytes(data[80:84], "little")
    fourcc = data[84:88]
    if flags & 0x4:                                        # compresso
        return fourcc in (b"DXT3", b"DXT5", b"BC2 ", b"BC3 ")
    return bool(flags & 0x1)                               # DDPF_ALPHAPIXELS


def check_kn5(path: Path, point_to_point: bool) -> dict:
    out: dict = {"problemi": [], "avvisi": []}
    k = kn5.read(path, load_textures=True)
    nodes = k.nodes()
    meshes = [n for n in nodes if n.kind == 2]
    out["mesh"] = len(meshes)
    out["vertici"] = int(sum(len(m.vertices) for m in meshes))
    out["triangoli"] = int(sum(len(m.indices) // 3 for m in meshes))
    out["texture"] = len(k.textures)
    out["materiali"] = len(k.materials)
    out["dimensione_mb"] = round(path.stat().st_size / 1e6, 1)
    for m in meshes:
        if len(m.vertices) > kn5.MAX_VERTICES:
            out["problemi"].append(f"{m.name}: troppi vertici ({len(m.vertices)})")
        if len(m.indices) % 3:
            out["problemi"].append(f"{m.name}: numero di indici non multiplo di 3")
        if len(m.indices) and int(m.indices.max()) >= len(m.vertices):
            out["problemi"].append(f"{m.name}: indice fuori intervallo")
        if not np.isfinite(m.vertices["pos"]).all() or not np.isfinite(m.vertices["normal"]).all():
            out["problemi"].append(f"{m.name}: valori non validi (NaN)")
        if m.material >= len(k.materials):
            out["problemi"].append(f"{m.name}: materiale inesistente")
        p = m.vertices["pos"].astype(np.float64)
        t = m.indices.reshape(-1, 3).astype(np.int64)
        cr = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
        if m.name.startswith(("1ROAD", "1SHOULDER", "1GRASS", "sfondo_terreno", "sfondo_orto")):
            down = int((cr[:, 1] <= 0).sum())
            if down:
                out["problemi"].append(f"{m.name}: {down} triangoli rivolti verso il basso (invisibili)")
        elif not m.name.startswith(("ringhiera", "albero", "commissario")):   # a doppia faccia apposta
            # edifici e muri (normali per faccia): faccia visibile e normale devono concordare,
            # altrimenti il muro si vede dall'interno o è illuminato al contrario
            vn = m.vertices["normal"].astype(np.float64)[t].sum(axis=1)
            wrong = int(((cr * vn).sum(axis=1) < 0).sum())
            if wrong:
                out["problemi"].append(f"{m.name}: {wrong} triangoli con la faccia girata al contrario")
    # trasparenza: un materiale a soglia (sagome, cartelli, foglie) con una texture senza alfa (DXT1) in
    # gioco mostra un riquadro nero pieno attorno alla sagoma
    texdata = {t.name: t.data for t in k.textures}
    for mat in k.materials:
        tex = mat.maps.get("txDiffuse")
        if mat.alpha_tested and tex in texdata and not _dds_has_alpha(texdata[tex]):
            out["problemi"].append(f"materiale {mat.name}: trasparente ma la texture {tex} non ha il canale alfa "
                                   "(in gioco comparirebbe un riquadro nero)")
    for mat in k.materials:
        for tex in mat.maps.values():
            if tex not in {t.name for t in k.textures}:
                out["problemi"].append(f"materiale {mat.name}: texture {tex} mancante")
    # luce dei materiali: oltre questi valori in pieno sole le superfici diventano bianche senza dettaglio
    bright = [m.name for m in k.materials if m.name not in BRIGHT_OK and (
        float(m.props.get("ksDiffuse", 0)) > MAX_DIFFUSE or float(m.props.get("ksAmbient", 0)) > MAX_AMBIENT
        or float(m.props.get("ksSpecular", 0)) > MAX_SPECULAR)]
    if bright:
        out["avvisi"].append(f"materiali troppo luminosi al sole: {', '.join(bright[:8])}"
                             + (f" e altri {len(bright) - 8}" if len(bright) > 8 else ""))
    names = {n.name for n in nodes}
    req = REQUIRED_AB if point_to_point else REQUIRED_LOOP
    missing = [r for r in req if r not in names]
    if missing:
        out["problemi"].append("Oggetti mancanti: " + ", ".join(missing))
    out["oggetti_ac"] = sorted(n for n in names if n.startswith("AC_"))
    out["ok"] = not out["problemi"]
    return out


MAX_DIFFUSE = 0.45
MAX_AMBIENT = 0.55
MAX_SPECULAR = 0.40
BRIGHT_OK = {"cronometro"}        # tabellone luminoso: chiaro apposta
# materiali che stanno sull'asfalto apposta (strisce, linee, portale di partenza e arrivo)
ON_ROAD_OK = ("segnaletica", "linea_partenza", "scacchi", "striscione", "portale", "asfalto", "invisibile")
WALL_MIN_LEN = 5.0


def _track_core(net: RoadNetwork):
    """Carreggiata del tracciato (senza le laterali), ristretta di 20 cm per non segnalare i bordi."""
    from mesh.strada import track_carriageway
    return track_carriageway(net, -0.2)


def check_objects(groups: dict, net: RoadNetwork) -> dict:
    """Controlli validi per ogni pista generata:
    - nessun oggetto (cartelli, pali, lampioni, guardrail, transenne, persone, gomme...) appoggiato sulla
      carreggiata del tracciato: si guardano i vertici fino a 80 cm sopra l'asfalto (bracci dei lampioni e
      portali, più in alto, possono sporgere sulla strada);
    - nessun muro o muretto isolato più corto di WALL_MIN_LEN (sembrano pilastri)."""
    import shapely
    out: dict = {"problemi": [], "avvisi": [], "oggetti_su_strada": 0, "muri_corti": 0}
    core = _track_core(net)
    bad: dict[str, int] = {}
    where = None
    for gname, parts in groups.items():
        for p in parts:
            if p.material.startswith(ON_ROAD_OK) or p.material.startswith("albero") or core is None:
                continue
            xy = p.pos[:, :2]
            inside = shapely.contains_xy(core, xy[:, 0], xy[:, 1])
            if not inside.any():
                continue
            zr = net.height(xy[inside])
            low = p.pos[inside, 2] < zr + 0.8
            n = int(low.sum())
            if n:
                bad[p.material] = bad.get(p.material, 0) + n
                if where is None:
                    where = xy[inside][low][0]
    if bad:
        out["oggetti_su_strada"] = sum(bad.values())
        out["problemi"].append("oggetti sulla carreggiata: " + ", ".join(f"{k} ({v} vertici)" for k, v in bad.items())
                               + f" (es. x={where[0]:.0f}, y={where[1]:.0f})")
    short = 0
    for parts in groups.values():
        for p in parts:
            if p.material == "muretto":
                ext = np.ptp(p.pos[:, :2], axis=0)
                if float(np.hypot(*ext)) < WALL_MIN_LEN - 0.5:
                    short += 1
    if short:
        out["muri_corti"] = short
        out["avvisi"].append(f"{short} muretti isolati più corti di {WALL_MIN_LEN:.0f} m")
    out["ok"] = not out["problemi"]
    return out


ROAD_CLEAR_MIN = 0.03     # m: sotto questo scarto è la stessa superficie (bordi, arrotondamenti)
ROAD_CLEAR_MAX = 3.5      # m: più in alto passa un'auto (sottopassi, bracci dei lampioni)


def _surface_at(k, pts: np.ndarray, want) -> list[list[tuple[float, str]]]:
    """Per ogni punto (x, y locali) le quote delle mesh del kn5 scelte da `want(nodo, materiale)`."""
    import shapely
    tree = shapely.STRtree(shapely.points(pts))
    out: list[list[tuple[float, str]]] = [[] for _ in range(len(pts))]
    for nd in k.nodes():
        if nd.kind != 2 or nd.indices is None or not len(nd.indices):
            continue
        m = k.materials[nd.material].name if nd.material < len(k.materials) else ""
        if not want(nd.name, m):
            continue
        v = nd.vertices["pos"].astype(np.float64)
        xy, z = np.column_stack([v[:, 0], -v[:, 2]]), v[:, 1]           # AC (X, Y, Z) -> locale (est, nord)
        T = nd.indices.reshape(-1, 3).astype(np.int64)
        a, b, c = xy[T[:, 0]], xy[T[:, 1]], xy[T[:, 2]]
        lo, hi = np.minimum(np.minimum(a, b), c), np.maximum(np.maximum(a, b), c)
        ti, pi = tree.query(shapely.box(lo[:, 0], lo[:, 1], hi[:, 0], hi[:, 1]))
        if not len(ti):
            continue
        A, B, C, p = a[ti], b[ti], c[ti], pts[pi]
        den = (B[:, 1] - C[:, 1]) * (A[:, 0] - C[:, 0]) + (C[:, 0] - B[:, 0]) * (A[:, 1] - C[:, 1])
        ok = np.abs(den) > 1e-12
        den = np.where(ok, den, 1.0)
        l1 = ((B[:, 1] - C[:, 1]) * (p[:, 0] - C[:, 0]) + (C[:, 0] - B[:, 0]) * (p[:, 1] - C[:, 1])) / den
        l2 = ((C[:, 1] - A[:, 1]) * (p[:, 0] - C[:, 0]) + (A[:, 0] - C[:, 0]) * (p[:, 1] - C[:, 1])) / den
        l3 = 1 - l1 - l2
        inside = ok & (l1 >= -1e-6) & (l2 >= -1e-6) & (l3 >= -1e-6)
        zt = l1 * z[T[ti, 0]] + l2 * z[T[ti, 1]] + l3 * z[T[ti, 2]]
        for j in np.flatnonzero(inside):
            out[int(pi[j])].append((float(zt[j]), nd.name))
    return out


def check_road_clear(path: Path, net: RoadNetwork, across: int = 7) -> dict:
    """Valido per ogni pista: sulla carreggiata del tracciato non deve spuntare niente di solido (terreno,
    muri, cordoli: le mesh con la fisica, nome che comincia con «1») fra ROAD_CLEAR_MIN e ROAD_CLEAR_MAX sopra
    l'asfalto. Si legge il kn5 finale, quindi vale anche per ponti, sottopassi e correzioni dell'editor.
    Un punto senza asfalto sotto è anch'esso un problema (buco nella strada)."""
    out: dict = {"problemi": [], "avvisi": [], "punti": 0, "ostacoli": 0, "senza_asfalto": 0}
    k = kn5.read(path)
    pts = []
    for ln in net.lines:
        if ln.name == "laterale" or len(ln.xy) < 2:
            continue
        t = np.gradient(ln.xy, axis=0)
        t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
        nrm = np.column_stack([-t[:, 1], t[:, 0]])
        for f in np.linspace(-0.45, 0.45, across):
            pts.append(ln.xy + nrm * (ln.width * f)[:, None])
    if not pts:
        out["ok"] = True
        return out
    P = np.vstack(pts)
    out["punti"] = len(P)
    S = _surface_at(k, P, lambda name, mat: name.startswith("1"))
    bad, holes = [], []
    for i, s in enumerate(S):
        road = [z for z, n in s if n.startswith("1ROAD")]
        if not road:
            holes.append(i)
            continue
        zr = max(road)
        hi = [(z - zr, n) for z, n in s if not n.startswith("1ROAD") and ROAD_CLEAR_MIN < z - zr < ROAD_CLEAR_MAX]
        if hi:
            bad.append((i, max(hi)))
    if bad:
        out["ostacoli"] = len(bad)
        i, (dz, name) = max(bad, key=lambda b: b[1][0])
        kinds = sorted({n.rstrip("0123456789_") for _, (_, n) in bad})
        out["problemi"].append(f"superfici solide sopra l'asfalto in {len(bad)} punti ({', '.join(kinds)}), fino a "
                               f"{dz:.2f} m (es. x={P[i, 0]:.0f}, y={P[i, 1]:.0f}): l'auto ci sbatte contro")
    if holes:
        out["senza_asfalto"] = len(holes)
        i = holes[0]
        out["problemi"].append(f"{len(holes)} punti della carreggiata senza asfalto sotto (es. x={P[i, 0]:.0f}, "
                               f"y={P[i, 1]:.0f})")
    out["ok"] = not out["problemi"]
    return out
