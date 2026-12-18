# Sicurezza · Security

## Come è protetto il programma

- **Solo locale**: il server ascolta su `127.0.0.1` (non è raggiungibile da altri PC della rete).
- **Solo le sue pagine**: le richieste devono avere `Host` = `127.0.0.1:<porta>` o `localhost:<porta>`
  (blocca il *DNS rebinding*); le richieste che modificano qualcosa devono avere un'`Origin` del programma
  (o nessuna) e contenuto JSON (blocca i form di altri siti, CSRF).
- **Pagine**: Content-Security-Policy restrittiva (niente script in linea né da altri siti, tranne Google Maps se
  configurato), `X-Frame-Options: DENY`, `nosniff`; niente documentazione automatica delle API.
- **File intermedi**: i file `pickle` del programma sono firmati (HMAC-SHA256) con una chiave casuale creata in
  `cache/.chiave_firma`; un file modificato o arrivato da fuori non viene aperto.
- **Richieste**: coordinate solo in Italia, numero di punti, estensione del percorso e dell'area limitati; nomi
  delle piste ridotti a `[a-z0-9_]`; nessun percorso di file scelto dalla pagina fuori dalla cartella `tracks`
  indicata dall'utente; le piste non create dal programma non vengono mai sovrascritte.
- **Installazione**: versione di *uv* fissa con impronta SHA-256 verificata; librerie con versioni e hash
  bloccati (`requirements.txt`); librerie della pagina incluse nel repository (`app/web/vendor/`).
- **Rete**: nessuna telemetria. Connessioni solo verso le fonti dei dati (CREDITS.md), Nominatim (ricerca dei
  luoghi), GitHub (avviso di nuove versioni, disattivabile), e le tessere della mappa nel browser.
- **Servizi esterni**: limiti di frequenza rispettati (Nominatim 1 richiesta al secondo con cache, attesa sui
  429 secondo Retry-After, nessun cambio di server per aggirare un limite); vedi CONTRIBUTING.md.
- **Segreti**: le chiavi stanno solo in `config.ini`, escluso da git.

## Segnalare una vulnerabilità

Non aprire una issue pubblica: usa **Security → Report a vulnerability** (GitHub private vulnerability
reporting) nella pagina del repository. Indica versione, passi per riprodurre e impatto. Risposta entro
qualche giorno; la correzione esce in una nuova release con i crediti, se li vuoi.

*Please report vulnerabilities privately via GitHub's "Report a vulnerability" button, not as public issues.*
