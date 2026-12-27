# Entwicklungsroadmap

Ohne Termine: Teamgröße und Budget sind unbekannt (Q-02). Zielwerte sind Hypothesen; Phase 0 kalibriert sie **vor** den Messungen der Folgephasen. Der Mensch nimmt jede Phase ab (Gate G5).

## Umsetzungsstand

Stand 2026-12-26, Entwicklungsstand ohne Phasenabnahme (Gate G5 steht für alle Phasen aus). Belege: `work/items/`.

| Phase | Umgesetzt | Offen |
|---|---|---|
| 0 | nichts gemessen | echte Pläne, Fotos und Videos, GPU, lizenzierte Modelle; damit alle Go/No-Go |
| 1 | Building Model 1.0, Mandanten, Rollen, Projekte, Uploads, Löschung, Export, CI-Workflow | Anmeldeanbieter (Q-09), Lauf der CI auf GitHub, Referenzlast für p95, Browsertests in der CI |
| 2 | Pipeline für Vektor-PDF und Rasterbilder, Vorschläge mit Übernahme durch den Nutzer, 2D-Korrektur | Abnahme auf ≥ 100 echten Plänen (bisher nur synthetische Messung), Einlinienpläne, weitere Türsymbole |
| 3 | nichts | alles |
| 4 | 2D-Editor, Aussenansicht, Rundgang, Exporte, Freigabelinks | Bildrate auf Referenzgerät (NFR-02), Test mit Personen, vollständiges WCAG-Audit |
| 5 | Katalog, Materialien, Regeln, Licht, Varianten | fachliche Prüfung der Regelwerte, reale Produkte |
| 6 | regelbasierter Vorschlagsgenerator ohne Sprachmodell | Modellanbieter (Q-08), Bewertung durch Fachleute |
| 7 | nichts | alles (Mac, Geräte) |
| 8 | nichts | Abrechnung, Betrieb, Penetrationstest, Backup-Probe, Datenschutzunterlagen |

## Private-First-Strategie

Entscheidung des Projektinhabers vom 2026-12-26:

- Private Nutzung ist das aktuelle Ziel: zunächst ein Nutzer, lokal oder in einer kontrollierten privaten Umgebung, ohne öffentliche Registrierung.
- Kein öffentlicher SaaS-Betrieb ist derzeit freigegeben.
- Mehrbenutzer- und Mandantenfunktionen bleiben erhalten und architektonisch vorbereitet.
- Zusätzliche Betriebsanforderungen (B) werden erst vor einer entsprechenden Nutzung verbindlich. Zurückgestellt heisst nicht erledigt.

### A. Vor privater Nutzung mit eigenen Daten

| Anforderung | Stand |
|---|---|
| Backup von Datenbank und Dateiablage als zusammengehöriger Stand | umgesetzt (P4-006); Schlüssel und Journal getrennt sichern, Kopie an zweitem Ort macht der Betreiber |
| Wiederherstellung nach festem Ablauf, mit Protokoll und Probe | umgesetzt, Probe als Test (P4-006) |
| Gelöschtes bleibt nach einer Wiederherstellung gelöscht (P-01): Löschjournal ausserhalb der Backups, danach anwenden; Frist für alte Backups | umgesetzt ([BACKUP_RESTORE.md](../architecture/BACKUP_RESTORE.md)); Aufbewahrung nach Anzahl (`--keep`), die Zahl legt der Betreiber fest |
| Lokale Anmeldung, sofern die Umgebung nicht anderweitig geschützt ist | fehlt; die Entwicklungsanmeldung stellt jedem Prozess auf dem Rechner Tokens ohne Passwort aus |
| Verschlüsselung gespeicherter Daten oder schriftliche Begründung; für Backups immer | umgesetzt (P4-007) für Inhalte in Datenbank, Ablage und Backups; Metadaten nur mit verschlüsseltem Datenträger, den der Betreiber einrichtet ([ENCRYPTION.md](../architecture/ENCRYPTION.md)) |
| Secret-Verwaltung, sobald externe API-Schlüssel verwendet werden | derzeit keine externen Schlüssel; eigene Schlüssel im verschlüsselten Schlüsselbund (P4-007) |
| Lokale Fehlerprotokollierung | Ausgabe der API vorhanden, keine Ablage oder Rotation |
| Betriebsart ohne `infra/dev` (heute gibt es nur die Entwicklungsumgebung) | fehlt |
| Dauerhafte Sperren je Gebäude ab 10 MB Konfliktständen und 1000 Revisionen beheben | offen |

