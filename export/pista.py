"""Costruzione del kn5 e della cartella della pista per Assetto Corsa."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from mesh.oggetti import Layout, matrix, to_ac
from mesh.terreno import ROAD, SHOULDER, TERRAIN, Ground, vertex_normals

from . import foto_tex, kn5, tex_alberi, tex_case, tex_orto, tex_scena, tex_segnali, texture

TILE = 250.0
MARKER = "generato_da_ac_track_generator.json"

# materiale: (texture, scala UV in metri, proprietà ksPerPixel)
MATERIALS = {
    # asfalto opaco e consumato: riflesso debole e largo (niente effetto plastica)
    "asfalto": ("asfalto.dds", 8.0, {"ksAmbient": 0.37, "ksDiffuse": 0.33, "ksSpecular": 0.04,
                                     "ksSpecularEXP": 12.0}),
    "banchina": ("ghiaia.dds", 3.0, {"ksAmbient": 0.33, "ksDiffuse": 0.30, "ksSpecular": 0.02,
                                     "ksSpecularEXP": 10.0}),
    "muro": ("muro_pietra.dds", 3.0, {"ksAmbient": 0.40, "ksDiffuse": 0.45, "ksSpecular": 0.02,
                                      "ksSpecularEXP": 10.0}),
}
# asfalto più chiaro (vecchio) o più scuro (rifatto) lungo il tracciato, dal tono dell'ortofoto
# (export/tex_orto.py road_tone): stessa texture, luce del materiale ±2% per livello
for _lv in range(1, tex_orto.TONE_LEVELS + 1):
    for _sg in (1, -1):
        _k = 1 + _sg * _lv * tex_orto.TONE_STEP
        _p = dict(MATERIALS["asfalto"][2])
        _p.update(ksAmbient=_p["ksAmbient"] * _k, ksDiffuse=_p["ksDiffuse"] * _k)
        MATERIALS[tex_orto.tone_name(_sg * _lv)] = ("asfalto.dds", 8.0, _p)
ASPHALT_NAMES = {n for n in MATERIALS if n == "asfalto" or n.startswith("asfalto_")}
# terreno: luce più bassa di prima (0,42/0,48 faceva sembrare il terreno quasi bianco in gioco; le piste
# Kunos usano 0,30-0,45 e le configurazioni CSP delle piste di campagna scendono anche sotto)
# (diffusa 0,34 -> 0,28: in pieno sole i terreni chiari e la roccia bruciavano)
_MATT = {"ksAmbient": 0.30, "ksDiffuse": 0.28, "ksSpecular": 0.0, "ksSpecularEXP": 1.0}
# ortofoto sul terreno (shader ksMultilayer, vedi export/tex_orto.py)
ORTO_TILE = 500.0       # metri per texture
ORTO_PAD = 24.0         # margine oltre il riquadro (i triangoli di bordo sporgono un poco)
ORTO_PX = 1024          # pixel per lato: ~0,53 m per pixel, come l'ortofoto scaricata
ORTO_FAR_PX = 2048
# terreno: un materiale per classe di copertura del suolo (WorldCover)
COVER_MATERIALS = {
    "prato": ("erba_secca.dds", 30.0), "campo": ("campo.dds", 40.0), "alberi": ("sottobosco.dds", 8.0),
    "macchia": ("macchia.dds", 8.0), "costruito": ("costruito.dds", 8.0), "roccia": ("roccia.dds", 12.0),
    "acqua": ("acqua.dds", 10.0),
}
for _c, (_tex, _sc) in COVER_MATERIALS.items():
    MATERIALS[f"terreno_{_c}"] = (_tex, _sc, dict(_MATT))
# edifici (le coordinate UV sono già calcolate in mesh/edifici.py: scala 1)
# luce sui muri più bassa di prima (0,42/0,50 rendeva le case chiare e piatte, «da cartone»): le piste fatte a
# mano più realistiche (es. Monte Erice) stanno intorno a 0,35 di ambiente e 0,21-0,30 di diffusa
_WALL = {"ksAmbient": 0.36, "ksDiffuse": 0.28, "ksSpecular": 0.03, "ksSpecularEXP": 8.0}


def _wall_for(rgb) -> dict:
    """Intonaci chiari (bianco, crema): meno luce, altrimenti in pieno sole diventano bianchi senza dettaglio."""
    k = float(np.clip(1.0 - (np.mean(rgb) - 0.75) * 1.2, 0.84, 1.0))
    return {**_WALL, "ksAmbient": round(_WALL["ksAmbient"] * k, 3), "ksDiffuse": round(_WALL["ksDiffuse"] * k, 3)}


for _i, (_c, _rgb, *_r) in enumerate(tex_case.STYLES):
    MATERIALS[f"facciata_{_c}"] = (f"facciata_{_c}.dds", 1.0, _wall_for(_rgb))     # atlante (case vicine)
    MATERIALS[f"lontano_{_c}"] = (f"lontano_{_c}.dds", 1.0, _wall_for(_rgb))       # modulo ripetuto (sfondo)
for _name, _tex in (("capannone", "capannone.dds"), ("pietra", "muro_pietra.dds"), ("coppi", "coppi.dds"),
                    ("terrazza", "terrazza.dds"), ("balcone", "balcone.dds"),
                    ("pietra_castello", "pietra_castello.dds"), ("muretto", "muretto.dds"),
                    ("cisterna_bianca", "cisterna_bianca.dds"), ("cisterna_blu", "cisterna_blu.dds"),
                    ("cisterna_beige", "cisterna_beige.dds"), ("ringhiera", "ringhiera.dds"),
                    ("segnaletica", "striscia.dds"), ("guardrail", "guardrail.dds"),
                    ("paletto_guardrail", "metallo.dds"), ("delineatore", "delineatore.dds"),
                    ("lampione", "lampione.dds"), ("armatura", "armatura.dds"), ("cemento", "cemento.dds"),
                    ("barriera_rossa", "barriera_rossa.dds"), ("barriera_bianca", "barriera_bianca.dds"),
                    ("linea_partenza", "striscia.dds"), ("scacchi", "scacchi.dds"), ("portale", "portale.dds"),
                    ("striscione_partenza", "striscione_partenza.dds"),
                    ("striscione_arrivo", "striscione_arrivo.dds"), ("striscione_giro", "striscione_giro.dds")):
    MATERIALS[_name] = (_tex, 1.0, dict(_WALL))
MATERIALS["invisibile"] = ("invisibile.dds", 1.0, dict(_WALL))
# scenografia (mesh/scenografia.py): pubblico, commissari, gomme, auto ferme, transenne, cronometro
MATERIALS["scena"] = ("scena.dds", 1.0, dict(_WALL))
MATERIALS["scena_lucido"] = ("scena.dds", 1.0, {**_WALL, "ksSpecular": 0.35, "ksSpecularEXP": 40.0})
MATERIALS["transenna"] = ("transenna.dds", 1.0, {**_WALL, "ksSpecular": 0.12, "ksSpecularEXP": 12.0})
# cartelli stradali (mesh/segnali.py, posizioni da Mapillary): vernice opaca, un filo di riflesso
MATERIALS["cartello"] = ("cartelli.dds", 1.0, {**_WALL, "ksAmbient": 0.32, "ksDiffuse": 0.24, "ksSpecular": 0.05,
                                                "ksSpecularEXP": 10.0})
MATERIALS["commissario"] = ("commissari.dds", 1.0, {**_WALL, "ksAmbient": 0.32, "ksDiffuse": 0.24})
MATERIALS["cronometro"] = ("cronometro.dds", 1.0, {"ksAmbient": 0.9, "ksDiffuse": 0.2, "ksSpecular": 0.1,
                                                   "ksSpecularEXP": 30.0})   # tabellone luminoso
# marciapiedi dei paesi (terreno fra strada e case) e zoccolatura in basso sui muri
MATERIALS["marciapiede"] = ("marciapiede.dds", 2.0, {"ksAmbient": 0.31, "ksDiffuse": 0.22, "ksSpecular": 0.03,
                                                     "ksSpecularEXP": 12.0})
MATERIALS["zoccolo"] = ("zoccolo.dds", 1.0, dict(_WALL))
# alberi con lo shader ksTree (come le piste Kunos e Racalmuto): tre toni per non avere chiome tutte uguali
TREE_MATERIALS = {"albero": 1.0, "albero_scuro": 0.86, "albero_chiaro": 1.12}
for _n, _k in TREE_MATERIALS.items():
    MATERIALS[_n] = ("alberi.dds", 1.0, {"ksAmbient": round(0.30 * _k, 3), "ksDiffuse": round(0.24 * _k, 3),
                                         "ksSpecular": 0.0, "ksSpecularEXP": 10.0})
# guardrail zincato opaco: riflesso debole e largo (0,30/30 lo faceva sembrare plastica lucida)
for _n, _sp, _ex in (("guardrail", 0.06, 8.0), ("paletto_guardrail", 0.06, 8.0), ("lampione", 0.20, 20.0),
                     ("segnaletica", 0.06, 12.0), ("linea_partenza", 0.06, 12.0)):
    MATERIALS[_n][2].update(ksSpecular=_sp, ksSpecularEXP=_ex)     # metallo e vernice: un poco lucidi
# zinco al sole: con la luce piena di facciate e muri il guardrail diventava quasi bianco
for _n in ("guardrail", "paletto_guardrail"):
    MATERIALS[_n][2].update(ksAmbient=0.30, ksDiffuse=0.20)
DETAIL_MATERIALS = {"ringhiera", "balcone", "cisterna_bianca", "cisterna_blu", "cisterna_beige",
                    "paletto_guardrail", "delineatore", "lampione", "armatura"}
AT_MATERIALS = {"ringhiera", "invisibile", "transenna", "commissario", "cartello"}   # trasparenza a soglia (ksPerPixelAT, come nelle piste Kunos)

# Asfalto con lo shader ksPerPixelMultiMap_NMDetail (parametri letti disassemblando lo shader del gioco):
# colore a grande scala (8 m, alfa 0 = grana fine ovunque), rilievo, lucentezza, grana fine ogni 50 cm.
MULTIMAP_MATERIALS: dict = {}    # (l'asfalto con ksPerPixelMultiMap_NMDetail in gioco risultava quasi bianco)


def _cached(fn, i):
    """Una delle texture prodotte insieme da `fn` (calcolata una volta sola)."""
    box = {}

    def f():
        if "v" not in box:
            box["v"] = fn()
        return box["v"][i]
    return f


def _dim(fn, k: float):
    """Scurisce una texture generata (le prime versioni erano troppo chiare: luminosità media 140-170)."""
    def f():
        a = fn().copy()
        a[..., :3] = np.clip(a[..., :3].astype(np.float32) * k + 0.5, 0, 255).astype(np.uint8)
        return a
    return f


TEXTURES = {
    "asfalto.dds": texture.asphalt, "ghiaia.dds": _dim(texture.gravel, 0.88),
    "erba_secca.dds": _dim(texture.dry_grass, 0.80),
    "muro_pietra.dds": texture.stone_wall, "campo.dds": _dim(texture.stubble_field, 0.68),
    "sottobosco.dds": texture.forest_floor, "macchia.dds": texture.scrub,
    "costruito.dds": _dim(texture.built_ground, 0.78),
    "roccia.dds": _dim(texture.rock, 0.74), "acqua.dds": texture.water,
    "dett_erba.dds": tex_orto.detail_grass, "dett_sottobosco.dds": tex_orto.detail_litter,
    "dett_terra.dds": tex_orto.detail_soil, "dett_roccia.dds": tex_orto.detail_rock,
    "capannone.dds": lambda: texture.solid((0.70, 0.69, 0.66), 64),
    "coppi.dds": tex_case.roof_tiles, "terrazza.dds": tex_case.terrace,
    "balcone.dds": lambda: tex_case.cistern((0.78, 0.77, 0.74)),
    "pietra_castello.dds": tex_case.castle_stone, "muretto.dds": tex_case.dry_stone,
    "cisterna_bianca.dds": lambda: tex_case.cistern((0.92, 0.92, 0.89)),
    "cisterna_blu.dds": lambda: tex_case.cistern((0.25, 0.38, 0.62)),
    "cisterna_beige.dds": lambda: tex_case.cistern((0.82, 0.76, 0.62)),
    "ringhiera.dds": tex_case.railing,
    "striscia.dds": texture.road_line, "guardrail.dds": texture.guardrail,
    "metallo.dds": lambda: texture.solid((0.42, 0.42, 0.41), 16), "delineatore.dds": texture.delineator,
    "lampione.dds": lambda: texture.solid((0.42, 0.44, 0.45), 16), "cemento.dds": texture.concrete,
    "barriera_rossa.dds": lambda: texture.plastic_barrier((0.72, 0.10, 0.08)),
    "barriera_bianca.dds": lambda: texture.plastic_barrier((0.86, 0.86, 0.84), seed=352),
    "armatura.dds": lambda: texture.solid((0.30, 0.31, 0.32), 16),
    "scacchi.dds": texture.checker, "portale.dds": lambda: texture.solid((0.80, 0.80, 0.78), 16),
    "striscione_partenza.dds": lambda: texture.banner("PARTENZA"),
    "striscione_arrivo.dds": lambda: texture.banner("ARRIVO"),
    "striscione_giro.dds": lambda: texture.banner("PARTENZA · ARRIVO"),
}
for _i, (_c, _base, *_r) in enumerate(tex_case.STYLES):
    TEXTURES[f"facciata_{_c}.dds"] = (lambda i: (lambda: tex_case.facade_atlas(i)))(_i)
    TEXTURES[f"lontano_{_c}.dds"] = (lambda b: (lambda: texture.facade_rgb(tex_case.weathered(b))))(_base)
TEXTURES["asfalto.dds"] = texture.asphalt_baked
TEXTURES["marciapiede.dds"] = texture.pavement
TEXTURES["zoccolo.dds"] = texture.plinth
# foto vere (ambientCG, CC0) al posto delle texture generate, se scaricate in cache/ambientcg
TEXTURES["ghiaia.dds"] = texture._photo("Gravel040", 1024, (0.37, 0.34, 0.29), TEXTURES["ghiaia.dds"], 0.8)
TEXTURES["marciapiede.dds"] = texture._photo("PavingStones128", 1024, (0.40, 0.38, 0.35), texture.pavement, 0.6)
TEXTURES["zoccolo.dds"] = texture._photo("PaintedPlaster016", 512, (0.42, 0.40, 0.36), texture.plinth, 0.7)
TEXTURES["coppi.dds"] = texture._photo("RoofingTiles006", 1024, (0.50, 0.35, 0.27), tex_case.roof_tiles, 0.75)
TEXTURES["cemento.dds"] = texture._photo("Concrete034", 1024, (0.52, 0.51, 0.48), texture.concrete, 0.8)
TEXTURES["roccia.dds"] = texture._photo("Rock030", 1024, (0.44, 0.41, 0.37), TEXTURES["roccia.dds"], 0.8)
TEXTURES["costruito.dds"] = texture._photo("Ground081", 1024, (0.44, 0.40, 0.35), TEXTURES["costruito.dds"], 0.8)
# rilievo (shader ksPerPixelNM, come le piste fatte a mano): materiale -> foto da cui prendere le normali
NM_MATERIALS = {"asfalto": "Asphalt025C", "banchina": "Gravel040", "marciapiede": "PavingStones128", "coppi": "RoofingTiles006",
                "zoccolo": "PaintedPlaster016", "cemento": "Concrete034"}
for _n, _aid in NM_MATERIALS.items():
    TEXTURES[f"{_n}_nm.dds"] = texture.photo_normal(_aid)
# l'asfalto ripete la grana della foto 4 × 4 volte negli 8 m della texture: lo stesso per il rilievo
TEXTURES["asfalto_nm.dds"] = texture.photo_normal("Asphalt025C", 256, tile=4)
NM_ALIAS = {n: "asfalto" for n in ASPHALT_NAMES}      # i toni dell'asfalto usano lo stesso rilievo
NORMAL_TEXTURES = {f"{_n}_nm.dds" for _n in NM_MATERIALS}
TEXTURES["invisibile.dds"] = lambda: np.zeros((8, 8, 4), np.uint8)
TEXTURES["alberi.dds"] = lambda: tex_alberi.atlas()
TEXTURES["scena.dds"] = tex_scena.atlas
TEXTURES["transenna.dds"] = tex_scena.crowd_barrier
TEXTURES["commissari.dds"] = tex_scena.marshals
TEXTURES["cartelli.dds"] = tex_segnali.atlas
TEXTURES["cronometro.dds"] = tex_scena.clock
for _ch in range(4):
    TEXTURES[f"maschera_{_ch}.dds"] = (lambda c: (lambda: tex_orto.mask_texture(c)))(_ch)
# texture con la trasparenza (DDS 32 bit con alfa; le altre sono DXT1, senza alfa): ricavate dai materiali a
# soglia e dagli alberi, così un materiale trasparente nuovo non può finire con lo sfondo nero
ALPHA_TEXTURES = {MATERIALS[m][0] for m in AT_MATERIALS | set(TREE_MATERIALS)} |     {f"maschera_{c}.dds" for c in range(4)}

PHYSICS_PREFIX = {ROAD: ("1ROAD", "asfalto"), SHOULDER: ("1SHOULDER", "banchina"),
                  TERRAIN: ("1GRASS", "terreno_prato")}

SURFACES_INI = """[_SCRIPTING_PHYSICS]
; lo script della pista (extension/ow_riporto.lua) può rimettere in strada l'auto uscita di oltre 25 m
ALLOW_TRACK_SCRIPTS=1

