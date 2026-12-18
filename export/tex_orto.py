"""Ortofoto sul terreno: preparazione dell'immagine e texture di dettaglio.

Il terreno usa lo shader ksMultilayer di Assetto Corsa. Leggendo lo shader compilato del gioco
(system/shaders/win/ksMultilayer_ps.fxo, disassemblato con d3dcompiler) il colore è:

    colore = txDiffuse(uv) * (txDetailR * mask.r + txDetailG * mask.g + txDetailB * mask.b + txDetailA * mask.a)
             * magicMult

dove txDiffuse e txMask usano le coordinate UV della mesh, mentre i dettagli usano la posizione nel
mondo: (X, Z) * multR (multG, multB, multA.xy). Quindi:
- txDiffuse = ortofoto (colore vero dei campi, a ~0,5 m);
- dettagli = texture neutre (grigio medio 0,5) che aggiungono la grana fine da vicino;
- magicMult = 2 per riportare il grigio 0,5 a 1: il colore medio resta quello dell'ortofoto.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter, map_coordinates

from . import foto_tex
from .texture import _rgba, periodic_noise

MAGIC = 2.0
TARGET_LUM = 0.38          # luminosità media del terreno (0-1): l'ortofoto d'estate è molto chiara
LUM_W = np.array([0.2126, 0.7152, 0.0722])

# dettaglio per classe di copertura: canale della maschera e metri per ripetizione
DETAIL_CHANNEL = {"prato": 0, "campo": 0, "acqua": 0, "alberi": 1, "macchia": 1, "roccia": 2, "costruito": 3}
DETAIL_METERS = (4.0, 3.0, 5.0, 3.0)


def rasterize_holes(shape_hw, bounds, res, geoms) -> np.ndarray:
    """Maschera booleana dei pixel coperti dalle geometrie (strada, edifici)."""
    from rasterio import features
    from rasterio.transform import from_origin
    x0, y0, x1, y1 = bounds
    tr = from_origin(x0, y1, res, res)
    geoms = [g for g in geoms if g is not None and not g.is_empty]
    if not geoms:
        return np.zeros(shape_hw, bool)
    return features.rasterize([(g, 1) for g in geoms], out_shape=shape_hw, transform=tr, fill=0,
                              dtype="uint8", all_touched=True).astype(bool)


def _blur(a: np.ndarray, sigma: float) -> np.ndarray:
    """Sfocatura gaussiana; per sigma grandi si lavora su una copia rimpicciolita (molto più veloce:
    l'ortofoto ha ~10 milioni di pixel)."""
    if sigma <= 4:
        return gaussian_filter(a, sigma)
    from scipy.ndimage import zoom
    f = int(sigma // 2)
    H, W = a.shape
    h, w = -(-H // f), -(-W // f)
    small = np.pad(a, ((0, h * f - H), (0, w * f - W)), mode="edge").reshape(h, f, w, f).mean(axis=(1, 3))
    small = gaussian_filter(small, sigma / f)
    return zoom(small, f, order=1, grid_mode=True, mode="nearest")[:H, :W]


def inpaint(img: np.ndarray, holes: np.ndarray) -> np.ndarray:
    """Riempie i buchi con il colore dei dintorni (convoluzione normalizzata a scale crescenti)."""
    out = img.astype(np.float32).copy()
    todo = holes.copy()
    w = (~holes).astype(np.float32)
    src = out * w[..., None]
    for sigma in (1.5, 3, 6, 12, 24, 48, 96):
        if not todo.any():
            break
        den = _blur(w, sigma)
        ok = todo & (den > 0.02)
        if ok.any():
            num = np.stack([_blur(src[..., c], sigma) for c in range(3)], axis=2)
            out[ok] = num[ok] / den[ok, None]
            todo &= ~ok
    return out


def delight(lin: np.ndarray, strength: float = 0.65) -> np.ndarray:
    """Toglie in parte le ombre «stampate» nella foto aerea (alberi e case proiettano ombre nere e bluastre
    che in gioco non coincidono con quelle vere del sole di AC). Le ombre si riconoscono perché sono molto
    più scure dei dintorni e tendono al blu; le chiome degli alberi, scure ma verdi, restano come sono.
    Le zone in ombra vengono schiarite verso la luminosità dei dintorni e perdono la dominante blu."""
    lum = lin @ LUM_W
    local = _blur(lum, 10)                                       # luminosità dei dintorni (~5 m)
    dark = np.clip((local * 0.78 - lum) / np.maximum(local * 0.45, 1e-3), 0, 1)
    r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]
    blueish = np.clip(1 + (b - g) * 18, 0, 1)                   # 1 se blu >= verde, 0 se nettamente verde
    sh = (dark * blueish * strength)[..., None]
    target = (local * 0.80)[..., None]
    lift = np.where(lum[..., None] > 1e-3, target / np.maximum(lum[..., None], 1e-3), 1.0)
    lift = np.clip(lift, 1.0, 2.2)
    out = lin * (1 + (lift - 1) * sh)
    # via la dominante blu: il blu scende verso la media di rosso e verde
    warm = (out[..., 0] + out[..., 1]) / 2
    out[..., 2] = out[..., 2] - np.clip(out[..., 2] - warm, 0, None) * sh[..., 0] * 0.8
    return np.clip(out, 0, 1)


def grade(img: np.ndarray, valid: np.ndarray | None = None, target: float = TARGET_LUM,
          saturation: float = 0.82) -> tuple[np.ndarray, float]:
    """Scurisce l'ortofoto (d'estate i campi siciliani sono quasi bianchi e con il sole di AC abbagliano) e
    la rende meno «cartolina»: le foto aeree hanno colori spinti e chiazze uniformi, che in gioco sembrano
    disegnate. Quindi: colori un po' smorzati, verdi meno accesi e contrasto un po' più morbido. Restituisce l'immagine 0-1 e il fattore usato."""
    lin = delight(img.astype(np.float32) / 255.0)
    lum = lin @ LUM_W
    m = float(lum[valid].mean()) if valid is not None and valid.any() else float(lum.mean())
    k = float(np.clip(target / max(m, 1e-3), 0.5, 1.0))
    return _grade_core(lin, lum, m, k, saturation), k


def _grade_core(lin: np.ndarray, lum: np.ndarray, m: float, k: float, saturation: float) -> np.ndarray:
    chroma = lin - lum[..., None]
    # i verdi delle foto aeree sono i più finti: un po' meno saturi e verso l'oliva
    green = np.clip((lin[..., 1] - np.maximum(lin[..., 0], lin[..., 2])) * 6, 0, 1)[..., None]
    chroma = chroma * (saturation - 0.12 * green)
    chroma[..., 0:1] += 0.012 * green
    # contrasto un po' più morbido attorno alla media (le chiazze uniformi delle foto aeree si notano meno),
    # poi lo stesso fattore k di prima per la luminosità
    lum2 = (m + (lum - m) * 0.88) * k
    out = lum2[..., None] + chroma * k
    return np.clip(out, 0, 1)


# --- versioni a tasselli per le ortofoto grandi ---------------------------------------------------
# Un tracciato di 15 km ha un'ortofoto da oltre 200 milioni di pixel: con l'immagine intera in virgola
# mobile (12 byte per pixel, più copie) il programma esauriva la memoria e si chiudeva senza messaggi.
# Si lavora a tasselli con un bordo che copre la portata delle sfocature; l'allineamento dei tasselli
# rispetta i blocchi di _blur, quindi il risultato è uguale a quello sull'immagine intera.
INPAINT_TILE, INPAINT_MARGIN, INPAINT_ALIGN = 1920, 576, 48    # sigma fino a 96 (blocchi fino a 48 px)
GRADE_TILE, GRADE_MARGIN, GRADE_ALIGN = 1000, 60, 5            # delight: sigma 10 (blocchi da 5 px)


def _tiles(H: int, W: int, tile: int, margin: int, align: int):
    """(r0, r1, c0, c1) del tassello con il bordo, parte interna (relativa) e parte interna (assoluta)."""
    for r in range(0, H, tile):
        for c in range(0, W, tile):
            r0, c0 = max(0, (r - margin) // align * align), max(0, (c - margin) // align * align)
            r1, c1 = min(H, r + tile + margin), min(W, c + tile + margin)
            h, w = min(tile, H - r), min(tile, W - c)
            yield ((r0, r1, c0, c1), (slice(r - r0, r - r0 + h), slice(c - c0, c - c0 + w)),
                   (slice(r, r + h), slice(c, c + w)))


def inpaint_u8(img: np.ndarray, holes: np.ndarray, tile: int = INPAINT_TILE,
               margin: int = INPAINT_MARGIN) -> np.ndarray:
    """Come inpaint, a tasselli, con il risultato in uint8 (fuori dai buchi l'immagine resta identica)."""
    assert tile % INPAINT_ALIGN == 0 and margin % INPAINT_ALIGN == 0
    out = img.copy()
    H, W = holes.shape
    for (r0, r1, c0, c1), inner, dst in _tiles(H, W, tile, margin, INPAINT_ALIGN):
        h = holes[dst]
        if not h.any():
            continue
        f = inpaint(img[r0:r1, c0:c1], holes[r0:r1, c0:c1])[inner]
        view = out[dst]
        view[h] = np.clip(f[h] + 0.5, 0, 255).astype(np.uint8)
    return out


def grade_u8(img: np.ndarray, valid: np.ndarray | None = None, target: float = TARGET_LUM,
             saturation: float = 0.82, tile: int = GRADE_TILE, margin: int = GRADE_MARGIN
             ) -> tuple[np.ndarray, float]:
    """Come grade, a tasselli, con il risultato in uint8 0-255. Due passate: prima la luminosità media
    (serve a tutta l'immagine), poi la correzione."""
    assert tile % GRADE_ALIGN == 0 and margin % GRADE_ALIGN == 0
    H, W = img.shape[:2]
    use_valid = valid is not None and valid.any()

    def parts():
        for (r0, r1, c0, c1), inner, dst in _tiles(H, W, tile, margin, GRADE_ALIGN):
            lin = delight(img[r0:r1, c0:c1].astype(np.float32) / 255.0)[inner]
            yield lin, lin @ LUM_W, dst

    tot, cnt = 0.0, 0
    for _, lum, dst in parts():
        if use_valid:
            v = valid[dst]
            tot += float(lum[v].sum(dtype=np.float64))
            cnt += int(v.sum())
        else:
            tot += float(lum.sum(dtype=np.float64))
            cnt += lum.size
    m = tot / max(cnt, 1)
    k = float(np.clip(target / max(m, 1e-3), 0.5, 1.0))
    out = np.empty((H, W, 3), np.uint8)
    for lin, lum, dst in parts():
        out[dst] = (_grade_core(lin, lum, m, k, saturation) * 255 + 0.5).astype(np.uint8)
    return out, k


def sample(img: np.ndarray, bounds, res, x0, y0, x1, y1, px: int) -> np.ndarray:
    """Ritaglia e ricampiona l'immagine (0-1, righe da nord) sul riquadro dato, px × px, come RGBA uint8."""
    bx0, by0, bx1, by1 = bounds
    xs = x0 + (np.arange(px) + 0.5) * (x1 - x0) / px
    ys = y1 - (np.arange(px) + 0.5) * (y1 - y0) / px
    col = (xs - bx0) / res - 0.5
    row = (by1 - ys) / res - 0.5
    # solo il ritaglio che serve (l'immagine intera può avere centinaia di milioni di pixel)
    H, W = img.shape[:2]
    ra, rb = int(np.clip(np.floor(row.min()) - 1, 0, H - 1)), int(np.clip(np.ceil(row.max()) + 2, 1, H))
    ca, cb = int(np.clip(np.floor(col.min()) - 1, 0, W - 1)), int(np.clip(np.ceil(col.max()) + 2, 1, W))
    sub = img[ra:rb, ca:cb]
    R, C = np.meshgrid(row - ra, col - ca, indexing="ij")
    scale = 1.0 / 255.0 if img.dtype == np.uint8 else 1.0      # ortofoto grandi: tenute in uint8
    rgb = np.stack([map_coordinates(np.ascontiguousarray(sub[..., c]), [R, C], order=1, mode="nearest",
                                    output=np.float32) * scale for c in range(3)], axis=2)
    return _rgba(rgb)


def _neutral(v: np.ndarray, tint=(1.0, 1.0, 1.0), contrast: float = 0.22) -> np.ndarray:
    """Porta il rumore a media 0,5 con la deviazione voluta, in grigio appena tinto."""
    v = (v - v.mean()) / max(v.std(), 1e-6) * contrast + 0.5
    rgb = np.stack([v * tint[0], v * tint[1], v * tint[2]], axis=2)
    rgb = rgb / rgb.reshape(-1, 3).mean(axis=0) * 0.5          # media esatta 0,5 per canale
    return _rgba(rgb)


def detail_grass(n: int = 512, seed: int = 501) -> np.ndarray:
    """Erba secca e stoppie viste da vicino (4 m): fili chiari, ciuffi e terra fra i ciuffi.
    Con le foto: fili d'erba veri (Grass004) a chiazze su terra sabbiosa (Ground054)."""
    g = foto_tex.detail("Grass004", n)
    t = foto_tex.detail("Ground054", n)
    if g is not None and t is not None:
        patch = periodic_noise(n, 40, seed + 9)
        w = np.clip((patch - 0.35) * 2.5, 0, 1)
        return _neutral(g * w + t * (1 - w), (1.02, 1.0, 0.95), 0.18)
    fine = periodic_noise(n, 1.2, seed, 1.0)
    blades = periodic_noise(n, 2.5, seed + 1, 1.0)
    tufts = periodic_noise(n, 14, seed + 2)
    soil = periodic_noise(n, 40, seed + 3)
    v = 0.45 * fine + 0.30 * blades + 0.35 * tufts - 0.25 * np.clip(soil * 2 - 1.1, 0, 1)
    return _neutral(v, (1.02, 1.0, 0.95), 0.20)


def detail_litter(n: int = 512, seed: int = 511) -> np.ndarray:
    """Sottobosco e macchia (3 m): foglie, rametti, terra scura (foto Ground037 se c'è)."""
    ph = _photo_detail("Ground037", n, (1.0, 1.0, 0.92), 0.26)
    if ph is not None:
        return ph
    leaves = periodic_noise(n, 3.0, seed, 1.5)
    fine = periodic_noise(n, 1.1, seed + 1, 1.0)
    big = periodic_noise(n, 30, seed + 2)
    v = 0.5 * leaves + 0.3 * fine + 0.3 * big
    v = np.where(periodic_noise(n, 6, seed + 3) > 0.7, v * 0.7, v)
    return _neutral(v, (1.0, 1.0, 0.92), 0.24)


def _photo_detail(aid: str, n: int, tint, contrast: float) -> np.ndarray | None:
    """Grana di una foto CC0 (export/foto_tex.py) come dettaglio neutro: niente colore proprio, solo luce e ombra
    dei sassi e delle zolle vere."""
    d = foto_tex.detail(aid, n)
    if d is None:
        return None
    return _neutral(d, tint, contrast)


def detail_soil(n: int = 512, seed: int = 521) -> np.ndarray:
    """Terra battuta e ghiaietto (3 m): sassolini chiari su fondo scuro (foto Ground081 se c'è)."""
    ph = _photo_detail("Ground081", n, (1.0, 0.98, 0.94), 0.24)
    if ph is not None:
        return ph
    fine = periodic_noise(n, 1.3, seed, 1.0)
    pebbles = periodic_noise(n, 1.8, seed + 1, 1.0) > 0.72
    mid = periodic_noise(n, 10, seed + 2)
    v = 0.6 * fine + 0.3 * mid + 0.25 * pebbles
    return _neutral(v, (1.0, 0.98, 0.94), 0.20)


def detail_rock(n: int = 512, seed: int = 531) -> np.ndarray:
    """Roccia calcarea da vicino (5 m): chiazze e grana senza direzione. Il colore lo dà l'ortofoto.
    Niente strati né fratture a linee: i dettagli sono proiettati dall'alto e sulle pareti ripide le
    linee diventavano strisce fitte. Con la foto Rock030 se c'è."""
    ph = _photo_detail("Rock030", n, (1.0, 0.99, 0.95), 0.17)
    if ph is not None:
        return ph
    big = periodic_noise(n, 40, seed)
    mid = periodic_noise(n, 8, seed + 2)
    fine = periodic_noise(n, 1.4, seed + 1, 1.0)
    v = 0.45 * big + 0.3 * mid + 0.3 * fine
    return _neutral(v, (1.0, 0.99, 0.95), 0.16)


def mask_texture(channel: int) -> np.ndarray:
    m = np.zeros((4, 4, 4), np.uint8)
    m[..., channel] = 255
    return m


# ---------------------------------------------------------------------------
# tono dell'asfalto lungo il tracciato
# ---------------------------------------------------------------------------

TONE_STEP = 0.02         # un livello = 2% di luminosità (salto quasi invisibile)
TONE_LEVELS = 4          # fino a ±8%
TONE_SIGMA_M = 90.0      # sfumatura lungo la strada: i cambi avvengono in un centinaio di metri


def road_tone(lines, img: np.ndarray, bounds, res: float):
    """Tono dell'asfalto vero lungo il tracciato, dall'ortofoto originale (prima di togliere la strada):
    asfalto vecchio più chiaro, rifatto più scuro. Ombre, auto e strisce si perdono nella media lunga
    (mediana di traverso, poi sfumatura gaussiana di ~90 m). Restituisce (punti xy, livello intero da
    -TONE_LEVELS a +TONE_LEVELS) per i campioni delle linee del tracciato, o None se non misurabile."""
    from scipy.ndimage import gaussian_filter1d
    from mesh.strada import STEP, _tangents
    x0, y0, x1, y1 = bounds
    H, W = img.shape[:2]
    pts_all, val_all = [], []
    for ln in lines:
        if getattr(ln, "name", "") == "laterale" or len(ln.xy) < 5:
            continue
        t = _tangents(ln.xy, ln.closed)
        nrm = np.column_stack([-t[:, 1], t[:, 0]])
        half = np.minimum(ln.width / 2 - 0.4, 2.0)
        offs = np.linspace(-1, 1, 7)
        P = ln.xy[:, None, :] + nrm[:, None, :] * (half[:, None, None] * offs[None, :, None])
        c = np.floor((P[..., 0] - x0) / res).astype(int)
        r = np.floor((y1 - P[..., 1]) / res).astype(int)
        ok = (c >= 0) & (c < W) & (r >= 0) & (r < H)
        lum = (img[np.clip(r, 0, H - 1), np.clip(c, 0, W - 1)].astype(np.float32) / 255.0) @ LUM_W
        lum = np.where(ok, lum, np.nan)
        # mediana di traverso: le strisce bianche e le auto non contano
        v = np.nanmedian(np.where(np.isfinite(lum), lum, np.nan), axis=1) if ok.any() else np.full(len(ln.xy), np.nan)
        v = np.asarray(v, float)
        good = np.isfinite(v)
        if good.sum() < 10:
            continue
        v[~good] = np.nanmedian(v)
        mode = "wrap" if ln.closed else "nearest"
        sig = TONE_SIGMA_M / STEP
        w = gaussian_filter1d(good.astype(float), sig, mode=mode)
        v = gaussian_filter1d(np.where(good, v, 0.0), sig, mode=mode) / np.maximum(w, 1e-6)
        pts_all.append(ln.xy)
        val_all.append(v)
    if not pts_all:
        return None
    v = np.concatenate(val_all)
    ratio = v / max(float(np.median(v)), 1e-4)
    # metà della differenza vera: si vuole un accenno, non un patchwork
    lev = np.clip(np.round((ratio - 1) * 0.5 / TONE_STEP), -TONE_LEVELS, TONE_LEVELS).astype(int)
    return np.vstack(pts_all), lev


def tone_name(level: int) -> str:
    """Nome del materiale dell'asfalto per un livello di tono (0 = «asfalto»)."""
    if level == 0:
        return "asfalto"
    return f"asfalto_{'c' if level > 0 else 's'}{abs(level)}"
