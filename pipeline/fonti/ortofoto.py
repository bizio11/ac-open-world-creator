"""Ortofoto (foto aeree) con licenza aperta, per colorare il terreno con i veri campi, sentieri e boschi.

Fornitori (solo dati aperti, nessun dato Google; vedi docs/fonti_dati.md):
- Sicilia: SITR, ortofoto 2022 a 20 cm (ArcGIS ImageServer), CC BY 4.0;
- Alto Adige: Provincia autonoma di Bolzano, ortofoto 2023 a 20 cm (WMS), CC BY 4.0;
- Trentino: Provincia autonoma di Trento, ortofoto 2015 a 20 cm (WMS), CC BY 2.5 Italia;
- Friuli Venezia Giulia: true ortofoto 2017-2020 (WMS, IRDAT), CC BY 4.0;
- Emilia-Romagna: voli regionali RER 2025-26, 2023-24 e 2022 a 20 cm (WMS), CC BY 4.0. Ogni volo copre
  una parte della regione: per ogni blocco si prova il più recente e si riempie con i precedenti.
Altrove (le ortofoto AGEA delle altre regioni non hanno una licenza aperta) il programma usa le texture
generate dall'uso del suolo. Per aggiungere una regione basta un nuovo `Provider` in PROVIDERS e una
verifica con `python -m tools.verifica_fonti` (vedi CONTRIBUTING.md).

Tutti i servizi si interrogano in EPSG:3857 a blocchi piccoli (le richieste grandi vanno in timeout) e
ogni blocco resta in cache: un'interruzione riparte da dove era arrivata.
"""
from __future__ import annotations

import io
import logging
import math
import time
from dataclasses import dataclass

import numpy as np
from PIL import Image

from ..cache import DownloadError, RateLimitedError, cache_path, key_hash, rispetta_limite, session

log = logging.getLogger(__name__)

BLOCK = 1000          # pixel per lato di ogni richiesta: pezzi piccoli = il server risponde in pochi secondi
PARALLEL = 3          # richieste contemporanee (poche, per non sovraccaricare i servizi pubblici)
TRIES = 4             # tentativi per blocco prima di rinunciare all'ortofoto
TIMEOUT = (15, 90)   # secondi: connessione, attesa della risposta


def _empty_mask(a: np.ndarray) -> np.ndarray:
    """Pixel senza foto: fuori copertura i servizi restituiscono nero o bianco uniforme."""
    return (a.max(axis=2) <= 3) | (a.min(axis=2) >= 252)


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    attribution: str
    extent_ll: tuple[float, float, float, float]      # lon0, lat0, lon1, lat1 (riquadro della copertura)
    max_empty: float = 0.10                           # oltre questa quota di pixel vuoti: niente ortofoto
    regione: int = 0                                  # codice ISTAT della regione coperta
    provincia: int = 0                                # oppure della provincia autonoma (21 Bolzano, 22 Trento)
    anno: str = ""
    parziale: bool = False                            # copre solo una parte della regione

    def covers(self, lon: float, lat: float) -> bool:
        x0, y0, x1, y1 = self.extent_ll
        if not (x0 <= lon <= x1 and y0 <= lat <= y1):
            return False
        from geo import regioni
        if self.provincia:
            a = regioni.provincia_autonoma_at(lon, lat)
            return a is not None and a.cod == self.provincia
        if self.regione:
            a = regioni.regione_at(lon, lat)
            return a is not None and a.cod == self.regione
        return True

    def requests(self, bbox: str, w: int, h: int) -> list[tuple[str, dict, str]]:
        """(url, parametri, chiave di cache) da provare in ordine per un blocco."""
        raise NotImplementedError


@dataclass(frozen=True)
class ArcGisImage(Provider):
    url: str = ""

    def requests(self, bbox, w, h):
        return [(self.url, {"bbox": bbox, "bboxSR": 3857, "imageSR": 3857, "size": f"{w},{h}", "format": "jpg",
                            "compressionQuality": 90, "f": "image",
                            "interpolation": "RSP_BilinearInterpolation"}, self.id)]


