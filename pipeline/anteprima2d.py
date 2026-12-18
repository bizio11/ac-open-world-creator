"""Anteprima 2D: rilievo ombreggiato + strade + edifici + tracciato, e profilo altimetrico."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import shapely  # noqa: E402
from matplotlib.collections import LineCollection, PolyCollection  # noqa: E402
from matplotlib.colors import LightSource, LinearSegmentedColormap  # noqa: E402

from geo.proiezione import LocalFrame  # noqa: E402

from .fonti.dem import DemResult  # noqa: E402
from .fonti.osm import OsmData, is_drivable  # noqa: E402

ROAD_WIDTH = {
    "motorway": 3.2, "trunk": 3.0, "primary": 2.6, "secondary": 2.2, "tertiary": 1.8,
    "unclassified": 1.4, "residential": 1.3, "living_street": 1.2, "road": 1.2,
    "service": 0.8, "track": 0.7,
}
LANDCOVER_COLOR = {
    "forest": "#4f7d3a", "wood": "#4f7d3a", "scrub": "#7d9a4f", "orchard": "#9bb35a",
    "vineyard": "#a8a85a", "farmland": "#d8d49a", "meadow": "#b9d38a", "grass": "#b9d38a",
    "grassland": "#b9d38a", "water": "#6fa8dc", "park": "#9fd08a", "cemetery": "#a9c8a0",
}
TERRAIN = LinearSegmentedColormap.from_list(
    "terreno", ["#4d7a52", "#8fae6b", "#d9cf94", "#c4a37a", "#a08066", "#ffffff"])


def _local(geom, frame: LocalFrame):
    return shapely.transform(geom, lambda c: frame.lonlat_array_to_local(c))


def _rings(geom) -> list[np.ndarray]:
    out = []
    for part in shapely.get_parts(geom):
        if part.geom_type == "Polygon":
            out.append(np.asarray(part.exterior.coords))
    return out


def render_map(path: Path, frame: LocalFrame, dem: DemResult, osm: OsmData,
               route_xy: np.ndarray | None, closed: bool, area_xy: np.ndarray | None,
               title: str, include_extra: bool = False,
               highlight: list[np.ndarray] | None = None) -> None:
    g = dem.grid
    z = dem.z
    step = max(1, int(np.ceil(max(z.shape) / 1800)))
    zs = z[::step, ::step]
    xmin = g.x0 - frame.e0
    ymax = g.y1 - frame.n0
    xmax = xmin + g.width * g.res
    ymin = ymax - g.height * g.res
    ls = LightSource(azdeg=315, altdeg=40)
    rgb = ls.shade(zs, cmap=TERRAIN, vert_exag=1.5, blend_mode="soft",
                   dx=g.res * step, dy=g.res * step)

    aspect = (ymax - ymin) / max(1.0, xmax - xmin)
    w_in = 14
    fig, ax = plt.subplots(figsize=(w_in, max(6, min(20, w_in * aspect))), dpi=110)
    ax.imshow(rgb, extent=(xmin, xmax, ymin, ymax), origin="upper", interpolation="bilinear")

    # uso del suolo
    polys, cols = [], []
    for a in osm.areas:
        if a.kind != "landcover":
            continue
        key = a.tags.get("landuse") or a.tags.get("natural") or a.tags.get("leisure")
        c = LANDCOVER_COLOR.get(key)
        if not c:
            continue
        for r in _rings(_local(a.geom, frame)):
            polys.append(r)
            cols.append(c)
    if polys:
        ax.add_collection(PolyCollection(polys, facecolors=cols, edgecolors="none", alpha=0.35, zorder=2))

    # edifici
    bpolys = []
    for a in osm.buildings:
        bpolys.extend(_rings(_local(a.geom, frame)))
    if bpolys:
        ax.add_collection(PolyCollection(bpolys, facecolors="#6b5e57", edgecolors="#3d3532",
                                         linewidths=0.2, alpha=0.9, zorder=3))

    # strade
    segs, widths = [], []
    for w in osm.highways:
        hw = w.tags.get("highway")
        if hw not in ROAD_WIDTH or not is_drivable(w.tags, True):
            continue
        segs.append(frame.lonlat_array_to_local(w.lonlat))
        widths.append(ROAD_WIDTH[hw])
    if segs:
        ax.add_collection(LineCollection(segs, colors="#fafafa", linewidths=np.array(widths) + 0.8, zorder=4))
        ax.add_collection(LineCollection(segs, colors="#8a8a8a", linewidths=widths, zorder=5))

    if area_xy is not None:
        ax.plot(*np.vstack([area_xy, area_xy[:1]]).T, color="#1565c0", lw=2, ls="--", zorder=6)
    if highlight:
        ax.add_collection(LineCollection(highlight, colors="#d62828", linewidths=2.2, zorder=7))
    if route_xy is not None and len(route_xy) > 1:
        ax.plot(*route_xy.T, color="#ffffff", lw=6, zorder=7, solid_capstyle="round")
        ax.plot(*route_xy.T, color="#d62828", lw=3.5, zorder=8, solid_capstyle="round")
        ax.scatter(*route_xy[0], s=160, c="#2e7d32", edgecolors="white", linewidths=2, zorder=9,
                   label="Partenza")
        if not closed:
            ax.scatter(*route_xy[-1], s=160, c="#111111", edgecolors="white", linewidths=2, zorder=9,
                       marker="s", label="Arrivo")
        _direction_arrows(ax, route_xy)
        ax.legend(loc="upper right", framealpha=0.85)

    _scalebar(ax, xmin, xmax, ymin, ymax)
    ax.annotate("N", xy=(0.03, 0.95), xycoords="axes fraction", fontsize=16, fontweight="bold",
                ha="center", color="#222")
    ax.annotate("", xy=(0.03, 0.93), xytext=(0.03, 0.85), xycoords="axes fraction",
                arrowprops=dict(arrowstyle="-|>", color="#222", lw=2))
    ax.set_xlim(xmin, xmax)
    ax.set_ylim(ymin, ymax)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title, fontsize=14)
    fig.text(0.01, 0.005, "Dati: © OpenStreetMap contributors (ODbL) · altimetria: vedi CREDITS.txt",
             fontsize=8, color="#555")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def _direction_arrows(ax, xy: np.ndarray, n: int = 8) -> None:
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
    if d[-1] < 50:
        return
    for s in np.linspace(0, d[-1], n + 2)[1:-1]:
        i = int(np.searchsorted(d, s))
        i = min(max(i, 1), len(xy) - 1)
        p0, p1 = xy[i - 1], xy[i]
        if np.hypot(*(p1 - p0)) < 0.5:
            continue
        ax.annotate("", xy=p1, xytext=p0, zorder=10,
                    arrowprops=dict(arrowstyle="-|>", color="#4a0000", lw=0, mutation_scale=24))


def _scalebar(ax, xmin, xmax, ymin, ymax) -> None:
    span = xmax - xmin
    nice = [50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000]
    L = next((v for v in nice if v > span / 6), nice[-1])
    x0 = xmin + span * 0.04
    y0 = ymin + (ymax - ymin) * 0.04
    ax.plot([x0, x0 + L], [y0, y0], color="black", lw=4, zorder=11)
    ax.text(x0 + L / 2, y0 + (ymax - ymin) * 0.012, f"{L / 1000:g} km" if L >= 1000 else f"{L} m",
            ha="center", va="bottom", fontsize=10, zorder=11,
            bbox=dict(facecolor="white", alpha=0.7, edgecolor="none"))


def resample(xy: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(xy, axis=0).T))]
    s = np.arange(0, d[-1] + 1e-6, step)
    if s[-1] < d[-1]:
        s = np.r_[s, d[-1]]
    return np.column_stack([np.interp(s, d, xy[:, 0]), np.interp(s, d, xy[:, 1])]), s


def profile_stats(dem: DemResult, frame: LocalFrame, route_xy: np.ndarray) -> dict:
    from scipy.ndimage import gaussian_filter1d
    pts, s = resample(route_xy, 5.0)
    z = dem.sample(pts[:, 0] + frame.e0, pts[:, 1] + frame.n0)
    # terreno grezzo: piccola smussatura (sigma 10 m) e pendenza su 50 m, per non contare
    # come "pendenza" i salti dovuti a ponti, muri o scarpate accanto alla strada
    zs = gaussian_filter1d(z, 2.0, mode="nearest") if len(z) > 5 else z
    win = 10
    if len(z) > win:
        grade = (zs[win:] - zs[:-win]) / (s[win:] - s[:-win]) * 100
    else:
        grade = np.zeros(1)
    dz = np.diff(z)
    return {
        "s": s, "z": z, "grade": grade,
        "quota_min": float(z.min()), "quota_max": float(z.max()),
        "salita_totale_m": float(dz[dz > 0].sum()), "discesa_totale_m": float(-dz[dz < 0].sum()),
        "pendenza_max_pct": float(np.abs(grade).max()) if grade.size else 0.0,
    }


def road_profile_stats(s: np.ndarray, z_road: np.ndarray, z_raw: np.ndarray) -> dict:
    """Statistiche del profilo stradale livellato (campioni a passo costante)."""
    step = float(s[1] - s[0]) if len(s) > 1 else 1.0
    win = max(1, int(round(10.0 / step)))
    g = (z_road[win:] - z_road[:-win]) / (s[win:] - s[:-win]) * 100 if len(z_road) > win else np.zeros(1)
    dz = np.diff(z_road)
    return {"s": s, "z": z_road, "z_raw": z_raw, "grade": g,
            "quota_min": float(z_road.min()), "quota_max": float(z_road.max()),
            "salita_totale_m": float(dz[dz > 0].sum()), "discesa_totale_m": abs(float(dz[dz < 0].sum())),
            "pendenza_max_pct": float(np.abs(g).max()) if g.size else 0.0}


def render_profile(path: Path, stats: dict, title: str) -> None:
    s, z = stats["s"] / 1000, stats["z"]
    zr = stats.get("z_raw")
    lo = min(z.min(), zr.min() if zr is not None else z.min()) - 5
    hi = max(z.max(), zr.max() if zr is not None else z.max()) + 10
    fig, ax = plt.subplots(figsize=(14, 3.6), dpi=110)
    ax.fill_between(s, lo, z, color="#c9b18a", alpha=0.8)
    if zr is not None:
        ax.plot(s, zr, color="#888888", lw=0.8, label="terreno originale (DEM)")
    ax.plot(s, z, color="#6d4c2f", lw=1.6, label="strada livellata")
    ax.legend(loc="upper right", fontsize=9)
    ax.set_xlim(0, s[-1])
    ax.set_ylim(lo, hi)
    ax.set_xlabel("distanza (km)")
    ax.set_ylabel("quota (m s.l.m.)")
    ax.grid(alpha=0.3)
    ax.set_title(f"{title} — salita {stats['salita_totale_m']:.0f} m, discesa "
                 f"{stats['discesa_totale_m']:.0f} m, pendenza max {stats['pendenza_max_pct']:.0f}% (su 10 m)",
                 fontsize=11)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
