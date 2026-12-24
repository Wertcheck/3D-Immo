# ADR-0003: Trennung von Gebäudegeometrie und Einrichtung

- Status: Angenommen
- Datum: 2026-12-24

## Kontext

KI-Gestaltung darf geprüfte Maße nicht verändern.

## Entscheidung

Zwei Aggregate mit eigenen Revisionen; die Einrichtung referenziert eine Gebäuderevision und hat keinen Schreibpfad zur Geometrie.

## Alternativen

- Ein gemeinsamer Szenengraph: einfacher zu rendern, aber keine Schutzgrenze

## Konsequenzen

Nach Geometrieänderungen ist eine Revalidierung der Einrichtung nötig.

## Neu bewerten, wenn

Umbauplanung (Wände versetzen als Entwurfsvariante) wird Anforderung; dann Geometrievarianten statt Schreibrecht.
