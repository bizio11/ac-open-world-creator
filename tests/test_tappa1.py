import time

import numpy as np
import pytest

from geo.percorso import RoadGraph, RouteError, count_reversals, roads_in_polygon
from geo.proiezione import LocalFrame, utm_epsg_for
from pipeline.fonti import osm
from pipeline.fonti.dem import Grid, DemResult, chain_for
from pipeline.job import Job, JobManager, Phase
from pipeline.progetto import Richiesta, slugify

LON0, LAT0 = 13.75, 37.58


def make_grid_ways(n=4, step_m=100.0):
    """Reticolo n x n di strade residenziali attorno a (LON0, LAT0)."""
    fr = LocalFrame(LON0, LAT0)
    ways = []
    nid = lambda i, j: 1000 + i * 100 + j  # noqa: E731
    wid = 1
    for i in range(n):
        for horiz in (True, False):
            ids, xy = [], []
            for j in range(n):
                a, b = (i, j) if horiz else (j, i)
                ids.append(nid(a, b))
                xy.append((b * step_m, a * step_m))
            xy = np.array(xy)
            lon, lat = fr.to_lonlat(xy[:, 0], xy[:, 1])
            ways.append(osm.Way(wid, {"highway": "residential"}, np.array(ids, dtype=np.int64),
                                np.column_stack([lon, lat])))
            wid += 1
    return fr, ways


def test_slugify():
    assert slugify("Mussomeli – Giro del Castello!") == "mussomeli_giro_del_castello"
    assert slugify("Città d'Àrte") == "citta_d_arte"
    assert len(slugify("x" * 80)) == 32
    assert slugify("!!!") == "pista"


def test_richiesta_validate():
    with pytest.raises(ValueError):
        Richiesta(punti=[[37.5, 13.7]]).validate()
    Richiesta(punti=[[37.5, 13.7], [37.6, 13.8]]).validate()


def test_projection_roundtrip():
    assert utm_epsg_for(13.75) == 25833
    assert utm_epsg_for(9.0) == 25832
    fr = LocalFrame(LON0, LAT0)
    x, y = fr.to_local(LON0 + 0.01, LAT0 + 0.01)
    lon, lat = fr.to_lonlat(x, y)
    assert abs(lon - (LON0 + 0.01)) < 1e-8 and abs(lat - (LAT0 + 0.01)) < 1e-8
    # la distanza nel piano UTM deve coincidere con quella geodetica (fattore di scala ~0.9997)
    from pyproj import Geod
    x0, y0 = fr.to_local(LON0, LAT0)
    _, _, dist = Geod(ellps="GRS80").inv(LON0, LAT0, LON0 + 0.01, LAT0 + 0.01)
    assert abs(float(np.hypot(x - x0, y - y0)) / dist - 1) < 1e-3


def test_route_on_grid():
    fr, ways = make_grid_ways()
    g = RoadGraph(ways, fr)
    a = fr.to_lonlat(0, 0)
    b = fr.to_lonlat(300, 300)
    r = g.route([a, b], loop=False)
    assert abs(r.length_m - 600) < 1.0   # percorso a "L" sul reticolo
    assert count_reversals(r.xy) == 0


def test_route_snaps_mid_segment_and_loop():
    fr, ways = make_grid_ways()
    g = RoadGraph(ways, fr)
    pts = [fr.to_lonlat(50, 3), fr.to_lonlat(300, 150), fr.to_lonlat(150, 297)]
    r = g.route(pts, loop=True)
    assert r.closed
    assert np.allclose(r.xy[0], r.xy[-1], atol=0.1)
    lat, lon = r.snapped_points[0]
    x, y = fr.to_local(lon, lat)
    assert abs(float(y)) < 1e-6 and abs(float(x) - 50) < 1e-6  # agganciato sulla strada y=0
    assert count_reversals(r.xy) == 0


def test_remove_spurs_and_small_loops():
    from geo.percorso import remove_spurs
    # andata e ritorno corto in una traversa: 0,0 -> 10,0 -> 10,20 -> 10,0 -> 30,0
    p = np.array([[0, 0], [10, 0], [10, 20], [10, 0], [30, 0]], float)
    q, w, rem = remove_spurs(p, np.arange(5), loop=False)
    assert q.tolist() == [[0, 0], [10, 0], [30, 0]] and abs(rem - 40) < 1e-9
    # giro attorno a un isolato piccolo per invertire la marcia
    p = np.array([[0, 0], [10, 0], [20, 0], [20, 10], [10, 10], [10, 0], [0, 0], [-50, 0]], float)
    q, _, _ = remove_spurs(p, np.arange(8), loop=False)
    assert q.tolist() == [[0, 0], [-50, 0]]
    # ritorno lungo (oltre 150 m) voluto: resta, anche se fatto di tanti tratti corti
    p = np.array([[0, 0], [200, 0], [0, 0.0]], float)
    q, _, rem = remove_spurs(p, np.arange(3), loop=False)
    assert len(q) == 3 and rem == 0
    xs = np.arange(0, 201, 20.0)
    p = np.column_stack([np.r_[xs, xs[-2::-1], [-30.0]], np.zeros(2 * len(xs))])
    q, _, rem = remove_spurs(p, np.arange(len(p)), loop=False)
    assert rem == 0 and len(q) == len(p)


