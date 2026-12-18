"""Settori e "riporto in strada" per Assetto Corsa con Custom Shaders Patch.

I tempi (3 settori e delta) li mostra Assetto Corsa stesso: i settori sono i portali AC_TIME_0/1/2
(mesh/oggetti.py). Nessuna app aggiuntiva: quella vecchia («Cronometro Open World») viene tolta.

Nella cartella della pista:
- extension/ow_riporto.lua: script della pista (sezione [SCRIPT_...] di ext_config.ini). Se l'auto del giocatore
  finisce a più di 25 m dal bordo della strada la rimette ferma sulla strada nel punto in cui era uscita.
  Per spostare l'auto CSP chiede il permesso nella pista: data/surfaces.ini ha [_SCRIPTING_PHYSICS]
  ALLOW_TRACK_SCRIPTS=1 e la fisica estesa (WAV_PITCH=extended-0 sulla prima superficie).

Senza CSP il file viene ignorato.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np

from mesh.strada import SHOULDER, STEP, DriveLine

OFF_ROAD_MAX = 25.0      # m oltre il bordo della strada prima di riportare l'auto
POINT_EVERY = 2          # un punto ogni 2 campioni (4 m)
MICRO_LEN = 350.0        # lunghezza indicativa di un microsettore (m)
OLD_APP = "ow_cronometro"   # app Lua installata dalle versioni precedenti, da togliere


def sectors(start: float, finish: float) -> tuple[list[float], list[int]]:
    """Confini dei microsettori (metri lungo il percorso, l'ultimo è l'arrivo) e quanti per ognuno dei 3 settori."""
    span = finish - start
    bounds, counts = [], []
    for j in range(3):
        a, b = start + span * j / 3, start + span * (j + 1) / 3
        m = int(np.clip(round((b - a) / MICRO_LEN), 3, 10))
        counts.append(m)
        bounds += [a + (b - a) * (k + 1) / m for k in range(m)]
    return bounds, counts


def _points(drive: DriveLine):
    idx = np.arange(0, len(drive.xy), POINT_EVERY)
    if idx[-1] != len(drive.xy) - 1:
        idx = np.r_[idx, len(drive.xy) - 1]
    s = idx * STEP
    xy, z = drive.xy[idx], drive.z[idx]
    hw = drive.width[idx] / 2 + SHOULDER
    if drive.closed:          # chiude l'anello con il primo punto ripetuto
        xy, z, hw = np.vstack([xy, xy[:1]]), np.r_[z, z[0]], np.r_[hw, hw[0]]
        s = np.r_[s, len(drive.xy) * STEP]
    # coordinate AC: X = est, Y = quota, Z = -nord
    return np.column_stack([xy[:, 0], z, -xy[:, 1]]), hw, s


def data_file(drive: DriveLine, start: float, finish: float, closed: bool) -> str:
    pts, hw, s = _points(drive)
    bounds, counts = sectors(start, finish)
    out = ["# AC open world creator: dati per l'app Cronometro Open World (non modificare)",
           f"anello {1 if closed else 0}", f"partenza {start:.2f}", f"arrivo {finish:.2f}",
           f"lunghezza {s[-1]:.2f}", "settori " + " ".join(str(c) for c in counts),
           "micro " + " ".join(f"{b:.2f}" for b in bounds), f"punti {len(pts)}"]
    out += [f"{p[0]:.2f} {p[2]:.2f} {d:.1f}" for p, d in zip(pts, s)]
    return "\n".join(out) + "\n"


def _lua_list(name: str, v) -> str:
    # numeri in una stringa letta all'avvio: niente limiti di costanti di LuaJIT anche su piste lunghe
    return f"local {name} = nums([[" + " ".join(f"{x:.2f}" for x in v) + "]])\n"


def reset_script(drive: DriveLine) -> str:
    pts, hw, _ = _points(drive)
    return ("-- AC open world creator: riporta in strada l'auto del giocatore se va a più di "
            f"{OFF_ROAD_MAX:.0f} m dal bordo della strada.\n"
            "-- Script della pista per Custom Shaders Patch (sezione [SCRIPT_...] in ext_config.ini).\n"
            + "local function nums(s) local t = {} for v in s:gmatch('%S+') do t[#t + 1] = tonumber(v) end "
              "return t end\n"
            + _lua_list("X", pts[:, 0]) + _lua_list("Y", pts[:, 1]) + _lua_list("Z", pts[:, 2])
            + _lua_list("W", hw) + f"local OFF_MAX = {OFF_ROAD_MAX:.1f}\n" + _RESET_LUA)


_RESET_LUA = r"""
local N = #X
local idx, full, cooldown = 1, 0, 0
local lastI, lastT = nil, 0
local warned = false

