"""Server FastAPI: pagina con la mappa e API per percorso, area e creazione della pista."""
from __future__ import annotations

import logging
import math
import threading
from collections import OrderedDict
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from shapely.geometry import Polygon

from app import content_manager
from app.sicurezza import LocalOnly
from geo.percorso import RoadGraph, RouteError, roads_in_polygon
from geo.proiezione import LocalFrame
from pipeline import crea
from pipeline.cache import DownloadError
from pipeline.config import OUTPUT_DIR, load_settings
from pipeline.fonti import osm
from pipeline import firma
from pipeline.job import Job, JobManager, Phase
from pipeline.progetto import Richiesta, bbox_of, expand_bbox_m, slugify

log = logging.getLogger(__name__)
WEB = Path(__file__).parent / "web"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="AC open world creator", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(LocalOnly, port=load_settings().port)
app.mount("/static", StaticFiles(directory=WEB), name="static")
app.mount("/output", StaticFiles(directory=OUTPUT_DIR), name="output")
jobs = JobManager()


@app.middleware("http")
async def no_cache_static(request, call_next):
    # la pagina cambia a ogni aggiornamento del programma: il browser non deve tenerne copie vecchie
    resp = await call_next(request)
    if request.url.path.startswith(("/static/", "/output/")):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


class PuntiIn(BaseModel):
    punti: list[list[float]]
    nodi: list[int] = []          # tratti scelti dall'utente (nodi OSM in ordine): percorso esatto
    anello: bool = False
    sterrate: bool = False


class TrattiIn(BaseModel):
    sud: float
    ovest: float
    nord: float
    est: float
    sterrate: bool = False


class AreaIn(BaseModel):
    poligono: list[list[float]]
    sterrate: bool = False


class ZonaIn(BaseModel):
    lat: float
    lon: float


@app.get("/")
def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/config")
def config():
    from app import __version__
    from pipeline.fonti import ortofoto
    s = load_settings()
    return {"google_api_key": s.google_api_key, "centro": [41.9, 12.5], "zoom": 6,
            "versione": VERSIONE, "versione_programma": __version__,
            "content_manager": content_manager.installato(),
            "aggiornamenti": s.controlla_aggiornamenti,
            "fonti": [_fonte_mappa(p) for p in ortofoto.PROVIDERS], "crediti": _crediti()}


# la pagina web viene letta dal disco a ogni apertura, il programma invece resta in memoria finché non lo
# si riavvia: se le due versioni non coincidono la pagina chiede di riavviare (vedi app.js)
VERSIONE = 11


def _fonte_mappa(p) -> dict:
    """Foto aerea come strato della mappa nel browser (stesso servizio che usa la pipeline)."""
    d = {"id": p.id, "label": p.label, "attribution": p.attribution, "extent": list(p.extent_ll)}
    if hasattr(p, "layers"):
        d.update(tipo="wms", strati=[list(x) for x in p.layers])
    else:
        d.update(tipo="arcgis", url=p.url)
    return d


def _crediti() -> list[str]:
    from geo import regioni
    from pipeline.fonti import dem, ortofoto
    out = ["Strade, edifici, uso del suolo: © OpenStreetMap contributors, ODbL (openstreetmap.org/copyright)",
           dem.TINITALY.attribution, regioni.ATTRIBUTION]
    out += [p.attribution for p in ortofoto.PROVIDERS]
    out += ["Copernicus DEM GLO-30 (riserva) e ESA WorldCover; Overture Maps buildings (ODbL)",
            "Leaflet 1.9.4 (BSD-2-Clause) · three.js r160 (MIT)"]
    return out