### B. Vor öffentlicher, gemeinsamer oder kommerzieller Nutzung (zurückgestellt)

Öffentlicher Anmeldeanbieter (Q-09); Kontolöschung, sobald Konten anderer Personen verwaltet werden; Einladungen mit Zustimmung und Selbstaustritt; geprüfte Mehrmandantensicherheit; Kontingente je Organisation und Lasttest; Fristen für Audit und Journal; Überwachung und Alarmierung; Secret-Store; externe Security-Prüfung; TLS-Webserver (nginx-Vorlage ungetestet); Verarbeitungsverzeichnis, AVV und übrige Datenschutzunterlagen; Abrechnung.

Schon ein einziger externer Nutzer oder ein Freigabelink über das Internet fällt unter B. Die Wanderkennung bleibt unabhängig davon ohne Go, bis sie an echten Plänen gemessen ist.

## Abhängigkeiten

```mermaid
flowchart LR
  P0 --> P1 --> P2 --> P4 --> P5 --> P6 --> P8
  P1 --> P3
  P2 --> P3
  P0 --> P3
  P3 --> P7
  P1 --> P7 --> P8
```

Parallel möglich: P2 und die Foto-/Video-Pipeline aus P3 nach P1 (Grundriss-Fusion und Korrekturwerkzeug in P3 setzen P2 voraus); Editor-Grundlagen (P4) gegen Testdaten während P2; Kataloge und Regel-Engine (P5) ab stabilem Modellschema; Datensatzaufbau laufend.

## Phase 0: Proof of Technology

Inhalt: Testdaten mit Ground Truth; Benchmarks Grundriss, Foto und **Video** (unten); Spikes 3D-Editor, Job-Queue, Ankerplatzierung durch LLM, RoomPlan; Kostenmessung.

Abnahme:
- ≥ 30 Grundrisse und ≥ 12 Räume mit Referenzmaßen, Nutzungsrecht dokumentiert.
- ≥ 3 Rekonstruktionskandidaten auf gleichem Testset gemessen, Bericht mit Empfehlung; ADR-0010 auf `Angenommen` oder begründet vertagt.
- Three.js-Spike: ≥ 45 fps (p95) auf Referenzszene; ADR-0006 entschieden.
- Queue-Spike: Jobverkettung, Abbruch, Retry, Idempotenz per Fehlerinjektion belegt; ADR-0007 entschieden.
- Kosten je Rekonstruktion und je KI-Entwurf beziffert.
- LLM-Ankerplatzierung: ≥ 80 % von 30 Aufgaben nach höchstens 3 Iterationen regelkonform.
- RoomPlan- und ARCore-Spike: je ≥ 5 Räume gemessen, Maßfehler berichtet, Export in den Schema-Entwurf.
- Schriftlich festgelegt: Laufzeit- und Kostenbudget je Raum und je KI-Entwurf, API-Referenzlast, Android-Zielwert, Speicherort und Versionierung der Testdaten.
- Video-Benchmark (unten) durchgeführt und berichtet. Go für Video nur, wenn alle Go-Schwellen der Tabelle erfüllt sind (Ressourcen: nur berichtet).
- Go/No-Go je Eingabequelle. Go, wenn der beste lizenzfähige Kandidat erreicht: Grundriss Wand-F1 ≥ 0,80, Öffnungs-F1 ≥ 0,70, Längenfehler Median ≤ 4 %; Foto ≥ 60 % rekonstruierte Räume, Maßfehler Median ≤ 8 % (Foto-Werte nicht freigegeben, Q-21); iOS-Scan Median ≤ 4 %. Sonst entscheidet der Mensch. Wand- und Öffnungs-F1 nach der Treffer-Definition der Phase 2. Foto: Testsatz sind die oben genannten Räume mit geführter Aufnahme; rekonstruiert heißt geschlossener Raumumriss mit allen Wänden nach derselben Definition (**offen**, Q-21: ohne bestätigte Messmethodik unten gibt es kein Foto-Go); Exposéfotos werden getrennt berichtet und zählen nicht für das Go.

