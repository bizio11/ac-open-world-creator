"""Dati OpenStreetMap (© OpenStreetMap contributors, licenza ODbL).

Fonte principale: estratto regionale Geofabrik (.osm.pbf), scaricato una volta e convertito in un
database SQLite locale con indice spaziale. Fonte di riserva: Overpass API (server pubblici spesso
sovraccarichi, quindi usati solo dove l'estratto non copre la zona).
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

import numpy as np
import shapely
from shapely.geometry import MultiPolygon, Polygon, box, shape
from shapely.ops import polygonize, unary_union

from ..cache import DownloadError, RateLimitedError, cache_path, download, key_hash, session

log = logging.getLogger(__name__)

ProgressFn = Callable[[float, str], None]

GEOFABRIK_INDEX_URL = "https://download.geofabrik.de/index-v1.json"
GEOFABRIK_PARENT = "italy"
PBF_MAX_AGE_S = 30 * 24 * 3600
STORE_VERSION = "4"   # 4: aree storiche (castelli) come "landmark"

# Overpass è solo la riserva (la fonte normale sono gli estratti Geofabrik in cache).
# Si passa al server successivo solo se il precedente è irraggiungibile o in errore, MAI quando
# risponde 429 «troppe richieste»: sarebbe un modo di aggirare il limite. In quel caso si aspetta
# quanto chiede il server e, se non basta, ci si ferma con un messaggio chiaro.
# Le risposte restano in cache 30 giorni: la stessa zona non viene richiesta due volte.
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]

AREA_KEYS = ("building", "building:part", "landuse", "natural", "leisure", "amenity", "waterway", "historic")
LINE_KEYS = ("railway", "waterway", "barrier", "natural")
FILTER_KEYS = ("highway",) + AREA_KEYS + ("railway", "barrier")

# Strade percorribili in auto (per l'aggancio del percorso)
DRIVABLE = {
    "motorway", "motorway_link", "trunk", "trunk_link", "primary", "primary_link",
    "secondary", "secondary_link", "tertiary", "tertiary_link", "unclassified",
    "residential", "living_street", "road",
}
DRIVABLE_EXTRA = {"service", "track"}


@dataclass
class Way:
    id: int
    tags: dict
    node_ids: np.ndarray      # int64 (n,)
    lonlat: np.ndarray        # float64 (n, 2)


@dataclass
class Area:
    id: int
    kind: str                 # "building" oppure "landcover"
    tags: dict
    geom: Polygon | MultiPolygon  # in lon/lat


@dataclass
class PointFeature:
    id: int
    kind: str
    tags: dict
    lon: float
    lat: float


@dataclass
class OsmData:
    bbox: tuple[float, float, float, float]  # lon_min, lat_min, lon_max, lat_max
    source: str
    highways: list[Way] = field(default_factory=list)
    lines: list[Way] = field(default_factory=list)
    areas: list[Area] = field(default_factory=list)
    points: list[PointFeature] = field(default_factory=list)

    @property
    def buildings(self) -> list[Area]:
        return [a for a in self.areas if a.kind == "building"]


# ---------------------------------------------------------------------------
# Regioni Geofabrik
# ---------------------------------------------------------------------------

@dataclass
class Region:
    id: str
    name: str
    pbf_url: str
    geom: Polygon | MultiPolygon

    @property
    def pbf_path(self) -> Path:
        return cache_path("osm", "geofabrik", f"{self.id}-latest.osm.pbf")

    @property
    def store_path(self) -> Path:
        return cache_path("osm", f"{self.id}.sqlite")


_regions: list[Region] | None = None
_regions_lock = threading.Lock()


def regions() -> list[Region]:
    global _regions
    with _regions_lock:
        if _regions is None:
            p = download(GEOFABRIK_INDEX_URL, cache_path("osm", "geofabrik_index.json"),
                         max_age_s=PBF_MAX_AGE_S)
            data = json.loads(p.read_text(encoding="utf-8"))
            out = []
            for f in data["features"]:
                pr = f["properties"]
                if pr.get("parent") == GEOFABRIK_PARENT and f.get("geometry"):
                    out.append(Region(pr["id"], pr.get("name", pr["id"]), pr["urls"]["pbf"],
                                      shape(f["geometry"])))
            _regions = out
        return _regions


def region_for_bbox(bbox: tuple[float, float, float, float]) -> Region | None:
    """Regione Geofabrik italiana che contiene tutto il riquadro (lon/lat), o None."""
    b = box(*bbox)
    for r in regions():
        if r.geom.contains(b):
            return r
    return None


def regions_for_bbox(bbox: tuple[float, float, float, float]) -> list[Region] | None:
    """Regioni Geofabrik italiane che insieme coprono tutto il riquadro (di solito una sola; due o più vicino
    ai confini, es. una pista fra Emilia e Toscana). None se il riquadro esce dall'Italia."""
    b = box(*bbox)
    regs = regions()
    for r in regs:
        if r.geom.contains(b):
            return [r]
    hit = [r for r in regs if r.geom.intersects(b)]
    if hit and unary_union([r.geom for r in hit]).buffer(1e-6).contains(b):
        return hit
    return None


