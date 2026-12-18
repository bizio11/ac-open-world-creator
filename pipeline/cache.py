"""Download HTTP con cache su disco, ripetizioni e avanzamento."""
from __future__ import annotations

import hashlib
import logging
import time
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
                if r.status_code in (429, 502, 503, 504):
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
