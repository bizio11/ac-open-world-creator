"""Download HTTP con cache su disco, ripetizioni e avanzamento."""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable

import requests

from .config import CACHE_DIR, USER_AGENT

log = logging.getLogger(__name__)

ProgressFn = Callable[[float, str], None]


class DownloadError(RuntimeError):
    pass


class NotFoundError(DownloadError):
    """Il server risponde che la risorsa non esiste (HTTP 404): inutile riprovare."""


class RateLimitedError(DownloadError):
    """Il server chiede di rallentare (HTTP 429). Non si aggira cambiando server o insistendo:
    si aspetta quanto chiede (Retry-After) e, se non basta, ci si ferma.
    `definitivo`: il server chiede un'attesa troppo lunga, inutile riprovare adesso."""

    def __init__(self, msg: str, definitivo: bool = False):
        super().__init__(msg)
        self.definitivo = definitivo


# Attesa massima che accettiamo di fare per un Retry-After; oltre si rinuncia (la pipeline prosegue
# con le altre fonti o si ferma con un messaggio chiaro).
MAX_RETRY_AFTER_S = 120.0
# Attesa quando il server dice 429 senza indicare per quanto.
DEFAULT_RETRY_AFTER_S = 60.0


def retry_after_s(resp, default: float = DEFAULT_RETRY_AFTER_S) -> float:
    """Secondi da aspettare secondo l'intestazione Retry-After (numero o data HTTP)."""
    v = (resp.headers.get("Retry-After") or "").strip()
    if not v:
        return default
    try:
        return max(0.0, float(v))
    except ValueError:
        pass
    try:
        return max(0.0, parsedate_to_datetime(v).timestamp() - time.time())
    except (TypeError, ValueError):
        return default


def rispetta_limite(resp, what: str) -> None:
    """Da chiamare su ogni risposta: se è un 429 (o un 503 con Retry-After) aspetta il tempo chiesto
    dal server e poi solleva l'errore, così chi chiama riprova solo dopo l'attesa. Se il server chiede
    più di MAX_RETRY_AFTER_S solleva RateLimitedError senza aspettare."""
    if resp.status_code == 429 or (resp.status_code == 503 and resp.headers.get("Retry-After")):
        wait = retry_after_s(resp)
        if wait > MAX_RETRY_AFTER_S:
            raise RateLimitedError(f"{what}: il server chiede di riprovare fra {wait / 60:.0f} minuti",
                                   definitivo=True)
        log.warning("%s: il server chiede di rallentare, aspetto %.0f s", what, wait)
        time.sleep(wait)
        raise RateLimitedError(f"{what}: troppe richieste (HTTP {resp.status_code})")


class Intervallo:
    """Al massimo una richiesta ogni `secondi`, per tutto il programma (più thread compresi)."""

    def __init__(self, secondi: float):
        self.secondi = secondi
        self._lock = threading.Lock()
        self._ultimo = 0.0

    def __enter__(self):
        self._lock.acquire()
        attesa = self._ultimo + self.secondi - time.monotonic()
        if attesa > 0:
            time.sleep(attesa)
        return self

    def __exit__(self, *exc):
        self._ultimo = time.monotonic()
        self._lock.release()
        return False


def cache_path(*parts: str) -> Path:
    p = CACHE_DIR.joinpath(*parts)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def key_hash(text: str, n: int = 16) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:n]


def session() -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = USER_AGENT
    return s


def download(url: str, dest: Path, *, progress: ProgressFn | None = None,
             retries: int = 3, timeout: float = 120, method: str = "GET",
             data: dict | None = None, max_age_s: float | None = None,
             expect: Callable[[Path], bool] | None = None) -> Path:
    """Scarica `url` in `dest` (scrittura atomica). Se il file esiste ed è abbastanza recente
    non lo riscarica. `expect` controlla il contenuto (es. che sia davvero un GeoTIFF)."""
    if dest.exists() and dest.stat().st_size > 0:
        if max_age_s is None or time.time() - dest.stat().st_mtime < max_age_s:
            return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    last_err: Exception | None = None
    wait = 5.0
    for attempt in range(1, retries + 1):
        try:
            with session().request(method, url, data=data, stream=True, timeout=timeout) as r:
                if r.status_code == 404:
                    raise NotFoundError(f"risorsa inesistente (HTTP 404): {url}")
                rispetta_limite(r, url.split("/")[2])
                if r.status_code in (502, 503, 504):
                    raise DownloadError(f"server occupato (HTTP {r.status_code})")
                r.raise_for_status()
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                t_last = 0.0
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(chunk_size=1 << 20):
                        f.write(chunk)
                        done += len(chunk)
                        if progress and time.time() - t_last > 0.5:
                            t_last = time.time()
                            frac = done / total if total else 0.0
                            progress(frac, f"{done / 1e6:.0f} MB" + (f" di {total / 1e6:.0f} MB" if total else ""))
            if expect and not expect(tmp):
                raise DownloadError("contenuto inatteso dal server")
            tmp.replace(dest)
            if progress:
                progress(1.0, "completato")
            return dest
        except NotFoundError:
            tmp.unlink(missing_ok=True)
            raise
        except RateLimitedError as e:
            # l'attesa chiesta dal server è già stata fatta in rispetta_limite
            last_err = e
            tmp.unlink(missing_ok=True)
            if attempt == retries or e.definitivo:
                raise
            continue
        except Exception as e:  # noqa: BLE001 - ripetiamo su qualsiasi errore di rete
            last_err = e
            log.warning("Download fallito (%s/%s) %s: %s", attempt, retries, url, e)
            if tmp.exists():
                tmp.unlink(missing_ok=True)
            if attempt < retries:
                time.sleep(wait)
                wait *= 2
    raise DownloadError(f"impossibile scaricare {url}: {last_err}")


def is_tiff(p: Path) -> bool:
    with open(p, "rb") as f:
        head = f.read(4)
    return head in (b"II*\x00", b"MM\x00*")
