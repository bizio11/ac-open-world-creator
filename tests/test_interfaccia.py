"""Interfaccia: regioni sulla mappa iniziale, fonti delle foto aeree, Content Manager, librerie locali."""
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app import content_manager, server
from geo import regioni

WEB = Path(server.__file__).parent / "web"


@pytest.fixture
def client():
    return TestClient(server.app, base_url="http://127.0.0.1:8765")


def test_regioni_e_livelli(client):
    d = client.get("/api/regioni").json()
    r = {x["nome"]: x for x in d["regioni"]}
    assert len(r) == 20 and len(d["geojson"]["features"]) == 20
    assert r["Sicilia"]["livello"] == "foto"
    assert r["Trentino-Alto Adige"]["livello"] == "foto"            # Bolzano + Trento
    assert r["Friuli-Venezia Giulia"]["livello"] == "foto"
    assert r["Emilia-Romagna"]["livello"] == "parziale"
    for nome in ("Sardegna", "Toscana", "Liguria", "Lombardia", "Piemonte", "Veneto", "Lazio"):
        assert r[nome]["livello"] == "generato", nome                # solo AGEA o licenza non aperta
    for x in d["regioni"]:                                           # il centro sta dentro il riquadro
        x0, y0, x1, y1 = x["bbox"]
        assert x0 <= x["centro"][0] <= x1 and y0 <= x["centro"][1] <= y1


def test_regione_at():
    assert regioni.regione_at(13.75, 37.58).nome == "Sicilia"        # Mussomeli
    assert regioni.regione_at(11.34, 44.49).nome == "Emilia-Romagna"  # Bologna
    assert regioni.regione_at(9.19, 45.46).nome == "Lombardia"       # Milano
    assert regioni.regione_at(8.95, 46.0) is None                    # Lugano, Svizzera
    assert regioni.provincia_autonoma_at(11.12, 46.07).nome == "Trento"
    assert regioni.provincia_autonoma_at(11.35, 46.50).nome == "Bolzano"


def test_config_fonti_mappa(client):
    cfg = client.get("/api/config").json()
    ids = {f["id"]: f for f in cfg["fonti"]}
    assert set(ids) >= {"sitr2022", "bz2023", "tn2015", "rer", "fvg1720"}
    assert ids["sitr2022"]["tipo"] == "arcgis" and ids["sitr2022"]["url"].startswith("https://")
    assert all(u.startswith("https://") for f in cfg["fonti"] if f["tipo"] == "wms" for u, _ in f["strati"])
    assert any("ISTAT" in c for c in cfg["crediti"]) and any("OpenStreetMap" in c for c in cfg["crediti"])
    assert isinstance(cfg["content_manager"], bool)
    assert cfg["versione"] == server.VERSIONE


def test_versione_pagina_coincide():
    js = (WEB / "app.js").read_text(encoding="utf-8")
    assert f"VERSIONE_PAGINA = {server.VERSIONE};" in js


def test_url_content_manager():
    u = content_manager.url_quick_drive("mussomeli_tumarrano")
    p = urlparse(u)
    assert p.scheme == "acmanager" and p.netloc == "race" and p.path == "/quick"
    q = parse_qs(p.query)
    assert q["loadPreset"] == ["1"]                                  # apre Quick Drive senza partire
    pr = json.loads(q["preset"][0])
    assert pr["TrackId"] == "mussomeli_tumarrano" and pr["Mode"].endswith("QuickDrive_Practice.xaml")
    for cattivo in ("../x", "a b", "x&loadPreset=0", "", "A" * 70, "pista\"; calc"):
        with pytest.raises(ValueError):
            content_manager.url_quick_drive(cattivo)


