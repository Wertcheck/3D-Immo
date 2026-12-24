---
name: immo-reconstruction-eval
description: 'Rekonstruktion bewerten: Datensätze, Metriken, Konfidenzkalibrierung, GPU. Laden bei Grundriss-, Foto-, Video- oder Photogrammetriearbeit.'
---

# immo-reconstruction-eval

## Zweck

Verfahren werden nach Messung gewählt, nicht nach Demo.

## Eingaben

- Kandidaten, Datensatz mit Ground Truth und Nutzungsrecht, `docs/architecture/RECONSTRUCTION_ARCHITECTURE.md`

## Arbeitsanweisungen

1. Vor dem Lauf Metriken und Schwellen festschreiben.
2. Grundriss: Wand-/Öffnungs-F1, Raum-IoU, Längenfehler, Korrekturzeit. Fotos: Registrierungsrate, Maßfehler, Abdeckung. Video: Kriterien des Video-Benchmarks in `docs/process/DEVELOPMENT_ROADMAP.md` (Vollständigkeit, Maßfehler, Kamerapfad, Laufzeit, GPU-Speicher, nicht rekonstruierbare und abgelehnte Videos).
3. Code-, Gewichts- und Datensatzlizenz getrennt prüfen; nichtkommerzielle Artefakte höchstens als gekennzeichnete Forschungsbaseline.
4. Konfidenz gegen Ground Truth kalibrieren (Reliability-Kurve).
5. Version, Parameter, Hardware, Laufzeit und Kosten je Lauf protokollieren. Fehlschläge mitberichten.

## Ergebnisse

- Reproduzierbarer Evaluationsbericht mit Empfehlung

## Qualitätskriterien

- Testdaten nie zum Training oder Tunen verwendet
- Metrisch vs. relativ skaliert ist ausgewiesen

## Zugeordnete Agenten

- immo-reconstruction-engineer

## Abhängigkeiten

- immo-dependency-license
- immo-building-model

## Grenzen

- Kein Produkt-Rollout; keine echten Kundendaten ohne Freigabe
