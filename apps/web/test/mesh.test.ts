import { describe, expect, it } from 'vitest'
import { KNOWN_SHAPES, furnitureMesh } from '../src/model/furniture'
import { barriers, levelMesh, rgb, type MeshData } from '../src/model/mesh'
import { building, p, rectangle } from './plan'

const area = (m: MeshData, keep: (n: number[], at: number[]) => boolean = () => true) => {
  let sum = 0
  for (let i = 0; i < m.positions.length; i += 9) {
    const v = (k: number) => [m.positions[i + k * 3]!, m.positions[i + k * 3 + 1]!, m.positions[i + k * 3 + 2]!]
    const [a, b, c] = [v(0), v(1), v(2)] as [number[], number[], number[]]
    const [u, w] = [b.map((x, k) => x - a[k]!), c.map((x, k) => x - a[k]!)] as [number[], number[]]
    const n = [u[1]! * w[2]! - u[2]! * w[1]!, u[2]! * w[0]! - u[0]! * w[2]!, u[0]! * w[1]! - u[1]! * w[0]!]
    if (keep([m.normals[i]!, m.normals[i + 1]!, m.normals[i + 2]!], a)) sum += Math.hypot(...n) / 2
  }
  return sum
}

describe('Mesh', () => {
  const d = rectangle(5000, 4000)
  const plain = levelMesh(building(d.level), d.level)
  it('legt Boden und Decke mit richtiger Ausrichtung', () => {
    expect(area(plain.solid, (n, a) => n[1]! > 0.9 && a[1]! === 0)).toBeCloseTo(20)
    expect(area(plain.ceiling, (n) => n[1]! < -0.9)).toBeCloseTo(20)
  })
  it('hat innen und aussen die erwartete Wandfläche', () => {
    // innen 4,7 x 3,7 m, aussen 5,3 x 4,3 m, ohne die inneren Stossflächen
    const toward = area(plain.solid, (n, a) => Math.abs(n[1]!) < 0.1 && Math.abs(n[0]!) + Math.abs(n[2]!) < 1.001 && a[1]! < 9)
    expect(toward).toBeGreaterThanOrEqual((2 * (4.7 + 3.7) + 2 * (5.3 + 4.3)) * 2.6 - 0.01)
  })
  it('schneidet Öffnungen aus und verglast Fenster', () => {
    const w = rectangle(5000, 4000)
    const walls = (m: MeshData) => area(m, (n) => n[2]! > 0.99)
    const before = walls(levelMesh(building(w.level), w.level).solid)
    w.opening(w.level.walls[0]!.id, 'passage', 2500)
    const after = levelMesh(building(w.level), w.level)
    expect(before - walls(after.solid)).toBeCloseTo(1.0 * 2.1)
    w.opening(w.level.walls[2]!.id, 'window', 2500)
    expect(area(levelMesh(building(w.level), w.level).glass)).toBeGreaterThan(1)
  })
  it('schneidet Wände für den Blick von oben ab', () => {
    const { positions } = levelMesh(building(d.level), d.level, { cut: 1200 }).solid
    expect(Math.max(...positions.filter((_, i) => i % 3 === 1))).toBeCloseTo(1.2)
  })
  it('übernimmt Oberflächenfarben', () => {
    const space = d.level.spaces[0]!.id
    const m = levelMesh(building(d.level), d.level, { surfaces: new Map([[`floor:${space}`, rgb('#ff0000')]]) })
    const red = [...m.solid.colors].filter((c, i) => i % 3 === 0 && c === 1 && m.solid.colors[i + 1] === 0)
    expect(red.length).toBeGreaterThan(0)
  })
  it('lässt Türen beim Begehen offen', () => {
    const w = rectangle(5000, 4000)
    w.opening(w.level.walls[0]!.id, 'door', 2500)
    w.opening(w.level.walls[1]!.id, 'window', 2000)
    expect(barriers(w.level)).toHaveLength(5)
    expect(barriers(w.level)[0]!.a).toEqual(p(0, 0))
  })
})

describe('Möbel', () => {
  const shapes = ['sofa', 'armchair', 'bed', 'table', 'chair', 'stool', 'bench', 'shelf', 'cabinet', 'desk', 'tv', 'lamp', 'rug',
    'plant', 'mirror', 'picture', 'box', 'sink', 'toilet', 'tub', 'shower', 'stove', 'fridge', 'washer', 'hood']
  it('kennt alle Formen des Katalogs', () => expect(shapes.filter((s) => !KNOWN_SHAPES.includes(s))).toEqual([]))
  it.each(shapes)('%s bleibt etwa in seinem Kasten', (shape) => {
    const m = furnitureMesh(shape, 900, 700, 800, '#c49a6c').solid
    expect(m.positions.length).toBeGreaterThan(100)
    expect(m.positions.every(Number.isFinite)).toBe(true)
    m.positions.forEach((v, i) => {
      const limit = [0.46, 0.96, 0.4][i % 3]!
      expect(Math.abs(v)).toBeLessThanOrEqual(limit)
    })
  })
  const spots = (m: MeshData) => Array.from({ length: m.positions.length / 3 }, (_, i) => [0, 2, 1].map((k) => Math.round(m.positions[i * 3 + k]! * 1000 * (k === 2 ? -1 : 1))) as [number, number, number])
  it.each(['table', 'desk'])('%s: unter der Platte stehen nur vier Eckbeine', (shape) => {
    const below = spots(furnitureMesh(shape, 1400, 800, 750, '#c49a6c', { underside: { plate: 60, leg: 80 }, seat: null }).solid).filter(([, , z]) => z < 690)
    expect(below.length).toBeGreaterThan(0)
    expect(below.every(([x, y]) => Math.abs(x) >= 620 && Math.abs(y) >= 320)).toBe(true)
  })
  it('hält Sitz und Lehne in den Maßen des Katalogs', () => {
    for (const [h, seat] of [[850, { height: 460, back: 60 }], [1100, { height: 650, back: 120 }]] as const) {
      const above = spots(furnitureMesh('chair', 500, 520, h, '#c49a6c', { underside: null, seat }).solid).filter(([, , z]) => z > seat.height)
      expect(Math.max(...above.map((v) => v[2]))).toBe(h)
      expect(above.every(([, y]) => y >= 260 - seat.back)).toBe(true)
    }
  })
})
