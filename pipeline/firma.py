"""File pickle firmati.

Il programma salva alcuni dati intermedi in formato pickle (veloce e completo), ma aprire un pickle preparato
da altri può eseguire codice. Per questo ogni pickle scritto dal programma ha accanto una firma HMAC-SHA256
fatta con una chiave casuale che resta su questo PC (cache/.chiave_firma, mai pubblicata): si apre solo un
file firmato da questa installazione. Una cartella di output ricevuta da un altro utente non si apre
nell'editor; va rigenerata dalla richiesta (progetto.json), che è JSON e quindi sicura.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import pickle
from pathlib import Path

from .config import CACHE_DIR

KEY_FILE = CACHE_DIR / ".chiave_firma"


class FirmaNonValida(Exception):
    pass


def _key() -> bytes:
    if not KEY_FILE.exists():
        KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = KEY_FILE.with_suffix(".tmp")
        tmp.write_bytes(os.urandom(32))
        try:
            tmp.replace(KEY_FILE) if not KEY_FILE.exists() else tmp.unlink()
        except OSError:
            tmp.unlink(missing_ok=True)
    return KEY_FILE.read_bytes()


def _sig_path(path: Path) -> Path:
    return path.with_name(path.name + ".firma")


def _digest(data: bytes) -> str:
    return hmac.new(_key(), data, hashlib.sha256).hexdigest()


def dump(obj, path: Path) -> None:
    data = pickle.dumps(obj, protocol=pickle.HIGHEST_PROTOCOL)
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)
    _sig_path(path).write_text(_digest(data), encoding="ascii")


def load(path: Path):
    path = Path(path)
    data = path.read_bytes()
    sig = _sig_path(path)
    if not sig.exists() or not hmac.compare_digest(sig.read_text(encoding="ascii").strip(), _digest(data)):
        raise FirmaNonValida(f"{path.name}: file non creato da questa installazione del programma")
    return pickle.loads(data)  # noqa: S301 - firmato con la chiave locale


def sign_existing(paths) -> int:
    """Firma i pickle già presenti senza firma (solo all'aggiornamento: erano stati scritti da questo PC)."""
    n = 0
    for p in paths:
        p = Path(p)
        if p.is_file() and not _sig_path(p).exists():
            _sig_path(p).write_text(_digest(p.read_bytes()), encoding="ascii")
            n += 1
    return n
