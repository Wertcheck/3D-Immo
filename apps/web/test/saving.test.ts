import { expect, it } from 'vitest'
import { allSaved, allSettled, inLine, settled, unsaved } from '../src/ui/saving'

it('speichert je Objekt der Reihe nach, auch nach einem Fehler, und weiß, was offen ist', async () => {
  const done: string[] = []
  const work = (name: string, ms: number, fails = false) => async () => {
    await new Promise((r) => setTimeout(r, ms))
    done.push(name)
    if (fails) throw new Error(name)
    return name
  }
  const [a, b, other] = [inLine('x', work('a', 20, true)), inLine('x', work('b', 1)), inLine('y', work('c', 5))]
  a.catch(() => undefined)
  expect(unsaved()).toBe(true)
  expect(await settled('x')).toBe(false)
  expect(done).toEqual(['c', 'a', 'b'])
  await expect(a).rejects.toThrow('a')
  expect([await b, await other]).toEqual(['b', 'c'])
  expect(await allSettled()).toBe(true)
  expect(unsaved()).toBe(false)
})

it('merkt sich ein Scheitern, solange danach noch gespeichert wird', async () => {
  const late = (value: unknown) => () => new Promise((done) => setTimeout(done, 5, value))
  void inLine('z', late(false))
  void inLine('z', late(true))
  await expect(allSaved('Kein Link.')).rejects.toThrow('Kein Link.')
  await expect(allSaved('Kein Link.')).resolves.toBeUndefined()
})
