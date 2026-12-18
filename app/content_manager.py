"""Collegamento con Content Manager (launcher di Assetto Corsa, https://acstuff.club/app/).

Content Manager registra il protocollo «acmanager:» in HKCU\\Software\\Classes\\acmanager (lo fa a ogni avvio, se
l'integrazione col registro è attiva). Con «acmanager://race/quick?preset=…&loadPreset=1» apre la pagina Quick Drive
con il preset indicato, senza far partire la sessione: qui il preset sceglie solo la modalità Practice e la pista,
l'auto resta quella scelta l'ultima volta dall'utente.

Riferimento: gro-ove/actools, AcManager/Tools/ArgumentsHandler.Race.cs (ProcessRaceQuick) e
AcManager/Pages/Drive/QuickDrive.xaml.cs (classe SaveableData).
"""
from __future__ import annotations

import json
import os
import re
import sys
from urllib.parse import quote

SLUG = re.compile(r"^[a-z0-9_]{1,64}$")
KEY = r"Software\Classes\acmanager\shell\open\command"


def installato() -> bool:
    """True se Content Manager ha registrato il protocollo acmanager: (cioè è stato avviato almeno una volta)."""
    if sys.platform != "win32":
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            cmd = winreg.QueryValue(k, None)
    except OSError:
        return False
    return bool(cmd and "%1" in cmd)


def preset(slug: str) -> dict:
    # stessi nomi dei campi di QuickDrive.SaveableData; valori come i predefiniti di Content Manager
    return {"Mode": "/Pages/Drive/QuickDrive_Practice.xaml", "TrackId": slug, "RealConditions": False,
            "Temperature": 24.0, "Time": 14 * 60 * 60, "TimeMultipler": 1, "wsf": 5, "wst": 5}


def url_quick_drive(slug: str) -> str:
    if not SLUG.match(slug):
        raise ValueError("Nome della pista non valido")
    p = json.dumps(preset(slug), separators=(",", ":"))
    return f"acmanager://race/quick?preset={quote(p, safe='')}&loadPreset=1"


def apri(slug: str) -> bool:
    """Apre Content Manager sulla pista. False se Content Manager non è registrato su questo PC."""
    url = url_quick_drive(slug)
    if not installato():
        return False
    os.startfile(url)  # noqa: S606 - solo il protocollo acmanager:, con parametri costruiti qui
    return True
