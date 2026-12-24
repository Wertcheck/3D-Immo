# Anforderungen

Priorität: **M** = Muss, **S** = Soll, **K** = Kann; **(vorgeschlagen)** = noch ohne Produktfreigabe (Q-23). Phase siehe [Roadmap](../process/DEVELOPMENT_ROADMAP.md).

## Funktional

### Eingabe und Rekonstruktion

| ID | Anforderung | Prio | Phase |
|---|---|---|---|
| FR-01 | Upload von Grundrissen (PDF, PNG, JPG) mit Format-, Größen- und Inhaltsprüfung | M | 2 |
| FR-02 | Maßstabskalibrierung durch Referenzmaß oder erkannte Bemaßung; ohne Maßstab wird das Modell als unkalibriert gekennzeichnet | M | 2 |
| FR-03 | Erkennung von Wänden, Räumen, Türen, Fenstern mit Konfidenz | M | 2 |
| FR-04 | Upload vorhandener Fotos; Eignungsprüfung mit verständlicher Rückmeldung | M | 3 |
| FR-05 | Geführte Fotoaufnahme (Web zuerst, nativ später) | S | 3/7 |
| FR-06 | Rekonstruktion aus Fotos mit ausdrücklicher Angabe, ob metrisch oder nur relativ skaliert | M | 3 |
| FR-07 | Fusion mehrerer Quellen ohne Überschreiben manueller Korrekturen; Konflikte sichtbar | M | 3 |
| FR-09 | 2D-Korrekturwerkzeug für erkannte Wände, Öffnungen und Maßstab mit Undo/Redo | M | 2 |
| FR-08 | Import nativer Raumscans | M | 7 |
| FR-40 | Video-Upload (MP4, MOV; H.264, H.265/HEVC) mit Inhalts-, Größen-, Dauer- und Codecprüfung, wiederaufnehmbar | M | 3 |
| FR-41 | Asynchrone Frame-Extraktion und Keyframe-Auswahl mit Erkennung von Duplikaten, Unschärfe und zu geringer Überlappung | M | 3 |
| FR-42 | Rekonstruktion aus Video mit Kamerapfad; Ergebnis als Proposal im Building Model mit Herkunft (Video, Zeitbereich), Konfidenz und Maßstabsstatus | M | 3 |
| FR-43 | Verständliche Rückmeldung bei unzureichenden Videos; Teilergebnisse werden als unvollständig gekennzeichnet | M | 3 |
| FR-44 | Maßstab aus Referenzmaß, Grundriss oder geeigneten Sensordaten; ohne diese `uncalibrated` | M | 3 |
| FR-45 | Fusion von Video mit Fotos und Grundriss ohne Überschreiben bestätigter Werte | M | 3 |

### Modell, Editor, Darstellung

| ID | Anforderung | Prio | Phase |
|---|---|---|---|
| FR-10 | Versioniertes Building Model mit Gebäude, Etagen, Räumen, Wänden, Öffnungen, Materialien, Maßen | M | 1 |
| FR-18 | Herkunft, Konfidenz und Maßstabsstatus je Element sichtbar; Werte und Maße durch den Nutzer bestätigbar | M (vorgeschlagen) | 2 |
| FR-11 | Manuelle Geometriekorrektur mit Undo/Redo | M | 4 |
| FR-12 | 2D-Grundrissansicht | M | 1 (lesend), 4 (editierend) |
| FR-13 | 3D-Dollhouse | M | 4 |
| FR-14 | Virtueller Rundgang | M | 4 |
| FR-15 | Mehrere Etagen und Gebäude je Projekt | M | 1 (Modell), 4 (UI) |
| FR-16 | Export: glTF, 2D-Plan als PDF/SVG | S | 4 |
| FR-17 | Export IFC und USDZ | K | 8 |

### Interior Design

| ID | Anforderung | Prio | Phase |
|---|---|---|---|
| FR-20 | Möbel hinzufügen, entfernen, verschieben, drehen, variieren | M | 5 |
| FR-21 | Materialien, Farben, Böden, Wandoberflächen | M | 5 |
| FR-22 | Beleuchtung konfigurieren | S | 5 |
| FR-23 | Generischer Möbelkatalog mit geprüften Lizenzen | M | 5 |
| FR-24 | Reale Produktkataloge | K | 8 |
| FR-25 | KI-Raumgestaltung als prüfbarer Vorschlag (Diff), nie direkt wirksam | M | 6 |
| FR-26 | Varianten und Vorher-Nachher-Vergleich | M | 5/6 |
| FR-27 | Budgetplanung | S | 6 |
| FR-28 | Kennzeichnung KI-generierter Bilder | M | 6 |

### Plattform

| ID | Anforderung | Prio | Phase |
|---|---|---|---|
| FR-30 | Benutzer, Organisationen, Projekte, Rollen (Owner, Editor, Viewer) | M | 1 |
| FR-31 | Freigabelinks mit Ablauf und Widerruf, nur für einzeln ausgewählte abgeleitete Inhalte (3D-Modell, Besichtigung, Renderings, Grundrisse); nie Original-Video-Upload oder Quellvideo | S | 4 |
| FR-46 | Freigabe des bereinigten Quellvideos nur als separater, ausdrücklich autorisierter, befristeter und widerrufbarer Vorgang; autorisieren und widerrufen ausschließlich der Owner | K | 4 |
| FR-47 | Unkenntlichmachung von Gesichtern und lesbaren Dokumenten; ohne wirksame Unkenntlichmachung keine Freigabe foto- oder videobasierter Inhalte; Keyframes, die als Beleg bleiben, werden schon bei Erzeugung unkenntlich gemacht | M (vorgeschlagen) | 3 (Keyframes), 4 (Freigaben) |
| FR-32 | Abrechnung, Kontingente | M | 8 |

## Nicht-funktional

| ID | Anforderung | Messung |
|---|---|---|
| NFR-01 | Mandantentrennung in API, Datenbank und Object Storage | automatisierte Cross-Tenant-Tests, 0 Treffer |
| NFR-02 | Editor flüssig: ≥ 45 fps (p95-Framezeit ≤ 22 ms) bei Referenzwohnung 100 m², 60 Objekte, Mittelklasse-Laptop | Performance-Test |
| NFR-03 | API p95 < 300 ms für Modell-Lese- und Schreiboperationen (ohne Jobs) | Lasttest |
| NFR-04 | Jobs idempotent, wiederholbar, mit Status und Abbruch | Fehlerinjektionstest |
| NFR-05 | Nutzbar ab 360 px Breite (Ansehen, leichte Bearbeitung) | E2E auf Viewports |
| NFR-06 | DSGVO: Löschung, Export, Datenresidenz EU, Datenminimierung | Security-Review, Löschtest |
| NFR-07 | Barrierearme Bedienung der 2D-/Verwaltungsoberflächen (WCAG 2.2 AA als Ziel) | Audit |
| NFR-08 | Deterministische Modelloperationen: gleiche Eingabe, gleicher Modell-Hash | Property-Tests |
| NFR-09 | Nur Abhängigkeiten und Modellgewichte mit geklärter kommerzieller Lizenz im Produkt | Lizenzprüfung als Gate |
| NFR-10 | Video: Ton, Standort und Metadaten werden nur in der befristeten Quarantäne (≤ 24 h, ohne Backup) gehalten und nie in Projektdaten übernommen; bereinigte Videos sind jederzeit löschbar | Upload-, Spuren- und Löschtest |
