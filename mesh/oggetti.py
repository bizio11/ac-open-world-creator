"""Oggetti richiesti da Assetto Corsa: partenze, box, giro veloce, cronometraggio.

Convenzioni verificate sulle piste installate (vedi docs/piano.md):
- coordinate AC: X = est, Y = alto, Z = -nord;
- matrice del nodo "a righe": riga 0 = asse X (punta a SINISTRA di chi guida), riga 1 = Y (alto),
  riga 2 = Z (direzione di marcia), riga 3 = posizione; determinante +1;
- le partenze successive stanno dietro lungo -Z; AC_TIME_n_L a sinistra e _R a destra.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .strada import STEP, DriveLine

GRID_SPACING = 8.0
SPAWN_HEIGHT = 0.5


@dataclass
class AcObject:
    name: str
    pos: np.ndarray       # locale (x est, y nord, z)
    fwd: np.ndarray       # direzione di marcia (x, y) unitaria


def to_ac(p) -> np.ndarray:
    """Locale (est, nord, quota) -> AC (X, Y, Z)."""
    p = np.asarray(p, dtype=float)
    return np.stack([p[..., 0], p[..., 2], -p[..., 1]], axis=-1)


def matrix(obj: AcObject) -> np.ndarray:
    f = np.array([obj.fwd[0], 0.0, -obj.fwd[1]])
    f /= np.linalg.norm(f)
    up = np.array([0.0, 1.0, 0.0])
    x = np.cross(up, f)
    m = np.eye(4)
    m[0, :3], m[1, :3], m[2, :3] = x, up, f
    m[3, :3] = to_ac(obj.pos)
    return m


@dataclass
class Layout:
    objects: list[AcObject]
    pitboxes: int
    start_s: float
    finish_s: float | None
    length: float


def _at(xy, z, tan, s, closed):
    n = len(xy)
    total = n * STEP if closed else (n - 1) * STEP
    if closed:
        s = s % total
    s = float(np.clip(s, 0, total))
    f = s / STEP
    i = int(np.floor(f)) % n
    j = (i + 1) % n if closed else min(i + 1, n - 1)
    t = f - np.floor(f)
    p = xy[i] * (1 - t) + xy[j] * t
    zz = z[i] * (1 - t) + z[j] * t
    d = tan[i] * (1 - t) + tan[j] * t
    return p, zz, d / max(np.linalg.norm(d), 1e-9)


def build_layout(drive: DriveLine, point_to_point: bool, max_pits: int = 10) -> Layout:
    xy, z, tan, w = drive.xy, drive.z, drive.tangent, drive.width
    n = len(xy)
    closed = drive.closed and not point_to_point
    length = n * STEP if closed else (n - 1) * STEP
    objs: list[AcObject] = []

    def put(name, s, lateral=0.0, dz=SPAWN_HEIGHT):
        p, zz, d = _at(xy, z, tan, s, closed)
        left = np.array([-d[1], d[0]])
        q = p + left * lateral
        objs.append(AcObject(name, np.array([q[0], q[1], zz - 0.025 * abs(lateral) + dz]), d))

    def half_w(s):
        i = int(np.clip(round((s % length if closed else s) / STEP), 0, n - 1))
        return float(w[i]) / 2

    if closed:
        start = 0.0
        npits = max_pits
        two_wide = half_w(0) * 2 >= 7.0
        for k in range(npits):
            back = GRID_SPACING * (k // 2 if two_wide else k) + 6.0
            lat = (1.0 if k % 2 == 0 else -1.0) * 1.6 if two_wide else 0.0
            put(f"AC_START_{k}", start - back, lat)
            put(f"AC_PIT_{k}", start - back - GRID_SPACING * npits, lat)
        put("AC_HOTLAP_START_0", start - 150.0)
        for k, frac in enumerate((0.0, 1 / 3, 2 / 3)):
            s = start + frac * length
            hw = half_w(s) + 1.0
            put(f"AC_TIME_{k}_L", s, hw, 1.0)
            put(f"AC_TIME_{k}_R", s, -hw, 1.0)
        return Layout(objs, npits, start, None, length)

    # punto-punto: si parte poco dopo l'inizio del tracciato e si arriva poco prima della fine
    usable = max(0.0, min(length * 0.3, 80.0))
    npits = int(max(1, min(max_pits, (usable - 6.0) // GRID_SPACING + 1)))
    start = 6.0 + GRID_SPACING * (npits - 1) + 4.0
    finish = max(start + 20.0, length - 15.0)
    for k in range(npits):
        put(f"AC_START_{k}", start - 6.0 - GRID_SPACING * k)
        put(f"AC_PIT_{k}", start - 6.0 - GRID_SPACING * k)
    put("AC_HOTLAP_START_0", start - 6.0)
    # settori: AC_TIME_0 alla partenza, AC_TIME_1 e _2 a un terzo e due terzi fra partenza e arrivo
    sec = (("AC_TIME_1", start + (finish - start) / 3), ("AC_TIME_2", start + (finish - start) * 2 / 3))
    for name, s in (("AC_AB_START", start), ("AC_AB_FINISH", finish), ("AC_TIME_0", start)) + sec:
        hw = half_w(s) + 1.0
        put(f"{name}_L", s, hw, 1.0)
        put(f"{name}_R", s, -hw, 1.0)
    return Layout(objs, npits, start, finish, length)
