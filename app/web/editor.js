// Editor del tracciato: vista 3D della pista generata, profilo altimetrico con correzioni di quota,
// ponti segnati a mano, imbocchi delle laterali aperti o chiusi, rigenerazione con le modifiche.
import * as THREE from "/static/vendor/three/three.module.js";
import { OrbitControls } from "/static/vendor/three/addons/controls/OrbitControls.js";

const $ = (id) => document.getElementById(id);
const E = {
  meta: null, correzioni: [], ponti: [], senza: [], aperte: [], drag: null, sel: null,
  view: { s0: 0, s1: 1 }, hoverS: null, jobId: null, storia: [], futuro: [], base: null, cfg: {},
};
const el = (tag, cls, txt) => { const e = document.createElement(tag); if (cls) e.className = cls; if (txt != null) e.textContent = txt; return e; };

// ------------------------------------------------------------------------------------------- annulla / ripeti
// Ogni modifica salva prima lo stato: Ctrl+Z torna indietro, Ctrl+Y rifà. «Sporco» = diverso dalla pista caricata.
function istantanea() {
  return JSON.stringify({ c: E.correzioni, p: E.ponti, s: E.senza, a: E.aperte, b: E.barriere });
}
function ripristina(js) {
  const o = JSON.parse(js);
  E.correzioni = o.c; E.ponti = o.p; E.senza = o.s; E.aperte = o.a; E.barriere = o.b;
  E.bsel = null; E.nuova = null; E.modo = "scegli";
  disegnaPali(); disegnaBarriere(); aggiornaListe(); disegnaProfilo();
}
function prima() { E.storia.push(istantanea()); E.futuro = []; if (E.storia.length > 200) E.storia.shift(); statoModifiche(); }
function annulla() { if (!E.storia.length) return; E.futuro.push(istantanea()); ripristina(E.storia.pop()); statoModifiche(); }
function ripeti() { if (!E.futuro.length) return; E.storia.push(istantanea()); ripristina(E.futuro.pop()); statoModifiche(); }
function sporco() { return !!E.meta && E.base !== istantanea(); }
function statoModifiche() {
  const m = $("modifiche"), d = sporco();
  m.textContent = !E.meta ? "" : d ? t("ed.modifiche", Math.max(1, E.storia.length)) : t("ed.salvate");
  m.classList.toggle("sporco", d);
  $("b-annulla").disabled = !E.storia.length;
  $("b-ripeti").disabled = !E.futuro.length;
}
window.addEventListener("beforeunload", e => { if (sporco()) { e.preventDefault(); e.returnValue = t("ed.lascia"); } });

async function api(url, body) {
  const r = await fetch(url, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const d = await r.json().catch(() => null);
  if (!r.ok) throw new Error((d && d.detail) || `Errore ${r.status}`);
  return d;
}

// ------------------------------------------------------------------------------------------- 3D
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(window.devicePixelRatio);
$("vista3d").appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x9ec3e6);
scene.fog = new THREE.Fog(0x9ec3e6, 1500, 6000);
const camera = new THREE.PerspectiveCamera(55, 1, 0.5, 20000);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
scene.add(new THREE.HemisphereLight(0xdfe9f5, 0x6b5a3c, 0.9));
const sun = new THREE.DirectionalLight(0xffffff, 1.6);
sun.position.set(600, 900, 300);
scene.add(sun);
const gruppo = new THREE.Group();
scene.add(gruppo);
const marker = new THREE.Mesh(new THREE.SphereGeometry(2.2, 16, 12), new THREE.MeshBasicMaterial({ color: 0xffd400 }));
marker.visible = false;
scene.add(marker);
const pali = new THREE.Group();
scene.add(pali);
const segni = new THREE.Group();
scene.add(segni);

function resize() {
  const el = $("vista3d");
  renderer.setSize(el.clientWidth, el.clientHeight);
  camera.aspect = el.clientWidth / Math.max(el.clientHeight, 1);
  camera.updateProjectionMatrix();
  disegnaProfilo();
}
window.addEventListener("resize", resize);
(function loop() { requestAnimationFrame(loop); controls.update(); renderer.render(scene, camera); })();

function mesh(buf, layer, opts = {}) {
  if (!layer.vertici) return null;
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(buf, layer.pos, layer.vertici * 3), 3));
  // i colori arrivano in sRGB (come si vedono): three.js li vuole lineari, altrimenti tutto sembra sbiadito
  const col = new Float32Array(buf, layer.col, layer.vertici * 3).map(c => Math.pow(c, 2.2));
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  g.setIndex(new THREE.BufferAttribute(new Uint32Array(buf, layer.idx, layer.triangoli * 3), 1));
  g.computeVertexNormals();
  const m = new THREE.MeshLambertMaterial({ vertexColors: true, side: opts.double ? THREE.DoubleSide : THREE.FrontSide,
    polygonOffset: !!opts.offset, polygonOffsetFactor: -1, polygonOffsetUnits: -1 });
  return new THREE.Mesh(g, m);
}

