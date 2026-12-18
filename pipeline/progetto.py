"""Richiesta dell'utente e nomi validi per Assetto Corsa."""
from __future__ import annotations

import re

import numpy as np
import unicodedata
from dataclasses import asdict, dataclass, field

TERRENO = ("veloce", "normale", "massimo")
EDIFICI = ("nessuno", "base", "normale", "massimo")
ALLARGA = (0.0, 1.0, 2.0)


def slugify(name: str, max_len: int = 32) -> str:
    """Nome cartella per AC: minuscole latine, cifre e '_', massimo 32 caratteri."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    s = s[:max_len].strip("_")
    return s or "pista"


# limiti di buon senso (memoria e tempi: oltre, la costruzione dura ore e satura il PC)
ITALIA = (6.5, 35.3, 18.6, 47.2)      # lon_min, lat_min, lon_max, lat_max (Italia con le isole)
MAX_POINTS = 500
MAX_ROUTE_SPAN_KM = 40.0
MAX_AREA_KM2 = 25.0


@dataclass
class Richiesta:
    nome: str = "Pista"
    modalita: str = "percorso"           # percorso | area
    punti: list[list[float]] = field(default_factory=list)     # [[lat, lon], ...]
    nodi: list[int] = field(default_factory=list)              # nodi OSM dei tratti scelti, in ordine
    poligono: list[list[float]] = field(default_factory=list)  # [[lat, lon], ...]
    anello: bool = False
    sterrate: bool = False
    terreno: str = "normale"
    edifici: str = "normale"
    alberi: bool = True
    allarga: float = 0.0                 # metri in più di asfalto su ogni strada (0, 1 o 2)
    ortofoto: bool = True                # colore del terreno dalle ortofoto aperte, dove ci sono
    installa: bool = True
    destinazione: str = ""               # cartella content\tracks (vuota = trovata da sola)
    sovrascrivi: bool = False
    # modifiche fatte nell'editor del tracciato (metri lungo il percorso dalla partenza)
    correzioni: list[dict] = field(default_factory=list)       # [{"s": m, "dz": m}] quota della strada
    ponti_manuali: list[dict] = field(default_factory=list)    # [{"da": m, "a": m}] ponti voluti dall'utente
    senza_ponte: list[dict] = field(default_factory=list)      # [{"da": m, "a": m}] ponti OSM da togliere
    laterali_aperte: list[list[float]] = field(default_factory=list)   # [[lat, lon]] imbocchi senza barriere
    barriere_tolte: list[list[float]] = field(default_factory=list)    # [[lat, lon]] centro delle file tolte
    barriere_aggiunte: list[list[float]] = field(default_factory=list)  # [[lat_a, lon_a, lat_b, lon_b]]

    def validate(self) -> None:
        # livello minimo deciso dall'utente (29/11/2026): ogni pista almeno come la Mussomeli della tappa 5,
        # cioè terreno Normale, edifici completi, alberi e foto aerea. Le scelte più basse (anche da pagine
        # vecchie) vengono alzate, non rifiutate.
        if self.terreno == "veloce":
            self.terreno = "normale"
        if self.edifici in ("nessuno", "base"):
            self.edifici = "normale"
        self.alberi = True
        self.ortofoto = True
        if self.modalita not in ("percorso", "area"):
            raise ValueError("Modalità non valida")
        if self.terreno not in TERRENO:
            raise ValueError("Dettaglio terreno non valido")
        if self.edifici not in EDIFICI:
            raise ValueError("Dettaglio edifici non valido")
        self.allarga = float(self.allarga or 0)
        if self.allarga not in ALLARGA:
            raise ValueError("Larghezza strade non valida")
        self.correzioni = [{"s": float(c["s"]), "dz": float(np.clip(float(c["dz"]), -15.0, 15.0))}
                           for c in self.correzioni or [] if "s" in c and "dz" in c]
        for name in ("ponti_manuali", "senza_ponte"):
            setattr(self, name, [{"da": float(min(c["da"], c["a"])), "a": float(max(c["da"], c["a"]))}
                                 for c in getattr(self, name) or [] if "da" in c and "a" in c])
        self.laterali_aperte = [[float(q[0]), float(q[1])] for q in self.laterali_aperte or [] if len(q) == 2]
        self.barriere_tolte = [[float(q[0]), float(q[1])] for q in self.barriere_tolte or [] if len(q) == 2]
        self.barriere_aggiunte = [[float(v) for v in q] for q in self.barriere_aggiunte or [] if len(q) == 4]
        if self.modalita == "percorso" and len(self.punti) < 2:
            raise ValueError("Scegli almeno un tratto di strada sulla mappa")
        if self.modalita == "area" and len(self.poligono) < 3:
            raise ValueError("Disegna un'area sulla mappa")
        if not self.nome.strip():
            raise ValueError("Dai un nome alla pista")
        self.nome = self.nome.strip()[:60]
        pts = self.punti if self.modalita == "percorso" else self.poligono
        if len(pts) > MAX_POINTS:
            raise ValueError(f"Troppi punti (massimo {MAX_POINTS})")
        try:
            pts = [[float(p[0]), float(p[1])] for p in pts]
        except (TypeError, ValueError, IndexError) as e:
            raise ValueError("Coordinate non valide") from e
        if not all(ITALIA[1] <= la <= ITALIA[3] and ITALIA[0] <= lo <= ITALIA[2] for la, lo in pts):
            raise ValueError("La zona deve essere in Italia (le fonti dei dati coprono solo l'Italia)")
        lo0, la0, lo1, la1 = bbox_of(pts)
        km_x = (lo1 - lo0) * 111.32 * np.cos(np.radians((la0 + la1) / 2))
        km_y = (la1 - la0) * 110.57
        if self.modalita == "percorso" and np.hypot(km_x, km_y) > MAX_ROUTE_SPAN_KM:
            raise ValueError(f"Percorso troppo esteso: i punti devono stare entro {MAX_ROUTE_SPAN_KM:.0f} km")
        if self.modalita == "area" and km_x * km_y > MAX_AREA_KM2:
            raise ValueError(f"Area troppo grande (massimo {MAX_AREA_KM2:.0f} km²)")
        if self.modalita == "percorso":
            self.punti = pts
        else:
            self.poligono = pts
        self.nodi = [int(n) for n in self.nodi or []][:20000]

    @property
    def slug(self) -> str:
        return slugify(self.nome)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Richiesta":
        fields = cls.__dataclass_fields__
        return cls(**{k: v for k, v in d.items() if k in fields})


def bbox_of(latlon: list[list[float]], margin_deg: float = 0.0) -> tuple[float, float, float, float]:
    lats = [p[0] for p in latlon]
    lons = [p[1] for p in latlon]
    return (min(lons) - margin_deg, min(lats) - margin_deg, max(lons) + margin_deg, max(lats) + margin_deg)


def expand_bbox_m(bbox, meters: float) -> tuple[float, float, float, float]:
    import math
    lat = (bbox[1] + bbox[3]) / 2
    dlat = meters / 111_320.0
    dlon = meters / (111_320.0 * max(0.2, math.cos(math.radians(lat))))
    return (bbox[0] - dlon, bbox[1] - dlat, bbox[2] + dlon, bbox[3] + dlat)