def test_route_too_far():
    fr, ways = make_grid_ways()
    g = RoadGraph(ways, fr)
    with pytest.raises(RouteError):
        g.route([fr.to_lonlat(0, 0), fr.to_lonlat(1000, 1000)], loop=False)


def test_footways_not_drivable():
    fr, ways = make_grid_ways()
    ways[0].tags["highway"] = "footway"
    g = RoadGraph(ways, fr)
    assert ways[0].id not in g.ways
    assert osm.is_drivable({"highway": "track"}) is False
    assert osm.is_drivable({"highway": "track"}, include_extra=True) is True


def test_roads_in_polygon():
    from shapely.geometry import box
    fr, ways = make_grid_ways()
    lon0, lat0 = fr.to_lonlat(-10, -10)
    lon1, lat1 = fr.to_lonlat(150, 150)
    roads, total = roads_in_polygon(ways, box(lon0, lat0, lon1, lat1), fr)
    # dentro il riquadro: 2 strade orizzontali e 2 verticali lunghe 150 m (da 0 a 150)
    assert abs(total - 600) < 2


def test_dem_grid_and_sample():
    g = Grid.from_bounds(25833, 1000.5, 2000.2, 1100.0, 2050.0, 10.0)
    assert g.x0 == 1000 and g.y1 == 2050 and g.width == 10 and g.height == 5
    yy, xx = np.mgrid[0:g.height, 0:g.width]
    z = (xx * 1.0 + yy * 0.0).astype(np.float32)  # quota = indice di colonna
    d = DemResult(g, z)
    # centro della cella di colonna 3 -> x = 1000 + 3.5*10
    assert abs(float(d.sample(np.array([1035.0]), np.array([2025.0]))[0]) - 3.0) < 1e-6
    assert abs(float(d.sample(np.array([1040.0]), np.array([2025.0]))[0]) - 3.5) < 1e-6


def test_dem_chain_sicily_vs_north():
    res, chain = chain_for("massimo", (13.7, 37.5, 13.8, 37.6))
    assert res == 2.0 and chain[0][0].name == "sitr_mdt2013"
    res, chain = chain_for("massimo", (11.2, 43.7, 11.3, 43.8))  # Firenze
    assert res == 10.0 and chain[0][0].name == "tinitaly_1_1"
    _, chain = chain_for("veloce", (11.2, 43.7, 11.3, 43.8))
    assert [p.name for p, _ in chain] == ["copernicus_glo30"]


def test_job_progress_and_error():
    jm = JobManager()
    job = Job("test", [Phase("a", "A", 1), Phase("b", "B", 3)])

    def fn(j):
        p = j.begin("a")
        p(1.0)
        p = j.begin("b")
        p(0.5)
        assert abs(j.overall() - (1 + 1.5) / 4) < 1e-9
        return {"ok": True}
    jm.start(job, fn)
    for _ in range(100):
        if job.state == "completato":
            break
        time.sleep(0.02)
    assert job.state == "completato" and job.result["ok"]
    bad = Job("test", [Phase("a", "A")])
    jm.start(bad, lambda j: 1 / 0)
    for _ in range(100):
        if bad.state == "errore":
            break
        time.sleep(0.02)
    assert bad.state == "errore"


OSM_XML = """<?xml version='1.0' encoding='UTF-8'?>
<osm version="0.6">
  <node id="1" lat="37.5800" lon="13.7500"/>
  <node id="2" lat="37.5800" lon="13.7510"/>
  <node id="3" lat="37.5810" lon="13.7510"/>
  <node id="10" lat="37.5802" lon="13.7502"/>
  <node id="11" lat="37.5802" lon="13.7504"/>
  <node id="12" lat="37.5804" lon="13.7504"/>
  <node id="13" lat="37.5804" lon="13.7502"/>
  <node id="20" lat="37.5805" lon="13.7505"><tag k="natural" v="tree"/></node>
  <way id="100"><nd ref="1"/><nd ref="2"/><nd ref="3"/>
    <tag k="highway" v="residential"/><tag k="name" v="Via Prova"/></way>
  <way id="200"><nd ref="10"/><nd ref="11"/><nd ref="12"/><nd ref="13"/><nd ref="10"/>
    <tag k="building" v="house"/><tag k="building:levels" v="2"/></way>
</osm>
"""


def test_osm_store_roundtrip(tmp_path):
    src = tmp_path / "mini.osm"
    src.write_text(OSM_XML, encoding="utf-8")
    dest = tmp_path / "mini.sqlite"
    osm.build_store(src, dest)
    d = osm._query_store(dest, (13.749, 37.579, 13.752, 37.582), {"highways", "lines", "areas", "points"})
    assert [w.id for w in d.highways] == [100]
    assert d.highways[0].tags["name"] == "Via Prova"
    assert list(d.highways[0].node_ids) == [1, 2, 3]
    assert len(d.buildings) == 1 and d.buildings[0].tags["building:levels"] == "2"
    assert d.buildings[0].geom.area > 0
    assert len(d.points) == 1 and d.points[0].kind == "tree"
    empty = osm._query_store(dest, (14.0, 38.0, 14.1, 38.1), {"highways", "areas"})
    assert not empty.highways and not empty.areas
