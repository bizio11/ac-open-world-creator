import numpy as np
import pytest

from export import kn5, texture
from mesh import oggetti, strada, terreno
from qa import controlli


def test_dds_header_and_mips():
    from io import BytesIO

    from PIL import Image
    d = texture.dds_bytes(texture.asphalt(64))
    assert d[:4] == b"DDS " and len(d) > 128
    im = Image.open(BytesIO(d))
    im.load()
    assert im.size == (64, 64)
    # 64x64 + 32x32 + ... + 1x1 pixel a 4 byte
    assert len(d) == 128 + 4 * sum((64 >> k) ** 2 for k in range(7))


def test_kn5_roundtrip(tmp_path):
    v = np.zeros(3, dtype=kn5.VERTEX_DTYPE)
    v["pos"] = [[0, 0, 0], [1, 0, 0], [0, 0, -1]]
    v["normal"] = (0, 1, 0)
    root = kn5.Node("root", 1, matrix=np.eye(4), children=[
        kn5.Node("1ROAD_0", 2, vertices=v, indices=np.array([0, 2, 1], np.uint16), material=0),
        kn5.Node("AC_START_0", 1, matrix=np.eye(4)),
    ])
    m = kn5.Material("asfalto", "ksPerPixel", {"ksAmbient": 0.4, "ksEmissive": (0.0, 0.0, 0.0)},
                     {"txDiffuse": "a.dds"})
    f = tmp_path / "t.kn5"
    kn5.write(f, kn5.Kn5(root, [kn5.Texture("a.dds", b"DDS 1234")], [m]))
    k = kn5.read(f, load_textures=True)
    names = [n.name for n in k.nodes()]
    assert names == ["root", "1ROAD_0", "AC_START_0"]
    assert k.textures[0].data == b"DDS 1234"
    assert k.materials[0].maps == {"txDiffuse": "a.dds"}
    assert abs(k.materials[0].props["ksAmbient"] - 0.4) < 1e-6
    mesh = k.nodes()[1]
    assert mesh.indices.tolist() == [0, 2, 1]
    # rilettura -> riscrittura identica
    f2 = tmp_path / "t2.kn5"
    k.materials[0].props["ksEmissive"] = (0.0, 0.0, 0.0)
    kn5.write(f2, k)
    assert f.read_bytes() == f2.read_bytes()


def test_kn5_rejects_too_many_vertices(tmp_path):
    v = np.zeros(70000, dtype=kn5.VERTEX_DTYPE)
    root = kn5.Node("root", 1, children=[kn5.Node("big", 2, vertices=v, indices=np.zeros(3, np.uint16))])
    with pytest.raises(ValueError):
        kn5.write(tmp_path / "x.kn5", kn5.Kn5(root))


def test_start_matrix_conventions():
    # partenza verso nord: in AC "avanti" (+Z della matrice) = -Z del mondo, X della matrice = sinistra (ovest)
    o = oggetti.AcObject("AC_START_0", np.array([10.0, 20.0, 100.0]), np.array([0.0, 1.0]))
    m = oggetti.matrix(o)
    assert np.allclose(m[2, :3], [0, 0, -1]) and np.allclose(m[1, :3], [0, 1, 0])
    assert np.allclose(m[0, :3], [-1, 0, 0])
    assert abs(np.linalg.det(m[:3, :3]) - 1) < 1e-9
    assert np.allclose(m[3, :3], [10.0, 100.0, -20.0])


class _FlatDem:
    """DEM finto: piano inclinato del 5% verso est, su una griglia ampia."""
    class grid:
        x0, y1, res, width, height = -2000.0, 2000.0, 10.0, 400, 400

    def sample(self, e, n):
        return 500.0 + 0.05 * np.asarray(e)


class _Frame:
    e0 = 0.0
    n0 = 0.0


def _straight_route(closed=False):
    if closed:
        t = np.linspace(0, 2 * np.pi, 120, endpoint=False)
        return np.column_stack([300 * np.cos(t), 200 * np.sin(t)])
    return np.column_stack([np.linspace(-400, 400, 81), np.zeros(81)])