@dataclass(frozen=True)
class Wms(Provider):
    layers: tuple[tuple[str, str], ...] = ()          # (url, layer) dal più recente al più vecchio

    def requests(self, bbox, w, h):
        return [(url, {"service": "WMS", "request": "GetMap", "version": "1.3.0", "layers": layer, "styles": "",
                       "CRS": "EPSG:3857", "bbox": bbox, "width": w, "height": h, "format": "image/jpeg"},
                 f"{self.id}:{layer}") for url, layer in self.layers]


SITR = ArcGisImage(
    id="sitr2022", label="Ortofoto SITR 2022 (Sicilia)",
    attribution=("Ortofoto 2022 - Regione Siciliana, S.I.T.R. (Sistema Informativo Territoriale Regionale), "
                 "licenza CC BY 4.0 secondo l'avviso generale SITR"),
    extent_ll=(11.82, 35.48, 15.67, 38.85), max_empty=0.5,       # il mare torna bianco: si accetta
    regione=19, anno="2022",
    url=("https://map.sitr.regione.sicilia.it/gis/rest/services/ortofoto/ortofoto_2022_20cm_sicilia/"
         "ImageServer/exportImage"))
BOLZANO = Wms(
    id="bz2023", label="Ortofoto 2023 Provincia di Bolzano",
    attribution="Ortofoto 2023 - Provincia autonoma di Bolzano - Alto Adige, licenza CC BY 4.0",
    extent_ll=(10.38, 46.21, 12.48, 47.10), provincia=21, anno="2023",
    layers=(("https://geoservices.buergernetz.bz.it/mapproxy/ows", "p_bz-Orthoimagery:Aerial-2023-RGB"),))
EMILIA_ROMAGNA = Wms(
    id="rer", label="Ortofoto RER (Emilia-Romagna)",
    attribution="Ortofoto RER 2022-2026 - Regione Emilia-Romagna, licenza CC BY 4.0",
    extent_ll=(9.19, 43.73, 12.76, 45.14), regione=8, anno="2022-2026", parziale=True,
    layers=(("https://servizigis.regione.emilia-romagna.it/wms/rer2025_26_rgb", "RER2025_26_RGB"),
            ("https://servizigis.regione.emilia-romagna.it/wms/rer2023_24_rgb", "RER2023_24_RGB"),
            ("https://servizigis.regione.emilia-romagna.it/wms/rer2022_rgb", "RER2022_RGB")))
TRENTO = Wms(
    id="tn2015", label="Ortofoto 2015 Provincia di Trento",
    attribution=("Ortofoto Digitale 2015 - PAT, Provincia autonoma di Trento, Ufficio Sistemi Informativi, "
                 "Servizio Geologico, licenza CC BY 2.5 Italia"),
    extent_ll=(10.44, 45.66, 11.98, 46.54), provincia=22, anno="2015",
    layers=(("https://siat.provincia.tn.it/geoserver/stem/ecw-rgb-2015/wms", "ecw-rgb-2015"),))
FRIULI = Wms(
    id="fvg1720", label="True ortofoto FVG 2017-2020",
    attribution=("True ortofoto 2017-2020 - Regione autonoma Friuli Venezia Giulia (IRDAT), "
                 "licenza CC BY 4.0"),
    extent_ll=(12.31, 45.57, 13.93, 46.66), regione=6, anno="2017-2020",
    layers=(("https://irdat-ortofoto.regione.fvg.it/geoserver/ows", "ortofoto:trueorto_FVG_1720"),))
PROVIDERS: tuple[Provider, ...] = (SITR, BOLZANO, TRENTO, EMILIA_ROMAGNA, FRIULI)
# compatibilità: attribuzione della fonte storica (Sicilia)
ATTRIBUTION = SITR.attribution


def provider_for(lon: float, lat: float) -> Provider | None:
    """Il fornitore che copre il punto (il centro della zona), o None."""
    return next((p for p in PROVIDERS if p.covers(lon, lat)), None)


