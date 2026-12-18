// Testi dell'interfaccia in italiano e inglese. Per aggiungere una lingua: copia il blocco "en", traduci i
// valori e aggiungi il pulsante in index.html / editor.html (vedi CONTRIBUTING.md).
"use strict";

const TESTI = {
  it: {
    "nav.crea": "Crea", "nav.editor": "Editor", "nav.info": "Info e crediti",
    "cerca.ph": "Cerca un luogo (es. {0})", "cerca.vai": "Vai", "cerca.nessuno": "Nessun risultato",
    "home.titolo": "Scegli una regione",
    "home.testo": "Passa il mouse sulla mappa e clicca una regione. In tutte le regioni puoi creare un tracciato con strade " +
      "OpenStreetMap, terreno reale, edifici e alberi; dove la Regione pubblica la foto aerea con licenza aperta, il " +
      "terreno ha anche la foto vera.",
    "liv.foto": "Foto aerea reale", "liv.parziale": "Foto aerea in parte", "liv.generato": "Texture generate",
    "liv.foto.d": "Terreno con la foto aerea della Regione (licenza aperta).",
    "liv.parziale.d": "Foto aerea solo dove i voli regionali la coprono; altrove texture generate.",
    "liv.generato.d": "Nessuna foto aerea con licenza aperta: il terreno è colorato in base all'uso del suolo (campi, boschi, prati).",
    "reg.crea": "Crea un tracciato qui", "reg.altimetria": "Altimetria", "reg.foto": "Foto aerea", "reg.nessuna": "nessuna con licenza aperta",
    "reg.contribuisci": "Conosci una fonte aperta? Aggiungila", "reg.tutte": "Tutte le regioni",
    "reg.clic": "Clicca per creare un tracciato",
    "p1.titolo": "1. Scegli le strade", "modo.percorso": "Percorso", "modo.area": "Area",
    "p1.aiuto": "Clicca i punti sulla mappa in ordine (1, 2, 3…): fra due punti consecutivi il tracciato segue la strada " +
      "più breve. <b>Trascina un punto</b> per spostarlo; per obbligare il tracciato a passare da una strada metti un punto " +
      "su quella strada. Le linee gialle mostrano le strade (avvicina la mappa per vederle).",
    "tipo.ab": "Punto-punto (A→B)", "tipo.anello": "Anello",
    "b.togli_punto": "Togli ultimo punto", "b.cancella": "Cancella",
    "forma.riquadro": "Riquadro", "forma.poligono": "Poligono",
    "area.aiuto.riquadro": "Clicca due angoli opposti del riquadro.",
    "area.aiuto.poligono": "Clicca i vertici del poligono; per chiuderlo clicca sul primo punto o su «Chiudi poligono».",
    "b.chiudi_poligono": "Chiudi poligono", "sterrate": "Includi strade sterrate e di servizio",
    "nessun_punto": "Nessun punto.", "un_punto": "1 punto: aggiungine almeno un altro.", "calcolo": "Calcolo del percorso…",
    "punti_n": "{0} punti", "anello": "anello", "puntopunto": "punto-punto", "nessuna_area": "Nessuna area.",
    "cerco_area": "Cerco le strade nell'area…", "strade_n": "{0} strade nell'area",
    "prep_attesa": "Sto preparando i dati delle strade: il percorso apparirà appena pronti.",
    "p2.titolo": "2. Opzioni", "terreno": "Dettaglio del terreno",
    "terreno.normale": "Normale: TINITALY 10 m (Sicilia 5 m)", "terreno.massimo": "Massimo: 2 m (solo Sicilia)",
    "larghezza": "Larghezza delle strade", "larg.0": "Reale (provinciale ≈ 6,5 m)", "larg.1": "Più larga: +1 m",
    "larg.2": "Molto più larga: +2 m",
    "p2.nota": "Ogni pista ha sempre il dettaglio completo: strada con strisce e guardrail, terreno reale, case con " +
      "facciate e tetti, alberi, paese sullo sfondo, erba 3D e pioggia con Custom Shaders Patch.",
    "p3.titolo": "3. Crea", "b.crea": "Crea la pista", "b.annulla": "Annulla", "log": "Registro",
    "dlg.titolo": "Crea la pista", "dlg.nome": "Nome della pista", "dlg.nome.ph": "es. {0}",
    "dlg.cartella": "Cartella della pista:", "dlg.installa": "Installa in Assetto Corsa",
    "dlg.dest": "Cartella delle piste di Assetto Corsa", "dlg.sfoglia": "Sfoglia…",
    "dlg.sostituisci": "Sostituisci la pista esistente",
    "dlg.non_trovata": "Cartella delle piste non trovata: usa «Sfoglia…» e scegli assettocorsa\\content\\tracks.",
    "dlg.altrui": "In quella cartella c'è già una pista «{0}» non creata da questo programma: scegli un altro nome.",
    "dlg.esiste": "Esiste già la pista «{0}» creata da questo programma.",
    "dlg.dove": "La pista verrà installata in: {0}",
    "dlg.finestra": "Si è aperta una finestra di Windows per scegliere la cartella (potrebbe essere dietro al browser)…",
    "err.percorso": "Prima traccia un percorso valido sulla mappa.", "err.area": "Prima disegna un'area sulla mappa.",
    "err.nome": "Dai un nome alla pista.",
    "mancano": "mancano {0}", "circa_s": "circa {0} s", "circa_min": "circa {0} min",
    "chiuso": "Interrotto: il programma si è chiuso durante la creazione.",
    "chiuso.banner": "<b>Il programma si è chiuso mentre creava la pista</b> (la creazione è persa). Riavvialo, ricarica questa pagina e premi di nuovo «Crea la pista».",
    "errore": "Errore: {0}",
    "ris.lunghezza": "Lunghezza", "ris.tipo": "Tipo", "ris.quota": "Quota min – max", "ris.salita": "Salita / discesa",
    "ris.pendenza": "Pendenza massima", "ris.gradino": "Gradino massimo sulla strada", "ris.triangoli": "Triangoli",
    "ris.kn5": "File kn5", "ris.altimetria": "Altimetria", "ris.foto": "Foto aerea", "ris.tempo": "Tempo",
    "ris.installata": "Pista installata.", "ris.non_installata": "Pista creata ma non installata. La trovi in: {0}",
    "ris.file": "File salvati in: {0}", "ris.cm": "Apri in Content Manager", "ris.editor": "Modifica nell'editor",
    "cm.aperto": "Content Manager aperto sulla pista: scegli l'auto e premi Go.",
    "cm.manca": "Content Manager non è installato (o non è mai stato avviato): apri la pista dal menu Drive di Assetto Corsa.",
    "prep.titolo": "Preparo i dati delle strade ({0})", "prep.solo": "solo la prima volta.", "prep.pronti": "Dati delle strade ({0}) pronti.",
    "prep.errore": "Errore nella preparazione dei dati OSM: {0}", "prep.ctrl": "Impossibile controllare i dati OSM: {0}",
    "aggiornato": "Il programma è stato aggiornato ma è ancora aperta la versione vecchia: chiudi la finestra del programma e riavvialo. Finché non lo fai, la creazione delle piste non funziona.",
    "avvio.errore": "Errore all'avvio: {0}",
    "agg.nuova": "È disponibile la versione {0} di AC open world creator.", "agg.vedi": "Novità e download",
    "info.titolo": "AC open world creator",
    "info.testo": "Crea piste per Assetto Corsa dalle strade reali italiane, solo con dati aperti. Progetto libero (GPL-3.0): " +
      "segnalazioni e miglioramenti sono benvenuti su GitHub.",
    "info.dati": "Dati e licenze", "chiudi": "Chiudi",
    "mappa.foto": "Foto aerea regionale", "mappa.osm": "Mappa OpenStreetMap",
    // editor
    "ed.titolo": "Editor del tracciato", "ed.pista": "Pista", "ed.scegli": "Scegli una pista già creata.",
    "ed.nessuna": "Nessuna pista creata finora: creane una dalla pagina Crea.",
    "ed.carico": "Carico la pista…", "ed.info": "{0}: {1} km, {2} imbocchi, {3} ponti.",
    "ed.quote": "Quote della strada",
    "ed.quote.aiuto": "Nel <b>profilo</b> in basso un clic mostra quel punto nella vista 3D. Per alzare o abbassare la strada " +
      "premi su un punto e <b>trascina su o giù</b> (5 cm per pixel; si raccorda per 30 m per lato, al massimo ±15 m). " +
      "Clic destro su un punto arancione per toglierlo. <b>Rotella</b> sul profilo per ingrandire, doppio clic per tornare a tutto.",
    "ed.ponti": "Ponti",
    "ed.ponti.aiuto": "Nel profilo tieni premuto <b>Maiusc</b> e trascina per segnare un tratto come ponte. Le fasce blu sono i ponti.",
    "ed.laterali": "Strade laterali",
    "ed.laterali.aiuto": "Nella vista 3D i paletti sono gli imbocchi: <b>rosso</b> = chiuso con le barriere, <b>verde</b> = aperto. Clicca un paletto per cambiarlo.",
    "ed.laterali.info": "{0} imbocchi: {1} chiusi, {2} aperti.",
    "ed.barriere": "Barriere",
    "ed.barriere.aiuto": "<b>Clicca una fila</b> di barriere per selezionarla. Trascinala per <b>spostarla</b>, trascina le palline " +
      "gialle per <b>allungarla o girarla</b>, <b>Canc</b> per <b>toglierla</b>. Con «Aggiungi» clicca dove inizia e dove finisce una nuova fila.",
    "ed.aggiungi": "Aggiungi", "ed.togli": "Togli", "ed.rimetti": "Rimetti",
    "ed.barr.vecchia": "Questa pista è stata creata con una versione vecchia: rigenerala una volta per poter modificare le barriere.",
    "ed.barr.info": "{0} file agli imbocchi ({1} tolte), {2} aggiunte da te.",
    "ed.barr.inizio": "Clicca dove inizia la nuova fila di barriere (Esc per annullare).",
    "ed.barr.fine": "Clicca dove finisce la nuova fila (Esc per annullare).",
    "ed.barr.sel": "Fila selezionata: {0} m, {1}.", "ed.barr.auto": "automatica", "ed.barr.tua": "aggiunta da te", "ed.barr.tolta": "tolta",
    "ed.rigenera": "Rigenera", "ed.installa": "Installa in Assetto Corsa", "ed.sostituisci": "Sostituisci la versione già installata",
    "ed.b.rigenera": "Rigenera la pista con le modifiche", "ed.fatto": "Fatto: pista rigenerata.",
    "ed.nessuna_corr": "Nessuna correzione.", "ed.nessun_ponte": "Nessun ponte.", "ed.togli_min": "togli", "ed.rimetti_min": "rimetti",
    "ed.osm": "OpenStreetMap", "ed.tuo": "aggiunto da te",
    "ed.legenda": "Trascina per ruotare · rotella per lo zoom · tasto destro per spostare · ? per i comandi",
    "ed.modifiche": "{0} modifiche non ancora applicate", "ed.salvate": "Nessuna modifica in sospeso",
    "ed.lascia": "Ci sono modifiche non applicate: se esci le perdi.",
    "ed.vista": "Vista", "ed.v.alto": "Dall'alto", "ed.v.partenza": "Partenza", "ed.v.tutto": "Tutta la pista",
    "ed.strati": "Mostra", "ed.s.barriere": "Barriere", "ed.s.imbocchi": "Imbocchi", "ed.s.percorso": "Linea del percorso",
    "ed.annulla": "Annulla (Ctrl+Z)", "ed.ripeti": "Ripeti (Ctrl+Y)",
    "ed.comandi": "Comandi", "ed.comandi.testo":
      "<b>Vista 3D</b>: trascina = ruota · rotella = zoom · tasto destro = sposta<br><b>Profilo</b>: clic = mostra il punto · " +
      "trascina su/giù = correggi la quota · Maiusc+trascina = ponte · clic destro = togli correzione · rotella = zoom · doppio clic = tutto<br>" +
      "<b>Tastiera</b>: Ctrl+Z annulla · Ctrl+Y ripeti · Canc toglie la fila selezionata · Esc annulla la selezione · ? questa guida",
    "ed.pendenza": "pendenza {0}%",
  },
  en: {
    "nav.crea": "Create", "nav.editor": "Editor", "nav.info": "About & credits",
    "cerca.ph": "Search a place (e.g. {0})", "cerca.vai": "Go", "cerca.nessuno": "No results",
    "home.titolo": "Choose a region",
    "home.testo": "Hover the map and click a region. Every region supports tracks built from OpenStreetMap roads, real " +
      "terrain, buildings and trees; where the Region publishes aerial photos under an open licence, the terrain also gets the real photo.",
    "liv.foto": "Real aerial photo", "liv.parziale": "Partial aerial photo", "liv.generato": "Generated textures",
    "liv.foto.d": "Terrain textured with the Region's aerial photo (open licence).",
    "liv.parziale.d": "Aerial photo only where the regional flights cover it; generated textures elsewhere.",
    "liv.generato.d": "No openly licensed aerial photo: terrain is coloured from land use (fields, woods, meadows).",
    "reg.crea": "Create a track here", "reg.altimetria": "Elevation", "reg.foto": "Aerial photo", "reg.nessuna": "none with an open licence",
    "reg.contribuisci": "Know an open source? Add it", "reg.tutte": "All regions",
    "reg.clic": "Click to create a track",
    "p1.titolo": "1. Pick the roads", "modo.percorso": "Route", "modo.area": "Area",
    "p1.aiuto": "Click points on the map in order (1, 2, 3…): between two consecutive points the track follows the shortest " +
      "road. <b>Drag a point</b> to move it; to force the track along a road, put a point on that road. Yellow lines show " +
      "the roads (zoom in to see them).",
    "tipo.ab": "Point to point (A→B)", "tipo.anello": "Loop",
    "b.togli_punto": "Remove last point", "b.cancella": "Clear",
    "forma.riquadro": "Rectangle", "forma.poligono": "Polygon",
    "area.aiuto.riquadro": "Click two opposite corners of the rectangle.",
    "area.aiuto.poligono": "Click the polygon vertices; to close it click the first point or «Close polygon».",
    "b.chiudi_poligono": "Close polygon", "sterrate": "Include dirt and service roads",
    "nessun_punto": "No points.", "un_punto": "1 point: add at least one more.", "calcolo": "Computing the route…",
    "punti_n": "{0} points", "anello": "loop", "puntopunto": "point to point", "nessuna_area": "No area.",
    "cerco_area": "Looking for roads in the area…", "strade_n": "{0} roads in the area",
    "prep_attesa": "Preparing road data: the route will appear as soon as it is ready.",
    "p2.titolo": "2. Options", "terreno": "Terrain detail",
    "terreno.normale": "Normal: TINITALY 10 m (Sicily 5 m)", "terreno.massimo": "Maximum: 2 m (Sicily only)",
    "larghezza": "Road width", "larg.0": "Real (provincial road ≈ 6.5 m)", "larg.1": "Wider: +1 m", "larg.2": "Much wider: +2 m",
    "p2.nota": "Every track always gets full detail: road with markings and guardrails, real terrain, houses with facades " +
      "and roofs, trees, town in the background, 3D grass and rain with Custom Shaders Patch.",
    "p3.titolo": "3. Create", "b.crea": "Create the track", "b.annulla": "Cancel", "log": "Log",
    "dlg.titolo": "Create the track", "dlg.nome": "Track name", "dlg.nome.ph": "e.g. {0}",
    "dlg.cartella": "Track folder:", "dlg.installa": "Install into Assetto Corsa",
    "dlg.dest": "Assetto Corsa tracks folder", "dlg.sfoglia": "Browse…", "dlg.sostituisci": "Replace the existing track",
    "dlg.non_trovata": "Tracks folder not found: use «Browse…» and pick assettocorsa\\content\\tracks.",
    "dlg.altrui": "That folder already holds a track «{0}» not made by this program: choose another name.",
    "dlg.esiste": "A track «{0}» made by this program already exists.",
    "dlg.dove": "The track will be installed in: {0}",
    "dlg.finestra": "A Windows dialog opened to pick the folder (it may be behind the browser)…",
    "err.percorso": "Draw a valid route on the map first.", "err.area": "Draw an area on the map first.",
    "err.nome": "Give the track a name.",
    "mancano": "{0} left", "circa_s": "about {0} s", "circa_min": "about {0} min",
    "chiuso": "Stopped: the program closed while creating the track.",
    "chiuso.banner": "<b>The program closed while creating the track</b> (the build is lost). Restart it, reload this page and press «Create the track» again.",
    "errore": "Error: {0}",
    "ris.lunghezza": "Length", "ris.tipo": "Type", "ris.quota": "Elevation min – max", "ris.salita": "Climb / descent",
    "ris.pendenza": "Max gradient", "ris.gradino": "Max step on the road", "ris.triangoli": "Triangles",
    "ris.kn5": "kn5 file", "ris.altimetria": "Elevation", "ris.foto": "Aerial photo", "ris.tempo": "Time",
    "ris.installata": "Track installed.", "ris.non_installata": "Track created but not installed. You will find it in: {0}",
    "ris.file": "Files saved in: {0}", "ris.cm": "Open in Content Manager", "ris.editor": "Edit in the editor",
    "cm.aperto": "Content Manager opened on the track: pick a car and press Go.",
    "cm.manca": "Content Manager is not installed (or was never started): open the track from Assetto Corsa's Drive menu.",
    "prep.titolo": "Preparing road data ({0})", "prep.solo": "first time only.", "prep.pronti": "Road data ({0}) ready.",
    "prep.errore": "Error preparing OSM data: {0}", "prep.ctrl": "Could not check OSM data: {0}",
    "aggiornato": "The program was updated but the old version is still running: close the program window and start it again. Track creation won't work until you do.",
    "avvio.errore": "Startup error: {0}",
    "agg.nuova": "AC open world creator {0} is available.", "agg.vedi": "What's new and download",
    "info.titolo": "AC open world creator",
    "info.testo": "Creates Assetto Corsa tracks from real Italian roads, using open data only. Free software (GPL-3.0): " +
      "issues and improvements are welcome on GitHub.",
    "info.dati": "Data and licences", "chiudi": "Close",
    "mappa.foto": "Regional aerial photo", "mappa.osm": "OpenStreetMap",
    "ed.titolo": "Track editor", "ed.pista": "Track", "ed.scegli": "Pick a track you already created.",
    "ed.nessuna": "No tracks yet: create one from the Create page.",
    "ed.carico": "Loading the track…", "ed.info": "{0}: {1} km, {2} side roads, {3} bridges.",
    "ed.quote": "Road elevation",
    "ed.quote.aiuto": "In the <b>profile</b> below a click shows that point in the 3D view. To raise or lower the road press " +
      "on a point and <b>drag up or down</b> (5 cm per pixel; blended over 30 m each side, at most ±15 m). Right-click an " +
      "orange point to remove it. <b>Wheel</b> on the profile to zoom, double-click to see everything.",
    "ed.ponti": "Bridges",
    "ed.ponti.aiuto": "In the profile hold <b>Shift</b> and drag to mark a stretch as a bridge. Blue bands are bridges.",
    "ed.laterali": "Side roads",
    "ed.laterali.aiuto": "In the 3D view the posts are side-road junctions: <b>red</b> = closed with barriers, <b>green</b> = open. Click a post to toggle it.",
    "ed.laterali.info": "{0} junctions: {1} closed, {2} open.",
    "ed.barriere": "Barriers",
    "ed.barriere.aiuto": "<b>Click a row</b> of barriers to select it. Drag it to <b>move</b> it, drag the yellow handles to " +
      "<b>stretch or turn</b> it, <b>Del</b> to <b>remove</b> it. With «Add» click where a new row starts and ends.",
    "ed.aggiungi": "Add", "ed.togli": "Remove", "ed.rimetti": "Restore",
    "ed.barr.vecchia": "This track was made with an older version: regenerate it once to edit the barriers.",
    "ed.barr.info": "{0} rows at junctions ({1} removed), {2} added by you.",
    "ed.barr.inizio": "Click where the new barrier row starts (Esc to cancel).",
    "ed.barr.fine": "Click where the new row ends (Esc to cancel).",
    "ed.barr.sel": "Selected row: {0} m, {1}.", "ed.barr.auto": "automatic", "ed.barr.tua": "added by you", "ed.barr.tolta": "removed",
    "ed.rigenera": "Regenerate", "ed.installa": "Install into Assetto Corsa", "ed.sostituisci": "Replace the installed version",
    "ed.b.rigenera": "Regenerate the track with the changes", "ed.fatto": "Done: track regenerated.",
    "ed.nessuna_corr": "No corrections.", "ed.nessun_ponte": "No bridges.", "ed.togli_min": "remove", "ed.rimetti_min": "restore",
    "ed.osm": "OpenStreetMap", "ed.tuo": "added by you",
    "ed.legenda": "Drag to rotate · wheel to zoom · right button to pan · ? for controls",
    "ed.modifiche": "{0} changes not applied yet", "ed.salvate": "No pending changes",
    "ed.lascia": "There are unapplied changes: leaving will lose them.",
    "ed.vista": "View", "ed.v.alto": "Top", "ed.v.partenza": "Start", "ed.v.tutto": "Whole track",
    "ed.strati": "Show", "ed.s.barriere": "Barriers", "ed.s.imbocchi": "Junctions", "ed.s.percorso": "Route line",
    "ed.annulla": "Undo (Ctrl+Z)", "ed.ripeti": "Redo (Ctrl+Y)",
    "ed.comandi": "Controls", "ed.comandi.testo":
      "<b>3D view</b>: drag = rotate · wheel = zoom · right button = pan<br><b>Profile</b>: click = show point · drag up/down = " +
      "fix elevation · Shift+drag = bridge · right-click = remove correction · wheel = zoom · double-click = all<br>" +
      "<b>Keyboard</b>: Ctrl+Z undo · Ctrl+Y redo · Del removes the selected row · Esc clears selection · ? this help",
    "ed.pendenza": "gradient {0}%",
  },
};

