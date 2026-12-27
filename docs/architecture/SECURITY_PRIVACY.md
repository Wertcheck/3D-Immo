# Security und Datenschutz

Status: Zielvorgaben. Umgesetzt ist, was `services/api/README.md` als umgesetzt nennt (u. a. Mandantentrennung, Rollen, geprüfte Uploads, Vorschau statt Download, Löschung, Export); einzelne Hinweise "nicht implementiert" unten stammen vom 2026-12-24. Keine Rechtsberatung; die rechtlichen Punkte brauchen juristische Prüfung.

## Schutzgüter

Fotos und Scans bewohnter Räume (Personen, Dokumente, Wertgegenstände), Adressen, Grundrisse (Einbruchsrisiko, Urheberrecht), Konten, Abrechnungsdaten.

## Bedrohungen und Maßnahmen

| ID | Bedrohung | Maßnahme | Nachweis |
|---|---|---|---|
| T-01 | Zugriff auf fremde Mandantendaten (IDOR) | Autorisierung je Objekt in der API **und** Postgres Row-Level Security; DB-Rolle ohne `BYPASSRLS` | Cross-Tenant-Tests je Endpunkt |
| T-02 | Bösartige Uploads (PDF, Bild, Archiv) | Typprüfung am Inhalt, Größen-/Pixellimits. Der Worker-Prozess lädt die Datei; das Parsen läuft in einer Sandbox ohne Netz und ohne Geheimnisse auf lokalen Kopien | Fuzz- und Grenzwerttests, Sandbox-Test |
| T-03 | Objekt-URLs werden weitergegeben | private Buckets, signierte URLs höchstens 5 Minuten, Schlüssel je Mandant gepräfixt (zufällig, ohne Quellbezug) | Test auf anonymen Zugriff |
| T-04 | Worker kompromittiert | keine DB-Verbindung; nur interne Worker-API mit Identität je Queue-Typ, Job-Token und auf den Job begrenzten URLs (höchstens 5 Minuten, Erneuerung per `heartbeat`) | Test: Token eines Jobs erreicht keine anderen Daten |
| T-05 | Prompt Injection gegen den Design-Agenten | typisierte Werkzeuge, Rechte auf eine Variante begrenzt, Vorschlag braucht Nutzerbestätigung | adversariale Tests |
| T-06 | Lieferkette (Pakete, Modellgewichte) | Lockfiles, Prüfsummen für Gewichte, keine Pickle-Gewichte unbekannter Herkunft, Lizenz-Gate | CI-Prüfung |
| T-07 | Kostenmissbrauch (GPU, LLM) | Kontingente, Ratenlimits, Job-Timeouts | Lasttest |
| T-08 | Geheimnisse im Repository | Secret-Scan, `.env` ignoriert, Secret-Store | CI-Scan |
| T-09 | Weitergeleitete Freigabelinks (FR-31) | zufälliges Token ≥ 128 Bit, nur als Hash gespeichert, Pflichtablauf, Widerruf, nur Lesen der ausgewählten Inhalte eines Stands, Zugriffslog, `noindex`, `Referrer-Policy: no-referrer`, Token in Logs und Traces entfernt; kein Zugriff auf Original-Fotos, Original-Video-Upload oder Quellvideo (Regeln unter Freigaben) | Ablauf-, Widerrufs- und Negativtests |
| T-10 | Sitzungs- und Tokendiebstahl, CSRF | kurzlebige Token, `HttpOnly`/`Secure`/`SameSite`-Cookies im Web, CSRF-Schutz, enge CORS-Liste; mobil Keychain/Keystore | Security-Tests |
| T-11 | XSS über Namen, SVG, glTF | Ausgabekodierung, CSP, SVG-Uploads nicht ausliefern oder bereinigen, glTF ohne externe URIs | Tests mit Schadinhalten |
| T-12 | Missbrauch signierter Uploads | Schlüssel, Typ und Maximalgröße im signierten Auftrag, Quarantäne bis zur Prüfung | Grenzwerttests |
| T-13 | Mandantenvermischung durch Connection-Pooling | `FORCE ROW LEVEL SECURITY`, Mandantenkontext per `SET LOCAL` je Transaktion | Pool-Wiederverwendungstest |
| T-14 | Verlust von Datenträgern oder Geräten | Verschlüsselung at rest für DB, Storage, Backups (umgesetzt für Inhalte, Metadaten brauchen einen verschlüsselten Datenträger: [ENCRYPTION.md](ENCRYPTION.md)); lokale Scans verschlüsselt und nach Upload gelöscht | `test_encryption.py`; Datenträger: Konfigurationsreview |
| T-15 | Unbemerkte Zugriffe | unveränderliches Audit-Log für Anmeldung, Freigabe, Export, Löschung, Support, Vorschau, Ansehen und Download von Originalen und ungeschwärzten Texturen, Wiedergabe und Download des bereinigten Quellvideos, Rollen- und Mitgliederänderungen | Stichprobe |
| T-16 | Schadhafte Videodateien (Container, Codec, Parser-Lücken im Decoder) | Prüfung von Magic Bytes und Streams, Positivliste für Container und Codecs, nur ein Videostream, keine externen Referenzen oder Netzprotokolle im Decoder, Sandbox ohne Netz mit CPU-, Speicher-, Zeit- und Plattenlimit, gepflegte Decoder-Version | Fuzz- und Grenzwerttests |
| T-17 | Ressourcenerschöpfung (lange, hochauflösende oder manipulierte Videos) | Gesamtgröße und Teilezahl serverseitig beim Abschluss des Uploads geprüft, Grenzen vor und beim Dekodieren, Frame-Obergrenze, Kontingent je Mandant, Ablauf unvollständiger Teile | Lasttest |
| T-18 | Video zeigt Personen, Gesichter, Dokumente, Bildschirme oder enthält Gespräche und Standort | Nur die Videospur wird übernommen; Ton-, Daten-, Telemetrie-, Untertitelspuren und Metadaten werden verworfen; übernommen werden nur die technischen Felder der Positivliste in [RECONSTRUCTION_ARCHITECTURE.md](RECONSTRUCTION_ARCHITECTURE.md). Einzige Ausnahme ist die Quarantäne (siehe Datenfluss). Keyframes, die als Beleg bleiben, werden bei Erzeugung unkenntlich gemacht; Aufnahmehinweis | Upload-, Spuren-, Lösch- und Freigabetest |

