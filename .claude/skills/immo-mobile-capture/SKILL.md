---
name: immo-mobile-capture
description: 'RoomPlan, ARKit, ARCore und das gemeinsame Capture-Paket. Laden bei nativer Aufnahme oder Scan-Import.'
---

# immo-mobile-capture

## Zweck

Beide Plattformen liefern ein gemeinsames, ehrliches Capture-Format.

## Eingaben

- `docs/architecture/MOBILE_ARCHITECTURE.md`, Gerätematrix

## Arbeitsanweisungen

1. Fähigkeiten zur Laufzeit prüfen; ohne LiDAR auf Fotoaufnahme zurückfallen.
2. Rohdaten mitschicken; Modellübersetzung serverseitig.
3. Android nicht als RoomPlan-gleichwertig darstellen.
4. Nur auf echten Geräten gemessene Genauigkeit berichten; Simulator-Ergebnisse kennzeichnen.
5. Berechtigungen minimal; Upload verschlüsselt und wiederaufnehmbar.

## Ergebnisse

- Capture-Schema, Prototyp oder Gerätemessung

## Qualitätskriterien

- Gerät, OS und Bedingungen je Messung dokumentiert

## Zugeordnete Agenten

- immo-mobile-engineer

## Abhängigkeiten

- immo-building-model
- `docs/architecture/SECURITY_PRIVACY.md`

## Grenzen

- In Linux-Cloud-Sitzungen keine iOS-Builds möglich
