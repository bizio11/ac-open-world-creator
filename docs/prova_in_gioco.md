# Come provare la pista in Assetto Corsa

## Avvio
1. Scegli la regione, disegna il percorso e premi **Crea la pista**. Nella finestra che si apre controlla il nome e la cartella
   (è già quella di Assetto Corsa), poi premi **Crea**.
2. Alla fine compare "Pista installata".
3. Premi **Apri in Content Manager**: si apre Quick Drive con la pista già scelta in modalità **Practice**;
   scegli un'auto e premi **Go**. (A mano: Content Manager → **Drive** → tab **Track** → cerca la pista.)
   - Se la pista non compare: in Content Manager premi `F5` sulla lista delle piste (o riavvia CM).

## Cosa controllare (in ordine)

| # | Cosa | Come | Risultato giusto |
|---|---|---|---|
| 1 | La pista si carica | Practice → Go | Nessun messaggio di errore, auto sulla strada |
| 2 | Partenza nel posto giusto | Appena parte la sessione | Auto ferma sulla strada, rivolta nel verso del percorso (non contromano verso il primo punto) |
| 3 | Non è specchiata | Guarda la mappa in alto a destra (app "Map" di AC o la mini-mappa di CM) e confrontala con l'anteprima 2D | Stessa forma, non ribaltata destra/sinistra |
| 4 | Strada liscia | Guida piano tutto il percorso, poi più veloce | Nessun salto, gradino o "scalino" sotto le ruote; agli incroci può esserci un piccolo dosso |
| 5 | Niente buchi | Guarda la strada e il terreno ai lati | Nessuna striscia nera o trasparente, nessun punto in cui l'auto cade nel vuoto |
| 6 | Uscire di strada | Esci sull'erba e torna in strada | L'auto rallenta sull'erba (superficie GRASS) ma non sprofonda |
| 7 | Cronometro | Percorri tutto il tracciato | Punto-punto: il tempo parte dopo la partenza e si ferma all'arrivo. Anello: il giro si chiude passando dal via |
| 8 | Bordo della mappa | Vai verso il bordo della zona (300 m oltre il percorso) | Un muro **invisibile** blocca l'auto; oltre si vede lo sfondo |
| 9 | Prestazioni | Guarda gli FPS (CM → app FPS, o `Ctrl+Shift+F` di CSP) | Stabili. Ora la pista è più pesante (circa 775.000 vertici, 50 MB): dimmi gli FPS che vedi |
| 10 | Edifici | Guarda le case lungo il percorso e verso il paese | Case varie (colori, portoni, garage, balconi, tetti in coppi o terrazze con cisterne), appoggiate al terreno, finestre dritte (davanzale **sotto** la finestra) |
| 11 | Strada libera | Percorri tutto il tracciato | Nessuna casa o albero sulla carreggiata; contro una casa vicina o un guardrail l'auto si ferma |
| 12 | Paesaggio | Confronta con quello che ricordi della zona | Campi, prati, boschi e zone costruite più o meno dove sono nella realtà; alberi nei boschi e uliveti |
| 13 | Arredo | Guarda la strada | Strisce bianche ai bordi e in mezzo (continua nelle curve strette), guardrail sui rilevati, paletti bianchi e neri |
| 14 | Sfondo | Guarda verso il paese e verso il castello | Il paese di Mussomeli sullo sfondo, il castello Manfredonico sulla rupe con mura e merli |
| 15 | Colore del terreno | Guida di giorno con il sole alto | Il terreno **non** è bianco né abbagliante; si vedono i veri campi, sentieri e chiazze della foto aerea; accanto alla strada niente "asfalto dipinto" sul prato |
| 16 | Grana da vicino | Fermati e guarda il bordo strada | Il prato vicino non è una macchia sfocata: ha una grana fine (erba, terra) |
| 17 | Erba 3D (solo con CSP) | Content Manager → impostazioni CSP → Grass FX attivo | Ciuffi d'erba secca sui prati e più bassi sui campi, nessun ciuffo sull'asfalto o sulle rocce |
| 18 | Partenza e arrivo | Guarda davanti all'auto appena parte la sessione, poi arriva in fondo | Linea bianca e portale «PARTENZA» davanti a te; all'arrivo fascia a scacchi e portale «ARRIVO» (anello: un solo portale «PARTENZA · ARRIVO»); i pali non toccano la strada |
| 20 | Incroci | Rallenta agli incroci | Si vedono le strade laterali vere per circa 50 m (a T, a croce, a Y), raccordate alla strada senza gradini |
| 21 | Lampioni | Attraversa un paese | Lampioni grigi ogni 30 m su un lato, fuori dalla carreggiata |
| 19 | Case lungo la strada | Guida e guarda ai lati, poi verso l'orizzonte | Le case stanno lungo la strada e nei paesi; niente casolari sparsi per la campagna lontana |

**Mandami** per ogni punto: OK / non OK, e per i problemi la posizione (km dalla partenza o uno screenshot).

## Cosa NON c'è ancora (è normale)
- Marciapiedi, cartelli stradali, lampioni, linee elettriche.
- Interni del castello: è un volume di mura con merli, non un modello architettonico fedele.
- Altezze precise degli edifici dalla cartografia regionale (CTR).
- Linea per le auto guidate dal computer (IA): in questa versione le gare con avversari non funzionano bene;
  usa la modalità Practice o Hotlap.
- Telecamere dei replay (si usano quelle predefinite del gioco).

## Limiti noti
- **Incroci molto ripidi** (strade al 20-28% nel centro storico): possono avere un piccolo dosso di qualche
  centimetro. Il programma li segnala negli avvisi con la posizione. Miglioramento previsto nella tappa 5.
- **Ponti e sottopassi**: le due strade vengono messe alla stessa quota se la differenza è piccola; i veri
  sovrappassi non sono ancora rappresentati (vengono segnalati).
- **Strade vicine a quote diverse** (paesi a terrazze): fra le due strade il terreno può essere molto ripido.

- **Altezze degli edifici**: in OSM quasi nessun edificio ha l'altezza (a Mussomeli 1 su 500); le altezze
  reali vengono da Overture/Microsoft per circa 1 edificio su 7, le altre sono stimate (1-4 piani).
- **Copertura del suolo**: WorldCover è una classificazione automatica da satellite a 10 m: qualche campo
  può risultare prato o viceversa.

## Dove sono i file
- Pista installata: `...\assettocorsa\content\tracks\<nome>\`
- Copia di lavoro, immagini e controlli: `output\<nome>\` (`controlli.json` contiene il dettaglio dei controlli).
- Per togliere una pista: chiudi il gioco e cancella la sua cartella in `content\tracks`.
