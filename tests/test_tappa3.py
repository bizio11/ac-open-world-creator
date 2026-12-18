import numpy as np
import shapely

from export import kn5, pista
from geo.proiezione import LocalFrame
from mesh import edifici, oggetti, strada, terreno
from pipeline.fonti import copertura
from pipeline.fonti.edifici import Building
from qa import controlli

from test_tappa2 import _build, _straight_route

FRAME = LocalFrame(13.77, 37.575)


def ed_parapet():
    return edifici.PARAPET


def _lonlat_poly(xy):
    return shapely.Polygon(FRAME.local_array_to_lonlat(np.asarray(xy, float)))


def test_height_estimates():
    rng = np.random.default_rng(0)
    h, n, real = edifici.estimate_height("yes", 100, None, 3, rng)
    assert real and n == 3 and abs(h - (3 * edifici.FLOOR + edifici.PARAPET)) < 1e-9
    h, n, real = edifici.estimate_height("yes", 100, 7.5, None, rng)
    assert real and h == 7.5
    h, _, real = edifici.estimate_height("church", 300, None, None, rng)
    assert not real and h > 10
    h, n, _ = edifici.estimate_height("yes", 15, None, None, rng)
    assert n == 1 and h == 3.0


def test_buildings_clipped_and_oriented(tmp_path):
    net, drive, g = _build(_straight_route(), False)   # strada lungo l'asse x, terreno inclinato del 5%
    blds = [
        Building("a", _lonlat_poly([(0, 6), (20, 6), (20, 18), (0, 18)]), "osm", "house"),     # vicino
        Building("b", _lonlat_poly([(40, -2), (55, -2), (55, 10), (40, 10)]), "osm", "yes"),  # tocca la strada
        Building("c", _lonlat_poly([(100, -3), (104, -3), (104, 3), (100, 3)]), "osm", "yes"),  # sulla strada
    ]
    parts, st = edifici.build(blds, FRAME, g, net)
    assert st.count == 2 and st.dropped == 1 and st.clipped == 1
    q = controlli.check_buildings(st.footprints, net)
    assert q["ok"], q["problemi"]
    for p, zt, zb in st.footprints:
        zg = g.height_at(np.asarray(p.exterior.coords))
        assert zb < zg.min() and zt > zg.max() + 2.5   # muri dentro il terreno, tetto sopra
    facades = [p for p in parts if p.material.startswith("facciata_")]
    assert facades and all(p.collide for p in facades)
    # le facce delle facciate guardano fuori dalla sagoma (verticali e con normale verso l'esterno)
    fps = [fp for fp, _, _ in st.footprints]
    for p in facades:
        fp = min(fps, key=lambda f: f.centroid.distance(shapely.Point(p.center)))
        c = np.asarray(fp.centroid.coords[0])
        a, b, cc = p.pos[p.tris[:, 0]], p.pos[p.tris[:, 1]], p.pos[p.tris[:, 2]]
        fn = np.cross(b - a, cc - a)[:, :2]
        mid = (a + b + cc)[:, :2] / 3
        vert = np.linalg.norm(fn, axis=1) > 1e-6
        # escluso il parapetto della terrazza, che giustamente guarda verso l'interno
        below = np.minimum.reduce([a[:, 2], b[:, 2], cc[:, 2]]) < p.pos[:, 2].max() - ed_parapet() - 0.01
        assert ((mid - c) * fn)[vert & below].sum(axis=1).min() > -1e-6
    lay = oggetti.build_layout(drive, point_to_point=True)
    k, _ = pista.build_kn5(g, lay, parts)
    f = tmp_path / "e.kn5"
    kn5.write(f, k)
    qk = controlli.check_kn5(f, point_to_point=True)
    assert qk["ok"], qk["problemi"]
    names = {n.name for n in k.nodes()}
    assert any(nm.startswith("1WALL_facciata") for nm in names)
    assert any(nm.startswith(("coppi", "terrazza")) for nm in names)
    assert len(k.textures) == len({t for m in k.materials for t in m.maps.values()})   # solo texture usate


