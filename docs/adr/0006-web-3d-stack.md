# ADR-0006: React, TypeScript, Three.js (react-three-fiber)

- Status: Vorgeschlagen
- Datum: 2026-12-24

## Kontext

Editor mit 2D-Plan, Dollhouse und Rundgang im Browser.

## Entscheidung

Three.js über react-three-fiber; der 2D-Plan als SVG, Wechsel auf Canvas erst bei gemessenem Bedarf.

## Alternativen

- Babylon.js: mehr eingebaut, Apache-2.0
- Unity oder Unreal im Web: große Downloads, Lizenz- und Integrationsaufwand

## Konsequenzen

Auswahlwerkzeuge, Snapping und Gizmos sind Eigenarbeit.

## Neu bewerten, wenn

Phase-0-Spike verfehlt NFR-02 oder Editoraufwand ist unverhältnismäßig.

## Nachtrag 2026-12-25

Umgesetzt wie entschieden (React 19, react-three-fiber, 2D-Plan als SVG). Der Spike aus Phase 0 fand nicht statt: NFR-02 (mindestens 45 Bilder je Sekunde) ist unbestätigt. Gemessen sind nur 11 bis 33 Bilder je Sekunde ohne Grafikkarte. Vor der endgültigen Annahme auf einem Referenzgerät messen.