## Authentifizierung und Mandanten

- OIDC gegen einen Identity-Provider (Auswahl offen, Q-09); kein eigenes Passwortsystem.
- Organisation = Mandant; jede Zeile mit `tenant_id`. Rollen: Owner, Editor, Viewer. Plattform-Support nur mit protokolliertem, befristetem Zugriff.
- Rollen gelten organisationsbezogen für alle Projekte der Organisation (**bestätigt**, Q-16). Jeder Zugriff prüft trotzdem serverseitig Mandant, Zugehörigkeit des Objekts zum Projekt und zur Organisation sowie die Rolle. Projektbezogene Rollen oder Einschränkungen gibt es derzeit nicht. Jede Organisation hat mindestens einen Owner (Vorschlag).
- Siehe [ADR-0009](../adr/0009-multi-tenancy.md).

### Rechtematrix

Nicht genannte Aktionen sind verweigert. **Beschlossen** sind die Freigabezeilen; **bestätigt** bzw. **beschlossen** (Q-16) sind die Zeilen zu Originalen, zum Viewer-Zugriff und zur Quellvideo-Wiedergabe. Stand 2026-12-25: An der API umgesetzt sind Freigabelinks auf abgeleitete Inhalte und der Original-Zugriff nur für Owner bei Grundrissen und Fotos; alles zu Video fehlt. Alle anderen sind offene Vorschläge; bis zu einer Entscheidung gelten sie als Höchstumfang, Lockerungen nur durch den Nutzer. Durchgesetzt wird serverseitig.

