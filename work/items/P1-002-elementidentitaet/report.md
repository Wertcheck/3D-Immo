# P1-002: Bericht

Stand 2026-12-24, uncommittet auf `ccr-bc837712-gba0od` (HEAD `781934a`). Prüfungen sind modellintern, keine externe Freigabe.

## Ursache
P1-001 sperrte nach Nähe (500 mm), sonst nach Quelle und pauschal nach Typ. Der Löschvermerk kannte nur eine Lage und keine Umgebung.

Nachgestellt mit demselben Lauf (Grundriss, eine Tür gelöscht), Stand vorher und nachher:

| Lauf | vorher | nachher |
|---|---|---|
| andere Etage, andere Quelle | Tür zurück, kein Konflikt | gesperrt, 1 Konflikt |
| gleiche Etage, 50 m oder 620 mm versetzt | Tür zurück, kein Konflikt | gesperrt, 1 Konflikt |
| andere Etage, gleiche oder unbekannte Quelle | 31 Konflikte, 51 von 82 angelegt | 1 Konflikt, 81 von 82 |
| Etage ohne Massstab | 31 Konflikte, 63 von 94 angelegt | 1 Konflikt, 93 von 94 |

## Umgesetzt
Strategie, Alternativen und Begründung: ADR-0014. Code: `identity.py` (neu), `model.py`, `operations.py`, `history.py`, `tolerances.py`. Tests: `test_identity.py`, `test_identity_review.py`, `plan.py` (neu).

## Messungen (synthetische Grundrisse, keine echten Läufe)
Erkennung bei 14 Zufallsgrundrissen, 3 gelöschte Türen, nur rund 60 % der Knoten erkannt, 60 mm Ungenauigkeit:

| Mindestanteil der Umgebung | erkannt | Fehlalarme bei fremdem Grundriss |
|---|---|---|
| **50 % (gewählt)** | 41 von 42 | 16 von 1036 (höchstens 6 je Grundriss) |
| 63 % | 31 von 42 | 0 von 1036 |
| ohne Massstab, 75 % fest | 31 von 42 | 9 von 1036 |

Gewählt ist die Schwelle mit weniger Übersehenem, zum Preis einzelner Rückfragen.

Laufzeit auf dem Endstand, Etage mit 225 Knoten und 420 Öffnungen, je Neuanlage im Mittel: 50 Vermerke 50 ms (ohne Massstab 160 ms), 5000 Vermerke 2,0 s. Ein Vorschlag mit 370 Operationen: 0,4 s ohne, 2,8 s mit 24 Löschungen. 5000 Vermerke ergeben ein Dokument von 5,2 MB; die API (5 MB) weist also schon vorher ab.

## Prüfung, erste Runde (2026-12-24)
- Architektur: **FAIL** (2 hoch, 4 mittel, 6 niedrig). Security: **Veto** (1 hoch, 4 mittel, 3 niedrig).
- Hoch, von beiden gefunden: Auf der Etage der Löschung zählten eben angelegte Wände als bestehend; ein versetzter Lauf brachte die Tür zurück. Hoch, Architektur: Platten ohne Umgebung wurden ohne Massstab allein nach Typ gesperrt.
- Behoben: beide hohen und alle mittleren Befunde, von den niedrigen die Typen der Sichtungen, wiederholte Rückfragen zu gelösten Konflikten, volle Sichtungsliste, Zwischenspeicher, Undo einer Ablehnung und der Massstab des Bestands. Die Regressionen in `test_identity_review.py` scheiterten vorher (31 von 34).
- Nur dokumentiert (README): Boden-Decke-Masse, Material je Wandseite, Vermerk bei Restore ohne gemeinsamen Massstab.

## Zweite Runde (2026-12-24)
- Architektur: PASS WITH FINDINGS (0 hoch, 2 mittel, 4 niedrig). Security: Veto aufgehoben, 1 mittel, 2 niedrig.
- QA: **FAIL**. Platten und einzelne Räume kamen bei schiefer Drehung (ab etwa 5 Grad) unbemerkt zurück, weil die Form an der achsparallelen Hülle gemessen wurde. In 509 Zufallsfällen 44-mal, nur bei Platten.
- Behoben: drehunabhängige Form und Mitte; erneutes Annehmen nach Undo; Vergleichsbudget zählt jeden Vergleich und gilt für alle Durchgänge zusammen; Durchgänge laufen bis zum stabilen Stand. Übrige Hinweise im README ergänzt.
- 52 der dafür ergänzten Tests scheiterten vor der Korrektur.

## Dritte Runde (2026-12-24)
- Architektur: **FAIL** (1 hoch, 1 mittel, 3 niedrig). Security: kein Veto (1 mittel, 3 niedrig). QA: **FAIL** (1 mittel, gate-relevant).
- Alle drei fanden dieselbe Ursache in der Korrektur der zweiten Runde: Bei Dreiecken und manchen schiefen Vierecken sind mehrere kleinste Hüllen gleich gross; Form und Mitte sprangen, die Fläche kam zurück (QA: 42 von 3380 Läufen).
- Behoben: Schwerpunkt, Durchmesser und Fläche der konvexen Hülle statt einer ausgewählten; auch für Masse mit Wandbezug. Platten entscheidet immer die Form. ID-Wiederverwendung enger, sehr grosse Umrisse löschbar, Budget zählt auch die heutige Lage.

Danach mit den Zufallsskripten der QA selbst gefunden und behoben: Eine vollständig passende Umgebung konnte von einem bestehenden Element mit mehr Knoten überboten werden (1 von 3874 Läufen).

