# apps/web

React-Web-App: Verwaltung, 2D-Grundriss, 3D-Ansicht und Rundgang, Einrichtung, Export und Freigabelinks.

- Besitzer: `immo-web-engineer`
- Stand: Entwicklungszwischenstand der Phase 4. **Nicht freigegeben** für produktiven Betrieb, solange keine Anmeldung angebunden ist (Q-09).

## Starten

```sh
python infra/dev/dev.py                       # aus der Repository-Wurzel: API und Token-Aussteller
cd apps/web && npm ci && npm run dev          # http://localhost:5173, beliebiger Name zum Anmelden
```

Andere Adressen: `IMMO_API` (Vorgabe `http://127.0.0.1:8000`) und `IMMO_DEV_TOKEN_URL`.

## Prüfen

```sh
npm run typecheck && npm test && npm run build
IMMO_PYTHON=/pfad/zu/python npm run e2e       # gegen den Testserver e2e/server.py
E2E_REAL=1 npm run e2e                        # gegen die laufende Umgebung aus infra/dev
python tools/reference.py --check             # Referenzwerte noch gleich packages/geometry? Exit 1, wenn nicht
IMMO_PYTHON=… npm run e2e -- --messung        # Bildrate der Referenzwohnung
IMMO_PYTHON=… npm run e2e -- --serve          # nur Testserver und App starten
```

E2E benutzt ein vorinstalliertes Playwright (`playwright` im Pfad, `require('playwright/test')` auflösbar); es ist keine Abhängigkeit der App. `IMMO_STUB=http://127.0.0.1:PORT npm test` prüft zusätzlich zufällige Zeichenschritte gegen die Regeln in `immo_model`. `E2E_SHOTS=ordner` legt Bildschirmfotos ab. `IMMO_PACKAGES=pfad/packages` lässt den Testserver andere Fassungen von `immo_model` und `immo_interior` benutzen. `E2E_REAL=1 E2E_TITLES=1 E2E_PROPOSALS=1 E2E_PLAN=plan.png` prüft auch Freigabetitel und Grundrisserkennung gegen die echte API; `E2E_NEW=1` zusätzlich die Übernahme mit Auswahl.

Der Testserver hält alles im Speicher, rechnet aber mit den reinen Funktionen und Schemata aus `services/api` (`IMMO_SERVICES=pfad/services` für eine andere Fassung). `e2e/contract.spec.cjs` läuft gleich gegen ihn und die echte API.

`test/reference.json` enthält Räume, Flächen, geteilte Wände und Stellflächen, die `packages/geometry`, `immo_model` und `immo_interior` berechnet haben; `test/reference.test.ts` vergleicht den Browser damit. Nach einer Änderung dort: `python tools/reference.py`, dann `npm test`.

## Aufbau

| Pfad | Inhalt |
|---|---|
| `src/api/client.ts` | einzige Stelle mit Routen und Formen der API |
| `src/auth/` | Anmeldung hinter einer Schnittstelle; `dev.ts` nur im Dev-Server und E2E-Build, sonst `none.ts` |
| `src/model/` | reine Rechnungen ohne React: Fang, Raumerkennung, Entwürfe aus Modelloperationen, Meshes |
| `src/editor/` | Grundriss (SVG), `useBuilding` mit Warteschlange, Rückgängig und Fehlertexten |
| `src/scene/` | Three.js-Szene, abgeleitet aus Modell und aufgelöster Variante |
| `src/furnish/` | Varianten, Katalog, Flächen, Vorschlag, Prüfung |
| `src/views/`, `src/ui/` | Verwaltung, Freigaben, Grundrisserkennung, Bausteine; `ui/saving.ts` speichert je Objekt der Reihe nach, auch über einen Seitenwechsel hinweg |

Anlegen (`create` in `client.ts`) sendet einen `Idempotency-Key`; geht nur die Antwort verloren, erzeugt ein zweiter Versuch nichts doppelt. Kopien von Varianten und Organisationen kennen ihn nicht.

Jede Änderung wird zu Operationen des Servers; der Browser zeigt sie sofort an, massgeblich ist die Antwort. Wandumrisse, Öffnungen und Raumflächen rechnet `src/model/geometry.ts` nach denselben Regeln wie `packages/geometry`; wer dort etwas ändert, zieht es hier nach. Was mit einem Element verschwindet (`src/model/dependents.ts`), folgt `immo_model.dependents` und steht ebenfalls in der Referenzdatei. Der Fang an Wände beim Einrichten ist nur Bedienhilfe, geprüft wird auf dem Server.

Hinweise zu früher Gelöschtem (`src/editor/Hints.tsx`, `GET /buildings/{id}/hints`) stehen neben den Widersprüchen, bis jemand sie abhakt. Eine leere Liste heisst nicht, dass alles geprüft ist.

Trifft eine neue Wand auf eine bestehende, teilt die App diese mit `SplitWall`, nie durch Löschen und Neuanlegen: Das hinterliesse Löschvermerke für nie Gelöschtes. `src/model/split.ts` rechnet dafür wie `splitting.py`.

## Sicherheit

- Ein Seitenaufruf gehört höchstens einer Person (`src/auth/session.ts`): Abmelden oder ein Wechsel bricht laufende Anfragen ab, verwirft Wartendes und lädt neu. Andere Tabs merken das erst, wenn sie ihre Sitzung erneuern.
- Tokens stehen nur im Arbeitsspeicher. Freigabelinks tragen ihr Token hinter `#`; es geht nur im Header `X-Share-Token` an die API.
- `localStorage` enthält nur die Darstellung und die Lage der Zeichenvorlage.
- Der ausliefernde Webserver muss die Kopfzeilen aus `SECURITY_HEADERS` (`vite.config.ts`) setzen und `/v1` an die API weiterreichen.
- Geteilte SVG-Pläne werden nur als Bild eingebunden; das GLB lädt nichts nach.

## Grenzen

- „Wände erkennen“ erscheint nur, wenn `GET /v1/features` `floorplanProposals` meldet. Türen kommen teils als Durchgang an, der Anschlag nie. Die Übernahme legt immer eine neue Etage über den vorhandenen an; bei schief liegenden Plänen erscheint die Vorlage danach nicht automatisch darunter.
- Gebäude und Organisationen lassen sich nicht umbenennen (fehlt in der API).
- Lage der Zeichenvorlage nur je Gerät. Rückgängig beim Einrichten nach dem Neuladen nur für die letzte Änderung; ältere Stände über „Frühere Stände“.
- Wände, an die andere ohne gemeinsame Ecke stossen, lassen sich nicht verschieben, wenn Räume sie nutzen.
- NFR-02 ist nur mit Software-Rendering gemessen, nicht auf einem Laptop mit Grafikkarte.