def _get_image(url: str, params: dict, dest) -> np.ndarray:
    if dest.exists() and dest.stat().st_size > 0:
        try:
            return np.asarray(Image.open(dest).convert("RGB"))
        except Exception:  # noqa: BLE001 - file rovinato: si riscarica
            dest.unlink(missing_ok=True)
    s = session()
    last = None
    for attempt in range(TRIES):
        try:
            resp = s.get(url, params=params, timeout=TIMEOUT)
            rispetta_limite(resp, "ortofoto")
            resp.raise_for_status()
            if "image" not in resp.headers.get("content-type", "image"):
                raise DownloadError(f"il servizio non ha restituito un'immagine: {resp.text[:120]!r}")
            im = Image.open(io.BytesIO(resp.content)).convert("RGB")
            tmp = dest.with_suffix(".part")
            tmp.write_bytes(resp.content)
            tmp.replace(dest)
            return np.asarray(im)
        except RateLimitedError as e:
            if e.definitivo:
                raise
            last = e                     # l'attesa chiesta dal server è già stata fatta
            continue
        except Exception as e:  # noqa: BLE001
            last = e
            log.warning("ortofoto: blocco non arrivato (tentativo %d di %d): %s", attempt + 1, TRIES, e)
            time.sleep(2 * (attempt + 1))
    raise DownloadError(f"ortofoto non raggiungibile ({last})")


def _block(prov: Provider, bb, w: int, h: int) -> np.ndarray:
    """Un blocco del mosaico: il primo strato del fornitore, i buchi riempiti dagli strati successivi.
    Ogni risposta resta in cache appena arriva: se si interrompe si riparte da lì."""
    bbox = ",".join(f"{v:.2f}" for v in bb)
    out = None
    for url, params, key in prov.requests(bbox, w, h):
        # la chiave storica del SITR resta quella di prima, così la cache già scaricata si riusa
        k = f"{bbox}:{w}x{h}" if prov is SITR else f"{key}:{bbox}:{w}x{h}"
        a = _get_image(url, params, cache_path("ortofoto", "blocchi", f"{key_hash(k)}.jpg"))
        a = a[:h, :w]
        if out is None:
            out = a.copy()
        else:
            hole = _empty_mask(out)
            out[hole] = a[hole]
        if not _empty_mask(out).any():
            break
    return out


def _to3857():
    from pyproj import Transformer
    return Transformer.from_crs(4326, 3857, always_xy=True)


STRIP = 256          # righe ricampionate per volta: la memoria resta piccola anche su tracciati lunghi


def _resample(mosaic: np.ndarray, frame, tr, cx: np.ndarray, cy: np.ndarray, bx0: float, by1: float,
              mres: float) -> np.ndarray:
    """Ricampiona il mosaico (EPSG:3857) sulla griglia locale, bilineare, a strisce di STRIP righe.
    Tutto in una volta servivano 7-8 tabelle di coordinate grandi quanto l'immagine (oltre 10 GB su un
    tracciato di 15 km): il programma si chiudeva senza messaggi."""
    from scipy.ndimage import map_coordinates
    H, W = len(cy), len(cx)
    out = np.empty((H, W, 3), np.uint8)
    chans = [np.ascontiguousarray(mosaic[..., ch]) for ch in range(3)]
    for r in range(0, H, STRIP):
        ys = cy[r:r + STRIP]
        gx, gy = np.meshgrid(cx, ys)
        gll = frame.local_array_to_lonlat(np.column_stack([gx.ravel(), gy.ravel()]))
        px, py = tr.transform(gll[:, 0], gll[:, 1])
        coords = [(by1 - np.asarray(py)) / mres - 0.5, (np.asarray(px) - bx0) / mres - 0.5]
        for ch in range(3):
            v = map_coordinates(chans[ch], coords, order=1, mode="nearest", output=np.float32)
            out[r:r + len(ys), :, ch] = np.clip(v, 0, 255).reshape(len(ys), W).astype(np.uint8)
    return out