local function nearest(px, pz, from, to)
  local best, bi, bt = 1e18, from, 0
  for i = from, to - 1 do
    local ax, az = X[i], Z[i]
    local dx, dz = X[i + 1] - ax, Z[i + 1] - az
    local l2 = dx * dx + dz * dz
    local t = 0
    if l2 > 0 then t = math.max(0, math.min(1, ((px - ax) * dx + (pz - az) * dz) / l2)) end
    local qx, qz = ax + dx * t - px, az + dz * t - pz
    local d = qx * qx + qz * qz
    if d < best then best, bi, bt = d, i, t end
  end
  return math.sqrt(best), bi, bt
end

function script.update(dt)
  if sim.isReplayActive or sim.isPaused or car == nil or N < 2 then return end
  cooldown = math.max(0, cooldown - dt)
  local p = car.position
  local d, i, t
  full = full - dt
  if full <= 0 then
    d, i, t = nearest(p.x, p.z, 1, N)
    full = 1
  else
    d, i, t = nearest(p.x, p.z, math.max(1, idx - 40), math.min(N, idx + 40))
  end
  idx = i
  local hw = W[i] * (1 - t) + W[i + 1] * t
  local off = d - hw
  if off <= 0 then
    lastI, lastT = i, t
  elseif off > OFF_MAX and lastI ~= nil and cooldown == 0 then
    if not physics.allowed() then
      if not warned then
        ac.setMessage("Riporto in strada non disponibile", "Serve Custom Shaders Patch con la fisica estesa attiva.")
        warned = true
      end
      return
    end
    local a, u = lastI, lastT
    local x = X[a] + (X[a + 1] - X[a]) * u
    local y = Y[a] + (Y[a + 1] - Y[a]) * u
    local z = Z[a] + (Z[a + 1] - Z[a]) * u
    -- sempre rivolta nel verso di percorrenza della prova (dalla partenza verso l'arrivo).
    -- setCarPosition vuole il vettore opposto al muso (CSP stesso passa -cameraLook per guardare avanti)
    local ex, ez = X[a + 1] - X[a], Z[a + 1] - Z[a]
    physics.setCarPosition(0, vec3(x, y + 0.4, z), vec3(-ex, 0, -ez):normalize())
    physics.setCarVelocity(0, vec3(0, 0, 0))
    ac.setMessage("Riportato in strada", string.format("Eri a più di %d m dalla strada: riparti da dove sei uscito.", OFF_MAX))
    cooldown = 3
  end
end
"""


def write(folder: Path, drive: DriveLine, start: float, finish: float, closed: bool) -> None:
    """Scrive dati, script e permessi nella cartella della pista (ext_config.ini e surfaces.ini già scritti)."""
    ext = folder / "extension"
    ext.mkdir(parents=True, exist_ok=True)
    (ext / "ow_cronometro.txt").unlink(missing_ok=True)
    (ext / "ow_riporto.lua").write_text(reset_script(drive), encoding="utf-8")
    cfg = ext / "ext_config.ini"
    txt = cfg.read_text(encoding="utf-8") if cfg.exists() else ""
    if "ow_riporto.lua" not in txt:
        txt += "\n[SCRIPT_...]\n; riporta in strada l'auto uscita di oltre 25 m (AC open world creator)\nSCRIPT = ow_riporto.lua\n"
        cfg.write_text(txt, encoding="utf-8")


def remove_old_app(ac_root: Path) -> bool:
    """Toglie l'app «Cronometro Open World» installata dalle versioni precedenti (i tempi li dà già AC)."""
    target = ac_root / "apps" / "lua" / OLD_APP
    if (target / "ow_cronometro.lua").is_file():
        shutil.rmtree(target)
        return True
    return False
