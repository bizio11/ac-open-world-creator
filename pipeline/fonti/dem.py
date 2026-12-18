"""Altimetria: download con cache e ripiego automatico tra più fonti.

Fonti (vedi docs/fonti_dati.md):
- SITR Regione Siciliana, MDT 2 m volo ATA 2012-2013 (WCS 1.0, EPSG:25833), CC BY 4.0
- TINITALY 1.1, INGV, 10 m (WCS 2.0.1, EPSG:32632), CC BY 4.0
- Copernicus DEM GLO-30 (tessere COG 1°x1° su AWS, EPSG:4326) — è un DSM, ultima riserva
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject, transform_bounds

from ..cache import DownloadError, NotFoundError, cache_path, download, is_tiff

log = logging.getLogger(__name__)
ProgressFn = Callable[[float, str], None]

TILE_PX = 1024


@dataclass
class Grid:
    """Griglia regolare in un CRS proiettato. (x0, y1) = angolo in alto a sinistra."""
    epsg: int
    x0: float
    y1: float
    res: float
    width: int
    height: int

    @classmethod
    def from_bounds(cls, epsg: int, minx: float, miny: float, maxx: float, maxy: float, res: float):
        x0 = math.floor(minx / res) * res
        y1 = math.ceil(maxy / res) * res
        w = int(math.ceil((maxx - x0) / res))
        h = int(math.ceil((y1 - miny) / res))
        return cls(epsg, x0, y1, res, max(w, 1), max(h, 1))

    @property
    def transform(self):
        return from_origin(self.x0, self.y1, self.res, self.res)

    @property
    def bounds(self):
        return (self.x0, self.y1 - self.height * self.res, self.x0 + self.width * self.res, self.y1)

    @property
    def crs(self):
        return f"EPSG:{self.epsg}"


@dataclass
class DemResult:
    grid: Grid
    z: np.ndarray                     # float32 (height, width), metri s.l.m.
    sources: dict[str, float] = field(default_factory=dict)  # fonte -> frazione di celle

    def sample(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Quota (bilineare) in coordinate del CRS della griglia."""
        g = self.grid
        c = (np.asarray(x) - g.x0) / g.res - 0.5
        r = (g.y1 - np.asarray(y)) / g.res - 0.5
        c = np.clip(c, 0, g.width - 1.001)
        r = np.clip(r, 0, g.height - 1.001)
        c0 = np.floor(c).astype(int)
        r0 = np.floor(r).astype(int)
        fc = c - c0
        fr = r - r0
        z = self.z
        return ((z[r0, c0] * (1 - fc) + z[r0, c0 + 1] * fc) * (1 - fr)
                + (z[r0 + 1, c0] * (1 - fc) + z[r0 + 1, c0 + 1] * fc) * fr)


# ---------------------------------------------------------------------------
# Fonti
# ---------------------------------------------------------------------------

class Provider:
    name = ""
    label = ""
    attribution = ""
    native_epsg = 4326
    native_res = 10.0
    lonlat_envelope = (-180.0, -90.0, 180.0, 90.0)
    zero_is_nodata = False

    def covers(self, bbox_ll) -> bool:
        a = self.lonlat_envelope
        return not (bbox_ll[2] < a[0] or bbox_ll[0] > a[2] or bbox_ll[3] < a[1] or bbox_ll[1] > a[3])

    def fill(self, grid: Grid, z: np.ndarray, res: float, progress: ProgressFn) -> int:
        """Riempie le celle NaN di `z` con i dati di questa fonte. Restituisce le celle riempite."""
        raise NotImplementedError

    @staticmethod
    def _reproject_into(path, grid: Grid, z: np.ndarray, zero_is_nodata: bool) -> int:
        with rasterio.open(path) as ds:
            src = ds.read(1).astype(np.float32)
            nod = ds.nodata
            if nod is not None:
                src[src == nod] = np.nan
            src[(src < -500) | (src > 5000)] = np.nan
            if zero_is_nodata:
                src[src == 0] = np.nan
            dst = np.full(z.shape, np.nan, dtype=np.float32)
            reproject(src, dst, src_transform=ds.transform, src_crs=ds.crs, src_nodata=np.nan,
                      dst_transform=grid.transform, dst_crs=grid.crs, dst_nodata=np.nan,
                      resampling=Resampling.bilinear)
        holes = np.isnan(z) & ~np.isnan(dst)
        z[holes] = dst[holes]
        return int(holes.sum())


