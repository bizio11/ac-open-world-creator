# Contribuire · Contributing

Grazie! Segnalazioni, correzioni e nuove fonti di dati sono benvenute. *Issues, fixes and new data sources are
welcome; English is fine everywhere.*

## Regole del progetto (non negoziabili)

1. **Solo dati aperti** (licenze tipo CC0, CC BY, ODbL, IODL) e asset CC0 o disegnati dal programma. Ogni nuova
   fonte va aggiunta a `CREDITS.md`, a `docs/fonti_dati.md` e al `CREDITS.txt` generato per le piste.
2. **Niente dati Google** nelle piste (immagini, Street View, elevazioni, edifici). La mappa Google è ammessa
   solo come sfondo per scegliere le strade.
3. **Chiavi e token solo in `config.ini`**, che non va mai committato. Senza token o senza dati nella zona la
   pipeline deve proseguire senza errori.
4. **Mai sovrascrivere** piste installate non create dal programma; per le nostre si chiede sempre conferma.
5. **Test automatici** per ogni modifica strutturale (`tests/`), e la suite deve passare.
6. **Rispetto dei servizi pubblici.** OpenStreetMap, Nominatim, Overpass e i geoportali regionali sono
   offerti gratis da volontari ed enti pubblici. Mai aggirare i loro limiti (vedi sotto).

## Rispetto dei servizi pubblici · Being a good API citizen

Il programma è installato da molte persone e ognuna scarica per conto suo: il carico sui servizi si somma.
Per questo:

- **Dati OSM dagli estratti Geofabrik**, scaricati una volta e tenuti in cache 30 giorni; **Overpass solo
  come riserva**, con le risposte in cache. Non aggiungere chiamate a Overpass nel percorso normale e non
  usare mai l'API di modifica di OSM (`api.openstreetmap.org`) per leggere dati.
- **Nominatim** solo attraverso `pipeline/nominatim.py` (al massimo 1 richiesta al secondo, cache, niente
  ricerca mentre si scrive), come chiedono le
  [regole d'uso](https://operations.osmfoundation.org/policies/nominatim/). Un test lo verifica.
- **HTTP 429 / Retry-After**: si aspetta quanto chiede il server e, se è troppo, ci si ferma con un messaggio
  (`pipeline.cache.rispetta_limite`). **Mai** passare a un altro server, cambiare User-Agent o moltiplicare
  le richieste per aggirare un limite.
- Poche richieste in parallelo (le ortofoto ne usano 3), User-Agent del programma con il link al repository,
  attribuzioni sempre visibili nella mappa e nel `CREDITS.txt` delle piste.
- Le tessere di `tile.openstreetmap.org` servono solo a guardare la mappa
  ([regole](https://operations.osmfoundation.org/policies/tiles/)): niente scaricamento in blocco.

## Ambiente di sviluppo

```
installa.bat
tools\uv\uv.exe pip install --python .venv\Scripts\python.exe -r requirements-dev.txt
.venv\Scripts\python.exe -m pytest -q tests
avvia.bat
```

Le dipendenze sono bloccate con hash in `requirements.txt`, generato da `requirements.in`:

```
tools\uv\uv.exe pip compile requirements.in --python-version 3.12 --python-platform x86_64-pc-windows-msvc --generate-hashes --no-header -o requirements.txt
```

## Come è fatto

| Cartella | Contenuto |
|---|---|
| `app/` | server FastAPI locale (`server.py`), sicurezza (`sicurezza.py`), editor, Content Manager, aggiornamenti; `web/` pagine e script (niente CDN: librerie in `web/vendor/`) |
| `pipeline/` | fasi della creazione (`crea.py`), lavori in background, fonti dei dati in `fonti/` (OSM, DEM, ortofoto, edifici, …) |
| `geo/` | proiezioni, grafo stradale e percorso, confini delle regioni (`regioni.py`, dati ISTAT in `dati/`) |
| `mesh/` | strada, terreno, edifici, alberi, sfondo |
| `export/` | scrittura kn5, texture, cartella della pista, installazione |
| `qa/` | controlli automatici della pista e anteprime |
| `scripts/` | strumenti: confini ISTAT, collegamenti, creazione dello zip |

L'interfaccia è in `app/web/`: `i18n.js` contiene tutti i testi in italiano e inglese (un test controlla che
ogni chiave esista nelle due lingue). Per una nuova lingua copia il blocco `en`, traduci e aggiungi il pulsante.

## Aggiungere la foto aerea di una regione

Le foto aeree sono in `pipeline/fonti/ortofoto.py`, una voce per fornitore. Prima di proporne una:

1. **Licenza**: trova il documento ufficiale (pagina della Regione, metadati del catalogo, PDF della licenza)
   che dice CC BY / CC0 / IODL o simile **per quel volo**. Le ortofoto AGEA in genere *non* sono
   ridistribuibili: non vanno bene. Metti il link nella descrizione della pull request.
2. **Servizio**: serve un WMS (GetMap in EPSG:3857, JPEG o PNG) o un ArcGIS ImageServer (`exportImage`).
3. **Voce**: aggiungi un `Wms(...)` o `ArcGisImage(...)` con `id`, `label`, `attribution` (testo richiesto dalla
   licenza), `extent_ll` (lon/lat), `regione` (codice ISTAT, 1-20) o `provincia` (21 Bolzano, 22 Trento),
   `anno`, `parziale=True` se copre solo una parte della regione; aggiungila a `PROVIDERS`.
4. **Prova**: aggiungi un caso a `tests/test_italia.py` (`provider_for` in un punto della regione) e crea una
   pista di prova; controlla in `output/<pista>/` l'anteprima e il registro (`Foto aerea: …`).

La mappa iniziale si aggiorna da sola: la regione passa a «Foto aerea reale» (o «in parte»).

Codici ISTAT: 1 Piemonte, 2 Valle d'Aosta, 3 Lombardia, 4 Trentino-Alto Adige, 5 Veneto, 6 Friuli-Venezia
Giulia, 7 Liguria, 8 Emilia-Romagna, 9 Toscana, 10 Umbria, 11 Marche, 12 Lazio, 13 Abruzzo, 14 Molise,
15 Campania, 16 Puglia, 17 Basilicata, 18 Calabria, 19 Sicilia, 20 Sardegna.

Stato delle verifiche (dicembre 2026): fonti aperte trovate per Sicilia, Bolzano, Trento, Friuli-Venezia Giulia,
Emilia-Romagna; Valle d'Aosta ha l'ortofoto 2024 in CC BY 4.0 ma manca un servizio WMS pubblico verificato;
Piemonte 2023 ha un WMS con licenza non chiarita; Toscana, Lombardia, Sardegna, Liguria, Veneto, Lazio e il PCN
nazionale hanno solo voli AGEA o licenze non aperte. Una mano qui è preziosa.

## Pull request

- Una modifica per pull request, con descrizione di cosa cambia e come l'hai provata.
- Test verdi (`pytest -q tests`); la CI li esegue su Windows.
- Niente file di dati grandi, cache, piste generate o `config.ini` nel repository.
- Contribuendo accetti che il codice sia distribuito con licenza GPL-3.0.