[SURFACE_0]
KEY=ROAD
FRICTION=0.99
DAMPING=0
WAV=
WAV_PITCH=extended-0
FF_EFFECT=NULL
DIRT_ADDITIVE=0
BLACK_FLAG_TIME=0
IS_VALID_TRACK=1
SIN_HEIGHT=0
SIN_LENGTH=0
IS_PITLANE=0
VIBRATION_GAIN=0
VIBRATION_LENGTH=0

[SURFACE_1]
KEY=GRASS
FRICTION=0.6
DAMPING=0
WAV=grass.wav
WAV_PITCH=0
FF_EFFECT=NULL
DIRT_ADDITIVE=1
BLACK_FLAG_TIME=0
IS_VALID_TRACK=0
SIN_HEIGHT=0.03
SIN_LENGTH=0.5
IS_PITLANE=0
VIBRATION_GAIN=0.2
VIBRATION_LENGTH=0.6

[SURFACE_2]
KEY=KERB
FRICTION=0.92
DAMPING=0
WAV=kerb.wav
WAV_PITCH=1.3
FF_EFFECT=1
DIRT_ADDITIVE=0
BLACK_FLAG_TIME=0
IS_VALID_TRACK=1
SIN_HEIGHT=0
SIN_LENGTH=0
IS_PITLANE=0
VIBRATION_GAIN=0.4
VIBRATION_LENGTH=0.4

