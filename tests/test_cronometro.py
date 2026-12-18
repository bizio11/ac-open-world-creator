"""Settori, microsettori e riporto in strada (file per CSP nella cartella della pista)."""
import numpy as np

from export import cronometro
from mesh.oggetti import build_layout
from mesh.strada import DriveLine


def _drive(closed=False, n=1500):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False) if closed else np.linspace(0, 1, n)
    xy = np.column_stack([np.cos(t) * 477, np.sin(t) * 477]) if closed else np.column_stack([t * 2998, t * 0])
    d = DriveLine(xy, closed)
    d.z = np.linspace(100, 160, n)
    d.tangent = np.gradient(xy, axis=0)
    d.tangent /= np.linalg.norm(d.tangent, axis=1)[:, None]
    d.width = np.full(n, 6.0)
    return d


def test_sectors_split_in_three():
    b, c = cronometro.sectors(50.0, 3050.0)
    assert len(c) == 3 and sum(c) == len(b) and all(3 <= x <= 10 for x in c)
    assert abs(b[-1] - 3050.0) < 1e-9 and abs(b[c[0] - 1] - 1050.0) < 1e-9 and np.all(np.diff(b) > 0)


def test_point_to_point_has_sector_gates():
    lay = build_layout(_drive(), point_to_point=True)
    names = {o.name for o in lay.objects}
    assert {"AC_TIME_0_L", "AC_TIME_1_L", "AC_TIME_2_R", "AC_AB_FINISH_R"} <= names


def test_files_written(tmp_path):
    d = _drive(closed=True)
    (tmp_path / "extension").mkdir()
    (tmp_path / "extension" / "ext_config.ini").write_text("[ABOUT]\n", encoding="utf-8")
    cronometro.write(tmp_path, d, 0.0, len(d.xy) * 2.0, True)
    cronometro.write(tmp_path, d, 0.0, len(d.xy) * 2.0, True)          # una sola sezione anche se ripetuto
    cfg = (tmp_path / "extension" / "ext_config.ini").read_text(encoding="utf-8")
    assert cfg.count("SCRIPT = ow_riporto.lua") == 1 and "[SCRIPT_...]" in cfg
    assert not (tmp_path / "extension" / "ow_cronometro.txt").exists()
    txt = cronometro.data_file(d, 0.0, len(d.xy) * 2.0, True).splitlines()
    head = dict(line.split(" ", 1) for line in txt[1:8])
    assert head["anello"] == "1" and int(head["punti"]) == len(txt) - 8
    first, lastp = txt[8].split(), txt[-1].split()
    assert first[:2] == lastp[:2] and float(lastp[2]) == len(d.xy) * 2.0      # anello chiuso
    lua = (tmp_path / "extension" / "ow_riporto.lua").read_text(encoding="utf-8")
    assert "vec3(-ex, 0, -ez)" in lua and "local OFF_MAX = 25.0" in lua and lua.count("local X = nums([[") == 1


def test_old_app_removed(tmp_path):
    app = tmp_path / "apps" / "lua" / "ow_cronometro"
    app.mkdir(parents=True)
    (app / "ow_cronometro.lua").write_text("--", encoding="utf-8")
    assert cronometro.remove_old_app(tmp_path) and not app.exists()
    assert not cronometro.remove_old_app(tmp_path)