async function carica(slug) {
  $("info").textContent = t("ed.carico");
  const r = await fetch(`/api/editor/${encodeURIComponent(slug)}`);
  if (!r.ok) { $("info").textContent = (await r.json().catch(() => ({}))).detail || t("errore", r.status); return; }
  const buf = await r.arrayBuffer();
  const n = new DataView(buf).getUint32(0, true);
  const meta = JSON.parse(new TextDecoder().decode(new Uint8Array(buf, 4, n)));
  const bin = buf.slice(4 + n);
  E.meta = meta;
  const req = meta.richiesta || {};
  E.correzioni = (req.correzioni || []).map(c => ({ s: c.s, dz: c.dz }));
  E.ponti = (req.ponti_manuali || []).map(c => ({ da: c.da, a: c.a }));
  E.senza = (req.senza_ponte || []).map(c => ({ da: c.da, a: c.a }));
  E.aperte = (req.laterali_aperte || []).map(q => [q[0], q[1]]);
  gruppo.clear();
  E.suolo = [];
  for (const l of meta.strati) {
    const m = mesh(bin, l, { double: l.nome !== "terreno", offset: l.nome === "strada" });
    if (!m) continue;
    gruppo.add(m);
    if (l.nome === "terreno" || l.nome === "strada") E.suolo.push(m);
  }
  E.barriere = (meta.barriere || []).map(r => ({ ...r, a: r.a.slice(), b: r.b.slice() }));
  E.bsel = null; E.nuova = null; E.modo = "scegli";
  const s = meta.profilo.s;
  E.view = { s0: 0, s1: s[s.length - 1] || 1 };
  vistaPartenza();
  // percorso (linea gialla)
  const lg = new THREE.BufferGeometry().setFromPoints(meta.percorso.map(p => new THREE.Vector3(p[0], p[1] + 0.6, p[2])));
  E.linea = new THREE.Line(lg, new THREE.LineBasicMaterial({ color: 0xffd400 }));
  gruppo.add(E.linea);
  applicaStrati();
  disegnaPali();
  disegnaBarriere();
  aggiornaListe();
  $("info").textContent = t("ed.info", meta.nome, numero(s[s.length - 1] / 1000, 2), meta.laterali.length, meta.profilo.ponti.length);
  E.storia = []; E.futuro = []; E.base = istantanea();
  statoModifiche();
  $("dopo").hidden = true;
  resize();
}

// ------------------------------------------------------------------------------------------- viste e strati
function vistaPartenza() {          // camera alle spalle della partenza
  const P = E.meta.percorso, p0 = P[0], p1 = P[Math.min(40, P.length - 1)];
  controls.target.set(p1[0], p1[1], p1[2]);
  camera.position.set(p0[0] - (p1[0] - p0[0]) * 1.5, p0[1] + 120, p0[2] - (p1[2] - p0[2]) * 1.5 + 60);
}
function riquadro() {
  const b = new THREE.Box3();
  E.meta.percorso.forEach(p => b.expandByPoint(new THREE.Vector3(p[0], p[1], p[2])));
  return b;
}
function vistaTutto(dallAlto) {
  const b = riquadro(), c = b.getCenter(new THREE.Vector3()), sz = b.getSize(new THREE.Vector3());
  const d = Math.max(sz.x, sz.z, 200) / (2 * Math.tan(camera.fov * Math.PI / 360)) * 1.15;
  controls.target.copy(c);
  if (dallAlto) camera.position.set(c.x, c.y + d, c.z + 0.01);
  else camera.position.set(c.x + d * 0.35, c.y + d * 0.7, c.z + d * 0.6);
}
function applicaStrati() {
  const on = k => document.querySelector(`[data-strato="${k}"]`).checked;
  barrGroup.visible = maniglie.visible = on("barriere");
  pali.visible = on("imbocchi");
  if (E.linea) E.linea.visible = on("percorso");
}
document.querySelectorAll("[data-strato]").forEach(c => c.onchange = applicaStrati);
$("v-partenza").onclick = () => E.meta && vistaPartenza();
$("v-alto").onclick = () => E.meta && vistaTutto(true);
$("v-tutto").onclick = () => E.meta && vistaTutto(false);
$("b-annulla").onclick = annulla;
$("b-ripeti").onclick = ripeti;

function aperta(l) { return E.aperte.some(q => Math.abs(q[0] - l.lat) < 7e-5 && Math.abs(q[1] - l.lon) < 9e-5); }

