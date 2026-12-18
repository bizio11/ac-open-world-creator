"""Nominatim (OpenStreetMap): ricerca dei luoghi e nome del comune.

Regole d'uso di nominatim.openstreetmap.org (https://operations.osmfoundation.org/policies/nominatim/),
rispettate qui per tutto il programma:
- al massimo 1 richiesta al secondo (qui 1 ogni 1,1 s, condivisa fra tutti i thread);
- User-Agent che identifica il programma (pipeline.config.USER_AGENT);
- risultati in cache: la stessa ricerca non viene ripetuta (30 giorni su disco);
- niente ricerca mentre si scrive (la pagina cerca solo quando si preme Invio);
- se il server risponde 429 si aspetta quanto chiede e non si insiste.
"""
from __future__ import annotations

import json
import time

from .cache import Intervallo, cache_path, key_hash, rispetta_limite, session

BASE = "https://nominatim.openstreetmap.org"
CACHE_S = 30 * 24 * 3600
TIMEOUT = 20
_intervallo = Intervallo(1.1)


def _get(path: str, params: dict) -> object:
    key = key_hash(path + json.dumps(params, sort_keys=True))
    dest = cache_path("nominatim", key + ".json")
    if dest.exists() and time.time() - dest.stat().st_mtime < CACHE_S:
        try:
            return json.loads(dest.read_text(encoding="utf-8"))
        except ValueError:
            dest.unlink(missing_ok=True)
    with _intervallo:
        r = session().get(BASE + path, params=params, timeout=TIMEOUT)
    rispetta_limite(r, "Nominatim")
    r.raise_for_status()
    data = r.json()
    tmp = dest.with_suffix(".part")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(dest)
    return data


def cerca(q: str) -> list[dict]:
    q = " ".join(q.split())[:200]
    return _get("/search", {"q": q, "format": "json", "limit": 5, "countrycodes": "it"})


def inversa(lat: float, lon: float, zoom: int = 10) -> dict:
    # 4 decimali (~10 m): punti quasi uguali usano la stessa risposta in cache
    return _get("/reverse", {"lat": round(lat, 4), "lon": round(lon, 4), "format": "json", "zoom": zoom})
