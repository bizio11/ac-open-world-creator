"""Sicurezza del server locale e dei file intermedi."""
import pickle

import pytest
from fastapi.testclient import TestClient

from app import server
from pipeline import firma


@pytest.fixture
def client():
    return TestClient(server.app, base_url="http://127.0.0.1:8765")


def test_dns_rebinding_blocked(client):
    assert client.get("/api/config").status_code == 200
    r = client.get("/api/config", headers={"Host": "evil.example:8765"})
    assert r.status_code == 403                                   # dominio esterno che punta a 127.0.0.1


def test_cross_site_post_blocked(client):
    r = client.post("/api/job/x/annulla", json={}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/job/x/annulla", content=b"{}", headers={"Content-Type": "text/plain"})
    assert r.status_code == 415                                   # form/text da altri siti: niente preflight
    r = client.post("/api/job/x/annulla", json={}, headers={"Origin": "http://127.0.0.1:8765"})
    assert r.status_code == 200


def test_security_headers(client):
    r = client.get("/")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert client.get("/docs").status_code == 404                 # niente pagine automatiche delle API


def test_editor_rejects_path_traversal(client):
    assert client.get("/api/editor/..%2F..%2Fconfig").status_code == 404
    assert client.get("/api/editor/../../config.ini").status_code == 404


def test_signed_pickle_roundtrip_and_tamper(tmp_path, monkeypatch):
    monkeypatch.setattr(firma, "KEY_FILE", tmp_path / "chiave")
    p = tmp_path / "x.pkl"
    firma.dump({"a": 1}, p)
    assert firma.load(p) == {"a": 1}
    p.write_bytes(pickle.dumps({"a": 2}))                          # file sostituito da altri
    with pytest.raises(firma.FirmaNonValida):
        firma.load(p)
    q = tmp_path / "y.pkl"
    q.write_bytes(pickle.dumps(1))                                 # senza firma
    with pytest.raises(firma.FirmaNonValida):
        firma.load(q)


def test_request_limits():
    from pipeline.progetto import Richiesta
    ok = Richiesta(nome=" Prova ", punti=[[37.58, 13.75], [37.59, 13.76]])
    ok.validate()
    assert ok.nome == "Prova"
    for bad in (Richiesta(punti=[[48.5, 2.3], [48.6, 2.4]]),                  # Parigi
                Richiesta(punti=[[37.5, 13.7], [38.1, 13.4]]),                 # oltre 40 km
                Richiesta(punti=[["x", 1], [37.5, 13.7]]),
                Richiesta(modalita="area", poligono=[[37.5, 13.7], [37.6, 13.7], [37.6, 13.8], [37.5, 13.8]])):
        with pytest.raises(ValueError):
            bad.validate()
