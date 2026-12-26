# Bericht P4-003 (2026-12-25)

Umgesetzt (Autor: immo-platform-engineer): Varianten, Katalog, Vorschlag, Exporte, Freigabelinks; Befunde M-1 und N-1 bis N-6 aus der Security-Prüfung von P1-004 behoben. Routen und Grenzen: `services/api/README.md`.
- Vorläufig, Entscheidung offen: Links enden mit dem Recht des Erstellers (Q-17); höchstens 30 Tage (Q-18); alle Kontingente.
- Grenzen: Varianten ohne Verlauf und Undo; Zähler je Prozess; Freigabetitel zeigen Gebäude- und Raumnamen.
- Getrennte Security-Prüfung: ausstehend.

## Security-Prüfung (2026-12-25, modellintern, nur lesend): VETO
1 hoch (ein Editor mit sehr vielen Freigaben kann seine eigene Entfernung blockieren), 2 mittel, 5 niedrig. Behebung aller acht Befunde beauftragt, danach Nachprüfung. Die sieben Befunde aus P1-004 sind laut Prüfung behoben. Vorläufige Lead-Entscheidung: Löschen einer Datei beendet alle Freigaben des Projekts.

## Nacharbeit (2026-12-25)
Alle acht Befunde vom Autor behoben; der blockierende wurde reproduziert (5000 Freigaben: Entzug scheiterte nach 15 s; jetzt 1,5 bis 1,6 s, mit neuer Obergrenze 100 je Ersteller 0,05 s). 382 API-Tests im zusammengeführten Stand bestanden. Security-Nachprüfung: ausstehend.

## Security-Nachprüfung (2026-12-25, modellintern, nur lesend): Veto aufgehoben
Der blockierende Befund ist behoben. Offen und in P2-002 mitbeauftragt: 2 mittel (Aufräumlauf kann die Sperrtabelle erschöpfen; wenige Konten können Empfängerplätze belegen), 3 niedrig.

Nachtrag 2026-12-25: Verlauf und Rückgängig für Varianten kamen mit P4-004.
