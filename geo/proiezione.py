"""Sistema di coordinate metrico locale.

Si usa ETRS89 / UTM (fuso 32, 33 o 34 secondo la longitudine; per la Sicilia il 33, EPSG:25833)
con l'origine al centro della zona: x = est in metri, y = nord in metri.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from pyproj import Transformer


def utm_epsg_for(lon: float) -> int:
    zone = int((lon + 180) // 6) + 1
    zone = min(max(zone, 32), 34)  # Italia: fusi 32-34 (ETRS89)
    return 25800 + zone


@dataclass
class LocalFrame:
    lon0: float
    lat0: float
    epsg: int = 0

    def __post_init__(self):
        if not self.epsg:
            self.epsg = utm_epsg_for(self.lon0)
        self._fwd = Transformer.from_crs(4326, self.epsg, always_xy=True)
        self._inv = Transformer.from_crs(self.epsg, 4326, always_xy=True)
        e, n = self._fwd.transform(self.lon0, self.lat0)
        # origine arrotondata al metro: comodo per allineare le griglie
        self.e0 = float(round(e))
        self.n0 = float(round(n))

    @classmethod
    def for_bbox(cls, bbox):
        lon0, lat0, lon1, lat1 = bbox
        return cls((lon0 + lon1) / 2, (lat0 + lat1) / 2)

    def to_utm(self, lon, lat):
        return self._fwd.transform(np.asarray(lon, dtype=float), np.asarray(lat, dtype=float))

    def to_local(self, lon, lat):
        e, n = self.to_utm(lon, lat)
        return np.asarray(e) - self.e0, np.asarray(n) - self.n0

    def to_lonlat(self, x, y):
        return self._inv.transform(np.asarray(x, dtype=float) + self.e0,
                                   np.asarray(y, dtype=float) + self.n0)

    def lonlat_array_to_local(self, ll: np.ndarray) -> np.ndarray:
        x, y = self.to_local(ll[:, 0], ll[:, 1])
        return np.column_stack([x, y])

    def local_array_to_lonlat(self, xy: np.ndarray) -> np.ndarray:
        lon, lat = self.to_lonlat(xy[:, 0], xy[:, 1])
        return np.column_stack([lon, lat])

    def to_dict(self) -> dict:
        return {"lon0": self.lon0, "lat0": self.lat0, "epsg": self.epsg, "e0": self.e0, "n0": self.n0}
