"""Tutta Italia: scelta delle fonti di ortofoto, blocchi con più voli, dati OSM fra regioni confinanti."""
import numpy as np
from shapely.geometry import box

from pipeline.fonti import ortofoto, osm


def test_provider_for_italian_regions():
    assert ortofoto.provider_for(13.75, 37.58) is ortofoto.SITR             # Mussomeli
    assert ortofoto.provider_for(11.35, 46.50) is ortofoto.BOLZANO          # Bolzano
    assert ortofoto.provider_for(12.04, 44.22) is ortofoto.EMILIA_ROMAGNA   # Forlì
    assert ortofoto.provider_for(12.49, 41.89) is None                      # Roma: nessuna fonte aperta
    for p in ortofoto.PROVIDERS:                                            # ogni fonte dichiara la licenza
        assert "CC BY" in p.attribution or "CC0" in p.attribution
    assert ortofoto.provider_for(11.12, 46.07) is ortofoto.TRENTO           # Trento (bbox sovrapposto a Bolzano)
    assert ortofoto.provider_for(13.235, 46.063) is ortofoto.FRIULI         # Udine
    assert ortofoto.provider_for(11.34, 44.49) is ortofoto.EMILIA_ROMAGNA   # Bologna (voli parziali)
    assert ortofoto.provider_for(10.95, 43.95) is None                      # Pistoia: Toscana, AGEA


def test_block_fills_holes_from_older_flights(monkeypatch, tmp_path):
    """Emilia-Romagna: ogni volo copre una parte; il blocco prende il volo più recente e riempie i buchi
    con quelli precedenti."""
    new = np.zeros((10, 10, 3), np.uint8)
    new[:, :6] = 120                                   # il volo nuovo copre solo la parte sinistra
    old = np.full((10, 10, 3), 80, np.uint8)
    calls = []

    def fake(url, params, dest):
        calls.append(params["layers"])
        return new if params["layers"] == "RER2025_26_RGB" else old
    monkeypatch.setattr(ortofoto, "_get_image", fake)
    monkeypatch.setattr(ortofoto, "cache_path", lambda *a: tmp_path / a[-1])
    a = ortofoto._block(ortofoto.EMILIA_ROMAGNA, (0, 0, 10, 10), 10, 10)
    assert (a[:, :6] == 120).all() and (a[:, 6:] == 80).all()
    assert calls == ["RER2025_26_RGB", "RER2023_24_RGB"]                    # il terzo volo non serve


def _fake_regions():
    mk = lambda i, b: osm.Region(i, i, "", box(*b))
    return [mk("nord", (8, 44, 14, 47)), mk("centro", (9, 41, 14, 44)), mk("isole", (8, 36, 16, 41))]


def test_regions_for_bbox_spans_borders(monkeypatch):
    monkeypatch.setattr(osm, "regions", _fake_regions)
    assert [r.id for r in osm.regions_for_bbox((11.0, 45.0, 11.1, 45.1))] == ["nord"]
    both = osm.regions_for_bbox((11.0, 43.95, 11.1, 44.05))                 # a cavallo del confine
    assert sorted(r.id for r in both) == ["centro", "nord"]
    assert osm.regions_for_bbox((5.0, 45.0, 5.1, 45.1)) is None             # fuori dall'Italia


def test_merge_keeps_shared_ways_once():
    w = lambda i: osm.Way(i, {"highway": "primary"}, np.array([1, 2]), np.zeros((2, 2)))
    a = osm.OsmData(bbox=(0, 0, 1, 1), source="nord", highways=[w(1), w(2)])
    b = osm.OsmData(bbox=(0, 0, 1, 1), source="centro", highways=[w(2), w(3)])
    m = osm.merge([a, b], (0, 0, 1, 1))
    assert [x.id for x in m.highways] == [1, 2, 3] and m.source == "centro+nord"
