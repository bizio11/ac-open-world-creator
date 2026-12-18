"""Contesto della pista: case scelte (vicine alla strada o nei paesi) e linee/portali di partenza e arrivo."""
from types import SimpleNamespace

import numpy as np
import shapely
from shapely.geometry import box

from export import kn5, pista
from geo.proiezione import LocalFrame
from mesh import edifici, oggetti, traguardo
from qa import controlli

from test_tappa2 import _build, _straight_route


def _bld(fr, x, y, i, kind="yes"):
    g = box(x - 5, y - 4, x + 5, y + 4)
    ll = shapely.transform(g, lambda c: fr.local_array_to_lonlat(c))
    return SimpleNamespace(id=f"b{i}", geom=ll, kind=kind, height=None, levels=None, source="osm")


def test_select_context():
    fr = LocalFrame(13.77, 37.575)
    road = shapely.LineString([(-2000, 0), (2000, 0)]).buffer(4)
    bs = []
    bs += [_bld(fr, x, 20, len(bs)) for x in range(-200, 200, 40)]                # lungo la strada
    bs += [_bld(fr, 800 + (k % 5) * 20, 600 + (k // 5) * 20, len(bs)) for k in range(20)]   # paese lontano
    bs += [_bld(fr, -900, 700, len(bs)), _bld(fr, 300, -900, len(bs) + 1)]       # casolari isolati lontani
    bs += [_bld(fr, -600, -800, len(bs), kind="church")]                         # chiesa isolata
    for i, b in enumerate(bs):
        b.id = f"b{i}"
    kept, st = edifici.select_context(bs, fr, road)
    ids = {b.id for b in kept}
    assert st == {"vicini": 10, "paesi": 21, "tolti": 2}
    assert all(f"b{i}" in ids for i in range(10))
    assert "b30" not in ids and "b31" not in ids and "b32" in ids
    # sfondo (nessuna strada): restano solo i paesi
    kept2, st2 = edifici.select_context(bs, fr, None)
    assert st2["tolti"] == 12 and len(kept2) == 21          # la fila rada (una casa ogni 40 m) non è un paese


def _parts_ok(parts):
    for q in parts:
        a, b, c = q.pos[q.tris[:, 0]], q.pos[q.tris[:, 1]], q.pos[q.tris[:, 2]]
        cr = np.cross(b - a, c - a)
        vn = q.nrm[q.tris].sum(axis=1)
        assert ((cr * vn).sum(axis=1) >= -1e-9).all(), q.material
        if q.material in ("scacchi", "linea_partenza") and q.nrm[:, 2].min() > 0.99:
            assert (cr[:, 2] > 0).all()          # la vernice guarda in su


def test_start_finish_point_to_point(tmp_path):
    net, drive, g = _build(_straight_route(), False)
    lay = oggetti.build_layout(drive, point_to_point=True)
    parts = traguardo.build(lay, drive, net, g)
    mats = {p.material for p in parts}
    assert {"linea_partenza", "scacchi", "portale", "striscione_partenza", "striscione_arrivo"} <= mats
    assert any(p.collide for p in parts if p.material == "portale")          # pali solidi
    _parts_ok(parts)
    # la vernice è appena sopra l'asfalto, sulla linea di partenza
    line = next(p for p in parts if p.material == "linea_partenza")
    zr = net.height(line.pos[:, :2])
    assert np.allclose(line.pos[:, 2] - zr, traguardo.LIFT, atol=0.02)
    c, _, _ = oggetti._at(drive.xy, drive.z, drive.tangent, lay.start_s, False)
    assert np.hypot(*(line.pos[:, :2].mean(axis=0) - c)) < 0.5
    # i pali stanno fuori dalla strada e dalla banchina
    for p in parts:
        if p.material == "portale" and p.collide:
            assert not net.shoulder.buffer(0.2).intersects(shapely.MultiPoint(p.pos[:, :2]))
    k, _ = pista.build_kn5(g, lay, groups={"arredo": parts})
    f = tmp_path / "t.kn5"
    kn5.write(f, k)
    qk = controlli.check_kn5(f, point_to_point=True)
    assert qk["ok"], qk["problemi"]
    tex = {t.name for t in k.textures}
    assert {"scacchi.dds", "striscione_partenza.dds", "striscione_arrivo.dds"} <= tex


def test_start_finish_loop():
    net, drive, g = _build(_straight_route(closed=True), True)
    lay = oggetti.build_layout(drive, point_to_point=False)
    parts = traguardo.build(lay, drive, net, g)
    mats = {p.material for p in parts}
    assert "striscione_giro" in mats and "scacchi" in mats and "linea_partenza" not in mats
    _parts_ok(parts)


def test_csp_wet_lines_include_start_paint():
    txt = pista.csp_config(["asfalto", "segnaletica", "scacchi", "linea_partenza"])
    assert "LINES_MATERIALS = segnaletica, linea_partenza, scacchi" in txt


def test_side_roads_make_real_junctions():
    """Percorso dritto con una strada laterale a T e un incrocio a croce: le laterali entrano nella
    rete per i primi 50 m e si collegano al percorso (incroci veri), il terreno resta senza buchi."""
    from geo.percorso import RoadGraph, side_stubs
    from pipeline.fonti.osm import Way
    from test_tappa2 import _FlatDem, _Frame
    from mesh import strada, terreno
    fr = LocalFrame(13.77, 37.575)

    def way(i, xy, hw="tertiary"):
        xy = np.asarray(xy, float)
        return Way(i, {"highway": hw}, np.array([1000 * i + k for k in range(len(xy))]) if i != 1 else
                   np.array([10, 11, 12, 13, 14]), fr.local_array_to_lonlat(xy))
    main = Way(1, {"highway": "secondary"}, np.array([10, 11, 12, 13, 14]),
               fr.local_array_to_lonlat(np.array([[-300, 0], [-100, 0], [0, 0], [150, 0], [300, 0]], float)))
    tee = Way(2, {"highway": "residential"}, np.array([11, 21, 22]),
              fr.local_array_to_lonlat(np.array([[-100, 0], [-100, 40], [-100, 120]], float)))
    cross = Way(3, {"highway": "unclassified"}, np.array([31, 13, 32]),
                fr.local_array_to_lonlat(np.array([[150, -90], [150, 0], [150, 90]], float)))
    g = RoadGraph([main, tee, cross], fr)
    r = g.route([tuple(fr.local_array_to_lonlat(np.array([[-290.0, 0.0]]))[0]),
                 tuple(fr.local_array_to_lonlat(np.array([[290.0, 0.0]]))[0])], loop=False)
    st = side_stubs(g, r.xy, False)
    assert len(st) == 3                                         # T (1 ramo) + croce (2 rami)
    for xy, _ in st:
        assert abs(np.sum(np.hypot(*np.diff(xy, axis=0).T)) - 50.0) < 0.5
        assert abs(xy[0, 1]) < 0.05                             # partono dall'asse del percorso
    net, drive = strada.network_from_route(r.xy, r.point_ways, g.ways, False, stubs=st)
    assert len(net.lines) >= 4
    real = [v for v in net.junctions.values() if net._is_real_junction(v)]
    assert len(real) >= 2                                       # due incroci veri
    dem = _FlatDem()
    net.solve_profile(strada.sample_dem(net, dem, _Frame))
    net.build_polygons()
    drive.finish(net)
    gr = terreno.build_ground(net, dem, _Frame, margin=100, near_step=5.0)
    q = controlli.check_ground(gr, net)
    assert q["ok"], q["problemi"]
    assert abs(drive.xy[:, 1]).max() < 0.5                      # la linea di guida resta sul percorso


def test_lamps_only_in_town():
    from mesh import arredo
    net, drive, g = _build(_straight_route(), False)
    houses = [(box(x, 8, x + 10, 18), 0.0, 0.0) for x in range(-400, -100, 15)]   # paese solo a ovest
    parts, st = arredo.build(net, g, buildings_fp=houses)
    assert 6 <= st.lampioni <= 12                       # ~300 m di paese, uno ogni 30 m
    _parts_ok(parts)
    lamp = np.vstack([p.pos for p in parts if p.material == "lampione"])
    assert lamp[:, 0].max() < -50                       # nessun lampione in aperta campagna
    road = net.polygon
    assert not road.intersects(shapely.MultiPoint(lamp[lamp[:, 2] < 2 + lamp[:, 2].min(), :2]))   # palo fuori strada


def test_float32_slivers_removed_from_ground():
    from mesh.terreno import TERRAIN, Ground
    xy = np.array([[2600.0, 2600.0], [2610.0, 2600.0], [2600.0, 2610.0],
                   [2600.0, 2600.0001], [2600.0002, 2600.00015]])   # triangolino di 1e-8 m² a 2,6 km
    z = np.array([800.0, 800.0, 800.0, 800.0, 800.0])
    tris = np.array([[0, 1, 2], [0, 4, 3]])
    g = Ground(xy, z, tris, np.full(2, TERRAIN, np.int8), (2590.0, 2590.0, 2620.0, 2620.0))
    st = pista.MeshStats()
    nodes = pista.ground_meshes(g, pista._Registry(None), st)
    n_tri = sum(len(n.indices) // 3 for n in nodes)
    assert n_tri == 1 and st.slivers == 1
    for n in nodes:
        p = n.vertices["pos"].astype(np.float64)
        t = n.indices.reshape(-1, 3).astype(np.int64)
        cr = np.cross(p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]])
        assert (cr[:, 1] > 0).all()


def test_steep_oblique_side_road_has_no_step():
    """Come a Tunarrano: principale al 16%, laterale al 6% che entra di sbieco. Prima: gradino di 14 cm."""
    from geo.percorso import RoadGraph, side_stubs
    from pipeline.fonti.osm import Way
    from mesh import strada, terreno
    from test_tappa2 import _Frame
    fr = LocalFrame(13.77, 37.575)

    class SteepDem:
        class grid:
            x0, y1, res, width, height = -2000.0, 2000.0, 10.0, 400, 400

        def sample(self, e, n):
            e, n = np.asarray(e, float), np.asarray(n, float)
            return 800.0 - 0.16 * e + 0.06 * np.maximum(n, 0) * 3 + 0.0 * n

    main = Way(1, {"highway": "secondary"}, np.array([10, 11, 12]),
               fr.local_array_to_lonlat(np.array([[-200, 0], [0, 0], [200, 0]], float)))
    side = Way(2, {"highway": "residential"}, np.array([11, 21]),
               fr.local_array_to_lonlat(np.array([[0, 0], [60, 60]], float)))       # 45°, in salita
    g = RoadGraph([main, side], fr)
    r = g.route([tuple(fr.local_array_to_lonlat(np.array([[-190.0, 0.0]]))[0]),
                 tuple(fr.local_array_to_lonlat(np.array([[190.0, 0.0]]))[0])], loop=False)
    st = side_stubs(g, r.xy, False)
    net, drive = strada.network_from_route(r.xy, r.point_ways, g.ways, False, stubs=st)
    dem = SteepDem()
    z_main_before = None
    net.solve_profile(strada.sample_dem(net, dem, _Frame), wavelength=30.0, design=100.0)
    net.build_polygons()
    drive.finish(net)
    gr = terreno.build_ground(net, dem, _Frame, margin=80, near_step=3.0)
    q = controlli.check_ground(gr, net)
    assert q["ok"], q["problemi"]
    assert q["gradino_max_cm"] < 1.0, q["gradino_posizione"]          # sul tracciato (le laterali sono chiuse)
    # la principale resta una livelletta: la laterale non la piega
    main_k = next(k for k, ln in enumerate(net.lines) if ln.name != "laterale")
    o, n = net.offsets[main_k], len(net.lines[main_k].xy)
    zz = net.z[o:o + n]
    assert np.abs(np.diff(zz, 2)).max() < 0.01


def test_route_follows_points_in_order():
    """Fra due punti consecutivi la strada più breve; un punto messo su un'altra strada obbliga il tracciato
    a passare di lì (è l'utente a decidere, spostando i punti)."""
    from geo.percorso import RoadGraph
    from pipeline.fonti.osm import Way
    fr = LocalFrame(13.77, 37.575)

    def W(i, tags, ids, xy):
        return Way(i, tags, np.array(ids), fr.local_array_to_lonlat(np.array(xy, float)))
    sp = W(1, {"highway": "tertiary", "surface": "asphalt"}, [1, 2, 3], [[0, 0], [500, 500], [1000, 0]])
    track = W(2, {"highway": "track"}, [1, 4, 3], [[0, 0], [500, 0], [1000, 0]])
    g = RoadGraph([sp, track], fr, include_extra=True)
    ll = lambda x, y: tuple(fr.local_array_to_lonlat(np.array([[x, y]], float))[0])   # noqa: E731
    r = g.route([ll(0, 0), ll(1000, 0)], loop=False)
    assert abs(r.length_m - 1000.0) < 1.0                            # più breve: il viottolo
    r2 = g.route([ll(0, 0), ll(500, 500), ll(1000, 0)], loop=False)  # punto sulla provinciale
    assert abs(r2.length_m - 2 * np.hypot(500, 500)) < 1.0
    assert set(int(w) for w in r2.point_ways[1:]) == {1}
    r3 = g.route([ll(0, 0), ll(400, 380)], loop=False)               # punto a metà strada: finisce lì
    assert abs(r3.length_m - np.hypot(390, 390)) < 15.0


def test_user_chosen_segments_are_followed_exactly():
    """I tratti scelti dall'utente vengono seguiti alla lettera, anche se esiste una strada più corta."""
    import pytest
    from geo.percorso import RoadGraph, RouteError
    from pipeline.fonti.osm import Way
    fr = LocalFrame(13.77, 37.575)

    def W(i, tags, ids, xy):
        return Way(i, tags, np.array(ids), fr.local_array_to_lonlat(np.array(xy, float)))
    sp = W(1, {"highway": "tertiary", "name": "SP 25"}, [1, 2, 3], [[0, 0], [500, 500], [1000, 0]])
    track = W(2, {"highway": "track"}, [1, 4, 3], [[0, 0], [500, 0], [1000, 0]])
    side = W(3, {"highway": "residential"}, [2, 5], [[500, 500], [500, 800]])
    g = RoadGraph([sp, track, side], fr, include_extra=True)
    ll = lambda x, y: fr.local_array_to_lonlat(np.array([[x, y]], float))[0]   # noqa: E731
    a, b = ll(-50, -50), ll(1050, 850)
    segs = g.segments((a[0], a[1], b[0], b[1]))
    tipi = sorted((s["tipo"], len(s["nodi"])) for s in segs)
    # SP spezzata all'incrocio con la laterale: 1-2 e 2-3; viottolo 1-4-3; laterale 2-5
    assert tipi == [("residential", 2), ("tertiary", 2), ("tertiary", 2), ("track", 3)]
    assert all(len(s["coordinate"]) == len(s["nodi"]) for s in segs)
    # l'utente sceglie il viottolo (più corto) o la provinciale (più lunga): si segue quello scelto
    r = g.route_from_nodes([1, 4, 3], loop=False)
    assert abs(r.length_m - 1000.0) < 0.5 and set(r.point_ways.tolist()) == {2}
    r = g.route_from_nodes([1, 2, 3], loop=False)
    assert abs(r.length_m - 2 * np.hypot(500, 500)) < 0.5
    # anello scelto a mano: provinciale all'andata, viottolo al ritorno
    r = g.route_from_nodes([1, 2, 3, 4, 1], loop=True)
    assert r.closed and abs(r.length_m - (2 * np.hypot(500, 500) + 1000.0)) < 0.5
    with pytest.raises(RouteError):
        g.route_from_nodes([1, 5], loop=False)                  # non collegati
    with pytest.raises(RouteError):
        g.route_from_nodes([1, 2, 3], loop=True)                # anello non chiuso
    from pipeline.progetto import Richiesta
    req = Richiesta.from_dict({"nome": "x", "punti": [[1, 2], [3, 4]], "nodi": [1, 2, 3]})
    assert req.nodi == [1, 2, 3]


def test_road_line_skips_folded_pieces_in_tight_hairpin():
    from mesh import arredo
    from mesh.edifici import Acc

    class FlatNet:
        def height(self, pts):
            return np.zeros(len(pts))
    t = np.linspace(0, np.pi, 30)
    xy = np.column_stack([2.0 * np.cos(t), 2.0 * np.sin(t)])          # tornante di raggio 2 m
    tan = np.gradient(xy, axis=0)
    tan /= np.linalg.norm(tan, axis=1, keepdims=True)
    nrm = np.column_stack([-tan[:, 1], tan[:, 0]])                    # sinistra = verso il centro
    acc = Acc()
    arredo._strip(acc, "segnaletica", FlatNet(), xy, nrm, np.full(len(xy), 2.5), arredo.LINE_W, np.ones(len(xy), bool))
    assert "segnaletica" not in acc.data or all(
        (np.cross(p[t_[:, 1]] - p[t_[:, 0]], p[t_[:, 2]] - p[t_[:, 0]])[:, 2] > 0).all()
        for p, _, _, t_ in acc.data["segnaletica"])
    acc2 = Acc()                                                       # lato esterno: striscia intera
    arredo._strip(acc2, "segnaletica", FlatNet(), xy, nrm, np.full(len(xy), -2.5), arredo.LINE_W, np.ones(len(xy), bool))
    assert len(acc2.data["segnaletica"]) == len(xy) - 1


def test_height_fallback_when_matplotlib_refuses_mesh(monkeypatch):
    from mesh.terreno import TERRAIN, Ground
    xy = np.array([[0, 0], [10, 0], [10, 10], [0, 10]], float)
    g = Ground(xy, np.array([0.0, 10.0, 20.0, 10.0]), np.array([[0, 1, 2], [0, 2, 3]]),
               np.full(2, TERRAIN, np.int8), (0, 0, 10, 10))
    import matplotlib.tri as mtri

    def boom(*a, **k):
        raise RuntimeError("Triangulation is invalid")
    monkeypatch.setattr(mtri, "LinearTriInterpolator", boom)
    z = g.height_at(np.array([[5.0, 2.0], [2.0, 8.0], [50.0, 50.0]]))
    assert np.allclose(z[:2], [7.0, 10.0]) and z[2] == 20.0          # fuori: vertice più vicino


def test_side_road_barriers_and_no_guardrail_on_main_road():
    from geo.percorso import RoadGraph, side_stubs
    from pipeline.fonti.osm import Way
    from mesh import arredo, strada, terreno
    from test_tappa2 import _FlatDem, _Frame
    fr = LocalFrame(13.77, 37.575)
    main = Way(1, {"highway": "secondary"}, np.array([10, 11, 12]),
               fr.local_array_to_lonlat(np.array([[-200, 0], [0, 0], [200, 0]], float)))
    # laterale con guardrail su tutta la lunghezza (segnata come ponte): prima arrivava sul tracciato
    side = Way(2, {"highway": "residential", "bridge": "yes"}, np.array([11, 21]),
               fr.local_array_to_lonlat(np.array([[0, 0], [40, 60]], float)))
    g = RoadGraph([main, side], fr)
    ll = lambda x, y: tuple(fr.local_array_to_lonlat(np.array([[x, y]], float))[0])   # noqa: E731
    r = g.route([ll(-190, 0), ll(190, 0)], loop=False)
    st = side_stubs(g, r.xy, False)
    net, drive = strada.network_from_route(r.xy, r.point_ways, g.ways, False, stubs=st)
    dem = _FlatDem()
    net.solve_profile(strada.sample_dem(net, dem, _Frame))
    net.build_polygons()
    drive.finish(net)
    gr = terreno.build_ground(net, dem, _Frame, margin=80, near_step=5.0)
    parts, ast = arredo.build(net, gr)
    main_k = next(k for k, ln in enumerate(net.lines) if ln.name != "laterale")
    ml = net.lines[main_k]
    main_area = shapely.LineString(ml.xy).buffer(float(ml.width.max()) / 2 + 1.0)
    gr_pts = np.vstack([p.pos[:, :2] for p in parts if p.material in ("guardrail", "paletto_guardrail")])
    stub_k = next(k for k, ln in enumerate(net.lines) if ln.name == "laterale")
    near_stub = shapely.LineString(net.lines[stub_k].xy).buffer(6.0)
    stub_gr = gr_pts[shapely.contains_xy(near_stub, gr_pts[:, 0], gr_pts[:, 1])]
    assert len(stub_gr)                                               # la laterale ha il suo guardrail…
    assert not shapely.contains_xy(main_area, stub_gr[:, 0], stub_gr[:, 1]).any()   # …ma non sul tracciato
    assert ast.barriere >= 2
    bar = [p for p in parts if p.material.startswith("barriera_")]
    assert {p.material for p in bar} == {"barriera_rossa", "barriera_bianca"} and all(p.collide for p in bar)
    bp = np.vstack([p.pos[:, :2] for p in bar])
    assert not shapely.contains_xy(main_area, bp[:, 0], bp[:, 1]).any()   # fuori dal tracciato
    assert shapely.contains_xy(net.lines[stub_k] and shapely.LineString(net.lines[stub_k].xy).buffer(
        float(net.lines[stub_k].width.max()) / 2 + 1.5), bp[:, 0], bp[:, 1]).all()   # di traverso alla laterale


def test_barrier_edits_remove_and_add():
    """Editor: una fila automatica tolta sparisce (resta segnata come tolta), una fila aggiunta compare."""
    from geo.percorso import RoadGraph, side_stubs
    from pipeline.fonti.osm import Way
    from mesh import arredo, strada, terreno
    from test_tappa2 import _FlatDem, _Frame
    fr = LocalFrame(13.77, 37.575)
    main = Way(1, {"highway": "secondary"}, np.array([10, 11, 12]),
               fr.local_array_to_lonlat(np.array([[-200, 0], [0, 0], [200, 0]], float)))
    side = Way(2, {"highway": "residential"}, np.array([11, 21]),
               fr.local_array_to_lonlat(np.array([[0, 0], [40, 60]], float)))
    g = RoadGraph([main, side], fr)
    ll = lambda x, y: tuple(fr.local_array_to_lonlat(np.array([[x, y]], float))[0])   # noqa: E731
    r = g.route([ll(-190, 0), ll(190, 0)], loop=False)
    net, drive = strada.network_from_route(r.xy, r.point_ways, g.ways, False, stubs=side_stubs(g, r.xy, False))
    dem = _FlatDem()
    net.solve_profile(strada.sample_dem(net, dem, _Frame))
    net.build_polygons()
    drive.finish(net)
    gr = terreno.build_ground(net, dem, _Frame, margin=80, near_step=5.0)
    _, st0 = arredo.build(net, gr)
    auto = [q for q in st0.righe_barriere if q["auto"]]
    assert auto and not any(q["tolta"] for q in auto)
    mid = (np.array(auto[0]["a"]) + np.array(auto[0]["b"])) / 2
    parts, st1 = arredo.build(net, gr, removed_barriers=mid[None] + 1.0,
                              added_barriers=[(-50.0, 20.0, -44.0, 20.0)])
    assert [q["tolta"] for q in st1.righe_barriere if q["auto"]][0]
    added = [q for q in st1.righe_barriere if not q["auto"]]
    assert len(added) == 1 and added[0]["a"] == (-50.0, 20.0)
    bp = np.vstack([p.pos for p in parts if p.material.startswith("barriera_")])
    assert not (np.hypot(*(bp[:, :2] - mid).T) < 2.5).any()                        # tolta davvero
    near_new = bp[(np.abs(bp[:, 1] - 20) < 1) & (bp[:, 0] > -50.5) & (bp[:, 0] < -43.5)]
    assert len(near_new) and np.isfinite(near_new[:, 2]).all()                      # aggiunta, sul terreno
    assert st1.barriere == st0.barriere - _blocks(auto[0]) + 5                    # 6 m = 5 elementi


def _blocks(row):
    import math
    from mesh.arredo import BARRIER_LEN
    return max(2, math.ceil(math.hypot(row["b"][0] - row["a"][0], row["b"][1] - row["a"][1]) / BARRIER_LEN))