@app.get("/api/regioni")
def regioni_italia():
    """Le 20 regioni con i loro confini e cosa si ottiene in ognuna (foto aerea aperta, altimetria)."""
    import json
    from geo import regioni
    from pipeline.fonti import ortofoto
    out = []
    for r in regioni.regioni():
        prov = [p for p in ortofoto.PROVIDERS if p.regione == r.cod
                or (p.provincia and r.cod == 4)]          # Trentino-Alto Adige: le due province autonome
        if not prov:
            livello = "generato"
        elif any(p.parziale for p in prov):
            livello = "parziale"
        else:
            livello = "foto"
        c = r.geom.representative_point()
        out.append({"cod": r.cod, "nome": r.nome, "livello": livello,
                    "foto": [f"{p.label}" for p in prov],
                    "dem": "SITR 2 m · TINITALY 10 m" if r.cod == 19 else "TINITALY 10 m (INGV)",
                    "bbox": [round(v, 4) for v in r.geom.bounds], "centro": [round(c.x, 4), round(c.y, 4)]})
    return {"regioni": out, "geojson": json.loads(regioni.geojson_text())}


# --------------------------------------------------------------------------
# Preparazione dei dati OSM della regione (solo la prima volta)
# --------------------------------------------------------------------------

def _region_at(lat: float, lon: float):
    d = 0.001
    return osm.region_for_bbox((lon - d, lat - d, lon + d, lat + d))


@app.get("/api/zona")
def zona(lat: float, lon: float):
    try:
        r = _region_at(lat, lon)
    except DownloadError as e:
        return {"coperta": False, "pronta": True, "messaggio": f"Indice Geofabrik non raggiungibile ({e}): "
                "userò Overpass"}
    if r is None:
        return {"coperta": False, "pronta": True, "messaggio": "Zona fuori dagli estratti italiani: userò Overpass"}
    j = jobs.running("prepara_osm")
    return {"coperta": True, "regione": r.name, "pronta": osm.region_ready(r),
            "job_id": j.id if j else None}


@app.get("/api/cerca")
def cerca(q: str):
    """Ricerca di un luogo con Nominatim (OpenStreetMap): serve solo a spostare la mappa."""
    from pipeline.cache import session
    try:
        r = session().get("https://nominatim.openstreetmap.org/search",
                          params={"q": q, "format": "json", "limit": 5, "countrycodes": "it"}, timeout=20)
        r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"Ricerca non disponibile: {e}") from e
    from geo import regioni
    out = []
    for x in r.json():
        lat, lon = float(x["lat"]), float(x["lon"])
        reg = regioni.regione_at(lon, lat)
        out.append({"nome": x["display_name"], "lat": lat, "lon": lon, "regione": reg.cod if reg else None})
    return out


@app.post("/api/zona/prepara")
def prepara(z: ZonaIn):
    r = _region_at(z.lat, z.lon)
    if r is None or osm.region_ready(r):
        return {"job_id": None}
    j = jobs.running("prepara_osm")
    if j:
        return {"job_id": j.id}
    job = Job("prepara_osm", [Phase("osm", f"Preparo i dati OSM: {r.name}", 1)])

    def fn(job: Job):
        p = job.begin("osm")
        osm.prepare_region(r, lambda f, m: (p(f, m)))
        return {"regione": r.name}
    jobs.start(job, fn)
    return {"job_id": job.id}


# --------------------------------------------------------------------------
# Percorso e area
# --------------------------------------------------------------------------

_graphs: OrderedDict[tuple, tuple[RoadGraph, osm.OsmData]] = OrderedDict()
_graph_lock = threading.Lock()
GRID = 0.02


def _graph_for(latlon: list[list[float]], sterrate: bool) -> tuple[RoadGraph, osm.OsmData]:
    bb = expand_bbox_m(bbox_of(latlon), crea.ROUTE_SEARCH_MARGIN_M)
    key_bb = (math.floor(bb[0] / GRID) * GRID, math.floor(bb[1] / GRID) * GRID,
              math.ceil(bb[2] / GRID) * GRID, math.ceil(bb[3] / GRID) * GRID)
    key = tuple(round(v, 4) for v in key_bb) + (sterrate,)
    with _graph_lock:
        for k, v in _graphs.items():
            if k[4] == sterrate and k[0] <= key[0] and k[1] <= key[1] and k[2] >= key[2] and k[3] >= key[3]:
                _graphs.move_to_end(k)
                return v
        try:
            data = osm.load_bbox(key_bb, kinds=("highways",), allow_download=False)
        except osm.RegionNotReady as e:
            raise HTTPException(409, f"{e}. Attendi che la preparazione finisca.") from e
        except DownloadError as e:
            raise HTTPException(503, f"Dati OSM non disponibili: {e}") from e
        g = RoadGraph(data.highways, LocalFrame.for_bbox(key_bb), include_extra=sterrate)
        _graphs[key] = (g, data)
        while len(_graphs) > 4:
            _graphs.popitem(last=False)
        return g, data


