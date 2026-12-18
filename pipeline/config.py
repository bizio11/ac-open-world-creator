"""Percorsi del progetto e lettura di config.ini."""
from __future__ import annotations

import configparser
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"
OUTPUT_DIR = ROOT / "output"
USER_AGENT = "AC-open-world-creator/1.0 (+https://github.com/bizio11/ac-open-world-creator)"


@dataclass
class Settings:
    google_api_key: str = ""
    mapillary_token: str = ""
    assetto_dir: str = ""
    port: int = 8765
    controlla_aggiornamenti: bool = True


def load_settings(path: Path | None = None) -> Settings:
    path = path or ROOT / "config.ini"
    if not path.exists():
        path = ROOT / "config.example.ini"
    cp = configparser.ConfigParser()
    cp.read(path, encoding="utf-8")
    s = Settings()
    s.google_api_key = cp.get("google", "api_key", fallback="").strip()
    s.mapillary_token = cp.get("mapillary", "token", fallback="").strip()
    s.assetto_dir = cp.get("assetto", "cartella", fallback="").strip()
    s.controlla_aggiornamenti = cp.get("aggiornamenti", "controlla", fallback="si").strip().lower() not in (
        "no", "0", "false", "off")
    try:
        s.port = cp.getint("server", "porta", fallback=8765)
    except ValueError:
        s.port = 8765
    return s
