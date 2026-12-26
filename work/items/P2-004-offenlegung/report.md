# Bericht P2-004 (2026-12-25)

- **Modell (immo-geometry-engineer):** R-1 und R-2 mit 7 roten Tests nachgestellt und behoben; Zufallssuche mit Längenfaktor 0,4 bis 2 und Versatz bis 2 m: vorher 23 von 25 still, jetzt 0 von 678, mit und ohne Kalibrieren. R-4 bis R-6 behoben. `SplitWall`.
- **API (immo-platform-engineer):** dauerhafte Hinweise (Migration 0006, `GET`/`DELETE /buildings/{id}/hints`).
- **Web (immo-web-engineer):** Hinweise neben den Widersprüchen, Fundstellen im Plan.
- **Preis:** beim selben Plan 0,27 bis 0,45 Hinweise je Lauf mit rund 3,5 Löschungen; bei fremden Plänen und nach dem Löschen der Etage werden fast alle Vermerke genannt.
- **Grenzen:** alle Messungen synthetisch; Verlangsamung in einem konstruierten Fall (Kalibrieren 3,0 auf 8,6 s); nach dem Teilen einer Wand verliert ein Hinweis seine Fundstelle, bleibt aber bestehen.

## Security-Nachprüfung (2026-12-25, modellintern, nur lesend): begrenztes Veto aufgehoben
Keine kritischen oder hohen Befunde; R-1 bis R-6 behoben. Keine Freigabe für den produktiven Betrieb. Der Schalter bleibt in der Voreinstellung aus.
- **N-1 (mittel):** Ein kurzer gelöschter Rest (höchstens rund 40 cm und 10 % der Länge) kann still in einer längeren, noch vorhandenen Wand aufgehen; ähnlich schmale Streifen an Flächen. Hergeleitet, nicht nachgestellt. Behebung beauftragt.
- **N-2 (niedrig):** Entscheidet der Nutzer "Hinzufügen" oder "Behalten" an einem Element, wird ein zweiter möglicher Bezug zu anderem Gelöschten nicht mehr genannt. Als Grenze dokumentiert.
- **N-3 (niedrig):** Über 10 MB Konfliktstände weisen Übernahme, Kalibrieren, `DeleteLevel` und `SplitWall` dauerhaft ab; `GET /hints` liest je Seite das ganze Modell. Offen.

### Nachtrag 2026-12-26: N-1 behoben
Neue Regel `covers_more`; 54 von 64 neuen Testfällen vorher rot, jetzt grün. Zufallssuche mit gelöschtem Rest von 100 bis 900 mm: still vorher 54 von 219, jetzt 0 von 212; nach dem Kalibrieren vorher 28 von 127, jetzt 0 von 124. Zahl der Hinweise beim selben Plan unverändert. Grenzen im ADR-0014. Nachgemessen vom Umsetzer, nicht erneut getrennt geprüft.

### Nachtrag 2026-12-26 (P4-005)
N-3 (10-MB-Grenze) wird jetzt als **mittel** eingestuft: Der Zustand ist dauerhaft, auch gelöste Konflikte zählen, einen Ausweg über die API gibt es nicht. Vor dem Einschalten der Vorschläge ausserhalb der Entwicklung zu beheben.
