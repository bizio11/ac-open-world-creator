"""Fase 3 e controlli: cartelli e pali Mapillary sempre fuori dalla carreggiata, commissari disegnati,
controlli automatici su oggetti e muretti."""
import numpy as np

from mesh.strada import RoadLine, RoadNetwork


def _net(width=6.0):
    n = 200
    xy = np.column_stack([np.arange(n) * 2.0, np.zeros(n)])
    net = RoadNetwork([RoadLine(xy, np.full(n, width), np.zeros(n, bool), False)])
    net.flatten()
    net.build_polygons()
    if net.z is None or len(net.z) != len(net.xy):
        net.z = np.zeros(len(net.xy))
    return net


def test_objects_on_asphalt_are_moved_off_the_road():
    from mesh import segnali
    net = _net()
    snap = segnali._Snap(net, [])
    need = 3.0 + segnali.SHOULDER + segnali.CLEAR
    for y in (0.0, 0.4, -1.5, 2.9, 3.6, -4.2):          # GPS sbagliato di qualche metro: anche sull'asse
        q, out, t, moved = snap.place(np.array([150.0, y]))
        assert abs(q[1]) >= need - 1e-6
        assert not net.shoulder.buffer(segnali.ROAD_MARGIN).contains(__import__("shapely").Point(q))
        assert np.sign(q[1]) == (np.sign(y) or 1.0)          # resta dal suo lato
    q, *_ = snap.place(np.array([150.0, 9.0]))               # già fuori: non si sposta
    assert np.allclose(q, [150.0, 9.0])
    assert snap.place(np.array([150.0, 60.0])) is None       # troppo lontano dalla strada


def test_mapillary_values_are_classified():
    from export import tex_segnali
    from mesh.segnali import kind_of
    assert kind_of("regulatory--stop--g1", "traffic_sign") == ("cartello", "stop")
    assert kind_of("regulatory--maximum-speed-limit-50--g1", "traffic_sign") == ("cartello", "limite_50")
    assert kind_of("regulatory--maximum-speed-limit-80--g1", "traffic_sign")[1] in ("limite_70", "limite_90")
    assert kind_of("warning--curve-left--g1", "traffic_sign") == ("cartello", "curva_sinistra")
    assert kind_of("information--parking--g1", "traffic_sign") == ("cartello", "parcheggio")
    assert kind_of("object--street-light", "point") == ("lampione", None)
    assert kind_of("object--support--utility-pole", "point") == ("palo", None)
    assert kind_of("object--bench", "point") is None
    assert kind_of("complementary--chevron-left--g1", "traffic_sign") is None
    a = tex_segnali.atlas()
    assert a.shape == (tex_segnali.GRID[1] * tex_segnali.CELL, tex_segnali.GRID[0] * tex_segnali.CELL, 4)
    for name in tex_segnali.NAMES:
        u0, v0, u1, v1 = tex_segnali.cell_uv(name)
        cell = a[int(v0 * a.shape[0]):int(v1 * a.shape[0]), int(u0 * a.shape[1]):int(u1 * a.shape[1])]
        assert (cell[..., 3] > 0).mean() > 0.2, name


def test_signs_build_without_features_or_token():
    from mesh import segnali
    parts, st = segnali.build([], None, _net(), None)
    assert parts == [] and st.cartelli == 0


def test_marshals_are_shaped_sprites():
    from export import pista, tex_scena
    a = tex_scena.marshals()
    w = tex_scena.MARSHAL_CELL[0]
    for i, v in enumerate(tex_scena.MARSHAL_VARIANTS):
        cell = a[:, i * w:(i + 1) * w]
        al = cell[..., 3] > 0
        assert 0.04 < al.mean() < 0.4                          # una sagoma, non un rettangolo pieno
        assert not al[:, :2].any() and not al[:, -2:].any()    # la bandiera non esce dalla cella
        orange = cell[al][:, :3].astype(float)
        assert orange.max(axis=1).mean() < 200                 # niente arancione «plastica» acceso
    assert "commissario" in pista.AT_MATERIALS


