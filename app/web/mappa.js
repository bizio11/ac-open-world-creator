// Due implementazioni della stessa mappa: Google (satellitare, con chiave) e Leaflet (OSM + foto aeree regionali
// con licenza aperta, le stesse che la pipeline usa per il terreno: elenco da /api/config).
// Dalla mappa passano alla pipeline solo le coordinate cliccate.
"use strict";

const COLORI = { percorso: "#e53935", contorno: "#ffffff", strade: "#ffca28", area: "#42a5f5", punto: "#c62828" };

class MappaLeaflet {
  constructor(el, centro, zoom, onClick, fonti) {
    this.tipo = "leaflet";
    this.map = L.map(el, { zoomControl: true, maxZoom: 20 }).setView(centro, zoom);
    const osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 20, maxNativeZoom: 19, attribution: "© OpenStreetMap contributors",
    });
    const orto = fotoAeree(fonti || []);
    this.osm = osm;
    this.orto = orto;
    orto.addTo(this.map);
    L.control.layers({ [t("mappa.foto")]: orto, [t("mappa.osm")]: osm }).addTo(this.map);
    this.map.on("click", e => onClick(e.latlng.lat, e.latlng.lng));
    this.rend = L.canvas({ tolerance: 7 });      // tratti cliccabili anche se il clic è un po' a lato
    this.gruppo = L.layerGroup().addTo(this.map);
    this.layers = {};
  }
  // tratti di strada fra due incroci: l'utente li clicca per comporre il percorso
  tratti(lista, onClick) {
    if (!lista || !lista.length) return this._set("tratti", null);
    const g = L.layerGroup();
    lista.forEach(t => {
      const sterrato = t.tipo === "track" || t.tipo === "service";
      const l = L.polyline(t.coordinate, { color: sterrato ? "#e0e0e0" : COLORI.strade, weight: onClick ? 4 : 2.5,
        opacity: onClick ? .9 : .75, dashArray: sterrato ? "5 5" : null, renderer: this.rend,
        interactive: !!onClick, bubblingMouseEvents: false });
      if (onClick) {
        l.on("click", () => onClick(t));
        l.on("mouseover", () => l.setStyle({ weight: 8 }));
        l.on("mouseout", () => l.setStyle({ weight: 4 }));
        l.bindTooltip(`${t.nome || t.tipo || "strada"} · ${Math.round(t.lunghezza_m)} m`, { sticky: true });
      }
      l.addTo(g);
    });
    this._set("tratti", g);
    // il percorso scelto resta sopra ai tratti
    if (this.layers.percorso) { this.gruppo.removeLayer(this.layers.percorso); this.layers.percorso.addTo(this.gruppo); }
    if (this.layers.punti) { this.gruppo.removeLayer(this.layers.punti); this.layers.punti.addTo(this.gruppo); }
  }
  vista() {
    const b = this.map.getBounds();
    return { sud: b.getSouth(), ovest: b.getWest(), nord: b.getNorth(), est: b.getEast(), zoom: this.map.getZoom() };
  }
  quandoSiMuove(fn) { this.map.on("moveend", fn); }
  _set(nome, layer) {
    if (this.layers[nome]) this.gruppo.removeLayer(this.layers[nome]);
    this.layers[nome] = layer;
    if (layer) layer.addTo(this.gruppo);
  }
  // punti numerati in ordine; con onDrag si possono trascinare per correggere il tracciato
  punti(lista, onDrag) {
    const g = L.layerGroup();
    lista.forEach((p, i) => {
      const icon = L.divIcon({ className: "punto-mappa", html: `<span>${i + 1}</span>`, iconSize: [24, 24], iconAnchor: [12, 12] });
      const m = L.marker(p, { icon, draggable: !!onDrag, autoPan: true, keyboard: false, zIndexOffset: 1000 });
      if (onDrag) m.on("dragend", e => { const ll = e.target.getLatLng(); onDrag(i, ll.lat, ll.lng); });
      m.addTo(g);
    });
    this._set("punti", lista.length ? g : null);
  }
  percorso(coords) {
    if (!coords || coords.length < 2) return this._set("percorso", null);
    const g = L.layerGroup([
      L.polyline(coords, { color: COLORI.contorno, weight: 8, opacity: .9, interactive: false }),
      L.polyline(coords, { color: COLORI.percorso, weight: 4.5, interactive: false }),
    ]);
    this._set("percorso", g);
  }
  strade(linee) {
    this._set("strade", linee && linee.length ? L.polyline(linee, { color: COLORI.strade, weight: 3 }) : null);
  }
  forma(vertici, chiusa) {
    if (!vertici || !vertici.length) return this._set("forma", null);
    const opt = { color: COLORI.area, weight: 2, dashArray: "6 4", fillOpacity: .08 };
    this._set("forma", chiusa ? L.polygon(vertici, opt) : L.polyline(vertici, opt));
  }
  vai(lat, lon, zoom) { this.map.setView([lat, lon], zoom || 15); }
  centro() { const c = this.map.getCenter(); return [c.lat, c.lng]; }
  adatta(bb) { this.map.fitBounds([[bb[1], bb[0]], [bb[3], bb[2]]]); }
  // base: foto aerea dove c'è, altrimenti la mappa OSM (la foto resta sotto per i confini fra regioni)
  base(foto) {
    if (foto) { this.map.removeLayer(this.osm); this.orto.addTo(this.map); }
    else { this.osm.addTo(this.map); this.osm.bringToFront(); }
  }
  contorno(geo) {
    this._set("contorno", geo ? L.geoJSON(geo, { interactive: false, style: { color: "#e5332a", weight: 2, opacity: .8,
      fill: false, dashArray: "8 6" } }) : null);
  }
  aggiorna() { this.map.invalidateSize(); }
}

