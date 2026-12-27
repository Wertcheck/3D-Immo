# Architecture Decision Records

Neue ADRs nach [Vorlage](0000-template.md), Ablauf im Skill `immo-architecture-decision`.

| ADR | Titel | Status |
|---|---|---|
| [0001](0001-modular-monolith.md) | Modularer Monolith mit getrennten Workern | Vorgeschlagen |
| [0002](0002-building-model-source-of-truth.md) | Eigenes Building Model als Wahrheit | Angenommen |
| [0003](0003-separate-geometry-and-interior.md) | Trennung von Gebäudegeometrie und Einrichtung | Angenommen |
| [0004](0004-units-and-coordinates.md) | Ganzzahl-Millimeter, Z-up | Angenommen |
| [0005](0005-backend-and-database.md) | Python/FastAPI und PostgreSQL; PostGIS nur bei Bedarf | Vorgeschlagen |
| [0006](0006-web-3d-stack.md) | React, TypeScript, Three.js (react-three-fiber) | Vorgeschlagen |
| [0007](0007-jobs-and-storage.md) | Job-Queue in PostgreSQL; S3-API ohne MinIO | Vorgeschlagen |
| [0008](0008-native-mobile-capture.md) | Native Capture-Apps | Vorgeschlagen |
| [0009](0009-multi-tenancy.md) | Gemeinsames Schema mit Row-Level Security | Vorgeschlagen |
| [0010](0010-reconstruction-pipelines.md) | Austauschbare Rekonstruktionspipelines; Verfahren offen | Offen (Evaluierung) |
| [0011](0011-license-policy.md) | Lizenz-Gate für Code, Gewichte, Daten und Assets | Vorgeschlagen |
| [0012](0012-isolated-agentic-architecture.md) | Eigenständige Agenten- und Skill-Architektur | Angenommen |
| [0013](0013-video-input.md) | Video als gleichwertiger Eingabeweg | Angenommen |
| [0014](0014-element-identity-across-runs.md) | Wiedererkennung gelöschter Elemente über Läufe | Vorgeschlagen |
| [0015](0015-schema-freeze.md) | Einfrieren und Migration der Modellschemas | Vorgeschlagen |
| [0016](0016-browser-geometry.md) | Geometrieableitung im Browser zusätzlich zum Server | Vorgeschlagen |
| [0017](0017-deletion-journal-and-restore.md) | Löschjournal ausserhalb der Datenbank, Wiederherstellung nur über das Werkzeug | Vorgeschlagen |
| [0018](0018-encryption-at-rest.md) | Verschlüsselung gespeicherter Inhalte in der Anwendung, Datenträger zusätzlich | Vorgeschlagen |