def test_qa_flags_objects_on_the_carriageway_and_short_walls():
    from mesh.edifici import Acc
    from qa import controlli
    net = _net()
    acc = Acc()
    acc.quad("cartello", (100, 0.5, 0.0), (100.5, 0.5, 0.0), (100.5, 0.5, 2), (100, 0.5, 2), [(0, 0)] * 4)
    acc.quad("cartello", (100, 8.0, 0.0), (100.5, 8.0, 0.0), (100.5, 8.0, 2), (100, 8.0, 2), [(0, 0)] * 4)
    acc.quad("segnaletica", (100, 0, 0.01), (101, 0, 0.01), (101, 0.1, 0.01), (100, 0.1, 0.01), [(0, 0)] * 4)
    wall = Acc()
    wall.quad("muretto", (50, 9, 0), (52, 9, 0), (52, 9, 1.1), (50, 9, 1.1), [(0, 0)] * 4)
    r = controlli.check_objects({"arredo": acc.parts(set(), (0, 0)), "edifici": wall.parts(set(), (0, 0))}, net)
    assert not r["ok"] and r["oggetti_su_strada"] == 2 and "cartello" in r["problemi"][0]
    assert r["muri_corti"] == 1
    ok = Acc()
    ok.quad("cartello", (100, 8.0, 0.0), (100.5, 8.0, 0.0), (100.5, 8.0, 2), (100, 8.0, 2), [(0, 0)] * 4)
    assert controlli.check_objects({"arredo": ok.parts(set(), (0, 0))}, net)["ok"]


def test_short_walls_are_not_built_and_materials_not_too_bright():
    from export import pista
    from mesh import edifici
    from qa import controlli
    assert edifici.WALL_MIN_LEN >= 5.0
    for name in ("marciapiede", "guardrail", "paletto_guardrail"):
        p = pista.MATERIALS[name][2]
        assert p["ksDiffuse"] <= 0.25 and p["ksSpecular"] <= 0.08
    for name, (_, _, p) in pista.MATERIALS.items():
        if name not in controlli.BRIGHT_OK:
            assert p.get("ksDiffuse", 0) <= controlli.MAX_DIFFUSE, name


def test_sign_faces_match_their_normals_and_text_reads_left_to_right():
    from mesh import segnali
    from mesh.edifici import Acc
    net = _net()
    for direction in (None, 0.0, 90.0, 225.0):
        acc = Acc()
        segnali._sign(acc, net, np.array([100.0, 5.0]), np.array([0.0, 1.0]), np.array([1.0, 0.0]), "stop", direction)
        for pos, nrm, uv, tris in acc.data["cartello"]:
            for t in tris:
                p = pos[t]
                cr = np.cross(p[1] - p[0], p[2] - p[0])
                assert cr @ nrm[t].sum(axis=0) > 0              # faccia e normale concordano
        pos, nrm, uv, tris = acc.data["cartello"][0]            # davanti: u cresce verso la destra di chi guarda
        face = nrm[0, :2]
        viewer_right = np.array([-face[1], face[0]])            # chi guarda il cartello guarda verso -face
        i0, i1 = np.argmin(uv[:, 0]), np.argmax(uv[:, 0])
        assert (pos[i1, :2] - pos[i0, :2]) @ viewer_right > 0


class _FlatGround:
    def height_at(self, p):
        return np.zeros(len(np.atleast_2d(p)))


def _bend_net(radius=30.0, lateral=True):
    """Rettilineo verso est, curva a sinistra di 90° (raggio `radius`), rettilineo verso nord; una laterale
    che si immette da sud a metà del primo rettilineo."""
    from mesh.strada import STEP
    a = np.column_stack([np.arange(-300.0, 0.0, STEP), np.zeros(150)])
    th = np.arange(0, np.pi / 2, STEP / radius)
    b = np.column_stack([radius * np.sin(th), radius * (1 - np.cos(th))])
    c = np.column_stack([np.full(150, radius), radius + np.arange(0.0, 300.0, STEP)])
    xy = np.vstack([a, b, c])
    lines = [RoadLine(xy, np.full(len(xy), 6.0), np.zeros(len(xy), bool), False)]
    if lateral:
        lx = np.column_stack([np.full(25, -150.0), -np.arange(0.0, 50.0, STEP)])
        lines.append(RoadLine(lx, np.full(25, 4.0), np.zeros(25, bool), False, name="laterale"))
    net = RoadNetwork(lines)
    net.flatten()
    net.build_polygons()
    if net.z is None or len(net.z) != len(net.xy):
        net.z = np.zeros(len(net.xy))
    return net


