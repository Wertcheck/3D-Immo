# Bericht P0-003 (2026-12-24)

Gesamtstatus: **PASS WITH FINDINGS**. Kein Commit, kein Push.

## Ausgangszustand
Siehe `order.md`.

## Änderungen
- Building Model: Schutz manueller Werte und Löschungen, `Proposal`, `Conflict`, `Source`, Kalibrierung von Kandidaten, Export unkalibrierter Modelle.
- Security: Rechtematrix, Widerruf der Quellvideo-Freigabe nur Owner, 5 Minuten für alle signierten Datei-URLs, Erlöschen von Freigaben, Rechtejournal bei Wiederherstellung, Videofassung für FR-46; ADR-0009 um Zugriffe ohne Mandant ergänzt.
- Anforderungen und Roadmap: FR-18, FR-47, Freigabe- und Korrekturtests, Phase P2 vor der Grundriss-Fusion in P3, Video-/Foto-Definitionen.
- Agenten: Schreibbereich `services/workers/design/` für interior; Lizenzstatus `Auflagen`.
- `tools/check_foundation.py`: Positivliste für Prüferwerkzeuge; Worktree-Ausnahme nur für registrierte Worktrees dieses Repositories.
- `.gitignore`: Ausnahme für `.env.example` entfernt (Vorlage heißt `env.example`; die Sperre bleibt).

## Entscheidungen
Vom Nutzer: Widerruf der Quellvideo-Freigabe nur Owner.

**Offene Vorschläge** des Leads, nicht beschlossen: Rechtematrix ohne Freigabezeilen und Rollen je Organisation (Q-16; bis zur Entscheidung Höchstumfang); Foto-Go-Definition (Q-21; ohne Entscheidung kein Foto-Go).

Vom Lead, technisch: die übrigen Punkte unter "Änderungen". "Alle signierten Datei-URLs" legt die Nutzervorgabe "maximal fünf Minuten" wörtlich und damit streng aus.

## Umgebung
Python 3.13.18, Node 22.24.0, npm 10.9.9, Docker 29.10.2, psql 16.16, ffmpeg 6.1.1, ruff 0.16.9, mypy 2.3.1 waren vorhanden. **Nichts installiert oder aktualisiert.** Ohne Produktcode gibt es keine Projektabhängigkeiten; Datenbank und Dienste entstehen mit Phase 0/1.

## Prüfungen
| Prüfung | Ergebnis |
|---|---|
| `tools/check_foundation.py` | bestanden: 10 Agenten, 14 Skills, 0 Fehler |
| Guard-Tests | bestanden: 51 |
| `git diff --check` | bestanden |
| Gegenproben Konsistenzprüfer (QA, an Kopien) | bestanden: 49, danach 13 zur Worktree-Erkennung; die 49 wurden nach der letzten Änderung nicht wiederholt |
| `ruff check --select E9,F` | bestanden |
| `ruff check` (Vorgaberegeln) | **fehlgeschlagen:** 19 Stilfunde (FURB167, PLW1510, EXE001, BLE001), keine Regelauswahl im Projekt |
| mypy (3 Hilfsdateien) | `check_foundation.py` 2 Meldungen, Guard und Tests 0; mit `--check-untyped-defs` Tests 4; Typisierungslücken, keine Laufzeitfehler |
| Unit- und Integrationstests für Produktcode | nicht ausführbar: kein Produktcode |
| Unabhängige Prüfung | nicht gegeben: alle Prüfungen modellintern |

## Architektur-Review (nur lesend)
Runde 1 **FAIL** (1 hoch, 9 mittel, 7 niedrig), Runde 2 PASS WITH FINDINGS (3 mittel, 5 niedrig), Runde 3 ein neuer mittlerer Befund (Löschen fehlte in der Matrix), behoben und bestätigt. Endstand **PASS WITH FINDINGS**.

## Security-Review (nur lesend)
Runde 1 PASS WITH FINDINGS (7 mittel, 5 niedrig), Runde 2 (2 mittel neu), Runde 3 keine mittleren; **kein Veto**. Die danach ergänzten Matrixzeilen (Projekt anlegen, Löschen) hat Security nicht gelesen.

