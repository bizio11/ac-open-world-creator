"use strict";
// Pagina «Crea»: mappa delle regioni, scelta delle strade, creazione e installazione della pista.

const $ = (id) => document.getElementById(id);
const S = {
  modo: "percorso", punti: [], percorso: null, timerTratti: null, forma: "riquadro", vertici: [], chiusa: false,
  jobId: null, logFrom: 0, zonaControllata: false, preparazione: null, mappa: null, timer: null,
  cfg: null, regioni: [], geo: null, regione: null, slug: null,
};

const VERSIONE_PAGINA = 11;   // deve coincidere con VERSIONE in app/server.py

async function api(url, body) {
  const opt = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const r = await fetch(url, opt);
  let data = null;
  try { data = await r.json(); } catch (_) { /* risposta vuota */ }
  if (!r.ok) {
    const err = new Error((data && data.detail) || `Errore ${r.status}`);
    err.status = r.status;
    throw err;
  }
  return data;
}

function km(m) { return numero(m / 1000, 2) + " km"; }
function durata(s) {
  if (s == null) return "";
  if (s < 60) return t("circa_s", Math.max(5, Math.round(s / 5) * 5));
  return t("circa_min", Math.round(s / 60));
}
function banner(html, tipo) {
  const b = $("banner");
  if (!html) { b.hidden = true; return; }
  b.className = "banner" + (tipo ? " " + tipo : "");
  b.innerHTML = html;
  b.hidden = false;
}
function testo(el, s) { el.textContent = s; }
function el(tag, cls, txt) { const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; }

// ---------------------------------------------------------------- memoria della sessione (ricarica / cambio lingua)
function salvaStato() {
  try {
    sessionStorage.setItem("stato", JSON.stringify({ regione: S.regione && S.regione.cod, modo: S.modo, punti: S.punti,
      vertici: S.vertici, chiusa: S.chiusa, forma: S.forma, anello: anello(), sterrate: $("sterrate").checked,
      vista: S.mappa && S.regione ? { c: S.mappa.centro(), z: S.mappa.vista() && S.mappa.vista().zoom } : null }));
  } catch (_) { /* niente */ }
}
function leggiStato() { try { return JSON.parse(sessionStorage.getItem("stato") || "null"); } catch (_) { return null; } }
window.primaDiCambiareLingua = salvaStato;
window.addEventListener("pagehide", salvaStato);

// ---------------------------------------------------------------- schermata iniziale: le regioni d'Italia
const COLORE = { foto: "#2fbf71", parziale: "#e8b931", generato: "#4c8df6" };
const H = { map: null, layer: {}, sel: null };

function regione(cod) { return S.regioni.find(r => r.cod === cod); }

function creaMappaRegioni() {
  H.map = L.map("mappa-home", { zoomControl: false, attributionControl: true, zoomSnap: 0.25, minZoom: 5, maxZoom: 9,
    maxBounds: [[33, 3], [49.5, 22]], keyboard: false });
  H.map.attributionControl.setPrefix(false).addAttribution("Confini: ISTAT (CC BY 4.0)");
  L.control.zoom({ position: "bottomright" }).addTo(H.map);
  L.geoJSON(S.geo, {
    style: f => stile(regione(f.properties.cod), false),
    onEachFeature: (f, layer) => {
      const r = regione(f.properties.cod);
      H.layer[r.cod] = layer;
      layer.bindTooltip(`${r.nome} · ${t("liv." + r.livello)}`, { sticky: true, className: "etichetta-regione", direction: "top", offset: [0, -8] });
      layer.on("mouseover", () => evidenzia(r.cod, true));
      layer.on("mouseout", () => evidenzia(r.cod, false));
      layer.on("click", () => scegliRegione(r.cod));
      layer.on("dblclick", e => { L.DomEvent.stop(e); entraInRegione(r.cod); });
    },
  }).addTo(H.map);
  H.map.doubleClickZoom.disable();
  adattaItalia();
  window.addEventListener("resize", adattaItalia);
}
function adattaItalia() { if (H.map && !$("mappa-home").hidden) { H.map.invalidateSize(); H.map.fitBounds([[36.4, 6.6], [47.1, 18.6]], { padding: [10, 10] }); } }

