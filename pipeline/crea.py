"""Pipeline completa: dati -> strada -> terreno -> kn5 -> controlli -> installazione in AC."""
from __future__ import annotations

import json
import math
import shutil
import time
from pathlib import Path

import numpy as np
import rasterio
from shapely.geometry import Polygon, box

from export import installa, pista
from geo.percorso import STUB_M, RoadGraph, side_stubs
from geo.proiezione import LocalFrame
from mesh import edifici as mesh_edifici
from mesh import alberi, arredo, oggetti, ponti, scenografia, sfondo, sovrappassi, strada, terreno, traguardo
from qa import anteprima3d, controlli

from . import anteprima2d
from .cache import session
from .config import OUTPUT_DIR, load_settings
from .fonti import dem as demmod
from .fonti import copertura, mapillary, ortofoto, osm
from .fonti import edifici as edificimod
from .job import Job, Phase
from .progetto import Richiesta, bbox_of, expand_bbox_m

ROUTE_SEARCH_MARGIN_M = 1500.0
TERRAIN_MARGIN_M = 300.0
MAX_DEM_CELLS = 40_000_000


def phases(installa_ac: bool = True) -> list[Phase]:
    ph = [
        Phase("osm", "Dati OpenStreetMap", 2),
        Phase("percorso", "Tracciato sulle strade", 1),
        Phase("dem", "Altimetria", 4),
        Phase("strada", "Strada: forma, larghezze, profilo", 1),
        Phase("paesaggio", "Paesaggio: campi, prati, boschi", 1),
        Phase("terreno", "Terreno raccordato alla strada", 2),
        Phase("edifici", "Edifici", 3),
        Phase("arredo", "Guardrail, strisce e paletti", 0.5),
        Phase("alberi", "Alberi", 1),
        Phase("sfondo", "Sfondo: paese e paesaggio lontano", 4),
        Phase("ortofoto", "Ortofoto regionale sul terreno", 2),
        Phase("oggetti", "Partenze e cronometraggio", 0.3),
        Phase("anteprime", "Immagini di anteprima", 2),
        Phase("export", "Scrittura del file kn5 e della cartella", 1.5),
        Phase("controlli", "Controlli automatici", 1),
    ]
    if installa_ac:
        ph.append(Phase("installa", "Installazione in Assetto Corsa", 0.5))
    return ph


def _comune(lat: float, lon: float) -> str:
    """Nome del comune (Nominatim, OpenStreetMap). Serve solo per ui_track.json."""
    try:
        r = session().get("https://nominatim.openstreetmap.org/reverse",
                          params={"lat": lat, "lon": lon, "format": "json", "zoom": 10}, timeout=15)
        a = r.json().get("address", {})
        name = a.get("city") or a.get("town") or a.get("village") or a.get("municipality") or ""
        prov = a.get("county", "")
        reg = a.get("state", "")
        return ", ".join(x for x in (f"{name} ({prov})" if name and prov else name, reg) if x)
    except Exception:  # noqa: BLE001 - informazione facoltativa
        return ""


def resolve_destination(req: Richiesta) -> Path | None:
    if not req.installa:
        return None
    if req.destinazione:
        return Path(req.destinazione)
    return installa.tracks_dir()