[SURFACE_3]
KEY=SAND
FRICTION=0.8
DAMPING=0.1
WAV=sand.wav
WAV_PITCH=0
FF_EFFECT=0
DIRT_ADDITIVE=1
BLACK_FLAG_TIME=0
IS_VALID_TRACK=0
SIN_HEIGHT=0.04
SIN_LENGTH=0.5
IS_PITLANE=0
VIBRATION_GAIN=0.2
VIBRATION_LENGTH=0.3

[SURFACE_4]
KEY=SHOULDER
FRICTION=0.85
DAMPING=0
WAV=
WAV_PITCH=0
FF_EFFECT=NULL
DIRT_ADDITIVE=1
BLACK_FLAG_TIME=0
IS_VALID_TRACK=1
SIN_HEIGHT=0.005
SIN_LENGTH=0.3
IS_PITLANE=0
VIBRATION_GAIN=0.1
VIBRATION_LENGTH=0.3
"""

LIGHTING_INI = "[LIGHTING]\nSUN_PITCH_ANGLE=45\nSUN_HEADING_ANGLE=0\n"


@dataclass
class MeshStats:
    meshes: int = 0
    vertices: int = 0
    triangles: int = 0
    per_material: dict = field(default_factory=dict)
    slivers: int = 0          # triangolini del terreno tolti perché capovolti dall'arrotondamento a 32 bit


@dataclass
class Orto:
    """Ortofoto già preparata (uint8 0-255 oppure valori 0-1, righe da nord) per il terreno guidabile e per lo sfondo."""
    near: np.ndarray | None = None
    fonte: str = ""                      # attribuzione della fonte (crediti della pista)
    near_bounds: tuple = (0.0, 0.0, 0.0, 0.0)
    near_res: float = 0.5
    far: np.ndarray | None = None
    far_bounds: tuple = (0.0, 0.0, 0.0, 0.0)
    far_res: float = 2.5
    road_tone: tuple | None = None       # (punti xy, livello) del tono dell'asfalto lungo il tracciato


def _textures(materials: list[kn5.Material], extra: dict | None = None) -> list[kn5.Texture]:
    """Solo le texture dei materiali usati davvero (tutti gli slot: diffuse, maschera, dettagli)."""
    names = []
    for m in materials:
        for t in m.maps.values():
            if t not in names:
                names.append(t)
    out = []
    for t in names:
        rgba = extra[t] if extra and t in extra else TEXTURES[t]()
        data = texture.dds_bytes(rgba) if t in ALPHA_TEXTURES or t in NORMAL_TEXTURES else texture.dds_dxt1(rgba)
        out.append(kn5.Texture(t, data))
    return out


def _materials() -> tuple[list[kn5.Material], dict[str, int]]:
    mats, ids = [], {}
    for name, (tex, _, props) in MATERIALS.items():
        if name in MULTIMAP_MATERIALS:
            mm = MULTIMAP_MATERIALS[name]
            p = dict(mm["props"], ksEmissive=(0.0, 0.0, 0.0), ksAlphaRef=0.0)
            ids[name] = len(mats)
            mats.append(kn5.Material(name, mm["shader"], p, dict(mm["maps"])))
            continue
        p = dict(props)
        p["ksEmissive"] = (0.0, 0.0, 0.0)
        base = NM_ALIAS.get(name, name)
        if base in NM_MATERIALS and foto_tex.available(NM_MATERIALS[base]):
            p.update(ksAlphaRef=0.0, fresnelC=0.0, fresnelEXP=0.0, fresnelMaxLevel=0.0, nmObjectSpace=0.0,
                     isAdditive=0.0, boh=0.0)
            ids[name] = len(mats)
            mats.append(kn5.Material(name, "ksPerPixelNM", p, {"txDiffuse": tex, "txNormal": f"{base}_nm.dds"}))
            continue
        if name in TREE_MATERIALS:
            p["ksAlphaRef"] = 0.4
            ids[name] = len(mats)
            mats.append(kn5.Material(name, "ksTree", p, {"txDiffuse": tex}, alpha_tested=True))
            continue
        at = name in AT_MATERIALS
        p["ksAlphaRef"] = 0.5 if at else 0.0
        ids[name] = len(mats)
        mats.append(kn5.Material(name, "ksPerPixelAT" if at else "ksPerPixel", p, {"txDiffuse": tex},
                                 alpha_tested=at))
    return mats, ids


class _Registry:
    """Materiali fissi più quelli dell'ortofoto, creati quando servono (uno per riquadro e classe)."""

    def __init__(self, orto: Orto | None):
        self.mats, self.ids = _materials()
        self.extra: dict[str, np.ndarray] = {}
        self.orto = orto

    def id(self, name: str) -> int:
        if name not in self.ids:
            self._create(name)
        return self.ids[name]

    def _add(self, m: kn5.Material) -> None:
        self.ids[m.name] = len(self.mats)
        self.mats.append(m)

    def _create(self, name: str) -> None:
        if name.startswith("foto_facciata_"):
            # facciate dalle foto stradali: la texture (pagina dell'atlante) è già in self.extra
            p = dict(_WALL, ksEmissive=(0.0, 0.0, 0.0), ksAlphaRef=0.0)
            self._add(kn5.Material(name, "ksPerPixel", p, {"txDiffuse": f"{name}.dds"}))
            return
        o = self.orto
        if name == "orto_sfondo":
            tex = "orto_sfondo.dds"
            x0, y0, x1, y1 = o.far_bounds
            self.extra[tex] = tex_orto.sample(o.far, o.far_bounds, o.far_res, x0, y0, x1, y1, ORTO_FAR_PX)
            p = dict(_MATT, ksEmissive=(0.0, 0.0, 0.0), ksAlphaRef=0.0)
            self._add(kn5.Material(name, "ksPerPixel", p, {"txDiffuse": tex}))
            return
        # orto_<classe>_<i>_<j>
        _, cls, i, j = name.rsplit("_", 3)
        i, j = int(i), int(j)
        tex = f"orto_{i}_{j}.dds"
        if tex not in self.extra:
            x0, y0 = i * ORTO_TILE - ORTO_PAD, j * ORTO_TILE - ORTO_PAD
            x1, y1 = (i + 1) * ORTO_TILE + ORTO_PAD, (j + 1) * ORTO_TILE + ORTO_PAD
            self.extra[tex] = tex_orto.sample(o.near, o.near_bounds, o.near_res, x0, y0, x1, y1, ORTO_PX)
        ch = tex_orto.DETAIL_CHANNEL.get(cls, 0)
        mR, mG, mB, mA = (1.0 / m for m in tex_orto.DETAIL_METERS)
        p = dict(_MATT, ksEmissive=(0.0, 0.0, 0.0), ksAlphaRef=0.0, multR=mR, multG=mG, multB=mB,
                 multA=(mA, mA), magicMult=tex_orto.MAGIC, boh=0.0)
        self._add(kn5.Material(name, "ksMultilayer", p, {
            "txDiffuse": tex, "txMask": f"maschera_{ch}.dds", "txDetailR": "dett_erba.dds",
            "txDetailG": "dett_sottobosco.dds", "txDetailB": "dett_roccia.dds", "txDetailA": "dett_terra.dds"}))


