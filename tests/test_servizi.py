"""Rispetto dei servizi pubblici (OpenStreetMap e gli altri): limiti di frequenza, 429, cache."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from pipeline import cache, nominatim
from pipeline.fonti import osm


class Risposta:
    def __init__(self, status=200, headers=None, body=b"{}", js=None):
        self.status_code = status
        self.headers = headers or {}
        self._body = body
        self._js = js

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def iter_content(self, chunk_size=1):
        yield self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._js


class Sessione:
    def __init__(self, risposte):
        self.risposte = list(risposte)
        self.chiamate = []

    def request(self, method, url, **kw):
        self.chiamate.append(url)
        return self.risposte.pop(0)

    def get(self, url, **kw):
        self.chiamate.append(url)
        return self.risposte.pop(0)


@pytest.fixture
def attese(monkeypatch):
    fatte = []
    monkeypatch.setattr(cache.time, "sleep", lambda s: fatte.append(s))
    return fatte


def test_retry_after(attese):
    assert cache.retry_after_s(Risposta(429, {"Retry-After": "7"})) == 7
    assert cache.retry_after_s(Risposta(429)) == cache.DEFAULT_RETRY_AFTER_S
    with pytest.raises(cache.RateLimitedError) as e:
        cache.rispetta_limite(Risposta(429, {"Retry-After": "3600"}), "x")
    assert e.value.definitivo and attese == []          # attesa troppo lunga: ci si ferma subito
    with pytest.raises(cache.RateLimitedError) as e:
        cache.rispetta_limite(Risposta(429, {"Retry-After": "5"}), "x")
    assert not e.value.definitivo and attese == [5.0]   # prima si aspetta quanto chiesto
    cache.rispetta_limite(Risposta(200), "x")            # risposta normale: niente


def test_download_aspetta_il_429(tmp_path, monkeypatch, attese):
    s = Sessione([Risposta(429, {"Retry-After": "9"}), Risposta(200, body=b'{"ok": 1}')])
    monkeypatch.setattr(cache, "session", lambda: s)
    cache.download("https://esempio.it/a", tmp_path / "a.json")
    assert (tmp_path / "a.json").read_bytes() == b'{"ok": 1}'
    assert attese == [9.0] and len(s.chiamate) == 2


def test_overpass_non_cambia_server_sul_429(tmp_path, monkeypatch, attese):
    s = Sessione([Risposta(429, {"Retry-After": "600"})] * 5)
    monkeypatch.setattr(cache, "session", lambda: s)
    monkeypatch.setattr(osm, "cache_path", lambda *p: tmp_path / p[-1])
    with pytest.raises(cache.DownloadError, match="non cambia server"):
        osm._overpass_fetch((13.0, 37.0, 13.01, 37.01), {"roads"}, None)
    assert len(s.chiamate) == 1                          # un solo server, una sola richiesta


def test_overpass_cambia_server_se_irraggiungibile(tmp_path, monkeypatch, attese):
    s = Sessione([Risposta(502), Risposta(502), Risposta(200, body=b'{"elements": []}')])
    monkeypatch.setattr(cache, "session", lambda: s)
    monkeypatch.setattr(osm, "cache_path", lambda *p: tmp_path / p[-1])
    assert osm._overpass_fetch((13.0, 37.0, 13.01, 37.01), {"roads"}, None) == {"elements": []}
    assert s.chiamate[0] != s.chiamate[-1]


def test_nominatim_cache_e_intervallo(tmp_path, monkeypatch):
    s = Sessione([Risposta(200, js=[{"lat": "37.5", "lon": "13.7", "display_name": "A"}])] * 3)
    monkeypatch.setattr(nominatim, "session", lambda: s)
    monkeypatch.setattr(nominatim, "cache_path", lambda *p: tmp_path / p[-1])
    t0 = time.monotonic()
    nominatim.cerca("Sanremo")
    nominatim.cerca("  Sanremo ")                        # stessa ricerca: dalla cache
    assert len(s.chiamate) == 1
    nominatim.cerca("Erice")
    assert len(s.chiamate) == 2
    assert time.monotonic() - t0 >= 1.0                  # mai più di una richiesta al secondo


def test_nessuna_chiamata_diretta_a_nominatim():
    radice = Path(__file__).resolve().parent.parent
    fuori = [p for d in ("app", "pipeline", "geo", "mesh", "export", "qa") for p in (radice / d).rglob("*.py")
             if "nominatim.openstreetmap.org" in p.read_text(encoding="utf-8") and p.name != "nominatim.py"]
    assert fuori == []
