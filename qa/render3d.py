"""Visualizzatore 3D del kn5 (OpenGL, fuori schermo) per controllare l'aspetto della pista come la si vede
dall'abitacolo: texture, sole, cielo e foschia. Non è il motore di AC (niente ombre né riflessi), ma
mostra subito forme, colori, proporzioni e difetti evidenti (facce mancanti, texture capovolte, ecc.).
"""
from __future__ import annotations

import io
from pathlib import Path

import numpy as np
from PIL import Image

from export import kn5

VS = """
#version 330
uniform mat4 mvp;
in vec3 in_pos; in vec3 in_nrm; in vec2 in_uv;
out vec3 v_nrm; out vec2 v_uv; out vec3 v_pos;
void main() { v_nrm = in_nrm; v_uv = in_uv; v_pos = in_pos; gl_Position = mvp * vec4(in_pos, 1.0); }
"""
FS = """
#version 330
uniform sampler2D tex; uniform vec3 sun; uniform vec3 eye; uniform float amb; uniform float dif;
uniform float alpha_test; uniform vec3 fog_col;
// ksMultilayer (formula letta dallo shader del gioco): diffuse(uv) * somma(dettaglio(XZ*mult) * maschera) * magic
uniform sampler2D mask; uniform sampler2D dR; uniform sampler2D dG; uniform sampler2D dB; uniform sampler2D dA;
uniform float multi; uniform vec4 mults; uniform vec2 multA2; uniform float magic;
// ksPerPixelMultiMap_NMDetail (letto dallo shader del gioco): colore * lerp(1, dettaglio(uv*mult), 1 - alfa)
uniform sampler2D det; uniform float use_det; uniform float det_mult;
in vec3 v_nrm; in vec2 v_uv; in vec3 v_pos; out vec4 f;
void main() {
  vec4 c = texture(tex, v_uv);
  if (multi > 0.5) {
    vec4 m = texture(mask, v_uv);
    vec2 w = v_pos.xz;
    vec4 det = texture(dR, w * mults.x) * m.r + texture(dG, w * mults.y) * m.g
             + texture(dB, w * mults.z) * m.b + texture(dA, w * multA2) * m.a;
    c = c * det * magic;
  }
  if (use_det > 0.5) {
    vec3 dt = texture(det, v_uv * det_mult).rgb;
    c.rgb = c.rgb * (1.0 + (1.0 - c.a) * (dt - 1.0));
    c.a = 1.0;
  }
  if (alpha_test > 0.0 && c.a < 0.5) discard;
  vec3 n = normalize(v_nrm);
  if (!gl_FrontFacing) n = -n;
  float l = amb * 1.25 + dif * 1.9 * max(dot(n, sun), 0.0);
  vec3 col = c.rgb * l;
  float d = length(v_pos - eye);
  float fg = 1.0 - exp(-d / 4500.0);
  col = mix(col, fog_col, fg);
  f = vec4(pow(col, vec3(1.0)), 1.0);
}
"""


def _texture_rgba(t: kn5.Texture) -> np.ndarray:
    im = Image.open(io.BytesIO(t.data))
    im.load()
    return np.asarray(im.convert("RGBA"))


