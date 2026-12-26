# Rekonstruktionsarchitektur

Status: Entwurf. Umgesetzt ist nur eine Grundriss-Pipeline ohne gelernte Modelle (`services/workers/floorplan`, kein Go, nur synthetisch gemessen); Foto und Video fehlen. Kein Verfahren ist ausgewählt ([ADR-0010](../adr/0010-reconstruction-pipelines.md)).

## Grundmuster

```mermaid
flowchart LR
  I[Quelle] --> V[Validierung] --> P[Pipeline im Worker] --> C[Kandidat: Elemente, Herkunft, Konfidenz]
  C --> F[Fusion mit Modellstand] --> R[Proposal] --> U[Prüfung durch Nutzer] --> M[Building Model Revision]
```

Jede Pipeline hat denselben Vertrag: `Eingaben + Parameter → ReconstructionCandidate + QualityReport + Artefakte`. So bleiben Verfahren austauschbar und vergleichbar.

## Pipeline 1: 2D-Grundriss

1. PDF klassifizieren: **Vektor** (Linien und Texte direkt auslesen, pypdfium2) oder **Raster**.
2. Raster: Entzerren, Segmentierung (Wände, Öffnungen, Räume), OCR für Bemaßung und Raumnamen.
3. Vektorisierung zu Wandachsen und Knoten, Topologiebereinigung.
4. Maßstab: erkannte Bemaßung, sonst Referenzmaß vom Nutzer, sonst `uncalibrated`.
5. Korrekturoberfläche mit markierten Unsicherheiten.

Risiko: Die bekannten Datensätze sind überwiegend nichtkommerziell. Für ein eigenes Modell braucht es lizenzierte oder selbst annotierte Daten (R-02).

## Pipeline 2: Fotos

Zwei Fälle mit sehr unterschiedlicher Erwartung:

| Fall | Erwartung |
|---|---|
| Vorhandene Exposéfotos (wenige, weitwinklig, bearbeitet, kaum Überlappung) | oft **keine** verlässliche Geometrie; realistisch: Raumzuordnung, Merkmale, grobe Schätzung als Ergänzung zum Grundriss |
| Geführte Aufnahme (viele, überlappend, mit Posen) | Rekonstruktion möglich; Genauigkeit ist zu messen |

Bausteine: Eignungsprüfung (Unschärfe, Überlappung), SfM (COLMAP) oder Feed-forward-Modell, Tiefenschätzung, semantische Segmentierung, Ebenen- und Manhattan-Schätzung, Ableitung parametrischer Elemente.

**Maßstab:** Monokulare SfM ist nur relativ skaliert. Metrisch wird sie durch Gerätetiefe, AR-Posen, Referenzmaß oder Grundriss. Geschätzte Metrik aus Modellen gilt als `ai_estimate`.

**Grundgrenzen:** texturlose Wände, Spiegel, Glas, verdeckte Ecken durch Möbel.

## Pipeline 3: Gerätescans (Phase 7)

Capture-Paket ([MOBILE_ARCHITECTURE.md](MOBILE_ARCHITECTURE.md)) → Übersetzung nach Modellschema → Mehrraum-Registrierung → Proposal.

## Pipeline 4: Video (Phase 3, Benchmark in Phase 0)

Video nutzt denselben Pipeline-Vertrag und endet wie alle Wege in einem Proposal.

```mermaid
flowchart LR
  U[Upload] --> Q[Quarantäne und Prüfung] --> T[Bereinigen ohne Ton und Standort] --> K[Frames und Keyframes] --> P[Posen und Trajektorie] --> D[Tiefe / MVS] --> G[Ebenen und Elemente] --> C[Kandidat mit Qualität] --> R[Proposal]
```

### Upload und Verarbeitung

Grenzen sind **Vorschläge** und in Phase 0 zu prüfen.

| Punkt | Vorschlag |
|---|---|
| Container, Codecs | MP4, MOV mit H.264 oder H.265/HEVC (8 und 10 Bit); andere abgelehnt, WebM/VP9 und AV1 offen |
| Grenzen | ≤ 4 GB, ≤ 10 min je Datei, ≤ 4096 × 2160, ≤ 60 fps; mehrere Clips je Projekt |
| Upload | mehrteilig, wiederaufnehmbar, Prüfsumme; Verarbeitung nur als Job |
| Zeit und Metadaten | Positivliste technischer Felder: Zeitstempel je Frame (variable Bildrate beachten), Rotation, Auflösung, Bildrate, Farbraum, Brennweite falls vorhanden. Alles andere wird verworfen |
| Farbe | HDR wird beim Frame-Export auf SDR abgebildet |
| Bereinigung | bevorzugt Stream-Copy nur der Videospur (keine Neukodierung, Zeitstempel bleiben); wo das nicht geht, Neukodierung in ein in Phase 0 festgelegtes Format eines LGPL-Builds (Q-14) |

