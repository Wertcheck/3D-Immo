import { describe, expect, it } from 'vitest'
import { clippedOpenings, crossing, footprints, signedArea, spaceArea } from '../src/model/geometry'
import { faces } from '../src/model/rooms'
import { snap } from '../src/model/snap'
import { applyAll, UserError } from '../src/model/draft'
import { parseEuro, parseLength } from '../src/model/labels'
import { apartment, building, draw, empty, IN, OUT, p, rectangle } from './plan'

describe('Geometrie', () => {
  it('berechnet die Innenfläche ohne halbe Wanddicken', () => {
    const { level, index } = rectangle(5000, 4000)
    // Achsmass abzüglich Wandstreifen (Ecken zählen doppelt, wie in immo_interior)
    expect(spaceArea(index, level.spaces[0]!)).toBeCloseTo(4700 * 3700)
  })
  it('schneidet Wandecken auf Gehrung', () => {
    const { level, index } = rectangle(5000, 4000)
    const all = level.walls.flatMap((w) => footprints(index).get(w.id)!.outline)
    expect(Math.min(...all.map((q) => q.x))).toBeCloseTo(-150)
    expect(Math.max(...all.map((q) => q.y))).toBeCloseTo(4150)
    const area = level.walls.reduce((s, w) => s + Math.abs(signedArea(footprints(index).get(w.id)!.outline)), 0)
    expect(area).toBeCloseTo(5300 * 4300 - 4700 * 3700)
  })
  it('findet nur Schnitte im Inneren', () => {
    expect(crossing(p(0, 0), p(10, 0), p(5, -5), p(5, 5))).toEqual(p(5, 0))
    expect(crossing(p(0, 0), p(10, 0), p(0, 0), p(5, 5))).toBeNull()
  })
  it.each([['4,20', 4200], ['4.2 m', 4200], ['420 cm', 4200], ['4200mm', 4200], ['abc', null], ['', null]])('liest %s', (text, mm) => {
    expect(parseLength(text)).toBe(mm)
  })
  it.each([['1500', 1500], ['1.500', 1500], ['1 500 €', 1500], ['1500,00', 1500], ['1.500.000', 1_500_000], ['1500.50', null], ['12,50', null], ['1.5', null], ['0', null], ['-5', null], ['99999999', null], ['', null]])('liest den Betrag %s', (text, value) => {
    expect(parseEuro(text)).toBe(value)
  })
  it('löscht eine Etage samt Inhalt sofort in der Anzeige', () => {
    const [one, two] = [rectangle().level, rectangle().level]
    expect(applyAll(building(one, two), [{ op: 'DeleteLevel', levelId: one.id }]).levels.map((l) => l.id)).toEqual([two.id])
  })
})