def merge(parts: list[OsmData], bbox) -> OsmData:
    """Unisce i dati di più regioni: le vie che attraversano un confine sono in entrambi gli estratti
    (Geofabrik li ritaglia a vie complete) e si tengono una volta sola."""
    out = OsmData(bbox=bbox, source="+".join(sorted({p.source for p in parts})))
    for attr in ("highways", "lines", "areas", "points"):
        seen: set[int] = set()
        dst = getattr(out, attr)
        for p in parts:
            for f in getattr(p, attr):
                if f.id not in seen:
                    seen.add(f.id)
                    dst.append(f)
    return out


def region_ready(region: Region) -> bool:
    p = region.store_path
    if not p.exists():
        return False
    try:
        con = sqlite3.connect(p)
        row = con.execute("SELECT value FROM meta WHERE key='version'").fetchone()
        done = con.execute("SELECT value FROM meta WHERE key='complete'").fetchone()
        con.close()
        return bool(row and row[0] == STORE_VERSION and done and done[0] == "1")
    except sqlite3.Error:
        return False


_build_locks: dict[str, threading.Lock] = {}


def prepare_region(region: Region, progress: ProgressFn | None = None) -> None:
    """Scarica l'estratto della regione e costruisce il database locale (solo la prima volta)."""
    lock = _build_locks.setdefault(region.id, threading.Lock())
    with lock:
        if region_ready(region):
            return
        prog = progress or (lambda f, m: None)
        prog(0.0, f"Scarico l'estratto OSM '{region.name}' da Geofabrik")
        download(region.pbf_url, region.pbf_path, timeout=300, max_age_s=PBF_MAX_AGE_S,
                 progress=lambda f, m: prog(0.45 * f, f"Download OSM {region.name}: {m}"))
        build_store(region.pbf_path, region.store_path,
                    progress=lambda f, m: prog(0.45 + 0.55 * f, m))