def test_roofs_and_furniture(tmp_path):
    from mesh import alberi, arredo, edifici as ed
    # tetto a padiglione su un rettangolo: tutte le falde guardano in su
    acc = ed.Acc()
    rect = shapely.Polygon([(0, 0), (12, 0), (12, 8), (0, 8)])
    ed._pitched_roof(acc, rect, 10.0, "padiglione", "facciata_beige")
    pos, nrm, uv, tris = acc.data["coppi"][0]
    allp = np.vstack([d[0] for d in acc.data["coppi"]])
    assert allp[:, 2].min() >= 9.8 and allp[:, 2].max() <= 10.0 + 0.3 * 4.35 + 1e-6
    for d in acc.data["coppi"]:
        a, b, c = d[0][d[3][:, 0]], d[0][d[3][:, 1]], d[0][d[3][:, 2]]
        assert (np.cross(b - a, c - a)[:, 2] > 0).all()
    # arredo: strisce sopra l'asfalto e guardrail su un rilevato
    from test_tappa2 import _FlatDem, _Frame
    from mesh import terreno as te
    net, drive = strada.network_from_route(_straight_route(), None, {}, False, extra_width=1.5)  # 6,5 m
    net.solve_profile(strada.sample_dem(net, _FlatDem(), _Frame))
    net.build_polygons()
    drive.finish(net)
    g = te.build_ground(net, _FlatDem(), _Frame, margin=100, near_step=5.0)
    g.z = g.z - 5.0 * (np.abs(g.xy[:, 1]) > 6)       # la strada è su un rilevato di 5 m
    parts, st = arredo.build(net, g)
    assert st.strisce_m > 1000 and st.guardrail_m > 500
    lay = oggetti.build_layout(drive, point_to_point=True)
    k, _ = pista.build_kn5(g, lay, groups={"arredo": parts})
    f = tmp_path / "a.kn5"
    kn5.write(f, k)
    qk = controlli.check_kn5(f, point_to_point=True)
    assert qk["ok"], qk["problemi"]
    assert any(n.name.startswith("1WALL_guardrail") for n in k.nodes())
    # alberi: mai sulla strada
    faces = [("alberi", shapely.box(-300, -60, 300, 60))]
    tp, ts = alberi.build(faces, g, net, [], shapely.box(-300, -60, 300, 60))
    assert ts["alberi"] > 100
    road = net.shoulder.buffer(2.9)
    for p in tp:
        trunk = p.pos.reshape(-1, 4, 3).mean(axis=1)[:, :2]     # centro di ogni piano = tronco
        assert not shapely.contains_xy(road, trunk[:, 0], trunk[:, 1]).any()


def test_dxt1_roundtrip():
    from io import BytesIO

    from PIL import Image

    from export import texture
    a = texture.asphalt(256)
    d = texture.dds_dxt1(a)
    im = Image.open(BytesIO(d))
    im.load()
    b = np.asarray(im.convert("RGB")).astype(float)
    assert im.size == (256, 256) and np.abs(b - a[..., :3]).mean() < 4
    assert len(d) < len(texture.dds_bytes(a)) / 6


def test_cover_vectorize_and_ground():
    # raster finto: metà ovest campi (40), metà est bosco (10), con una striscia larga un pixel e un pixel isolato
    H, W = 120, 160
    r = np.full((H, W), 40, np.uint8)
    r[:, 80:] = 10
    r[:, 40] = 30
    r[60, 20] = 50
    ll0 = FRAME.local_array_to_lonlat(np.array([[-700.0, -500.0]]))[0]
    ll1 = FRAME.local_array_to_lonlat(np.array([[700.0, 500.0]]))[0]
    bounds = (ll0[0], ll0[1], ll1[0], ll1[1])
    dom = shapely.box(-600, -400, 600, 400)
    faces, lines = copertura.vectorize(r, bounds, FRAME, dom)
    classes = {c for c, _ in faces}
    assert classes == {"campo", "alberi"}           # striscia e pixel isolato assorbiti
    assert abs(sum(f.area for _, f in faces) - dom.area) < 1.0
    ml = shapely.MultiLineString(lines)
    assert ml.is_simple or len(lines) == 1           # confini senza incroci
    net, drive, _ = _build(_straight_route(), False)
    from test_tappa2 import _FlatDem, _Frame
    g = terreno.build_ground(net, _FlatDem(), _Frame, margin=100, near_step=5.0, cover_lines=lines)
    ha = terreno.assign_cover(g, faces)
    assert set(ha) <= {"campo", "alberi"} and ha.get("alberi", 0) > 0
    q = controlli.check_ground(g, net)
    assert q["ok"], q["problemi"]