class Scene:
    def __init__(self, k: kn5.Kn5, width: int = 1600, height: int = 900):
        import moderngl
        self.ctx = moderngl.create_standalone_context()
        self.w, self.h = width, height
        self.prog = self.ctx.program(vertex_shader=VS, fragment_shader=FS)
        self.tex = {}
        for t in k.textures:
            a = _texture_rgba(t)
            tx = self.ctx.texture((a.shape[1], a.shape[0]), 4, a.tobytes())
            tx.build_mipmaps()
            tx.anisotropy = 8.0
            tx.repeat_x = tx.repeat_y = True
            self.tex[t.name] = tx
        self.items = []
        for n in k.nodes():
            if n.kind != 2 or n.vertices is None or not len(n.indices):
                continue
            m = k.materials[n.material]
            v = n.vertices
            data = np.hstack([v["pos"], v["normal"], v["uv"]]).astype("f4")
            vbo = self.ctx.buffer(data.tobytes())
            ibo = self.ctx.buffer(n.indices.astype("u4").tobytes())
            vao = self.ctx.vertex_array(self.prog, [(vbo, "3f 3f 2f", "in_pos", "in_nrm", "in_uv")], ibo)
            at = 1.0 if ("AT" in m.shader or m.alpha_tested or m.props.get("ksAlphaRef", 0) > 0) else 0.0
            ml = None
            if m.shader.startswith("ksMultilayer"):
                def fl(v):
                    return float(v[0] if isinstance(v, tuple) else v)
                mA = m.props.get("multA", 0.0)
                mA = (mA[1], mA[2]) if isinstance(mA, tuple) and len(mA) > 3 else \
                    (tuple(mA) if isinstance(mA, tuple) else (mA, mA))
                ml = ([self.tex.get(m.maps.get(s)) for s in ("txMask", "txDetailR", "txDetailG", "txDetailB",
                                                             "txDetailA")],
                      (fl(m.props["multR"]), fl(m.props["multG"]), fl(m.props["multB"]), 0.0),
                      tuple(float(x) for x in mA), fl(m.props.get("magicMult", 1.0)))
            dm = None
            if "MultiMap" in m.shader and float(m.props.get("useDetail", 0.0)) > 0 and m.maps.get("txDetail"):
                dm = (self.tex.get(m.maps["txDetail"]), float(m.props.get("detailUVMultiplier", 1.0)))
            self.items.append((vao, self.tex.get(m.maps.get("txDiffuse")), float(m.props.get("ksAmbient", 0.4)),
                               float(m.props.get("ksDiffuse", 0.4)), at, ml, dm))
        self.fbo = self.ctx.simple_framebuffer((width, height), samples=4)
        self.out = self.ctx.simple_framebuffer((width, height))

    def render(self, eye, target, path: Path, fov_deg: float = 56.0, sun=(0.45, 0.75, 0.35)) -> None:
        import moderngl
        eye = np.asarray(eye, float)
        target = np.asarray(target, float)
        f = target - eye
        f /= np.linalg.norm(f)
        r = np.cross(f, [0, 1, 0])
        r /= np.linalg.norm(r)
        u = np.cross(r, f)
        view = np.eye(4)
        view[0, :3], view[1, :3], view[2, :3] = r, u, -f
        view[:3, 3] = -view[:3, :3] @ eye
        near, far = 0.3, 12000.0
        t = 1 / np.tan(np.radians(fov_deg) / 2)
        a = self.w / self.h
        proj = np.array([[t / a, 0, 0, 0], [0, t, 0, 0],
                         [0, 0, (far + near) / (near - far), 2 * far * near / (near - far)], [0, 0, -1, 0]])
        mvp = (proj @ view).T.astype("f4")
        s = np.asarray(sun, float)
        s /= np.linalg.norm(s)
        sky = (0.62, 0.74, 0.88)
        self.fbo.use()
        self.ctx.enable(moderngl.DEPTH_TEST)
        self.ctx.disable(moderngl.CULL_FACE)
        self.fbo.clear(*sky, 1.0)
        self.prog["mvp"].write(mvp.tobytes())
        self.prog["sun"].value = tuple(s)
        self.prog["eye"].value = tuple(eye)
        self.prog["fog_col"].value = (0.70, 0.76, 0.84)
        for vao, tx, amb, dif, at, ml, dm in self.items:
            if tx is None:
                continue
            tx.use(0)
            self.prog["tex"].value = 0
            self.prog["multi"].value = 1.0 if ml else 0.0
            if ml:
                for unit, (t, nm) in enumerate(zip(ml[0], ("mask", "dR", "dG", "dB", "dA")), start=1):
                    t.use(unit)
                    self.prog[nm].value = unit
                self.prog["mults"].value = ml[1]
                self.prog["multA2"].value = ml[2]
                self.prog["magic"].value = ml[3]
            self.prog["use_det"].value = 1.0 if dm and dm[0] is not None else 0.0
            if dm and dm[0] is not None:
                dm[0].use(6)
                self.prog["det"].value = 6
                self.prog["det_mult"].value = dm[1]
            self.prog["amb"].value = amb
            self.prog["dif"].value = dif
            self.prog["alpha_test"].value = at
            vao.render()
        self.ctx.copy_framebuffer(self.out, self.fbo)
        img = Image.frombytes("RGB", (self.w, self.h), self.out.read(components=3)).transpose(Image.FLIP_TOP_BOTTOM)
        # cielo più chiaro verso l'orizzonte (solo dove non c'è geometria)
        img.save(path)


def to_ac(p):
    p = np.asarray(p, float)
    return np.array([p[0], p[2], -p[1]])


def driver_views(kn5_path: Path, drive, out_dir: Path, prefix: str = "vista_guida",
                 fractions=(0.0, 0.35, 0.7, 0.95), eye_h: float = 1.15) -> list[Path]:
    """Immagini dalla posizione del pilota in alcuni punti del percorso, guardando avanti."""
    k = kn5.read(kn5_path, load_textures=True, load_meshes=True)
    sc = Scene(k)
    out = []
    n = len(drive.xy)
    for i, fr in enumerate(fractions):
        j = min(int(fr * (n - 1)) + 3, n - 1)
        ahead = min(j + 15, n - 1)
        p = np.r_[drive.xy[j], drive.z[j] + eye_h]
        q = np.r_[drive.xy[ahead], drive.z[ahead] + eye_h * 0.8]
        if np.allclose(p[:2], q[:2]):
            continue
        path = out_dir / f"{prefix}_{i + 1}.png"
        sc.render(to_ac(p), to_ac(q), path)
        out.append(path)
    return out