def _build(xy, closed):
    net, drive = strada.network_from_route(xy, None, {}, closed)
    dem = _FlatDem()
    z = strada.sample_dem(net, dem, _Frame)
    net.solve_profile(z)
    net.build_polygons()
    drive.finish(net)
    g = terreno.build_ground(net, dem, _Frame, margin=100, near_step=5.0)
    return net, drive, g


def test_ground_has_no_holes_and_smooth_road():
    net, drive, g = _build(_straight_route(), False)
    q = controlli.check_ground(g, net)
    assert q["ok"], q["problemi"]
    assert q["gradino_max_cm"] < 0.5
    assert abs(q["pendenza_max_pct_10m"] - 5.0) < 0.5   # la strada segue la pendenza del 5%
    lay = oggetti.build_layout(drive, point_to_point=True)
    names = {o.name for o in lay.objects}
    assert {"AC_AB_START_L", "AC_AB_FINISH_R", "AC_START_0", "AC_PIT_0", "AC_TIME_0_L"} <= names


def test_loop_layout_and_kn5(tmp_path):
    from export import pista
    net, drive, g = _build(_straight_route(closed=True), True)
    lay = oggetti.build_layout(drive, point_to_point=False)
    starts = [o for o in lay.objects if o.name.startswith("AC_START_")]
    assert len(starts) == 10
    k, st = pista.build_kn5(g, lay)
    f = tmp_path / "loop.kn5"
    kn5.write(f, k)
    q = controlli.check_kn5(f, point_to_point=False)
    assert q["ok"], q["problemi"]
    assert q["mesh"] == st.meshes


def test_extra_width_keeps_axis():
    # una curva a 90°: l'allargamento cambia la larghezza ma non l'asse smussato
    xy = np.vstack([np.column_stack([np.linspace(0, 100, 11), np.zeros(11)]),
                    np.column_stack([np.full(10, 100.0), np.linspace(10, 100, 10)])])
    n0, d0 = strada.network_from_route(xy, None, {}, closed=False)
    n2, d2 = strada.network_from_route(xy, None, {}, closed=False, extra_width=2.0)
    assert np.allclose(n0.xy, n2.xy) and np.allclose(d0.xy, d2.xy)
    assert np.allclose(n2.width, n0.width + 2.0)
    n2.build_polygons()
    n0.build_polygons()
    assert n2.polygon.area > n0.polygon.area + 1.9 * 190


def test_request_width_option():
    from pipeline.progetto import Richiesta
    r = Richiesta(punti=[[37.5, 13.7], [37.51, 13.71]], allarga=1)
    r.validate()
    assert r.allarga == 1.0
    with pytest.raises(ValueError):
        Richiesta(punti=[[37.5, 13.7], [37.51, 13.71]], allarga=5).validate()


def test_dem_levels_sicily():
    from pipeline.fonti import dem
    res, chain = dem.chain_for("normale", (13.75, 37.57, 13.78, 37.58))   # Mussomeli
    assert res == 5.0 and chain[0][0] is dem.SITR
    res, chain = dem.chain_for("normale", (12.45, 41.88, 12.52, 41.92))   # Roma
    assert res == 10.0 and chain[0][0] is dem.TINITALY


def test_route_network_merges_repeated_streets():
    # andata e ritorno sulla stessa strada lungo 300 m + chiusura: la strada deve esistere una volta sola
    a = np.column_stack([np.linspace(0, 300, 31), np.zeros(31)])
    b = np.column_stack([np.full(10, 300.0), np.linspace(10, 100, 10)])
    xy = np.vstack([a, b, b[::-1][1:], a[::-1][1:]])
    net, drive = strada.network_from_route(xy, None, {}, closed=False)
    total = sum((len(ln.xy) - 1) * strada.STEP for ln in net.lines)
    assert total < 450  # 300 + 100 (non il doppio)
