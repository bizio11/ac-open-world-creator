"""Facciate vere dalle foto stradali (Mapillary): ogni muro delle case vicine alla strada viene cercato
nelle foto scattate davanti, proiettato nella foto con la posizione e l'orientamento della macchina
fotografica e «raddrizzato» in un rettangolo di texture. Se nessuna foto lo inquadra bene, il muro resta
quello disegnato dal programma.

Geometria (convenzioni OpenSfM, usate da Mapillary):
- mondo: x est, y nord, z alto (le nostre coordinate locali); camera: x destra, y giù, z avanti;
- X_camera = R · (X_mondo − C), con R dal vettore asse-angolo `computed_rotation`;
- punto normalizzato (x/z, y/z), distorsione radiale (1 + k1·r² + k2·r⁴), pixel = focale · lato maggiore ·
  punto + centro dell'immagine.
Se la rotazione manca o non è coerente con la bussola (`computed_compass_angle`) si usa la bussola con la
macchina in bolla. L'altezza della macchina non è affidabile in Mapillary: si prende il terreno sotto la
foto più 1,7 m (a piedi) o 2,1 m (in auto).

Scelta della foto per un muro: macchina davanti al muro (tra 4 e 30 m), angolo con la perpendicolare al
muro sotto 55°, muro intero dentro l'inquadratura, almeno 60 pixel di altezza; vince la foto con più pixel
per metro, frontale e recente.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
from scipy.ndimage import map_coordinates
from scipy.spatial import cKDTree

log = logging.getLogger(__name__)

PX_PER_M = 48           # risoluzione delle facciate raddrizzate
MAX_PATCH = 512         # lato massimo di un muro nella texture
PAGE = 2048             # lato di una pagina di texture (atlante)
MAX_WALLS = 900         # muri al massimo con la foto (peso della pista)
MAX_IMAGES = 400        # foto scaricate al massimo per pista
MIN_DIST, MAX_DIST = 4.0, 30.0
MAX_ANGLE = 55.0
MIN_PX = 60.0


def rotation_matrix(rv: np.ndarray) -> np.ndarray:
    """Rodrigues: vettore asse-angolo -> matrice di rotazione."""
    th = float(np.linalg.norm(rv))
    if th < 1e-12:
        return np.eye(3)
    k = rv / th
    K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
    return np.eye(3) + np.sin(th) * K + (1 - np.cos(th)) * K @ K


def compass_matrix(heading_deg: float) -> np.ndarray:
    """Macchina in bolla che guarda verso `heading` (gradi da nord, orario)."""
    h = np.radians(heading_deg)
    fwd = np.array([np.sin(h), np.cos(h), 0.0])
    right = np.array([np.cos(h), -np.sin(h), 0.0])
    down = np.array([0.0, 0.0, -1.0])
    return np.vstack([right, down, fwd])


def _heading(R: np.ndarray) -> float:
    f = R[2]
    return float(np.degrees(np.arctan2(f[0], f[1])) % 360)


@dataclass
class Camera:
    id: str
    C: np.ndarray            # posizione (x, y, z) locale
    R: np.ndarray
    focal: float
    k1: float
    k2: float
    w: int                   # dimensioni dell'immagine usata (anteprima larga 2048)
    h: int
    captured_at: int
    foto: object = None

    def project(self, P: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Pixel (col, riga) e profondità dei punti P (n, 3)."""
        X = (np.asarray(P, float) - self.C) @ self.R.T
        z = X[:, 2]
        zs = np.where(np.abs(z) < 1e-6, 1e-6, z)
        x, y = X[:, 0] / zs, X[:, 1] / zs
        r2 = x * x + y * y
        d = 1 + self.k1 * r2 + self.k2 * r2 * r2
        S = self.focal * max(self.w, self.h)
        u = S * x * d + self.w / 2.0
        v = S * y * d + self.h / 2.0
        return np.column_stack([u, v]), z


def make_camera(f, frame, ground) -> Camera | None:
    """Camera locale da una foto Mapillary (vedi pipeline/fonti/mapillary.py)."""
    xy = frame.lonlat_array_to_local(np.array([f.lonlat], float))[0]
    zg = float(ground.height_at(xy[None])[0])
    if not np.isfinite(zg):
        return None
    hcam = 1.7 if f.on_foot else 2.1
    R = None
    if f.rotation is not None:
        R = rotation_matrix(f.rotation)
        if f.compass is not None:
            dh = abs((_heading(R) - f.compass + 180) % 360 - 180)
            if dh > 20 or abs(R[2, 2]) > 0.5:       # rotazione incoerente o macchina molto inclinata
                R = None
    if R is None:
        if f.compass is None:
            return None
        R = compass_matrix(f.compass)
    w = 2048
    h = int(round(2048 * f.height / max(f.width, 1)))
    return Camera(f.id, np.array([xy[0], xy[1], zg + hcam]), R, f.focal, f.k1, f.k2, w, h,
                  f.captured_at, f)


@dataclass
class _Patch:
    page: int
    x: int
    y: int
    w: int
    h: int


