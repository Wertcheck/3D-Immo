import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it, vi } from 'vitest'
vi.hoisted(() => Object.assign(globalThis, { matchMedia: () => ({ matches: false, addEventListener: () => undefined }), location: { hash: '' } }))
import { Conflicts } from '../src/editor/Conflicts'
import { Panel } from '../src/editor/Panel'
import type { Editing } from '../src/editor/useBuilding'
import type { Conflict, Level, Sourced, Wall } from '../src/model/types'
import { FeedbackProvider } from '../src/ui/kit'
import { building, rectangle } from './plan'

const level: Level = rectangle().level
const found = <T,>(value: T): Sourced<T> => ({ value, confidence: 0.73, verification: 'unverified', provenance: { method: 'floorplan_extraction', createdAt: '2027-01-01T00:00:00Z' } })
const wall: Wall = { ...level.walls[0]!, thickness: found(365) }
const editing = { state: { id: 'b', projectId: 'p' }, model: building(level) } as Editing
const nothing = () => undefined
const text = (node: Parameters<typeof renderToStaticMarkup>[0]) => renderToStaticMarkup(createElement(FeedbackProvider, null, node)).replace(/<[^>]+>/g, ' ')

// Die Werte der Erkennung sind nicht kalibriert: nie als Wahrscheinlichkeit zeigen
it('Widersprüche nennen keine Prozentwerte', () => {
  const conflict = { id: 'c', kind: 'value', elementId: wall.id, elementType: 'wall', levelId: level.id, field: 'thickness', existing: level.walls[0]!.thickness, proposed: wall.thickness, existingElement: null, proposedElement: null, deletionId: null, certainty: null, status: 'open' } satisfies Conflict
  const shown = text(createElement(Conflicts, { editing, conflicts: [conflict], close: nothing }))
  expect(shown).not.toMatch(/%|73|Sicherheit/)
  expect(shown).toMatch(/Von Hand gezeichnet, ok/)
  expect(shown).toMatch(/Aus Grundriss erkannt, prüfen/)
})
it('Herkunft nennt nur "prüfen" oder "ok"', () => {
  const shown = text(createElement(Panel, { editing, level, item: wall, select: nothing, remove: nothing, addLevel: nothing, removeLevel: nothing, setTool: nothing, backdrop: null, setBackdrop: nothing, lengths: true, setLengths: nothing }))
  expect(shown).toContain('Herkunft der Angaben')
  expect(shown).not.toMatch(/%|73/)
  expect(shown).toMatch(/Aus Grundriss erkannt\s+prüfen/)
  expect(shown).toMatch(/Von Hand gezeichnet\s+ok/)
})