function disegnaPali() {
  pali.clear();
  E.meta.laterali.forEach((l, i) => {
    // paletto sottile e alto, con la testa grossa: si vede da lontano ma non copre le barriere
    const m = new THREE.Group();
    const mat = new THREE.MeshLambertMaterial({ color: aperta(l) ? 0x2e9d3a : 0xc62828 });
    const asta = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.12, 6, 8), mat);
    asta.position.y = 3;
    const testa = new THREE.Mesh(new THREE.SphereGeometry(0.9, 14, 10), mat);
    testa.position.y = 6.6;
    asta.userData.i = testa.userData.i = i;
    m.add(asta, testa);
    m.position.set(l.x, l.y, l.z);
    m.userData.i = i;
    pali.add(m);
  });
  const ap = E.meta.laterali.filter(aperta).length;
  $("info-laterali").textContent = t("ed.laterali.info", E.meta.laterali.length, E.meta.laterali.length - ap, ap);
  $("n-laterali").textContent = ap ? String(ap) : "";
}

// ------------------------------------------------------------------------------------------- barriere
// Ogni fila di barriere è un oggetto: {a: [x, y], b: [x, y], za, zb, auto, tolta} in coordinate locali della
// pista (x = est, y = nord). Le file automatiche (agli imbocchi) si possono togliere o spostare (spostarle =
// togliere quella automatica e aggiungerne una uguale dove la metti); le file aggiunte si spostano e si tolgono.
const barrGroup = new THREE.Group();
scene.add(barrGroup);
const maniglie = new THREE.Group();
scene.add(maniglie);
const BOX = new THREE.BoxGeometry(1, 1, 1);
const MB = {
  rossa: new THREE.MeshLambertMaterial({ color: 0xc62828 }),
  bianca: new THREE.MeshLambertMaterial({ color: 0xf2f2f2 }),
  rossaSel: new THREE.MeshLambertMaterial({ color: 0xff5a3c, emissive: 0x664400 }),
  biancaSel: new THREE.MeshLambertMaterial({ color: 0xffffff, emissive: 0x665500 }),
  tolta: new THREE.MeshBasicMaterial({ color: 0x2f7fe0, transparent: true, opacity: 0.4, depthWrite: false }),
  nuova: new THREE.MeshBasicMaterial({ color: 0xffd400, transparent: true, opacity: 0.6 }),
};
const MANIGLIA = new THREE.MeshBasicMaterial({ color: 0xffd400, depthTest: false });
E.barriere = []; E.bsel = null; E.modo = "scegli"; E.nuova = null; E.bdrag = null; E.suolo = [];

function rigaMesh(r, i, mat) {
  const g = new THREE.Group();
  g.userData.i = i;
  const dx = r.b[0] - r.a[0], dy = r.b[1] - r.a[1], L = Math.hypot(dx, dy);
  if (L < 0.2) return g;
  const nb = Math.max(2, Math.ceil(L / 1.2)), rot = Math.atan2(dy, dx);
  for (let j = 0; j < nb; j++) {
    const t = (j + 0.5) / nb, h = r.za + (r.zb - r.za) * t;
    const m = new THREE.Mesh(BOX, mat || (r.tolta ? MB.tolta : i === E.bsel ? (j % 2 ? MB.biancaSel : MB.rossaSel)
      : (j % 2 ? MB.bianca : MB.rossa)));
    m.scale.set(L / nb * 0.96, 0.85, 0.5);
    m.position.set(r.a[0] + dx * t, h + 0.375, -(r.a[1] + dy * t));
    m.rotation.y = rot;
    m.userData.i = i;
    g.add(m);
  }
  return g;
}
function disegnaBarriere() {
  barrGroup.clear();
  maniglie.clear();
  E.barriere.forEach((r, i) => barrGroup.add(rigaMesh(r, i)));
  const r = E.barriere[E.bsel];
  if (r && !r.tolta) for (const end of ["a", "b"]) {
    const m = new THREE.Mesh(new THREE.SphereGeometry(0.6, 14, 10), MANIGLIA);
    m.renderOrder = 10;
    m.position.set(r[end][0], (end === "a" ? r.za : r.zb) + 1.2, -r[end][1]);
    m.userData.end = end;
    maniglie.add(m);
  }
  if (E.nuova && E.nuova.b) barrGroup.add(rigaMesh(E.nuova, -1, MB.nuova));
  infoBarriere();
}
function infoBarriere() {
  if (!E.meta) return;
  const box = $("info-barriere"), sel = E.barriere[E.bsel];
  if (!E.meta.barriere_modificabili) { box.textContent = t("ed.barr.vecchia"); return; }
  const auto = E.barriere.filter(r => r.auto), tolte = auto.filter(r => r.tolta).length;
  const agg = E.barriere.length - auto.length;
  $("n-barriere").textContent = tolte + agg ? String(tolte + agg) : "";
  let msg = t("ed.barr.info", auto.length, tolte, agg);
  if (E.modo === "aggiungi") msg = E.nuova ? t("ed.barr.fine") : t("ed.barr.inizio");
  else if (sel) msg = t("ed.barr.sel", numero(Math.hypot(sel.b[0] - sel.a[0], sel.b[1] - sel.a[1]), 1),
    (sel.auto ? t("ed.barr.auto") : t("ed.barr.tua")) + (sel.tolta ? ", " + t("ed.barr.tolta") : ""));
  box.textContent = msg;
  $("b-aggiungi").classList.toggle("attivo", E.modo === "aggiungi");
  $("b-togli").disabled = !sel || sel.tolta;
  $("b-rimetti").disabled = !sel || !sel.tolta;
}
function seleziona(i) { E.bsel = i; disegnaBarriere(); }
function togliSelezionata() {
  const r = E.barriere[E.bsel];
  if (!r || r.tolta) return;
  prima();
  if (r.auto) r.tolta = true;
  else { E.barriere.splice(E.bsel, 1); E.bsel = null; }
  disegnaBarriere();
}
function modoAggiungi(on) {
  E.modo = on ? "aggiungi" : "scegli";
  E.nuova = null;
  if (on) E.bsel = null;
  renderer.domElement.style.cursor = on ? "crosshair" : "";
  disegnaBarriere();
}
$("b-aggiungi").onclick = () => { if (E.meta && E.meta.barriere_modificabili) modoAggiungi(E.modo !== "aggiungi"); };
$("b-togli").onclick = togliSelezionata;
$("b-rimetti").onclick = () => { const r = E.barriere[E.bsel]; if (r && r.tolta) { prima(); r.tolta = false; disegnaBarriere(); } };
window.addEventListener("keydown", e => {
  if (e.target.closest && e.target.closest("input, select, textarea")) return;
  const k = e.key.toLowerCase();
  if ((e.ctrlKey || e.metaKey) && k === "z" && !e.shiftKey) { e.preventDefault(); annulla(); return; }
  if ((e.ctrlKey || e.metaKey) && (k === "y" || (k === "z" && e.shiftKey))) { e.preventDefault(); ripeti(); return; }
  if (e.key === "?") { $("comandi").hidden = !$("comandi").hidden; return; }
  if (e.key === "Escape" && !$("comandi").hidden) { $("comandi").hidden = true; return; }
  if (e.key === "Escape") { if (E.modo === "aggiungi") modoAggiungi(false); else seleziona(null); }
  if ((e.key === "Delete" || e.key === "Backspace") && E.bsel != null) { e.preventDefault(); togliSelezionata(); }
});

