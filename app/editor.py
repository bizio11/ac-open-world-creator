"""Dati per l'editor del tracciato: scena 3D semplificata e profilo altimetrico di una pista già creata.

La scena è un unico blocco binario (float32/uint32) letto dalla pagina con three.js:
- terreno entro 250 m dal tracciato (strada, banchine, campi, boschi… con colori per classe);
- case (muri e tetto piano dalle sagome usate nella pista);
- strutture: ponti, sottopassi, barriere, guardrail.
Coordinate per three.js: x = est, y = quota, z = -nord (metri, origine del sistema locale della pista).
"""
from __future__ import annotations

import json

import struct
from pathlib import Path

import numpy as np
import shapely
from scipy.spatial import cKDTree

from geo.proiezione import LocalFrame
from mesh.terreno import ROAD, SHOULDER, TERRAIN
from pipeline import firma
from pipeline.config import OUTPUT_DIR

COVER_RGB = {"prato": (0.62, 0.57, 0.38), "campo": (0.70, 0.62, 0.42), "alberi": (0.28, 0.38, 0.20),
             "macchia": (0.42, 0.44, 0.27), "costruito": (0.55, 0.52, 0.47), "roccia": (0.60, 0.57, 0.52),
             "acqua": (0.30, 0.44, 0.58), "": (0.58, 0.55, 0.40)}
PART_RGB = {"cemento": (0.66, 0.65, 0.62), "barriera_rossa": (0.80, 0.12, 0.10), "barriera_bianca": (0.92, 0.92, 0.90),
            "guardrail": (0.75, 0.77, 0.79), "asfalto": (0.22, 0.22, 0.23)}
NEAR_M = 250.0


def _work(slug: str) -> Path:
    w = (OUTPUT_DIR / slug).resolve()
    if OUTPUT_DIR.resolve() not in w.parents or not (w / "_debug.pkl").exists():
        raise FileNotFoundError(slug)
    return w


def list_tracks() -> list[dict]:
    out = []
    for w in sorted(OUTPUT_DIR.glob("*/_debug.pkl"), key=lambda p: -p.stat().st_mtime):
        d = w.parent
        req = _request(d)
        if req is None or req.get("modalita") != "percorso":
            continue
        out.append({"slug": d.name, "nome": req.get("nome", d.name), "data": int(w.stat().st_mtime)})
    return out


def _request(work: Path) -> dict | None:
    for f in (work / "progetto.json", work / "pista" / work.name / "generato_da_ac_track_generator.json"):
        if f.exists():
            return json.loads(f.read_text(encoding="utf-8")).get("richiesta")
    return None


def _frame(work: Path, dbg: dict) -> LocalFrame:
    f = dbg.get("frame")
    if f is None:
        pj = work / "progetto.json"
        f = json.loads(pj.read_text(encoding="utf-8"))["sistema_locale"]
    return LocalFrame(f["lon0"], f["lat0"], f["epsg"])


def _ac(p: np.ndarray) -> np.ndarray:
    return np.column_stack([p[:, 0], p[:, 2], -p[:, 1]]).astype("f4")


def _extrude(footprints) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    import triangle as tr
    P, C, T = [], [], []
    n0 = 0
    for poly, zt, zb in footprints:
        for p in shapely.get_parts(poly):
            ring = np.asarray(p.exterior.coords)[:-1]
            if len(ring) < 3:
                continue
            m = len(ring)
            # muri
            for i in range(m):
                a, b = ring[i], ring[(i + 1) % m]
                P += [(*a, zb), (*b, zb), (*b, zt), (*a, zt)]
                C += [(0.80, 0.74, 0.62)] * 4
                T += [(n0, n0 + 1, n0 + 2), (n0, n0 + 2, n0 + 3)]
                n0 += 4
            # tetto
            try:
                seg = np.column_stack([np.arange(m), (np.arange(m) + 1) % m])
                t = tr.triangulate({"vertices": ring, "segments": seg}, "p")
                v, tt = t["vertices"], t["triangles"]
            except Exception:  # noqa: BLE001
                continue
            P += [(*q, zt) for q in v]
            C += [(0.62, 0.42, 0.32)] * len(v)
            T += [tuple(x + n0) for x in tt]
            n0 += len(v)
    return np.array(P, float).reshape(-1, 3), np.array(C, "f4").reshape(-1, 3), np.array(T, "u4").reshape(-1, 3)


