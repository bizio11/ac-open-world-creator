"""Facciate dalle foto stradali: proiezione, raddrizzamento, scelta della foto, materiali nel kn5."""
from types import SimpleNamespace

import numpy as np
from scipy.spatial.transform import Rotation

from mesh import foto_facciate as ff

A, B, Z0, Z1 = np.array([0.0, 0.0]), np.array([12.0, 0.0]), 0.0, 8.0   # muro lungo x, guarda a sud (-y)


def _pattern(s, z):
    """Colore noto del muro in funzione della posizione (s 0-1 lungo il muro, z quota)."""
    t = (z - Z0) / (Z1 - Z0)
    return np.stack([s * 255, t * 255, 64 + 128 * ((np.floor(s * 6) + np.floor(t * 4)) % 2)], axis=-1)


def _synthetic_photo(cam: ff.Camera) -> np.ndarray:
    """Foto finta: per ogni pixel il raggio della macchina incontra il piano del muro (y = 0)."""
    v, u = np.mgrid[0:cam.h, 0:cam.w].astype(float)
    S = cam.focal * max(cam.w, cam.h)
    x, y = (u + 0.5 - cam.w / 2) / S, (v + 0.5 - cam.h / 2) / S
    d = np.stack([x, y, np.ones_like(x)], axis=-1) @ cam.R      # direzione nel mondo (R^T · d)
    t = -cam.C[1] / np.where(np.abs(d[..., 1]) < 1e-9, 1e-9, d[..., 1])
    P = cam.C + d * t[..., None]
    s = P[..., 0] / B[0]
    img = _pattern(s, P[..., 2])
    inside = (t > 0) & (s >= 0) & (s <= 1) & (P[..., 2] >= Z0) & (P[..., 2] <= Z1)
    img[~inside] = 90
    return np.clip(img, 0, 255).astype(np.uint8)


def _cam(C, heading, rotvec=False):
    R = ff.compass_matrix(heading)
    if rotvec:
        R = ff.rotation_matrix(Rotation.from_matrix(R).as_rotvec())
    return ff.Camera("c1", np.asarray(C, float), R, 0.55, 0.0, 0.0, 1024, 768, 1_700_000_000_000)


def test_rotation_matches_compass():
    for h in (0.0, 37.0, 90.0, 200.0, 333.0):
        R = ff.compass_matrix(h)
        assert np.allclose(ff.rotation_matrix(Rotation.from_matrix(R).as_rotvec()), R, atol=1e-9)
        assert abs(ff._heading(R) - h) < 1e-6
        # la macchina che guarda a nord vede davanti a sé un punto a nord
        uv, z = ff.Camera("x", np.zeros(3), R, 0.5, 0, 0, 100, 100, 0).project(
            np.array([[np.sin(np.radians(h)) * 10, np.cos(np.radians(h)) * 10, 0.0]]))
        assert z[0] > 9.9 and np.allclose(uv[0], [50, 50], atol=1e-6)


def test_rectified_wall_matches_reality():
    for rotvec in (False, True):
        cam = _cam((5.0, -11.0, 2.1), 15.0, rotvec)          # davanti al muro, un po' di sbieco
        img = _synthetic_photo(cam)
        prov = ff.FotoFacciate([cam], lambda f: img)
        r = prov.wall(A, B, Z0, Z1)          # anello antiorario: il muro da A a B guarda a sud (verso la macchina)
        assert r is not None
        mat, (u0, v0, u1, v1) = r
        assert mat == "foto_facciata_0"
        page = prov.textures()["foto_facciata_0.dds"]
        x0, y0 = int(round(u0 * ff.PAGE)), int(round(v0 * ff.PAGE))
        x1, y1 = int(round(u1 * ff.PAGE)), int(round(v1 * ff.PAGE))
        patch = page[y0:y1, x0:x1, :3].astype(float)
        H, W = patch.shape[:2]
        s = (np.arange(W) + 0.5) / W                         # da A a B
        z = Z1 - (np.arange(H) + 0.5) / H * (Z1 - Z0)
        S, Z = np.meshgrid(s, z)
        want = _pattern(S, Z)
        err = np.abs(patch - want)[4:-4, 4:-4]
        assert np.median(err) < 3.0 and err[..., :2].mean() < 6.0


def test_wall_rejected_when_camera_behind_or_far():
    img = np.zeros((768, 1024, 3), np.uint8)
    behind = _cam((6.0, 10.0, 2.1), 180.0)                  # dietro al muro
    far = _cam((6.0, -60.0, 2.1), 0.0)                      # troppo lontano
    side = _cam((40.0, -3.0, 2.1), 270.0)                   # quasi parallelo al muro
    for c in (behind, far, side):
        assert ff.FotoFacciate([c], lambda f: img).wall(A, B, Z0, Z1) is None