function stile(r, su) {
  const sel = H.sel === r.cod;
  return { color: sel ? "#ffffff" : COLORE[r.livello], weight: sel ? 2.5 : su ? 2 : 1, opacity: .9,
    fillColor: COLORE[r.livello], fillOpacity: sel ? .62 : su ? .55 : .28 };
}
function evidenzia(cod, su) {
  const r = regione(cod), l = H.layer[cod];
  if (l) { l.setStyle(stile(r, su)); if (su) l.bringToFront(); }
  const li = document.querySelector(`#lista-regioni li[data-cod="${cod}"]`);
  if (li) li.classList.toggle("su", su || H.sel === cod);
}

function listaRegioni() {
  const ul = $("lista-regioni");
  ul.innerHTML = "";
  S.regioni.forEach(r => {
    const li = el("li");
    li.dataset.cod = r.cod;
    li.append(el("span", "pallino " + r.livello), el("span", "nome", r.nome), el("span", "badge " + r.livello, t("liv." + r.livello)));
    li.onmouseenter = () => evidenzia(r.cod, true);
    li.onmouseleave = () => evidenzia(r.cod, false);
    li.onclick = () => scegliRegione(r.cod);
    li.ondblclick = () => entraInRegione(r.cod);
    li.title = t("reg.clic");
    ul.append(li);
  });
}

function scegliRegione(cod) {
  const prima = H.sel;
  H.sel = cod;
  if (prima != null) evidenzia(prima, false);
  evidenzia(cod, true);
  const r = regione(cod);
  testo($("sr-nome"), r.nome);
  const b = $("sr-badge"); b.className = "badge " + r.livello; testo(b, t("liv." + r.livello));
  testo($("sr-desc"), t("liv." + r.livello + ".d"));
  testo($("sr-dem"), r.dem);
  testo($("sr-foto"), r.foto.length ? r.foto.join(" · ") : t("reg.nessuna"));
  $("sr-contrib").hidden = r.livello === "foto";
  $("sr-crea").onclick = () => entraInRegione(cod);
  $("scheda-regione").hidden = false;
}

function mostraRegioni() {
  salvaStato();
  S.regione = null;
  $("pane-crea").hidden = true;
  $("mappa").hidden = true;
  $("pane-regioni").hidden = false;
  $("mappa-home").hidden = false;
  $("scheda-regione").hidden = H.sel == null;
  adattaItalia();
}

async function entraInRegione(cod, dove) {
  const r = regione(cod);
  S.regione = r;
  $("scheda-regione").hidden = true;
  $("pane-regioni").hidden = true;
  $("mappa-home").hidden = true;
  $("pane-crea").hidden = false;
  $("mappa").hidden = false;
  testo($("crea-regione"), r.nome);
  const b = $("crea-badge"); b.className = "badge " + r.livello; testo(b, t("liv." + r.livello));
  testo($("crea-fonti"), `${t("reg.altimetria")}: ${r.dem} · ${t("reg.foto")}: ${r.foto.length ? r.foto.join(" · ") : t("reg.nessuna")}`);
  if (!S.mappa) {
    S.mappa = await creaMappa($("mappa"), { ...S.cfg, centro: [r.centro[1], r.centro[0]], zoom: 9 }, onClickMappa, (m) => banner(m, "warn"));
    S.mappa.quandoSiMuove(() => { caricaTratti(); });
  }
  S.mappa.aggiorna();
  S.mappa.base(r.livello !== "generato");
  const f = S.geo.features.find(x => x.properties.cod === cod);
  S.mappa.contorno(f);
  if (dove) S.mappa.vai(dove[0], dove[1], dove[2] || 15);
  else S.mappa.adatta(r.bbox);
  disegnaPunti();
  if (S.punti.length > 1) aggiornaPercorso();
  if (S.chiusa) { S.mappa.forma(S.vertici, true); aggiornaArea(); }
  caricaTratti();
  salvaStato();
}