| Aktion | Owner | Editor | Viewer | Stand |
|---|---|---|---|---|
| Ausdrücklich freigegebene und datenschutzgeprüfte abgeleitete Inhalte ansehen (Modell, Besichtigung, Renderings, Pläne) | ja | ja | ja | bestätigt |
| Nicht freigegebene Projektinhalte ansehen (ohne die eigens geregelten Zeilen unten) | ja | ja | nein | Viewer bestätigt, Owner und Editor Vorschlag |
| Belege ansehen (Keyframes aus Fotos und Punktwolken mit Status `cleared`; Keyframes aus Video nur Owner) | ja | ja | nein | Vorschlag; Video-Einschränkung vorläufige Sicherheitsvorgabe |
| Ungeschwärzte Fototexturen, Frames und Punktwolken ansehen (außer der Vorschau hochgeladener Originale, Q-22) | ja | nein | nein | vorläufige Sicherheitsvorgabe |
| Quellvideo in der App abspielen (bereinigte Fassung) | ja | nein | nein | beschlossen |
| Projekt anlegen und umbenennen | ja | ja | nein | Vorschlag |
| Dateien hochladen, Modell bearbeiten, Proposal übernehmen, Maße bestätigen | ja | ja | nein | Vorschlag |
| Originaldateien (Grundriss, Fotos, Scans; **nicht Video**) als serverseitige Vorschau ansehen | ja | ja | nein | bestätigt |
| Originaldateien herunterladen | ja | nein | nein | bestätigt |
| Bereinigtes Quellvideo herunterladen | ja | nein | nein | Editor und Viewer beschlossen, Owner Vorschlag |
| Gestaltungsvarianten anlegen, bearbeiten und löschen | ja | ja | nein | Vorschlag |
| Modell- und Planexport herunterladen | ja | ja | nein | Vorschlag |
| Standard-Freigabelink erstellen und widerrufen | ja | ja | nein | beschlossen |
| Quellvideo-Freigabe autorisieren und widerrufen | ja | nein | nein | beschlossen |
| Einzelne Dateien und Quellen löschen (auch bereinigte Videos) | ja | nein | nein | Vorschlag |
| Datenexport des Mandanten, Projekt oder Mandant löschen, Mitglieder verwalten | ja | nein | nein | Vorschlag |

**Vorschau statt Download** (bestätigt, Q-16; für Grundrisse und Fotos umgesetzt, für Scans, Belege und Video nicht): Editoren erhalten nur serverseitig erzeugte Vorschauen. Die Ausgestaltung ist Vorgabe des Leads: verkleinertes Rasterbild ohne EXIF, Textebene und Anhänge, feste Höchstauflösung auch für Ausschnitte und Seiten, keine URL auf das Original (auch bei Scans und Belegen; ein Scan erscheint nur als Rasterbild), Rechteprüfung je Abruf, `no-store` (auch für Originaltexturen an Owner), Ratenlimit. Für Kalibrierung und Korrektur wird die Koordinatentransformation der Vorschau zum Original gespeichert. Jeder Zugriff auf Originaldateien und Vorschauen wird protokolliert. Kein anderer Weg (Export, Datenexport, Cache, Vorschaubild, Speicherpfad, Metadaten, Worker-URL) darf Editoren oder Viewern das Original liefern.

**Quellvideo** (beschlossen; nicht implementiert): Die Wiedergabe ist nur Ownern erlaubt. Die Vorschauregel gilt nicht für Videos, weder als Stream noch als Ausschnitt, Einzelbildfolge oder Vorschaubild; Editoren erhalten keine abgeleitete Wiedergabeberechtigung. Der Original-Video-Upload ist für niemanden abrufbar (nur Quarantäne).

**Restrisiko:** Screenshots und externe Aufzeichnungen lassen sich nicht verhindern. Die Vorschau zeigt Originalinhalte ungeschwärzt, also auch Personen, Namen und Dokumente; die Texturregel unten ändert daran nichts. Ob auch Vorschauen bereinigt werden, ist offen (Q-22). Weil Rollen organisationsbezogen gelten, betrifft das alle Projekte der Organisation.

Wer Inhalte für Viewer freigibt, ist noch nicht festgelegt; Vorschlag: Owner und Editor. Ohne Freigabe sieht ein Viewer nichts. Viewer rufen keine Originaldateien und keine unbereinigten Quellmedien ab. Viewer erhalten wie Linkempfänger nur serverseitig erzeugte, bereinigte Darstellungen der freigegebenen Objekte, nie das Building Model, Quell-IDs, Zeitbereiche oder Belegverweise.

Plattform-Support hat ohne eigene Regel keinen Zugriff auf Inhalte.

## Fototexturen

**Vorläufige Sicherheitsvorgabe**, technisch **nicht implementiert**. Es gibt derzeit keine Schwärzung.