const ray = new THREE.Raycaster();
function raggio(e) {
  const r = renderer.domElement.getBoundingClientRect();
  ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
  return ray;
}
function suPiano(e, h) {          // punto (x, y locali) dove il puntatore incontra il piano orizzontale a quota h
  const p = new THREE.Vector3();
  if (!raggio(e).ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), -h), p)) return null;
  return [p.x, -p.z];
}
function sulSuolo(e) {            // punto del terreno/strada sotto il puntatore: [x, y, quota]
  const h = raggio(e).intersectObjects(E.suolo, false)[0];
  return h ? [h.point.x, -h.point.z, h.point.y] : null;
}
const giu = new THREE.Raycaster();
function quota(x, y, fallback) {  // quota del terreno/strada in un punto
  giu.set(new THREE.Vector3(x, 1e4, -y), new THREE.Vector3(0, -1, 0));
  const h = giu.intersectObjects(E.suolo, false)[0];
  return h ? h.point.y : fallback;
}

let downAt = null;
renderer.domElement.addEventListener("pointerdown", e => {
  downAt = [e.clientX, e.clientY];
  if (!E.meta || e.button !== 0 || E.modo !== "scegli" || E.bsel == null) return;
  const r = E.barriere[E.bsel];
  if (!r || r.tolta) return;
  raggio(e);
  const hm = ray.intersectObjects(maniglie.children)[0];
  const hb = hm ? null : ray.intersectObjects(barrGroup.children, true).find(h => h.object.userData.i === E.bsel);
  if (!hm && !hb) return;
  const h = (r.za + r.zb) / 2, p = suPiano(e, h);
  if (!p) return;
  E.bdrag = { end: hm ? hm.object.userData.end : null, h, da: p, a: r.a.slice(), b: r.b.slice(), mossa: false };
  controls.enabled = false;
});
renderer.domElement.addEventListener("pointermove", e => {
  if (E.bdrag) {
    const p = suPiano(e, E.bdrag.h);
    if (!p) return;
    let r = E.barriere[E.bsel];
    if (!E.bdrag.mossa) prima();
    if (!E.bdrag.mossa && r.auto) {          // la fila automatica resta come "tolta"; si sposta una copia
      r.tolta = true;
      r = { a: r.a.slice(), b: r.b.slice(), za: r.za, zb: r.zb, auto: false, tolta: false };
      E.barriere.push(r);
      E.bsel = E.barriere.length - 1;
    }
    E.bdrag.mossa = true;
    const dx = p[0] - E.bdrag.da[0], dy = p[1] - E.bdrag.da[1];
    if (E.bdrag.end !== "b") r.a = [E.bdrag.a[0] + dx, E.bdrag.a[1] + dy];
    if (E.bdrag.end !== "a") r.b = [E.bdrag.b[0] + dx, E.bdrag.b[1] + dy];
    disegnaBarriere();
    return;
  }
  if (E.modo === "aggiungi" && E.nuova) {
    const p = suPiano(e, E.nuova.za);
    if (p) { E.nuova.b = p; E.nuova.zb = E.nuova.za; disegnaBarriere(); }
  }
});
renderer.domElement.addEventListener("pointerup", e => {
  if (E.bdrag) {
    const r = E.barriere[E.bsel];
    if (E.bdrag.mossa) { r.za = quota(r.a[0], r.a[1], r.za); r.zb = quota(r.b[0], r.b[1], r.zb); }
    E.bdrag = null;
    controls.enabled = true;
    disegnaBarriere();
    downAt = null;
    return;
  }
  if (!downAt || Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 4 || !E.meta || e.button !== 0) return;
  downAt = null;
  if (E.modo === "aggiungi") {
    const p = sulSuolo(e);
    if (!p) return;
    if (!E.nuova) { E.nuova = { a: [p[0], p[1]], za: p[2], auto: false, tolta: false }; disegnaBarriere(); return; }
    const r = { a: E.nuova.a, b: [p[0], p[1]], za: E.nuova.za, zb: p[2], auto: false, tolta: false };
    if (Math.hypot(r.b[0] - r.a[0], r.b[1] - r.a[1]) >= 0.5) { prima(); E.barriere.push(r); E.bsel = E.barriere.length - 1; }
    modoAggiungi(false);
    if (E.barriere[E.bsel] === r) seleziona(E.bsel);
    return;
  }
  raggio(e);
  const hb = ray.intersectObjects(barrGroup.children, true)[0];
  const hp = ray.intersectObjects(pali.children, true)[0];
  if (hb && (!hp || hb.distance <= hp.distance)) { seleziona(hb.object.userData.i); return; }
  if (hp) {
    const l = E.meta.laterali[hp.object.userData.i];
    prima();
    if (aperta(l)) E.aperte = E.aperte.filter(q => !(Math.abs(q[0] - l.lat) < 7e-5 && Math.abs(q[1] - l.lon) < 9e-5));
    else E.aperte.push([l.lat, l.lon]);
    disegnaPali();
    return;
  }
  if (E.bsel != null) seleziona(null);
});