// fasi del lavoro (le etichette arrivano dal programma in italiano)
const FASI_EN = {
  osm: "OpenStreetMap data", percorso: "Route on the roads", dem: "Elevation", strada: "Road: shape, widths, profile",
  paesaggio: "Landscape: fields, meadows, woods", terreno: "Terrain blended into the road", edifici: "Buildings",
  arredo: "Guardrails, markings and posts", alberi: "Trees", sfondo: "Background: town and distant landscape",
  ortofoto: "Regional aerial photo on the terrain", oggetti: "Starts and timing", anteprime: "Preview images",
  export: "Writing the kn5 file and folder", controlli: "Automatic checks", installa: "Installing into Assetto Corsa",
};

// esempi nei segnaposto: un luogo diverso a ogni apertura (strade famose fra rally e passi di montagna)
const LUOGHI = ["Passo dello Stelvio", "Passo Giau", "Passo del Muraglione", "Passo della Futa", "Sanremo",
  "Il Ciocco", "Cerda", "Erice", "Nicolosi", "Alghero", "Tempio Pausania", "Passo del Turchino",
  "Piancavallo", "Passo della Cisa", "Colli Euganei", "Passo Pordoi", "Gran Sasso", "Sestriere",
  "Passo del Bocco", "Montepulciano", "Cividale del Friuli", "Passo San Pellegrino", "Pievepelago", "Collecchio"];