def _tangents(root: kn5.Node, mats: list[kn5.Material]) -> None:
    """Tangenti vere (direzione della u della texture) per i materiali con rilievo: senza, la mappa delle
    normali illuminerebbe le fughe dal lato sbagliato."""
    for n in root.walk():
        if n.kind != 2 or mats[n.material].shader != "ksPerPixelNM" or n.indices is None:
            continue
        v = n.vertices
        t = n.indices.astype(np.int64).reshape(-1, 3)
        p, uv, nrm = v["pos"].astype(np.float64), v["uv"].astype(np.float64), v["normal"].astype(np.float64)
        e1, e2 = p[t[:, 1]] - p[t[:, 0]], p[t[:, 2]] - p[t[:, 0]]
        d1, d2 = uv[t[:, 1]] - uv[t[:, 0]], uv[t[:, 2]] - uv[t[:, 0]]
        det = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
        det = np.where(np.abs(det) < 1e-12, 1e-12, det)
        tg = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) / det[:, None]
        acc = np.zeros_like(p)
        for k in range(3):
            np.add.at(acc, t[:, k], tg)
        acc -= nrm * (acc * nrm).sum(axis=1, keepdims=True)
        ln = np.linalg.norm(acc, axis=1, keepdims=True)
        fallback = np.cross(nrm, [0.0, 1.0, 0.0])
        fallback[np.linalg.norm(fallback, axis=1) < 1e-6] = (1.0, 0.0, 0.0)
        acc = np.where(ln > 1e-9, acc / np.maximum(ln, 1e-12), fallback / np.linalg.norm(fallback, axis=1, keepdims=True))
        v["tangent"] = acc.astype(np.float32)


