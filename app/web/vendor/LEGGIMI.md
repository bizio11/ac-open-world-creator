# Librerie incluse

Copiate da unpkg.com senza modifiche, tranne dove indicato. Servono perché le pagine funzionino offline e con la
Content-Security-Policy del server (niente script da altri siti).

| Libreria | Versione | Licenza | File |
|---|---|---|---|
| Leaflet | 1.9.4 | BSD-2-Clause (`leaflet/LICENSE`) | `leaflet/leaflet.js`, `leaflet/leaflet.css`, `leaflet/images/*` |
| three.js | r160 (0.160.0) | MIT (`three/LICENSE`) | `three/three.module.js`, `three/addons/controls/OrbitControls.js` |

Unica modifica: in `OrbitControls.js` l'import `from 'three'` diventa `from '../../three.module.js'` (la CSP non
permette l'importmap in linea).

SHA-256 dei file originali:
- leaflet.js `db49d009c841f5ca34a888c96511ae936fd9f5533e90d8b2c4d57596f4e5641a`
- three.module.js `76dea8151bc9352aef3528b4262e249b2604f62543828328db978d060d61a495`
