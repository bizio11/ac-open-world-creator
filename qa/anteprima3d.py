"""Immagini di anteprima della mesh generata (vista dall'alto ombreggiata e vista dalla partenza)."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402

from mesh.oggetti import Layout  # noqa: E402
from mesh.terreno import ROAD, SHOULDER, TERRAIN, Ground  # noqa: E402

COLORS = {ROAD: (0.30, 0.30, 0.32), SHOULDER: (0.62, 0.58, 0.50), TERRAIN: (0.70, 0.62, 0.40)}
COVER_COLORS = {"prato": (0.68, 0.62, 0.40), "campo": (0.78, 0.68, 0.44), "alberi": (0.28, 0.36, 0.18),
                "macchia": (0.48, 0.48, 0.30), "costruito": (0.62, 0.59, 0.53), "roccia": (0.72, 0.70, 0.64),
                "acqua": (0.25, 0.36, 0.40)}
ROOF = (0.60, 0.58, 0.55)
WALL = (0.84, 0.77, 0.63)
LIGHT = np.array([-0.5, 0.5, 0.75])
LIGHT /= np.linalg.norm(LIGHT)


def _face_colors(g: Ground, sel: np.ndarray) -> np.ndarray:
    p = np.column_stack([g.xy, g.z])
    t = g.tris[sel]
    fn = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
    fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-12)
    shade = np.clip(0.35 + 0.75 * (fn @ LIGHT), 0.15, 1.1)
    if g.cover is not None:
        base = np.array([COVER_COLORS.get(cv, COLORS[c]) if c == TERRAIN else COLORS[c]
                         for c, cv in zip(g.cls[sel], g.cover[sel])])
    else:
        base = np.array([COLORS[c] for c in g.cls[sel]])
    return np.clip(base * shade[:, None], 0, 1)


def top_view(path: Path, g: Ground, layout: Layout, title: str, buildings=None) -> None:
    sel = np.arange(len(g.tris))
    cols = _face_colors(g, sel)
    x0, y0, x1, y1 = g.bounds
    aspect = (y1 - y0) / max(1.0, x1 - x0)
    fig, ax = plt.subplots(figsize=(12, max(5, min(18, 12 * aspect))), dpi=110)
    ax.add_collection(PolyCollection(g.xy[g.tris], facecolors=cols, edgecolors="none", antialiased=False))
    if buildings:
        rings = [np.asarray(p.exterior.coords) for p, _, _ in buildings]
        ax.add_collection(PolyCollection(rings, facecolors=ROOF, edgecolors=(0.2, 0.18, 0.16),
                                         linewidths=0.3))
    for o in layout.objects:
        c = "#2e7d32" if o.name.startswith("AC_START") else "#1565c0" if "PIT" in o.name else \
            "#d62828" if ("TIME" in o.name or "AB_" in o.name) else "#ff9800"
        ax.plot(o.pos[0], o.pos[1], "o", ms=3, color=c)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.set_title(title)
    ax.set_xticks([])
    ax.set_yticks([])
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _building_polys(buildings, c, radius):
    """Facce (muri e tetti) degli edifici entro `radius` da c, con colori ombreggiati."""
    polys, cols = [], []
    for p, zt, zb in buildings or []:
        if np.hypot(*(np.asarray(p.centroid.coords[0]) - c)) > radius:
            continue
        ring = np.asarray(p.exterior.coords)
        for a, b in zip(ring[:-1], ring[1:]):
            q = [(a[0], a[1], zb), (b[0], b[1], zb), (b[0], b[1], zt), (a[0], a[1], zt)]
            d = b - a
            nrm = np.array([d[1], -d[0], 0.0]) / max(np.hypot(*d), 1e-9)
            polys.append(q)
            cols.append(np.clip(np.array(WALL) * (0.45 + 0.6 * max(nrm @ LIGHT, 0)), 0, 1))
        polys.append([(x, y, zt) for x, y in ring[:-1]])
        cols.append(np.clip(np.array(ROOF) * (0.35 + 0.75 * LIGHT[2]), 0, 1))
    return polys, cols


def start_view(path: Path, g: Ground, layout: Layout, radius: float = 130.0, buildings=None) -> None:
    start = next((o for o in layout.objects if o.name == "AC_START_0"), layout.objects[0])
    c = start.pos[:2] + start.fwd * radius * 0.6
    cen = g.xy[g.tris].mean(axis=1)
    sel = np.nonzero(np.hypot(cen[:, 0] - c[0], cen[:, 1] - c[1]) < radius)[0]
    if not len(sel):
        return
    cols = _face_colors(g, sel)
    p = np.column_stack([g.xy, g.z])
    fig = plt.figure(figsize=(12, 6.5), dpi=110)
    ax = fig.add_subplot(projection="3d")
    bp, bc = _building_polys(buildings, c, radius * 0.95)
    ax.add_collection3d(Poly3DCollection(list(p[g.tris[sel]]) + bp, facecolors=list(cols) + bc,
                                         edgecolors="none"))
    zc = start.pos[2]
    ax.set_xlim(c[0] - radius, c[0] + radius)
    ax.set_ylim(c[1] - radius, c[1] + radius)
    ax.set_zlim(zc - radius * 0.35, zc + radius * 0.35)
    ax.set_box_aspect((1, 1, 0.35), zoom=1.9)
    azim = np.degrees(np.arctan2(start.fwd[1], start.fwd[0])) + 180
    ax.view_init(elev=18, azim=azim)
    ax.set_proj_type("persp", focal_length=0.5)
    ax.plot([start.pos[0]], [start.pos[1]], [start.pos[2] + 1], "o", color="#2e7d32", ms=6)
    ax.set_axis_off()
    ax.set_title("Vista 3D della zona di partenza (quote reali, senza esagerazione)")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
