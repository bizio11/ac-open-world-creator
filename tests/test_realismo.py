import numpy as np

from export import pista, tex_orto
from mesh.strada import RoadLine


def test_tone_names():
    assert tex_orto.tone_name(0) == "asfalto"
    assert tex_orto.tone_name(2) == "asfalto_c2" and tex_orto.tone_name(-3) == "asfalto_s3"
    for lv in range(-tex_orto.TONE_LEVELS, tex_orto.TONE_LEVELS + 1):
        assert tex_orto.tone_name(lv) in pista.MATERIALS


def test_road_tone_is_gradual():
    n = 1500
    xy = np.column_stack([np.arange(n) * 2.0, np.zeros(n)])
    ln = RoadLine(xy, np.full(n, 6.0), np.zeros(n, bool), False)
    res, B = 0.5, (-20.0, -20.0, 3020.0, 20.0)
    H, W = int(40 / res), int(3040 / res)
    img = np.full((H, W, 3), 90, np.uint8)
    img[:, W // 2:] = 130                         # metà strada con asfalto molto più chiaro (salto netto)
    img[:, ::40] = 250                            # strisce bianche e macchie: non devono contare
    txy, lev = tex_orto.road_tone([ln], img, B, res)
    assert len(lev) == n and lev.min() < 0 < lev.max()
    assert np.abs(np.diff(lev)).max() <= 1        # mai salti di più di un livello (2%) fra due punti vicini
    steps = np.nonzero(np.diff(lev))[0]
    assert steps.max() - steps.min() > 60         # il cambio si spalma su oltre 120 m


def test_delight_lifts_blue_shadows_not_trees():
    img = np.full((80, 80, 3), 0.55, np.float32)
    img[20:40, 20:40] = (0.16, 0.17, 0.22)        # ombra bluastra
    img[50:70, 50:70] = (0.12, 0.22, 0.10)        # chioma scura ma verde
    out = tex_orto.delight(img)
    lum = out @ tex_orto.LUM_W
    lum0 = img @ tex_orto.LUM_W
    assert lum[30, 30] > lum0[30, 30] * 1.3
    assert abs(lum[60, 60] - lum0[60, 60]) < 0.02
    assert out[30, 30, 2] - out[30, 30, 0] < img[30, 30, 2] - img[30, 30, 0]


def test_asphalt_uses_normal_map_shader():
    mats, ids = pista._materials()
    by = {m.name: m for m in mats}
    from export import foto_tex
    if foto_tex.available("Asphalt025C"):
        for name in ("asfalto", "asfalto_c1", "asfalto_s4"):
            assert by[name].shader == "ksPerPixelNM"
            assert by[name].maps["txNormal"] == "asfalto_nm.dds"
    a, c = by["asfalto"].props, by["asfalto_c2"].props
    assert a["ksSpecular"] <= 0.05 and abs(c["ksDiffuse"] / a["ksDiffuse"] - 1.04) < 1e-6


def test_grassfx_grows_on_dry_ground():
    txt = pista.csp_config(["asfalto", "asfalto_c1", "banchina", "orto_prato_0_0", "orto_campo_0_1"])
    sec = txt.split("[GRASS_FX]")[1].split("\n\n")[0]
    assert "MASK_MAIN_THRESHOLD = -1" in sec and "MASK_RED_THRESHOLD = 0" in sec
    assert "orto_prato_0_0" in sec and "asfalto_c1" in sec.split("OCCLUDING_MATERIALS")[1]


def test_trees_use_kstree_with_tones():
    mats, ids = pista._materials()
    for name in pista.TREE_MATERIALS:
        m = mats[ids[name]]
        assert m.shader == "ksTree" and m.alpha_tested and m.maps == {"txDiffuse": "alberi.dds"}
    assert mats[ids["albero_scuro"]].props["ksDiffuse"] < mats[ids["albero_chiaro"]].props["ksDiffuse"]


def test_tree_normals_are_spherical_and_shared_by_both_sides():
    from mesh.alberi import _tree_quads
    from mesh.edifici import Acc
    acc = Acc()
    _tree_quads(acc, np.random.default_rng(1), np.array([10.0, 5.0]), 100.0, 8.0, "latifoglia", "albero")
    (pos, nrm, uv, tris), = [it for items in acc.data.values() for it in items][:1]
    assert np.allclose(np.linalg.norm(nrm, axis=1), 1.0) and (nrm[:, 2] > 0).all()
    assert len({tuple(np.round(n, 3)) for n in nrm}) == 4          # non tutte verso l'alto: a sfera
    assert len(pos) == 4 and len(tris) == 4                         # due lati sugli stessi vertici
    # le parti in alto puntano più in su di quelle in basso
    top = pos[:, 2] > pos[:, 2].mean()
    assert nrm[top, 2].min() > nrm[~top, 2].max()


def test_tree_atlas_variants():
    from export import tex_alberi
    cells = {tex_alberi.cell_uv(k, v) for k in tex_alberi.KINDS for v in range(tex_alberi.VARIANTS)}
    assert len(cells) == len(tex_alberi.KINDS) * tex_alberi.VARIANTS
    assert all(0 <= a < b <= 1 for a, b in cells)


def test_asphalt_without_light_clouds_and_matte_metal():
    from export import texture
    a = texture.asphalt_baked(1024)[..., :3].astype(float) / 255
    blocks = a.reshape(32, 32, 32, 32, 3).mean(axis=(1, 3, 4))        # medie su 25 cm
    assert abs(a.mean() - 0.30) < 0.01 and blocks.std() < 0.012
    assert texture.road_line()[..., :3].mean() / 255 < 0.75             # strisce non bianco puro
    g = texture.guardrail()[..., :3].reshape(-1, 3).mean(0)
    assert g[2] <= g[0]                                                  # zinco grigio, non azzurrino
    assert pista.MATERIALS["guardrail"][2]["ksSpecular"] <= 0.12


def test_scene_without_parked_cars_and_low_pads():
    from mesh import scenografia
    assert not scenografia.PARKING
    assert scenografia.PAD_MAX_DROP <= 2.0 and scenografia.PAD_MAX_DROP_STEEP <= 3.0
    from export import tex_scena
    img = tex_scena.atlas()[..., :3].astype(float)
    u, v0 = tex_scena.uv("telo", 0.0)
    _, v1 = tex_scena.uv("telo", 1.0)
    n = img.shape[0]
    clean, dirty = img[int(v0 * n), int(u * n)], img[int(v1 * n), int(u * n)]
    assert dirty.mean() < clean.mean() - 10                             # usura in basso