def _prune_materials(root: kn5.Node, mats: list[kn5.Material]) -> list[kn5.Material]:
    """Toglie i materiali non usati e rinumera quelli delle mesh."""
    meshes = [n for n in _walk(root) if n.kind == 2]
    used = sorted({n.material for n in meshes})
    remap = {old: new for new, old in enumerate(used)}
    for n in meshes:
        n.material = remap[n.material]
    return [mats[i] for i in used]


def _walk(node: kn5.Node):
    yield node
    for c in node.children:
        yield from _walk(c)


def _vertices(p_local: np.ndarray, n_local: np.ndarray, uv_scale: float) -> np.ndarray:
    v = np.zeros(len(p_local), dtype=kn5.VERTEX_DTYPE)
    v["pos"] = to_ac(p_local)
    v["normal"] = to_ac(n_local)
    v["uv"][:, 0] = p_local[:, 0] / uv_scale
    v["uv"][:, 1] = -p_local[:, 1] / uv_scale
    v["tangent"] = (1.0, 0.0, 0.0)
    return v


def _split(tris: np.ndarray, max_v: int = 60000):
    """Divide un insieme di triangoli in blocchi con meno di `max_v` vertici distinti."""
    start = 0
    while start < len(tris):
        end = min(len(tris), start + max_v // 2)
        while True:
            u = np.unique(tris[start:end])
            if len(u) <= max_v or end - start <= 1:
                break
            end = start + (end - start) // 2
        yield tris[start:end]
        start = end


def _material_names(g: Ground, visual: bool, orto: Orto | None, tile: float):
    """Materiale e riquadro di ogni triangolo del terreno."""
    cen = g.xy[g.tris].mean(axis=1)
    n = len(g.tris)
    names = np.empty(n, dtype=object)
    prefixes = np.empty(n, dtype=object)
    for cls, (prefix, mat) in PHYSICS_PREFIX.items():
        names[g.cls == cls] = mat
        prefixes[g.cls == cls] = prefix
    terr = g.cls == TERRAIN
    cover = g.cover if g.cover is not None else np.full(n, "prato", dtype=object)
    for c in COVER_MATERIALS:
        names[terr & (cover == c)] = f"terreno_{c}"
    keys = np.floor(cen / tile).astype(np.int64)
    # anche la roccia prende l'ortofoto (la rupe del castello è calcare chiaro con cespugli): con la sola
    # texture generata sembrava una piramide grigia uniforme; sulle pareti ripide la foto si allunga un poco
    paved = getattr(g, "paved", None)
    paved = paved if paved is not None and len(paved) == n and not visual else np.zeros(n, bool)
    flat = terr & ~paved
    if orto is not None and visual and orto.far is not None:
        names[flat] = "orto_sfondo"
    elif orto is not None and not visual and orto.near is not None:
        ok = np.floor(cen / ORTO_TILE).astype(np.int64)
        idx = np.nonzero(flat)[0]
        names[idx] = [f"orto_{cover[t]}_{ok[t, 0]}_{ok[t, 1]}" for t in idx]
        keys[idx] = ok[idx]
    # tono dell'asfalto: ogni triangolo di strada prende il livello del punto del tracciato più vicino
    if not visual and orto is not None and orto.road_tone is not None:
        from scipy.spatial import cKDTree
        txy, lev = orto.road_tone
        road = np.nonzero(g.cls == ROAD)[0]
        if len(road):
            _, j = cKDTree(txy).query(cen[road])
            names[road] = [tex_orto.tone_name(int(v)) for v in lev[j]]
    # marciapiedi dei paesi: lastre di cemento, si guida come sulla banchina
    sel = paved & (g.cls != ROAD)
    names[sel] = "marciapiede"
    prefixes[sel] = PHYSICS_PREFIX[SHOULDER][0]
    return names, prefixes, keys


def _orto_uv(name: str, q: np.ndarray, orto: Orto) -> np.ndarray:
    if name == "orto_sfondo":
        x0, y0, x1, y1 = orto.far_bounds
    else:
        _, _, i, j = name.rsplit("_", 3)
        i, j = int(i), int(j)
        x0, y0 = i * ORTO_TILE - ORTO_PAD, j * ORTO_TILE - ORTO_PAD
        x1, y1 = (i + 1) * ORTO_TILE + ORTO_PAD, (j + 1) * ORTO_TILE + ORTO_PAD
    return np.column_stack([(q[:, 0] - x0) / (x1 - x0), (y1 - q[:, 1]) / (y1 - y0)])


def ground_meshes(g: Ground, reg: "_Registry", stats: MeshStats,
                  visual_prefix: str | None = None, tile: float = TILE) -> list[kn5.Node]:
    """Mesh del terreno per materiale e riquadro. Con `visual_prefix` le mesh non hanno fisica
    (terreno dello sfondo, fuori dalla zona guidabile)."""
    p = np.column_stack([g.xy, g.z])
    nrm = vertex_normals(g.xy, g.z, g.tris)
    names, prefixes, keys = _material_names(g, visual_prefix is not None, reg.orto, tile)
    nodes = []
    order = np.lexsort((keys[:, 1], keys[:, 0], names.astype(str)))
    sk = np.column_stack([np.unique(names.astype(str), return_inverse=True)[1], keys])[order]
    brk = np.nonzero(np.any(np.diff(sk, axis=0) != 0, axis=1))[0] + 1
    for grp in np.split(order, brk):
        if not len(grp):
            continue
        mat, prefix = names[grp[0]], prefixes[grp[0]]
        mid = reg.id(mat)
        for part in _split(g.tris[grp]):
            used, inv = np.unique(part, return_inverse=True)
            if mat.startswith("orto_"):
                v = _vertices(p[used], nrm[used], 1.0)
                v["uv"] = _orto_uv(mat, p[used], reg.orto)
            else:
                v = _vertices(p[used], nrm[used], MATERIALS[mat][1])
            if mat == "terreno_roccia":
                # pareti ripide: texture proiettata di lato (altrimenti si allunga in verticale)
                sc = MATERIALS[mat][1]
                q, nn = p[used], nrm[used]
                side = np.abs(nn[:, 0]) > np.abs(nn[:, 1])
                v["uv"][:, 0] = np.where(side, q[:, 1], q[:, 0]) / sc
                v["uv"][:, 1] = -q[:, 2] / sc
            name = f"{visual_prefix}_{mat}_{len(nodes):04d}" if visual_prefix else f"{prefix}_{len(nodes):04d}"
            tri = inv.reshape(-1, 3)
            # il kn5 salva le posizioni a 32 bit: a 2-3 km dal centro un triangolino largo pochi decimi di
            # millimetro (bordo di una scarpata) può capovolgersi nell'arrotondamento. È invisibile: si toglie.
            pp = v["pos"].astype(np.float64)
            cr = np.cross(pp[tri[:, 1]] - pp[tri[:, 0]], pp[tri[:, 2]] - pp[tri[:, 0]])
            bad = (cr[:, 1] <= 0) & (np.linalg.norm(cr, axis=1) < 0.02)
            if bad.any():
                tri = tri[~bad]
                stats.slivers += int(bad.sum())
            nodes.append(kn5.Node(name, kind=2, vertices=v, indices=tri.reshape(-1).astype(np.uint16),
                                  material=mid))
            stats.meshes += 1
            stats.vertices += len(v)
            stats.triangles += len(part)
            stats.per_material[mat] = stats.per_material.get(mat, 0) + len(part)
    return nodes


def border_walls(g: Ground, mat_ids: dict[str, int], stats: MeshStats, height: float = 3.0) -> list[kn5.Node]:
    """Muro di pietra lungo il bordo del terreno: impedisce di uscire dalla mappa."""
    x0, y0, x1, y1 = g.bounds
    tol = 0.01
    on = (np.abs(g.xy[:, 0] - x0) < tol) | (np.abs(g.xy[:, 0] - x1) < tol) | \
         (np.abs(g.xy[:, 1] - y0) < tol) | (np.abs(g.xy[:, 1] - y1) < tol)
    idx = np.nonzero(on)[0]
    # ordina i vertici di bordo lungo il perimetro (senso antiorario)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    ang = np.arctan2(g.xy[idx, 1] - cy, g.xy[idx, 0] - cx)
    idx = idx[np.argsort(ang)]
    ring = np.r_[idx, idx[:1]]
    base = np.column_stack([g.xy[ring], g.z[ring] - 0.5])
    top = base + np.array([0, 0, height + 0.5])
    n = len(ring)
    # normali verso l'interno della mappa
    inward = np.column_stack([cx - base[:, 0], cy - base[:, 1], np.zeros(n)])
    inward /= np.maximum(np.linalg.norm(inward, axis=1, keepdims=True), 1e-9)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(base[:, :2], axis=0).T))]
    pos = np.vstack([base, top])
    nrm = np.vstack([inward, inward])
    v = np.zeros(2 * n, dtype=kn5.VERTEX_DTYPE)
    v["pos"] = to_ac(pos)
    v["normal"] = to_ac(nrm)
    v["uv"][:, 0] = np.r_[s, s] / 3.0
    v["uv"][:, 1] = -np.r_[np.zeros(n), np.full(n, (height + 0.5) / 3.0)]
    v["tangent"] = (1.0, 0.0, 0.0)
    tris = []
    for i in range(n - 1):
        a, b, c, d = i, i + 1, n + i + 1, n + i
        # faccia rivolta verso l'interno (antioraria vista dall'interno)
        tris += [(a, d, b), (b, d, c)]
    tris = np.array(tris, dtype=np.uint16)
    stats.meshes += 1
    stats.vertices += len(v)
    stats.triangles += len(tris)
    # muro invisibile (trasparenza a soglia con texture vuota): blocca l'auto ma lascia vedere lo sfondo
    return [kn5.Node("1WALL_bordo", kind=2, vertices=v, indices=tris.reshape(-1),
                     material=mat_ids["invisibile"], cast_shadows=False)]