// ---------------------------------------------------------------- mappa della regione
function onClickMappa(lat, lon) {
  controllaZona(lat, lon);
  if (S.modo === "percorso") {
    // un clic = il punto successivo (numerato in ordine); i punti si trascinano per correggere
    S.punti.push([lat, lon]);
    aggiornaPercorso();
    return;
  }
  if (S.chiusa) { S.vertici = []; S.chiusa = false; S.mappa.strade([]); }
  if (S.forma === "riquadro") {
    S.vertici.push([lat, lon]);
    if (S.vertici.length === 2) {
      const [a, b] = S.vertici;
      S.vertici = [[a[0], a[1]], [a[0], b[1]], [b[0], b[1]], [b[0], a[1]]];
      S.chiusa = true;
      aggiornaArea();
    }
  } else if (S.vertici.length >= 3 && vicino(S.vertici[0], [lat, lon], 25)) {
    S.chiusa = true;
    aggiornaArea();
  } else {
    S.vertici.push([lat, lon]);
  }
  S.mappa.forma(S.vertici, S.chiusa);
  aggiornaAiutoArea();
}

function vicino(a, b, metri) {
  const dy = (a[0] - b[0]) * 111320, dx = (a[1] - b[1]) * 111320 * Math.cos(a[0] * Math.PI / 180);
  return Math.hypot(dx, dy) < metri;
}

function disegnaPunti() { if (S.mappa) S.mappa.punti(S.punti, spostaPunto); }
function spostaPunto(i, lat, lon) { S.punti[i] = [lat, lon]; aggiornaPercorso(); }

// strade della zona (solo come guida)
function caricaTratti() {
  clearTimeout(S.timerTratti);
  S.timerTratti = setTimeout(async () => {
    if (!S.mappa || !S.regione) return;
    if (S.modo !== "percorso") { S.mappa.tratti([]); return; }
    const v = S.mappa.vista();
    if (!v) return;
    if (v.zoom < 14) { S.mappa.tratti([]); return; }
    try {
      const r = await api("/api/tratti", { sud: v.sud, ovest: v.ovest, nord: v.nord, est: v.est,
                                            sterrate: $("sterrate").checked });
      S.mappa.tratti(r.troppo_lontano ? [] : r.tratti, null);
    } catch (_) { /* la guida è facoltativa */ }
  }, 250);
}

function aggiornaPercorso() {
  clearTimeout(S.timer);
  disegnaPunti();
  S.timer = setTimeout(async () => {
    const info = $("info-percorso");
    if (S.punti.length < 2) {
      S.percorso = null;
      if (S.mappa) S.mappa.percorso(null);
      testo(info, S.punti.length ? t("un_punto") : t("nessun_punto"));
      salvaStato();
      return;
    }
    testo(info, t("calcolo"));
    try {
      const r = await api("/api/percorso", { punti: S.punti, anello: anello(), sterrate: $("sterrate").checked });
      S.percorso = r;
      S.mappa.percorso(r.coordinate);
      info.innerHTML = "";
      info.append(el("div", "km", km(r.lunghezza_m)), `${t("punti_n", S.punti.length)} · ${r.anello ? t("anello") : t("puntopunto")}`);
      r.avvisi.forEach(a => info.append(el("div", "avviso", a)));
    } catch (e) {
      S.percorso = null;
      S.mappa.percorso(null);
      info.innerHTML = "";
      info.append(el("div", "errore", e.status === 409 ? t("prep_attesa") : e.message));
    }
    salvaStato();
  }, 200);
}

async function aggiornaArea() {
  const info = $("info-area");
  if (!S.chiusa) return;
  testo(info, t("cerco_area"));
  try {
    const r = await api("/api/area", { poligono: S.vertici, sterrate: $("sterrate").checked });
    S.mappa.strade(r.strade);
    info.innerHTML = "";
    info.append(el("div", "km", km(r.lunghezza_m)), t("strade_n", r.n_strade));
  } catch (e) {
    info.innerHTML = "";
    info.append(el("div", "errore", e.status === 409 ? t("prep_attesa") : e.message));
  }
  salvaStato();
}

function aggiornaAiutoArea() {
  const poli = S.forma === "poligono";
  $("chiudi-poligono").hidden = !poli || S.chiusa || S.vertici.length < 3;
  testo($("aiuto-area"), poli ? t("area.aiuto.poligono") : t("area.aiuto.riquadro"));
  if (!S.vertici.length) testo($("info-area"), t("nessuna_area"));
}

function anello() { const r = document.querySelector("input[name=tipo]:checked"); return !!r && r.value === "anello"; }