1. Ungeschwärzte Texturen aus hochgeladenen Fotos, Videos oder Scans sind ausschließlich für Owner sichtbar. Editoren und Viewer erhalten nur Texturen mit Bereinigungsstatus `cleared`; für Keyframes aus Video gilt die strengere Zeile der Rechtematrix (nur Owner). Video in Scan-Paketen gilt als Quellvideo. Ergänzung des Leads: Dasselbe gilt für **jede** aus Fotos, Video oder Scans abgeleitete Darstellung mit Bildinhalt (Vertex- und Punktfarben, Splats, Meshes, Renderings, Vorher-Nachher-Bilder, Keyframes, LOD, Vorschaubilder). Sie erbt Variante und Status ihrer Eingaben; ohne `cleared` aller Eingaben gibt es Ersatzmaterial oder farblose Geometrie. Ausgenommen ist die Vorschau hochgeladener Originale (Q-22).
2. Jede Textur trägt Herkunft (Quell-ID), Version, Variante (`original`/`cleaned`), Version der Bereinigung und Status (`unchecked`/`cleared`/`failed`). Eine neue Quelle oder Bereinigungsversion beginnt wieder bei `unchecked`.
3. Die Bereinigung läuft vor der Bereitstellung. Bei Fehler, Zeitüberschreitung, Unsicherheit oder unbekanntem Status wird ein neutrales Ersatzmaterial geliefert, nie das Original (fail-closed). Solange es kein Gütekriterium gibt (Q-19), erreicht keine Textur `cleared`; ein manueller Weg ist nicht festgelegt und damit verweigert. Jeder Statuswechsel wird protokolliert; eine Rücknahme von `cleared` macht Caches, LOD, gespeicherte Exporte und Freigaben ungültig.
4. Die Variante wählt allein der Server anhand der Rolle. Original und bereinigte Fassung liegen getrennt unter zufälligen Schlüsseln; Caches unterscheiden Mandant, Variante, Status und Berechtigung. KI-, Export- und Render-Jobs, deren Ergebnis direkt oder mittelbar an Editoren, Viewer oder externe Anbieter geht, erhalten nur URLs auf `cleared`-Eingaben. Interne Rekonstruktion und Bereinigung sind ausgenommen, auch wenn ein Editor sie startet; ihre Ergebnisse erben den Status. Aus nicht bereinigten Eingaben gelesener Text (Namen, Dokumente) geht nur an Owner; die Ableitung der Geometrie ist davon nicht betroffen. Vorschaubilder, Mipmaps und LOD-Stufen werden aus der ausgelieferten Variante erzeugt.
5. Exporte und Freigaben (auch an Linkempfänger) enthalten nur `cleared`-Darstellungen im Sinne von Regel 1, auch wenn ein Owner exportiert. Metadaten enthalten keinen Verweis auf das Original. Der Datenexport des Mandanten (nur Owner) ist davon ausgenommen.
6. Zuständig ist das Modul `assets` mit einem CPU-Worker in der Sandbox; es hält Variante, Version und Status. Das Building Model speichert nur stabile logische Materialreferenzen (die Variante löst der Server auf), keine Textur-URLs; die Bereinigung ändert Pixel, nie Geometrie. Der Interior Scene Graph und Vorher-Nachher-Ansichten beziehen Bestandstexturen über denselben Weg.

Die Unkenntlichmachung als Funktion (FR-47) ist vorgeschlagen (Q-23). Ohne Freigabe entfällt der Schutz nicht: Dann gibt es keine foto-, video- oder scanbasierten Bildinhalte für Editoren, Viewer, Linkempfänger oder externe Anbieter; ausgenommen ist allein die bestätigte Vorschau hochgeladener Originale für Editoren (Q-16; ihre Bereinigung ist offen, Q-22). Dieser Vorbehalt gilt für jede Nennung der Unkenntlichmachung in diesem Dokument.

Folge bis zur Entscheidung von Q-19: Editoren und Viewer erhalten **keine Fototexturen**, sondern Ersatzmaterialien.

Restrisiko: Bereinigte Texturen können Übersehenes enthalten; Screenshots lassen sich nicht verhindern.

## Freigaben

**Status:** Rollen, Inhalte, der Ausschluss indirekter Wege, URL-Gültigkeit und die Einstufung von FR-46 als Kann-Anforderung sind **beschlossene Anforderungen**. Umgesetzt (2026-12-25, modellintern geprüft) sind Freigabelinks auf Pläne und 3D-Modelle; Fotos, Video und deren Unkenntlichmachung sind nicht umgesetzt und nicht freigebbar. Vorläufig gelten höchstens 30 Tage und das Ende mit dem Recht des Erstellers (Q-17, Q-18 offen). Die Höchstlaufzeit der Quellvideo-Freigabe ist noch nicht festgelegt. Die technischen Schutzmaßnahmen (Token, Protokolle) und Regel 6 sind Vorgaben des Leads, keine Nutzerentscheidung.

