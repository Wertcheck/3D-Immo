# ADR-0008: Native Capture-Apps

- Status: Vorgeschlagen (wartet auf Zustimmung des Auftraggebers)
- Datum: 2026-12-24

## Kontext

RoomPlan, ARKit und ARCore sind plattformspezifisch.

## Entscheidung

Swift für iOS, Kotlin für Android; gemeinsames Capture-Format, Übersetzung serverseitig.

## Alternativen

- React Native oder Flutter mit nativen Modulen: teilt UI, aber der Kern bleibt doppelt nativ
- WebXR: keine RoomPlan-Funktion, lückenhafte Unterstützung

## Konsequenzen

Zwei Codebasen.

## Neu bewerten, wenn

Nicht-Capture-Funktionen dominieren die Apps (Q-07).
