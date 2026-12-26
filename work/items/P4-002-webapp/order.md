# P4-002: Web-App

- Status: umgesetzt, QA-Befunde behoben
- Rolle: immo-web-engineer
- Phase: 1 (2D lesend), 4 (Editor, 3D), 5 (Einrichtung)
- Abhängig von: API (vorhanden und P1-004), `immo_interior`, `../P4-001-ableitungen/contract.md`

## Ziel
Bedienbare Web-App: Organisation, Projekte und Gebäude verwalten, Grundriss hochladen und als Hintergrund nachzeichnen, Modell in 2D bearbeiten, in 3D ansehen und begehen, einrichten, exportieren, freigeben.

## Erlaubte Schreibpfade
`apps/web/`

## Umfang
1. Verwaltung: Organisationen, Mitglieder, Projekte, Gebäude, Löschen mit Bestätigung, Datenexport.
2. 2D-Editor (SVG): Etagen, Wände zeichnen (Fang an Knoten, Achsen, Raster), Knoten verschieben, Türen, Fenster, Durchgänge, Räume aus geschlossenen Wandzügen, feste Einbauten, Löschen, Masse eintragen, Kalibrieren mit Referenzmass, Undo; Grundriss-Vorschau als Hintergrund (Deckkraft, Lage, Skalierung); Herkunft, Verifikation und Massstabsstatus je Element; Konflikte.
3. 3D (Three.js über react-three-fiber): Dollhouse und Rundgang (Tastatur, Maus, Touch), Etagenwahl, Meshes clientseitig aus dem Modell.
4. Einrichtung: Varianten, Katalog, Platzieren, Verschieben, Drehen, Sperren, Materialien, Licht, Budget, Regelverstösse, Vorschlag als prüfbare Liste, Vorher-Nachher.
5. Export (SVG, PDF, GLB) und Freigabelinks samt öffentlicher Ansicht.
6. Deutsch, ab 360 px nutzbar, Tastatur- und Screenreader-bedienbar (Ziel WCAG 2.2 AA in 2D und Verwaltung).

## Vorgaben
- Kein Token im `localStorage`; Anmeldung hinter einer kleinen Schnittstelle (OIDC-Anbieter offen, Q-09), Entwicklungsanmeldung nur im Dev-Server.
- Fehler 409, 422, 429 verständlich anzeigen. Unkalibriert: keine Meterangaben.
- Strenge CSP möglich: keine Inline-Skripte, keine externen Hosts, keine Schriften von Dritten.
- Pakete nur laut Lizenzregister: react, react-dom, three, @react-three/fiber, vite, @vitejs/plugin-react, vitest, typescript, @types/*, playwright vorinstalliert. Weitere nur über den Lead. Versionen exakt, Lockfile.

## Abnahmekriterien
1. `tsc` strict, Unit-Tests (Geometrie, Fang, Raumerkennung, Mesh) und Build grün.
2. E2E im Browser für die Kernpfade, Desktop und 360 px, gegen die echte API, sobald sie zusammengeführt ist; bis dahin gegen einen Testserver nach Vertrag.
3. Bildrate der Referenzwohnung (100 m², 60 Objekte) gemessen und ehrlich berichtet (hier ohne GPU).
