"""Lettura e scrittura del formato .kn5 di Assetto Corsa (versione 5).

Specifica ricavata dai progetti open source moppius/blender-assetto-corsa-tools (GPL-3.0),
gro-ove/actools (MS-PL) e RaduMC/kn5-converter, e verificata rileggendo byte per byte un kn5
reale installato (vedi docs/piano.md). Codice scritto da zero.

Layout (little-endian):
  "sc6969" | int32 versione (5; se > 5 segue un int32 extra)
  int32 n_texture  { int32 attiva, str nome, uint32 dimensione, byte[dimensione] }
  int32 n_materiali { str nome, str shader, uint8 blend, uint8 alphaTested, int32 depthMode,
                      uint32 n_prop { str nome, float A, float[2] B, float[3] C, float[4] D },
                      uint32 n_map { str nome, uint32 slot, str texture } }
  nodo radice (ricorsivo): int32 classe (1 dummy, 2 mesh, 3 skinned), str nome, uint32 n_figli, uint8 attivo
     dummy: float[16] matrice (convenzione a righe, traslazione negli elementi 12-14)
     mesh : uint8 castShadows, uint8 isVisible, uint8 isTransparent,
            uint32 n_vertici { float[3] pos, float[3] normale, float[2] uv, float[3] tangente },
            uint32 n_indici { uint16 }, uint32 materiale, uint32 layer, float lodIn, float lodOut,
            float[3] centro sfera, float raggio, uint8 isRenderable
  str = uint32 lunghezza + byte UTF-8
"""
from __future__ import annotations

import io
import struct
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

MAGIC = b"sc6969"
VERTEX_DTYPE = np.dtype([("pos", "<f4", 3), ("normal", "<f4", 3), ("uv", "<f4", 2), ("tangent", "<f4", 3)])
MAX_VERTICES = 65535


@dataclass
class Texture:
    name: str
    data: bytes
    active: bool = True


@dataclass
class Material:
    name: str
    shader: str = "ksPerPixel"
    # nome -> valore (float, o tupla di 2/3/4 per le proprietà vettoriali)
    props: dict = field(default_factory=dict)
    maps: dict = field(default_factory=dict)       # slot shader (es. txDiffuse) -> nome texture
    alpha_blend: int = 0
    alpha_tested: bool = False
    depth_mode: int = 0


@dataclass
class Node:
    name: str
    kind: int = 1                                   # 1 dummy, 2 mesh
    children: list["Node"] = field(default_factory=list)
    active: bool = True
    matrix: np.ndarray | None = None                # dummy: 4x4 a righe
    # mesh
    vertices: np.ndarray | None = None              # VERTEX_DTYPE
    indices: np.ndarray | None = None               # uint16
    material: int = 0
    cast_shadows: bool = True
    visible: bool = True
    transparent: bool = False
    renderable: bool = True
    layer: int = 0
    lod_in: float = 0.0
    lod_out: float = 0.0

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()


@dataclass
class Kn5:
    root: Node
    textures: list[Texture] = field(default_factory=list)
    materials: list[Material] = field(default_factory=list)
    version: int = 5

    def nodes(self):
        return list(self.root.walk())


# ---------------------------------------------------------------------------
# scrittura
# ---------------------------------------------------------------------------

def _str(f, s: str) -> None:
    b = s.encode("utf-8")
    f.write(struct.pack("<I", len(b)))
    f.write(b)


def _prop_values(v) -> tuple[float, tuple, tuple, tuple]:
    if isinstance(v, (int, float)):
        return float(v), (0.0, 0.0), (0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0)
    v = tuple(float(x) for x in v)
    a = (0.0, 0.0)
    c = (0.0, 0.0, 0.0)
    d = (0.0, 0.0, 0.0, 0.0)
    if len(v) == 2:
        a = v
    elif len(v) == 3:
        c = v
    elif len(v) == 4:
        d = v
    else:
        raise ValueError(f"proprietà con {len(v)} valori")
    return 0.0, a, c, d


def write(path: Path, kn5: Kn5) -> None:
    buf = io.BytesIO()
    f = buf
    f.write(MAGIC)
    f.write(struct.pack("<i", 5))
    f.write(struct.pack("<i", len(kn5.textures)))
    for t in kn5.textures:
        f.write(struct.pack("<i", 1 if t.active else 0))
        _str(f, t.name)
        f.write(struct.pack("<I", len(t.data)))
        f.write(t.data)
    f.write(struct.pack("<i", len(kn5.materials)))
    for m in kn5.materials:
        _str(f, m.name)
        _str(f, m.shader)
        f.write(struct.pack("<BBi", m.alpha_blend, 1 if m.alpha_tested else 0, m.depth_mode))
        f.write(struct.pack("<I", len(m.props)))
        for name, val in m.props.items():
            _str(f, name)
            a, b, c, d = _prop_values(val)
            f.write(struct.pack("<f2f3f4f", a, *b, *c, *d))
        f.write(struct.pack("<I", len(m.maps)))
        for slot, (name, tex) in enumerate(m.maps.items()):
            _str(f, name)
            f.write(struct.pack("<I", slot))
            _str(f, tex)
    _write_node(f, kn5.root)
    path.write_bytes(buf.getvalue())