def building_meshes(parts, mat_ids: dict[str, int], stats: MeshStats, tag: str = "",
                    tile: float = 2 * TILE) -> list[kn5.Node]:
    """Oggetti raggruppati per materiale, solidità e riquadro (500 m; 1 km per lo sfondo); solidi = 1WALL."""
    groups: dict[tuple, list] = {}
    for p in parts:
        key = (p.material, p.collide, getattr(p, "surface", ""), *np.floor(p.center / tile).astype(int))
        groups.setdefault(key, []).append(p)
    nodes = []
    for (mat, collide, surface, _, _), ps in sorted(groups.items(), key=lambda kv: kv[0]):
        off = np.cumsum([0] + [len(p.pos) for p in ps[:-1]])
        pos = np.vstack([p.pos for p in ps])
        nrm = np.vstack([p.nrm for p in ps])
        uv = np.vstack([p.uv for p in ps])
        tris = np.vstack([p.tris + o for p, o in zip(ps, off)])
        for part in _split(tris):
            used, inv = np.unique(part, return_inverse=True)
            v = np.zeros(len(used), dtype=kn5.VERTEX_DTYPE)
            v["pos"] = to_ac(pos[used])
            v["normal"] = to_ac(nrm[used])
            v["uv"] = uv[used]
            v["tangent"] = (1.0, 0.0, 0.0)
            prefix = f"1{surface}_{mat}" if surface else (f"1WALL_{mat}" if collide else mat)
            node = kn5.Node(f"{prefix}_{tag}{len(nodes):04d}", kind=2, vertices=v,
                            indices=inv.reshape(-1).astype(np.uint16), material=mat_ids[mat])
            if mat in DETAIL_MATERIALS:
                node.lod_out = 350.0      # dettagli piccoli: non disegnati oltre 350 m
            nodes.append(node)
            stats.meshes += 1
            stats.vertices += len(v)
            stats.triangles += len(part)
            stats.per_material[mat] = stats.per_material.get(mat, 0) + len(part)
    return nodes


