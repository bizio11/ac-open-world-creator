"""Ricerca della cartella di Assetto Corsa e installazione della pista."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from pipeline.config import load_settings

from .pista import MARKER

AC_APPID_DIR = Path("steamapps") / "common" / "assettocorsa"


def _steam_libraries() -> list[Path]:
    libs: list[Path] = []
    try:
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for name in ("SteamPath", "InstallPath"):
                        try:
                            libs.append(Path(winreg.QueryValueEx(k, name)[0]))
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    more = []
    for root in libs:
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.exists():
            txt = vdf.read_text(encoding="utf-8", errors="replace")
            more += [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', txt)]
    seen, out = set(), []
    for p in libs + more:
        k = str(p).lower().rstrip("\\/")
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def find_assetto_corsa() -> Path | None:
    s = load_settings()
    cands = []
    if s.assetto_dir:
        cands.append(Path(s.assetto_dir))
    cands += [lib / AC_APPID_DIR for lib in _steam_libraries()]
    cands += [Path(r"C:\Program Files (x86)\Steam") / AC_APPID_DIR,
              Path(r"C:\Program Files\Steam") / AC_APPID_DIR]
    for d in "DEFGH":
        cands += [Path(f"{d}:\\SteamLibrary") / AC_APPID_DIR, Path(f"{d}:\\Steam") / AC_APPID_DIR]
    for c in cands:
        if (c / "content" / "tracks").is_dir():
            return c
    return None


def tracks_dir() -> Path | None:
    ac = find_assetto_corsa()
    return ac / "content" / "tracks" if ac else None


def check_destination(dest_tracks: Path, slug: str) -> dict:
    """Stato della destinazione: esiste già? è una pista creata da noi (quindi sovrascrivibile)?"""
    target = dest_tracks / slug
    exists = target.exists()
    ours = (target / MARKER).exists()
    return {"cartella": str(target), "esiste": exists, "nostra": ours,
            "valida": dest_tracks.is_dir()}


def install(src: Path, dest_tracks: Path, slug: str, overwrite: bool) -> Path:
    target = dest_tracks / slug
    if target.exists():
        if not (target / MARKER).exists():
            raise FileExistsError(f"In {dest_tracks} esiste già una pista '{slug}' non creata da questo "
                                  "programma: non la tocco. Scegli un altro nome.")
        if not overwrite:
            raise FileExistsError(f"Esiste già la pista '{slug}'. Conferma la sostituzione o scegli un altro nome.")
        # sostituzione sicura: copia accanto, poi scambia
        tmp = dest_tracks / f".{slug}.nuova"
        if tmp.exists():
            shutil.rmtree(tmp)
        shutil.copytree(src, tmp)
        old = dest_tracks / f".{slug}.vecchia"
        if old.exists():
            shutil.rmtree(old)
        try:
            target.rename(old)
        except PermissionError as e:
            # cartella in uso (di solito Assetto Corsa aperto con questa pista): la vecchia resta com'era
            shutil.rmtree(tmp, ignore_errors=True)
            raise PermissionError(f"La pista '{slug}' è in uso (Assetto Corsa o Content Manager aperti?): "
                                  "chiudili e riprova. La pista installata non è stata toccata.") from e
        tmp.rename(target)
        shutil.rmtree(old, ignore_errors=True)
        return target
    shutil.copytree(src, target)
    return target
