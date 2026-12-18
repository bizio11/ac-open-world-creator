"""Avvio: `python -m app` (lo fa avvia.bat)."""
from __future__ import annotations

import logging
import socket
import threading
import webbrowser

import uvicorn

from pipeline.config import ROOT, load_settings


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


_crash_log = None


def main() -> None:
    settings = load_settings()
    url = f"http://127.0.0.1:{settings.port}/"
    if _port_in_use(settings.port):
        print(f"Il programma è già in esecuzione: apro {url}")
        webbrowser.open(url)
        return
    logdir = ROOT / "logs"
    logdir.mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(logdir / "app.log", encoding="utf-8"), logging.StreamHandler()])
    # se il programma si chiude di colpo (errore dentro una libreria compilata) il punto esatto finisce qui
    import faulthandler
    global _crash_log
    _crash_log = open(logdir / "arresti.log", "a", encoding="utf-8")
    faulthandler.enable(_crash_log, all_threads=True)
    # aggiornamento: i dati dell'editor già creati su questo PC (prima delle firme) si firmano una volta
    from pipeline import firma
    from pipeline.config import OUTPUT_DIR
    marker = ROOT / "cache" / ".firme_v1"
    if not marker.exists():
        firma.sign_existing(OUTPUT_DIR.glob("*/_debug.pkl"))
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("ok", encoding="ascii")
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"Interfaccia disponibile su {url}")
    uvicorn.run("app.server:app", host="127.0.0.1", port=settings.port, log_level="warning")


if __name__ == "__main__":
    main()