def run(job: Job, req: Richiesta) -> dict:
    req.validate()
    slug = req.slug
    work = OUTPUT_DIR / slug
    work.mkdir(parents=True, exist_ok=True)
    # la richiesta si salva subito: se il programma si chiude a metà si può riprodurre il caso
    (work / "richiesta.json").write_text(json.dumps(req.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    t0 = time.time()
    job.log(f"Pista '{req.nome}' (cartella '{slug}'), modalità {req.modalita}, terreno {req.terreno}")
    dest_tracks = resolve_destination(req)
    if req.installa:
        if dest_tracks is None:
            raise RuntimeError("Cartella di Assetto Corsa non trovata: indicala con «Sfoglia…»")
        st = installa.check_destination(dest_tracks, slug)
        if not st["valida"]:
            raise RuntimeError(f"La cartella {dest_tracks} non esiste")
        if st["esiste"] and (not st["nostra"] or not req.sovrascrivi):
            raise RuntimeError(f"Esiste già una pista '{slug}' in {dest_tracks}: cambia nome"
                               + (" o conferma la sostituzione" if st["nostra"] else ""))

    # 1. OSM ---------------------------------------------------------------
    p = job.begin("osm")
    pts = req.punti if req.modalita == "percorso" else req.poligono
    search = expand_bbox_m(bbox_of(pts), ROUTE_SEARCH_MARGIN_M if req.modalita == "percorso" else 150)
    data = osm.load_bbox(search, progress=p)
    job.log(f"OSM ({data.source}): {len(data.highways)} strade, {len(data.buildings)} edifici")

    # 2. tracciato -----------------------------------------------------------
    p = job.begin("percorso")
    frame = LocalFrame.for_bbox(search)
    graph = RoadGraph(data.highways, frame, include_extra=req.sterrate)
    route = None
    area_xy = None
    point_to_point = False
    if req.modalita == "percorso":
        if req.nodi:
            # tratti scelti uno per uno dall'utente: si segue esattamente quella strada
            route = graph.route_from_nodes(req.nodi, loop=req.anello)
        else:
            route = graph.route([(q[1], q[0]) for q in req.punti], loop=req.anello)
        for w in route.warnings:
            job.log("Avviso: " + w)
        point_to_point = not route.closed
        job.log(f"Tracciato: {route.length_m / 1000:.2f} km, {'anello' if route.closed else 'punto-punto'}")
        extent_ll = route.lonlat
    else:
        extent_ll = np.array([(q[1], q[0]) for q in req.poligono])
        area_xy = frame.lonlat_array_to_local(extent_ll)
    p(1.0)

    # 3. altimetria ------------------------------------------------------------
    p = job.begin("dem")
    bb = (float(extent_ll[:, 0].min()), float(extent_ll[:, 1].min()),
          float(extent_ll[:, 0].max()), float(extent_ll[:, 1].max()))
    bb = expand_bbox_m(bb, TERRAIN_MARGIN_M + 80)
    e0, n0 = frame.to_utm(bb[0], bb[1])
    e1, n1 = frame.to_utm(bb[2], bb[3])
    res, chain = demmod.chain_for(req.terreno, bb)
    cells = (float(e1) - float(e0)) * (float(n1) - float(n0)) / res ** 2
    if cells > MAX_DEM_CELLS:
        new_res = math.ceil(res * math.sqrt(cells / MAX_DEM_CELLS))
        job.log(f"Zona molto grande: celle da {new_res} m invece di {res:g} m")
        res = float(new_res)
    grid = demmod.Grid.from_bounds(frame.epsg, float(e0), float(n0), float(e1), float(n1), res)
    job.log(f"Altimetria {grid.width}×{grid.height} celle da {res:g} m; fonti: " + ", ".join(pr.label for pr, _ in chain))
    dem = demmod.get_dem(grid, req.terreno, bb, progress=p)
    for name, frac in dem.sources.items():
        job.log(f"  {name}: {frac * 100:.1f}% delle celle")

    # 4. strada ----------------------------------------------------------------
    p = job.begin("strada")
    orto_pre = None
    if route is not None:
        stubs = side_stubs(graph, route.xy, route.closed)
        narrow, orto_pre = _width_sources(job, p, req, frame, route.xy, data.buildings)
        net, drive = strada.network_from_route(route.xy, route.point_ways, graph.ways, route.closed,
                                               extra_width=req.allarga, stubs=stubs, narrow=narrow)
        if narrow is not None and narrow.stats is not None:
            st = narrow.stats
            job.log(f"Larghezza vera: carreggiata ristretta per {st.km_edifici:.2f} km fra le case e "
                    f"{st.km_ortofoto:.2f} km misurati sull'ortofoto; minima {st.minima:.1f} m "
                    "(altrove resta quella standard)".replace(".", ","))
        job.log(f"Incroci: {len(stubs)} strade laterali costruite per i primi {STUB_M:.0f} m")
    else:
        net = strada.network_from_area(data.highways, Polygon(area_xy), frame, req.sterrate,
                                       extra_width=req.allarga)
        drive = strada.drive_from_line(net, strada.main_line(net))
    if route is not None and (req.ponti_manuali or req.senza_ponte):
        strada.apply_edits(net, drive.xy, ponti_manuali=req.ponti_manuali, senza_ponte=req.senza_ponte)
        job.log(f"Editor: {len(req.ponti_manuali)} ponti aggiunti, {len(req.senza_ponte)} tolti")
    z_raw = strada.sample_dem(net, dem, frame)
    # profilo di progetto: livellette e raccordi (tarato su Mussomeli: ondulazioni di pendenza da 9 a 1,
    # raccordi sotto 1000 m di raggio dall'11% all'1,5% del percorso, scarto medio dal terreno 19 cm)
    wavelength = 30.0 if res <= 2.5 else 45.0 if res <= 10 else 80.0
    net.solve_profile(z_raw, wavelength=wavelength, design=100.0)
    if route is not None and req.correzioni:
        strada.apply_height_corrections(net, drive.xy, req.correzioni)
        job.log(f"Editor: {len(req.correzioni)} correzioni di quota sul tracciato")
    net.build_polygons()
    drive.finish(net)
    total_len = sum((len(ln.xy) - (0 if ln.closed else 1)) * strada.STEP for ln in net.lines)
    job.log(f"Rete stradale: {len(net.lines)} tratti, {total_len / 1000:.2f} km, carreggiata "
            f"{net.polygon.area:,.0f} m², larghezza {net.width.min():.1f}–{net.width.max():.1f} m; "
            f"scarto max profilo/terreno {np.abs(z_raw - net.z).max():.2f} m".replace(",", "."))
    p(1.0)

    # 5. paesaggio: zone di copertura del suolo (servono prima del terreno) -----------
    p = job.begin("paesaggio")
    gx0, gy0, gx1, gy1 = terreno.ground_bounds(net, dem, frame, TERRAIN_MARGIN_M)
    ll_a, ll_b = frame.to_lonlat(gx0, gy0), frame.to_lonlat(gx1, gy1)
    ground_ll = (float(ll_a[0]), float(ll_a[1]), float(ll_b[0]), float(ll_b[1]))
    wc = copertura.load_window(expand_bbox_m(ground_ll, 50))
    p(0.5, "Copertura del suolo scaricata")
    used_sources = []
    faces, cover_lines = None, None
    if wc is None:
        job.log("Avviso: copertura del suolo (WorldCover) non disponibile: terreno tutto a prato")
    else:
        faces, cover_lines = copertura.vectorize(*wc, frame, box(gx0, gy0, gx1, gy1))
        used_sources.append(copertura.ATTRIBUTION)
    p(1.0)

    # 6. terreno ---------------------------------------------------------------
    p = job.begin("terreno")
    near = 3.0 if res <= 2.5 else 4.0 if res <= 10 else 6.0
    ground = terreno.build_ground(net, dem, frame, margin=TERRAIN_MARGIN_M, near_step=near, progress=p,
                                  cover_lines=cover_lines)
    ha = terreno.assign_cover(ground, faces)
    job.log(f"Terreno: {len(ground.xy):,} vertici, {len(ground.tris):,} triangoli".replace(",", "."))
    if faces:
        job.log("Paesaggio (WorldCover): " + ", ".join(f"{k} {v:.0f} ha" for k, v in
                                                      sorted(ha.items(), key=lambda kv: -kv[1])))

    # 5c. edifici ---------------------------------------------------------------------
    p = job.begin("edifici")
    bparts, bfoot, bst, foto = [], [], None, None
    if req.edifici == "nessuno":
        job.log("Edifici: nessuno (scelta dell'utente)")
    else:
        near_osm = osm.load_bbox(ground_ll, kinds=("areas", "lines"))
        osm_b = edificimod.from_osm(near_osm.areas)
        landmarks = [a for a in near_osm.areas if a.kind == "landmark"]
        barriers = [w for w in near_osm.lines if w.tags.get("_kind") == "barrier"]
        p(0.1)
        ov_b = edificimod.from_overture(ground_ll, lambda f, m: p(0.1 + 0.5 * f, m))
        if ov_b is None:
            job.log("Avviso: Overture non raggiungibile: solo edifici OSM")
        allb = edificimod.merge(osm_b, ov_b, frame)
        if ov_b:
            used_sources.append(edificimod.OVERTURE_ATTRIBUTION)
        foto = _foto_facciate(job, p, ground_ll, frame, ground)
        allb, sel = mesh_edifici.select_context(allb, frame, net.polygon)
        job.log(f"Edifici scelti: {sel['vicini']} entro {mesh_edifici.DETAIL_DIST:.0f} m dalla strada, "
                f"{sel['paesi']} più lontani nei paesi (versione leggera), {sel['tolti']} isolati lontani tolti")
        bparts, bst = mesh_edifici.build(allb, frame, ground, net, lambda f, m: p(0.6 + 0.4 * f, m),
                                         landmarks=landmarks, walls=barriers, foto=foto)
        bfoot = bst.footprints
        n_paved = terreno.mark_paved(ground, net, bfoot)
        if n_paved:
            job.log(f"Marciapiedi nei paesi: {n_paved} triangoli di suolo fra strada e case pavimentati")
        if foto is not None:
            job.log(f"Facciate vere dalle foto stradali: {foto.walls} muri da {len(foto.used_images)} foto "
                    f"Mapillary")
            if foto.walls:
                used_sources.append(mapillary.ATTRIBUTION)
        job.log(f"Edifici: {bst.count} ({', '.join(f'{k} {v}' for k, v in bst.by_source.items())}); "
                f"altezza reale nota per {bst.real_height}, stimata per gli altri; {bst.pitched} con tetto a "
                f"falde, {bst.balconies} balconi; {bst.clipped} ritagliati sul bordo strada, {bst.dropped} "
                f"scartati perché sopra la strada; {bst.collide} solidi; castelli: {len(landmarks)}, "
                f"muri e muretti: {len(barriers)}")
    p(1.0)

    # 5d. arredo stradale ----------------------------------------------------------------
    p = job.begin("arredo")
    open_mouths = frame.lonlat_array_to_local(np.array([[q[1], q[0]] for q in req.laterali_aperte])) \
        if req.laterali_aperte else None
    removed_bar = frame.lonlat_array_to_local(np.array([[q[1], q[0]] for q in req.barriere_tolte]))         if req.barriere_tolte else None
    added_bar = [np.r_[frame.lonlat_array_to_local(np.array([[q[1], q[0]], [q[3], q[2]]]))].ravel()
                 for q in req.barriere_aggiunte]
    arr_parts, ast = arredo.build(net, ground, buildings_fp=bfoot, open_mouths=open_mouths,
                                  removed_barriers=removed_bar, added_barriers=added_bar)
    if req.barriere_tolte or req.barriere_aggiunte:
        job.log(f"Editor: {len(req.barriere_tolte)} file di barriere tolte, {len(req.barriere_aggiunte)} aggiunte")
    arr_parts += _segnali_mapillary(job, frame, net, ground, bfoot, ground_ll, ast, used_sources)
    bridge_parts, n_bridges = ponti.build(net, ground)
    if route is not None:
        found = sovrappassi.find(list(data.highways) + list(data.lines), frame, net, route.way_ids)
        over_parts, n_over = sovrappassi.build(found, net, ground, dem, frame)
        bridge_parts += over_parts
        if n_over:
            job.log(f"Sottopassi: {n_over} ponti di altre strade o ferrovie sopra il tracciato (da OpenStreetMap)")
    if n_bridges:
        job.log(f"Ponti: {n_bridges} (da OpenStreetMap), impalcato sopra il terreno reale")
    job.log(f"Arredo: {ast.strisce_m / 1000:.1f} km di strisce, {ast.guardrail_m:.0f} m di guardrail "
            f"({len(ast.tratti_guardrail)} tratti), {ast.paletti} paletti segnavia, {ast.lampioni} lampioni, "
            f"{ast.barriere} barriere agli imbocchi delle laterali")
    p(1.0)

    # 5e. alberi ---------------------------------------------------------------------------
    p = job.begin("alberi")
    tree_parts = []
    if req.alberi:
        gx0, gy0, gx1, gy1 = ground.bounds
        tree_parts, tst = alberi.build(faces, ground, net, bfoot, box(gx0 + 3, gy0 + 3, gx1 - 3, gy1 - 3))
        job.log("Alberi: " + ", ".join(f"{k} {v}" for k, v in tst.items()))
    p(1.0)

    # 5f. sfondo: paese e paesaggio oltre la zona guidabile (solo da guardare) --------------
    p = job.begin("sfondo")
    far_ground, far_parts, far_trees = None, [], []
    try:
        far_ground, far_parts, far_trees = _background(job, p, req, frame, ground, used_sources)
    except Exception as e:  # noqa: BLE001 - lo sfondo è facoltativo: la pista resta valida senza
        job.log(f"Avviso: sfondo non generato ({e})")
    p(1.0)

    # 5g. ortofoto sul terreno (dove c'è una fonte aperta: vedi pipeline/fonti/ortofoto.py) -----------
    p = job.begin("ortofoto")
    orto = None
    if req.ortofoto:
        try:
            orto = _ortofoto(job, p, frame, ground, far_ground, net, bfoot, orto_pre)
        except Exception as e:  # noqa: BLE001 - senza ortofoto restano le texture generate
            job.log(f"Avviso: ortofoto non usata ({e}): terreno con le texture generate")
        if orto is not None:
            used_sources.append(orto.fonte)
    p(1.0)

    # 6. oggetti ---------------------------------------------------------------
    p = job.begin("oggetti")
    ab = point_to_point or not drive.closed
    layout = oggetti.build_layout(drive, ab)
    trag_parts = traguardo.build(layout, drive, net, ground)
    scen_parts, sst = scenografia.build(layout, drive, net, ground, bfoot, point_to_point=ab)
    trag_parts = trag_parts + scen_parts
    job.log(f"Scenografia: {sst.pubblico} gruppi di pubblico ({sst.transenne} transenne), {sst.commissari} "
            f"commissari, {sst.gomme} pile di gomme, {sst.persone} persone in tutto"
            + (f"; area di partenza {'sì' if sst.partenza else 'no (nessun posto libero)'}, "
               f"parco auto all'arrivo {'con ' + str(sst.auto) + ' auto' if sst.parco else ('no (nessun posto libero)' if scenografia.PARKING else 'no (tolto per ora)')}"
               if ab else ""))
    job.log(f"Oggetti: {len(layout.objects)} ({layout.pitboxes} posizioni di partenza, "
            f"{'punto-punto' if ab else 'giro'}); " +
            ("linee e portali di partenza e arrivo" if ab else "linea e portale del traguardo"))
    p(1.0)

    # 7. anteprime ---------------------------------------------------------------
    p = job.begin("anteprime")
    title = req.nome + (f" — {layout.length / 1000:.2f} km" if route is not None else "")
    area_roads = [l.xy for l in net.lines] if route is None else []
    anteprima2d.render_map(work / "anteprima_2d.png", frame, dem, data,
                           drive.xy if route is not None else None, not ab, area_xy, title, req.sterrate,
                           highlight=area_roads)
    p(0.3)
    s = np.arange(len(drive.xy)) * strada.STEP
    z_raw_drive = dem.sample(drive.xy[:, 0] + frame.e0, drive.xy[:, 1] + frame.n0)
    stats = anteprima2d.road_profile_stats(s, drive.z, z_raw_drive)
    anteprima2d.render_profile(work / "profilo.png", stats, req.nome)
    p(0.5)
    anteprima3d.top_view(work / "mesh_dall_alto.png", ground, layout, f"{req.nome} — mesh generata", bfoot)
    p(0.8)
    anteprima3d.start_view(work / "vista_partenza.png", ground, layout, buildings=bfoot)
    images = ["anteprima_2d.png", "profilo.png", "mesh_dall_alto.png", "vista_partenza.png"]

    # 8. export -----------------------------------------------------------------
    p = job.begin("export")
    k, mstats = pista.build_kn5(ground, layout, bparts,
                                groups={"arredo": arr_parts + trag_parts, "ponti": bridge_parts, "alberi": tree_parts,
                                        "sfondo_edifici": far_parts, "sfondo_alberi": far_trees},
                                far_ground=far_ground, orto=orto,
                                extra_textures=foto.textures() if foto is not None and foto.walls else None)
    staging = work / "pista" / slug
    if staging.exists():
        shutil.rmtree(staging)
    lat0, lon0 = float(extent_ll[:, 1].mean()), float(extent_ll[:, 0].mean())
    city = _comune(lat0, lon0) or req.nome
    run_dir = "point-to-point" if ab else ("clockwise" if _signed_area(drive.xy) < 0 else "counter-clockwise")
    ui = pista.ui_track_json(req.nome, city, layout.length, float(np.median(drive.width)), layout.pitboxes,
                             run_dir, lat0, lon0,
                             f"Strade reali generate da dati aperti ({'punto-punto' if ab else 'anello'}).")
    credits = _credits(dem.sources, used_sources)
    pista.write_track_folder(staging, slug, k, ui, drive.xy, not ab, work / "anteprima_2d.png", credits,
                             {"nome": req.nome, "richiesta": req.to_dict(), "versione_generatore": "tappa 5"})
    from export import cronometro
    cronometro.write(staging, drive, layout.start_s, layout.finish_s if layout.finish_s is not None else layout.length,
                     not ab)
    (work / "CREDITS.txt").write_text(credits, encoding="utf-8")
    job.log(f"kn5: {mstats.meshes} mesh, {mstats.vertices:,} vertici, {mstats.triangles:,} triangoli".replace(",", "."))
    p(1.0)

    # 9. controlli ---------------------------------------------------------------
    p = job.begin("controlli")
    from pipeline import firma
    # dati intermedi per l'editor e per capire eventuali problemi (pickle firmato: vedi pipeline/firma.py)
    firma.dump({"net": net, "ground": ground, "drive": drive, "edifici": bfoot, "frame": frame.to_dict(),
                "barriere": ast.righe_barriere,
                "editor": [(p_.material, p_.pos.astype("f4"), p_.tris.astype("i4")) for p_ in
                           bridge_parts + [q for q in arr_parts if q.material.startswith(("barriera", "guardrail"))]]},
               work / "_debug.pkl")
    qa_g = controlli.check_ground(ground, net)
    p(0.5)
    qa_k = controlli.check_kn5(staging / f"{slug}.kn5", ab)
    qa_b = controlli.check_buildings(bfoot, net)
    qa_o = controlli.check_objects({"arredo": arr_parts + trag_parts, "edifici": bparts}, net)
    qa_s = controlli.check_road_clear(staging / f"{slug}.kn5", net)
    try:   # viste dal posto di guida (OpenGL): facoltative, se la scheda video non lo permette si saltano
        from qa import render3d
        for f in render3d.driver_views(staging / f"{slug}.kn5", drive, work, fractions=(0.02, 0.4, 0.8)):
            images.append(f.name)
    except Exception as e:  # noqa: BLE001
        job.log(f"Avviso: viste dal posto di guida non generate ({e})")
    report = {"geometria": qa_g, "kn5": qa_k, "edifici": qa_b, "oggetti": qa_o, "carreggiata": qa_s}
    (work / "controlli.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    for part in (qa_g, qa_k, qa_b, qa_o, qa_s):
        for x in part["problemi"]:
            job.log("PROBLEMA: " + x)
        for x in part["avvisi"]:
            job.log("Avviso: " + x)
    job.log(f"Controlli: gradino massimo sulla strada {qa_g['gradino_max_cm']} cm, pendenza massima "
            f"{qa_g['pendenza_max_pct_10m']}% (su 10 m), {qa_k['mesh']} mesh, {qa_k['dimensione_mb']} MB")
    ok = qa_g["ok"] and qa_k["ok"] and qa_b["ok"] and qa_o["ok"] and qa_s["ok"]
    p(1.0)

    # 10. installazione ----------------------------------------------------------
    installed = None
    if req.installa:
        p = job.begin("installa")
        if not ok:
            raise RuntimeError("I controlli automatici hanno trovato problemi: pista non installata "
                               f"(la trovi comunque in {staging})")
        installed = installa.install(staging, dest_tracks, slug, req.sovrascrivi)
        job.log(f"Pista installata in {installed}")
        if cronometro.remove_old_app(dest_tracks.parent.parent):
            job.log("Tolta l'app «Cronometro Open World»: settori e delta li mostra già Assetto Corsa")
        p(1.0)

    summary = {
        "nome": req.nome, "cartella": slug, "modalita": req.modalita, "tipo": "punto-punto" if ab else "anello",
        "lunghezza_km": round((layout.length if route is not None else total_len) / 1000, 3),
        "quota_min": round(stats["quota_min"], 1),
        "quota_max": round(stats["quota_max"], 1), "salita_m": round(stats["salita_totale_m"]),
        "discesa_m": round(stats["discesa_totale_m"]), "pendenza_max_pct": round(stats["pendenza_max_pct"], 1),
        "fonti_altimetria": dem.sources, "fonte_osm": data.source,
        "gradino_max_cm": qa_g["gradino_max_cm"], "controlli_ok": ok,
        "vertici": mstats.vertices, "triangoli": mstats.triangles, "mesh": mstats.meshes,
        "dimensione_mb": qa_k["dimensione_mb"], "installata_in": str(installed) if installed else None,
        "tempo_s": round(time.time() - t0),
        "edifici": qa_b["edifici"],
        "avvisi": (route.warnings if route else []) + qa_g["avvisi"] + qa_k["avvisi"] + qa_b["avvisi"],
        "problemi": qa_g["problemi"] + qa_k["problemi"] + qa_b["problemi"],
    }
    (work / "progetto.json").write_text(json.dumps({"richiesta": req.to_dict(), "riepilogo": summary,
                                                    "sistema_locale": frame.to_dict()},
                                                   indent=2, ensure_ascii=False), encoding="utf-8")
    with rasterio.open(work / "altimetria.tif", "w", driver="GTiff", width=grid.width, height=grid.height,
                       count=1, dtype="float32", crs=grid.crs, transform=grid.transform, compress="deflate") as ds:
        ds.write(dem.z, 1)
    return {"riepilogo": summary, "cartella": str(work), "cartella_pista": str(installed or staging),
            "immagini": [f"/output/{slug}/{i}" for i in images if (work / i).exists()]}


FAR_MARGIN_M = 1500.0


def _segnali_mapillary(job, frame, net, ground, bfoot, ground_ll, ast, used_sources) -> list:
    """Cartelli, lampioni e pali: prima quelli veri di Mapillary (solo con la chiave in config.ini), poi quelli
    automatici dalla geometria del tracciato e dalle laterali OSM dove Mapillary non ne ha (mesh/segnali_auto).
    Ogni errore diventa un avviso: la pista si costruisce comunque."""
    from mesh import segnali, segnali_auto
    parts: list = []
    mly_signs, poles = [], list(ast.lampioni_xy)
    token = load_settings().mapillary_token
    if not token:
        job.log("Cartelli e pali Mapillary: nessuna chiave in config.ini, non aggiunti")
    else:
        try:
            feats = mapillary.map_features(ground_ll, token)
            mp, st = segnali.build(feats, frame, net, ground, bfoot, ast.lampioni_xy)
        except Exception as e:  # noqa: BLE001
            job.log(f"Avviso: cartelli e pali Mapillary non aggiunti ({e})")
        else:
            if st.cartelli or st.lampioni or st.pali:
                parts += mp
                mly_signs, poles = st.cartelli_xy, poles + st.pali_xy
                used_sources.append(mapillary.MF_ATTRIBUTION)
                tipi = ", ".join(f"{k} {v}" for k, v in sorted(st.tipi.items()))
                job.log(f"Mapillary: {st.cartelli} cartelli ({tipi}), {st.lampioni} lampioni, {st.pali} pali; "
                        f"{st.spostati} spostati fuori dalla carreggiata, {st.scartati} scartati "
                        "(troppo vicini a strade o case)")
            else:
                job.log(f"Cartelli e pali Mapillary: nessun oggetto utilizzabile nella zona ({st.trovati} trovati)")
    try:
        ap, sa = segnali_auto.build(net, ground, bfoot, existing_signs=mly_signs, poles=poles)
        parts += ap
        job.log(f"Cartelli automatici (tracciato e laterali OSM): {sa.curve} di curva pericolosa, "
                f"{sa.incroci} di incrocio, {sa.stop} stop e {sa.precedenza} dare precedenza sulle laterali, "
                f"{sa.chevron} delineatori su {sa.curve_strette} curve strette; {sa.scartati} non messi "
                "(doppioni o niente spazio fuori dalla strada)")
    except Exception as e:  # noqa: BLE001
        job.log(f"Avviso: cartelli automatici non aggiunti ({e})")
    return parts


def _foto_facciate(job, p, ground_ll, frame, ground):
    """Foto stradali Mapillary per le facciate (solo se in config.ini c'è la chiave)."""
    from mesh import foto_facciate
    token = load_settings().mapillary_token
    if not token:
        job.log("Facciate: disegnate dal programma (nessuna chiave Mapillary in config.ini)")
        return None
    try:
        fotos = mapillary.search(ground_ll, token, lambda f, m: p(0.6 + 0.1 * f, m))
    except Exception as e:  # noqa: BLE001 - facoltativo: senza foto restano le facciate disegnate
        job.log(f"Avviso: foto Mapillary non usate ({e})")
        return None
    cams = [c for c in (foto_facciate.make_camera(f, frame, ground) for f in fotos) if c is not None]
    job.log(f"Mapillary: {len(fotos)} foto stradali nella zona, {len(cams)} utilizzabili")
    return foto_facciate.FotoFacciate(cams, mapillary.image) if cams else None


def _background(job, p, req, frame, ground, used_sources):
    """Terreno, edifici e alberi semplificati fino a 1,5 km oltre la zona guidabile."""
    x0, y0, x1, y1 = ground.bounds
    X0, Y0, X1, Y1 = x0 - FAR_MARGIN_M, y0 - FAR_MARGIN_M, x1 + FAR_MARGIN_M, y1 + FAR_MARGIN_M
    a, b = frame.to_lonlat(X0 - 60, Y0 - 60), frame.to_lonlat(X1 + 60, Y1 + 60)
    far_ll = (float(a[0]), float(a[1]), float(b[0]), float(b[1]))
    grid = demmod.Grid.from_bounds(frame.epsg, frame.e0 + X0 - 60, frame.n0 + Y0 - 60,
                                   frame.e0 + X1 + 60, frame.n0 + Y1 + 60, 10.0)
    dem_far = demmod.get_dem(grid, "veloce", far_ll, progress=lambda f, m: p(0.25 * f, "Sfondo: " + m))
    far_box = box(X0, Y0, X1, Y1)
    wc = copertura.load_window(far_ll)
    faces, lines = (None, None)
    if wc is not None:
        faces, lines = copertura.vectorize(*wc, frame, far_box, min_area=3000.0)
    p(0.35, "Sfondo: terreno")
    fg = sfondo.build_far_ground(ground, (X0, Y0, X1, Y1), dem_far, frame, lines)
    terreno.assign_cover(fg, faces)
    p(0.45, "Sfondo: edifici")
    parts, trees = [], []
    if req.edifici != "nessuno":
        far_osm = osm.load_bbox(far_ll, kinds=("areas",))
        ob = edificimod.from_osm(far_osm.areas)
        ov = edificimod.from_overture(far_ll, lambda f, m: p(0.45 + 0.3 * f, "Sfondo: " + m))
        allb = edificimod.merge(ob, ov, frame)
        allb, sel = mesh_edifici.select_context(allb, frame, None)
        dom = far_box.difference(box(x0 - 2, y0 - 2, x1 + 2, y1 + 2))
        parts, st = mesh_edifici.build(allb, frame, fg, None, simple=True, domain=dom,
                                       landmarks=[a for a in far_osm.areas if a.kind == "landmark"])
        job.log(f"Sfondo: {st.count} edifici dei paesi intorno ({st.pitched} con tetto a falde); "
                f"{sel['tolti']} casolari isolati tolti")
        fp = st.footprints
    else:
        fp = []
    if req.alberi and faces:
        trees, tst = alberi.build(faces, fg, None, fp, far_box.difference(box(x0, y0, x1, y1)),
                                  density=0.25, max_trees=7000, seed=11)
        job.log(f"Sfondo: {tst.get('alberi', 0)} alberi")
    job.log(f"Sfondo: terreno di {(X1 - X0) / 1000:.1f} × {(Y1 - Y0) / 1000:.1f} km, "
            f"{len(fg.tris):,} triangoli".replace(",", "."))
    return fg, parts, trees


ORTO_RES = 0.5         # m/pixel vicino alla strada (il servizio dà al massimo ~0,4-0,6 m utili)
ORTO_FAR_RES = 2.5     # m/pixel per lo sfondo


def _width_sources(job, p, req, frame, route_xy, buildings):
    """Case (OSM) e ortofoto attorno al tracciato per misurare la larghezza vera della carreggiata.
    L'ortofoto viene scaricata una volta sola, già grande quanto serve poi al terreno (la riusa _ortofoto)."""
    from export import tex_orto
    from mesh import larghezza
    xy = np.asarray(route_xy, float)
    m = TERRAIN_MARGIN_M + STUB_M + 80
    B = tuple(float(v) for v in (np.floor((xy[:, 0].min() - m) / 10) * 10, np.floor((xy[:, 1].min() - m) / 10) * 10,
                                 np.ceil((xy[:, 0].max() + m) / 10) * 10, np.ceil((xy[:, 1].max() + m) / 10) * 10))
    # solo il corridoio vicino al tracciato serve alla misura: raster delle case su quello
    cx0, cy0 = xy.min(axis=0) - 20
    cx1, cy1 = xy.max(axis=0) + 20
    CB = (float(cx0), float(cy0), float(cx1), float(cy1))
    shape = (int(math.ceil((CB[3] - CB[1]) / 0.5)), int(math.ceil((CB[2] - CB[0]) / 0.5)))
    polys = []
    corridor = box(*CB)
    for b in buildings:
        geoms = getattr(b.geom, "geoms", [b.geom])
        for g in geoms:
            try:
                loc = Polygon(frame.lonlat_array_to_local(np.asarray(g.exterior.coords)))
            except Exception:  # noqa: BLE001 - poligono rovinato: si salta
                continue
            if loc.is_valid and loc.intersects(corridor):
                polys.append(loc)
    walls = larghezza.Raster(tex_orto.rasterize_holes(shape, CB, 0.5, polys), CB, 0.5) if polys else None
    pre = None
    ortho = None
    if req.ortofoto:
        try:
            img, prov = ortofoto.fetch_with_source(frame, B, ORTO_RES, lambda f, msg: p(0.8 * f, msg))
        except Exception as e:  # noqa: BLE001
            job.log(f"Avviso: ortofoto non disponibile per misurare la strada ({e})")
            img = None
        if img is not None:
            pre = (img, B, prov)
            ortho = larghezza.Raster(img, B, ORTO_RES)

    class _Narrow:
        stats = None

        def __call__(self, lines):
            self.stats = larghezza.narrow(lines, walls, ortho)

    return (_Narrow() if walls is not None or ortho is not None else None), pre


def _crop_pre(pre, nb):
    """Ritaglio dell'ortofoto già scaricata (None se non copre `nb`). Restituisce (immagine, bounds allineati)."""
    if pre is None:
        return None
    img, B = pre[0], pre[1]
    c0 = int(math.floor((nb[0] - B[0]) / ORTO_RES))
    r0 = int(math.floor((B[3] - nb[3]) / ORTO_RES))
    c1 = int(math.ceil((nb[2] - B[0]) / ORTO_RES))
    r1 = int(math.ceil((B[3] - nb[1]) / ORTO_RES))
    if c0 < 0 or r0 < 0 or c1 > img.shape[1] or r1 > img.shape[0]:
        return None
    ab = (B[0] + c0 * ORTO_RES, B[3] - r1 * ORTO_RES, B[0] + c1 * ORTO_RES, B[3] - r0 * ORTO_RES)
    return img[r0:r1, c0:c1], ab


def _ortofoto(job, p, frame, ground, far_ground, net, bfoot, pre=None):
    """Scarica e prepara l'ortofoto: toglie la nostra strada e le case (che sono già modellate e
    altrimenti si vedrebbero «dipinte» sul prato accanto) e la scurisce un poco."""
    from export import tex_orto
    from export.pista import Orto
    from mesh.terreno import TERRAIN
    x0, y0, x1, y1 = ground.bounds
    nb = (x0 - 30, y0 - 30, x1 + 30, y1 + 30)
    crop = _crop_pre(pre, nb)
    if crop is not None:
        near, nb = crop
        prov = pre[2]
    else:
        near, prov = ortofoto.fetch_with_source(frame, nb, ORTO_RES, lambda f, m: p(0.6 * f, m))
    if near is None:
        job.log("Ortofoto: nessuna ortofoto con licenza aperta per questa zona"
                + (f" ({prov.label}: copertura incompleta)" if prov is not None else "")
                + ": terreno con le texture generate dall'uso del suolo")
        return None
    holes = tex_orto.rasterize_holes(near.shape[:2], nb, ORTO_RES,
                                     [net.polygon.buffer(3.5)] + [fp[0].buffer(1.2) for fp in bfoot])
    holes |= ortofoto._empty_mask(near)           # pochi pixel fuori copertura: ricostruiti dai dintorni
    filled = tex_orto.inpaint_u8(near, holes)
    # media di luminosità misurata solo sul terreno vero (non su strada e tetti); a tasselli e in uint8
    # per non esaurire la memoria sui tracciati lunghi
    img, k = tex_orto.grade_u8(filled, ~holes)
    del filled
    orto = Orto(near=img, fonte=prov.attribution, near_bounds=nb, near_res=ORTO_RES,
                road_tone=tex_orto.road_tone(net.lines, near, nb, ORTO_RES))
    p(0.7, "Ortofoto: sfondo")
    if far_ground is not None:
        X0, Y0, X1, Y1 = far_ground.bounds
        fb = (X0 - 30, Y0 - 30, X1 + 30, Y1 + 30)
        far = ortofoto.fetch(frame, fb, ORTO_FAR_RES, lambda f, m: p(0.7 + 0.25 * f, "Sfondo: " + m))
        if far is not None:
            fimg, _ = tex_orto.grade_u8(far, target=tex_orto.TARGET_LUM)
            orto.far, orto.far_bounds, orto.far_res = fimg, fb, ORTO_FAR_RES
    n_terr = int((ground.cls == TERRAIN).sum())
    job.log(f"{prov.label}: {near.shape[1]}×{near.shape[0]} pixel da {str(ORTO_RES).replace('.', ',')} m; "
            f"sfondo {'sì' if orto.far is not None else 'no'}; luminosità ×{k:.2f}".replace(".", ",")
            + f"; {holes.mean() * 100:.0f}% coperto da strada e case (ricostruito dai dintorni); "
            + f"{n_terr:,} triangoli di terreno".replace(",", "."))
    return orto


def _signed_area(xy: np.ndarray) -> float:
    x, y = xy[:, 0], xy[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _credits(sources: dict, extra: list[str] | None = None) -> str:
    lines = ["Questa pista è stata generata automaticamente con dati aperti:", "",
             "- Strade ed edifici: © OpenStreetMap contributors, licenza ODbL "
             "(https://www.openstreetmap.org/copyright)"]
    lines += ["- " + a for a in demmod.attributions(sources)]
    lines += ["- " + a for a in (extra or [])]
    from export import foto_tex
    if foto_tex.ROOT.is_dir() and any(foto_tex.available(a) for a in ("Asphalt025C", "Plaster003")):
        ids = sorted(d.name for d in foto_tex.ROOT.iterdir() if d.is_dir() and foto_tex.available(d.name))
        lines.append("- " + foto_tex.CREDIT + ": asfalto, intonaci, coppi, marciapiedi, ghiaia, erba, terra, "
                     "roccia, cemento, corteccia e foglie (https://ambientcg.com). Materiali: " + ", ".join(ids))
    lines += ["", "Le altre texture sono generate dal programma (o vengono dalla foto aerea, se indicata sopra).",
              "Google Maps è stato usato solo come mappa per scegliere la zona: nessun dato Google è",
              "contenuto in questa pista.", ""]
    return "\n".join(lines)