Risiken: keine lizenzfähigen Modelle oder Daten; fehlende GPU, Mac, LiDAR-Gerät.

### Foto-Messmethodik (Phase 0): Vorschlag, Q-21 offen

**Nichts in diesem Abschnitt ist freigegeben.** Vorgeschlagene Werte: Endpunktabweichung ≤ 100 mm, Längenfehler Median ≤ 8 %, ≥ 60 % rekonstruierte Räume, Mindestlänge 200 mm, Verschmelzung bis 5°. Ohne ausdrückliche Freigabe der vollständigen Methodik durch den Nutzer gibt es kein Foto-Go.

- **Referenz:** je Raum ein Referenzgrundriss aus Lasermaßen (≥ 10), vor dem Lauf festgeschrieben. Wand = gerade Strecke der Innenkontur des Raumpolygons; Endpunkte = Ecken benachbarter Innenflächen auf Bodenhöhe. Für Referenz und Ergebnis gleich: Öffnungen unterbrechen nicht. Zuerst werden Abschnitte unter 200 mm entfernt und die Nachbarwände bis zu ihrem Schnittpunkt verlängert (bei parallelen Nachbarn bis zur Mitte des Abschnitts), danach benachbarte Abschnitte mit Richtungsunterschied ≤ 5° verschmolzen.
- **Lauf:** eingefrorener Fotosatz und ein vorab festgelegter Lauf (Seed) je Raum, ohne manuelle Korrektur. Liefert er mehrere Räume, zählt der flächengrößte. Ohne geschlossenen Umriss zählt der Raum nicht als rekonstruiert; die erkannten Wandinnenflächen werden trotzdem zugeordnet.
- **Maßstab und Ausrichtung:** Referenzmaß ist die längste Referenzwand (bei Gleichstand die mit den lexikografisch kleinsten Koordinaten; dieselbe Ordnung gilt für die Rohkoordinaten der Kandidatenwand). Jede Ergebniswand in beiden Richtungen ist ein Kandidat: auf das Referenzmaß skalieren, Mittelpunkt und Richtung zur Deckung bringen, zuordnen, einmal starr über alle zugeordneten Endpunkte nachjustieren (kleinste Quadrate, ohne Skalierung), neu zuordnen. Gewählt wird nach den meisten Treffern, dann kleinster Summe e, dann kleinsten Koordinaten der Kandidatenwand. Ohne Ergebniswand fehlen alle Wände.
- **Zuordnung:** eins zu eins mit kleinster Summe von e, ohne Abstandsgrenze; eine falsch liegende Wand gilt deshalb nicht als fehlend, sondern als Nicht-Treffer. Überzählige Referenzwände sind **fehlend**, überzählige Ergebniswände **zusätzlich**.
- **Formeln** je zugeordneter Wand: e = max(|p1 − q1|, |p2 − q2|) in der günstigeren Endpunktreihenfolge; Treffer, wenn e ≤ 100 mm. r = |L_Ergebnis − L_Referenz| / L_Referenz.
- **Trefferquote** T = Treffer / alle Referenzwände aller Räume. Separat ausgewiesen.
- **Median für das Go:** über r aller Referenzwände außer der Maßstabswand; fehlende Wände zählen als r = ∞. Bei gerader Anzahl Mittel der beiden mittleren Werte. Räume ohne Ergebnis zählen mit allen Wänden.
- **Zusätzlich berichtet, ohne Go-Wirkung:** Median nur über zugeordnete Wände, p90, mittlerer vorzeichenbehafteter Längenfehler (systematische Abweichung), Anzahl fehlender und zusätzlicher Wände, Trefferquote bei 250 mm, je Raum. Ausreißer werden nicht entfernt.
- **Rekonstruierter Raum:** geschlossener Umriss, alle Referenzwände Treffer, keine zusätzliche Wand.
- **Abdeckung:** alle ≥ 12 Räume, jede Referenzwand (≥ 4 je Raum); kein Raum wird nachträglich ausgeschlossen.
- **Go** für Foto nur, wenn ≥ 60 % der Räume rekonstruiert sind **und** der Go-Median ≤ 8 % ist. Sonst entscheidet der Mensch.

