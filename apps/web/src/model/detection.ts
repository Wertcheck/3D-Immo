/** Erkannter Grundriss: Auswertung für die Anzeige, ohne React. */
import type { AnalysisResult, Asset } from '../api/client'
import type { Backdrop } from '../editor/backdrop'
import { dist } from './geometry'
import type { Level, OpeningKind, Point } from './types'

/** Darunter wird ein Fund als unsicher gezeichnet. Die Werte des Verfahrens sind nicht kalibriert, die Grenze ist nur Darstellung. */
export const UNSURE = 0.6
/** Zeicheneinheiten je Quelleinheit bei der Übernahme, wie `UNITS` in immo_floorplan. */
const UNITS = { px: 10, pt: 20 }

export function summary(r: AnalysisResult) {
  const kinds: Record<OpeningKind, number> = { door: 0, window: 0, passage: 0 }
  for (const o of r.openings) kinds[o.kind]++
  return { ...kinds, walls: r.walls.length, rooms: r.rooms.length, unsure: [...r.walls, ...r.openings].filter((x) => x.confidence < UNSURE).length }
}

/** Übliche Wanddicke des Plans, für die Strichbreite der Öffnungen. */
export function commonThickness(r: AnalysisResult): number {
  const all = r.walls.map((w) => w.thickness).sort((a, b) => a - b)
  return all[all.length >> 1] ?? Math.max(r.width, r.height) / 100
}

/** Legt den Plan als Vorlage unter die übernommene Etage. Null, wenn er nicht deckungsgleich liegt, etwa weil der Server
 *  eine schräge Vorlage gerade gerichtet hat: Dann ist keine Vorlage besser als eine verschobene. */
export function backdropFor(r: AnalysisResult, asset: Asset, level: Level): Backdrop | null {
  const unit = UNITS[r.unit]
  if (!asset.info || !r.walls.length || !level.nodes.length) return null
  const expected = r.walls.flatMap((w) => [w.a, w.b]).map(([x, y]): Point => ({ x: x * unit, y: (r.height - y) * unit }))
  const limit = 0.25 * commonThickness(r) * unit
  const fits = level.nodes.every((n) => expected.some((p) => dist(p, n.position.value) <= limit))
  const { previewWidth: w, previewHeight: h } = asset.info
  return fits ? { asset: asset.id, x: 0, y: r.height * unit, scale: (r.width * unit) / w, opacity: 0.35, visible: true, w, h } : null
}
