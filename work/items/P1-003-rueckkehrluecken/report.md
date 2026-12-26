# Bericht P1-003 (2026-12-25)

Umgesetzt (Autor: immo-geometry-engineer): 2-m-Regel auf jeder Etage und bei Typwechsel, Kantenvergleich für Flächen, passende Länge bei L-Formen. Schema: `Sighting.edges` (Standard leer), Grund `on_edge`; vom Lead zugestimmt.
- Messung des Autors: stille Rückkehr 2044 von 2440 vorher, 0 von 3932 nachher; Fehlalarme mit `measure.py` unverändert (16/1036, 9/1036), mit gemischten Löschungen im fremden Plan gleicher Lage 515 -> 832 von 7290.
- Vom Lead im Hauptverzeichnis nachgefahren: 821 Tests bestanden, mypy ohne Fehler.
-


## Getrennte QA (2026-12-25, modellintern): PASS WITH FINDINGS
0 kritisch, 0 hoch. Mittel: freistehende Wand auf anderer Etage, über 15 Grad gedreht, kommt still zurück; Rückfragen häufiger als dokumentiert (bis 24 statt 19 je Plan bei 10 Löschungen); 5 von 20 Mutationen überlebten. Behebung beauftragt.

Nacharbeit übernommen (2026-12-25): gedrehte freistehende Wand auf anderer Etage ist jetzt ein Konflikt; Rückfragen ehrlich beziffert (Mittel 13 bis 14, höchstens 25 von 99 Teilen); Mutationen geschlossen. 834 Tests bestanden.
