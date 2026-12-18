# Fonti dati

## Tutta Italia: foto aeree regionali (verifica di dicembre 2026)

Le licenze sono state controllate sui documenti ufficiali; per ogni servizio è stata scaricata un'immagine di prova.

| Regione | Fonte usata | Licenza | Stato |
|---|---|---|---|
| Sicilia | SITR ortofoto 2022 20 cm (ArcGIS ImageServer) | CC BY 4.0 | ✅ |
| Alto Adige | Provincia di Bolzano, ortofoto 2023 (WMS mapproxy `p_bz-Orthoimagery:Aerial-2023-RGB`) | CC BY 4.0 | ✅ |
| Trentino | Provincia di Trento, OFD 2015 (WMS `siat.provincia.tn.it/geoserver/stem/ecw-rgb-2015`) | CC BY 2.5 Italia (licenza PDF della PAT) | ✅ |
| Friuli-Venezia Giulia | True ortofoto 2017-2020 (WMS IRDAT `ortofoto:trueorto_FVG_1720`) | CC BY 4.0 (metadati), IODL 2.0 come standard regionale | ✅ |
| Emilia-Romagna | Voli RER 2025-26, 2023-24, 2022 (WMS), copertura a macchie: i buchi si riempiono con i voli più vecchi | CC BY 4.0 | ✅ parziale |
| Valle d'Aosta | Ortofoto 2024 | CC BY 4.0 (PDF della Regione) | 🟡 nessun WMS pubblico trovato |
| Piemonte | Ortofoto 2023 (WMS geomap.reteunitaria) | non indicata | 🟡 |
| Lombardia, Veneto, Liguria, Toscana, Lazio, Sardegna, PCN nazionale | voli AGEA o «tutti i diritti riservati» | non ridistribuibili | ❌ |

Dove non c'è una foto aperta il terreno usa le texture generate dalla copertura del suolo (ESA WorldCover + OSM).
Altimetria: TINITALY 10 m ovunque (in Sicilia anche MDT SITR 2 m); i DTM regionali ad alta risoluzione di
Emilia-Romagna, Sardegna, Trento e Bolzano non avevano servizi WCS utilizzabili al momento della verifica.
OpenStreetMap: estratti Geofabrik per macro-area (nord-ovest, nord-est, centro, sud, isole), uniti quando la
zona è a cavallo di due aree; Overpass come riserva. Confini regionali: ISTAT 2025 generalizzati, CC BY 4.0.

---

## Verifica iniziale su Mussomeli (CL)

Verifica fatta il 29/11/2026. Area di prova: centro di Mussomeli, circa 37,58° N, 13,75° E
(in UTM 33N / EPSG:25833 circa E 389 900, N 4 159 500).

Legenda: ✅ verificato con una prova reale · 🟡 verificato solo sulla documentazione · ❌ non disponibile o non utilizzabile

## Riepilogo

| Uso | Fonte | Stato | Formato / accesso | Licenza |
|---|---|---|---|---|
| Altimetria "Veloce" | Copernicus DEM GLO-30 | 🟡 | GeoTIFF COG su AWS S3 pubblico, tessere 1°×1° | Licenza Copernicus DEM, gratuita (attribuzione obbligatoria) |
| Altimetria "Normale" | TINITALY 1.1 (INGV), 10 m | ✅ | Servizio WCS 2.0.1 (GeoServer), GeoTIFF, UTM 32N | CC BY 4.0 |
| Altimetria "Massimo" (Sicilia) | SITR – MDT 2 m volo ATA 2012-2013 | ✅ | Servizio WCS, GeoTIFF float32, EPSG:25833 | CC BY 4.0 |
| Altimetria LiDAR 1 m | MASE / Geoportale Nazionale – LiDAR Sicilia | ❌ | Solo fasce fluviali; servizi non raggiungibili | — |
| Strade, edifici, uso suolo, alberi | OpenStreetMap | ✅ (accesso) | Estratto Geofabrik "isole" (.osm.pbf, 207 MB) + Overpass come riserva | ODbL |
| Edifici (lacune) | Overture Maps – buildings | 🟡 | GeoParquet, CLI `overturemaps` per riquadro | ODbL (sotto-fonti CC BY 4.0) |
| Altezze edifici | CTR 1:10.000 SITR 2012-2013 | 🟡 da controllare | Shapefile, strato "B Edificato" | CC BY 4.0 |
| Colore tetti ("Massimo") | SITR – Ortofoto 2022, 20 cm | ✅ (servizio) | ArcGIS ImageServer (exportImage) | CC BY 4.0 secondo l'avviso generale SITR, da confermare |

## Dettagli

### Copernicus DEM GLO-30 — 🟡
- Bucket pubblico `s3://copernicus-dem-30m/` (nessun account). Tessera per Mussomeli:
  `Copernicus_DSM_COG_10_N37_00_E013_00_DEM/Copernicus_DSM_COG_10_N37_00_E013_00_DEM.tif`.
