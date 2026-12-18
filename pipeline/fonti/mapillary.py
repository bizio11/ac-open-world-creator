"""Foto stradali Mapillary (licenza CC BY-SA 4.0): servono a dare alle case vicine alla strada la loro
facciata vera, al posto di quella disegnata dal programma.

- Serve una chiave gratuita («client access token») dal pannello sviluppatori di Mapillary, da scrivere
  in config.ini, sezione [mapillary], voce token. Senza chiave tutto funziona come prima.
- Ricerca: GET https://graph.mapillary.com/images con bbox (lon min, lat min, lon max, lat max), riquadri
  più piccoli di 0,01 gradi quadrati; la chiave va nell'intestazione «Authorization: OAuth <chiave>».
- Per ogni foto servono posizione e orientamento calcolati da Mapillary (computed_geometry,
  computed_rotation, computed_compass_angle) e i parametri dell'obiettivo (camera_parameters: focale
  normalizzata, k1, k2, come in OpenSfM). Si usano solo foto prospettiche, non le panoramiche a 360°.
- Tutto resta in cache (cache/mapillary): ricerche per 30 giorni, immagini per sempre.
Nessun dato Google.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass

import numpy as np

from ..cache import DownloadError, RateLimitedError, cache_path, key_hash, rispetta_limite, session

log = logging.getLogger(__name__)

API = "https://graph.mapillary.com/images"
FIELDS = ("id,computed_geometry,computed_compass_angle,computed_rotation,camera_type,camera_parameters,"
          "width,height,is_pano,captured_at,on_foot,thumb_2048_url")
TILE_DEG = 0.009          # lato dei riquadri di ricerca (0,009² = 0,000081 gradi quadrati < 0,01)
MAX_AGE_S = 30 * 86400
ATTRIBUTION = ("Foto stradali per le facciate: Mapillary e i suoi contributori, licenza CC BY-SA 4.0 "
               "(https://www.mapillary.com)")


@dataclass
class Foto:
    id: str
    lonlat: tuple[float, float]
    compass: float | None          # gradi da nord in senso orario
    rotation: np.ndarray | None    # vettore asse-angolo (OpenSfM: mondo -> camera)
    focal: float                   # focale normalizzata (rispetto al lato maggiore)
    k1: float
    k2: float
    width: int
    height: int
    url: str
    captured_at: int
    on_foot: bool | None


def _parse(it: dict) -> Foto | None:
    if it.get("is_pano") or it.get("camera_type", "perspective") not in ("perspective", None):
        return None
    g = it.get("computed_geometry") or {}
    cp = it.get("camera_parameters") or []
    if g.get("type") != "Point" or not it.get("thumb_2048_url") or not it.get("width") or len(cp) < 1:
        return None
    rot = it.get("computed_rotation")
    return Foto(str(it["id"]), (float(g["coordinates"][0]), float(g["coordinates"][1])),
                it.get("computed_compass_angle"), np.asarray(rot, float) if rot and len(rot) == 3 else None,
                float(cp[0]), float(cp[1]) if len(cp) > 1 else 0.0, float(cp[2]) if len(cp) > 2 else 0.0,
                int(it["width"]), int(it["height"]), it["thumb_2048_url"], int(it.get("captured_at") or 0),
                it.get("on_foot"))


def _get(s, token: str, params: dict, url: str = API) -> dict:
    last = None
    for attempt in range(3):
        try:
            r = s.get(url, params=params, headers={"Authorization": f"OAuth {token}"}, timeout=(15, 60))
            rispetta_limite(r, "Mapillary")
            if r.status_code in (401, 403):
                raise DownloadError("chiave Mapillary non valida o scaduta (config.ini, sezione [mapillary])")
            if r.status_code >= 400:
                try:
                    code = (r.json().get("error") or {}).get("code")
                except ValueError:
                    code = None
                if code == 100:          # la ricerca non ha trovato abbastanza foto: riquadro (quasi) vuoto
                    log.info("Mapillary: ricerca senza risultati completi (codice 100)")
                    return {"data": []}
            r.raise_for_status()
            return r.json()
        except RateLimitedError as e:
            if e.definitivo:
                raise
            last = e                     # l'attesa chiesta dal server è già stata fatta
        except DownloadError:
            raise
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (attempt + 1))
    raise DownloadError(f"Mapillary non raggiungibile ({last})")


def search(bbox_ll, token: str, progress=None) -> list[Foto]:
    """Foto prospettiche nel riquadro lon/lat (diviso in riquadri piccoli, con cache)."""
    x0, y0, x1, y1 = bbox_ll
    xs = np.arange(x0, x1, TILE_DEG)
    ys = np.arange(y0, y1, TILE_DEG)
    tiles = [(a, b, min(a + TILE_DEG, x1), min(b + TILE_DEG, y1)) for a in xs for b in ys]
    s = session()
    seen: dict[str, Foto] = {}
    for i, t in enumerate(tiles):
        key = key_hash("q2:" + ",".join(f"{v:.5f}" for v in t))
        dest = cache_path("mapillary", f"{key}.json")
        if dest.exists() and time.time() - dest.stat().st_mtime < MAX_AGE_S:
            data = json.loads(dest.read_text(encoding="utf-8"))
        else:
            data = _get(s, token, {"bbox": ",".join(f"{v:.6f}" for v in t), "fields": FIELDS, "limit": 2000})
            dest.write_text(json.dumps(data), encoding="utf-8")
        for it in data.get("data", []):
            f = _parse(it)
            if f is not None:
                seen[f.id] = f
        if progress:
            progress((i + 1) / len(tiles), f"Mapillary: riquadro {i + 1} di {len(tiles)}")
    return list(seen.values())


def image(f: Foto) -> np.ndarray | None:
    """Immagine RGB (uint8) della foto, larga 2048 pixel (in cache)."""
    from io import BytesIO

    from PIL import Image
    dest = cache_path("mapillary", "img", f"{f.id}.jpg")
    if not (dest.exists() and dest.stat().st_size > 0):
        try:
            r = session().get(f.url, timeout=(15, 60))
            r.raise_for_status()
            tmp = dest.with_suffix(".part")
            tmp.write_bytes(r.content)
            tmp.replace(dest)
        except Exception as e:  # noqa: BLE001
            log.warning("foto Mapillary %s non scaricata: %s", f.id, e)
            return None
    try:
        return np.asarray(Image.open(BytesIO(dest.read_bytes())).convert("RGB"))
    except Exception:  # noqa: BLE001
        dest.unlink(missing_ok=True)
        return None


# ---------------------------------------------------------------------------
# oggetti riconosciuti nelle foto («map features»): cartelli, lampioni, pali
# ---------------------------------------------------------------------------
# GET https://graph.mapillary.com/map_features con bbox (< 0,01 gradi quadrati), limit fino a 5000.
# object_type è "traffic_sign" o "point"; object_value per i punti: object--street-light,
# object--support--pole, object--support--utility-pole; per i cartelli {categoria}--{nome}--{gruppo}
# (es. regulatory--stop--g1, warning--curve-left--g1). Nessun guardrail fra i punti di Mapillary.
MF_API = "https://graph.mapillary.com/map_features"
MF_FIELDS = "id,object_value,object_type,geometry,aligned_direction"
MF_ATTRIBUTION = ("Posizione di cartelli, lampioni e pali: Mapillary e i suoi contributori, licenza CC BY-SA 4.0 "
                  "(https://www.mapillary.com)")


@dataclass
class Oggetto:
    id: str
    value: str
    kind: str                       # "traffic_sign" o "point"
    lonlat: tuple[float, float]
    direction: float | None         # gradi da nord in senso orario: verso dove guarda l'oggetto


def _parse_feature(it: dict) -> Oggetto | None:
    g = it.get("geometry") or {}
    if g.get("type") != "Point" or not it.get("object_value"):
        return None
    d = it.get("aligned_direction")
    return Oggetto(str(it.get("id")), str(it["object_value"]), str(it.get("object_type") or ""),
                   (float(g["coordinates"][0]), float(g["coordinates"][1])),
                   float(d) if isinstance(d, (int, float)) else None)


def map_features(bbox_ll, token: str, progress=None) -> list[Oggetto]:
    """Oggetti Mapillary (cartelli e punti) nel riquadro lon/lat, in riquadri piccoli e con cache."""
    x0, y0, x1, y1 = bbox_ll
    tiles = [(a, b, min(a + TILE_DEG, x1), min(b + TILE_DEG, y1))
             for a in np.arange(x0, x1, TILE_DEG) for b in np.arange(y0, y1, TILE_DEG)]
    s = session()
    seen: dict[str, Oggetto] = {}
    for i, t in enumerate(tiles):
        key = key_hash("mf1:" + ",".join(f"{v:.5f}" for v in t))
        dest = cache_path("mapillary", f"mf_{key}.json")
        if dest.exists() and time.time() - dest.stat().st_mtime < MAX_AGE_S:
            data = json.loads(dest.read_text(encoding="utf-8"))
        else:
            data = _get(s, token, {"bbox": ",".join(f"{v:.6f}" for v in t), "fields": MF_FIELDS, "limit": 5000},
                        MF_API)
            dest.write_text(json.dumps(data), encoding="utf-8")
        for it in data.get("data", []):
            o = _parse_feature(it)
            if o is not None:
                seen[o.id] = o
        if progress:
            progress((i + 1) / len(tiles), f"Mapillary oggetti: riquadro {i + 1} di {len(tiles)}")
    return list(seen.values())
