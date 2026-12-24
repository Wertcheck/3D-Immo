# P0-000: Projektfundament

- Status: done
- Rolle: immo-lead-architect (Hauptsitzung)
- Phase: 0

## Ziel
Technisches und organisatorisches Fundament einer KI-gestützten Immobilien-3D- und Interior-Design-Plattform. Keine Produktfunktionen.

## Anforderungen an das Ergebnis
- Eingaben: 2D-Grundrisse (PDF/PNG/JPG), vorhandene Fotos, geführte Smartphone-Aufnahmen, native Scans (iOS, Android).
- Rekonstruktion: Räume, Wände, Türen, Fenster, Geometrie, Photogrammetrie, Tiefe, Semantik, Fusion, Qualität und Unsicherheit.
- 3D: maßstäblich, editierbar, 2D-Plan, Dollhouse, Rundgang, mehrere Etagen und Gebäude, manuelle Korrekturen.
- Interior als eigene Kerndomäne: editierbare Möbel, Materialien, Licht, KI-Gestaltung, generische und reale Kataloge, Varianten, Vorher-Nachher, Budget.
- Plattform: responsive Web zuerst, später native Apps, gemeinsames Backend und Modell, Benutzer/Projekte/Rechte, später SaaS.
- Architektur auch für: API, Authentifizierung, Mandanten, Versionierung, Export, Security, Datenschutz, Monitoring, Skalierung, GPU-Worker. Technologien kritisch nach Eignung, Genauigkeit, Lizenz, Performance, Hardware, Wartbarkeit, Skalierbarkeit, Integration, Kosten begründen.
- Building Model: Gebäude, Etagen, Räume, Wände, Türen, Fenster, Geometrie, Materialien, Maße, Herkunft, Konfidenz, Korrekturen, Versionen; getrennt von Einrichtung; KI ändert geprüfte Geometrie nicht unbemerkt.
- Eigene Agenten (je: Rolle, Aufgaben, Abgrenzung, Befugnisse, Skills, Schnittstellen, Qualität, Berichte, Eskalation; dauerhaft oder bei Bedarf) und eigene Skills (je: Zweck, Anweisungen, Eingaben, Ergebnisse, Qualität, Agenten, Abhängigkeiten, Grenzen).
- Orchestrierung: Verteilung, Parallelisierung, Übergaben, Konflikte, Freigaben, unabhängige Prüfung, Security-Veto, QA-Gates, Eskalation, Git-Grenzen; Stufen Analyse/Entscheidung/Implementierung/Test/Prüfung/Freigabe getrennt.
- Ressourcenisolation: keine operative Nutzung oder Belegung von Agenten, Skills, Sessions, Queues oder Ressourcen anderer Projekte.
- Roadmap Phase 0-8 mit Abhängigkeiten, Parallelität, Risiken, messbaren Abnahmekriterien.

## Erlaubte Schreibpfade
Gesamtes Repository. Keine Commits, kein Push.

## Nachtrag (2026-12-24, P0-003)
Der Stand wurde nach ausdrücklicher Nutzerfreigabe als `da6ce56` committet; der Status war seitdem überholt. Prüfbefunde und ihre Behebung: `../P0-001-video-guard/` und folgende Aufträge.