const LUOGO = LUOGHI[Math.floor(Math.random() * LUOGHI.length)];

function linguaIniziale() {
  try { const l = localStorage.getItem("lingua"); if (l && TESTI[l]) return l; } catch (_) { /* niente */ }
  return (navigator.language || "it").toLowerCase().startsWith("it") ? "it" : "en";
}
const LINGUA = linguaIniziale();
document.documentElement.lang = LINGUA;

function t(k, ...args) {
  const s = (TESTI[LINGUA] && TESTI[LINGUA][k]) ?? TESTI.it[k] ?? k;
  return s.replace(/\{(\d)\}/g, (_, i) => (args[i] ?? ""));
}
function faseLabel(f) { return LINGUA === "en" && FASI_EN[f.key] ? FASI_EN[f.key] : f.label; }
function numero(v, dec) {
  return Number(v).toLocaleString(LINGUA === "it" ? "it-IT" : "en-GB",
    dec == null ? undefined : { minimumFractionDigits: dec, maximumFractionDigits: dec });
}

// testi statici: data-i18n (testo), data-i18n-html (testo con <b>), data-i18n-ph (segnaposto), data-i18n-title
function applicaTesti(root = document) {
  root.querySelectorAll("[data-i18n]").forEach(el => { el.textContent = t(el.dataset.i18n); });
  root.querySelectorAll("[data-i18n-html]").forEach(el => { el.innerHTML = t(el.dataset.i18nHtml); });
  root.querySelectorAll("[data-i18n-ph]").forEach(el => { el.placeholder = t(el.dataset.i18nPh, LUOGO); });
  root.querySelectorAll("[data-i18n-title]").forEach(el => { el.title = t(el.dataset.i18nTitle); });
  root.querySelectorAll("[data-lang]").forEach(b => {
    b.classList.toggle("attivo", b.dataset.lang === LINGUA);
    b.onclick = () => {
      if (b.dataset.lang === LINGUA) return;
      try { localStorage.setItem("lingua", b.dataset.lang); } catch (_) { /* niente */ }
      if (typeof window.primaDiCambiareLingua === "function") window.primaDiCambiareLingua();
      location.reload();
    };
  });
}
document.addEventListener("DOMContentLoaded", () => applicaTesti());
