# Bericht P2-002 (2026-12-25)

Umgesetzt (Autor: immo-platform-engineer): Analyse-Warteschlange, Sandbox-Ausführung, Übernahme als neue Etage, `DeleteSource` nur für Owner; Restbefunde der Security-Nachprüfung zu P4-003 behoben (10 von 11 neuen Tests am alten Code rot).
- E2E gegen die echte API laut Autor: 27 bestanden, 7 übersprungen, einschliesslich Erkennung, Übernahme und Kalibrierung.
- Lead-Entscheidung: `levelName` entfällt, das Building Model kennt keinen Etagennamen.
- Grenzen: grosse Pläne in stark bearbeiteten Gebäuden können am Zeitlimit scheitern (dann ändert sich nichts); erneute Übernahme nach Löschungen erzeugt viele Rückfragen; Erkennungsgüte nur synthetisch gemessen.
- Getrennte Security-Prüfung: siehe unten.

## Security-Prüfung (2026-12-25, modellintern, nur lesend): VETO, begrenzt
Gilt für das Einschalten von `IMMO_FLOORPLAN_PROPOSALS` ausserhalb von `infra/dev`. H-1: Vorschläge legen immer eine Etage ohne Massstab an; die in P1-003 ergänzten Regeln setzen einen Massstab voraus und wirken auf diesem Weg nicht (Typwechsel, schlechter erkannte Umgebung). Dazu 4 niedrige Befunde. Restbefunde aus P4-003: alle fünf behoben. Behebung und Nachprüfung beauftragt.