def build(slug: str) -> tuple[dict, bytes]:
    """(metadati JSON, scena binaria) dell'editor per la pista `slug`."""
    work = _work(slug)
    dbg = firma.load(work / "_debug.pkl")
    net, g, drive = dbg["net"], dbg["ground"], dbg["drive"]
    frame = _frame(work, dbg)
    req = _request(work) or {}
    # ---- terreno vicino al tracciato
    tree = cKDTree(drive.xy)
    cen = g.xy[g.tris].mean(axis=1)
    near = tree.query(cen)[0] <= NEAR_M
    tris = g.tris[near]
    used, inv = np.unique(tris, return_inverse=True)
    tris = inv.reshape(-1, 3).astype("u4")
    cls = g.cls[near]
    cover = g.cover[near] if getattr(g, "cover", None) is not None else np.full(len(cls), "", object)
    tri_rgb = np.array([COVER_RGB.get(str(c), COVER_RGB[""]) for c in cover], "f4")
    tri_rgb[cls == ROAD] = (0.24, 0.24, 0.25)
    tri_rgb[cls == SHOULDER] = (0.46, 0.43, 0.38)
    vcol = np.zeros((len(used), 3), "f4")
    cnt = np.zeros(len(used), "f4")
    for k in range(3):
        np.add.at(vcol, tris[:, k], tri_rgb)
        np.add.at(cnt, tris[:, k], 1)
    vcol /= np.maximum(cnt, 1)[:, None]
    terr_p = _ac(np.column_stack([g.xy[used], g.z[used]]))
    # strada disegnata a parte (colori netti, senza sfumature col terreno)
    road_sel = (cls == ROAD) | (cls == SHOULDER)
    rt = tris[road_sel]
    r_used, r_inv = np.unique(rt, return_inverse=True)
    road_p = terr_p[r_used] + np.array([0, 0.03, 0], "f4")
    road_t = r_inv.reshape(-1, 3).astype("u4")
    rc = tri_rgb[road_sel]
    road_c = np.zeros((len(r_used), 3), "f4")
    rn = np.zeros(len(r_used), "f4")
    for k in range(3):                       # media dei colori dei triangoli che toccano il vertice
        np.add.at(road_c, road_t[:, k], rc)
        np.add.at(rn, road_t[:, k], 1)
    road_c = (road_c / np.maximum(rn, 1)[:, None]).astype("f4")
    # ---- case
    bp, bc, bt = _extrude(dbg.get("edifici") or [])
    # ---- strutture
    sp, sc, st, n0 = [], [], [], 0
    rows = dbg.get("barriere")
    for mat, pos, tr_ in dbg.get("editor", []):
        if rows is not None and mat.startswith("barriera"):
            continue                       # le barriere le disegna la pagina, una fila alla volta (modificabili)
        sp.append(pos)
        sc.append(np.tile(PART_RGB.get(mat, (0.6, 0.6, 0.6)), (len(pos), 1)))
        st.append(tr_ + n0)
        n0 += len(pos)
    layers = [("terreno", terr_p, vcol, tris), ("strada", road_p, road_c, road_t),
              ("edifici", _ac(bp) if len(bp) else np.zeros((0, 3), "f4"), bc, bt),
              ("strutture", _ac(np.vstack(sp)) if sp else np.zeros((0, 3), "f4"),
               np.vstack(sc).astype("f4") if sc else np.zeros((0, 3), "f4"),
               np.vstack(st).astype("u4") if st else np.zeros((0, 3), "u4"))]
    blob = bytearray()
    meta_layers = []
    for name, p, c, t in layers:
        entry = {"nome": name, "vertici": int(len(p)), "triangoli": int(len(t))}
        for key, arr in (("pos", np.asarray(p, "f4")), ("col", np.asarray(c, "f4")), ("idx", np.asarray(t, "u4"))):
            entry[key] = len(blob)
            blob += arr.tobytes()
            while len(blob) % 4:
                blob += b"\0"
        meta_layers.append(entry)
    # ---- profilo lungo il percorso
    s = np.arange(len(drive.xy)) * 2.0
    z_road = drive.z
    z_dem = _dem_profile(work, frame, drive.xy)
    spans = []
    for k, a, e in getattr(g, "bridges", None) or []:
        ln = net.lines[k]
        i0, i1 = int(tree.query(ln.xy[a])[1]), int(tree.query(ln.xy[e])[1])
        spans.append([float(min(s[i0], s[i1])), float(max(s[i0], s[i1]))])
    side = []
    opened = req.get("laterali_aperte") or []
    for ln in net.lines:
        if ln.name != "laterale":
            continue
        lon, lat = frame.to_lonlat(ln.xy[0, 0], ln.xy[0, 1])
        op = any(abs(q[0] - float(lat)) < 7e-5 and abs(q[1] - float(lon)) < 9e-5 for q in opened)
        z0 = float(net.height(ln.xy[:1])[0])
        side.append({"lat": float(lat), "lon": float(lon), "x": float(ln.xy[0, 0]), "y": float(z0),
                     "z": float(-ln.xy[0, 1]), "aperta": bool(op)})
    meta = {"slug": slug, "nome": req.get("nome", slug), "richiesta": req, "strati": meta_layers,
            "profilo": {"s": s[::2].round(1).tolist(), "strada": np.round(z_road[::2], 2).tolist(),
                        "terreno": (np.round(z_dem[::2], 2).tolist() if z_dem is not None else None),
                        "ponti": spans},
            "percorso": [[float(x), float(z), float(-y)] for (x, y), z in zip(drive.xy[::2], drive.z[::2])],
            "laterali": side,
            "barriere": [{"a": [r["a"][0], r["a"][1]], "b": [r["b"][0], r["b"][1]], "za": r["za"], "zb": r["zb"],
                          "auto": r["auto"], "tolta": r["tolta"]} for r in rows or []],
            "barriere_modificabili": rows is not None}
    return meta, bytes(blob)