// gleiche Fälle wie test_mesh.py in packages/geometry
describe('Öffnungen an Ecken und Knicken', () => {
  const place = (d: ReturnType<typeof empty>, wall: number, offset: number, width: number) => {
    const id = d.opening(d.level.walls[wall]!.id, 'door', 2000)
    d.set(id, 'width', width)
    d.set(id, 'offset', offset)
    return id
  }
  const bent = (degrees: number, one: number, two: number, side: ['left' | 'center', 'right' | 'center'] = ['center', 'center']) => {
    const rise = Math.round(4000 * Math.tan((degrees * Math.PI) / 180))
    const d = empty()
    const corners = [p(0, 0), p(4000, 0), p(8000, rise), p(8000, 5000), p(0, 5000)]
    corners.forEach((c, i) => d.wall(c, corners[(i + 1) % 5]!, { ...OUT, thickness: [one, two, 365, 365, 365][i]! }))
    side.forEach((s, i) => d.set(d.level.walls[i]!.id, 'alignment', s))
    d.rooms(() => true)
    return d
  }
  it.each([-12, -5, -2, 0, 1, 3.5, 5, 6, 9, 14].flatMap((k) => [[k, 365, 240], [k, 300, 300]] as const))('Knick %d Grad, Wände %d und %d: volle Breite', (degrees, one, two) => {
    const d = bent(degrees, one, two)
    const [a, b] = [place(d, 0, 3000, 850), place(d, 1, 100, 600)]
    expect(clippedOpenings(d.index).size).toBe(0)
    const cuts = [...footprints(d.index).values()].flatMap((f) => f.cuts)
    expect(new Map(cuts.map((c) => [c.opening.id, c.u1 - c.u0]))).toEqual(new Map([[a, 850], [b, 600]]))
  })
  it.each([[5, 365, 240], [-2, 240, 240]] as const)('Knick %d Grad: Raum und Wände füllen genau das Außenmaß', (degrees, one, two) => {
    const d = bent(degrees, one, two, one === two ? ['left', 'right'] : ['center', 'center'])
    const axis = signedArea(d.index.rings(d.level.spaces[0]!)[0]!)
    const within = [...footprints(d.index).values()].reduce((sum, f) => sum + Math.abs(signedArea(f.outline)), 0)
    const room = spaceArea(d.index, d.level.spaces[0]!)
    expect(room).toBeLessThan(axis)
    // Außenumriss je nach Achslage höchstens eine Wanddicke rundum
    expect(room + within).toBeGreaterThan(axis)
    expect(room + within).toBeLessThan(axis + 27_000 * 365)
  })
  it('kürzt nur, was in den Eckbereich reicht, und nennt es', () => {
    const d = empty()
    const c = [p(0, 0), p(4000, 0), p(4000, 3000), p(0, 3000)]
    c.forEach((q, i) => d.wall(q, c[(i + 1) % 4]!, { ...OUT, thickness: 365 }))
    const [short, gone, ok] = [place(d, 0, 0, 885), place(d, 1, 20, 150), place(d, 2, 200, 900)]
    expect(clippedOpenings(d.index)).toEqual(new Map([[short, 702], [gone, 0]]))
    expect([...footprints(d.index).values()].flatMap((f) => f.cuts.map((x) => x.opening.id))).toEqual([short, ok])
  })
})

describe('Fang', () => {
  const { index } = rectangle(5000, 4000)
  const options = { radius: 200, grid: 100 }
  it('bevorzugt Ecken', () => expect(snap(index, p(5120, 90), options)).toMatchObject({ kind: 'node', point: p(5000, 0) }))
  it('rastet auf der Wandachse ein', () =>
    expect(snap(index, p(2460, 80), options)).toMatchObject({ kind: 'wall', point: p(2500, 0) }))
  it('hält begonnene Wände waagrecht', () =>
    expect(snap(index, p(9040, 7130), { ...options, from: p(7000, 7000) })).toMatchObject({ kind: 'axis', point: { y: 7000 } }))
  it('richtet an anderen Ecken aus', () => expect(snap(index, p(8020, 4090), options).point.y).toBe(4000))
  it('fällt auf das Raster zurück', () => expect(snap(index, p(8040, 7060), options)).toMatchObject({ kind: 'grid', point: p(8000, 7100) }))
  it('ignoriert die verschobene Ecke selbst', () => {
    const own = index.level.nodes[0]!
    expect(snap(index, own.position.value, { ...options, skip: own.id }).nodeId).toBeUndefined()
  })
})

describe('Raumerkennung', () => {
  it('erkennt einen Raum mit richtigem Umlaufsinn', () => {
    const { level } = rectangle()
    expect(level.spaces).toHaveLength(1)
    const [face] = faces(level)
    expect(signedArea(face!.points[0]!)).toBeGreaterThan(0)
  })
  it('ignoriert freie Wandenden', () => {
    const d = rectangle()
    d.wall(p(2000, 0), p(2000, 1500), IN)
    expect(faces(d.level)).toHaveLength(1)
  })
  it('erkennt Löcher', () => {
    const d = rectangle(9000, 9000)
    draw(d, IN, p(3000, 3000), p(5000, 3000), p(5000, 5000), p(3000, 5000), p(3000, 3000))
    const big = faces(d.level).find((f) => f.rings.length === 2)!
    expect(signedArea(big.points[1]!)).toBeLessThan(0)
    expect(d.level.spaces).toHaveLength(2)
    expect(d.level.spaces.find((s) => s.boundary.value.length === 2)).toBeDefined()
  })
  it('zählt die Räume der Referenzwohnung', () => {
    const { level, index } = apartment()
    expect(level.spaces).toHaveLength(5)
    const total = level.spaces.reduce((s, x) => s + spaceArea(index, x), 0) / 1e6
    expect(total).toBeGreaterThan(88)
    expect(total).toBeLessThan(103)
  })
})