// ------------------------------------------------------------------------------------------- profilo
const cv = $("profilo");
const ctx = cv.getContext("2d");
const PAD = { l: 52, r: 14, t: 14, b: 24 };

function zAt(s) {
  const P = E.meta.profilo, S = P.s;
  let i = Math.max(0, Math.min(S.length - 2, Math.floor(s / (S[1] - S[0] || 4))));
  const t = (s - S[i]) / ((S[i + 1] - S[i]) || 1);
  return P.strada[i] * (1 - t) + P.strada[i + 1] * t;
}
function corretto(s) {
  let z = zAt(s);
  for (const c of E.correzioni) {
    const d = Math.abs(s - c.s);
    if (d < 30) z += c.dz * (0.5 + 0.5 * Math.cos(Math.PI * d / 30));
  }
  return z;
}
function scala() {
  const W = cv.width, H = cv.height, P = E.meta.profilo;
  const i0 = P.s.findIndex(v => v >= E.view.s0), i1 = Math.max(i0 + 1, P.s.findIndex(v => v >= E.view.s1));
  const zz = P.strada.slice(Math.max(0, i0), i1 > 0 ? i1 : undefined).concat((P.terreno || []).slice(Math.max(0, i0), i1 > 0 ? i1 : undefined));
  let zmin = Math.min(...zz), zmax = Math.max(...zz);
  if (zmax - zmin < 10) { const m = (zmax + zmin) / 2; zmin = m - 5; zmax = m + 5; }
  const pad = (zmax - zmin) * 0.1;
  zmin -= pad; zmax += pad;
  return {
    x: s => PAD.l + (s - E.view.s0) / (E.view.s1 - E.view.s0) * (W - PAD.l - PAD.r),
    s: x => E.view.s0 + (x - PAD.l) / (W - PAD.l - PAD.r) * (E.view.s1 - E.view.s0),
    y: z => PAD.t + (zmax - z) / (zmax - zmin) * (H - PAD.t - PAD.b),
    z: y => zmax - (y - PAD.t) / (H - PAD.t - PAD.b) * (zmax - zmin),
    zmin, zmax,
  };
}

