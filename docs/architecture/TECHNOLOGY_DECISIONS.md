# Technologieentscheidungen

Übersicht. Begründungen stehen in den [ADRs](../adr/README.md), Lizenzen im [Lizenzregister](LICENSE_REGISTER.md). Performance- und Genauigkeitsaussagen sind bis zur Messung in Phase 0 Erwartungen, keine Befunde.

## Angenommen (durch den Auftrag vorgegeben oder früh umkehrbar)

| Thema | Entscheidung | ADR |
|---|---|---|
| Wahrheit | eigenes Building Model, getrennt von der Einrichtung | 0002, 0003 |
| Einheiten | Ganzzahl-Millimeter, Z-up | 0004 |
| Eingabewege | Video gleichwertig zu Grundriss, Fotos und Scans | 0013 |
| Agentic Coding | eigenständige, isolierte Organisation | 0012 |

## Vorgeschlagen: braucht Zustimmung des Auftraggebers

| Thema | Vorschlag | ADR |
|---|---|---|
| Systemschnitt | modularer Monolith plus getrennte Worker | 0001 |
| Backend und Daten | Python/FastAPI, PostgreSQL, S3-kompatibler Storage; PostGIS nur bei Bedarf | 0005 |
| Mobile Capture | nativ (Swift, Kotlin) | 0008 |
| Mandanten | gemeinsames Schema mit Row-Level Security | 0009 |
| Lizenzen | Gate vor jeder Abhängigkeit | 0011 |
| Gelöschtes wiedererkennen | Löschvermerke, Konflikt oder Offenlegung | 0014 |
| Modellschema | bis zu echten Daten nur additive Änderungen, dann eingefroren | 0015 |
| Geometrie im Browser | zweite Fassung, massgeblich ist Python | 0016 |
| Backup und Löschintegrität | Löschjournal ausserhalb der Datenbank, Wiederherstellung nur über das Werkzeug | 0017 |
| Verschlüsselung im Ruhezustand | Inhalte in der Anwendung, Datenträger zusätzlich | 0018 |

## Vorgeschlagen: in Phase 0 zu bestätigen

| Thema | Vorschlag | Bestätigt, wenn | ADR |
|---|---|---|---|
| 3D im Web | Three.js über react-three-fiber | Spike erfüllt NFR-02 | 0006 |
| Jobs | Queue in PostgreSQL | Spike deckt Retry, Abbruch, GPU-Routing ab | 0007 |

## Offen (Evaluierung)

Rekonstruktionsverfahren ([ADR-0010](../adr/0010-reconstruction-pipelines.md)), Identity-Provider (Q-09), Cloud und GPU-Anbieter (Q-03), LLM- und Bildanbieter (Q-08), Object-Storage-Produkt für Selbstbetrieb (Q-11).

## Bewertung der genannten Technologien

| Technologie | Eignung | Grenzen und Kosten | Haltung |
|---|---|---|---|
| COLMAP | ausgereifte SfM, gute Posen bei genügend Überlappung | dichte Rekonstruktion braucht GPU; SiftGPU nicht kommerziell; schwach auf texturarmen Wänden | Kandidat, Build ohne SiftGPU und CGAL |
| AliceVision | vollständige Mesh-Pipeline, MPL-2.0 | volle Qualität braucht NVIDIA; Integrationsaufwand höher | Vergleichskandidat |
| OpenMVS | dichte Rekonstruktion | AGPL | ausgeschlossen |
| Feed-forward-Modelle (MapAnything-apache, VGGT-Commercial, DA3) | wenige Bilder, auch bei geringer Überlappung | Maßgenauigkeit unbelegt; GPU-Speicher; Lizenz je Gewicht | Kandidaten |
| Gaussian Splatting (gsplat) | fotorealistische Ansicht | keine editierbare Geometrie | optional, nur Darstellung |
| RoomPlan | parametrische Räume direkt am Gerät | nur iOS mit LiDAR | Hauptweg iOS |
| FFmpeg | Demuxen, Dekodieren, Frames | LGPL-Build nötig; der Ubuntu-Build ist GPL; Patentfragen zu H.264/HEVC offen; große Angriffsfläche | Kandidat in Sandbox |
| ARCore | Posen, Ebenen, Tiefe | kein RoomPlan-Gegenstück; Scene Semantics nur für Außenräume | Rohdatenquelle |
| Three.js | MIT, großes Ökosystem, volle Kontrolle | Editorfunktionen selbst bauen | vorgeschlagen |
| Babylon.js | mehr Engine-Funktionen eingebaut | kleinere React-Anbindung | Alternative bei Spike-Fehlschlag |

Betriebskosten sind noch **nicht** beziffert: GPU-Minuten je Rekonstruktion und LLM-Kosten je Entwurf sind Messaufgaben der Phase 0.