MAX_VISTA_GRADI = 0.08    # oltre (circa 7 km) i tratti sarebbero troppi da disegnare: si chiede di avvicinare


@app.post("/api/tratti")
def tratti(inp: TrattiIn):
    """Tratti di strada (fra due incroci) visibili sulla mappa: l'utente li clicca uno dopo l'altro."""
    if inp.nord - inp.sud > MAX_VISTA_GRADI or inp.est - inp.ovest > MAX_VISTA_GRADI * 1.3:
        return {"tratti": [], "troppo_lontano": True}
    g, _ = _graph_for([[inp.sud, inp.ovest], [inp.nord, inp.est]], inp.sterrate)
    return {"tratti": g.segments((inp.ovest, inp.sud, inp.est, inp.nord)), "troppo_lontano": False}


@app.post("/api/percorso")
def percorso(inp: PuntiIn):
    if len(inp.punti) < 2:
        return {"coordinate": [], "lunghezza_m": 0, "avvisi": [], "punti_agganciati": []}
    try:
        g, _ = _graph_for(inp.punti, inp.sterrate)
        r = g.route_from_nodes(inp.nodi, loop=inp.anello) if inp.nodi else             g.route([(p[1], p[0]) for p in inp.punti], loop=inp.anello)
    except RouteError as e:
        raise HTTPException(422, str(e)) from e
    return {"coordinate": [[float(lat), float(lon)] for lon, lat in r.lonlat],
            "lunghezza_m": r.length_m, "anello": r.closed, "avvisi": r.warnings,
            "punti_agganciati": r.snapped_points}


@app.post("/api/area")
def area(inp: AreaIn):
    if len(inp.poligono) < 3:
        raise HTTPException(422, "Servono almeno 3 punti")
    g, data = _graph_for(inp.poligono, inp.sterrate)
    poly = Polygon([(p[1], p[0]) for p in inp.poligono])
    if not poly.is_valid:
        poly = poly.buffer(0)
    roads, total = roads_in_polygon(data.highways, poly, g.frame, include_extra=inp.sterrate)
    return {"strade": [[[float(lat), float(lon)] for lon, lat in r] for r in roads],
            "lunghezza_m": total, "n_strade": len(roads)}


# --------------------------------------------------------------------------
# Creazione della pista
# --------------------------------------------------------------------------

@app.get("/api/destinazione")
def destinazione(nome: str, cartella: str = ""):
    """Dove verrà installata la pista e se esiste già una pista con lo stesso nome."""
    from export import installa
    slug = slugify(nome)
    tracks = Path(cartella) if cartella else installa.tracks_dir()
    if tracks is None:
        return {"slug": slug, "trovata": False, "tracks": "", "cartella": "", "esiste": False, "nostra": False,
                "valida": False}
    st = installa.check_destination(tracks, slug)
    return {"slug": slug, "trovata": True, "tracks": str(tracks), **st}