class _WcsTiled(Provider):
    """Fonte WCS scaricata a tessere allineate nel CRS nativo, con cache su disco."""

    def tile_url(self, x0, y0, x1, y1, px: int, res: float) -> str:
        raise NotImplementedError

    def fill(self, grid, z, res, progress):
        res = max(res, self.native_res)
        b = transform_bounds(grid.crs, f"EPSG:{self.native_epsg}", *grid.bounds, densify_pts=21)
        size = TILE_PX * res
        i0, i1 = math.floor(b[0] / size), math.floor(b[2] / size)
        j0, j1 = math.floor(b[1] / size), math.floor(b[3] / size)
        tiles = [(i, j) for i in range(i0, i1 + 1) for j in range(j0, j1 + 1)]
        filled = 0
        for k, (i, j) in enumerate(tiles):
            if not np.isnan(z).any():
                break
            x0, y0 = i * size, j * size
            dest = cache_path("dem", self.name, f"r{res:g}", f"{i}_{j}.tif")
            progress(k / len(tiles), f"{self.label}: tessera {k + 1} di {len(tiles)}")
            try:
                download(self.tile_url(x0, y0, x0 + size, y0 + size, TILE_PX, res), dest,
                         timeout=180, expect=is_tiff)
            except NotFoundError:
                continue  # fuori copertura
            filled += self._reproject_into(dest, grid, z, self.zero_is_nodata)
        progress(1.0, f"{self.label}: completato")
        return filled


class SitrMdt2013(_WcsTiled):
    name = "sitr_mdt2013"
    label = "SITR MDT 2 m (Regione Siciliana)"
    attribution = ("Regione Siciliana - S.I.T.R., Modello digitale del terreno 2 m, volo ATA 2012-2013, "
                   "licenza CC BY 4.0 (https://www.sitr.regione.sicilia.it/)")
    native_epsg = 25833
    native_res = 2.0
    lonlat_envelope = (11.83, 35.47, 15.67, 38.82)
    zero_is_nodata = True  # 0 = mare o fuori copertura: lo riempie la fonte successiva
    URL = "https://map.sitr.regione.sicilia.it/gis/services/modelli_digitali/mdt_2013/ImageServer/WCSServer"

    def tile_url(self, x0, y0, x1, y1, px, res):
        interp = "&INTERPOLATION=bilinear" if res > self.native_res else ""
        return (f"{self.URL}?SERVICE=WCS&REQUEST=GetCoverage&VERSION=1.0.0&COVERAGE=1&CRS=EPSG:25833"
                f"&BBOX={x0:.0f},{y0:.0f},{x1:.0f},{y1:.0f}&WIDTH={px}&HEIGHT={px}&FORMAT=GeoTIFF{interp}")


class Tinitaly(_WcsTiled):
    name = "tinitaly_1_1"
    label = "TINITALY 1.1 10 m (INGV)"
    attribution = ("Tarquini S., Isola I., Favalli M., Battistini A., Dotta G. (2023). TINITALY, a digital "
                   "elevation model of Italy with a 10 meters cell size (Version 1.1). INGV. "
                   "https://doi.org/10.13127/tinitaly/1.1 - licenza CC BY 4.0")
    native_epsg = 32632
    native_res = 10.0
    lonlat_envelope = (6.5, 35.4, 18.6, 47.1)
    zero_is_nodata = True
    URL = "http://tinitaly.pi.ingv.it/TINItaly_1_1/wcs"

    def tile_url(self, x0, y0, x1, y1, px, res):
        return (f"{self.URL}?service=WCS&version=2.0.1&request=GetCoverage"
                f"&coverageId=TINItaly_1_1__tinitaly_dem&format=image/tiff"
                f"&subset=E({x0:.0f},{x1:.0f})&subset=N({y0:.0f},{y1:.0f})")


