"""Copertura del suolo: ESA WorldCover 2021, 10 m, licenza CC BY 4.0.

In OSM l'uso del suolo in campagna è quasi assente (a Mussomeli solo il centro abitato), quindi per
colorare il terreno si usa WorldCover: campi, prati, alberi, macchia, costruito, roccia, acqua.
I file sono GeoTIFF ottimizzati per il cloud (COG) su AWS: si legge solo la finestra che serve.
"""
from __future__ import annotations

import logging
import math

import numpy as np

from ..cache import cache_path, key_hash

log = logging.getLogger(__name__)

URL = ("https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
       "ESA_WorldCover_10m_2021_v200_{tile}_Map.tif")
ATTRIBUTION = ("ESA WorldCover 10 m 2021 v200 (c) ESA WorldCover project 2021 / Contains modified "
               "Copernicus Sentinel data (2021) processed by ESA WorldCover consortium - licenza CC BY 4.0")

# classi WorldCover -> classe di terreno del programma
TREES, SHRUB, GRASS, CROP, BUILT, BARE, WATER = "alberi", "macchia", "prato", "campo", "costruito", "roccia", "acqua"
WC_CLASS = {10: TREES, 20: SHRUB, 30: GRASS, 40: CROP, 50: BUILT, 60: BARE, 70: BARE, 80: WATER,
            90: GRASS, 95: SHRUB, 100: GRASS}
CLASSES = (GRASS, CROP, TREES, SHRUB, BUILT, BARE, WATER)


def _tile_name(lat: float, lon: float) -> str:
    la = int(math.floor(lat / 3.0) * 3)
    lo = int(math.floor(lon / 3.0) * 3)
    return f"{'N' if la >= 0 else 'S'}{abs(la):02d}{'E' if lo >= 0 else 'W'}{abs(lo):03d}"


def load_window(bbox_ll) -> tuple[np.ndarray, tuple[float, float, float, float]] | None:
    """Raster delle classi WorldCover (uint8) sul riquadro lon/lat, con i limiti effettivi.
    Restituisce None se il servizio non risponde (il terreno resta tutto 'prato')."""
    import rasterio
    from rasterio.windows import Window, from_bounds

    lon0, lat0, lon1, lat1 = bbox_ll
    key = key_hash(f"{lon0:.5f},{lat0:.5f},{lon1:.5f},{lat1:.5f}")
    dest = cache_path("worldcover", f"{key}.npz")
    if dest.exists():
        d = np.load(dest)
        return d["a"], tuple(d["b"])
    res = 1 / 12000.0  # 10 m circa
    # griglia regolare unica (anche a cavallo di due tile)
    W = int(math.ceil((lon1 - lon0) / res))
    H = int(math.ceil((lat1 - lat0) / res))
    out = np.zeros((H, W), np.uint8)
    tiles = {_tile_name(la, lo) for la in (lat0, lat1) for lo in (lon0, lon1)}
    try:
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="3",
                          GDAL_HTTP_RETRY_DELAY="2"):
            for t in tiles:
                with rasterio.open(URL.format(tile=t)) as src:
                    win = from_bounds(lon0, lat0, lon1, lat1, src.transform)
                    win = Window(round(win.col_off), round(win.row_off), W, H)
                    a = src.read(1, window=win, boundless=True, fill_value=0)
                    out = np.where(out == 0, a, out)
    except Exception as e:  # noqa: BLE001 - dato facoltativo
        log.warning("WorldCover non disponibile: %s", e)
        return None
    b = (lon0, lat1 - H * res, lon0 + W * res, lat1)
    np.savez_compressed(dest, a=out, b=np.array(b))
    return out, b


def classify(lonlat: np.ndarray, raster: np.ndarray, bounds) -> np.ndarray:
    """Classe di terreno per ogni punto lon/lat (stringhe di CLASSES)."""
    lon0, lat0, lon1, lat1 = bounds
    H, W = raster.shape
    # toglie i pixel isolati (rumore della classificazione automatica)
    r = _mode3(raster)
    col = np.clip(((lonlat[:, 0] - lon0) / (lon1 - lon0) * W).astype(int), 0, W - 1)
    row = np.clip(((lat1 - lonlat[:, 1]) / (lat1 - lat0) * H).astype(int), 0, H - 1)
    v = r[row, col]
    lut = np.array([GRASS] * 256, dtype=object)
    for k, c in WC_CLASS.items():
        lut[k] = c
    return lut[v]