@app.post("/api/sfoglia")
def sfoglia(d: dict):
    """Apre la finestra di Windows per scegliere una cartella (sul PC dove gira il programma)."""
    import subprocess
    import sys
    start = d.get("iniziale") or ""
    code = ("import tkinter as tk, tkinter.filedialog as fd, sys;"
            "r=tk.Tk(); r.withdraw(); r.attributes('-topmost', True);"
            "p=fd.askdirectory(title='Scegli la cartella content\\\\tracks di Assetto Corsa', "
            "initialdir=sys.argv[1] or None, mustexist=True);"
            "print(p or '')")
    try:
        out = subprocess.run([sys.executable, "-c", code, start], capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return {"cartella": ""}
    p = out.stdout.strip()
    return {"cartella": str(Path(p)) if p else ""}


# --------------------------------------------------------------------------
# Editor del tracciato
# --------------------------------------------------------------------------

@app.get("/editor")
def editor_page():
    return FileResponse(WEB / "editor.html")


@app.get("/api/piste")
def piste():
    from app import editor
    return editor.list_tracks()


@app.get("/api/editor/{slug}")
def editor_dati(slug: str):
    from app import editor
    try:
        meta, blob = editor.build(slug)
    except FileNotFoundError as e:
        raise HTTPException(404, "Pista non trovata (o creata con una versione vecchia: rifalla una volta)") from e
    except firma.FirmaNonValida as e:
        raise HTTPException(403, f"{e}: per sicurezza l'editor apre solo piste create su questo PC") from e
    return Response(editor.pack(meta, blob), media_type="application/octet-stream")


@app.post("/api/editor/{slug}/rigenera")
def editor_rigenera(slug: str, d: dict):
    """Ricrea la pista con le modifiche dell'editor (stessa richiesta, più correzioni)."""
    from app import editor
    try:
        work = editor._work(slug)
    except FileNotFoundError as e:
        raise HTTPException(404, "Pista non trovata") from e
    base = editor._request(work)
    if not base:
        raise HTTPException(404, "Richiesta originale non trovata")
    for k in ("correzioni", "ponti_manuali", "senza_ponte", "laterali_aperte"):
        base[k] = d.get(k, [])
    if "barriere_tolte_xy" in d or "barriere_aggiunte_xy" in d:
        base["barriere_tolte"], base["barriere_aggiunte"] = editor.barrier_edits(
            slug, d.get("barriere_tolte_xy"), d.get("barriere_aggiunte_xy"))
    base["installa"] = bool(d.get("installa", base.get("installa", True)))
    base["sovrascrivi"] = bool(d.get("sovrascrivi", False))
    return crea_pista(base)


@app.post("/api/crea")
def crea_pista(d: dict):
    req = Richiesta.from_dict(d)
    try:
        req.validate()
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if jobs.running("crea"):
        raise HTTPException(409, "C'è già una pista in preparazione: attendi che finisca")
    if req.installa:
        from export import installa
        tracks = Path(req.destinazione) if req.destinazione else installa.tracks_dir()
        if tracks is None or not tracks.is_dir():
            raise HTTPException(422, "Cartella di destinazione non valida: scegline una con «Sfoglia…»")
        st = installa.check_destination(tracks, req.slug)
        if st["esiste"] and not st["nostra"]:
            raise HTTPException(409, f"In quella cartella c'è già una pista «{req.slug}» non creata da questo "
                                "programma: scegli un altro nome.")
        if st["esiste"] and not req.sovrascrivi:
            raise HTTPException(409, f"Esiste già la pista «{req.slug}»: conferma la sostituzione o cambia nome.")
    job = Job("crea", crea.phases(req.installa))
    jobs.start(job, lambda j: crea.run(j, req))
    return {"job_id": job.id}


@app.get("/api/aggiornamento")
def aggiornamento():
    from app import aggiornamenti
    if not load_settings().controlla_aggiornamenti:
        return {"disponibile": False}
    return aggiornamenti.controlla()


class CmIn(BaseModel):
    slug: str


@app.post("/api/cm/apri")
def cm_apri(d: CmIn):
    """Apre Content Manager sulla pagina Quick Drive con la pista già scelta."""
    try:
        return {"aperto": content_manager.apri(d.slug)}
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@app.get("/api/job/{job_id}")
def job_status(job_id: str, log_from: int = 0):
    j = jobs.get(job_id)
    if not j:
        raise HTTPException(404, "Lavoro non trovato")
    return j.to_dict(log_from)


@app.post("/api/job/{job_id}/annulla")
def job_cancel(job_id: str):
    return {"ok": jobs.cancel(job_id)}