class CopernicusGlo30(Provider):
    name = "copernicus_glo30"
    label = "Copernicus DEM GLO-30"
    attribution = ("Prodotto con Copernicus WorldDEM-30 (c) DLR e.V. 2010-2014 e (c) Airbus Defence and "
                   "Space GmbH 2014-2018, fornito nell'ambito di COPERNICUS dall'Unione Europea e dall'ESA")
    native_res = 30.0
    URL = "https://copernicus-dem-30m.s3.amazonaws.com"

    @staticmethod
    def tile_name(lat: int, lon: int) -> str:
        ns = "N" if lat >= 0 else "S"
        ew = "E" if lon >= 0 else "W"
        return f"Copernicus_DSM_COG_10_{ns}{abs(lat):02d}_00_{ew}{abs(lon):03d}_00_DEM"

    def fill(self, grid, z, res, progress):
        b = transform_bounds(grid.crs, "EPSG:4326", *grid.bounds, densify_pts=21)
        tiles = [(la, lo) for la in range(math.floor(b[1]), math.floor(b[3]) + 1)
                 for lo in range(math.floor(b[0]), math.floor(b[2]) + 1)]
        filled = 0
        for k, (la, lo) in enumerate(tiles):
            n = self.tile_name(la, lo)
            dest = cache_path("dem", self.name, n + ".tif")
            try:
                download(f"{self.URL}/{n}/{n}.tif", dest, timeout=300, expect=is_tiff,
                         progress=lambda f, m: progress((k + f) / len(tiles), f"{self.label} {n}: {m}"))
            except NotFoundError:
                continue  # tessera di solo mare
            filled += self._reproject_into(dest, grid, z, False)
        return filled


SITR = SitrMdt2013()
TINITALY = Tinitaly()
COPERNICUS = CopernicusGlo30()

LEVELS = {
    # livello: (risoluzione della griglia in metri, catena di fonti con la risoluzione da chiedere)
    "veloce": (10.0, [(SITR, 10.0), (COPERNICUS, 30.0)]),
    "normale": (10.0, [(TINITALY, 10.0), (SITR, 10.0), (COPERNICUS, 30.0)]),
    "massimo": (2.0, [(SITR, 2.0), (TINITALY, 10.0), (COPERNICUS, 30.0)]),
}
# In Sicilia il livello Normale usa l'MDT regionale a 5 m: sulla provinciale di Mussomeli TINITALY (10 m)
# dava pendenze sbagliate nei tornanti (fino a 25% e tratti in discesa su una strada in salita),
# mentre l'MDT regionale coincide con il rilievo a 2 m.
NORMALE_SICILIA = (5.0, [(SITR, 5.0), (TINITALY, 10.0), (COPERNICUS, 30.0)])


def chain_for(level: str, bbox_ll) -> tuple[float, list[tuple[Provider, float]]]:
    res, chain = LEVELS[level]
    if level == "normale" and SITR.covers(bbox_ll):
        res, chain = NORMALE_SICILIA
    if level == "veloce" and not SITR.covers(bbox_ll):
        chain = [(COPERNICUS, 30.0)]
    chain = [(p, r) for p, r in chain if p.covers(bbox_ll)]
    if level == "massimo" and not SITR.covers(bbox_ll):
        res = 10.0  # fuori dalla Sicilia il meglio disponibile è TINITALY
    return res, chain


def get_dem(grid: Grid, level: str, bbox_ll, progress: ProgressFn | None = None,
            res_override: float | None = None) -> DemResult:
    """Altimetria sulla griglia `grid`, provando le fonti del livello una dopo l'altra."""
    prog = progress or (lambda f, m: None)
    _, chain = chain_for(level, bbox_ll)
    z = np.full((grid.height, grid.width), np.nan, dtype=np.float32)
    total = z.size
    sources: dict[str, float] = {}
    for k, (prov, res) in enumerate(chain):
        if not np.isnan(z).any():
            break
        r = res_override or res
        try:
            n = prov.fill(grid, z, r, lambda f, m: prog((k + f) / len(chain), m))
        except DownloadError as e:
            log.warning("Fonte %s non disponibile: %s", prov.label, e)
            prog((k + 1) / len(chain), f"{prov.label} non disponibile, passo alla fonte successiva")
            continue
        if n:
            sources[prov.name] = n / total
    holes = np.isnan(z)
    if holes.any():
        z[holes] = 0.0  # mare o nessun dato: livello del mare
        sources["nessun_dato_(mare)"] = float(holes.sum()) / total
    prog(1.0, "Altimetria pronta")
    return DemResult(grid, z, sources)


PROVIDERS = {p.name: p for p in (SITR, TINITALY, COPERNICUS)}


def attributions(sources: dict[str, float]) -> list[str]:
    return [PROVIDERS[s].attribution for s in sources if s in PROVIDERS]
