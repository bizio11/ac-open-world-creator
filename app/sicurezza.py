"""Protezioni del server locale.

Il programma ascolta solo su 127.0.0.1, ma una pagina web qualunque aperta nello stesso browser può provare
a chiamarlo. Due attacchi da bloccare:
- DNS rebinding: un dominio esterno che punta a 127.0.0.1 diventerebbe «stessa origine» e potrebbe usare
  tutte le API (creare piste, scrivere in una cartella scelta da lui). Difesa: si accettano solo richieste
  con Host = 127.0.0.1 o localhost sulla porta del programma.
- Richieste da altri siti (CSRF): le API che cambiano qualcosa accettano solo JSON e solo da pagine del
  programma stesso (intestazione Origin assente o uguale alla nostra).
In più le intestazioni di sicurezza standard (niente incorporamento in altri siti, niente sniffing dei tipi,
Content-Security-Policy: gli script vengono solo dal programma).
"""
from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import PlainTextResponse

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

# la mappa base viene dai server di tile (OSM e fonti delle ortofoto) e Google Maps solo se c'è la chiave
CSP = ("default-src 'self'; "
       "script-src 'self' https://maps.googleapis.com https://maps.gstatic.com; "
       "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "img-src 'self' data: blob: https:; "
       "font-src 'self' https://fonts.gstatic.com; "
       "connect-src 'self' https://maps.googleapis.com; "
       "worker-src 'self' blob:; "
       "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


def allowed_hosts(port: int) -> set[str]:
    return {f"127.0.0.1:{port}", f"localhost:{port}"}


class LocalOnly(BaseHTTPMiddleware):
    def __init__(self, app, port: int):
        super().__init__(app)
        self.hosts = allowed_hosts(port)
        self.origins = {f"http://{h}" for h in self.hosts}

    async def dispatch(self, request, call_next):
        host = request.headers.get("host", "")
        if host not in self.hosts:
            return PlainTextResponse("Host non consentito", status_code=403)
        if request.method not in SAFE_METHODS:
            origin = request.headers.get("origin")
            if origin is not None and origin not in self.origins:
                return PlainTextResponse("Origine non consentita", status_code=403)
            ctype = request.headers.get("content-type", "").split(";")[0].strip().lower()
            if request.url.path.startswith("/api/") and ctype != "application/json":
                return PlainTextResponse("Serve una richiesta JSON", status_code=415)
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        # solo l'origine (http://127.0.0.1:porta), come chiedono le regole d'uso delle tessere OpenStreetMap
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        ctype = resp.headers.get("content-type", "")
        if ctype.startswith("text/html"):
            resp.headers.setdefault("Content-Security-Policy", CSP)
        return resp
