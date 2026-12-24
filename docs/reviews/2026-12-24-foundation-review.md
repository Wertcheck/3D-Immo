# Prüfbericht: Projektfundament (P0-000), 2026-12-24

## Durchführung

Zwei frische Instanzen des eingebauten Agententyps `general-purpose` haben die Rollendateien `immo-architecture-reviewer` und `immo-security-reviewer` befolgt, weil die neuen Agenten zum Start der Prüfung noch nicht registriert waren. Sie haben am Gegenstand nicht mitgearbeitet.

Einschränkungen:
- "Nur lesend" war angewiesen, nicht durch die Werkzeugliste erzwungen. Prüfsummen vor und nach der ersten Runde waren identisch.
- Der Architekturprüfer las Dateien per Shell, obwohl die Rolle das nicht vorsieht.
- Prüfer und Autor nutzen dieselbe Modellfamilie. Eine menschliche Prüfung steht aus.

## Ergebnisse

| Prüfung | Runde 1 | Runde 2 |
|---|---|---|
| Architektur | `fail`: 8 hoch, 8 mittel, 3 niedrig | `pass-with-findings`: kein kritischer oder hoher Befund |
| Security und Isolation | `veto`: 2 hoch, 7 mittel, 2 niedrig | `pass-with-findings`: Veto aufgehoben |

## Wesentliche Befunde aus Runde 1 und Behebung

| Befund | Behebung |
|---|---|
| Job-Queue in PostgreSQL, aber Worker ohne DB-Zugang | interne Worker-API mit Lease und Job-Token |
| Kein Speicherort für bestätigte Maße | Entität `Measurement`, Invarianten 6 und 7 |
| Vorrangfolge unvollständig und vermischt | zwei getrennte Ordnungen |
| Lücken im Building Model | Wandseiten, Öffnungsbezug, feste Einbauten, Existenzkonfidenz, Löcher, Kalibrierung |
| 2D-Korrektur fehlte vor Phase 4 | FR-09 in Phase 2 |
| Abnahmekriterien nicht messbar | Trefferdefinitionen, Testsetgrößen, Go/No-Go-Schwellen |
| Sitzungswerkzeuge ohne Rückfrage | Rückfrageliste erweitert, Grenzen benannt |
| Lizenz-Gate kollidierte mit Pfadbesitz | Meldeweg über den Lead |
| Lücken in Bedrohungsmodell und Datenschutz | T-09 bis T-15, Datenfluss und Fristen |
| ADRs ohne Zustimmung als angenommen geführt | auf `Vorgeschlagen` gesetzt |

## Nach Runde 2 geändert, **nicht erneut geprüft**

- Worker-Missbrauchsschutz und Ort der Unkenntlichmachung
- Maßtoleranz und Status von `Measurement`, Kalibrierung je Etage, Außenwandflächen
- Abgrenzungstext des Rekonstruktionsagenten
- Go/No-Go-Schwellen je Metrik, offene Frage Q-13

## Offene Punkte

- Wirkung von Guard und Berechtigungsregeln in einer **frischen** Sitzung ist nicht verifiziert.
- `immo-mobile-engineer` hat den Security-Skill nicht (bewusst, Rollentrennung); die Security-Prüfung bleibt Pflicht.
- Die Rückfrageliste ist nicht vollständig; die Konfiguration ist keine Sandbox.
- `tools/check_foundation.py` läuft noch nicht in CI und erkennt keine inhaltlich leeren Dokumente.
- Rechtliche Aussagen, Fristen und mehrere Lizenzangaben (Belegstufe S oder U) sind nicht bestätigt.

## Nachtrag (P0-001)

Die Befunde oben bleiben unverändert stehen. Einordnung: Beide Prüfungen waren **modellintern und nicht unabhängig**. Die Abschlussprüfung vom 2026-12-24 fand fünf weitere Befundgruppen; Bearbeitung in [P0-001](../../work/items/P0-001-video-guard/report.md).
