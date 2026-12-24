# ADR-0013: Video als gleichwertiger Eingabeweg

- Status: Angenommen (vom Auftraggeber vorgegeben, Auftrag P0-001); Verfahren und Grenzen offen
- Datum: 2026-12-24

## Kontext

Rundgang-Videos sind für Nutzer leicht zu erstellen, für die Rekonstruktion aber schwierig (Unschärfe, Stabilisierung, fehlender Maßstab, große Dateien).

## Entscheidung

Video ist ein eigener Eingabeweg mit eigener Ingest- und Pipeline-Stufe. Er nutzt den Pipeline-Vertrag aus ADR-0010 und endet als Proposal im Building Model. Video ist Quellenart, keine neue Messmethode.

## Alternativen

- Video nur als Fotoserie behandeln (Frames hochladen): weniger Aufwand, verliert Zeitfolge und Trajektorie.
- Nur native Scans: genauer, schließt Web-Nutzer und vorhandene Videos aus.
- Video nur zur Wiedergabe als Rundgang: liefert kein editierbares Modell.

## Konsequenzen

Zusätzliche Abhängigkeit für Decoding (Lizenz- und Patentprüfung), größere Angriffsfläche, höhere GPU- und Speicherkosten, Tonspur und Personen als Datenschutzthema.

## Neu bewerten, wenn

Der Phase-0-Benchmark die Go-Schwellen verfehlt.
