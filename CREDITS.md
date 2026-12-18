# Crediti e licenze dei dati · Data credits and licences

Il programma scarica i dati quando servono: nel repository ci sono solo i confini semplificati delle regioni e
le librerie della pagina. Ogni pista creata contiene un `CREDITS.txt` con le attribuzioni delle fonti usate
davvero per quella pista.

## Dati geografici

| Uso | Fonte | Licenza |
|---|---|---|
| Strade, edifici, uso del suolo, alberi, ponti | © OpenStreetMap contributors, estratti Geofabrik e Overpass | ODbL 1.0 |
| Edifici mancanti in OSM | Overture Maps Foundation, tema buildings (solo fonti OSM e Microsoft, mai Google) | ODbL 1.0 / CDLA |
| Altimetria, tutta Italia | Tarquini S. et al. (2023), TINITALY 1.1, INGV, doi:10.13127/tinitaly/1.1 | CC BY 4.0 |
| Altimetria Sicilia 2 m / 5 m | Regione Siciliana, S.I.T.R., MDT 2 m volo ATA 2012-2013 | CC BY 4.0 |
| Altimetria di riserva | Copernicus WorldDEM-30 © DLR e.V. 2010-2014 e © Airbus Defence and Space GmbH 2014-2018, Unione Europea / ESA | Licenza Copernicus DEM (uso libero con attribuzione) |
| Copertura del suolo | ESA WorldCover 2021 | CC BY 4.0 |
| Confini delle regioni (mappa iniziale) | ISTAT, Confini delle unità amministrative a fini statistici, 1/1/2025, versione generalizzata (`geo/dati/`) | CC BY 4.0 |
| Ricerca dei luoghi | Nominatim, © OpenStreetMap contributors | ODbL 1.0 |
| Facciate dalle foto stradali (facoltativo) | Mapillary | CC BY-SA 4.0 |

## Foto aeree regionali

| Regione | Fonte | Licenza |
|---|---|---|
| Sicilia | Ortofoto 2022 20 cm, Regione Siciliana, S.I.T.R. | CC BY 4.0 (avviso generale SITR) |
| Alto Adige | Ortofoto 2023, Provincia autonoma di Bolzano - Alto Adige | CC BY 4.0 |
| Trentino | Ortofoto Digitale 2015 - PAT, Provincia autonoma di Trento, Ufficio Sistemi Informativi, Servizio Geologico | CC BY 2.5 Italia |
| Friuli-Venezia Giulia | True ortofoto 2017-2020, Regione autonoma Friuli Venezia Giulia (IRDAT) | CC BY 4.0 |
| Emilia-Romagna | Ortofoto RER 2022, 2023-24, 2025-26, Regione Emilia-Romagna | CC BY 4.0 |

Nella mappa del browser si vedono anche le tessere di OpenStreetMap (© OpenStreetMap contributors) e, solo se
configurata, la mappa Google (nessun dato Google entra nelle piste).

## Texture e modelli

Tutte le texture (asfalto, facciate, coppi, erba, alberi, barriere, …) e i modelli sono generati dal programma
(nessun asset esterno), tranne la foto aerea del terreno e le eventuali facciate Mapillary elencate sopra.

## Software

| Componente | Licenza |
|---|---|
| Leaflet 1.9.4 (`app/web/vendor/leaflet`) | BSD-2-Clause |
| three.js r160 (`app/web/vendor/three`) | MIT |
| Librerie Python (`requirements.txt`: FastAPI, NumPy, SciPy, Shapely, rasterio, pyosmium, moderngl, …) | rispettive licenze open source |
| `triangle` (J. R. Shewchuk, binding di D. Rufat) | gratuita per uso personale e di ricerca, non commerciale |
| uv (Astral), scaricato da `installa.bat` | MIT / Apache-2.0 |

Assetto Corsa è un marchio di Kunos Simulazioni; Content Manager è di x4fab. Progetto indipendente, non affiliato.