describe('Bearbeiten', () => {
  it('teilt Wände an Anschlüssen und erhält Öffnungen', () => {
    const d = rectangle(6000, 4000)
    const south = d.level.walls.find((w) => d.index.axis(w).every((q) => q.y === 0))!
    d.opening(south.id, 'window', 4500)
    const [before] = d.index.ends(d.level.openings[0]!)!
    draw(d, IN, p(3000, 0), p(3000, 4000))
    expect(d.level.spaces).toHaveLength(2)
    expect(d.level.walls).toHaveLength(7)
    expect(d.index.ends(d.level.openings[0]!)![0]).toEqual(before)
  })
  it('teilt, ohne etwas zu löschen: sonst entstünden Rückfragen zu nie Gelöschtem', () => {
    const d = apartment()
    draw(d, IN, p(1000, 0), p(1000, 9000))
    expect(new Set(d.ops.map((o) => o.op))).toEqual(new Set(['AddElement', 'SplitWall', 'SetAttribute']))
  })
  it('lehnt einen Anschluss mitten im Fenster ab', () => {
    const d = rectangle(6000, 4000)
    d.opening(d.level.walls[0]!.id, 'window', 3000)
    expect(() => d.wall(p(3000, 0), p(3000, 4000), IN)).toThrow(UserError)
  })
  it('verbindet sich kreuzende Wände', () => {
    const d = empty()
    d.wall(p(0, 1000), p(4000, 1000), IN)
    expect(d.wall(p(2000, 0), p(2000, 3000), IN)).toHaveLength(2)
    expect(d.level.walls).toHaveLength(4)
  })
  it('vereint Räume beim Löschen der Trennwand', () => {
    const d = draw(rectangle(6000, 4000), IN, p(2000, 0), p(2000, 4000))
    const keep = [...d.level.spaces].sort((a, b) => spaceArea(d.index, b) - spaceArea(d.index, a))[0]!.id
    d.removeWall(d.level.walls.find((w) => d.index.axis(w).every((q) => q.x === 2000))!.id)
    expect(d.level.spaces.map((s) => s.id)).toEqual([keep])
    expect(spaceArea(d.index, d.level.spaces[0]!)).toBeCloseTo(5700 * 3700)
  })
  it('entfernt den Raum, wenn die Aussenwand fällt', () => {
    const d = rectangle()
    d.removeWall(d.level.walls[0]!.id)
    expect(d.level.spaces).toHaveLength(0)
    expect(d.level.nodes).toHaveLength(4)
  })
  it('setzt Längen und hält Seiten gerade', () => {
    const d = rectangle(5000, 4000)
    const south = d.level.walls.find((w) => d.index.axis(w).every((q) => q.y === 0))!
    d.setLength(south.startNode, south.endNode, 6200)
    expect(new Set(d.level.nodes.map((n) => n.position.value.x))).toEqual(new Set([0, 6200]))
  })
  it('hält Fenster beim Verschieben des Wandanfangs an Ort und Stelle', () => {
    const d = rectangle(5000, 4000)
    const w = d.level.walls[0]!
    d.opening(w.id, 'window', 3000)
    const before = d.index.ends(d.level.openings[0]!)!
    d.shift(d.side([w.startNode], p(-800, 0)), p(-800, 0))
    expect(d.index.ends(d.level.openings[0]!)).toEqual(before)
  })
  it('setzt Öffnungen in den nächsten freien Abschnitt', () => {
    const d = rectangle(5000, 4000)
    const id = d.level.walls[0]!.id
    d.opening(id, 'door', 1000)
    d.opening(id, 'door', 1200)
    const [a, b] = d.level.openings.map((o) => o.offset.value)
    expect([a, b]).toEqual([550, 1450])
  })
})
