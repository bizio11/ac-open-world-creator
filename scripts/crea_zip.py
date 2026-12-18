"""Crea lo zip da distribuire: i file del repository (git archive, senza quelli marcati export-ignore).

    python scripts/crea_zip.py v1.0.0      ->  dist/AC_open_world_creator-1.0.0.zip

Lo zip contiene la cartella «AC open world creator»: chi lo scarica la estrae e lancia installa.bat.
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(tag: str) -> Path:
    from app import __version__
    ver = tag.lstrip("v")
    if ver != __version__:
        raise SystemExit(f"Il tag {tag} non coincide con app.__version__ = {__version__}")
    out = ROOT / "dist" / f"AC_open_world_creator-{ver}.zip"
    out.parent.mkdir(exist_ok=True)
    subprocess.run(["git", "archive", "--format=zip", "--prefix=AC open world creator/", "-o", str(out), "HEAD"],
                   cwd=ROOT, check=True)
    with zipfile.ZipFile(out) as z:
        nomi = z.namelist()
    vietati = [n for n in nomi if any(x in n for x in ("config.ini", "/cache/", "/output/", "/.venv/", "/tools/"))
               and not n.endswith("config.example.ini")]
    if vietati:
        raise SystemExit(f"Nello zip ci sono file che non devono esserci: {vietati[:5]}")
    h = hashlib.sha256(out.read_bytes()).hexdigest()
    (out.with_suffix(".zip.sha256")).write_text(f"{h}  {out.name}\n", encoding="ascii")
    print(out, f"{out.stat().st_size / 1e6:.1f} MB", len(nomi), "file", h)
    return out


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    main(sys.argv[1] if len(sys.argv) > 1 else "v0.0.0")
