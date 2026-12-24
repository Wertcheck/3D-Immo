# Prüfbericht P0-001: Architektur

Rolle `immo-architecture-reviewer`, getrennte Instanz, nur Lesewerkzeuge, **modellintern, nicht unabhängig**. Vom Lead aus den Berichten der Prüfinstanz übertragen (inhaltlich vollständig, gekürzt formuliert).

## Runde 1: PASS WITH FINDINGS (0 kritisch, 0 hoch, 6 mittel, 5 niedrig)

| Nr | Grad | Befund | Stand Runde 2 |
|---|---|---|---|
| A-01 | mittel | Phase-0-Abnahme und Go/No-Go nennen Video nicht | behoben |
| A-02 | mittel | Video-Vollständigkeit nicht reproduzierbar (Referenz, Ausrichtung, Labels, Toleranz) | teilweise (niedrig): Roadmap verweist in einer Zeile noch auf die 100-mm-Definition und widerspricht den 250 mm |
| A-03 | mittel | Aufbewahrung des transkodierten Quellvideos fehlt | behoben |
| A-04 | mittel | NFR-10 widerspricht der Quarantäne | teilweise (niedrig): Phase-3-Test "0 Tonspuren" nimmt die Quarantäne nicht aus |
| A-05 | mittel | Segmente, Maßstab und Teilergebnisse ohne Darstellung | behoben (Details als Q-15) |
| A-06 | mittel | AR-Posen dürfen als `device_scan` höher rangieren | behoben |
| A-07 | niedrig | Zielformat der Transkodierung offen | teilweise: Zielformat ohne Stream-Copy fehlt; zwei Stellen sagen noch "transkodieren" |
| A-08 | niedrig | Testmatrix unvollständig | teilweise: Keyframe-Anteil nicht kandidatenübergreifend vergleichbar |
| A-09 | niedrig | Fristen Q-14, Jobkette im Spike | behoben |
| A-10 | niedrig | Beschreibungen nennen Video nicht | behoben |
| A-11 | niedrig | Guard-Fälle doppelt, Positivliste ohne Abgleich | behoben |

## Runde 2: PASS WITH FINDINGS, neue Befunde

| Nr | Grad | Befund |
|---|---|---|
| N-01 | niedrig | "Gelöschte Quelle" ist im Modell nicht definiert, Invariante 4 verlangt auflösbare Referenzen |
| N-02 | niedrig | Brennweite aus Metadaten widerspricht dem Wortlaut "Metadaten verwerfen"; Positivliste fehlt |

## Nicht geprüft

Tests und Prüfskript, Guard und Berechtigungen, Lizenz- und Rechtsaussagen, Git-Zustand, Vollständigkeit des Diffs.

## Nachtrag des Leads (2026-12-24, nicht Teil des Prüfberichts)

A-02 wurde durch P0-002 erledigt. Die übrigen offenen Befunde gelten weiter.