def test_cm_endpoint_rifiuta_slug(client, monkeypatch):
    aperti = []
    monkeypatch.setattr(content_manager, "installato", lambda: True)
    monkeypatch.setattr(content_manager.os, "startfile", lambda u: aperti.append(u), raising=False)
    assert client.post("/api/cm/apri", json={"slug": "..\\..\\x"}).status_code == 422
    r = client.post("/api/cm/apri", json={"slug": "prova_1"})
    assert r.json() == {"aperto": True} and aperti[0].startswith("acmanager://race/quick?")
    monkeypatch.setattr(content_manager, "installato", lambda: False)
    assert client.post("/api/cm/apri", json={"slug": "prova_1"}).json() == {"aperto": False}


def test_pagine_senza_risorse_esterne(client):
    """Le pagine caricano script e stili solo dal programma (niente CDN): funzionano offline e con la CSP."""
    for pagina in ("/", "/editor"):
        html = client.get(pagina).text
        assert not re.search(r"<(script|link)[^>]+(src|href)=\"https?://", html), pagina
        for ref in re.findall(r"(?:src|href)=\"(/static/[^\"]+)\"", html):
            assert client.get(ref).status_code == 200, ref
    assert client.get("/static/vendor/three/addons/controls/OrbitControls.js").status_code == 200


def test_testi_tradotti():
    """Ogni chiave usata nelle pagine esiste in italiano e in inglese."""
    js = (WEB / "i18n.js").read_text(encoding="utf-8")
    blocchi = {k: set(re.findall(r'"([a-z0-9_.]+)":', v)) for k, v in
               zip(("it", "en"), re.split(r"\n  en: \{", js.split("const TESTI = {", 1)[1].split("\n};", 1)[0]))}
    assert blocchi["it"] == blocchi["en"], blocchi["it"] ^ blocchi["en"]
    usate = set()
    for f in ("index.html", "editor.html"):
        usate |= set(re.findall(r'data-i18n(?:-html|-ph|-title)?="([^"]+)"', (WEB / f).read_text(encoding="utf-8")))
    for f in ("app.js", "editor.js"):
        usate |= set(re.findall(r'\bt\("([a-z0-9_.]+)"', (WEB / f).read_text(encoding="utf-8")))
    usate = {k for k in usate if not k.endswith(".")}                # chiavi composte, es. t("liv." + livello)
    assert {f"liv.{l}{d}" for l in ("foto", "parziale", "generato") for d in ("", ".d")} <= blocchi["it"]
    assert usate - blocchi["it"] == set()


def test_niente_script_in_linea():
    """La CSP vieta gli script in linea (anche l'importmap): le pagine usano solo file .js."""
    for f in ("index.html", "editor.html"):
        html = (WEB / f).read_text(encoding="utf-8")
        assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html), f
        assert " on" not in re.sub(r"<[^>]*>", lambda m: "" if not re.search(r"\son[a-z]+=", m.group(0)) else " on", html)


def test_aggiornamenti(monkeypatch, tmp_path):
    from app import aggiornamenti
    assert aggiornamenti.piu_nuova("v1.2.0", "1.0.0") and not aggiornamenti.piu_nuova("1.0.0", "1.0.0")
    assert not aggiornamenti.piu_nuova("v0.9", "1.0.0")
    monkeypatch.setattr(aggiornamenti, "FILE", tmp_path / "agg.json")

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"tag_name": "v9.0.0", "html_url": "https://evil.example/x"}
    import pipeline.cache as pc
    monkeypatch.setattr(pc, "session", lambda: type("S", (), {"get": lambda *a, **k: R()})())
    assert aggiornamenti.controlla(forza=True)["disponibile"] is False      # link fuori dal repo: ignorato
    R.json = lambda self: {"tag_name": "v9.0.0", "html_url": f"https://github.com/{aggiornamenti.REPO}/releases/tag/v9.0.0"}
    d = aggiornamenti.controlla(forza=True)
    assert d["disponibile"] and d["versione"] == "9.0.0"
    monkeypatch.setattr(pc, "session", lambda: (_ for _ in ()).throw(OSError("offline")))
    assert aggiornamenti.controlla(forza=True)["disponibile"] is False      # senza rete: nessun errore
