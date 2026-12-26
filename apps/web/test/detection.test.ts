import { describe, expect, it } from 'vitest'
import type { AnalysisResult, Asset } from '../src/api/client'
import { backdropFor, summary } from '../src/model/detection'
import { empty, IN, p } from './plan'

const result: AnalysisResult = {
  unit: 'px', width: 1000, height: 800, scaleHints: [], warnings: [], rooms: [[[100, 100], [500, 100], [500, 400]]],
  walls: [{ a: [100, 100], b: [500, 100], thickness: 20, confidence: 0.9 }, { a: [500, 100], b: [500, 400], thickness: 20, confidence: 0.4 }],
  openings: [{ kind: 'door', a: [200, 100], b: [280, 100], confidence: 0.9 }, { kind: 'passage', a: [500, 200], b: [500, 280], confidence: 0.5 }],
}
const asset = { id: 'a', info: { width: 1000, height: 800, unit: 'px', orientation: 1, pages: 1, previewWidth: 500, previewHeight: 400 } } as Asset
const level = (shift = 0) => {
  const d = empty(false)
  d.wall(p(1000, 7000), p(5000, 7000 + shift), IN)
  d.wall(p(5000, 7000 + shift), p(5000, 4000), IN)
  return d.level
}

describe('Erkennung', () => {
  it('zählt Funde und unsichere Funde', () => expect(summary(result)).toEqual({ walls: 2, door: 1, window: 0, passage: 1, rooms: 1, unsure: 2 }))
  it('legt den Plan deckungsgleich unter die neue Etage', () =>
    expect(backdropFor(result, asset, level())).toMatchObject({ asset: 'a', x: 0, y: 8000, scale: 20, w: 500, h: 400 }))
  it('verzichtet auf die Vorlage, wenn der Server die Lage verändert hat', () => {
    expect(backdropFor(result, asset, level(300))).toBeNull()
    expect(backdropFor(result, { ...asset, info: null }, level())).toBeNull()
  })
})