## Offen
- Entscheidungen des Nutzers: Q-16 (Rechtematrix), Q-17 (Links beim Ausscheiden), Q-18 (Höchstlaufzeiten), Q-19 (Güte der Unkenntlichmachung), Q-20 (Kommentieren), Q-21 (Foto-Toleranz).
- Niedrig: 19 ruff-Stilfunde; eine YAML-Fortsetzung nach Leerzeile entgeht der Positivliste; Prüfer-Frontmatter außer `tools` wird nicht geprüft; `check_foundation.py` hat keine eigenen Tests; Guard-Tests kopieren vorhandene Worktrees mit; S-5-Rest und N-2 aus P0-001 sind behandelt, die Grenzen in `RESOURCE_ISOLATION.md` gelten.
- Risiko: Die Netzfreigabe der Cloud-Umgebung enthält projektfremd wirkende Hosts (nur in den Umgebungseinstellungen änderbar).
- NOT VERIFIED: Rückfragen und Hook in interaktiver oder `auto`-Sitzung, Hook-Zeitlimit und `onFailure`, fehlendes `python3` in Claude Code, Start aus Unterverzeichnis, Windows, Python 3.10.
- Alle Sicherheits- und Produktregeln sind Vorgaben; nichts davon ist implementiert.

## Nächster Schritt
Nach Freigabe committen. Dann Q-16 und Q-21 entscheiden und Phase 0 beginnen (Testdaten mit Referenzmaßen und Nutzungsrecht).

## Nachtrag (2026-12-24): Security-Nachprüfung, Q-16, Q-21

### Nachprüfung
Security (frische Instanz): PASS WITH FINDINGS, kein Veto; 1 mittel (Belege und Videowiedergabe fielen unter "Projekt ansehen"), 6 niedrig. Architektur: PASS WITH FINDINGS; 3 mittel (Löschvermerk, Konfliktauflösung, Messbarkeit Q-21), 5 niedrig. QA: PASS WITH FINDINGS. Korrekturen sind eingearbeitet. Alle modellintern.

### Q-16 (offen): Editor sieht Originale, lädt sie nicht herunter
- Nutzen: Ansehen ist für Kalibrierung und Korrektur nötig.
- Risiken: Die Vorschau zeigt Personen, Namen, Adressen und Dokumente ungeschwärzt, bei Rollen je Organisation in allen Projekten. Screenshots und Cache bleiben möglich. Aus Fotos gewonnene Texturen in Editor-Exporten werden bisher nur vor Freigaben unkenntlich gemacht. Fehluploads kann nach dem Vorschlag nur der Owner löschen.
- Empfehlung: bestätigen mit den Auflagen im Abschnitt "Vorschau statt Download"; Unkenntlichmachung auch vor Editor-Export prüfen; Rollen je Projekt getrennt entscheiden.

### Q-21 (offen): Foto-Go
- 100 mm misst die Lage je Wandendpunkt und entscheidet, ob ein Raum zählt (mindestens 60 %). 8 % begrenzt den medianen Längenfehler. Zwei Dimensionen, gemeinsam erfüllbar.
- Nicht eindeutig messbar: Ausrichtung, Referenzgeometrie, Maßart und Grundgesamtheit fehlen. Zählt der Median nur Treffer, ist der Fehler höchstens 200 mm und 8 % ab 2,5 m Wandlänge immer erfüllt.
- Go-Folge: Bei vier unabhängigen Wänden (vereinfachte Annahme) wären je Wand etwa 88 % Treffer nötig. Ein No-Go allein durch die Lage ist plausibel, aber ungemessen.
- Empfehlung: Grenzwerte beibehalten; Ausrichtung wie beim Video (Drehen und Verschieben, kein zusätzlicher Maßstab, Referenzmaß nicht mitwerten), Referenzgrundriss je Raum, Median der Wandlängenfehler über alle zugeordneten Wände, fehlende Wände getrennt; Trefferquote bei 250 mm zusätzlich nur berichten.

### Ruff
19 Funde, kein echter Fehler (FURB167, PLW1510, EXE001: Stil; BLE001: beabsichtigtes Fail-closed im Guard). Nicht behoben: keine Projektvorgabe verlangt sie, und ein Teil berührt den geschützten Guard.

### Vom Lead ergänzte Anforderungen
FR-18 und FR-47 (beide Muss) stammen aus P0-003 und sind noch nicht ausdrücklich vom Nutzer bestätigt.

Zusatz zu Q-16: Aus Fotos gewonnene Texturen sehen Viewer in der Ansicht und Editoren im Export ungeschwärzt, da die Unkenntlichmachung bisher nur vor Freigaben greift. Bei Q-16 mitentscheiden.

### Endstand
Architektur und Security: PASS WITH FINDINGS, kein Veto, keine offenen kritischen, hohen oder mittleren Befunde. Die abschließenden Wortlautkorrekturen hat Security neu gelesen und bestätigt, die Architektur nicht. Endstand vor Commit: 27 geänderte und 2 neue Dateien, HEAD da6ce56.

## Nachtrag (2026-12-24): Q-16, Fototexturen, Q-21, FR-18, FR-47

Frühere Abschnitte bleiben als Stand ihrer Zeit stehen; wo sie abweichen, gilt dieser Nachtrag.

