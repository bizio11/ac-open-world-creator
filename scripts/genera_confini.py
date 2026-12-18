"""Genera i confini semplificati delle regioni (e delle due province autonome) da quelli ISTAT.

Fonte: ISTAT, «Confini delle unità amministrative a fini statistici», versione generalizzata al 1° gennaio
2025 (https://www.istat.it/notizia/confini-delle-unita-amministrative-a-fini-statistici-al-1-gennaio-2018-2/),
licenza CC BY 4.0. Uso:

    python scripts/genera_confini.py <cartella estratta di Limiti01012025_g.zip>

Scrive geo/dati/regioni.geojson e geo/dati/province_autonome.geojson (lon/lat, WGS84), semplificati a ~150 m:
bastano per la mappa iniziale e per scegliere le fonti dei dati di ogni regione.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import shapefile  # pyshp, solo per questo script (requirements-dev.txt)
import shapely
from pyproj import Transformer
from shapely.geometry import mapping, shape

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "geo" / "dati"
TOL_M = 150.0
TR = Transformer.from_crs(32632, 4326, always_xy=True)


def _read(path: Path, key_fields: tuple[str, ...]):
    r = shapefile.Reader(str(path), encoding="latin-1")
    names = [f[0] for f in r.fields[1:]]
    for sr in r.iterShapeRecords():
        rec = dict(zip(names, sr.record))
        g = shape(sr.shape.__geo_interface__).buffer(0)
        g = shapely.simplify(g, TOL_M, preserve_topology=True)
        g = shapely.transform(g, lambda xy: __import__("numpy").column_stack(TR.transform(xy[:, 0], xy[:, 1])))
        g = shapely.set_precision(g, 1e-5)
        yield {k: rec[k] for k in key_fields}, g


def _write(path: Path, feats: list[dict]) -> None:
    fc = {"type": "FeatureCollection",
          "attribution": "Confini: ISTAT, unità amministrative 1/1/2025 (generalizzati), CC BY 4.0",
          "features": feats}
    path.write_text(json.dumps(fc, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(path, f"{path.stat().st_size / 1024:.0f} KB", len(feats), "aree")


def main(src: str) -> None:
    src = Path(src)
    OUT.mkdir(parents=True, exist_ok=True)
    reg = sorted(_read(next(src.glob("Reg*/*.shp")), ("COD_REG", "DEN_REG")), key=lambda x: x[0]["COD_REG"])
    _write(OUT / "regioni.geojson", [{"type": "Feature", "properties": {"cod": int(p["COD_REG"]),
                                                                     "nome": p["DEN_REG"].strip()},
                                      "geometry": mapping(g)} for p, g in reg])
    prov = [x for x in _read(next(src.glob("ProvCM*/*.shp")), ("COD_PROV", "DEN_UTS"))
            if int(x[0]["COD_PROV"]) in (21, 22)]
    _write(OUT / "province_autonome.geojson", [{"type": "Feature", "properties": {
        "cod": int(p["COD_PROV"]), "nome": p["DEN_UTS"].strip()}, "geometry": mapping(g)} for p, g in prov])


if __name__ == "__main__":
    main(sys.argv[1])