- **Frame-Extraktion:** nur nach bestandener Prüfung, in der Sandbox.
- **Keyframes:** Auswahl nach Schärfe, Bewegung und Überlappung; Duplikate und Standbilder verwerfen; Obergrenze je Raum und Video.
- **Überlappung:** Anzahl und Verteilung der Merkmalskorrespondenzen zwischen Nachbarn; Lücken teilen die Trajektorie in Segmente, die nicht stillschweigend verbunden werden. Jedes nicht registrierte Segment ist ein eigener Kandidat mit eigenem Maßstab; in eine Etage wird es erst nach Ausrichtung und Kalibrierung übernommen. Teilergebnisse setzen `completeness = partial`.
- **Kamerabewegung:** Reines Drehen am Standort liefert keine Parallaxe und wird als ungeeignet erkannt; schnelle Schwenks, Rolling Shutter und Zoom oder Linsenwechsel werden markiert.
- **Stabilisierung:** Elektronische Stabilisierung verschiebt die Intrinsik je Frame. Die Aufnahmehilfe empfiehlt, sie abzuschalten; sonst Selbstkalibrierung je Segment und niedrigere Konfidenz. Wirkung in Phase 0 messen.

### Rekonstruktion

1. Kameratrajektorie: SfM bzw. visuelle Odometrie mit Schleifenschluss, alternativ Feed-forward-Modelle ([ADR-0010](../adr/0010-reconstruction-pipelines.md)).
2. Dichte Geometrie: MVS/Photogrammetrie, ergänzt durch Depth Estimation in texturarmen Bereichen. Geschätzte Tiefe zählt als `ai_estimate`.
3. Ableitung von Wänden, Öffnungen, Böden, Decken; Möbel verdecken Wände, Verdecktes wird nicht als gesichert ausgegeben.
4. Maßstab: Video allein ist nur relativ. Metrisch durch Referenzmaß (zwei markierte Punkte oder gedruckter Marker), Grundriss oder Sensordaten (AR-Posen, Gerätetiefe, erst mit nativer Aufnahme).
5. Fusion mit Fotos und Grundrissen nach den Regeln unten.
6. Qualität: unzureichende Aufnahmen werden abgelehnt oder als Teilergebnis gekennzeichnet; Konfidenz je Element.

### Ausgabe

Editierbares Modell, daraus 2D-Grundriss, Dollhouse und begehbare Besichtigung. Jedes Element verweist auf Video und Zeitbereich. Punktwolke, Mesh und Frames sind Belege, keine Wahrheit. Generative Visualisierung ändert keine Geometrie; der Interior Scene Graph bleibt getrennt und wird von der Rekonstruktion nicht beschrieben.

## Fusion

- Zuordnung von Elementen über räumliche Nähe und Typ, Ausrichtung über vom Nutzer bestätigbare Ankerpunkte.
- Vorrangregeln aus [BUILDING_MODEL.md](BUILDING_MODEL.md); Abweichung über Toleranz → `Conflict`, keine stille Mittelung.
- Erneute Läufe erzeugen Proposals und fassen weder bestätigte noch manuelle Werte noch bewusste Löschungen an (Invariante 6 in [BUILDING_MODEL.md](BUILDING_MODEL.md)).

## Qualität und Unsicherheit

Je Lauf: Abdeckung, Anteil unsicherer Elemente, Maßstabsstatus, Warnungen, Pipeline-Version. Konfidenzen werden je Pipeline gegen Ground Truth kalibriert. Ohne Kalibrierung zeigt die UI nur `prüfen` oder `ok`, keine Prozentzahl.

## GPU-Verarbeitung

Worker in Containern, je Pipeline ein Image mit fixierten Gewichten (Prüfsumme). Kein DB-Zugang; Ein- und Ausgabe über signierte Objekt-URLs. Autoskalierung bis null; Timeouts und Kostenmessung je Job.