**Begriffe:** *Original-Video-Upload* (mit Ton und Standort, nur Quarantäne), *bereinigtes Quellvideo* (nur Videospur, Projektquelle), *abgeleitete Inhalte* (3D-Modell, Besichtigung, Renderings, Grundrisse).

1. Ein Freigabelink enthält nur eine **ausdrückliche Positivliste** abgeleiteter Inhalte, die ein dazu berechtigtes Mitglied ausgewählt hat; Standard-Freigabelinks dürfen nur Owner und Editor erstellen und widerrufen; Viewer dürfen Freigaben weder erstellen noch widerrufen. Neue Inhalte kommen nicht automatisch hinzu.
2. Original-Video-Upload, Quellvideo, Frames, Keyframes, Punktwolken, Original-Fotos und hochgeladene Original-Grundrisse oder Scans sind nie Teil eines Freigabelinks. Der Original-Video-Upload ist überhaupt nicht freigebbar.
3. Das bereinigte Quellvideo wird nur in einem **separaten Vorgang** freigegeben (FR-46): eigene Bestätigung mit Hinweis auf sichtbare Personen und Dokumente, ausschließlich der Owner darf diesen Vorgang autorisieren und die Freigabe widerrufen, eigenes Token mit den Schutzmaßnahmen aus T-09 (≥ 128 Bit, nur Hash, Zugriffslog, `noindex`), Pflichtablauf mit begrenzter Höchstlaufzeit (Wert offen, vor FR-46 festzulegen), Widerruf, Audit-Log. Die Unkenntlichmachung vor Freigabe gilt auch hier; ist sie nicht sicher erfolgt, wird nicht freigegeben.
4. Jeder Abruf prüft serverseitig Token, Ablauf, Widerruf, Mandant und Zugehörigkeit zur Positivliste; beim Videovorgang besteht diese aus genau dem einen freigegebenen Videoobjekt. **Alle** signierten Datei-URLs (Freigaben, Nutzer, Uploads, Worker) gelten nur für das einzelne Objekt und höchstens 5 Minuten; längere Uploads und Jobs erhalten neue URLs. Damit wirkt ein Widerruf spätestens danach. Bereits Heruntergeladenes lässt sich nicht zurückholen.
5. Keine indirekten Wege: Quellen und abgeleitete Inhalte liegen unter getrennten Speicherpräfixen; keine Präfix- oder Ordnerfreigaben. Objektschlüssel, die in URLs sichtbar werden, sind zufällig und ohne Quell- oder Aufnahmebezug. Freigegebene Inhalte und ihre Metadaten enthalten keine Quell-IDs, Zeitbereiche, Speicherpfade, Quell-URLs oder Aufnahmedaten. Auch Exporte dürfen keinen indirekten Freigabeweg eröffnen: Ein freigegebener Export unterliegt denselben Regeln, und der Datenexport eines Mandanten ist kein Freigabeweg. Aus Fotos oder Video gewonnene Texturen und Bilder werden vor der Freigabe wie oben unkenntlich gemacht.
6. Freigaben enden automatisch und sofort, wenn ein freigegebener Inhalt, seine Quelle, das Projekt oder der Mandant gelöscht wird (kein Widerruf durch eine Person). Ob Links beim Ausscheiden ihres Erstellers enden, ist offen (Q-17); Höchstlaufzeiten beider Freigabearten sind offen (Q-18).

## Datenfluss und Fristen

Fristen sind Vorschläge und juristisch zu bestätigen.

| Datenklasse | Empfänger | Aufbewahrung |
|---|---|---|
| Original-Uploads und Scans | Storage, CPU-/GPU-Worker | bis ein Berechtigter oder die Kontolöschung sie entfernt |
| Originalvideo (mit Ton und Standort) | nur Quarantäne und CPU-Worker | ohne Backups, Versionierung und Replikation; automatisch gelöscht nach Bereinigung, Ablehnung oder Fehlschlag, spätestens nach 24 h, auch unvollständige Upload-Teile |
| Bereinigtes Quellvideo (nur Videospur) | Storage, Worker | als Quelle des Projekts, bis ein Berechtigter oder die Kontolöschung sie entfernt; danach bleibt die Herkunftsangabe als `gelöschte Quelle` sichtbar |
| Keyframes, Punktwolken aus Video | Worker, Storage | wie Derivate, außer als Beleg im Projekt |
| Unkenntlich gemachte Videofassung (nur FR-46) | Storage, CPU-Worker | nur solange die Freigabe besteht, danach Löschung |
| Derivate, Zwischenstände | Worker, Storage | 30 Tage nach Jobende, sofern nicht Teil des Projekts |
| Bilder und Raumdaten an LLM/Bild-KI | externer Anbieter | nur nach Minimierung und Unkenntlichmachung **vor dem Versand**; keine Speicherung beim Anbieter vereinbaren |
| Konto- und Abrechnungsdaten | Backend, Zahlungsanbieter | gesetzliche Fristen |
| Logs, Audit | Monitoring | 30 Tage bzw. 1 Jahr |
| Backups | Storage | 35 Tage rollierend; das Werkzeug kennt bisher nur eine Anzahl (`--keep`) |
| Lösch-, Widerrufs- und Rechtejournal | eigener Ort ausserhalb der Backups | länger als das älteste Backup; heute unbegrenzt |

