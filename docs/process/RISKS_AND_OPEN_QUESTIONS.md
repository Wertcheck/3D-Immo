# Risiken und offene Fragen

## Risiken

| ID | Risiko | W | A | Gegenmaßnahme | Phase |
|---|---|---|---|---|---|
| R-01 | Vorhandene Exposéfotos reichen nicht für Geometrie | hoch | hoch | Erwartung im Produkt begrenzen; Grundriss als Gerüst | 0 |
| R-02 | Keine kommerziell nutzbaren Trainingsdaten für Grundrisse | hoch | hoch | Datenbeschaffung und Annotation früh planen | 0 |
| R-03 | Beste Vision-Modelle nicht lizenzfähig | mittel | hoch | Lizenz-Gate, Alternativen parallel messen | 0 |
| R-04 | Nutzer halten Schätzungen für Aufmaß | mittel | hoch | Herkunft, Konfidenz, Haftungshinweise | 1 |
| R-05 | GPU- und LLM-Kosten tragen das Preismodell nicht | mittel | hoch | Kosten in P0 messen, Kontingente | 0/8 |
| R-06 | Android deutlich schwächer als iOS | hoch | mittel | getrennte Zusagen | 7 |
| R-07 | Umfang zu groß für die Kapazität | hoch | hoch | Phasen mit Go/No-Go; zuerst Grundriss → Editor | alle |
| R-08 | Datenschutzvorfall mit Wohnungsbildern | niedrig | sehr hoch | Security-Gates, Minimierung | 1 |
| R-09 | Agentenregeln werden nur teilweise technisch erzwungen | mittel | mittel | Guard, Checks, menschliche Freigabe | laufend |
| R-10 | Prüfagenten teilen blinde Flecken mit Autoren | mittel | mittel | menschliche Prüfung bei Kritischem | laufend |
| R-11 | Videos üblicher Nutzer (Schwenks, Stabilisierung, wenig Parallaxe) reichen nicht | hoch | hoch | Benchmark, Aufnahmehilfe, ehrliche Ablehnung | 0/3 |
| R-12 | GPU-Kosten und Laufzeit je Video zu hoch | hoch | hoch | Keyframe-Grenzen, Kontingente, Messung in P0 | 0 |
| R-13 | Codec-Patente oder GPL-Build beim Video-Decoding | mittel | mittel | LGPL-Build, juristische Prüfung | 0 |
| P-01 | Nach einer Backup-Wiederherstellung ist Gelöschtes wieder da, auch widerrufene Freigaben und Rechte; Backup und Dateiablage können auseinanderlaufen | niedrig | hoch | Umgesetzt mit P4-006 ([BACKUP_RESTORE.md](../architecture/BACKUP_RESTORE.md)). Rest: Journal und Schlüssel liegen zunächst auf demselben Rechner, Kopie an zweitem Ort ist Handarbeit. Vor öffentlichem Betrieb: Umfang des Journals und Aufwand sehr vieler Teilungen begrenzen | vor privater Nutzung |
| P-02 | Betriebsschutz fehlt | hoch | hoch | Anmeldung und Verschlüsselung des Datenträgers vor privater Nutzung (Backup umgesetzt, P4-006; Verschlüsselung der Inhalte umgesetzt, P4-007); öffentliche Maßnahmen zurückgestellt, nicht erledigt ([Private-First](DEVELOPMENT_ROADMAP.md#private-first-strategie)) | vor privater bzw. öffentlicher Nutzung |

W = Wahrscheinlichkeit, A = Auswirkung (Einschätzung, nicht gemessen).

## Offene Fragen

| ID | Frage | Braucht | bis |
|---|---|---|---|
| Q-01 | Entschieden am 2026-12-26: zunächst nur private Nutzung durch den Projektinhaber. Offen: Zielgruppe und Markt für eine spätere kommerzielle Nutzung | Mensch | vor öffentlicher Nutzung |
| Q-02 | Team, Budget, Zeitrahmen? | Mensch | P0 |
| Q-03 | Cloud- und GPU-Anbieter, Datenresidenz? | Mensch, Lead | P0 |
| Q-04 | Dachschrägen, Bögen, Split-Level in Schema 1.0? | Lead, geometry | P1 |
| Q-05 | Vorrang automatischer Quellen bei Konflikt | Messung | P0 (Toleranzen), P3 (Rangfolge) |
| Q-06 | Beschaffung, Speicherort und Versionierung von Testdaten mit Ground Truth und Rechten (Git und Cloud-Container ungeeignet) | Mensch | P0 |
| Q-07 | Cross-Plattform-UI für Nicht-Capture-Teile der Apps? | Lead | P7 |
| Q-08 | LLM- und Bildanbieter, Budget je Entwurf | Messung, Mensch | P6 |
| Q-09 | Öffentlicher Identity-Provider: zurückgestellt bis vor öffentlicher Nutzung. Offen: lokale Anmeldung für den privaten Betrieb | Lead, Nutzer | vor privater Nutzung |
| Q-10 | Kennzeichnungs- und Werberecht (KI-Bilder, Exposés) | Juristische Prüfung | P6 |
| Q-11 | Object-Storage für Selbstbetrieb und lokale Entwicklung (ohne MinIO) | platform | P1 |
| Q-13 | Zustimmung zu den vorgeschlagenen ADRs 0001, 0005, 0006, 0007, 0008, 0009, 0011, 0014, 0015, 0016, 0017, 0018; davon bereits danach umgesetzt: alle ausser 0008 (die Lizenzregel aus 0011 gilt vorläufig bereits) | Mensch | Ende P0 |
| Q-14 | Decoder-Build und vorläufige Video-Grenzen (vor dem Benchmark); endgültige Grenzen und H.264/HEVC-Patente | Messung, juristische Prüfung | P0 / P3 |
| Q-15 | Darstellung von Teilergebnissen und unverbundenen Segmenten im Schema 1.0 | Lead, geometry | P1 |
| Q-16 | Entschieden: Originale und Vorschau, Viewer-Zugriff, Rollen je Organisation, Quellvideo-Wiedergabe nur Owner. Offen: übrige Vorschlagszeilen der Rechtematrix, wer für Viewer freigibt | Nutzer | P1 |
| Q-17 | Enden Freigabelinks, wenn ihr Ersteller ausscheidet oder die Rolle verliert? | Nutzer | P4 |
| Q-18 | Höchstlaufzeit von Standard- und Quellvideo-Freigaben | Nutzer, Security | P4 |
| Q-19 | Gütekriterium und Restrisiko der Unkenntlichmachung | Nutzer, Messung, Jurist | P3 |
| Q-20 | Kommentieren als Funktion aufnehmen oder streichen | Nutzer | P4 |
| Q-21 | Vollständige Foto-Messmethodik samt aller Werte freigeben (Roadmap), darunter: Raum zählt nur bei lauter Treffern oder schon bei zugeordneten Wänden | Nutzer | P0, vor der ersten Messung |
| Q-22 | Auch Vorschauen von Originalen für Editoren bereinigen? Vorläufige Texturregel bestätigen | Nutzer | P3 |
| Q-23 | FR-18 und FR-47 als Muss-Anforderungen freigeben | Nutzer | P1 (FR-18), P3 (FR-47) |
| Q-12 | Lizenz dieses Repositories | Mensch | P1 |