function cambiaModo(modo) {
  S.modo = modo;
  document.querySelectorAll(".tab").forEach(x => x.classList.toggle("attivo", x.dataset.modo === modo));
  $("pane-percorso").hidden = modo !== "percorso";
  $("pane-area").hidden = modo !== "area";
  caricaTratti();
}

// ---------------------------------------------------------------- dati OSM della zona
async function controllaZona(lat, lon) {
  if (S.zonaControllata || S.preparazione) return;
  S.zonaControllata = true;
  try {
    const z = await api(`/api/zona?lat=${lat}&lon=${lon}`);
    if (z.pronta) { if (z.messaggio) banner(z.messaggio, "warn"); return; }
    const p = z.job_id ? { job_id: z.job_id } : await api("/api/zona/prepara", { lat, lon });
    if (p.job_id) seguiPreparazione(p.job_id, z.regione);
  } catch (e) {
    banner(t("prep.ctrl", e.message), "warn");
    S.zonaControllata = false;
  }
}

function seguiPreparazione(jobId, nome) {
  S.preparazione = jobId;
  const giro = async () => {
    let j;
    try { j = await api(`/api/job/${jobId}?log_from=99999`); } catch (_) { setTimeout(giro, 2000); return; }
    if (j.stato === "completato") {
      banner(t("prep.pronti", nome));
      setTimeout(() => banner(null), 4000);
      S.preparazione = null;
      if (S.modo === "percorso") { aggiornaPercorso(); caricaTratti(); } else aggiornaArea();
      return;
    }
    if (j.stato === "errore") {
      banner(t("prep.errore", j.errore), "warn");
      S.preparazione = null;
      S.zonaControllata = false;
      return;
    }
    const pct = Math.round(j.progresso * 100);
    banner(`<b>${t("prep.titolo", nome)}</b> ${t("prep.solo")}<br><span id="bmsg"></span><div class="barra"><div style="width:${pct}%"></div></div>`
      + `<small>${pct}% ${durata(j.eta_s)}</small>`);
    testo($("bmsg"), j.messaggio);
    setTimeout(giro, 1000);
  };
  giro();
}

// ---------------------------------------------------------------- finestra «Crea»
const D = { timer: null, ok: false };

function leggiMemoria(k) { try { return localStorage.getItem(k) || ""; } catch (_) { return ""; } }
function scriviMemoria(k, v) { try { localStorage.setItem(k, v); } catch (_) { /* niente */ } }

function apriDialogo() {
  if (S.modo === "percorso" && !S.percorso) { alert(t("err.percorso")); return; }
  if (S.modo === "area" && !S.chiusa) { alert(t("err.area")); return; }
  $("dlg-nome").value = leggiMemoria("ultimo_nome");
  $("dlg-dest").value = leggiMemoria("cartella_tracks");
  $("dlg-sovr").checked = false;
  $("dialogo").hidden = false;
  $("dlg-nome").focus();
  controllaDestinazione();
}

function controllaDestinazione() {
  clearTimeout(D.timer);
  D.timer = setTimeout(async () => {
    const nome = $("dlg-nome").value.trim();
    const installa = $("dlg-installa").checked;
    $("dlg-dest-box").hidden = !installa;
    const stato = $("dlg-stato");
    stato.className = "info piccolo";
    $("dlg-sovr-box").hidden = true;
    if (!nome) { testo($("dlg-slug"), "—"); D.ok = false; aggiornaOk(); return; }
    try {
      const r = await api(`/api/destinazione?nome=${encodeURIComponent(nome)}&cartella=${encodeURIComponent($("dlg-dest").value.trim())}`);
      testo($("dlg-slug"), r.slug);
      if (!installa) { D.ok = true; aggiornaOk(); return; }
      if (!$("dlg-dest").value.trim() && r.tracks) $("dlg-dest").value = r.tracks;
      if (!r.trovata || !r.valida) {
        stato.classList.add("errore"); testo(stato, t("dlg.non_trovata")); D.ok = false;
      } else if (r.esiste && !r.nostra) {
        stato.classList.add("errore"); testo(stato, t("dlg.altrui", r.slug)); D.ok = false;
      } else if (r.esiste) {
        testo(stato, t("dlg.esiste", r.slug));
        $("dlg-sovr-box").hidden = false;
        D.ok = $("dlg-sovr").checked;
      } else {
        stato.innerHTML = "";
        stato.append(el("span", "ok-testo", t("dlg.dove", r.cartella)));
        D.ok = true;
      }
    } catch (e) {
      stato.classList.add("errore"); testo(stato, e.message); D.ok = false;
    }
    aggiornaOk();
  }, 250);
}

