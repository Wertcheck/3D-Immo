# Mobile-Architektur

Status: Plan. Umsetzung ab Phase 7; Machbarkeits-Spikes in Phase 0. Entscheidung: [ADR-0008](../adr/0008-native-mobile-capture.md).

## Stufen

1. **Responsive Web (ab Phase 1):** ansehen, leichte Bearbeitung; ab Phase 3 Foto- und Video-Upload über die Kamera-Funktion des Browsers (ohne Sensordaten, daher ohne eigenen Maßstab).
2. **Native Capture-Apps (Phase 7):** Raumscan, geführte Aufnahme, Offline, Upload-Wiederaufnahme.
3. **Weitere native Funktionen:** AR-Vorschau von Möbeln (später).

## iOS

- RoomPlan liefert parametrische Wände, Öffnungen und Objektboxen, **nur auf Geräten mit LiDAR**. Geräte ohne LiDAR nutzen die geführte Fotoaufnahme (ARKit-Posen).
- Swift / SwiftUI.

## Android

- Es gibt **kein Gegenstück zu RoomPlan**. ARCore liefert Posen, Ebenen und Tiefe; die Raumgeometrie muss selbst abgeleitet werden.
- Kotlin / Jetpack Compose.
- Folge: Android erreicht die iOS-Scanqualität nicht automatisch. Funktionsumfang und Genauigkeitsangaben werden je Plattform getrennt ausgewiesen.

## Gemeinsames Capture-Paket

Beide Apps liefern dasselbe versionierte Format an das Backend:

| Bestandteil | Inhalt |
|---|---|
| Manifest | Schemaversion, Gerät, OS, App, Sensorik (LiDAR ja/nein) |
| Bilder | mit Intrinsik, Pose, Zeitstempel |
| Video | optional, ohne Ton, mit Pose und Intrinsik je Frame (ARKit/ARCore), falls verfügbar |
| Tiefe / Mesh | optional |
| Parametrischer Scan | optional (RoomPlan), als Rohdaten mitgeliefert |
| Qualität | Tracking-Zustand, Abdeckung, Unschärfe |

Die Übersetzung ins Building Model passiert **serverseitig**, damit sie verbesserbar und für alle Clients gleich ist.

## Anforderungen an die Aufnahmeführung

Live-Rückmeldung zu Abdeckung, Tempo, Licht und Unschärfe; Abbruch und Fortsetzen; Hinweis auf Personen und Dokumente im Bild; Upload verschlüsselt und wiederaufnehmbar.

## Offene Punkte

Mehrraum- und Mehretagen-Zusammenführung, Spiegel und Glasflächen, Mindestgeräte, Cross-Plattform-UI für Nicht-Capture-Bildschirme (Q-07).
