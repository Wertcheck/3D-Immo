# Gemeinsame Verträge (Welle 1 und 2)

Festgelegt vom Lead, 2026-12-25. Änderungen nur über den Lead. Python-Schnittstellen sind reine Funktionen ohne I/O; Längen ganzzahlige mm, Z oben.

## packages/geometry: `immo_geometry`
- `level_mesh(building, level_id) -> LevelMesh`: Wände mit Öffnungen, Böden, Decken, feste Elemente als Dreiecke in mm (Z oben), je Teil `element_id`, `part` (`wall_left|wall_right|wall_edge|floor|ceiling|fixed|stair|opening`).
- `building_glb(building, *, surfaces: Mapping[str, RGB] | None = None, objects: Sequence[ObjectBox] = ()) -> bytes`: GLB in Metern, Y oben; unkalibrierte Etage -> `NotCalibrated`. Keine Quell-IDs, Herkunft oder internen Element-IDs in der Datei.
- `plan_svg(building, level_id) -> str`, `plan_pdf(building, level_id) -> bytes`: massstäblich; unkalibriert nur ohne Masse und mit Hinweis. Immer Revision, Massstabsstatus und "unverbindlich, kein Aufmass". Namen maskiert, keine Quellangaben.
- `space_polygon(building, space_id) -> Region`, `space_area_mm2(building, space_id) -> int` (Innenfläche: Achspolygon abzüglich halber Wanddicken, Näherung im Docstring benennen).
- `ObjectBox(x, y, z, width, depth, height, rotation_deg, color, shape)`: neutrales Einrichtungsobjekt.

## packages/interior-engine: `immo_interior`
- `Variant` (id, name, buildingRevisionId, budget?, rooms: spaceId -> RoomDesign), eigene Revisionen, unveränderliche pydantic-Modelle, camelCase-JSON wie `immo_model`.
- Operationen (Union mit `type`): `AddFurniture`, `RemoveFurniture`, `MoveFurniture`, `RotateFurniture`, `SetFurnitureParams`, `LockFurniture`, `SetSurface`, `ClearSurface`, `AddLight`, `RemoveLight`, `SetLight`, `SetBudget`, `RebaseVariant`. Autor `user|assistant` setzt der Server.
- `apply(variant, building, *ops) -> Variant` (weist harte Verstöße ab), `check(variant, building) -> Report` (harte und weiche Verstöße, Budget, verwaiste Verweise), `rebase(variant, building) -> Variant`.
- `catalog() -> Catalog` (Objekte, Materialien, Leuchten; Lizenz je Eintrag), `resolve(variant, building) -> Resolved` (`objects: list[ObjectBox-kompatible dicts]`, `surfaces`, `lights`).
- `suggest(variant, building, space_id, wishes) -> DesignProposal`: Vorschlag als Operationen, regelkonform, deterministisch; ein LLM-Adapter ist nur Schnittstelle (Anbieter offen, Q-08). Wirkt nie direkt.

## API (`/v1`), Zielbild
| Route | Rolle |
|---|---|
| `DELETE /projects/{id}`, `/buildings/{id}`, `/organizations/{id}` | Owner |
| `POST /buildings/{id}/undo` `{baseRevision}`; `POST /buildings/{id}/restore` `{baseRevision, revisionId}` | Owner, Editor |
| `GET /buildings/{id}/conflicts` | Owner, Editor |
| `POST /projects/{id}/assets` `{kind: floorplan\|photo, contentType, size, sha256, name}` -> `{asset, uploadUrl, expiresAt}`; `PUT` auf signierte URL; `POST /assets/{id}/complete`; `GET /projects/{id}/assets`; `GET /assets/{id}` | Owner, Editor |
| `GET /assets/{id}/preview` (PNG, `no-store`, protokolliert) | Owner, Editor |
| `GET /assets/{id}/original` (Download, protokolliert); `DELETE /assets/{id}` | Owner |
| `GET /organizations/{id}/export` (ZIP) | Owner |
| `GET /buildings/{id}/levels/{levelId}/plan.svg`, `plan.pdf`; `GET /buildings/{id}/model.glb` (optional `?variant=`) | Owner, Editor (Welle 2) |
| `GET /catalog`; `POST/GET /buildings/{id}/variants`; `GET/DELETE /variants/{id}`; `POST /variants/{id}/operations`; `GET /variants/{id}/check`; `POST /variants/{id}/suggest` | Owner, Editor (Welle 2) |
| `POST/GET /projects/{id}/shares`; `DELETE /shares/{id}` | Owner, Editor (Welle 2) |
| `GET /shared`, `GET /shared/objects/{id}` mit Header `X-Share-Token` | Token (Welle 2) |
| `GET /healthz` | offen, ohne Angaben |

## Präzisierungen (2026-12-25)
- `ObjectBox`: `x`/`y` Mitte der Grundfläche, `z` Unterkante über Gebäudenull, `rotation_deg` gegen den Uhrzeigersinn; bei 0 Grad Vorderseite nach -Y. `color` = `(r,g,b)` 0-255. `width` entlang lokalem X, `depth` entlang lokalem Y.
- `surfaces`-Schlüssel in `building_glb`: `wall:<wallId>:<left|right>`, `floor:<spaceId>`, `ceiling:<spaceId>`.
- Welle-2-Formen: `POST /buildings/{id}/variants` `{name}` -> Variant; `GET` -> Seite aus `{id,name,buildingId,revision,buildingRevisionId}`; `GET /variants/{id}` -> `{variant, resolved, report}`; `POST /variants/{id}/operations` `{baseRevision:int, operations:[...]}` -> wie GET (409 mit `currentRevision` bei veraltet); `POST /variants/{id}/suggest` `{spaceId, wishes:{text,style?,usage?,budget?,replace}}` -> DesignProposal (wirkt nicht; Übernahme über `operations` mit `assistantProposal:true`, der Server setzt den Autor `assistant`); `POST /variants/{id}/duplicate` `{name}`; `DELETE`. `GET /catalog` -> Catalog.
- Freigaben: `POST /projects/{id}/shares` `{name, expiresAt, items:[{kind:"plan_svg"|"model_glb", buildingId, levelId?, variantId?}]}` -> `{share, token}` (Token nur einmal); `GET /projects/{id}/shares`; `DELETE /shares/{id}`; `GET /shared` -> `{name, expiresAt, items:[{id, kind, title}]}`; `GET /shared/objects/{id}` -> Datei. Web-Link: `/#/s/<token>` (Fragment, erscheint nicht in Serverlogs).