@dataclass
class FotoFacciate:
    """Fornisce le facciate fotografiche ai muri delle case (mesh/edifici.py, `foto=`)."""
    cameras: list[Camera]
    load_image: object                       # funzione Foto -> immagine RGB (o None)
    pages: list[np.ndarray] = field(default_factory=list)
    walls: int = 0
    used_images: set = field(default_factory=set)
    _cache: dict = field(default_factory=dict)
    _shelf: list = field(default_factory=lambda: [0, 0, 0])   # x, y, altezza riga corrente

    def __post_init__(self):
        self._tree = cKDTree(np.array([c.C[:2] for c in self.cameras])) if self.cameras else None

    # ---------------------------------------------------------------- scelta della foto
    def _best(self, a, b, z0, z1):
        if self._tree is None:
            return None
        a, b = np.asarray(a, float), np.asarray(b, float)
        L = float(np.hypot(*(b - a)))
        d = (b - a) / L
        out = np.array([d[1], -d[0]])
        mid = (a + b) / 2
        grid_s = np.linspace(0, 1, 5)
        grid_z = np.linspace(z0, z1, 4)
        P = np.array([[*(a + (b - a) * s), z] for s in grid_s for z in grid_z])
        best, best_score = None, 0.0
        for i in self._tree.query_ball_point(mid, MAX_DIST):
            c = self.cameras[i]
            v = c.C[:2] - mid
            dist = float(np.hypot(*v))
            if dist < MIN_DIST or float(v @ out) < 1.5:
                continue
            ang = np.degrees(np.arccos(np.clip(float(v @ out) / dist, -1, 1)))
            if ang > MAX_ANGLE:
                continue
            if c.id not in self.used_images and len(self.used_images) >= MAX_IMAGES:
                continue
            uv, depth = c.project(P)
            if (depth < 0.5).any():
                continue
            m = 0.02
            if (uv[:, 0] < m * c.w).any() or (uv[:, 0] > (1 - m) * c.w).any() or \
               (uv[:, 1] < m * c.h).any() or (uv[:, 1] > (1 - m) * c.h).any():
                continue
            hpx = float(np.median(np.abs(uv[3::4, 1] - uv[0::4, 1])))
            if hpx < MIN_PX:
                continue
            score = hpx / max(z1 - z0, 1.0) * np.cos(np.radians(ang)) * (1 + c.captured_at / 1e14)
            if score > best_score:
                best, best_score = c, score
        return best

    # ---------------------------------------------------------------- atlante
    def _alloc(self, w: int, h: int) -> _Patch:
        x, y, rowh = self._shelf
        if not self.pages:
            self.pages.append(np.full((PAGE, PAGE, 3), 128, np.uint8))
        if x + w > PAGE:
            x, y, rowh = 0, y + rowh, 0
        if y + h > PAGE:
            self.pages.append(np.full((PAGE, PAGE, 3), 128, np.uint8))
            x, y, rowh = 0, 0, 0
        self._shelf = [x + w, y, max(rowh, h)]
        return _Patch(len(self.pages) - 1, x, y, w, h)

    def _image(self, c: Camera):
        if c.id not in self._cache:
            img = self.load_image(c.foto)
            if img is not None and (img.shape[1] != c.w):
                c.h = int(round(c.w * img.shape[0] / img.shape[1]))
            self._cache[c.id] = img
        return self._cache[c.id]

    # ---------------------------------------------------------------- interfaccia per edifici.py
    def wall(self, a, b, z0: float, z1: float):
        """(materiale, (u0, v0, u1, v1)) per il muro da a a b fra le quote z0 e z1, oppure None."""
        if self.walls >= MAX_WALLS:
            return None
        L = float(np.hypot(*(np.asarray(b) - np.asarray(a))))
        if L < 3.0 or z1 - z0 < 2.0:
            return None
        c = self._best(a, b, z0, z1)
        if c is None:
            return None
        img = self._image(c)
        if img is None:
            return None
        self.used_images.add(c.id)
        W = int(np.clip(round(L * PX_PER_M), 16, MAX_PATCH))
        H = int(np.clip(round((z1 - z0) * PX_PER_M), 16, MAX_PATCH))
        s = (np.arange(W) + 0.5) / W
        z = z1 - (np.arange(H) + 0.5) / H * (z1 - z0)
        S, Z = np.meshgrid(s, z)
        a3, b3 = np.asarray(a, float), np.asarray(b, float)
        P = np.column_stack([(a3[0] + (b3[0] - a3[0]) * S).ravel(), (a3[1] + (b3[1] - a3[1]) * S).ravel(),
                             Z.ravel()])
        uv, _ = c.project(P)
        sc = img.shape[1] / c.w
        rows, cols = uv[:, 1] * sc - 0.5, uv[:, 0] * sc - 0.5
        patch = np.empty((H, W, 3), np.uint8)
        for ch in range(3):
            patch[..., ch] = np.clip(map_coordinates(img[..., ch].astype(np.float32), [rows, cols], order=1,
                                                     mode="nearest"), 0, 255).reshape(H, W)
        pt = self._alloc(W, H)
        self.pages[pt.page][pt.y:pt.y + H, pt.x:pt.x + W] = patch
        self.walls += 1
        eps = 0.5 / PAGE
        return (f"foto_facciata_{pt.page}",
                (pt.x / PAGE + eps, pt.y / PAGE + eps, (pt.x + W) / PAGE - eps, (pt.y + H) / PAGE - eps))

    def textures(self) -> dict[str, np.ndarray]:
        """Texture delle pagine dell'atlante (RGBA), da passare a export/pista.py."""
        out = {}
        for i, pg in enumerate(self.pages):
            a = np.concatenate([pg, np.full(pg.shape[:2] + (1,), 255, np.uint8)], axis=2)
            out[f"foto_facciata_{i}.dds"] = a
        return out