- **Attenzione: è un DSM**, cioè include edifici e alberi. Nei centri abitati la strada "salirebbe" sui tetti.
  La pipeline deve quindi spianare la strada con il profilo filtrato (lo facciamo comunque) e il livello
  "Veloce" sarà meno preciso nei paesi. Per la Sicilia conviene usare l'MDT SITR (vedi sotto), che è anche veloce.
- Quote riferite al geoide EGM2008 (differenza trascurabile rispetto alle altre fonti).
- Attribuzione: "Prodotto con Copernicus WorldDEM-30 © DLR e.V. 2010-2014 e © Airbus Defence and Space GmbH
  2014-2018, fornito nell'ambito di COPERNICUS dall'Unione Europea e dall'ESA".

### TINITALY 1.1 — ✅
- DTM (terreno nudo), celle di 10 m, proiezione UTM WGS84 fuso **32** (il programma lo riproietta nel fuso locale).
- **Accesso automatico verificato (tappa 1):** servizio WCS 2.0.1
  `http://tinitaly.pi.ingv.it/TINItaly_1_1/wcs`, copertura `TINItaly_1_1__tinitaly_dem`, assi `E N`
  (EPSG:32632), ritaglio con `subset=E(...)&subset=N(...)`. Su Mussomeli restituisce quote coerenti con l'MDT SITR
  (centro paese 724 m contro 725 m).
