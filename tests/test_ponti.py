"""Ponti: valle reale sotto l'impalcato, impalcato alla quota della strada, fisica e controlli."""
from types import SimpleNamespace

import numpy as np

from export import kn5, pista
from mesh import oggetti, ponti, strada, terreno
from qa import controlli


class ValleyDem:
    """Pianura a 500 m con una valle larga ~25 m e profonda 8 m in x = 0 (un torrente)."""
    class grid:
        x0, y1, res, width, height = -2000.0, 2000.0, 10.0, 400, 400

    def sample(self, e, n):
        e = np.asarray(e, float)
        return 500.0 - 8.0 * np.exp(-(e / 12.0) ** 2)


class _Frame:
    e0 = 0.0
    n0 = 0.0


def _bridge_net(bridge=True):
    xy = np.column_stack([np.linspace(-300, 300, 61), np.zeros(61)])
    pw = np.where(np.abs(xy[:, 0]) <= 20, 2, 1)            # tratto centrale di 40 m sulla way 2
    ways = {1: SimpleNamespace(tags={"highway": "secondary"}),
            2: SimpleNamespace(tags={"highway": "secondary", "bridge": "yes" if bridge else "no", "layer": "1"})}
    net, drive = strada.network_from_route(xy, pw, ways, False)
    dem = ValleyDem()
    net.solve_profile(strada.sample_dem(net, dem, _Frame), wavelength=30.0, design=100.0)
    net.build_polygons()
    drive.finish(net)
    g = terreno.build_ground(net, dem, _Frame, margin=80, near_step=3.0)
    return net, drive, g, dem


def test_bridge_keeps_real_valley_and_builds_deck(tmp_path):
    net, drive, g, dem = _bridge_net()
    assert len(g.bridges) == 1
    # la strada resta in quota sopra la valle (profilo livellato, non dentro il torrente)
    z_axis = net.height(np.array([[0.0, 0.0]]))[0]
    assert z_axis > 499.0
    # sotto il ponte: terreno reale (fondo della valle), non un terrapieno
    z_under = g.height_at(np.array([[0.0, 0.0], [0.0, 2.0]]))
    assert (z_under < 494.0).all()
    q = controlli.check_ground(g, net)
    assert q["ok"], q["problemi"]
    parts, nb = ponti.build(net, g)
    assert nb == 1
    road = [p for p in parts if p.surface == "ROAD"]
    assert road and any(p.material == "asfalto" for p in road)
    # piano stradale alla quota della strada
    top = np.vstack([p.pos for p in road if p.material == "asfalto"])
    assert np.abs(top[:, 2] - net.height(top[:, :2])).max() < 1e-6
    assert any(p.material == "cemento" for p in parts)
    for p in parts:                                           # facce coerenti con le normali
        a, b, c = p.pos[p.tris[:, 0]], p.pos[p.tris[:, 1]], p.pos[p.tris[:, 2]]
        cr = np.cross(b - a, c - a)
        assert ((cr * p.nrm[p.tris].sum(axis=1)).sum(axis=1) >= -1e-9).all(), p.material
    lay = oggetti.build_layout(drive, point_to_point=True)
    k, _ = pista.build_kn5(g, lay, groups={"ponti": parts})
    f = tmp_path / "ponte.kn5"
    kn5.write(f, k)
    qk = controlli.check_kn5(f, point_to_point=True)
    assert qk["ok"], qk["problemi"]
    assert any(n.name.startswith("1ROAD_asfalto") for n in k.nodes())       # sul ponte si guida


def test_no_bridge_without_osm_tag():
    net, drive, g, dem = _bridge_net(bridge=False)
    assert not g.bridges and g.bridge_zone is None
    assert ponti.build(net, g)[1] == 0


def test_overpass_above_route(tmp_path):
    """Una strada su ponte (layer 1) che attraversa il tracciato: impalcato sopra con il franco, pilastri
    fuori dalla carreggiata, il tracciato resta libero sotto. Una strada a raso non diventa un ponte."""
    import shapely
    from mesh import sovrappassi
    from geo.proiezione import LocalFrame
    fr = LocalFrame(13.77, 37.575)
    net, drive, g, dem = _bridge_net(bridge=False)

    class Flat:
        def sample(self, e, n):
            return np.full(len(np.atleast_1d(e)), 500.0)
    xy = np.array([[150.0, -80.0], [150.0, 80.0]])
    over = SimpleNamespace(id=9, tags={"highway": "primary", "bridge": "viaduct", "layer": "1"},
                           lonlat=fr.local_array_to_lonlat(xy))
    at_grade = SimpleNamespace(id=10, tags={"highway": "residential"},
                               lonlat=fr.local_array_to_lonlat(np.array([[-150.0, -40.0], [-150.0, 40.0]])))
    found = sovrappassi.find([over, at_grade], fr, net, route_way_ids=[1, 2])
    assert [w.id for w, _ in found] == [9]
    parts, n = sovrappassi.build(found, net, g, Flat(), fr)
    assert n == 1
    z_route = float(net.height(np.array([[150.0, 0.0]]))[0])
    deck = np.vstack([p.pos for p in parts if not p.collide])
    above = deck[np.abs(deck[:, 0] - 150.0) < 6.0]
    over_road = above[np.abs(above[:, 1]) < 6.0]
    assert over_road[:, 2].min() >= z_route + sovrappassi.CLEARANCE - 1e-6     # franco libero
    piers = [p for p in parts if p.collide]
    road = net.polygon
    for p in piers:
        assert not road.intersects(shapely.MultiPoint(p.pos[:, :2]))         # pilastri fuori strada
    for p in parts:
        a, b, c = p.pos[p.tris[:, 0]], p.pos[p.tris[:, 1]], p.pos[p.tris[:, 2]]
        cr = np.cross(b - a, c - a)
        assert ((cr * p.nrm[p.tris].sum(axis=1)).sum(axis=1) >= -1e-9).all()
    lay = oggetti.build_layout(drive, point_to_point=True)
    k, _ = pista.build_kn5(g, lay, groups={"ponti": parts})
    f = tmp_path / "sottopasso.kn5"
    kn5.write(f, k)
    qk = controlli.check_kn5(f, point_to_point=True)
    assert qk["ok"], qk["problemi"]