def _signs(net):
    from mesh import segnali_auto
    log = []
    orig = segnali_auto._sign

    def spy(acc, net_, q, out, t, name, direction, **kw):
        f = orig(acc, net_, q, out, t, name, direction, **kw)
        log.append((q, f, name, kw.get("back")))
        return f
    segnali_auto._sign = spy
    try:
        parts, st = segnali_auto.build(net, _FlatGround(), [])
    finally:
        segnali_auto._sign = orig
    return parts, st, log


def test_curve_signs_chevrons_and_junction_signs_are_off_the_road():
    from qa import controlli
    net = _bend_net(30.0)
    parts, st, log = _signs(net)
    assert st.curve == 2 and st.chevron >= 3 and st.curve_strette == 1
    assert st.precedenza + st.stop == 1 and st.incroci >= 1
    assert controlli.check_objects({"arredo": parts}, net)["ok"]
    import shapely
    road = net.shoulder.buffer(0.3)
    for q, f, name, back in log:
        assert not road.contains(shapely.Point(q)), name
    names = {n for _, _, n, _ in log}
    # da ovest (verso est) la curva gira a sinistra: cartello a destra (y < 0) prima della curva, guarda a ovest
    w = [(q, f) for q, f, n, _ in log if n == "curva_sinistra"]
    assert len(w) == 1 and w[0][0][0] < -20 and w[0][0][1] < 0 and w[0][1][0] < -0.9
    # da nord (verso sud) la stessa curva gira a destra: cartello a ovest della strada, guarda a nord
    e = [(q, f) for q, f, n, _ in log if n == "curva_destra"]
    assert len(e) == 1 and e[0][0][1] > 50 and e[0][0][0] < 30 and e[0][1][1] > 0.9
    # delineatori sul lato esterno (fuori dal cerchio della curva), freccia a sinistra davanti, a destra dietro
    ch = [(q, n, b) for q, f, n, b in log if n.startswith("chevron")]
    centre = np.array([0.0, 30.0])
    assert all(np.hypot(*(q - centre)) > 30 + 3 for q, _, _ in ch)
    assert all(n == "chevron_sinistra" and b == "chevron_destra" for _, n, b in ch)
    assert "dare_precedenza" in names or "stop" in names


def test_gentle_bends_get_nothing():
    _, st, log = _signs(_bend_net(150.0, lateral=False))
    assert st.curve == 0 and st.chevron == 0 and not log


def test_every_transparent_material_gets_a_texture_with_alpha():
    from export import pista, tex_segnali, texture
    from qa import controlli
    for name in pista.AT_MATERIALS | set(pista.TREE_MATERIALS):
        assert pista.MATERIALS[name][0] in pista.ALPHA_TEXTURES, name
    mats, ids = pista._materials()
    for name in ("cartello", "commissario"):
        m = mats[ids[name]]
        assert m.shader == "ksPerPixelAT" and m.alpha_tested and m.alpha_blend == 0
    img = np.zeros((8, 8, 4), np.uint8)
    assert controlli._dds_has_alpha(texture.dds_bytes(img))
    assert not controlli._dds_has_alpha(texture.dds_dxt1(img))
    # fuori dalla sagoma (angoli della cella di un triangolo e di un cerchio) l'alfa è proprio zero
    a = tex_segnali.atlas()
    for name in ("incrocio", "curva_destra", "dare_precedenza", "limite_50", "stop"):
        u0, v0, u1, v1 = tex_segnali.cell_uv(name)
        r0, c0 = int(v0 * a.shape[0]) + 2, int(u0 * a.shape[1]) + 2
        r1, c1 = int(v1 * a.shape[0]) - 3, int(u1 * a.shape[1]) - 3
        for r, c in ((r0, c0), (r0, c1), (r1, c0), (r1, c1)):
            assert a[r, c, 3] == 0, name