Zufallssuche auf diesem Stand: 11.160 Läufe mit beliebigen Winkeln, Dreiecken, L-Formen, verzerrten Rastern, teils ohne Massstab. Zweimal wurde ein gelöschtes Element ohne Konflikt angelegt, beide Male eine Wand auf einer bestehenden etwa gleich langen Wand (dokumentierte Ausnahme).

## Vierte Runde (2026-12-24)
- QA: **PASS** für Kriterium 1 und 2. 11.598 eigene Zufallsläufe, 3 Treffer, alle die dokumentierte Ausnahme; 12 von 12 Mutationen von den Tests bemerkt. Konflikte je Lauf im Mittel 1,0 bis 1,2, bei Wänden samt Tür und Räumen 3,8; höchster gemessener Wert 16.
- Security: kein Veto (3 niedrig). Architektur: **FAIL** (1 hoch, 2 niedrig).
- Hoch: Seit der dritten Runde wurde beim Typwechsel eine Wandlänge mit dem Durchmesser verglichen; gedrungene Elemente (etwa 900 x 600 mm) kamen als Wand oder Tür zurück, auch an derselben Stelle.
- Behoben: Vergleich mit dem Bereich zwischen langer Seite und Durchmesser. 24 der neuen Tests scheiterten vorher. Zusätzlich: ID einer zurückgenommenen Annahme bleibt gesperrt und kommt nur über ihren Konflikt zurück; das Budget zählt Eckpunkte; Toleranzen der Ausnahme im README; Tests für 499/500/501 mm und Treppen.

## Testlauf auf dem Endstand
| Prüfung | Ergebnis |
|---|---|
| `pytest packages/building-model/tests` | 613 bestanden |
| `pytest services` | 121 bestanden |
| Eigenschaftstests und Löschsperre mit `IMMO_PROPERTY_EXAMPLES=10000` | 48 bestanden |
| `mypy -p immo_model -p immo_api` | keine Fehler, 23 Dateien |
| `tools/check_foundation.py`, `git diff --check` | ohne Befund |
| Zufallssuche mit neuen Startwerten | 3646 Läufe, nichts zurück |

Fallzuordnung der 17 beauftragten Fälle: `test_identity.py` (Abschnitte nummeriert), Ergänzungen in `test_identity_review.py` und `test_deletion_lock.py`.

## Abschlussprüfung (2026-12-24)
Modellinterne Prüfungen durch getrennte, nur lesende Rollen; keine unabhängige externe Prüfung.
- Architektur: **PASS WITH FINDINGS** (0 kritisch, 0 hoch, 1 mittel, 1 niedrig). Beide betrafen fehlende Grenzen beim Typwechsel im README; danach ergänzt.
- Security: **kein Veto**, kein Befund offen, zwei Hinweise (Material an Platten wird im Budget pauschal gezählt; frühere Annahme gehört vor einer Vorschlags-API in die Konflikttabelle).
- QA: PASS gilt für den Stand vor der vierten Runde. Die Korrektur des Typwechsels hat die Umsetzung selbst getestet, nicht noch einmal die QA.
- Offen: Annahme von ADR-0014, Kalibrierung der Schwellen an echten Daten.

## Nachtrag 2026-12-25: Prüfung des Endstands vor dem Commit
Neue, getrennte Prüfer ohne Vorarbeit; modellintern, keine externe Prüfung. Code unverändert seit der vierten Runde, geändert wurden danach nur zwei Leerzeilen in Testdateien und Dokumentation.
- Ausgeführt: 613 + 121 Tests bestanden, 0 übersprungen; mit `IMMO_PROPERTY_EXAMPLES=10000` 48 bestanden; mypy 23 Dateien ohne Fehler.
- QA, jetzt einschliesslich der letzten Korrektur: **PASS WITH FINDINGS** (2 mittel, 3 niedrig). 5661 Typwechselläufe durch die Mitte und 4508 weitere Läufe ohne stille Rückkehr.
- Architektur: **PASS WITH FINDINGS** (1 mittel, 4 niedrig). Security: **kein Veto** (1 mittel, 2 niedrig; die niedrigen siehe `services/api/README.md`).
- Mittel, nachgestellt, nur dokumentiert, **nicht behoben**: (1) Freistehendes auf anderer Etage und anderer Typ kommen ab 500 mm Versatz bei nicht passender Umgebung still zurück, ADR und README behaupteten mehr. (2) Fläche als Wand auf ihrer Kante im versetzten Lauf: 274 von 531 Läufen still zurück.
- Mittel, offen: Die Tests sichern die letzte Korrektur nur teilweise; 10 von 21 Mutationen überlebten (verrauschte und fast quadratische Fälle, zweiter Konflikt mit gleicher ID, Budget mit vielen Ecken).
- Niedrig, offen: Aussenlänge von L-Formen; keine Tests, die Spiegelung und geteilte Wand als Grenze festhalten; `README.md`, `CLAUDE.md` und `QA_STRATEGY.md` sagen noch, es gebe keinen Produktcode; `BUILDING_MODEL.md` nennt Schema 0.1, der Code 1.0.
- Freigabe höchstens als Entwicklungszwischenstand, nicht für produktiven Betrieb oder automatische Rekonstruktionsvorschläge.
- Auflage beider Prüfer: Die stille Rückkehr aus (1) und (2) gilt als **hoch**, sobald eine Vorschlags-API oder Pipeline angeschlossen wird; vorher beheben und neu prüfen. Mittel gilt nur, weil heute kein Weg dorthin besteht; Invariante 6 ist in diesen Fällen nicht erfüllt.
