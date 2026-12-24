# Produktvision

## Kurzfassung

Eine KI-gestützte Plattform, die aus Grundrissen, Fotos, Videos und Raumscans ein **maßstäbliches, editierbares und in seiner Verlässlichkeit transparentes** Gebäudemodell erzeugt und darauf Innenraumgestaltung ermöglicht.

## Problem

- Immobilien liegen meist nur als Grundriss-Bild, PDF, Fotosammlung oder kurzes Rundgang-Video vor.
- 3D-Modellierung von Hand ist teuer und langsam.
- Reine KI-Visualisierungen sehen überzeugend aus, sind aber geometrisch nicht belastbar.

## Unser Unterschied

Jede Angabe im Modell trägt **Herkunft** und **Konfidenz**. Nutzer sehen, was gemessen, was abgeleitet, was geschätzt und was nur visualisiert ist. KI darf vorschlagen, aber geprüfte Geometrie nicht unbemerkt ändern.

## Zielgruppen (Annahme, zu validieren)

| Gruppe | Hauptnutzen | Priorität |
|---|---|---|
| Makler und Vermarkter | Exposé mit 2D, Dollhouse, Rundgang, möblierten Varianten | erste Zielgruppe |
| Interior-Designer, Home-Stager | Varianten, Möbellisten, Budget | zweite |
| Eigentümer, Käufer, Mieter | „Passt mein Sofa? Wie könnte es aussehen?“ | zweite |
| Bauträger, Verwaltungen | viele Einheiten, Mandantenfähigkeit | später |

Die Priorisierung ist nicht durch Nutzerforschung belegt (siehe [Risiken](../process/RISKS_AND_OPEN_QUESTIONS.md), Q-01).

## Eingaben

1. 2D-Grundrisse (PDF, PNG, JPG)
2. vorhandene Immobilienfotos
3. geführte Smartphone-Aufnahmen
4. Videoaufnahmen von Rundgängen (Upload)
5. native Raumscans (iOS, später Android)

Die Wege sind gleichwertig: Alle münden als prüfbarer Vorschlag in dasselbe Building Model. Gleichwertig heißt nicht gleich genau; die erreichbare Güte je Weg wird in Phase 0 gemessen.

## Produktbereiche

- **Rekonstruktion:** Räume, Wände, Öffnungen, Maße; Zusammenführung mehrerer Quellen.
- **3D-Plattform:** editierbares Modell, 2D-Plan, Dollhouse, begehbare virtuelle Besichtigung (aus dem Modell, nicht als Videowiedergabe), mehrere Etagen und Gebäude.
- **Interior Design:** eigene Kerndomäne; Möbel, Materialien, Licht, Varianten, Budget, KI-Gestaltung.

## Nicht-Ziele (vorerst)

- Kein rechtsverbindliches Aufmaß, keine Wohnflächenberechnung nach WoFlV/DIN 277 mit Gewähr.
- Kein BIM-Autorenwerkzeug, keine Statik, keine Haustechnikplanung.
- Keine Bauantragsunterlagen.
- Kein eigener Möbelhandel.

## Plattformstrategie

Zuerst Web (Desktop-orientiert, responsiv), später native iOS- und Android-Apps. Alle nutzen dasselbe Backend und dasselbe Building Model. SaaS-Abrechnung folgt in Phase 8.

## Erfolgsmaße (Zielwerte sind Hypothesen, in Phase 0 zu kalibrieren)

| Maß | Hypothese |
|---|---|
| Zeit vom Grundriss zum korrigierten 3D-Modell (Wohnung bis 100 m²) | ≤ 15 min |
| Längenfehler nach Kalibrierung aus Grundriss | Median ≤ 2 % |
| Anteil Wände ohne manuelle Korrektur | ≥ 80 % |
| Unbemerkte Geometrieänderungen durch KI | 0 |