// Foto aeree regionali come strati della mappa: ArcGIS ImageServer (Sicilia) o WMS (le altre). Ogni strato è
// limitato alla sua copertura; i voli più vecchi stanno sotto quelli nuovi.
function fotoAeree(fonti) {
  const g = L.layerGroup();
  const ArcGis = L.TileLayer.extend({
    getTileUrl(c) {
      const size = 40075016.68557849 / Math.pow(2, c.z), o = 20037508.342789244;
      const x0 = -o + c.x * size, y1 = o - c.y * size;
      const bbox = [x0, y1 - size, x0 + size, y1].map(v => v.toFixed(2)).join(",");
      return this._base + `?bbox=${bbox}&bboxSR=3857&imageSR=3857&size=256,256&format=jpg&f=image`;
    },
  });
  fonti.forEach(f => {
    const bounds = [[f.extent[1], f.extent[0]], [f.extent[3], f.extent[2]]];
    if (f.tipo === "arcgis") {
      // il servizio SITR oltre lo zoom 17 (~0,5 m per pixel) restituisce una scacchiera: da lì si ingrandisce
      const l = new ArcGis("", { maxZoom: 20, maxNativeZoom: 17, bounds, attribution: f.label });
      l._base = f.url;
      l.addTo(g);
    } else {
      f.strati.slice().reverse().forEach(([url, layer]) => L.tileLayer.wms(url, {
        layers: layer, format: "image/png", transparent: true, version: "1.3.0", maxZoom: 20, maxNativeZoom: 19,
        bounds, attribution: f.label }).addTo(g));
    }
  });
  return g;
}

