"""Sagome degli edifici: OpenStreetMap, con i buchi riempiti da Overture Maps.

- OSM è la fonte principale (sagome disegnate a mano, tag `building`, `building:levels`, `height`).
- Overture (dataset `buildings`, licenza ODbL) aggiunge gli edifici che in OSM mancano: si prendono
  solo quelli che NON vengono da OSM e NON vengono da Google (regola del progetto: nessun dato Google),
  e che non si sovrappongono a un edificio OSM.
- Overture si legge direttamente dai file GeoParquet pubblici su AWS (solo le parti nel riquadro);
  il risultato resta in cache.
"""
from __future__ import annotations

import json
import logging

import re
import time
from dataclasses import dataclass

import numpy as np
import shapely
from shapely.geometry import Polygon

from .. import firma
from ..cache import ProgressFn, cache_path, key_hash, session

log = logging.getLogger(__name__)

OVERTURE_BUCKET = "overturemaps-us-west-2"
OVERTURE_LIST = f"https://{OVERTURE_BUCKET}.s3.us-west-2.amazonaws.com/?list-type=2&prefix=release/&delimiter=/"
OVERTURE_ATTRIBUTION = ("Overture Maps Foundation, edifici (ODbL): (c) OpenStreetMap contributors, "
                        "Microsoft ML Buildings")


@dataclass
class Building:
    id: str
    geom: Polygon               # coordinate lon/lat
    source: str                 # "osm" | "overture"
    kind: str = "yes"           # valore del tag building
    height: float | None = None
    levels: float | None = None


def _num(v) -> float | None:
    if v is None:
        return None
    m = re.match(r"\s*([0-9]+(?:[.,][0-9]+)?)", str(v))
    return float(m.group(1).replace(",", ".")) if m else None


def from_osm(areas) -> list[Building]:
    out = []
    for a in areas:
        if a.kind != "building":
            continue
        t = a.tags
        if "building:part" in t and "building" not in t:
            continue  # le parti servono solo per i tetti complessi (livello Massimo)
        for k, part in enumerate(shapely.get_parts(a.geom)):
            if part.geom_type != "Polygon" or part.is_empty:
                continue
            out.append(Building(f"osm{a.id}_{k}", part, "osm", t.get("building", "yes"),
                                _num(t.get("height")), _num(t.get("building:levels"))))
    return out


# ---------------------------------------------------------------------------
# Overture
# ---------------------------------------------------------------------------

def latest_release() -> str | None:
    dest = cache_path("overture", "release.json")
    if dest.exists() and time.time() - dest.stat().st_mtime < 7 * 86400:
        return json.loads(dest.read_text())["release"]
    try:
        r = session().get(OVERTURE_LIST, timeout=30)
        r.raise_for_status()
        rel = sorted(re.findall(r"<Prefix>release/([^<]+)/</Prefix>", r.text))
    except Exception as e:  # noqa: BLE001
        log.warning("Overture: elenco delle versioni non disponibile: %s", e)
        return None
    if not rel:
        return None
    dest.write_text(json.dumps({"release": rel[-1]}))
    return rel[-1]


OVERTURE_MAX_S = 300   # Overture è facoltativo: oltre 5 minuti si prosegue senza


def _with_time_limit(fn, seconds: float):
    """Esegue fn in un thread a parte e smette di aspettarlo dopo `seconds` (TimeoutError).
    Il thread è «daemon»: se la rete resta appesa non impedisce al programma di proseguire o chiudersi."""
    import threading
    box: dict = {}

    def run():
        try:
            box["ok"] = fn()
        except BaseException as e:  # noqa: BLE001
            box["err"] = e

    t = threading.Thread(target=run, daemon=True, name="overture")
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise TimeoutError
    if "err" in box:
        raise box["err"]
    return box["ok"]