function aggiornaOk() { $("dlg-ok").disabled = !D.ok; }

async function sfoglia() {
  $("dlg-sfoglia").disabled = true;
  testo($("dlg-stato"), t("dlg.finestra"));
  try {
    const r = await api("/api/sfoglia", { iniziale: $("dlg-dest").value.trim() });
    if (r.cartella) $("dlg-dest").value = r.cartella;
  } finally {
    $("dlg-sfoglia").disabled = false;
    controllaDestinazione();
  }
}

// ---------------------------------------------------------------- creazione
async function crea() {
  const nome = $("dlg-nome").value.trim();
  if (!nome) { alert(t("err.nome")); return; }
  scriviMemoria("ultimo_nome", nome);
  const installa = $("dlg-installa").checked;
  const dest = $("dlg-dest").value.trim();
  if (installa && dest) scriviMemoria("cartella_tracks", dest);
  const req = {
    nome, modalita: S.modo, punti: S.punti, anello: anello(),
    poligono: S.chiusa ? S.vertici : [], sterrate: $("sterrate").checked,
    // dettaglio minimo fisso (edifici completi, alberi, foto aerea): vedi Richiesta.validate
    terreno: $("terreno").value, edifici: "normale", alberi: true, ortofoto: true,
    allarga: Number($("allarga").value),
    installa, destinazione: installa ? dest : "", sovrascrivi: $("dlg-sovr").checked,
  };
  $("dialogo").hidden = true;
  try {
    const r = await api("/api/crea", req);
    S.jobId = r.job_id;
    S.slug = $("dlg-slug").textContent;
    S.logFrom = 0;
    $("log").textContent = "";
    $("risultato").hidden = true;
    $("lavoro").hidden = false;
    $("stato-lavoro").classList.remove("errore");
    $("crea").disabled = true;
    seguiLavoro();
  } catch (e) { alert(e.message); }
}

async function seguiLavoro() {
  let j;
  try {
    j = await api(`/api/job/${S.jobId}?log_from=${S.logFrom}`);
  } catch (e) {
    // il programma non risponde (finestra chiusa, PC riavviato…) o non conosce più questo lavoro
    S.errori = (S.errori || 0) + 1;
    if (e.status === 404 || S.errori >= 10) {
      testo($("stato-lavoro"), t("chiuso"));
      banner(t("chiuso.banner"), "warn");
      $("crea").disabled = false;
      return;
    }
    setTimeout(seguiLavoro, 1500);
    return;
  }
  S.errori = 0;
  $("barra-piena").style.width = Math.round(j.progresso * 100) + "%";
  const eta = j.stato === "in_corso" ? durata(j.eta_s) : "";
  testo($("stato-lavoro"), `${Math.round(j.progresso * 100)}% · ${j.messaggio}${eta ? " · " + t("mancano", eta) : ""}`);
  const ol = $("fasi");
  ol.innerHTML = "";
  j.fasi.forEach(f => ol.append(el("li", f.stato, faseLabel(f))));
  if (j.log.length) {
    const pre = $("log");
    pre.textContent += j.log.join("\n") + "\n";
    pre.scrollTop = pre.scrollHeight;
    S.logFrom = j.log_totale;
  }
  if (j.stato === "errore") {
    $("risultato").hidden = false;
    $("risultato").innerHTML = "";
    $("risultato").append(el("div", "info errore", j.errore));
  }
  if (["completato", "errore", "annullato"].includes(j.stato)) {
    $("crea").disabled = false;
    $("annulla-lavoro").hidden = true;
    if (j.stato === "completato") mostraRisultato(j.risultato);
    if (j.stato === "errore") { testo($("stato-lavoro"), t("errore", j.errore)); $("stato-lavoro").classList.add("errore"); }
    return;
  }
  $("annulla-lavoro").hidden = false;
  setTimeout(seguiLavoro, 700);
}