def barrier_edits(slug: str, tolte_xy, aggiunte_xy) -> tuple[list, list]:
    """Modifiche alle barriere fatte nella pagina (coordinate locali della pista) in lat/lon per la richiesta."""
    work = _work(slug)
    fr = _frame(work, {})
    tolte = []
    for q in tolte_xy or []:
        lon, lat = fr.to_lonlat(float(q[0]), float(q[1]))
        tolte.append([float(lat), float(lon)])
    aggiunte = []
    for q in aggiunte_xy or []:
        if len(q) != 4:
            continue
        lon_a, lat_a = fr.to_lonlat(float(q[0]), float(q[1]))
        lon_b, lat_b = fr.to_lonlat(float(q[2]), float(q[3]))
        aggiunte.append([float(lat_a), float(lon_a), float(lat_b), float(lon_b)])
    return tolte, aggiunte


def _dem_profile(work: Path, frame: LocalFrame, xy: np.ndarray):
    f = work / "altimetria.tif"
    if not f.exists():
        return None
    import rasterio
    with rasterio.open(f) as ds:
        vals = np.array([v[0] for v in ds.sample(zip(xy[:, 0] + frame.e0, xy[:, 1] + frame.n0))], float)
    return vals


def pack(meta: dict, blob: bytes) -> bytes:
    """Un'unica risposta: 4 byte di lunghezza del JSON, JSON, scena binaria."""
    j = json.dumps(meta, ensure_ascii=False).encode("utf-8")
    pad = (4 - (4 + len(j)) % 4) % 4
    return struct.pack("<I", len(j) + pad) + j + b" " * pad + blob
