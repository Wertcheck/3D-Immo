# P2-003: Löschsperre für Vorschläge ohne Massstab

- Status: umgesetzt, Security-Befunde behoben (Veto aufgehoben, Schalter standardmässig aus)
- Rolle: immo-geometry-engineer (Modell), dann immo-platform-engineer (API) und immo-web-engineer (Anzeige)
- Phase: 2
- Abhängig von: P2-002; Security-Befund H-1

## Ziel
Auf dem Weg "Grundriss erkennen und übernehmen" kommt nichts Gelöschtes **still** zurück.

## Vorgaben
1. **Abgleich:** Verwechselbare Typen und schlechter erkannte Umgebungen werden auch ohne Massstab verglichen (Umgebung, Verhältnisse, relative Lage), Ergebnis höchstens `uncertain`. Fehlalarme messen und begrenzen.
2. **Offenlegung:** Was sich trotzdem nicht abgleichen liess, wird genannt. Reine Funktion im Building Model, die für einen angenommenen Vorschlag die Löschvermerke liefert, die weder einen Konflikt ausgelöst haben noch sicher ausgeschlossen werden konnten.
3. **Nach dem Kalibrieren:** Wird eine Etage kalibriert, die aus einem Vorschlag stammt, werden ihre automatisch erzeugten, nicht vom Nutzer bestätigten Elemente erneut gegen die Löschvermerke geprüft; Treffer werden Konflikte. Der Vorgang selbst bleibt möglich und nachvollziehbar.
4. API: `apply` liefert zusätzlich `uncheckedDeletions: [{deletionId, elementType, levelId}]`; Web zeigt sie nach der Übernahme mit Erklärung.

## Erlaubte Schreibpfade
Geometrie: `packages/building-model/`. Plattform: `services/api/`, `infra/`. Web: `apps/web/`.

## Abnahmekriterien
Beide Abläufe aus dem Security-Bericht (Typwechsel; gleicher Typ mit weniger als drei Viertel der Knoten) als Tests, vorher rot; Zufallssuche über den Weg "neue Etage ohne Massstab" ohne stille Rückkehr, also Konflikt, Offenlegung oder Konflikt nach dem Kalibrieren; getrennte Nachprüfung durch Security.
