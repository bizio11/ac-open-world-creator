"""Controllo degli aggiornamenti: guarda l'ultima release su GitHub, al massimo una volta al giorno.

Non scarica né installa niente: la pagina mostra solo un avviso con il link alla release. Se GitHub non risponde
(o non c'è Internet) il controllo fallisce in silenzio. Si disattiva con «controlla = no» in [aggiornamenti] di
config.ini.
"""
from __future__ import annotations

import json
import logging
import re
import time

from app import __version__
from pipeline.config import CACHE_DIR

log = logging.getLogger(__name__)
REPO = "bizio11/ac-open-world-creator"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
FILE = CACHE_DIR / "aggiornamenti.json"
OGNI_S = 24 * 3600


def _versione(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


def piu_nuova(remota: str, locale: str = __version__) -> bool:
    return _versione(remota) > _versione(locale)


def controlla(forza: bool = False) -> dict:
    """{"disponibile": bool, "versione": str, "url": str}; mai eccezioni."""
    vuoto = {"disponibile": False, "versione": __version__, "url": ""}
    try:
        if not forza and FILE.exists() and time.time() - FILE.stat().st_mtime < OGNI_S:
            d = json.loads(FILE.read_text(encoding="utf-8"))
        else:
            from pipeline.cache import session
            r = session().get(API, timeout=8, headers={"Accept": "application/vnd.github+json"})
            if r.status_code == 404:                     # nessuna release pubblicata
                d = {}
            else:
                r.raise_for_status()
                j = r.json()
                d = {"tag": str(j.get("tag_name", "")), "url": str(j.get("html_url", ""))}
            FILE.parent.mkdir(parents=True, exist_ok=True)
            FILE.write_text(json.dumps(d), encoding="utf-8")
    except Exception as e:  # noqa: BLE001 - il controllo è facoltativo
        log.info("Controllo aggiornamenti non riuscito: %s", e)
        return vuoto
    tag, url = d.get("tag", ""), d.get("url", "")
    if tag and piu_nuova(tag) and url.startswith(f"https://github.com/{REPO}/"):
        return {"disponibile": True, "versione": tag.lstrip("v"), "url": url}
    return vuoto