**Offene Eindeutigkeitsfragen (Q-21, vor einer Freigabe zu entscheiden; die Methodik ist so noch nicht reproduzierbar):**

1. Die skalierende Ergebniswand kann einer anderen als der längsten Referenzwand zugeordnet werden. Ist diese Zuordnung zu erzwingen, und welche Wand fällt dann aus dem Median?
2. Der Maßstabskandidat wird nach der Trefferzahl gegen die gesamte Referenz gewählt. Das ist günstiger als ein einzelnes Referenzmaß. Ist das gewollt?
3. "Außer der Maßstabswand" und "Räume ohne Ergebnis zählen mit allen Wänden": Zählt die Maßstabswand dort mit?
4. Entfernen und Verschmelzen: Reihenfolge, Wiederholung, Ketten von Abweichungen bis 5°, Endpunkte der verschmolzenen Wand, Bedeutung von "parallel", versetzte oder fast parallele Nachbarn.
5. Gleichstände bei beiden Richtungen einer Wand und bei gleicher Zuordnungssumme; Koordinatensystem der Referenz; Toleranz für "gleich lang".
6. Fehlzuordnungen ziehen die Nachjustierung mit.
7. "Flächengrößter Raum" und Vorverarbeitung bei offenem Umriss; Projektion in den Grundriss.
8. "Bester Kandidat" hat kein Auswahlmaß; die Trefferquote enthält die Maßstabswand, der Median nicht.

Grenze der Aussage: Sind die meisten Wände Treffer, ist der 8-%-Median bei üblichen Raummaßen meist erfüllt und trennt wenig; fehlende Wände und Fehler zeigen Trefferquote und Zusatzwerte.

### Video-Benchmark (Phase 0)

Alle Zahlen sind **Zielwerte**, keine gemessenen Ergebnisse.

**Testsatz:** ≥ 40 Videos aus ≥ 12 Räumen, mit Einwilligung und ohne unbeteiligte Personen.

| Dimension | Mindestabdeckung |
|---|---|
| Kameras | ≥ 3 Geräteklassen (iPhone, Android Mittelklasse, Weitwinkel- oder ältere Kamera) |
| Auflösung | 1080p und 4K; 30 und 60 fps |
| Raumgröße | < 10 m², 10–25 m², > 25 m² |
| Licht | Tageslicht, Kunstlicht, dunkel |
| Länge | < 60 s; ≥ 3 Mehrraum-Rundgänge von 3–5 min |
| Bewegung | langsames Umlaufen, schnelle Schwenks, Drehen am Standort, Durchgehen; mit und ohne Stabilisierung |
| Formate | H.264 und HEVC, mindestens je ein HDR-Video und eines mit variabler Bildrate; Dateien an den Grenzen (10 min, 4 GB) |
| Negativfälle | ≥ 10 unvollständige oder schlechte Videos, vorab als solche gelabelt |

**Referenz:** je Raum ein aus ≥ 10 Lasermaßen erstellter Referenzgrundriss mit Wandendpunkten, unabhängig vom Verfahren; für den Kamerapfad vermessene Marker. Ausrichtung nur durch Drehung und Verschiebung über zugeordnete Ecken (kein zusätzlicher Maßstab). Vorab gelabelt als **brauchbar**: Raum vollständig umlaufen, Boden-Wand-Kanten sichtbar, durchgehend erkennbar; sonst **schlecht**. AR-Posen gelten nicht als Ground Truth. Das für den Maßstab verwendete Referenzmaß zählt nicht in die Fehlerauswertung.

