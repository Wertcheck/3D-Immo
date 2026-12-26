/** Zufällige Zeichenschritte gegen die echten Modellregeln; läuft nur mit Testserver (IMMO_STUB=http://...). */
import { describe, expect, it } from 'vitest'
import { Draft, newLevel, UserError } from '../src/model/draft'
import type { Building, ModelOp, Point } from '../src/model/types'
import { IN } from './plan'

const base = process.env.IMMO_STUB
const random = (seed: number) => () => ((seed = (seed * 48271) % 2147483647) / 2147483647)

describe.skipIf(!base)('Operationen gegen immo_model', () => {
  const headers = { Authorization: 'Bearer stub.regeln', 'Content-Type': 'application/json' }
  const call = async (path: string, body: unknown) => {
    const r = await fetch(`${base}/v1${path}`, { method: 'POST', headers, body: JSON.stringify(body) })
    return { status: r.status, body: await r.json() as Record<string, unknown> & { id: string; revision: string; model: Building } }
  }
  it.each([11, 22, 33, 44, 55, 66])('Startwert %i', { timeout: 60_000 }, async (seed) => {
    const rnd = random(seed)
    const org = await call('/organizations', { name: 'Test' })
    const project = await call(`/organizations/${org.body.id}/projects`, { name: 'P' })
    let state = (await call(`/projects/${project.body.id}/buildings`, { name: 'B' })).body
    const send = async (operations: ModelOp[]) => call(`/buildings/${state.id}/operations`, { baseRevision: state.revision, operations })
    const created = await send([{ op: 'AddElement', levelId: null, element: newLevel(0, 0, 2600, true) }])
    expect(created.status, JSON.stringify(created.body)).toBe(201)
    state = created.body
    const refused: string[] = []
    let done = 0
    const point = (): Point => ({ x: Math.round(rnd() * 12) * 1000, y: Math.round(rnd() * 9) * 1000 })
    for (let step = 0; step < 60; step++) {
      const d = new Draft(state.model.levels[0]!)
      const dice = rnd()
      const wall = d.level.walls[Math.floor(rnd() * d.level.walls.length)]
      let label = 'Wand'
      try {
        if (dice < 0.55 || !wall) {
          const [a, b] = [point(), point()]
          if (rnd() < 0.8) b[rnd() < 0.5 ? 'x' : 'y'] = rnd() < 0.5 ? a.x : a.y
          const made = new Set(d.wall(a, b, IN))
          d.rooms((f) => f.rings.flat().some((s) => made.has(s.wallId)))
        } else if (dice < 0.75) {
          label = 'Öffnung'
          d.opening(wall.id, rnd() < 0.5 ? 'door' : 'window', rnd() * d.index.length(wall))
        } else if (dice < 0.9) {
          label = 'Löschen'
          d.removeWall(wall.id)
        } else {
          label = 'Schieben'
          const [a, b] = d.index.axis(wall)
          const delta = a.x === b.x ? { x: 100, y: 0 } : { x: 0, y: 100 }
          d.shift(d.side([wall.startNode, wall.endNode], delta), delta)
        }
      } catch (error) {
        if (error instanceof UserError) continue
        throw error
      }
      if (!d.ops.length || d.ops.length > 100) continue
      const answer = await send(d.ops)
      if (answer.status === 201) {
        state = answer.body
        done++
        // das lokale Ergebnis stimmt mit dem des Servers überein
        const ids = (l: { walls: { id: string }[]; spaces: { id: string }[] }) => [...l.walls, ...l.spaces].map((x) => x.id).sort()
        expect(ids(d.level)).toEqual(ids(state.model.levels[0]!))
      } else refused.push(`${label}: ${String(answer.body.detail)} ${JSON.stringify(answer.body.violations ?? answer.body.errors)}`)
    }
    expect(done).toBeGreaterThan(20)
    // schräge Wände, die sich auf wenige mm nahe kommen, darf der Server ablehnen
    expect(refused.length, refused.join('\n')).toBeLessThanOrEqual(1)
  })
})
