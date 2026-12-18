"""Lavori in background con fasi, avanzamento, stima dei tempi e log."""
from __future__ import annotations

import logging
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from typing import Callable

log = logging.getLogger(__name__)


class Cancelled(Exception):
    pass


@dataclass
class Phase:
    key: str
    label: str
    weight: float = 1.0
    state: str = "attesa"   # attesa | in_corso | fatto | saltato | errore


@dataclass
class Job:
    kind: str
    phases: list[Phase]
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    state: str = "in_coda"  # in_coda | in_corso | completato | errore | annullato
    message: str = ""
    error: str = ""
    result: dict = field(default_factory=dict)
    started: float = 0.0
    finished: float = 0.0
    _phase: int = -1
    _frac: float = 0.0
    _log: list[str] = field(default_factory=list)
    _cancel: bool = False
    _lock: threading.Lock = field(default_factory=threading.Lock)

    # -- usati dalla pipeline ---------------------------------------------
    def log(self, msg: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        with self._lock:
            self._log.append(f"{stamp}  {msg}")
            if len(self._log) > 2000:
                del self._log[:500]
        log.info("[%s] %s", self.id, msg)

    def check_cancel(self) -> None:
        if self._cancel:
            raise Cancelled()

    def begin(self, key: str) -> Callable[[float, str], None]:
        """Entra nella fase `key` e restituisce la funzione di avanzamento (frazione, messaggio)."""
        self.check_cancel()
        with self._lock:
            idx = next(i for i, p in enumerate(self.phases) if p.key == key)
            for p in self.phases:
                if p.state == "in_corso":
                    p.state = "fatto"
            self._phase = idx
            self._frac = 0.0
            self.phases[idx].state = "in_corso"
            self.message = self.phases[idx].label
        self.log(f"Fase: {self.phases[idx].label}")

        def progress(frac: float, msg: str = "") -> None:
            self.check_cancel()
            with self._lock:
                self._frac = max(0.0, min(1.0, float(frac)))
                if msg:
                    self.message = msg
        return progress

    def skip(self, key: str) -> None:
        for p in self.phases:
            if p.key == key and p.state == "attesa":
                p.state = "saltato"

    # -- stato ------------------------------------------------------------
    def overall(self) -> float:
        total = sum(p.weight for p in self.phases if p.state != "saltato") or 1.0
        done = sum(p.weight for p in self.phases if p.state == "fatto")
        if 0 <= self._phase < len(self.phases) and self.phases[self._phase].state == "in_corso":
            done += self.phases[self._phase].weight * self._frac
        return min(1.0, done / total)

    def eta_s(self) -> float | None:
        if self.state != "in_corso":
            return None
        el = time.time() - self.started
        f = self.overall()
        if f < 0.03 or el < 3:
            return None
        return max(0.0, el / f - el)

    def to_dict(self, log_from: int = 0) -> dict:
        with self._lock:
            return {
                "id": self.id, "tipo": self.kind, "stato": self.state, "messaggio": self.message,
                "errore": self.error, "progresso": round(self.overall(), 4), "eta_s": self.eta_s(),
                "trascorso_s": (self.finished or time.time()) - self.started if self.started else 0,
                "fasi": [{"key": p.key, "label": p.label, "stato": p.state} for p in self.phases],
                "log": self._log[log_from:], "log_totale": len(self._log), "risultato": self.result,
            }


class JobManager:
    def __init__(self):
        self.jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def start(self, job: Job, fn: Callable[[Job], dict | None]) -> Job:
        with self._lock:
            self.jobs[job.id] = job

        def run():
            job.state = "in_corso"
            job.started = time.time()
            try:
                res = fn(job)
                if res:
                    job.result.update(res)
                for p in job.phases:
                    if p.state in ("in_corso", "attesa"):
                        p.state = "fatto" if p.state == "in_corso" else "saltato"
                job.state = "completato"
                job.message = "Completato"
                job.log(f"Completato in {time.time() - job.started:.0f} s")
            except Cancelled:
                job.state = "annullato"
                job.message = "Annullato"
                job.log("Annullato dall'utente")
            except Exception as e:  # noqa: BLE001 - l'errore va mostrato all'utente
                job.state = "errore"
                job.error = str(e) or e.__class__.__name__
                job.message = "Errore"
                for p in job.phases:
                    if p.state == "in_corso":
                        p.state = "errore"
                job.log("ERRORE: " + job.error)
                job.log(traceback.format_exc())
            finally:
                job.finished = time.time()

        threading.Thread(target=run, name=f"job-{job.id}", daemon=True).start()
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def cancel(self, job_id: str) -> bool:
        j = self.jobs.get(job_id)
        if j and j.state in ("in_coda", "in_corso"):
            j._cancel = True
            return True
        return False

    def running(self, kind: str) -> Job | None:
        for j in self.jobs.values():
            if j.kind == kind and j.state in ("in_coda", "in_corso"):
                return j
        return None