def build_kn5(g: Ground, layout: Layout, buildings=None, groups: dict | None = None,
              far_ground: Ground | None = None, orto: Orto | None = None,
              extra_textures: dict | None = None) -> tuple[kn5.Kn5, MeshStats]:
    """`groups`: altri insiemi di Part (es. {"arredo": [...], "alberi": [...], "sfondo": [...]}).
    `far_ground`: terreno dello sfondo (solo visivo). `orto`: ortofoto per il colore del terreno."""
    reg = _Registry(orto)
    reg.extra.update(extra_textures or {})
    for t in extra_textures or {}:
        if t.startswith("foto_facciata_"):
            reg.id(t[:-4])                 # un materiale per ogni pagina delle facciate fotografiche
    ids = reg.ids
    stats = MeshStats()
    root = kn5.Node("pista", kind=1, matrix=np.eye(4))
    root.children += ground_meshes(g, reg, stats)
    root.children += border_walls(g, ids, stats)
    if far_ground is not None:
        root.children += ground_meshes(far_ground, reg, stats, visual_prefix="sfondo", tile=4 * TILE)
    if buildings:
        root.children += building_meshes(buildings, ids, stats, "e")
    for tag, parts in (groups or {}).items():
        if parts:
            root.children += building_meshes(parts, ids, stats, tag + "_",
                                             tile=4 * TILE if tag.startswith("sfondo") else 2 * TILE)
    for o in layout.objects:
        root.children.append(kn5.Node(o.name, kind=1, matrix=matrix(o)))
    mats = _prune_materials(root, reg.mats)
    _tangents(root, mats)
    return kn5.Kn5(root, _textures(mats, reg.extra), mats), stats


# ---------------------------------------------------------------------------
# file della cartella
# ---------------------------------------------------------------------------

def map_files(folder: Path, line_xy: np.ndarray, closed: bool) -> None:
    """map.png + data/map.ini con la convenzione di AC: pixel = (X + X_OFFSET) / SCALE_FACTOR."""
    X = line_xy[:, 0]
    Z = -line_xy[:, 1]
    margin = 20
    extent = max(X.max() - X.min(), Z.max() - Z.min())
    sf = max(1.0, float(np.ceil(extent / 1500 * 10) / 10))
    xo = -X.min() + margin * sf
    zo = -Z.min() + margin * sf
    w = int(np.ceil((X.max() - X.min()) / sf + 2 * margin))
    h = int(np.ceil((Z.max() - Z.min()) / sf + 2 * margin))
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pts = [((x + xo) / sf, (z + zo) / sf) for x, z in zip(X, Z)]
    if closed:
        pts.append(pts[0])
    d.line(pts, fill=(255, 255, 255, 255), width=6, joint="curve")
    img.save(folder / "map.png")
    (folder / "data" / "map.ini").write_text(
        "[PARAMETERS]\n"
        f"WIDTH={w}\nHEIGHT={h}\nMARGIN={margin}\nSCALE_FACTOR={sf:g}\nMAX_SIZE=1600\n"
        f"X_OFFSET={xo:.3f}\nZ_OFFSET={zo:.3f}\nDRAWING_SIZE=10\n", encoding="utf-8")


def outline_png(path: Path, line_xy: np.ndarray, closed: bool, size: int = 512) -> None:
    X, Y = line_xy[:, 0], -line_xy[:, 1]
    ext = max(X.max() - X.min(), Y.max() - Y.min(), 1.0)
    s = (size - 40) / ext
    ox = (size - (X.max() - X.min()) * s) / 2 - X.min() * s
    oy = (size - (Y.max() - Y.min()) * s) / 2 - Y.min() * s
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    pts = [(x * s + ox, y * s + oy) for x, y in zip(X, Y)]
    if closed:
        pts.append(pts[0])
    ImageDraw.Draw(img).line(pts, fill=(255, 255, 255, 255), width=8, joint="curve")
    img.save(path)


