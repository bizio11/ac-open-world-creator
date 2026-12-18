"""Tappa 5: ortofoto sul terreno (ksMultilayer), terreno meno chiaro, configurazione CSP."""
import numpy as np
from shapely.geometry import box

from export import kn5, pista, tex_orto
from mesh import oggetti
from qa import controlli

from test_tappa2 import _build, _straight_route


def _orto_for(g, value=0.4):
    x0, y0, x1, y1 = g.bounds
    nb = (x0 - 30, y0 - 30, x1 + 30, y1 + 30)
    res = 1.0
    H, W = int(np.ceil((nb[3] - nb[1]) / res)), int(np.ceil((nb[2] - nb[0]) / res))
    img = np.full((H, W, 3), value, np.float32)
    img[: H // 2, :, 0] = 0.6          # metà nord più rossa: serve a controllare l'orientamento
    return pista.Orto(near=img, near_bounds=nb, near_res=res)


def test_inpaint_and_grade():
    img = np.full((60, 60, 3), 200, np.uint8)
    img[:, :30] = (120, 110, 90)
    holes = np.zeros((60, 60), bool)
    holes[25:35, 20:40] = True
    img[holes] = (40, 40, 40)                       # «asfalto» nell'ortofoto
    out = tex_orto.inpaint(img, holes)
    assert out[holes].min() > 85                    # il buco prende il colore dei campi intorno (non 40)
    assert np.abs(out[~holes] - img[~holes]).max() < 1e-3   # fuori dai buchi nulla cambia
    g, k = tex_orto.grade(np.full((10, 10, 3), 160, np.uint8))
    lum = (g @ tex_orto.LUM_W).mean()
    assert abs(lum - tex_orto.TARGET_LUM) < 0.02 and k < 1.0
    g2, k2 = tex_orto.grade(np.full((10, 10, 3), 60, np.uint8))
    assert k2 == 1.0                                # un'immagine già scura non viene schiarita


def test_detail_textures_are_neutral():
    for f in (tex_orto.detail_grass, tex_orto.detail_litter, tex_orto.detail_soil, tex_orto.detail_rock):
        a = f(128)[..., :3].astype(float) / 255
        m = a.reshape(-1, 3).mean(axis=0)
        assert np.all(np.abs(m - 0.5) < 0.02)       # con magicMult 2 il colore medio resta quello della foto


def test_kn5_with_orthophoto(tmp_path):
    net, drive, g = _build(_straight_route(), False)
    lay = oggetti.build_layout(drive, point_to_point=True)
    k, _ = pista.build_kn5(g, lay, orto=_orto_for(g))
    ml = [m for m in k.materials if m.shader == "ksMultilayer"]
    assert ml, "nessun materiale con l'ortofoto"
    for m in ml:
        assert set(m.maps) == {"txDiffuse", "txMask", "txDetailR", "txDetailG", "txDetailB", "txDetailA"}
        assert m.props["magicMult"] == tex_orto.MAGIC and len(m.props["multA"]) == 2
    tex = {t.name for t in k.textures}
    assert all(v in tex for m in ml for v in m.maps.values())
    # coordinate UV dentro la texture del riquadro (con il margine)
    for n in k.nodes():
        if n.kind == 2 and k.materials[n.material].shader == "ksMultilayer":
            uv = n.vertices["uv"]
            assert uv.min() > -0.01 and uv.max() < 1.01
    # fisica invariata: il terreno resta 1GRASS
    assert any(n.name.startswith("1GRASS") for n in k.nodes())
    f = tmp_path / "o.kn5"
    kn5.write(f, k)
    back = kn5.read(f, load_textures=False, load_meshes=False)
    assert any(m.shader == "ksMultilayer" for m in back.materials)
    qk = controlli.check_kn5(f, point_to_point=True)
    assert qk["ok"], qk["problemi"]


def test_terrain_less_bright():
    for name in ("campo.dds", "erba_secca.dds", "roccia.dds", "costruito.dds"):
        a = pista.TEXTURES[name]()[..., :3].astype(float)
        assert (a @ np.array([0.2126, 0.7152, 0.0722])).mean() < 125, name
    assert pista._MATT["ksDiffuse"] <= 0.35 and pista._MATT["ksAmbient"] <= 0.32


def test_house_on_steep_slope_has_stone_base():
    from types import SimpleNamespace
    from shapely.geometry import box as sbox
    from mesh import edifici

    class Slope:                      # pendio del 50%: 20 m di dislivello sotto una casa lunga 40 m
        def height_at(self, pts):
            return 0.5 * np.asarray(pts, float)[:, 0]

    parts, st = [], edifici.BuildStats()
    b = SimpleNamespace(kind="yes", id="pendio", height=None, levels=None)
    edifici._house(parts, sbox(0, 0, 40, 10), Slope(), b, 6.4, 2, np.random.default_rng(1), False, False, st)
    mats = {p.material for p in parts}
    assert "pietra" in mats                                   # basamento in pietra verso valle
    for q in parts:                                           # nessun muro capovolto (alto sotto il basso)
        if q.material == "pietra":
            a, b2, c = q.pos[q.tris[:, 0]], q.pos[q.tris[:, 1]], q.pos[q.tris[:, 2]]
            n = np.cross(b2 - a, c - a)
            mid = (a + b2 + c)[:, :2] / 3 - np.array([20.0, 5.0])
            assert (np.einsum("ij,ij->i", n[:, :2], mid) >= -1e-6).all()
    fac = [p for p in parts if p.material.startswith("facciata_")]
    low = min(p.pos[:, 2].min() for p in fac)
    assert low > 10.0                                         # niente facciata con finestre giù per 20 m
    p, zt, zb = st.footprints[0]
    assert zt - 20.0 < (2 + 1) * edifici.FLOOR               # sopra il lato a monte: pochi piani


def test_dry_wall_sharp_bend_not_flipped():
    from types import SimpleNamespace
    import shapely
    from geo.proiezione import LocalFrame
    from mesh import edifici

    class Flat:
        def height_at(self, pts):
            return np.zeros(len(pts))

    fr = LocalFrame(13.77, 37.575)
    xy = np.array([[0, 0], [20, 0], [0.5, 0.6], [20, 1.5]], float)       # svolte strettissime (a «Z»)
    w = SimpleNamespace(tags={"barrier": "wall"}, lonlat=fr.local_array_to_lonlat(xy))
    parts = []
    edifici._barrier(parts, w, fr, Flat(), shapely.box(-50, -50, 50, 50), None, None)
    assert parts
    for q in parts:
        a, b2, c = q.pos[q.tris[:, 0]], q.pos[q.tris[:, 1]], q.pos[q.tris[:, 2]]
        cr = np.cross(b2 - a, c - a)
        vn = q.nrm[q.tris].sum(axis=1)
        assert ((cr * vn).sum(axis=1) >= -1e-9).all()


def test_overture_time_limit():
    import time
    import pytest
    from pipeline.fonti import edifici as fe
    assert fe._with_time_limit(lambda: 7, 1.0) == 7
    t = time.time()
    with pytest.raises(TimeoutError):
        fe._with_time_limit(lambda: time.sleep(30), 0.3)      # rete «appesa»: non si aspetta oltre
    assert time.time() - t < 2
    with pytest.raises(ValueError):
        fe._with_time_limit(lambda: (_ for _ in ()).throw(ValueError("x")), 1.0)


def test_minimum_detail_enforced():
    from pipeline.progetto import Richiesta
    r = Richiesta(nome="x", punti=[[37.5, 13.7], [37.51, 13.71]], terreno="veloce", edifici="nessuno",
                  alberi=False, ortofoto=False)
    r.validate()
    assert (r.terreno, r.edifici, r.alberi, r.ortofoto) == ("normale", "normale", True, True)
    r = Richiesta(nome="x", punti=[[37.5, 13.7], [37.51, 13.71]], terreno="massimo")
    r.validate()
    assert r.terreno == "massimo"                  # le scelte più alte restano


def test_csp_config():
    txt = pista.csp_config(["asfalto", "banchina", "segnaletica", "orto_prato_0_0", "orto_campo_1_0",
                            "terreno_roccia", "guardrail"])
    assert "[GRASS_FX]" in txt and "orto_prato_0_0" in txt and "orto_campo_1_0" in txt
    grass_line = next(l for l in txt.splitlines() if l.startswith("GRASS_MATERIALS"))
    assert "roccia" not in grass_line and "asfalto" not in grass_line
    assert "PUDDLES_MATERIALS = asfalto" in txt and "MAP = A" in txt and "MAP = B" in txt
    assert "[GRASS_FX]" not in pista.csp_config(["asfalto", "terreno_roccia"])


def test_ortofoto_resample_in_strips_same_as_whole():
    """L'ortofoto si ricampiona a strisce (memoria limitata sui tracciati lunghi: prima il programma si
    chiudeva senza messaggi). Il risultato deve restare identico al calcolo in un colpo solo."""
    import math
    from scipy.ndimage import map_coordinates
    from geo.proiezione import LocalFrame
    from pipeline.fonti import ortofoto
    frame = LocalFrame.for_bbox((13.68, 37.57, 13.72, 37.60))
    tr = ortofoto._to3857()
    res, x0, y0, x1, y1 = 0.5, -150.0, -120.0, 150.0, 170.0
    W, H = int(math.ceil((x1 - x0) / res)), int(math.ceil((y1 - y0) / res))
    cx = x0 + (np.arange(W) + 0.5) * res
    cy = y1 - (np.arange(H) + 0.5) * res
    ll = frame.local_array_to_lonlat(np.array([[x0, y0], [x1, y1]]))
    mx, my = tr.transform(ll[:, 0], ll[:, 1])
    mres = res / math.cos(math.radians(frame.lat0))
    bx0, by1 = float(min(mx)) - 60, float(max(my)) + 60
    MW = int(math.ceil((max(mx) + 60 - bx0) / mres)); MH = int(math.ceil((by1 - min(my) + 60) / mres))
    mosaic = np.random.default_rng(1).integers(0, 256, (MH, MW, 3), dtype=np.uint8)
    got = ortofoto._resample(mosaic, frame, tr, cx, cy, bx0, by1, mres)
    gx, gy = np.meshgrid(cx, cy)
    gll = frame.local_array_to_lonlat(np.column_stack([gx.ravel(), gy.ravel()]))
    px, py = tr.transform(gll[:, 0], gll[:, 1])
    col = (np.asarray(px) - bx0) / mres - 0.5
    row = (by1 - np.asarray(py)) / mres - 0.5
    want = np.empty((H, W, 3), np.uint8)
    for ch in range(3):
        want[..., ch] = np.clip(map_coordinates(mosaic[..., ch].astype(np.float32), [row, col], order=1,
                                                mode="nearest"), 0, 255).reshape(H, W).astype(np.uint8)
    assert H > ortofoto.STRIP                       # più di una striscia
    assert np.abs(got.astype(int) - want.astype(int)).max() <= 1
    assert (got == want).mean() > 0.999


def test_ortofoto_tiles_same_as_whole_image():
    """Ritocco dell'ortofoto a tasselli e in uint8 (memoria limitata): stesso risultato dell'immagine intera."""
    rng = np.random.default_rng(3)
    H, W = 700, 650
    base = rng.integers(0, 256, (H // 10 + 1, W // 10 + 1, 3)).astype(np.float32)
    from scipy.ndimage import zoom
    img = np.clip(zoom(base, (10, 10, 1), order=1)[:H, :W] + rng.normal(0, 12, (H, W, 3)), 0, 255).astype(np.uint8)
    holes = np.zeros((H, W), bool)
    holes[100:130, :] = True                       # una «strada» che attraversa più tasselli
    holes[400:470, 300:390] = True                 # una «casa»
    whole = tex_orto.inpaint(img, holes)
    tiled = tex_orto.inpaint_u8(img, holes, tile=192, margin=576)
    assert tiled.dtype == np.uint8
    assert (tiled[~holes] == img[~holes]).all()
    assert np.abs(tiled.astype(float) - whole).max() <= 0.51
    g, k = tex_orto.grade(tiled, ~holes)
    gu, ku = tex_orto.grade_u8(tiled, ~holes, tile=100, margin=60)
    assert abs(k - ku) < 1e-4
    assert np.abs(gu.astype(float) - g * 255).max() <= 0.51 + 255 * 1e-4
    # il ricampionamento delle texture accetta l'immagine in uint8 e dà lo stesso risultato
    B = (0.0, 0.0, W * 0.5, H * 0.5)
    a = tex_orto.sample(g.astype(np.float32), B, 0.5, 20, 30, 120, 130, 64)
    b = tex_orto.sample(gu, B, 0.5, 20, 30, 120, 130, 64)
    assert np.abs(a.astype(int) - b.astype(int)).max() <= 1
    c = tex_orto.sample(gu, B, 0.5, -50, -50, 400, 400, 64)  # oltre il bordo: si ripete il bordo
    assert c.shape == (64, 64, 4)