Die Unkenntlichmachung läuft als eigener Schritt in einem CPU-Worker innerhalb der eigenen Infrastruktur, bevor ein Bild an externe Anbieter geht. Schlägt er fehl oder ist er unsicher, wird nicht gesendet. Seine Güte ist noch nicht evaluiert. Derselbe Schritt läuft vor jeder Freigabe foto- oder videobasierter Inhalte (FR-47) und erzeugt für FR-46 eine eigene Videofassung; freigegeben wird nur diese. Das Gütekriterium ist offen (Q-19).

## Datenschutz

- EU-Datenhaltung. Auftragsverarbeiter (Cloud, LLM, Bild-KI) mit AVV; kein Training auf Kundendaten ohne ausdrückliche Einwilligung.
- EXIF-GPS beim Upload entfernen oder nur nach Einwilligung als Georeferenz übernehmen.
- Erkennung und Unkenntlichmachung von Gesichtern und lesbaren Dokumenten vor Freigabe (Zielvorgabe; Güte zu evaluieren).
- Löschung entfernt Originale, Derivate, Caches; Backups laufen nach definierter Frist aus.
- Ein Lösch-, Widerrufs- und Rechtejournal (auch entzogene Rollen und Mitgliedschaften; nur IDs und Zeitpunkte) liegt außerhalb der Backups, ist nur anfügbar und wird länger aufbewahrt als die Backups. Nach jeder Wiederherstellung wird es angewendet; ohne vollständiges Journal wird das System nicht freigeschaltet. Umgesetzt für den Betrieb auf einem Rechner, samt Grenzen: [BACKUP_RESTORE.md](BACKUP_RESTORE.md).
- Nutzer bestätigt, die Rechte an Grundriss und Fotos zu besitzen.
- Kennzeichnung KI-generierter Bilder. Art. 50 der EU-KI-Verordnung gilt nach Sekundärquellen seit dem 2026-08-02, ein neues Produkt muss also ab Start konform sein (EUR-Lex war bei der Prüfung nicht erreichbar). Umfang sowie Lauterkeitsrecht bei Immobilienwerbung juristisch klären (Q-10).
- Abgebildete Dritte (Bewohner, Mieter): Rechtsgrundlage und Informationspflichten juristisch klären; Aufnahmehinweis in der App.
- Konto- und Mandantenlöschung sowie Datenexport als Funktionen (ab Phase 1).
- Drittlandtransfer nur mit geprüfter Grundlage; Verfahren für Datenschutzvorfälle mit 72-Stunden-Meldefrist vor dem ersten externen Nutzer.
- Vor Produktivbetrieb: Verarbeitungsverzeichnis, ggf. Datenschutz-Folgenabschätzung.

## Private-First (Entscheidung vom 2026-12-26)

Ziel ist zunächst die private Nutzung durch eine Person. Alle Maßnahmen dieses Dokuments gelten weiter; ein Teil wird erst vor öffentlicher, gemeinsamer oder kommerzieller Nutzung verbindlich. Die Zuordnung steht in der [Roadmap](../process/DEVELOPMENT_ROADMAP.md#private-first-strategie). Ohne Aufschub gelten Datenintegrität, kontrollierte Wiederherstellung, wirksames Löschen (P-01), Schutz gespeicherter Daten und eine Anmeldung oder gleichwertig geschützte Umgebung.

## Security-Veto

Der `security-reviewer` kann eine Freigabe blockieren. Regeln: [ORCHESTRATION_GOVERNANCE.md](../agentic/ORCHESTRATION_GOVERNANCE.md).
