---
name: immo-security-privacy
description: 'Security- und Datenschutzprüfung für Uploads, Mandanten, KI-Werkzeuge und Personenbezug. Laden bei Entwurf oder Prüfung betroffener Änderungen.'
---

# immo-security-privacy

## Zweck

Risiken früh erkennen und das Security-Veto begründen.

## Eingaben

- Diff oder Entwurf, `docs/architecture/SECURITY_PRIVACY.md`

## Arbeitsanweisungen

1. Datenfluss und Vertrauensgrenzen der Änderung benennen.
2. Prüfen: Objektautorisierung, RLS, Uploadparsing (bei Video auch Tonspur, Standortdaten, Decoder-Sandbox, Ressourcengrenzen), signierte URLs, Geheimnisse, Logs ohne Personenbezug, Löschpfad, Werkzeugrechte, Drittanbieter.
3. Befunde mit Schweregrad `kritisch`, `hoch`, `mittel`, `niedrig`, Fundstelle, Ausnutzungsszenario und Abhilfe.
4. Kritisch oder hoch = Veto. Nur beheben lassen oder durch den Menschen schriftlich akzeptieren.

## Ergebnisse

- Prüfbericht mit Verdikt `pass`, `pass-with-findings`, `veto`

## Qualitätskriterien

- Jeder Befund ist an Datei oder Dokumentstelle belegt

## Zugeordnete Agenten

- immo-security-reviewer

## Abhängigkeiten

- immo-independent-review

## Grenzen

- Keine Angriffe auf fremde Systeme; keine Rechtsberatung