- In alternativa ci sono gli zip a tessere da 50 km (`data_1.1/wNNNNN_s10/wNNNNN_s10.zip`, ~78 MB l'uno): non usati.
- Citazione obbligatoria: Tarquini S., Isola I., Favalli M., Battistini A., Dotta G. (2023). TINITALY, a digital
  elevation model of Italy with a 10 meters cell size (Version 1.1). INGV. https://doi.org/10.13127/tinitaly/1.1

### SITR – MDT 2 m volo ATA 2012-2013 — ✅
- WCS 1.0.0: `https://map.sitr.regione.sicilia.it/gis/services/modelli_digitali/mdt_2013/ImageServer/WCSServer`
- Copertura: tutta la Sicilia. CRS nativo EPSG:25833 (ETRS89 / UTM 33N), passo 2 m, formati GeoTIFF/HDF/NetCDF.
- **Prova reale:** scaricato un riquadro di 1 km × 1 km sul centro di Mussomeli (500×500 celle, float32, 1 MB):
  quote 570–770 m, coerenti con il paese.
- Comportamento ai bordi: in mare restituisce 0; fuori dall'estensione del dato risponde HTTP 404. Il programma
  tratta lo 0 come "nessun dato" e lo fa riempire dalla fonte successiva (o lo lascia a livello del mare).
- Licenza: CC BY 4.0 (pagina "Licenza d'uso" SITR e metadato del servizio).
  Attribuzione: "Regione Siciliana – S.I.T.R., Modello digitale del terreno 2 m, volo ATA 2012-2013, CC BY 4.0".
- Nella stessa cartella esistono anche `mdt_2008` e `mdt_40m_it2000` (utili come riserva).
- **Non esiste un DSM** tra i servizi SITR (solo MDT e pendenze), quindi niente nDSM da qui.

### LiDAR del Ministero (MASE, ex PCN) — ❌
- Il catalogo descrive DTM 1 m, DTM 2 m e DSM "first/last" per la Sicilia (2008-2012), ma il rilievo copre
  **solo le fasce dei corsi d'acqua**, non il centro di Mussomeli.
- I servizi WMS/WCS provati rispondono con errore 500, e il Geoportale segnala dal 13/03/2024 la sospensione del
  servizio di distribuzione. Non lo uso; il livello "Massimo" in Sicilia = MDT SITR 2 m.

### OpenStreetMap — ✅ (accesso), ODbL
- Il server pubblico Overpass (`overpass-api.de`) durante la prova era **sovraccarico** (errore 502), e anche i
  mirror `overpass.kumi.systems` e `overpass.private.coffee` sono andati in timeout (120 s). La sua
  politica d'uso sconsiglia l'uso automatico intenso. Scelta: per la Sicilia si scarica una volta l'estratto
  Geofabrik `europe/italy/isole-latest.osm.pbf` (207 MB, Sicilia + Sardegna), lo si tiene in cache e lo si
  aggiorna al massimo una volta a settimana. Overpass (con mirror) resta come riserva per zone fuori dall'estratto.
- Attribuzione: "© OpenStreetMap contributors, dati disponibili con licenza ODbL – openstreetmap.org/copyright".
- Le piste generate contengono dati derivati da OSM: per uso personale non ci sono vincoli in più; se condividi
  una pista, l'ODbL chiede di mantenere attribuzione e licenza (lo scriviamo in `CREDITS.txt`).

### Overture Maps (edifici) — ✅ (verificato nella tappa 3)
- Tema "buildings" con licenza ODbL (alcune sotto-fonti CC BY 4.0). Il programma legge direttamente i file
  GeoParquet del bucket pubblico `s3://overturemaps-us-west-2/release/<ultima>/theme=buildings/` (pyarrow,
  accesso anonimo), filtrando sul riquadro: ~85 s la prima volta per zona, poi cache.
- Mussomeli (release 2026-11-18.0): 2911 edifici nel riquadro, di cui 2477 da OSM, 111 OSM+Microsoft, 323
  solo Microsoft ML Buildings; nessuno da Google. Altezza presente per 421.
- Uso: solo gli edifici che NON vengono da OSM e NON vengono da Google, e che non si sovrappongono (> 20%)
  a un edificio OSM.

### ESA WorldCover 2021 (copertura del suolo) — ✅ (verificato nella tappa 3)
- 10 m, CC BY 4.0, COG su `https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/` (tile 3°×3°,
  es. `N36E012`); lettura a finestre via HTTP.
- Intorno a Mussomeli: campi 47%, prati 28%, alberi 13%, costruito 11%, macchia 1%. In OSM l'uso del suolo
  della stessa zona è quasi assente (solo `landuse=residential` sul paese).

### Altezze edifici
1. **nDSM da LiDAR:** ❌ per Mussomeli (nessun DSM aperto che copra il paese).
2. **CTR 1:10.000 SITR 2012-2013** (shapefile, strato "B Edificato ed altre strutture", 157 MB, EPSG:25833,
   CC BY 4.0): 🟡 **da controllare** se le sagome hanno la quota di gronda o la Z dei vertici. Lo verifico nella
   tappa 3 leggendo il file e il documento dei codici `Codici_CTR_10000.pdf`.
3. `height` / `building:levels` da OSM (a Mussomeli il conteggio non è riuscito per il sovraccarico di Overpass;
   lo misuro nella tappa 1 sull'estratto Geofabrik).
4. Stima per tipo di edificio (riserva sempre disponibile).

### Ortofoto SITR 2022 — ✅ servizio / 🟡 licenza
- SITR `ortofoto/ortofoto_2022_20cm_sicilia` (ImageServer, pixel 20 cm, funzioni Catalog/Image/Metadata,
  quindi permette `exportImage`). Ci sono anche 2019 (20 cm) e 2013 (25 cm).
- Limiti verificati: richieste in EPSG:3857, al massimo 15000 × 4100 pixel; sotto ~0,4 m/pixel il servizio
  restituisce una scacchiera, quindi il programma chiede 0,5 m a terra (blocchi da 3000 pixel).
- **Dalla tappa 5 l'ortofoto colora il terreno** (su richiesta dell'utente, casella «Terreno con la foto aerea»,
  attiva di base): l'immagine entra nella pista come texture, con la nostra strada e le case cancellate e
  ricostruite dai dintorni, e scurita (d'estate i campi sono quasi bianchi). Fuori dalla Sicilia, o se il
  servizio non risponde, si usano le texture generate.
- Licenza: l'avviso generale SITR rilascia in CC BY 4.0 i dati "non sottoposti a costi di cessione"; il servizio
  non riporta un testo di copyright proprio. L'attribuzione è scritta in `CREDITS.txt`. Per uso personale non ci
  sono problemi; **prima di condividere pubblicamente** una pista con l'ortofoto conviene una conferma scritta al
  SITR (oppure togliere la casella).
- AGEA sul Geoportale Nazionale: licenza non trovata e servizio sospeso → non la uso.

### Mapillary (foto stradali per le facciate) — 🟡 da provare con una chiave vera
- **Cosa**: foto scattate dalla strada da volontari, con posizione e orientamento ricostruiti
  (`computed_geometry`, `computed_rotation`, `computed_compass_angle`, `camera_parameters`).
- **Licenza**: CC BY-SA 4.0 (Termini Mapillary, sez. 3b). Le facciate ricavate sono opere derivate:
  CREDITS.txt della pista cita Mapillary e i contributori con il link. I termini chiedono anche il logo con
  il link nelle applicazioni: in una pista di AC non c'è un posto per il logo, quindi c'è il link nei
  crediti. Vietato l'uso per la navigazione in tempo reale (non è il nostro caso).
- **Accesso**: chiave gratuita («client access token», inizia con `MLY|`) dal pannello sviluppatori,
  in `config.ini` → `[mapillary] token`. Richiesta `GET https://graph.mapillary.com/images?bbox=...`
  con intestazione `Authorization: OAuth <chiave>`, riquadri sotto 0,01 gradi quadrati, fino a 2000
  foto per riquadro. Si usano solo foto prospettiche (non le 360°), anteprima larga 2048 px.
- **Uso**: `mesh/foto_facciate.py` proietta ogni muro delle case entro 40 m dalla strada nella foto
  migliore (davanti al muro, 4-30 m, angolo < 55°, almeno 60 px di altezza) e lo raddrizza in una texture
  da 48 px/m. Massimo 900 muri e 400 foto per pista. Senza chiave nulla cambia.
- **Copertura**: dipende da chi ha fotografato la zona; nei paesi piccoli può mancare del tutto.

### Google Maps
- Solo selettore visivo nell'interfaccia (vista satellitare). Nessun dato Google entra nella pipeline: passano solo
  le coordinate cliccate. Serve una chiave API Maps JavaScript con account di fatturazione Google (c'è una quota
  mensile gratuita). Se la chiave manca, l'interfaccia mostra la mappa OpenStreetMap al suo posto.