def _write_node(f, n: Node) -> None:
    f.write(struct.pack("<i", n.kind))
    _str(f, n.name)
    f.write(struct.pack("<I", len(n.children)))
    f.write(struct.pack("<B", 1 if n.active else 0))
    if n.kind == 1:
        m = np.eye(4, dtype="<f4") if n.matrix is None else np.asarray(n.matrix, dtype="<f4")
        f.write(m.reshape(16).tobytes())
    elif n.kind == 2:
        v = np.ascontiguousarray(n.vertices, dtype=VERTEX_DTYPE)
        idx = np.ascontiguousarray(n.indices, dtype="<u2")
        if len(v) > MAX_VERTICES:
            raise ValueError(f"mesh {n.name}: {len(v)} vertici (massimo {MAX_VERTICES})")
        if idx.size and int(idx.max()) >= len(v):
            raise ValueError(f"mesh {n.name}: indice fuori intervallo")
        f.write(struct.pack("<BBB", n.cast_shadows, n.visible, n.transparent))
        f.write(struct.pack("<I", len(v)))
        f.write(v.tobytes())
        f.write(struct.pack("<I", idx.size))
        f.write(idx.tobytes())
        f.write(struct.pack("<II", n.material, n.layer))
        f.write(struct.pack("<ff", n.lod_in, n.lod_out))
        center, radius = bounding_sphere(v["pos"])
        f.write(struct.pack("<3ff", *center, radius))
        f.write(struct.pack("<B", 1 if n.renderable else 0))
    else:
        raise ValueError("solo nodi dummy (1) e mesh (2) sono supportati in scrittura")
    for c in n.children:
        _write_node(f, c)


def bounding_sphere(pos: np.ndarray) -> tuple[tuple[float, float, float], float]:
    if len(pos) == 0:
        return (0.0, 0.0, 0.0), 0.0
    lo, hi = pos.min(axis=0), pos.max(axis=0)
    c = (lo + hi) / 2
    r = float(np.sqrt(((pos - c) ** 2).sum(axis=1).max()))
    return (float(c[0]), float(c[1]), float(c[2])), r


# ---------------------------------------------------------------------------
# lettura (per verificare i file generati e studiare piste esistenti)
# ---------------------------------------------------------------------------

class _R:
    def __init__(self, f):
        self.f = f

    def i32(self):
        return struct.unpack("<i", self.f.read(4))[0]

    def u32(self):
        return struct.unpack("<I", self.f.read(4))[0]

    def u8(self):
        return self.f.read(1)[0]

    def f32(self, n=1):
        v = struct.unpack(f"<{n}f", self.f.read(4 * n))
        return v[0] if n == 1 else v

    def s(self):
        n = self.u32()
        return self.f.read(n).decode("utf-8", errors="replace")


def read(path: Path, load_textures: bool = False, load_meshes: bool = True) -> Kn5:
    with open(path, "rb") as fh:
        r = _R(fh)
        if fh.read(6) != MAGIC:
            raise ValueError("non è un file kn5")
        version = r.i32()
        if version > 5:
            r.i32()
        textures = []
        for _ in range(r.i32()):
            active = r.i32()
            name = r.s()
            size = r.u32()
            if load_textures:
                data = fh.read(size)
            else:
                fh.seek(size, 1)
                data = b""
            textures.append(Texture(name, data, bool(active)))
        materials = []
        for _ in range(r.i32()):
            m = Material(r.s(), r.s())
            m.alpha_blend = r.u8()
            m.alpha_tested = bool(r.u8())
            m.depth_mode = r.i32()
            for _ in range(r.u32()):
                name = r.s()
                vals = r.f32(10)
                m.props[name] = vals[0] if not any(vals[1:]) else vals
            for _ in range(r.u32()):
                name = r.s()
                r.u32()
                m.maps[name] = r.s()
            materials.append(m)
        root = _read_node(r, fh, load_meshes)
        if fh.read(1):
            raise ValueError("dati in eccesso alla fine del file")
    return Kn5(root, textures, materials, version)


def _read_node(r: _R, fh, load_meshes: bool) -> Node:
    kind = r.i32()
    n = Node(r.s(), kind)
    nchild = r.u32()
    n.active = bool(r.u8())
    if kind == 1:
        n.matrix = np.frombuffer(fh.read(64), dtype="<f4").reshape(4, 4).copy()
    elif kind == 2:
        n.cast_shadows, n.visible, n.transparent = (bool(b) for b in fh.read(3))
        nv = r.u32()
        if load_meshes:
            n.vertices = np.frombuffer(fh.read(nv * VERTEX_DTYPE.itemsize), dtype=VERTEX_DTYPE).copy()
        else:
            fh.seek(nv * VERTEX_DTYPE.itemsize, 1)
            n.vertices = np.zeros(0, dtype=VERTEX_DTYPE)
        ni = r.u32()
        if load_meshes:
            n.indices = np.frombuffer(fh.read(ni * 2), dtype="<u2").copy()
        else:
            fh.seek(ni * 2, 1)
            n.indices = np.zeros(0, dtype="<u2")
        n.material = r.u32()
        n.layer = r.u32()
        n.lod_in, n.lod_out = r.f32(2)
        r.f32(4)
        n.renderable = bool(r.u8())
    elif kind == 3:
        raise ValueError("mesh con scheletro (skinned) non supportate dal lettore")
    else:
        raise ValueError(f"classe di nodo sconosciuta: {kind}")
    for _ in range(nchild):
        n.children.append(_read_node(r, fh, load_meshes))
    return n
