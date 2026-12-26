import { beforeEach, expect, it, vi } from 'vitest'
import type { Session } from '../src/auth/types'

const provider = vi.hoisted(() => ({ kind: 'name', signIn: vi.fn(), refresh: vi.fn(), signOut: vi.fn() }))
vi.mock('#login', () => ({ default: provider }))
const of = (person: string, seconds = 900): Session => ({ name: person, person, token: `t-${person}`, expiresAt: Date.now() + seconds * 1000 })
const later = <T,>() => { let done!: (v: T) => void; return { promise: new Promise<T>((r) => (done = r)), done } }
const reload = vi.fn()
const fresh = async () => ({ ...(await import('../src/auth/session')), ...(await import('../src/ui/saving')), ...(await import('../src/api/client')) })

beforeEach(() => {
  vi.resetModules()
  vi.resetAllMocks()
  vi.stubGlobal('location', { reload, origin: 'http://x', hash: '' })
  vi.stubGlobal('history', { replaceState: () => undefined })
  provider.signIn.mockImplementation((name: string) => Promise.resolve(of(name)))
  provider.signOut.mockResolvedValue(undefined)
})

it('eine laufende Erneuerung setzt die Sitzung nach dem Abmelden nicht wieder', async () => {
  const { auth } = await fresh()
  await auth.signIn('A')
  const answer = later<Session | null>()
  provider.refresh.mockReturnValue(answer.promise)
  const renewed = auth.refresh()
  const out = auth.signOut()
  answer.done(of('A'))
  await Promise.all([renewed, out])
  expect([auth.get(), await auth.refresh(), reload.mock.calls.length]).toEqual([null, null, 1])
  await expect(auth.token()).rejects.toThrow()
})
it('eine Erneuerung von vor der Anmeldung überschreibt diese nicht', async () => {
  const { auth } = await fresh()
  const answer = later<Session | null>()
  provider.refresh.mockReturnValue(answer.promise)
  const old = auth.refresh()
  await auth.signIn('A')
  answer.done(null)
  await old
  expect(auth.get()?.person).toBe('A')
})
it('kommt beim Erneuern eine andere Person zurück, lädt die Seite neu, ohne deren Token zu benutzen', async () => {
  const { auth } = await fresh()
  provider.signIn.mockResolvedValue(of('A', 1))
  await auth.signIn('A')
  provider.refresh.mockResolvedValue(of('B'))
  await expect(auth.token()).rejects.toThrow()
  expect([auth.get(), reload.mock.calls.length]).toEqual([null, 1])
})
it('nach abgelaufener Sitzung beginnt eine neue Anmeldung mit leerer Seite', async () => {
  const { auth } = await fresh()
  await auth.signIn('A')
  provider.refresh.mockResolvedValue(null)
  await auth.refresh()
  expect([auth.get(), reload.mock.calls.length]).toEqual([null, 0])
  await auth.signIn('B')
  expect([auth.get(), reload.mock.calls.length]).toEqual([null, 1])
})
it('misslingt das Abmelden, bleibt alles, wie es war', async () => {
  const { auth } = await fresh()
  await auth.signIn('A')
  provider.signOut.mockRejectedValue(new Error('offline'))
  await expect(auth.signOut()).rejects.toThrow('offline')
  expect([await auth.token(), reload.mock.calls.length]).toEqual(['t-A', 0])
})
it('Abmelden bricht Laufendes ab und startet Wartendes nicht mehr; Anlegen und Hochladen zählen als offen', async () => {
  const { auth, api, inLine, unsaved } = await fresh()
  await auth.signIn('A')
  const sent: (string | null)[] = []
  vi.stubGlobal('fetch', (_: string, init: RequestInit) => new Promise((_done, no) => {
    sent.push(new Headers(init.headers).get('Authorization'))
    init.signal!.addEventListener('abort', () => no(init.signal!.reason))
  }))
  const next = vi.fn(async () => undefined)
  const jobs = [inLine('x', () => api.createProject('o', 'P')), inLine('x', next)]
  const results = Promise.allSettled(jobs)
  await vi.waitFor(() => expect(sent).toEqual(['Bearer t-A']))
  expect(unsaved()).toBe(true)
  await auth.signOut()
  expect((await results).map((r) => r.status)).toEqual(['rejected', 'rejected'])
  expect([next.mock.calls.length, unsaved(), sent.length]).toEqual([0, false, 1])

  vi.resetModules()
  const again = await fresh()
  await again.auth.signIn('A')
  const upload = again.api.upload('p', new File(['x'], 'a.png', { type: 'image/png' }), 'photo', () => undefined)
  expect(again.unsaved()).toBe(true)
  await again.auth.signOut()
  await expect(upload).rejects.toThrow()
})