def test_make_camera_falls_back_to_compass():
    from geo.proiezione import LocalFrame
    fr = LocalFrame(13.77, 37.575)

    class Flat:
        def height_at(self, pts):
            return np.full(len(pts), 500.0)
    ll = fr.local_array_to_lonlat(np.array([[10.0, -5.0]]))[0]
    wrong = Rotation.from_matrix(ff.compass_matrix(120.0)).as_rotvec()        # rotazione incoerente
    f = SimpleNamespace(id="m1", lonlat=tuple(ll), compass=30.0, rotation=wrong, focal=0.6, k1=0.0, k2=0.0,
                        width=4000, height=3000, captured_at=1, on_foot=True)
    c = ff.make_camera(f, fr, Flat())
    assert np.allclose(c.C, [10.0, -5.0, 501.7], atol=0.05)
    assert abs(ff._heading(c.R) - 30.0) < 1e-6 and c.h == 1536


def test_house_uses_photo_facade_and_kn5_ok(tmp_path):
    from shapely.geometry import box as sbox
    from shapely.geometry.polygon import orient

    from export import kn5, pista
    from mesh import edifici, oggetti
    from qa import controlli
    from test_tappa2 import _build, _straight_route

    net, drive, g = _build(_straight_route(), False)
    p = orient(sbox(-6, 12, 6, 22), 1.0)                     # casa a nord della strada, muro sud verso la strada
    zc = float(g.height_at(np.array([[0.0, 0.0]]))[0])
    cam = ff.Camera("c", np.array([0.0, 0.0, zc + 2.1]), ff.compass_matrix(0.0), 0.5, 0, 0, 1024, 768, 1)
    img = np.full((768, 1024, 3), 150, np.uint8)
    prov = ff.FotoFacciate([cam], lambda f: img)
    parts, st = [], edifici.BuildStats()
    b = SimpleNamespace(kind="house", id="h1", height=None, levels=2, source="osm")
    edifici._house(parts, p, g, b, 7.0, 2, np.random.default_rng(3), True, False, st, foto=prov)
    mats = {q.material for q in parts}
    assert "foto_facciata_0" in mats and prov.walls >= 1
    assert any(q.collide for q in parts if q.material == "foto_facciata_0")
    lay = oggetti.build_layout(drive, point_to_point=True)
    k, _ = pista.build_kn5(g, lay, parts, extra_textures=prov.textures())
    f = tmp_path / "f.kn5"
    kn5.write(f, k)
    q = controlli.check_kn5(f, point_to_point=True)
    assert q["ok"], q["problemi"]
    assert "foto_facciata_0.dds" in {t.name for t in k.textures}


def test_mapillary_parse_and_search_cached(tmp_path, monkeypatch):
    import json

    from pipeline import cache
    from pipeline.fonti import mapillary as mp
    good = {"id": "111", "computed_geometry": {"type": "Point", "coordinates": [13.75, 37.58]},
            "computed_compass_angle": 92.5, "computed_rotation": [0.1, 0.2, 0.3], "camera_type": "perspective",
            "camera_parameters": [0.62, -0.05, 0.01], "width": 4000, "height": 3000, "is_pano": False,
            "captured_at": 1690000000000, "on_foot": False, "thumb_2048_url": "https://example.invalid/a.jpg"}
    pano = dict(good, id="222", is_pano=True, camera_type="spherical")
    f = mp._parse(good)
    assert f.id == "111" and f.focal == 0.62 and f.k1 == -0.05 and f.rotation.shape == (3,)
    assert mp._parse(pano) is None
    calls = []

    class Resp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"data": [good, pano]}

    class Sess:
        def get(self, url, params=None, headers=None, timeout=None):
            calls.append((params, headers))
            return Resp()
    monkeypatch.setattr(mp, "session", lambda: Sess())
    monkeypatch.setattr(mp, "cache_path", lambda *p: (tmp_path.joinpath(*p).parent.mkdir(parents=True, exist_ok=True)
                                                       or tmp_path.joinpath(*p)))
    out = mp.search((13.74, 37.57, 13.76, 37.58), "MLY|prova")
    assert [x.id for x in out] == ["111"]
    assert len(calls) == 6                                  # 0,02 × 0,01 gradi -> 3 × 2 riquadri
    assert calls[0][1] == {"Authorization": "OAuth MLY|prova"}
    for p_, _ in calls:
        x0, y0, x1, y1 = map(float, p_["bbox"].split(","))
        assert (x1 - x0) * (y1 - y0) < 0.01
    n = len(calls)
    mp.search((13.74, 37.57, 13.76, 37.58), "MLY|prova")   # seconda volta: dalla cache
    assert len(calls) == n