function disegnaProfilo() {
  const r = cv.getBoundingClientRect();
  const W1 = Math.max(200, Math.round(r.width * devicePixelRatio)), H1 = Math.max(100, Math.round(r.height * devicePixelRatio));
  if (cv.width !== W1 || cv.height !== H1) { cv.width = W1; cv.height = H1; }
  ctx.clearRect(0, 0, cv.width, cv.height);
  if (!E.meta) return;
  const k = scala(), P = E.meta.profilo, W = cv.width, H = cv.height;
  ctx.font = `${12 * devicePixelRatio}px system-ui, sans-serif`;
  // ponti
  const band = (a, b, col) => { ctx.fillStyle = col; ctx.fillRect(k.x(a), PAD.t, k.x(b) - k.x(a), H - PAD.t - PAD.b); };
  for (const [a, b] of P.ponti) if (!E.senza.some(q => q.da <= a + 1 && q.a >= b - 1)) band(a, b, "rgba(66,133,244,.18)");
  for (const q of E.ponti) band(q.da, q.a, "rgba(66,133,244,.35)");
  if (E.sel) band(Math.min(E.sel.a, E.sel.b), Math.max(E.sel.a, E.sel.b), "rgba(66,133,244,.25)");
  // griglia quote
  ctx.strokeStyle = "#252a33"; ctx.fillStyle = "#9aa3b2"; ctx.lineWidth = 1;
  const raw = (k.zmax - k.zmin) / 6, mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const stepZ = [1, 2, 5, 10].map(v => v * mag).find(v => v >= raw);
  for (let z = Math.ceil(k.zmin / stepZ) * stepZ; z < k.zmax; z += stepZ) {
    ctx.beginPath(); ctx.moveTo(PAD.l, k.y(z)); ctx.lineTo(W - PAD.r, k.y(z)); ctx.stroke();
    ctx.fillText(`${z.toFixed(0)} m`, 4, k.y(z) + 4);
  }
  const line = (arr, col, w) => {
    ctx.strokeStyle = col; ctx.lineWidth = w; ctx.beginPath();
    P.s.forEach((s, i) => { if (s < E.view.s0 - 50 || s > E.view.s1 + 50) return; const x = k.x(s), y = k.y(arr[i]);
      i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
    ctx.stroke();
  };
  if (P.terreno) line(P.terreno, "#a5895f", 1.5 * devicePixelRatio);
  line(P.strada, "#e9ebef", 2 * devicePixelRatio);
  if (E.correzioni.length) {
    ctx.strokeStyle = "#e8710a"; ctx.lineWidth = 2.5 * devicePixelRatio;
    for (const c of E.correzioni) {               // tratto modificato (30 m per lato)
      ctx.beginPath();
      for (let s = c.s - 32; s <= c.s + 32; s += 2) { const x = k.x(s), y = k.y(corretto(s)); s === c.s - 32 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); }
      ctx.stroke();
    }
    for (const c of E.correzioni) {
      ctx.fillStyle = "#e8710a"; ctx.beginPath(); ctx.arc(k.x(c.s), k.y(corretto(c.s)), 5 * devicePixelRatio, 0, 7); ctx.fill();
    }
  }
  if (E.hoverS != null) {
    ctx.strokeStyle = "#f2b600"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(k.x(E.hoverS), PAD.t); ctx.lineTo(k.x(E.hoverS), H - PAD.b); ctx.stroke();
    ctx.fillStyle = "#fff";
    const ds = 10, pend = (corretto(Math.min(E.hoverS + ds, E.meta.profilo.s.at(-1))) - corretto(Math.max(E.hoverS - ds, 0))) / (2 * ds) * 100;
    ctx.fillText(`${numero(E.hoverS / 1000, 3)} km · ${numero(corretto(E.hoverS), 1)} m · ${t("ed.pendenza", numero(pend, 1))}`,
      k.x(E.hoverS) + 6, PAD.t + 12 * devicePixelRatio);
  }
  ctx.fillStyle = "#9aa3b2";
  ctx.fillText(`${(E.view.s0 / 1000).toFixed(2)} km`, PAD.l, H - 6);
  ctx.fillText(`${(E.view.s1 / 1000).toFixed(2)} km`, W - PAD.r - 60 * devicePixelRatio, H - 6);
}

function posProfilo(e) {
  const r = cv.getBoundingClientRect();
  return [(e.clientX - r.left) * devicePixelRatio, (e.clientY - r.top) * devicePixelRatio];
}
function mostraInMappa(s) {
  if (!E.meta) return;
  const i = Math.max(0, Math.min(E.meta.percorso.length - 1, Math.round(s / (E.meta.profilo.s[1] || 4))));
  const p = E.meta.percorso[i];
  marker.position.set(p[0], p[1] + 2, p[2]);
  marker.visible = true;
  return p;
}
function inquadra(s) {
  const p = mostraInMappa(s);
  if (!p) return;
  const off = camera.position.clone().sub(controls.target);
  const d = Math.min(Math.max(off.length(), 60), 220);
  off.setLength(d);
  if (off.y < d * 0.35) off.y = d * 0.5;
  controls.target.set(p[0], p[1], p[2]);
  camera.position.set(p[0] + off.x, p[1] + off.y, p[2] + off.z);
}
cv.addEventListener("pointermove", e => {
  if (!E.meta) return;
  const [x, y] = posProfilo(e), k = scala();
  E.hoverS = Math.max(0, Math.min(k.s(x), E.meta.profilo.s.at(-1)));
  mostraInMappa(E.hoverS);
  // una correzione nasce solo trascinando in verticale di almeno 8 pixel (un clic serve solo a guardare lì)
  if (E.premuto && !E.drag && Math.abs(y - E.premuto.y0) >= 8 * devicePixelRatio) {
    prima();
    E.drag = E.premuto.c || { s: Math.round(E.premuto.s), dz: 0 };
    if (!E.premuto.c) E.correzioni.push(E.drag);
    E.premuto.dz0 = E.drag.dz;
  }
  if (E.drag) {
    // sensibilità fine: al massimo 5 cm per pixel, qualunque sia lo zoom del profilo
    const mpp = Math.min((k.zmax - k.zmin) / (cv.height - PAD.t - PAD.b), 0.05);
    const dz = E.premuto.dz0 + (E.premuto.y0 - y) * mpp;
    E.drag.dz = Math.max(-15, Math.min(15, Math.round(dz * 10) / 10));
    aggiornaListe();
  }
  if (E.sel) E.sel.b = E.hoverS;
  disegnaProfilo();
});
cv.addEventListener("pointerdown", e => {
  if (!E.meta || e.button !== 0) return;
  const [x] = posProfilo(e), k = scala();
  const s = k.s(x);
  if (e.shiftKey) { E.sel = { a: s, b: s }; return; }
  const near = E.correzioni.find(c => Math.abs(k.x(c.s) - x) < 8 * devicePixelRatio);
  const [, y0] = posProfilo(e);
  E.premuto = { s, y0, c: near || null };
  if (!near) inquadra(s);
});
window.addEventListener("pointerup", () => {
  if (E.drag && Math.abs(E.drag.dz) < 0.05) E.correzioni = E.correzioni.filter(c => c !== E.drag);
  if (E.drag) statoModifiche();
  E.drag = null;
  E.premuto = null;
  if (E.sel) {
    const a = Math.min(E.sel.a, E.sel.b), b = Math.max(E.sel.a, E.sel.b);
    if (b - a >= 6) { prima(); E.ponti.push({ da: Math.round(a), a: Math.round(b) }); }
    E.sel = null;
  }
  aggiornaListe();
  disegnaProfilo();
});
cv.addEventListener("contextmenu", e => {
  e.preventDefault();
  const [x] = posProfilo(e), k = scala();
  const resta = E.correzioni.filter(c => Math.abs(k.x(c.s) - x) >= 8 * devicePixelRatio);
  if (resta.length !== E.correzioni.length) { prima(); E.correzioni = resta; }
  aggiornaListe(); disegnaProfilo();
});
cv.addEventListener("wheel", e => {
  if (!E.meta) return;
  e.preventDefault();
  const [x] = posProfilo(e), k = scala(), s = k.s(x), f = e.deltaY > 0 ? 1.25 : 0.8;
  const L = E.meta.profilo.s.at(-1);
  let s0 = s - (s - E.view.s0) * f, s1 = s + (E.view.s1 - s) * f;
  if (s1 - s0 < 40) return;
  E.view = { s0: Math.max(0, s0), s1: Math.min(L, s1) };
  disegnaProfilo();
}, { passive: false });
cv.addEventListener("dblclick", () => { if (E.meta) { E.view = { s0: 0, s1: E.meta.profilo.s.at(-1) }; disegnaProfilo(); } });

// ------------------------------------------------------------------------------------------- liste
function km(s) { return `${numero(s / 1000, 3)} km`; }
function voce(testo, etichetta, fn, cls) {
  const li = el("li", cls, testo);
  if (fn) { const b = el("button", null, etichetta); b.type = "button"; b.onclick = fn; li.append(b); }
  return li;
}
function aggiornaListe() {
  const ul = $("lista-correzioni");
  ul.innerHTML = "";
  E.correzioni.slice().sort((a, b) => a.s - b.s).forEach(c => ul.append(voce(
    `${km(c.s)}: ${c.dz > 0 ? "+" : ""}${numero(c.dz, 1)} m`, t("ed.togli_min"),
    () => { prima(); E.correzioni = E.correzioni.filter(x => x !== c); aggiornaListe(); disegnaProfilo(); })));
  if (!E.correzioni.length) ul.append(voce(t("ed.nessuna_corr"), null, null, "vuoto"));
  $("n-correzioni").textContent = E.correzioni.length ? String(E.correzioni.length) : "";
  const up = $("lista-ponti");
  up.innerHTML = "";
  let cambi = 0;
  if (E.meta) for (const [a, b] of E.meta.profilo.ponti) {
    const tolto = E.senza.some(q => q.da <= a + 1 && q.a >= b - 1);
    cambi += tolto ? 1 : 0;
    up.append(voce(`${km(a)}–${km(b)} (${t("ed.osm")})`, tolto ? t("ed.rimetti_min") : t("ed.togli_min"), () => {
      prima();
      if (tolto) E.senza = E.senza.filter(q => !(q.da <= a + 1 && q.a >= b - 1));
      else E.senza.push({ da: a - 2, a: b + 2 });
      aggiornaListe(); disegnaProfilo();
    }, tolto ? "tolto" : null));
  }
  for (const q of E.ponti) {
    cambi++;
    up.append(voce(`${km(q.da)}–${km(q.a)} (${t("ed.tuo")})`, t("ed.togli_min"),
      () => { prima(); E.ponti = E.ponti.filter(x => x !== q); aggiornaListe(); disegnaProfilo(); }));
  }
  if (!up.children.length) up.append(voce(t("ed.nessun_ponte"), null, null, "vuoto"));
  $("n-ponti").textContent = cambi ? String(cambi) : "";
  statoModifiche();
}

// ------------------------------------------------------------------------------------------- rigenera
$("rigenera").onclick = async () => {
  if (!E.meta) return;
  const st = $("stato");
  $("lavoro").hidden = false;
  $("dopo").hidden = true;
  $("cm-msg").textContent = "";
  try {
    const r = await api(`/api/editor/${encodeURIComponent(E.meta.slug)}/rigenera`, {
      correzioni: E.correzioni, ponti_manuali: E.ponti, senza_ponte: E.senza, laterali_aperte: E.aperte,
      ...(E.meta.barriere_modificabili ? {
        barriere_tolte_xy: E.barriere.filter(r => r.auto && r.tolta).map(r => [(r.a[0] + r.b[0]) / 2, (r.a[1] + r.b[1]) / 2]),
        barriere_aggiunte_xy: E.barriere.filter(r => !r.auto).map(r => [r.a[0], r.a[1], r.b[0], r.b[1]]),
      } : {}),
      installa: $("installa").checked, sovrascrivi: $("sostituisci").checked });
    E.jobId = r.job_id;
    $("rigenera").disabled = true;
    segui();
  } catch (e) { st.textContent = e.message; }
};
async function segui() {
  let j;
  try { j = await api(`/api/job/${E.jobId}`); } catch (_) { setTimeout(segui, 2000); return; }
  $("barra-piena").style.width = Math.round(j.progresso * 100) + "%";
  $("stato").textContent = `${Math.round(j.progresso * 100)}% · ${j.messaggio}`;
  if (j.stato === "in_corso" || j.stato === "in_attesa") { setTimeout(segui, 1500); return; }
  $("rigenera").disabled = false;
  if (j.stato === "completato") {
    $("stato").textContent = t("ed.fatto");
    const inst = j.risultato && j.risultato.riepilogo && j.risultato.riepilogo.installata_in;
    $("dopo").hidden = !(inst && E.cfg.content_manager);
    const slug = E.meta.slug;
    await carica(slug);
    $("dopo").hidden = !(inst && E.cfg.content_manager);
  } else if (j.stato === "errore") $("stato").textContent = t("errore", j.errore);
}
$("b-cm").onclick = async () => {
  try {
    const r = await api("/api/cm/apri", { slug: E.meta.slug });
    $("cm-msg").textContent = r.aperto ? t("cm.aperto") : t("cm.manca");
  } catch (e) { $("cm-msg").textContent = e.message; }
};
$("b-comandi").onclick = () => { $("comandi").hidden = false; };
$("comandi-chiudi").onclick = () => { $("comandi").hidden = true; };

// ------------------------------------------------------------------------------------------- avvio
(async () => {
  const [lista, cfg] = await Promise.all([api("/api/piste"), api("/api/config")]);
  E.cfg = cfg;
  const sel = $("pista");
  sel.innerHTML = "";
  lista.forEach(p => { const o = el("option", null, p.nome); o.value = p.slug; sel.append(o); });
  if (!lista.length) $("info").textContent = t("ed.nessuna");
  const q = new URLSearchParams(location.search).get("pista");
  if (q && lista.some(p => p.slug === q)) sel.value = q;
  let attuale = sel.value;
  sel.onchange = () => {
    if (sporco() && !confirm(t("ed.lascia"))) { sel.value = attuale; return; }
    attuale = sel.value;
    history.replaceState(null, "", "/editor?pista=" + encodeURIComponent(attuale));
    carica(attuale);
  };
  resize();
  if (sel.value) carica(sel.value);
})();

window.editorDebug = { E, camera, controls, disegnaBarriere };   // per le verifiche dalla console