def ui_track_json(name: str, city: str, length_m: float, width_m: float, pitboxes: int,
                  run: str, lat: float, lon: float, description: str) -> dict:
    region = city.rsplit(", ", 1)[-1] if ", " in city else ""
    return {
        "name": name,
        "description": description,
        "tags": ["Italy"] + ([region] if region else []) + ["open road", "real world", "AC open world creator"],
        "geotags": [f"{lat:.6f}", f"{lon:.6f}"],
        "country": "Italy",
        "city": city,
        "length": f"{length_m:.0f}",
        "width": f"{width_m:.0f}",
        "pitboxes": str(pitboxes),
        "run": run,
        "author": "AC open world creator (dati (c) OpenStreetMap contributors)",
        "version": "1.0",
        "url": None,
    }


def csp_config(material_names: list[str]) -> str:
    """extension/ext_config.ini per Custom Shaders Patch: erba 3D (GrassFX) sui prati e sui campi, pioggia
    (RainFX) su asfalto e terreno. Sintassi presa dalle configurazioni installate (Racalmuto, Vallelunga,
    Trento-Bondone). Senza CSP il file viene semplicemente ignorato."""
    names = set(material_names)

    def pick(*prefixes):
        return ", ".join(sorted(n for n in names if n.startswith(prefixes)))

    prati = pick("orto_prato_", "terreno_prato")
    campi = pick("orto_campo_", "terreno_campo")
    terreno = pick("orto_", "terreno_")
    asf = sorted(n for n in names if n in ASPHALT_NAMES)
    strada = ", ".join(asf + [n for n in ("banchina", "segnaletica") if n in names])
    metallo = ", ".join(n for n in ("guardrail", "paletto_guardrail") if n in names)
    out = ["; generato da AC open world creator: effetti di Custom Shaders Patch (ignorato senza CSP)",
           "[ABOUT]", "AUTHOR = AC open world creator", "VERSION = 1.0", "",
           "[WIND]", "DYNAMIC_FLAGS = AUTO", ""]
    if prati or campi:
        # l'erba 3D nasce sui prati e sui campi (il colore lo prende dall'ortofoto sotto: secca dove la foto è
        # gialla, più verde dove è verde) e mai su asfalto, banchina, marciapiedi e piazzole.
        # MASK_MAIN_THRESHOLD = -1 e MASK_RED_THRESHOLD = 0: erba anche dove il terreno NON è verde (senza,
        # CSP la fa crescere solo sul verde, e i campi siciliani d'estate sono gialli: in gioco niente erba).
        # Esempio della documentazione CSP (wiki acc-extension-config, «Tracks – Grass FX»).
        occl = ", ".join(x for x in (strada, pick("marciapiede", "cemento")) if x)
        out += ["[GRASS_FX]", f"GRASS_MATERIALS = {', '.join(x for x in (prati, campi) if x)}",
                f"OCCLUDING_MATERIALS = {occl}", "MASK_BLUR = 1", "MASK_MAIN_THRESHOLD = -1",
                "MASK_RED_THRESHOLD = 0", "MASK_MAX_LUMINANCE = 1", "MASK_MIN_LUMINANCE = 0.01",
                "SHAPE_SIZE = 1.0, 1.8",
                "SHAPE_TIDY = 0.3, 0.8", "SHAPE_CUT = 0.3, 0.8", "TRIM_PERIOD = 365", ""]
        if prati:   # pascoli e incolti: erba secca alta
            out += ["[GRASS_FX_CONFIGURATION_A]", "TEXTURE_BASE_CHANCE = 1", "TRIM_PERIOD = 365",
                    "MASK_MAIN_THRESHOLD = -1", "MASK_RED_THRESHOLD = 0", "MASK_MIN_LUMINANCE = 0.01",
                    "SHAPE_SIZE = 1.2, 2.0", "SHAPE_TIDY = 0.2, 0.6", "SHAPE_CUT = 0.2, 0.6", "",
                    "[GRASS_FX_ADJUSTMENT_...]", f"MATERIALS = {prati}", "MAP = A", ""]
        if campi:   # campi mietuti: stoppie basse e ordinate
            out += ["[GRASS_FX_CONFIGURATION_B]", "TEXTURE_BASE_CHANCE = 1", "TRIM_PERIOD = 365",
                    "MASK_MAIN_THRESHOLD = -1", "MASK_RED_THRESHOLD = 0", "MASK_MIN_LUMINANCE = 0.01",
                    "SHAPE_SIZE = 0.7, 1.1", "SHAPE_TIDY = 1", "SHAPE_CUT = 1", "",
                    "[GRASS_FX_ADJUSTMENT_...]", f"MATERIALS = {campi}", "MAP = B", ""]
    out += ["[RAIN_FX]", "PUDDLES_MATERIALS = " + (", ".join(asf) or "asfalto"), f"SOAKING_MATERIALS = {strada}",
            f"SMOOTH_MATERIALS = {metallo}", f"ROUGH_MATERIALS = {terreno}",
            "LINES_MATERIALS = " + ", ".join(n for n in ("segnaletica", "linea_partenza", "scacchi") if n in names),
            ""]
    return "\n".join(out)


def write_track_folder(folder: Path, slug: str, k: kn5.Kn5, ui: dict, line_xy: np.ndarray, closed: bool,
                       preview_png: Path | None, credits: str, info: dict) -> Path:
    (folder / "extension").mkdir(parents=True, exist_ok=True)
    (folder / "extension" / "ext_config.ini").write_text(csp_config([m.name for m in k.materials]),
                                                         encoding="utf-8")
    (folder / "data").mkdir(parents=True, exist_ok=True)
    (folder / "ui").mkdir(parents=True, exist_ok=True)
    (folder / "ai").mkdir(parents=True, exist_ok=True)
    kn5.write(folder / f"{slug}.kn5", k)
    (folder / "data" / "surfaces.ini").write_text(SURFACES_INI, encoding="utf-8")
    (folder / "data" / "lighting.ini").write_text(LIGHTING_INI, encoding="utf-8")
    map_files(folder, line_xy, closed)
    (folder / "ui" / "ui_track.json").write_text(json.dumps(ui, indent=2, ensure_ascii=False), encoding="utf-8")
    outline_png(folder / "ui" / "outline.png", line_xy, closed)
    if preview_png and preview_png.exists():
        im = Image.open(preview_png).convert("RGB")
        im.thumbnail((1280, 1280))
        im.save(folder / "ui" / "preview.png")
    (folder / "CREDITS.txt").write_text(credits, encoding="utf-8")
    info = dict(info, creato=time.strftime("%Y-%m-%d %H:%M:%S"))
    (folder / MARKER).write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    return folder
