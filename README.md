<p align="center"><img src="app/web/logo.svg" width="96" alt=""></p>

<h1 align="center">AC open world creator</h1>

<p align="center">
Piste per <b>Assetto Corsa</b> dalle strade reali italiane, solo con dati aperti.<br>
<i>Assetto Corsa tracks from real Italian roads, built from open data only.</i><br><br>
<a href="#italiano">Italiano</a> · <a href="#english">English</a> · Licenza / License: GPL-3.0
</p>

---

<a id="italiano"></a>
## Italiano

Scegli una regione sulla mappa d'Italia, clicca i punti del percorso sulle strade vere e premi **Crea**: il
programma costruisce la pista (strada con larghezze e quote reali, terreno, edifici, alberi, guardrail, ponti,
partenza e arrivo), la installa in Assetto Corsa e la apre in **Content Manager**. Gira tutto sul tuo PC,
nel browser, senza account e senza servizi a pagamento.

### Cosa ottieni nelle 20 regioni

| Livello | Regioni | Terreno |
|---|---|---|
| 🟢 **Foto aerea reale** | Sicilia, Trentino-Alto Adige (Bolzano e Trento), Friuli-Venezia Giulia | foto aerea della Regione con licenza aperta |
| 🟡 **Foto aerea in parte** | Emilia-Romagna | foto dove i voli regionali la coprono, texture generate altrove |
| 🔵 **Texture generate** | tutte le altre (Sardegna, Toscana, Liguria, Piemonte, Lombardia, Veneto, …) | colorato secondo l'uso del suolo (campi, boschi, prati) |

Strade, edifici e altimetria ci sono ovunque: OpenStreetMap, TINITALY 10 m (in Sicilia anche il modello
regionale a 2 m), Overture Maps per gli edifici mancanti. Molte Regioni pubblicano le ortofoto solo con
licenza AGEA (non ridistribuibile): **se conosci una fonte aperta per la tua regione, aggiungila**
(vedi [CONTRIBUTING.md](CONTRIBUTING.md), bastano poche righe).

### Requisiti

- Windows 10 o 11 a 64 bit, 16 GB di RAM consigliati, ~3 GB liberi (più la cache dei dati).
- Assetto Corsa; consigliati [Content Manager](https://acstuff.club/app/) e Custom Shaders Patch.
- Connessione a Internet (i dati si scaricano la prima volta e restano in cache).

### Installazione

1. Scarica lo zip dell'ultima versione da [Releases](https://github.com/bizio11/ac-open-world-creator/releases)
   ed estrailo in una cartella tua (es. `C:\Giochi\AC open world creator`). Non serve Python.
2. Doppio clic su **`installa.bat`**: scarica *uv* (versione fissa, impronta SHA-256 verificata), Python 3.12
   e le librerie con versioni bloccate, **tutto dentro la cartella**. Alla fine chiede se creare i
   collegamenti sul Desktop e nel menu Start.
3. Avvia con **`avvia.bat`** (o il collegamento): si apre la finestra del programma e il browser su
   `http://127.0.0.1:8765`. Per chiudere, chiudi la finestra del programma.

Per disinstallare basta cancellare la cartella (e i collegamenti, se li hai creati).

Con git: `git clone https://github.com/bizio11/ac-open-world-creator` e poi `installa.bat`.

### Come si usa

1. **Scegli la regione** sulla mappa (o cerca un luogo in alto).
2. **Percorso**: clicca i punti in ordine; fra due punti il tracciato segue la strada più breve. Trascina un
   punto per spostarlo. *Punto-punto* o *Anello*. Oppure **Area**: tutte le strade in un riquadro o poligono.
3. Scegli dettaglio del terreno e larghezza delle strade, premi **Crea la pista**, dai un nome.
4. Alla fine: **Apri in Content Manager** apre Quick Drive con la pista già scelta (Practice): scegli l'auto e
   premi *Go*. Senza Content Manager la trovi nel menu Drive di Assetto Corsa.
5. **Editor** (in alto): vista 3D e profilo altimetrico della pista; alza o abbassa la strada, segna o togli
   ponti, apri o chiudi le strade laterali, sposta o aggiungi barriere, poi *Rigenera*.
   Ctrl+Z / Ctrl+Y annullano e ripetono, `?` mostra i comandi.

La prima volta in una zona il programma scarica l'estratto OpenStreetMap della macro-area (Geofabrik,
200-700 MB) e lo prepara: 10-30 minuti, una volta sola.

### Aggiornamenti

All'avvio il programma controlla (al massimo una volta al giorno) se su GitHub c'è una versione nuova e mostra
un avviso con il link: non scarica niente da solo. Per aggiornare estrai il nuovo zip **sopra** la cartella
(o `git pull`) e rilancia `installa.bat`: piste, cache e `config.ini` restano. Il controllo si disattiva in
`config.ini` (`[aggiornamenti] controlla = no`).

### Facoltativo: `config.ini`

- `[google] api_key`: vista satellitare di Google **solo** come mappa per scegliere le strade. Nessun dato
  Google entra nelle piste.
- `[mapillary] token`: facciate vere delle case vicine alla strada dalle foto Mapillary (CC BY-SA 4.0). Senza
  token, o dove non ci sono foto, restano le facciate disegnate dal programma. Il file `config.ini` non va mai
  condiviso né messo su git.