async function apriInCM(slug, msgEl) {
  try {
    const r = await api("/api/cm/apri", { slug });
    testo(msgEl, r.aperto ? t("cm.aperto") : t("cm.manca"));
  } catch (e) { testo(msgEl, e.message); }
}

function mostraRisultato(r) {
  const box = $("risultato");
  box.innerHTML = "";
  const s = r.riepilogo || {};
  const righe = [
    ["ris.lunghezza", s.lunghezza_km != null ? numero(s.lunghezza_km) + " km" : null],
    ["ris.tipo", s.tipo],
    ["ris.quota", s.quota_min != null ? `${Math.round(s.quota_min)} – ${Math.round(s.quota_max)} m` : null],
    ["ris.salita", s.salita_m != null ? `${s.salita_m} / ${s.discesa_m} m` : null],
    ["ris.pendenza", s.pendenza_max_pct != null ? s.pendenza_max_pct + "%" : null],
    ["ris.gradino", s.gradino_max_cm != null ? s.gradino_max_cm + " cm" : null],
    ["ris.triangoli", s.triangoli != null ? numero(s.triangoli) : null],
    ["ris.kn5", s.dimensione_mb != null ? s.dimensione_mb + " MB" : null],
    ["ris.altimetria", s.fonti_altimetria ? Object.keys(s.fonti_altimetria).join(", ") : null],
    ["ris.tempo", s.tempo_s != null ? s.tempo_s + " s" : null],
  ];
  const tab = document.createElement("table");
  righe.filter(x => x[1] != null && x[1] !== "").forEach(([k, v]) => {
    const tr = tab.insertRow();
    testo(tr.insertCell(), t(k));
    testo(tr.insertCell(), String(v));
  });
  box.append(tab);
  const msg = el("div", "info");
  const azioni = el("div", "azioni");
  if (s.installata_in) {
    msg.append(el("b", "ok-testo", t("ris.installata")), el("div", "piccolo", s.installata_in));
    if (S.cfg.content_manager) {
      const b = el("button", "primario", t("ris.cm"));
      b.type = "button";
      const m = el("div", "nota");
      b.onclick = () => apriInCM(S.slug, m);
      azioni.append(b);
      box.append(msg, azioni, m);
    } else box.append(msg);
  } else {
    testo(msg, t("ris.non_installata", r.cartella_pista || r.cartella));
    box.append(msg);
  }
  const ed = el("a", "bottone", t("ris.editor"));
  ed.href = "/editor?pista=" + encodeURIComponent(S.slug || "");
  const az2 = el("div", "azioni"); az2.append(ed); box.append(az2);
  (s.avvisi || []).concat(s.problemi || []).forEach(a => box.append(el("div", "avviso", "• " + a)));
  (r.immagini || []).forEach(src => {
    const img = document.createElement("img");
    img.src = src + "?t=" + Date.now();
    img.alt = "";
    img.onclick = () => { const v = $("visore"); v.querySelector("img").src = img.src; v.hidden = false; };
    box.append(img);
  });
  box.append(el("p", "nota", t("ris.file", r.cartella)));
  box.hidden = false;
}

// ---------------------------------------------------------------- ricerca di un luogo
async function cerca(e) {
  e.preventDefault();
  const q = $("cerca-q").value.trim();
  const ul = $("cerca-risultati");
  if (!q) return;
  try {
    const res = await api("/api/cerca?q=" + encodeURIComponent(q));
    ul.innerHTML = "";
    res.forEach(x => {
      const li = el("li", null, x.nome);
      li.onclick = async () => {
        ul.hidden = true;
        if (S.regione && x.regione === S.regione.cod) { S.mappa.vai(x.lat, x.lon, 15); return; }
        if (x.regione) entraInRegione(x.regione, [x.lat, x.lon, 15]);
      };
      ul.append(li);
    });
    if (!res.length) ul.append(el("li", null, t("cerca.nessuno")));
    ul.hidden = false;
  } catch (err) { alert(err.message); }
}

// ---------------------------------------------------------------- informazioni e crediti
function apriInfo() {
  const ul = $("info-fonti");
  ul.innerHTML = "";
  (S.cfg.crediti || []).forEach(c => ul.append(el("li", null, c)));
  testo($("info-versione"), "v" + S.cfg.versione_programma);
  $("info").hidden = false;
}