# ---------------------------------------------------------------------------
# Costruzione del database SQLite dall'estratto .pbf
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE ways(id INTEGER PRIMARY KEY, kind TEXT, tags TEXT, nodes BLOB, coords BLOB);
CREATE VIRTUAL TABLE ways_rt USING rtree(id, minlon, maxlon, minlat, maxlat);
CREATE TABLE areas(id INTEGER PRIMARY KEY, kind TEXT, tags TEXT, wkb BLOB);
CREATE VIRTUAL TABLE areas_rt USING rtree(id, minlon, maxlon, minlat, maxlat);
CREATE TABLE points(id INTEGER PRIMARY KEY, kind TEXT, tags TEXT, lon REAL, lat REAL);
CREATE VIRTUAL TABLE points_rt USING rtree(id, minlon, maxlon, minlat, maxlat);
"""


def _area_kind(tags: dict) -> str | None:
    if "building" in tags or "building:part" in tags:
        if tags.get("building") == "no":
            return None
        return "building"
    if tags.get("historic") in ("castle", "fort", "citywalls", "tower"):
        return "landmark"   # castelli e fortificazioni (anche senza il tag building)
    if any(k in tags for k in ("landuse", "natural", "leisure", "amenity")):
        return "landcover"
    if tags.get("waterway") == "riverbank":
        return "landcover"
    return None


def _line_kind(tags: dict) -> str | None:
    if "highway" in tags:
        if tags.get("area") == "yes":
            return None
        return "highway"
    if "railway" in tags:
        return "railway"
    if "waterway" in tags and tags["waterway"] != "riverbank":
        return "waterway"
    if "barrier" in tags:
        return "barrier"
    if tags.get("natural") == "tree_row":
        return "tree_row"
    return None


def _num(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def build_store(pbf: Path, dest: Path, progress: ProgressFn | None = None) -> None:
    import osmium  # import locale: libreria pesante

    prog = progress or (lambda f, m: None)
    tmp = dest.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    con.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + _SCHEMA)

    size = pbf.stat().st_size
    t0 = time.time()
    ways_b, ways_rt, areas_pending, pts_b = [], [], [], []
    n_ways = n_areas = n_pts = 0
    wkbf = osmium.geom.WKBFactory()

    def flush_areas():
        nonlocal n_areas
        if not areas_pending:
            return
        geoms = shapely.from_wkb([a[3] for a in areas_pending])
        bounds = shapely.bounds(geoms)
        con.executemany("INSERT OR IGNORE INTO areas VALUES (?,?,?,?)", areas_pending)
        con.executemany("INSERT OR IGNORE INTO areas_rt VALUES (?,?,?,?,?)",
                        [(a[0], b[0], b[2], b[1], b[3]) for a, b in zip(areas_pending, bounds)])
        n_areas += len(areas_pending)
        areas_pending.clear()

    def flush_ways():
        con.executemany("INSERT OR IGNORE INTO ways VALUES (?,?,?,?,?)", ways_b)
        con.executemany("INSERT OR IGNORE INTO ways_rt VALUES (?,?,?,?,?)", ways_rt)
        ways_b.clear()
        ways_rt.clear()

    fp = (osmium.FileProcessor(str(pbf))
          .with_locations()
          .with_areas(osmium.filter.KeyFilter(*AREA_KEYS))
          .with_filter(osmium.filter.KeyFilter(*FILTER_KEYS)))
    last = 0.0
    count = 0
    for o in fp:
        count += 1
        if o.is_node():
            if o.tags.get("natural") == "tree":
                tags = dict(o.tags)
                loc = o.location
                pts_b.append((o.id, "tree", json.dumps(tags, ensure_ascii=False), loc.lon, loc.lat))
        elif o.is_way():
            tags = dict(o.tags)
            kind = _line_kind(tags)
            if kind is None:
                continue
            ids, coords = [], []
            for n in o.nodes:
                if n.location.valid():
                    ids.append(n.ref)
                    coords.append((n.lon, n.lat))
            if len(ids) < 2:
                continue
            c = np.asarray(coords, dtype=np.float64)
            ways_b.append((o.id, kind, json.dumps(tags, ensure_ascii=False),
                           np.asarray(ids, dtype=np.int64).tobytes(), c.tobytes()))
            ways_rt.append((o.id, c[:, 0].min(), c[:, 0].max(), c[:, 1].min(), c[:, 1].max()))
            n_ways += 1
            if len(ways_b) >= 20000:
                flush_ways()
        elif o.is_area():
            tags = dict(o.tags)
            kind = _area_kind(tags)
            if kind is None:
                continue
            try:
                wkb = bytes.fromhex(wkbf.create_multipolygon(o))
            except Exception:  # noqa: BLE001 - poligoni OSM rotti: si saltano
                continue
            areas_pending.append((o.id, kind, json.dumps(tags, ensure_ascii=False), wkb))
            if len(areas_pending) >= 20000:
                flush_areas()
        if count % 5000 == 0 and time.time() - last > 1.0:
            last = time.time()
            # stima grossolana dell'avanzamento: i nodi vengono prima, poi vie e aree
            frac = min(0.95, (n_ways + n_areas) / max(1.0, size / 60.0))
            prog(frac, f"Preparo il database OSM: {_num(n_ways)} linee, {_num(n_areas)} aree")
    flush_ways()
    flush_areas()
    if pts_b:
        con.executemany("INSERT OR IGNORE INTO points VALUES (?,?,?,?,?)", pts_b)
        con.executemany("INSERT OR IGNORE INTO points_rt VALUES (?,?,?,?,?)",
                        [(p[0], p[3], p[3], p[4], p[4]) for p in pts_b])
        n_pts = len(pts_b)
    con.executemany("INSERT INTO meta VALUES (?,?)", [
        ("version", STORE_VERSION), ("source", pbf.name),
        ("pbf_mtime", str(pbf.stat().st_mtime)), ("ways", str(n_ways)),
        ("areas", str(n_areas)), ("points", str(n_pts)),
        ("seconds", f"{time.time() - t0:.0f}"), ("complete", "1"),
    ])
    con.commit()
    con.close()
    dest.unlink(missing_ok=True)
    tmp.replace(dest)
    prog(1.0, f"Database OSM pronto ({n_ways} linee, {n_areas} aree, {n_pts} alberi)")


# ---------------------------------------------------------------------------
# Lettura per riquadro
# ---------------------------------------------------------------------------

def _query_store(path: Path, bbox, kinds: set[str]) -> OsmData:
    lon0, lat0, lon1, lat1 = bbox
    con = sqlite3.connect(path)
    data = OsmData(bbox=bbox, source="geofabrik")
    q_rt = "SELECT id FROM {t} WHERE maxlon>=? AND minlon<=? AND maxlat>=? AND minlat<=?"
    args = (lon0, lon1, lat0, lat1)
    if kinds & {"highways", "lines"}:
        rows = con.execute(
            f"SELECT w.id, w.kind, w.tags, w.nodes, w.coords FROM ways w "
            f"JOIN ({q_rt.format(t='ways_rt')}) r ON r.id = w.id", args)
        for wid, kind, tags, nodes, coords in rows:
            w = Way(wid, json.loads(tags), np.frombuffer(nodes, dtype=np.int64),
                    np.frombuffer(coords, dtype=np.float64).reshape(-1, 2))
            w.tags["_kind"] = kind
            if kind == "highway":
                if "highways" in kinds:
                    data.highways.append(w)
            elif "lines" in kinds:
                data.lines.append(w)
    if "areas" in kinds:
        rows = con.execute(
            f"SELECT a.id, a.kind, a.tags, a.wkb FROM areas a "
            f"JOIN ({q_rt.format(t='areas_rt')}) r ON r.id = a.id", args).fetchall()
        if rows:
            geoms = shapely.from_wkb([r[3] for r in rows])
            for (aid, kind, tags, _), g in zip(rows, geoms):
                data.areas.append(Area(aid, kind, json.loads(tags), g))
    if "points" in kinds:
        rows = con.execute(
            f"SELECT p.id, p.kind, p.tags, p.lon, p.lat FROM points p "
            f"JOIN ({q_rt.format(t='points_rt')}) r ON r.id = p.id", args)
        for pid, kind, tags, lon, lat in rows:
            data.points.append(PointFeature(pid, kind, json.loads(tags), lon, lat))
    con.close()
    return data


def _overpass_query(bbox, kinds: set[str]) -> str:
    lon0, lat0, lon1, lat1 = bbox
    b = f"({lat0:.6f},{lon0:.6f},{lat1:.6f},{lon1:.6f})"
    parts = []
    if "highways" in kinds:
        parts.append(f'way["highway"]{b};')
    if "lines" in kinds:
        parts += [f'way["railway"]{b};', f'way["waterway"]{b};', f'way["barrier"]{b};',
                  f'way["natural"="tree_row"]{b};']
    if "areas" in kinds:
        for k in AREA_KEYS:
            parts.append(f'way["{k}"]{b};')
            parts.append(f'relation["{k}"]["type"="multipolygon"]{b};')
    if "points" in kinds:
        parts.append(f'node["natural"="tree"]{b};')
    return f"[out:json][timeout:180];({''.join(parts)});out body geom;"


def _overpass_fetch(bbox, kinds: set[str], progress: ProgressFn | None) -> dict:
    q = _overpass_query(bbox, kinds)
    dest = cache_path("osm", "overpass", key_hash(q) + ".json")
    last: Exception | None = None
    for ep in OVERPASS_ENDPOINTS:
        try:
            if progress:
                progress(0.1, f"Interrogo Overpass ({ep.split('/')[2]})")
            download(ep, dest, method="POST", data={"data": q}, retries=2, timeout=200,
                     max_age_s=PBF_MAX_AGE_S,
                     expect=lambda p: p.read_bytes()[:1] == b"{")
            return json.loads(dest.read_text(encoding="utf-8"))
        except RateLimitedError as e:
            dest.unlink(missing_ok=True)
            raise DownloadError(
                f"Overpass chiede di rallentare ({e}). Riprova fra qualche minuto: "
                "il programma non cambia server per aggirare il limite.") from e
        except (DownloadError, json.JSONDecodeError) as e:
            last = e
            dest.unlink(missing_ok=True)
    raise DownloadError(f"Nessun server Overpass disponibile: {last}")


def _overpass_to_data(js: dict, bbox, kinds: set[str]) -> OsmData:
    data = OsmData(bbox=bbox, source="overpass")
    for el in js.get("elements", []):
        tags = el.get("tags", {})
        t = el["type"]
        if t == "node":
            if tags.get("natural") == "tree":
                data.points.append(PointFeature(el["id"], "tree", tags, el["lon"], el["lat"]))
        elif t == "way":
            geom = el.get("geometry") or []
            if len(geom) < 2:
                continue
            ll = np.array([[g["lon"], g["lat"]] for g in geom], dtype=np.float64)
            ids = np.array(el.get("nodes", []), dtype=np.int64)
            closed = len(ids) > 3 and ids[0] == ids[-1]
            akind = _area_kind(tags) if closed else None
            if akind and "areas" in kinds:
                poly = Polygon(ll)
                if not poly.is_valid:
                    poly = poly.buffer(0)
                if not poly.is_empty:
                    data.areas.append(Area(el["id"] * 2, akind, tags, poly))
                continue
            lk = _line_kind(tags)
            if lk is None:
                continue
            w = Way(el["id"], dict(tags, _kind=lk), ids, ll)
            if lk == "highway" and "highways" in kinds:
                data.highways.append(w)
            elif lk != "highway" and "lines" in kinds:
                data.lines.append(w)
        elif t == "relation" and "areas" in kinds:
            akind = _area_kind(tags)
            if not akind:
                continue
            outers, inners = [], []
            for m in el.get("members", []):
                g = m.get("geometry")
                if m.get("type") != "way" or not g:
                    continue
                line = [(p["lon"], p["lat"]) for p in g if p]
                (inners if m.get("role") == "inner" else outers).append(line)
            from shapely.geometry import LineString
            outer = unary_union(list(polygonize([LineString(l) for l in outers if len(l) > 1])))
            inner = unary_union(list(polygonize([LineString(l) for l in inners if len(l) > 1])))
            g = outer.difference(inner) if not inner.is_empty else outer
            if not g.is_empty:
                data.areas.append(Area(el["id"] * 2 + 1, akind, tags, g))
    return data


def load_bbox(bbox: tuple[float, float, float, float],
              kinds: Iterable[str] = ("highways", "lines", "areas", "points"),
              progress: ProgressFn | None = None, allow_download: bool = True) -> OsmData:
    """Dati OSM nel riquadro (lon_min, lat_min, lon_max, lat_max)."""
    kinds = set(kinds)
    regs = None
    try:
        regs = regions_for_bbox(bbox)
    except DownloadError as e:
        log.warning("Indice Geofabrik non disponibile: %s", e)
    if regs:
        for region in regs:
            if not region_ready(region):
                if not allow_download:
                    raise RegionNotReady(region)
                prepare_region(region, progress)
        parts = [_query_store(r.store_path, bbox, kinds) for r in regs]
        return parts[0] if len(parts) == 1 else merge(parts, bbox)
    try:
        js = _overpass_fetch(bbox, kinds, progress)
        return _overpass_to_data(js, bbox, kinds)
    except DownloadError:
        # zona a cavallo del confine di Stato e Overpass irraggiungibile: si usa la parte italiana
        try:
            near = [r for r in regions() if r.geom.intersects(box(*bbox))]
        except DownloadError:
            near = []
        if not near:
            raise
        log.warning("Overpass non raggiungibile: uso solo i dati OSM italiani (%s) per %s",
                    ", ".join(r.id for r in near), bbox)
        for region in near:
            if not region_ready(region):
                if not allow_download:
                    raise RegionNotReady(region)
                prepare_region(region, progress)
        parts = [_query_store(r.store_path, bbox, kinds) for r in near]
        return parts[0] if len(parts) == 1 else merge(parts, bbox)


class RegionNotReady(RuntimeError):
    def __init__(self, region: Region):
        super().__init__(f"Dati OSM della regione '{region.name}' non ancora preparati")
        self.region = region


def is_drivable(tags: dict, include_extra: bool = False) -> bool:
    hw = tags.get("highway")
    if hw in DRIVABLE:
        pass
    elif include_extra and hw in DRIVABLE_EXTRA:
        pass
    else:
        return False
    if tags.get("area") == "yes":
        return False
    if tags.get("access") in ("no", "private") or tags.get("motor_vehicle") in ("no", "private"):
        return include_extra
    return True