def from_overture(bbox_ll, progress: ProgressFn | None = None) -> list[Building] | None:
    """Edifici Overture nel riquadro lon/lat che non vengono da OSM né da Google.
    None se Overture non è raggiungibile."""
    prog = progress or (lambda f, m="": None)
    rel = latest_release()
    if rel is None:
        return None
    key = key_hash(f"{rel}:{bbox_ll[0]:.5f},{bbox_ll[1]:.5f},{bbox_ll[2]:.5f},{bbox_ll[3]:.5f}")
    dest = cache_path("overture", f"{key}.pkl")
    if dest.exists():
        try:
            return firma.load(dest)
        except firma.FirmaNonValida:
            dest.unlink(missing_ok=True)          # cache non firmata (versione vecchia): si riscarica
    try:
        import pyarrow.compute as pc
        import pyarrow.dataset as ds
        import pyarrow.fs as pafs
        prog(0.05, f"Overture: lettura dei file (al massimo {OVERTURE_MAX_S // 60} minuti, poi solo OSM)")
        fs = pafs.S3FileSystem(anonymous=True, region="us-west-2", connect_timeout=20, request_timeout=60,
                               retry_strategy=pafs.AwsStandardS3RetryStrategy(max_attempts=4))
        x0, y0, x1, y1 = bbox_ll
        f = ((pc.field("bbox", "xmin") <= x1) & (pc.field("bbox", "xmax") >= x0) &
             (pc.field("bbox", "ymin") <= y1) & (pc.field("bbox", "ymax") >= y0))

        def read():
            d = ds.dataset(f"{OVERTURE_BUCKET}/release/{rel}/theme=buildings/type=building/",
                           filesystem=fs, format="parquet")
            return d.to_table(filter=f, columns=["id", "sources", "height", "num_floors", "class", "geometry"])

        tab = _with_time_limit(read, OVERTURE_MAX_S)
    except TimeoutError:
        log.warning("Overture troppo lento (oltre %d minuti): solo edifici OSM", OVERTURE_MAX_S // 60)
        prog(1.0, "Overture troppo lento: solo edifici OpenStreetMap")
        return None
    except Exception as e:  # noqa: BLE001 - fonte facoltativa
        log.warning("Overture non disponibile: %s", e)
        return None
    out: list[Building] = []
    ids = tab.column("id").to_pylist()
    srcs = tab.column("sources").to_pylist()
    hs = tab.column("height").to_pylist()
    fl = tab.column("num_floors").to_pylist()
    cl = tab.column("class").to_pylist()
    geoms = shapely.from_wkb(tab.column("geometry").to_pylist())
    for i in range(tab.num_rows):
        names = {str(s.get("dataset", "")) for s in (srcs[i] or [])}
        if any("google" in n.lower() for n in names):
            continue  # regola del progetto: niente dati Google
        if any("openstreetmap" in n.lower() for n in names):
            continue  # già presente da OSM
        g = geoms[i]
        for part in shapely.get_parts(g):
            if part.geom_type == "Polygon" and not part.is_empty:
                out.append(Building(f"ov{ids[i]}", part, "overture", cl[i] or "yes",
                                    _num(hs[i]), _num(fl[i])))
    firma.dump(out, dest)
    prog(1.0, f"Overture: {len(out)} edifici non presenti in OSM")
    return out


def merge(osm_b: list[Building], ov_b: list[Building] | None, frame) -> list[Building]:
    """OSM + gli edifici Overture che non si sovrappongono (più del 20%) a un edificio OSM."""
    if not ov_b:
        return list(osm_b)
    loc = lambda g: shapely.transform(g, lambda c: frame.lonlat_array_to_local(c))  # noqa: E731
    osm_local = [loc(b.geom) for b in osm_b]
    tree = shapely.STRtree(osm_local)
    keep = []
    for b in ov_b:
        g = loc(b.geom)
        if not g.is_valid:
            g = g.buffer(0)
        if g.area < 1:
            continue
        hit = tree.query(g, predicate="intersects")
        ov = sum(osm_local[j].intersection(g).area for j in hit if osm_local[j].is_valid)
        if ov <= 0.2 * g.area:
            keep.append(b)
    return list(osm_b) + keep