| Kriterium | Messung | Zielwert Phase 3 | Go-Schwelle Phase 0 |
|---|---|---|---|
| Vollständigkeit | Anteil Referenzwände nach Video-Trefferdefinition (250 mm, unten), je Raum (brauchbare Videos) | Median ≥ 80 % | ≥ 60 % |
| Maßabweichung | relativer Längenfehler mit einem Referenzmaß | Median ≤ 5 %, p90 ≤ 10 % | Median ≤ 8 % |
| Kamerapfad | Anteil registrierter Keyframes (auf einem für alle Kandidaten gleichen, vorab erzeugten Keyframe-Satz); RMSE an Markern; Anzahl Segmentabbrüche | ≥ 80 %; ≤ 100 mm; berichtet | ≥ 60 %; ≤ 250 mm |
| Verarbeitungszeit | Wandzeit je Videominute auf festgelegter GPU | ≤ 10 min | ≤ 30 min |
| Ressourcen | Spitzen-GPU-Speicher, RAM, Plattenbedarf, Kosten je Video | ≤ 24 GB GPU-Speicher; Rest berichtet | berichtet |
| Nicht rekonstruierbar | Anteil brauchbar gelabelter Videos ohne Ergebnis | ≤ 20 % | ≤ 40 % |
| Ablehnung | schlechte Videos abgelehnt oder gewarnt / gute fälschlich abgelehnt | ≥ 90 % / ≤ 10 % | ≥ 70 % / ≤ 20 % |

Ergebnisse werden je Dimension aufgeschlüsselt, Fehlschläge mitberichtet. **Video-Trefferdefinition** (für Go-Schwelle Phase 0 und Zielwert Phase 3): Eine Wand zählt als Treffer, wenn beide Endpunkte ≤ 250 mm abweichen (entspricht 5 % bei 5 m). Das ist ein Bewertungsmaßstab, kein Messergebnis und keine Genauigkeitszusage. Die 100 mm der Phase 2 gelten nicht für Video; die Werte der Zeile Kamerapfad betreffen die Abweichung an Markern. Der Benchmark läuft durch den geplanten Ingest, nicht auf den Originaldateien. Die GPU wird vor dem ersten Lauf festgelegt und dokumentiert.

## Phase 1: Core-Plattform und Building Model

Inhalt: Repo-Tooling und CI, Auth, Mandanten, Projekte, Asset-Upload, Modellschema 1.0 mit Operationen und Revisionen, lesende 2D-Ansicht.

Abnahme:
- Alle Invarianten als Property-Tests, ≥ 10 000 generierte Fälle ohne Verletzung.
- Cross-Tenant-Tests für 100 % der Endpunkte, 0 Zugriffe.
- Rollen-Negativtests an der API für jede verweigerte Zelle der Rechtematrix, sobald die Funktion entsteht (u. a. Original-Download, Belege, Löschen, Export, Mitglieder, letzter Owner); vom Client gelieferter Operationsautor wird ignoriert. Die Regel zum letzten Owner ist ein Vorschlag (Q-16).
- Gleiche Operationsfolge ergibt gleichen Modell-Hash.
- Löschtest entfernt DB-Einträge und Objekte.
- Datenexport eines Mandanten ist vollständig (Test).
- API p95 < 300 ms bei Referenzlast (in P0/P1 festgelegt).
- CI führt Tests, Typen, Lint, Secret-Scan, Lizenzprüfung und `check_foundation` aus.

Risiken: Schema zu eng (Schrägen, Bögen); verfrühte Abstraktion.

## Phase 2: 2D-Grundrissrekonstruktion

Inhalt: Upload, Pipeline, 2D-Korrekturwerkzeug (FR-09, web).

Abnahme auf getrenntem Testset (≥ 100 Pläne aus ≥ 5 Planstilen):
- Treffer-Definition: Wand, wenn beide Endpunkte ≤ 100 mm abweichen; Öffnung, wenn Typ gleich und Mitte ≤ 150 mm abweicht.
- Wand-F1 ≥ 0,90, Öffnungs-F1 ≥ 0,85 (Vektor-PDF und sauberes Raster getrennt ausgewiesen).
- Längenfehler nach Kalibrierung: Median ≤ 2 %, p90 ≤ 5 %.
- Median Korrekturzeit ≤ 15 min für Wohnungen bis 100 m² (≥ 5 Testpersonen).
- 100 % der Modelle ohne Maßstab als `uncalibrated` gekennzeichnet.
- Herkunft, Konfidenz und Maßstabsstatus je Element sichtbar und bestätigbar (FR-18 (vorbehaltlich Q-23), E2E).
- Ein erneuter Lauf ändert keine manuellen oder bestätigten Werte und legt vom Nutzer Gelöschtes nicht stillschweigend neu an (Test).

