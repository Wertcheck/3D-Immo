# Bericht P2-003 (2026-12-25)

Security-Befund H-1 bestätigt (10 von 10 neuen Tests vorher rot) und behoben. Messwerte des Autors (immo-geometry-engineer), synthetische Pläne:

| | vorher | nachher |
|---|---|---|
| Stille Rückkehr, Zufallssuche | 111 von 346 | 0 von 245, in allen Abschlussläufen 0 von 785 |
| Fehlalarme je Lauf, derselbe Plan / fremder Plan | 0,12 / 1,56 | 0,13 / 1,47 |

- **Vom Lead angeschlossen und geprüft:** `uncheckedDeletions` in der Antwort auf Übernahme und Kalibrieren; Test durch die ganze API: gelöschtes festes Element, neuer Plan mit Wand an derselben Stelle, erst genannt, nach dem Kalibrieren Rückfrage.
- **Grenzen:** still möglich bleibt die Rückkehr bei sicher ausgerichtetem Lauf und mehr als 2 m Verschiebung sowie bei zwei gleichen Plänen auf einem Blatt (hergeleitet, nicht gemessen); überflüssige Nennungen in 20 von 81 Fällen; nach dem Kalibrieren eines fremden Plans im Mittel 1,7, höchstens 14 Rückfragen.
- Getrennte Security-Nachprüfung: ausstehend.

## Security-Nachprüfung (2026-12-25, modellintern, nur lesend): Veto bleibt, verengt
Die beiden Abläufe aus H-1 sind in der getesteten Form behoben. **R-1 (hoch):** Kommt Gelöschtes an derselben Stelle als anderer Typ mit abweichender Länge zurück (oder gleicher Typ, verschoben und anders lang), gibt es weder Konflikt noch Offenlegung noch Rückfrage nach dem Kalibrieren. **Berichtigung:** "0 von 785" oben gilt nur für Ersatz mit gleicher Länge; die Zufallssuche deckte abweichende Längen nicht ab. R-2 (mittel): Ein Konflikt am falschen Element unterdrückt die Offenlegung. R-3 (mittel): Hinweise sind flüchtig und ungenau. R-4 bis R-6 (niedrig): Budgetzählung, gesperrte IDs, Aufwand von `DeleteLevel`. Behebung: P2-004.