def test_editor_edits_change_profile_and_bridges():
    """Correzioni di quota e ponti voluti dall'utente nell'editor."""
    from pipeline.progetto import Richiesta
    xy = np.column_stack([np.linspace(-300, 300, 61), np.zeros(61)])
    ways = {1: SimpleNamespace(tags={"highway": "secondary"})}
    net, drive = strada.network_from_route(xy, np.ones(61, int), ways, False)
    strada.apply_edits(net, drive.xy, ponti_manuali=[{"da": 280.0, "a": 320.0}])
    br = np.concatenate([ln.bridge for ln in net.lines])
    sel = np.abs(net.xy[:, 0]) <= 18
    assert br[sel].all() and not br[np.abs(net.xy[:, 0]) > 30].any()
    dem = ValleyDem()
    net.solve_profile(strada.sample_dem(net, dem, _Frame), wavelength=30.0, design=100.0)
    z0 = net.z.copy()
    strada.apply_height_corrections(net, drive.xy, [{"s": 100.0, "dz": 2.0}])
    i = int(np.argmin(np.hypot(*(net.xy - drive.xy[50]).T)))
    assert abs(net.z[i] - z0[i] - 2.0) < 1e-6                    # nel punto: +2 m
    far = np.hypot(*(net.xy - drive.xy[50]).T) > 31
    assert np.allclose(net.z[far], z0[far])                      # oltre 30 m: invariato
    r = Richiesta(nome="x", punti=[[37.5, 13.7], [37.51, 13.71]],
                  correzioni=[{"s": 10, "dz": 99}], ponti_manuali=[{"da": 50, "a": 20}])
    r.validate()
    assert r.correzioni == [{"s": 10.0, "dz": 15.0}] and r.ponti_manuali == [{"da": 20.0, "a": 50.0}]


class BumpValleyDem(ValleyDem):
    """Valle in x = 0 e un dosso alto 4 m in x = 15, ancora sotto l'impalcato (vicino alla spalla)."""
    def sample(self, e, n):
        e = np.asarray(e, float)
        return 500.0 - 8.0 * np.exp(-(e / 8.0) ** 2) + 4.0 * np.exp(-((e - 15.0) / 3.0) ** 2)


def test_terrain_under_bridge_never_reaches_the_road(tmp_path):
    """Caso Mussomeli-Tumarrano: sotto il ponte il terreno vero (o il rilevato delle spalle) era più alto
    della strada e sbucava dall'asfalto. Resta sempre sotto la trave; il controllo sul kn5 lo verifica."""
    xy = np.column_stack([np.linspace(-300, 300, 61), np.zeros(61)])
    pw = np.where(np.abs(xy[:, 0]) <= 20, 2, 1)
    ways = {1: SimpleNamespace(tags={"highway": "secondary"}),
            2: SimpleNamespace(tags={"highway": "secondary", "bridge": "yes", "layer": "1"})}
    net, drive = strada.network_from_route(xy, pw, ways, False)
    dem = BumpValleyDem()
    net.solve_profile(strada.sample_dem(net, dem, _Frame), wavelength=60.0, design=100.0)
    net.build_polygons()
    drive.finish(net)
    g = terreno.build_ground(net, dem, _Frame, margin=80, near_step=3.0)
    assert len(g.bridges) == 1
    cen = g.xy[g.tris].mean(axis=1)
    import shapely
    under = shapely.contains_xy(g.bridge_zone, g.xy[:, 0], g.xy[:, 1])
    on_terrain = np.zeros(len(g.xy), bool)
    on_terrain[g.tris[g.cls == terreno.TERRAIN].ravel()] = True
    sel = under & on_terrain & ~np.isin(np.arange(len(g.xy)), g.tris[g.cls != terreno.TERRAIN].ravel())
    assert sel.any()
    zr = net.height(g.xy[sel], clamp_offset=True)
    assert (g.z[sel] <= zr - terreno.BRIDGE_DECK_T - terreno.BRIDGE_CLEAR + 1e-6).all()
    parts, _ = ponti.build(net, g)
    lay = oggetti.build_layout(drive, point_to_point=True)
    k, _ = pista.build_kn5(g, lay, groups={"ponti": parts})
    f = tmp_path / "ponte.kn5"
    kn5.write(f, k)
    q = controlli.check_road_clear(f, net)
    assert q["ok"], q["problemi"]
    assert q["punti"] > 0 and q["senza_asfalto"] == 0
    # il controllo se ne accorge se il terreno torna a sbucare sopra l'asfalto
    g.z[sel] = zr + 0.3
    k2, _ = pista.build_kn5(g, lay, groups={"ponti": parts})
    f2 = tmp_path / "ponte_rotto.kn5"
    kn5.write(f2, k2)
    q2 = controlli.check_road_clear(f2, net)
    assert not q2["ok"] and q2["ostacoli"] > 0
