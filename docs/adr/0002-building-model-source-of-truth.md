# ADR-0002: Eigenes Building Model als Wahrheit

- Status: Angenommen
- Datum: 2026-12-24

## Kontext

Mehrere Quellen, manuelle Korrekturen, Editor und KI brauchen eine gemeinsame, erklärbare Datenbasis.

## Entscheidung

Parametrisches eigenes Schema mit Herkunft, Konfidenz, Operationen und unveränderlichen Revisionen.

## Alternativen

- IFC als internes Modell: Standard, aber sehr komplex und ohne unser Herkunftsmodell
- Mesh oder glTF als Wahrheit: einfach darzustellen, nicht editierbar
- Volles Event Sourcing: lückenlos, aber teure Migrationen

## Konsequenzen

Exporte brauchen Mapper mit dokumentierten Verlusten.

## Neu bewerten, wenn

IFC-Austausch wird Kernanforderung.