def vectorize(raster: np.ndarray, bounds, frame, domain, min_area: float = 800.0):
    """Zone di copertura come poligoni locali con confini morbidi e condivisi.

    1. filtro di moda (toglie i pixel isolati) e poligoni dei pixel;
    2. i confini diventano linee fra un incrocio e l'altro, semplificate e smussate (Chaikin) tenendo
       ferme le estremità: due zone vicine hanno esattamente lo stesso confine;
    3. le linee si ricompongono in facce, e ogni faccia prende la classe più frequente al suo interno.
    Restituisce (facce [(classe, Polygon)], linee [array (n, 2)]) in coordinate locali."""
    import shapely
    from rasterio import features
    from rasterio.transform import from_bounds as tr_from_bounds

    lon0, lat0, lon1, lat1 = bounds
    H, W = raster.shape
    r = _mode3(_mode3(_mode3(raster)))
    # le classi che il programma tratta allo stesso modo vengono unite prima di vettorializzare
    lut = np.zeros(256, np.uint8)
    for k, c in WC_CLASS.items():
        lut[k] = CLASSES.index(c) + 1
    lut[0] = CLASSES.index(GRASS) + 1
    r = lut[r]
    tr = tr_from_bounds(lon0, lat0, lon1, lat1, W, H)
    polys = []
    for geom, val in features.shapes(r, transform=tr):
        ring = np.asarray(geom["coordinates"][0])
        pl = shapely.Polygon(frame.lonlat_array_to_local(ring),
                             [frame.lonlat_array_to_local(np.asarray(h)) for h in geom["coordinates"][1:]])
        polys.append(pl.buffer(0))
    lines = shapely.union_all([p.boundary for p in polys] + [domain.boundary])
    lines = shapely.line_merge(lines)
    smooth = []
    for ln in shapely.get_parts(lines):
        c = np.asarray(shapely.simplify(ln, 4.0).coords)
        if len(c) >= 3:
            c = _chaikin(c, 3, closed=np.allclose(c[0], c[-1]))
        # vertici a non meno di ~1 m: niente triangoli sottilissimi nel terreno
        smooth.append(shapely.simplify(shapely.LineString(c), 0.4))
    noded = shapely.union_all(smooth + [domain.boundary])
    faces = [f for f in shapely.get_parts(shapely.polygonize(shapely.get_parts(noded)))
             if f.area > 1.0]
    # classe di ogni faccia: la più frequente fra i pixel che contiene (campionati su griglia di 5 m)
    out = []
    for f in faces:
        f = f.intersection(domain)
        if f.is_empty or f.area < 1.0:
            continue
        x0, y0, x1, y1 = f.bounds
        gx, gy = np.meshgrid(np.arange(x0 + 2.5, x1, 5.0), np.arange(y0 + 2.5, y1, 5.0))
        pts = np.column_stack([gx.ravel(), gy.ravel()])
        pts = pts[shapely.contains_xy(f, pts[:, 0], pts[:, 1])] if len(pts) else pts
        if not len(pts):
            pts = np.asarray(f.representative_point().coords)
        ll = frame.local_array_to_lonlat(pts)
        col = np.clip(((ll[:, 0] - lon0) / (lon1 - lon0) * W).astype(int), 0, W - 1)
        row = np.clip(((lat1 - ll[:, 1]) / (lat1 - lat0) * H).astype(int), 0, H - 1)
        v = np.bincount(r[row, col], minlength=len(CLASSES) + 1)
        out.append([CLASSES[int(np.argmax(v[1:]))], f])
    # zone troppo piccole o sottili (strisce larghe un pixel): prendono la classe della vicina con cui
    # hanno il confine più lungo
    def small(f):
        return f.area < min_area or 2 * f.area / max(f.length, 1e-9) < 4.0
    tree = shapely.STRtree([f for _, f in out])
    for i, (c, f) in enumerate(out):
        if not small(f):
            continue
        best, blen = None, 0.0
        for j in tree.query(f, predicate="touches"):
            if j == i or small(out[j][1]):
                continue
            L = f.boundary.intersection(out[j][1].boundary).length
            if L > blen:
                best, blen = out[j][0], L
        if best:
            out[i][0] = best
    # zone della stessa classe unite: restano solo i confini fra classi diverse
    merged = []
    for c in CLASSES:
        fs = [f for cc, f in out if cc == c]
        if fs:
            u = shapely.union_all(fs, grid_size=0.001)
            merged += [(c, p) for p in shapely.get_parts(u) if p.geom_type == "Polygon" and p.area > 1.0]
    inner = shapely.box(*domain.buffer(-0.01).bounds)
    bnd = shapely.union_all([p.boundary for _, p in merged], grid_size=0.001)
    bnd = shapely.line_merge(shapely.intersection(bnd, inner))
    seg = [np.asarray(g.coords) for g in shapely.get_parts(bnd) if g.geom_type == "LineString"]
    return merged, seg


def _chaikin(c: np.ndarray, it: int, closed: bool) -> np.ndarray:
    for _ in range(it):
        if closed:
            p = c[:-1]
            q = np.empty((2 * len(p), 2))
            q[0::2] = 0.75 * p + 0.25 * np.roll(p, -1, axis=0)
            q[1::2] = 0.25 * p + 0.75 * np.roll(p, -1, axis=0)
            c = np.vstack([q, q[:1]])
        else:
            a, b = c[:-1], c[1:]
            q = np.empty((2 * len(a), 2))
            q[0::2] = 0.75 * a + 0.25 * b
            q[1::2] = 0.25 * a + 0.75 * b
            c = np.vstack([c[:1], q, c[-1:]])
    return c


def _mode3(a: np.ndarray) -> np.ndarray:
    """Filtro di moda 3x3: ogni pixel prende la classe più frequente fra i 9 vicini."""
    vals = np.unique(a)
    if len(vals) <= 1:
        return a
    pad = np.pad(a, 1, mode="edge")
    best = np.zeros(a.shape, np.int16)
    out = a.copy()
    for v in vals:
        m = (pad == v).astype(np.int16)
        cnt = sum(m[i:i + a.shape[0], j:j + a.shape[1]] for i in range(3) for j in range(3))
        better = cnt > best
        out[better] = v
        best = np.maximum(best, cnt)
    return out