// ---------------------------------------------------------------- avvio
async function avvia() {
  const [cfg, reg] = await Promise.all([api("/api/config"), api("/api/regioni")]);
  S.cfg = cfg;
  S.regioni = reg.regioni;
  S.geo = reg.geojson;
  if (cfg.versione !== VERSIONE_PAGINA) {
    banner(t("aggiornato"), "warn");
    $("crea").disabled = true;
  }
  listaRegioni();
  creaMappaRegioni();
  if (cfg.aggiornamenti) api("/api/aggiornamento").then(a => {
    if (!a.disponibile || cfg.versione !== VERSIONE_PAGINA) return;
    banner(`${t("agg.nuova", a.versione)} <a id="agg-link" target="_blank" rel="noopener">${t("agg.vedi")}</a>`);
    $("agg-link").href = a.url;
  }).catch(() => { /* facoltativo */ });

  document.querySelectorAll(".tab").forEach(b => b.onclick = () => { cambiaModo(b.dataset.modo); salvaStato(); });
  document.querySelectorAll("input[name=tipo]").forEach(r => r.onchange = aggiornaPercorso);
  document.querySelectorAll("input[name=forma]").forEach(r => r.onchange = () => {
    S.forma = r.value; S.vertici = []; S.chiusa = false; S.mappa.forma([]); S.mappa.strade([]); aggiornaAiutoArea();
  });
  $("sterrate").onchange = () => { caricaTratti(); aggiornaPercorso(); aggiornaArea(); };
  $("annulla-punto").onclick = () => { S.punti.pop(); aggiornaPercorso(); };
  $("cancella-percorso").onclick = () => { S.punti = []; aggiornaPercorso(); };
  $("chiudi-poligono").onclick = () => { S.chiusa = true; S.mappa.forma(S.vertici, true); aggiornaAiutoArea(); aggiornaArea(); };
  $("cancella-area").onclick = () => { S.vertici = []; S.chiusa = false; S.mappa.forma([]); S.mappa.strade([]); aggiornaAiutoArea(); salvaStato(); };
  $("crea").onclick = apriDialogo;
  $("dlg-ok").onclick = crea;
  $("dlg-annulla").onclick = () => { $("dialogo").hidden = true; };
  $("dlg-sfoglia").onclick = sfoglia;
  $("dlg-nome").oninput = controllaDestinazione;
  $("dlg-dest").oninput = controllaDestinazione;
  $("dlg-installa").onchange = controllaDestinazione;
  $("dlg-sovr").onchange = controllaDestinazione;
  $("annulla-lavoro").onclick = () => S.jobId && api(`/api/job/${S.jobId}/annulla`, {});
  $("visore").onclick = () => { $("visore").hidden = true; };
  $("b-regioni").onclick = mostraRegioni;
  $("b-info").onclick = apriInfo;
  $("info-chiudi").onclick = () => { $("info").hidden = true; };
  $("cerca").onsubmit = cerca;
  document.addEventListener("click", (e) => { if (!$("cerca").contains(e.target)) $("cerca-risultati").hidden = true; });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") { $("dialogo").hidden = true; $("info").hidden = true; $("visore").hidden = true; }
  });
  testo($("info-percorso"), t("nessun_punto"));
  aggiornaAiutoArea();

  // ripresa dopo una ricarica o un cambio di lingua
  const st = leggiStato();
  if (st && st.regione && regione(st.regione)) {
    S.punti = st.punti || []; S.vertici = st.vertici || []; S.chiusa = !!st.chiusa; S.forma = st.forma || "riquadro";
    $("sterrate").checked = !!st.sterrate;
    document.querySelector(`input[name=tipo][value=${st.anello ? "anello" : "ab"}]`).checked = true;
    document.querySelector(`input[name=forma][value=${S.forma}]`).checked = true;
    cambiaModo(st.modo === "area" ? "area" : "percorso");
    aggiornaAiutoArea();
    await entraInRegione(st.regione, st.vista && st.vista.c ? [st.vista.c[0], st.vista.c[1], st.vista.z || 14] : null);
  }
}

avvia().catch(e => banner(t("avvio.errore", e.message), "warn"));