def fetch(frame, bounds: tuple[float, float, float, float], res: float, progress=None) -> np.ndarray | None:
    """Immagine RGB (uint8, righe da nord a sud) che copre `bounds` (coordinate locali in metri) con
    pixel di `res` metri. None se la zona è fuori dalla Sicilia o il servizio non risponde."""
    img, _ = fetch_with_source(frame, bounds, res, progress)
    return img


def fetch_with_source(frame, bounds: tuple[float, float, float, float], res: float, progress=None
                      ) -> tuple[np.ndarray | None, Provider | None]:
    """Come fetch, e in più il fornitore usato (per l'attribuzione nei crediti della pista)."""
    x0, y0, x1, y1 = bounds
    W = int(math.ceil((x1 - x0) / res))
    H = int(math.ceil((y1 - y0) / res))
    clon, clat = frame.to_lonlat((x0 + x1) / 2, (y0 + y1) / 2)
    prov = provider_for(float(clon), float(clat))
    if prov is None:
        return None, None
    tag = "" if prov is SITR else f"{prov.id},"
    key = key_hash(f"{tag}{frame.lon0:.6f},{frame.lat0:.6f},{x0:.1f},{y0:.1f},{x1:.1f},{y1:.1f},{res:.3f}")
    dest = cache_path("ortofoto", f"{key}.png")
    if dest.exists():
        return np.asarray(Image.open(dest).convert("RGB")), prov

    # punti della griglia locale -> EPSG:3857
    tr = _to3857()
    cx = x0 + (np.arange(W) + 0.5) * res
    cy = y1 - (np.arange(H) + 0.5) * res
    corners = np.array([[x0, y0], [x1, y0], [x0, y1], [x1, y1]])
    ll = frame.local_array_to_lonlat(corners)
    mx, my = tr.transform(ll[:, 0], ll[:, 1])
    m = 60.0
    bx0, by0, bx1, by1 = mx.min() - m, my.min() - m, mx.max() + m, my.max() + m
    # pixel del mosaico in 3857: 0,6 m a terra = 0,6 / cos(lat) in unità 3857
    k = 1.0 / math.cos(math.radians(frame.lat0))
    mres = res * k
    MW = int(math.ceil((bx1 - bx0) / mres))
    MH = int(math.ceil((by1 - by0) / mres))
    mosaic = np.zeros((MH, MW, 3), np.uint8)
    blocks = [(r, c) for r in range(0, MH, BLOCK) for c in range(0, MW, BLOCK)]
    if progress:
        progress(0.0, f"Ortofoto: 0 blocchi di {len(blocks)}")

    def one(rc):
        r, c = rc
        h, w = min(BLOCK, MH - r), min(BLOCK, MW - c)
        bb = (bx0 + c * mres, by1 - (r + h) * mres, bx0 + (c + w) * mres, by1 - r * mres)
        return r, c, h, w, _block(prov, bb, w, h)

    from concurrent.futures import ThreadPoolExecutor, as_completed
    with ThreadPoolExecutor(max_workers=PARALLEL) as ex:
        futs = [ex.submit(one, rc) for rc in blocks]
        try:
            for i, fu in enumerate(as_completed(futs)):
                r, c, h, w, a = fu.result()
                mosaic[r:r + a.shape[0], c:c + a.shape[1]] = a[:h, :w]
                if progress:
                    progress((i + 1) / len(blocks), f"Ortofoto: {i + 1} blocchi di {len(blocks)}")
        except Exception:
            for fu in futs:
                fu.cancel()
            raise

    out = _resample(mosaic, frame, tr, cx, cy, bx0, by1, mres)
    del mosaic
    # fuori dalla copertura i servizi restituiscono nero o bianco uniforme: oltre la soglia niente ortofoto
    # (i pochi pixel vuoti rimasti si ricostruiscono dai dintorni, come strada e case: vedi crea._ortofoto)
    empty = sum(int(_empty_mask(out[r:r + STRIP]).sum()) for r in range(0, H, STRIP))
    if empty > prov.max_empty * H * W:
        log.info("ortofoto %s: %.0f%% della zona senza foto, si usano le texture generate",
                 prov.id, 100 * empty / (H * W))
        return None, prov
    Image.fromarray(out).save(dest)
    return out, prov
