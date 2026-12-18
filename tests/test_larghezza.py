import numpy as np

from export import tex_scena
from mesh import larghezza
from mesh.strada import RoadLine


def _line(n=200):
    xy = np.column_stack([np.arange(n) * 2.0, np.zeros(n)])
    return RoadLine(xy, np.full(n, 6.5), np.zeros(n, bool), False)


def test_walls_narrow_only_between_houses():
    ln = _line()
    # case a 2,5 m dall'asse su entrambi i lati fra x = 150 e x = 250
    res, B = 0.5, (-20.0, -20.0, 420.0, 20.0)
    H, W = int(40 / res), int(440 / res)
    img = np.zeros((H, W), bool)
    xs = (np.arange(W) + 0.5) * res + B[0]
    ys = B[3] - (np.arange(H) + 0.5) * res
    X, Y = np.meshgrid(xs, ys)
    img[(X > 150) & (X < 250) & (np.abs(Y) > 2.5)] = True
    st = larghezza.narrow([ln], larghezza.Raster(img, B, res), None)
    mid = ln.width[100]                       # x = 200
    assert 4.0 <= mid <= 5.0                # 5 m fra le facciate meno 30 cm per lato
    assert abs(ln.width[10] - 6.5) < 1e-6 and abs(ln.width[190] - 6.5) < 1e-6
    assert st.km_edifici > 0.05


def test_lateral_lines_untouched():
    ln = _line()
    ln.name = "laterale"
    img = np.ones((80, 880), bool)
    larghezza.narrow([ln], larghezza.Raster(img, (-20.0, -20.0, 420.0, 20.0), 0.5), None)
    assert np.allclose(ln.width, 6.5)


def test_scene_textures():
    a = tex_scena.atlas()
    assert a.shape == (256, 256, 4)
    u, v = tex_scena.uv("arancio")
    assert 0 < u < 1 and 0 < v < 1
    b = tex_scena.crowd_barrier()
    assert b[..., 3].min() == 0 and b[..., 3].max() == 255
    assert tex_scena.clock().shape[2] == 4
