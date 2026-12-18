"""Regioni e province autonome italiane (confini ISTAT 2025 generalizzati, CC BY 4.0: geo/dati/).

Servono alla mappa iniziale (si sceglie la regione) e a capire quali fonti di dati coprono una zona.
I file si rigenerano con scripts/genera_confini.py.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import shapely
from shapely.geometry import shape

DATI = Path(__file__).resolve().parent / "dati"
ATTRIBUTION = "Confini amministrativi: ISTAT, 1/1/2025 (versione generalizzata), licenza CC BY 4.0"


@dataclass(frozen=True)
class Area:
    cod: int
    nome: str
    geom: object


def _load(name: str) -> tuple[Area, ...]:
    d = json.loads((DATI / name).read_text(encoding="utf-8"))
    out = []
    for f in d["features"]:
        g = shape(f["geometry"])
        shapely.prepare(g)
        out.append(Area(int(f["properties"]["cod"]), f["properties"]["nome"], g))
    return tuple(out)


@lru_cache(maxsize=1)
def regioni() -> tuple[Area, ...]:
    return _load("regioni.geojson")


@lru_cache(maxsize=1)
def province_autonome() -> tuple[Area, ...]:
    return _load("province_autonome.geojson")


def geojson_text() -> str:
    return (DATI / "regioni.geojson").read_text(encoding="utf-8")


def _at(areas, lon: float, lat: float, tol_deg: float = 0.003) -> Area | None:
    for a in areas:
        if shapely.contains_xy(a.geom, lon, lat):
            return a
    # sulla costa o sul confine (i poligoni sono semplificati a ~150 m): la più vicina entro ~300 m
    p = shapely.Point(lon, lat)
    best = min(areas, key=lambda a: a.geom.distance(p))
    return best if best.geom.distance(p) <= tol_deg else None


def regione_at(lon: float, lat: float) -> Area | None:
    return _at(regioni(), lon, lat)


def provincia_autonoma_at(lon: float, lat: float) -> Area | None:
    return _at(province_autonome(), lon, lat, tol_deg=0.0)
