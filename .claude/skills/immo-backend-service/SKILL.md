---
name: immo-backend-service
description: 'Python/FastAPI-Konventionen: Modulgrenzen, API-Verträge, Jobs, Fehler. Laden bei Arbeit in services/.'
---

# immo-backend-service

## Zweck

Einheitlicher, testbarer Backend-Code.

## Eingaben

- API- oder Job-Anforderung, `docs/architecture/SYSTEM_ARCHITECTURE.md`

## Arbeitsanweisungen

1. Modularer Monolith: Module rufen sich nur über ihre öffentliche Schnittstelle auf.
2. OpenAPI ist Vertrag; Breaking Changes nur mit neuer API-Version. Web-Typen daraus generieren.
3. Jede Route: Authentifizierung, Objektautorisierung, Eingabelimits, Fehlerformat RFC 9457.
4. Lang laufende Arbeit als idempotenter Job mit Idempotenzschlüssel, Status, Timeout, Abbruch. Nie im Request-Handler.
5. Keine Geschäftslogik in Routen; Domäne ohne Framework-Importe.

## Ergebnisse

- Endpunkt oder Worker mit Vertrags- und Autorisierungstests

## Qualitätskriterien

- Typprüfung und Lint ohne Fehler
- Cross-Tenant-Negativtest je neuem Endpunkt

## Zugeordnete Agenten

- immo-platform-engineer

## Abhängigkeiten

- immo-data-persistence
- `docs/architecture/SECURITY_PRIVACY.md`

## Grenzen

- Keine UI, keine ML-Modellwahl