Risiken: Stilvielfalt der Pläne; Trainingsdatenlizenzen.

## Phase 3: Foto- und Video-zu-3D

Inhalt: Foto-Pipeline; Video-Upload, Frame-Verarbeitung und Video-Pipeline (FR-40 bis FR-45).

Abnahme:
- Geführte Aufnahme: ≥ 80 % von ≥ 20 Testräumen rekonstruiert (geschlossener Raumumriss, alle Wände nach Treffer-Definition); Maßfehler Median ≤ 5 % mit Referenzmaß. Die Foto-Werte dieser Zeile sind nicht freigegeben (Q-21).
- ≥ 90 % der ungeeigneten Fotosätze werden vor dem Lauf abgelehnt oder gewarnt, höchstens 10 % der geeigneten.
- Fusion verändert 0 bestätigte oder manuelle Werte und legt 0 bewusst gelöschte Elemente neu an.
- Behaltene Keyframes sind bei Erzeugung unkenntlich gemacht (FR-47 (vorbehaltlich Q-23), Test; Gütekriterium offen, Q-19).
- Video: Zielwerte des Video-Benchmarks auf getrenntem Testsatz (≥ 20 Räume); 0 Tonspuren und Standortdaten in Projektdaten und Backups, Quarantäne nach spätestens 24 h leer (Test); abgebrochene Uploads werden fortgesetzt.
- Laufzeit und Kosten je Raum innerhalb des in P0 gesetzten Budgets.

Risiken: texturarme Räume; GPU-Kosten.

## Phase 4: 3D-Editor

Abnahme:
- 2D, Dollhouse, Rundgang; mehrere Etagen und Gebäude.
- Alle Korrekturoperationen mit Undo/Redo (E2E).
- NFR-02 erfüllt; ab 360 px ansehbar.
- ≥ 4 von 5 Testpersonen lösen drei Korrekturaufgaben ohne Hilfe.
- glTF- und PDF/SVG-Export validiert.
- Originale und Fototexturen (verpflichtende künftige Abnahmetests, nicht ausgeführt; gelten ab der Phase, in der die Funktion entsteht; Texturregel vorläufig, Q-22): der Original-Video-Upload ist auch für Owner nicht abrufbar; Vorschauen ohne EXIF, Textebene und Anhänge und nie über der Höchstauflösung; Editor erhält keine Video-Keyframes; Editor erhält Vorschau, aber auf keinem Weg das Original (API, Objekt-URL, Export, Cache, Vorschaubild, Metadaten); Editor und Viewer können das Quellvideo auf keinem Weg abspielen (Stream, Ausschnitt, Einzelbildfolge, Vorschaubild); Viewer sieht nur ausdrücklich Freigegebenes; fremder Mandant erhält nichts; jeder Zugriff steht im Audit-Log; Editor und Viewer erhalten nur `cleared`-Darstellungen (auch Vertex- und Punktfarben, Splats, Renderings, Keyframes, LOD); kein Original über Speicherpfad, Worker-URL, Datenexport oder KI-Versand; Viewer-API liefert weder Building Model noch Quell-IDs, Zeitbereiche oder Belege; Rücknahme von `cleared` invalidiert Cache, Exporte und Freigaben; bei `unchecked`, `failed`, Bereinigungsfehler oder Zeitüberschreitung Ersatzmaterial; neue Quellversion setzt den Status zurück; Exporte und Freigaben ohne Originaltexturen; Rollenentzug wirkt auch gegen Caches.
- Freigabelinks: Ablauf und Widerruf getestet; negative Tests belegen, dass über einen Link weder Original-Video-Upload, Quellvideo, Frames, Keyframes, Original-Fotos, Original-Grundrisse, Punktwolken, Quell-Metadaten noch nicht ausgewählte Inhalte oder fremde Mandanten erreichbar sind (FR-31). Falls FR-46 umgesetzt wird: zusätzlich Tests für Rolle, Ablauf, Widerruf und Sperre ohne Unkenntlichmachung. Unkenntlichmachung vorbehaltlich Q-23; ohne sie gibt es keine solchen Freigaben.
- **Rollen bei Freigaben (vor der Produktfreigabe verpflichtend; 1 bis 4 seit 2026-12-25 als API-Tests vorhanden, 5 offen; geprüft wird die serverseitige Durchsetzung an der API, nicht nur die Oberfläche):**
  1. Viewer versucht, einen Freigabelink zu erstellen: verweigert.
  2. Viewer versucht, einen bestehenden Freigabelink zu widerrufen: verweigert.
  3. Nach jedem unberechtigten Versuch sind die bestehenden Freigaben unverändert.
  4. Owner und Editor können Standard-Freigabelinks erstellen und widerrufen.
  5. Falls FR-46 umgesetzt wird: Die separate Quellvideo-Freigabe autorisieren und widerrufen kann nur der Owner; Editor und Viewer werden verweigert, die Freigabe bleibt unverändert.