class MappaGoogle {
  constructor(el, centro, zoom, onClick) {
    this.tipo = "google";
    this.map = new google.maps.Map(el, {
      center: { lat: centro[0], lng: centro[1] }, zoom, mapTypeId: "hybrid",
      streetViewControl: false, fullscreenControl: false, clickableIcons: false, tilt: 0,
    });
    this.map.addListener("click", e => onClick(e.latLng.lat(), e.latLng.lng()));
    this.ogg = {};
  }
  _clear(nome) { (this.ogg[nome] || []).forEach(o => o.setMap(null)); this.ogg[nome] = []; }
  tratti(lista, onClick) {
    this._clear("tratti");
    this.ogg.tratti = (lista || []).map(t => {
      const sterrato = t.tipo === "track" || t.tipo === "service";
      const l = new google.maps.Polyline({ path: this._ll(t.coordinate), map: this.map, clickable: !!onClick,
        strokeColor: sterrato ? "#e0e0e0" : COLORI.strade, strokeWeight: onClick ? 4 : 2.5, strokeOpacity: .8, zIndex: 1 });
      if (onClick) {
        l.addListener("click", () => onClick(t));
        l.addListener("mouseover", () => l.setOptions({ strokeWeight: 8 }));
        l.addListener("mouseout", () => l.setOptions({ strokeWeight: 4 }));
      }
      return l;
    });
  }
  vista() {
    const b = this.map.getBounds();
    if (!b) return null;
    const ne = b.getNorthEast(), sw = b.getSouthWest();
    return { sud: sw.lat(), ovest: sw.lng(), nord: ne.lat(), est: ne.lng(), zoom: this.map.getZoom() };
  }
  quandoSiMuove(fn) { this.map.addListener("idle", fn); }
  _ll(c) { return c.map(p => ({ lat: p[0], lng: p[1] })); }
  punti(lista, onDrag) {
    this._clear("punti");
    this.ogg.punti = lista.map((p, i) => {
      const m = new google.maps.Marker({
        position: { lat: p[0], lng: p[1] }, map: this.map, label: { text: String(i + 1), color: "#fff", fontSize: "11px", fontWeight: "700" },
        icon: { path: google.maps.SymbolPath.CIRCLE, scale: 10, fillColor: COLORI.punto, fillOpacity: 1, strokeColor: "#fff", strokeWeight: 2 },
        draggable: !!onDrag, clickable: !!onDrag, zIndex: 10,
      });
      if (onDrag) m.addListener("dragend", e => onDrag(i, e.latLng.lat(), e.latLng.lng()));
      return m;
    });
  }
  percorso(coords) {
    this._clear("percorso");
    if (!coords || coords.length < 2) return;
    const path = this._ll(coords);
    this.ogg.percorso = [
      new google.maps.Polyline({ path, map: this.map, strokeColor: COLORI.contorno, strokeWeight: 8, strokeOpacity: .9, clickable: false }),
      new google.maps.Polyline({ path, map: this.map, strokeColor: COLORI.percorso, strokeWeight: 4.5, clickable: false, zIndex: 5 }),
    ];
  }
  strade(linee) {
    this._clear("strade");
    this.ogg.strade = (linee || []).map(l => new google.maps.Polyline({
      path: this._ll(l), map: this.map, strokeColor: COLORI.strade, strokeWeight: 3, clickable: false }));
  }
  forma(vertici, chiusa) {
    this._clear("forma");
    if (!vertici || !vertici.length) return;
    const o = { map: this.map, strokeColor: COLORI.area, strokeWeight: 2, clickable: false };
    this.ogg.forma = [chiusa
      ? new google.maps.Polygon({ ...o, paths: this._ll(vertici), fillColor: COLORI.area, fillOpacity: .08 })
      : new google.maps.Polyline({ ...o, path: this._ll(vertici) })];
  }
  vai(lat, lon, zoom) { this.map.setCenter({ lat, lng: lon }); this.map.setZoom(zoom || 15); }
  centro() { const c = this.map.getCenter(); return [c.lat(), c.lng()]; }
  adatta(bb) { this.map.fitBounds({ west: bb[0], south: bb[1], east: bb[2], north: bb[3] }); }
  base() { /* Google usa sempre il satellite */ }
  contorno(geo) {
    this.map.data.forEach(f => this.map.data.remove(f));
    if (geo) {
      this.map.data.addGeoJson(geo);
      this.map.data.setStyle({ strokeColor: "#e5332a", strokeWeight: 2, fillOpacity: 0, clickable: false });
    }
  }
  aggiorna() { google.maps.event.trigger(this.map, "resize"); }
}

// Crea la mappa: prova Google se c'è la chiave, altrimenti (o se la chiave non funziona) Leaflet.
function creaMappa(el, cfg, onClick, onAvviso) {
  const leaflet = () => new MappaLeaflet(el, cfg.centro, cfg.zoom, onClick, cfg.fonti);
  if (!cfg.google_api_key) return Promise.resolve(leaflet());
  if (new URLSearchParams(location.search).get("mappa") === "osm") {
    onAvviso("La chiave Google Maps non è stata accettata (controlla config.ini): uso la mappa OpenStreetMap.");
    return Promise.resolve(leaflet());
  }
  return new Promise(resolve => {
    let fatto = false;
    const ripiego = (msg) => {
      if (fatto) return;
      fatto = true;
      el.innerHTML = "";
      onAvviso(msg);
      resolve(leaflet());
    };
    // Google segnala una chiave non valida anche dopo aver caricato la mappa: in quel caso si ricarica con OSM
    window.gm_authFailure = () => { location.search = "?mappa=osm"; };
    window.__initGoogle = () => {
      if (fatto) return;
      fatto = true;
      resolve(new MappaGoogle(el, cfg.centro, cfg.zoom, onClick));
    };
    const s = document.createElement("script");
    s.src = "https://maps.googleapis.com/maps/api/js?key=" + encodeURIComponent(cfg.google_api_key)
      + "&callback=__initGoogle&loading=async&v=weekly";
    s.async = true;
    s.onerror = () => ripiego("Google Maps non raggiungibile: uso la mappa OpenStreetMap.");
    document.head.appendChild(s);
    setTimeout(() => ripiego("Google Maps non ha risposto: uso la mappa OpenStreetMap."), 12000);
  });
}