- **Q-16 (Nutzer):** Originale ansehen und laden nur Owner; Editoren nur serverseitige Vorschau; Viewer nur ausdrücklich Freigegebenes; Zugriffe protokolliert; Rollen organisationsbezogen. Fachlich bestätigt, nicht implementiert. Übrige Matrixzeilen bleiben Vorschläge.
- **Fototexturen (Nutzer):** vorläufige Sicherheitsvorgabe, nicht implementiert.
- **Q-21:** Messmethodik als Vorschlag in der Roadmap; offen, kein Foto-Go ohne Bestätigung. Zu bestätigen sind vor allem: fehlende Wände als r = ∞ im Median, zusätzliche Wand lässt den Raum durchfallen, längste Wand als Maßstab.

### Entscheidungsvorlage FR-18 und FR-47 (Q-23)

| | FR-18: Herkunft, Konfidenz, Maßstab sichtbar und bestätigbar | FR-47: Unkenntlichmachung |
|---|---|---|
| Notwendigkeit | Kernversprechen der Vision; ohne Bestätigung greift der Schutz bestätigter Werte selten | Voraussetzung für Freigaben und für Texturen an Editoren und Viewer |
| Technik | UI und API in Phase 2; Modell trägt die Felder schon | Erkennungsmodell, CPU-Worker, Variantenhaltung; Lizenz und Rechenkosten zu prüfen |
| Datenschutz, Sicherheit | zeigt Quellverweise, nur intern, nie in Freigaben | senkt Risiko, garantiert nichts; fail-closed |
| Abhängigkeiten | FR-09, FR-10, FR-11; Konfidenzkalibrierung | Q-19, Q-22, FR-31, FR-46 |
| Bei Ablehnung | Prüfbarkeit entfällt weitgehend | Foto-Texturen nur für Owner, keine foto- oder videobasierten Freigaben (bestehende Regeln gelten weiter) |
| Empfehlung | annehmen | annehmen; Gütekriterium (Q-19) vor Phase 4 |

### Prüfungen zu diesem Nachtrag (modellintern, nicht unabhängig)
- **Architektur:** erst 4 mittel, 5 niedrig (Viewer-Auslieferung, Zuständigkeit für Texturen, Maßstab/Ausrichtung, Wandbildung); Nachprüfung PASS WITH FINDINGS ohne mittlere Befunde.
- **Security:** erst 2 mittel, 5 niedrig (andere Bildinhalte als Texturen, Modell-Metadaten für Viewer); Nachprüfung PASS WITH FINDINGS, kein Veto, keine mittleren Befunde.
- Die letzten niedrigen Punkte sind eingearbeitet, aber nicht erneut geprüft. Q-19 auf P3 vorgezogen.
- Vom Lead über die Nutzervorgabe hinaus: Texturregel auch für alle anderen Bildinhalte aus Fotos und Video; Methodikwerte 5°, 200 mm.
- Endstand vor Commit: 27 geänderte und 2 neue Dateien, HEAD da6ce56.

## Nachtrag (2026-12-24): Quellvideo, Q-21 und erneute Prüfung

- **Nutzerentscheidung:** Quellvideo-Wiedergabe nur Owner; Editoren ohne Wiedergabe und ohne Freigaberecht; Viewer nur ausdrücklich freigegebene, datenschutzgeprüfte Inhalte. Nicht implementiert.
- **Q-21:** Alle Werte, auch 100 mm und 8 %, gelten als nicht freigegeben. Frühere Aussagen, die Grenzwerte stünden fest, sind damit überholt. Offen auch: Ein Raum zählt laut Vorschlag nur bei lauter Treffern, nicht schon bei zugeordneten Wänden.
- **Architektur (neue Instanz, modellintern):** PASS WITH FINDINGS. 3 mittlere Konsistenzbefunde (Phase-3-Werte, Test-Vorbehalt, FR-47) und 2 niedrige behoben. Zur Methodik 5 mittlere und 3 niedrige: als offene Fragen in der Roadmap erfasst, nicht behoben, weil sie Regelentscheidungen verlangen (M3 eingeschlossen).
- **Security (neue Instanz, modellintern):** PASS WITH FINDINGS, kein Veto, 5 niedrige, eingearbeitet. Vorläufig vom Lead: Video-Keyframes nur für Owner.

Nachprüfungen: Security zuletzt PASS (Abschnitt Fototexturen), Architektur ohne neue Widersprüche. Endstand: keine offenen kritischen, hohen oder mittleren Befunde außer den unter Q-21 erfassten Methodikfragen. Die Berichtszeilen selbst sind ungeprüft. 27 geänderte und 2 neue Dateien, HEAD da6ce56.