- Weitere Freigabetests (künftige QA-Anforderung, vor der Produktfreigabe verpflichtend, nicht ausgeführt): Exporte, Metadaten und Speicherpfade eröffnen keinen Weg zu Quellen; signierte Datei-URLs sind nach 5 Minuten ungültig; Löschen von Inhalt, Quelle, Projekt oder Mandant beendet Freigaben sofort; Token erscheinen nicht in Logs; ohne wirksame Unkenntlichmachung keine Freigabe foto- oder videobasierter Inhalte (FR-47 (vorbehaltlich Q-23)).
- 2D- und Verwaltungsoberflächen ohne offene WCAG-2.2-AA-Verstöße im automatisierten und manuellen Audit.

Risiken: Editoraufwand unterschätzt.

## Phase 5: Interior-Design-System

Abnahme:
- ≥ 100 Katalogobjekte und ≥ 50 Materialien mit Lizenznachweis (100 %).
- 0 akzeptierte Verstöße gegen harte Regeln in der Testsuite.
- Lichtquellen setzen und ändern (E2E).
- Varianten und Vorher-Nachher; Geometrie-Hash bleibt bei Einrichtungsaktionen unverändert.

Risiken: Asset-Beschaffung.

## Phase 6: KI-Interior-Design

Abnahme auf ≥ 50 Testaufträgen:
- 100 % der übernehmbaren Vorschläge ohne harte Regelverletzung.
- ≥ 70 % von der Mehrheit von ≥ 3 Fachbewertern als brauchbar eingestuft.
- Budgetsumme entspricht in 100 % der Fälle den Katalogpreisen; Überschreitung wird gemeldet.
- 0 Änderungen an Geometrie oder `locked`-Objekten, auch bei adversarialen Eingaben.
- Kosten und p95-Dauer je Entwurf im Budget; KI-Bilder gekennzeichnet.

Risiken: Qualität subjektiv; Anbieterabhängigkeit; Kosten.

## Phase 7: Native Mobile Capture

Abnahme:
- iOS: Maßfehler Median ≤ 3 % auf ≥ 10 Räumen mit LiDAR-Gerät.
- Android: eigener, in P0/P3 festgelegter Zielwert auf ≥ 3 Gerätemodellen.
- Abgebrochene Uploads werden fortgesetzt (Test).
- Beide Plattformen erzeugen schema-valide Capture-Pakete.

Risiken: Android-Lücke; Gerätefragmentierung; App-Store-Prüfung.

## Phase 8: Professionelle SaaS-Plattform

Abnahme:
- Abrechnung und Kontingente mit Abgleichtest.
- Externer Penetrationstest ohne offene kritische/hohe Befunde.
- Wiederherstellung aus Backup geprobt; RPO und RTO festgelegt und erreicht; gelöschte Daten und widerrufene Freigaben bleiben danach entfernt (Test).
- Datenschutzunterlagen juristisch geprüft.

Risiken: Zahlungs- und Steuerthemen; Betrieb.

Hinweis: Security, Datenschutz und Mandantentrennung beginnen in Phase 1, nicht erst in Phase 8. Ein externer Testbetrieb mit echten Kundendaten braucht vorher die Datenschutzunterlagen.