### Sicurezza e privacy

Il server ascolta solo su `127.0.0.1` e accetta richieste solo dalle sue pagine (controllo di Host e Origin,
solo JSON, Content-Security-Policy). I file intermedi sono firmati con una chiave locale. Nessuna telemetria:
le uniche connessioni sono verso le fonti dei dati elencate sotto, Nominatim per la ricerca dei luoghi e
GitHub per l'avviso di aggiornamento. Dettagli in [SECURITY.md](SECURITY.md).

### Dati, licenze e crediti

Solo dati aperti, elencati con le licenze in [CREDITS.md](CREDITS.md) e in [docs/fonti_dati.md](docs/fonti_dati.md).
Ogni pista contiene un `CREDITS.txt` con le attribuzioni richieste: se condividi una pista, lascialo dentro
(OpenStreetMap è ODbL, le foto aeree regionali sono CC BY).

Il codice è sotto **GPL-3.0**. Nota: la triangolazione usa la libreria
[`triangle`](https://www.cs.cmu.edu/~quake/triangle.html) di J. R. Shewchuk, gratuita per uso personale e di
ricerca ma non per uso commerciale (installata da pip, non inclusa nel repository).

Progetto indipendente, non affiliato a Kunos Simulazioni né agli autori di Content Manager.

---

<a id="english"></a>
## English

Pick a region on the map of Italy, click route points on real roads and press **Create**: the program builds the
track (road with real widths and elevation, terrain, buildings, trees, guardrails, bridges, start and finish),
installs it into Assetto Corsa and opens it in **Content Manager**. Everything runs locally in your browser — no
account, no paid services. The interface is available in Italian and English (switch at the top right).

### What you get in the 20 regions

| Level | Regions | Terrain |
|---|---|---|
| 🟢 **Real aerial photo** | Sicily, Trentino-South Tyrol (Bolzano and Trento), Friuli-Venezia Giulia | the Region's openly licensed aerial photo |
| 🟡 **Partial aerial photo** | Emilia-Romagna | photo where regional flights cover it, generated textures elsewhere |
| 🔵 **Generated textures** | all others (Sardinia, Tuscany, Liguria, Piedmont, Lombardy, Veneto, …) | coloured from land use (fields, woods, meadows) |

Roads, buildings and elevation are available everywhere: OpenStreetMap, TINITALY 10 m (plus the 2 m regional model
in Sicily), Overture Maps for missing buildings. Many Regions only publish aerial photos under the AGEA licence
(no redistribution): **if you know an open source for your region, add it** — see [CONTRIBUTING.md](CONTRIBUTING.md).

### Requirements

Windows 10/11 64-bit, 16 GB RAM recommended, ~3 GB free disk plus data cache, Assetto Corsa;
[Content Manager](https://acstuff.club/app/) and Custom Shaders Patch recommended; Internet connection.

### Install

1. Download the latest zip from [Releases](https://github.com/bizio11/ac-open-world-creator/releases) and extract
   it to a folder of your choice. No Python needed.
2. Double-click **`installa.bat`**: it downloads *uv* (pinned version, SHA-256 checked), Python 3.12 and locked
   library versions, **all inside the folder**, and optionally creates Desktop / Start menu shortcuts.
3. Start with **`avvia.bat`**: the program window opens together with the browser at `http://127.0.0.1:8765`.

To uninstall, delete the folder. With git: `git clone https://github.com/bizio11/ac-open-world-creator`, then
`installa.bat`.

### Usage

1. **Choose the region** (or search a place). 2. **Route**: click points in order; between two points the track
follows the shortest road; drag points to adjust. Or **Area**: every road inside a rectangle or polygon.
3. Choose terrain detail and road width, press **Create the track**. 4. **Open in Content Manager** opens Quick
Drive with the track selected: pick a car and press *Go*. 5. **Editor**: 3D view and elevation profile — raise
or lower the road, mark or remove bridges, open or close side roads, move or add barriers, then *Regenerate*
(Ctrl+Z / Ctrl+Y, `?` for help).

The first time in an area the program downloads the OpenStreetMap extract for that part of Italy (Geofabrik,
200-700 MB) and prepares it once (10-30 minutes).

### Updates, privacy, licences

The program checks GitHub for a new release at most once a day and only shows a notice; update by extracting the
new zip over the folder (or `git pull`) and running `installa.bat` again — tracks, cache and `config.ini` are kept.
The server listens on `127.0.0.1` only and accepts requests from its own pages ([SECURITY.md](SECURITY.md)); no
telemetry. Data sources and licences: [CREDITS.md](CREDITS.md). Each track ships a `CREDITS.txt` — keep it when
sharing tracks. Code licensed under **GPL-3.0**; the `triangle` library (installed via pip) is free for personal
and research use only. Independent project, not affiliated with Kunos Simulazioni or the Content Manager authors.

### For developers

```
installa.bat
tools\uv\uv.exe pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest -q tests
```

Layout: `app/` (local web server, pages, Content Manager link), `pipeline/` (data sources, jobs, build),
`geo/` (projections, routing, regions), `mesh/` (road, terrain, objects), `export/` (kn5, textures, track folder),
`qa/` (automatic checks), `scripts/` (tools), `tests/`. See [CONTRIBUTING.md](CONTRIBUTING.md).
