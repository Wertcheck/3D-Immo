import type { LoginProvider, Session } from './types'

const call = (path: string, body: unknown = {}) =>
  fetch(`/dev-auth/${path}`, { method: 'POST', headers: { 'X-Immo-Dev': '1' }, body: JSON.stringify(body) })

async function session(response: Response): Promise<Session> {
  if (response.status === 502) throw new Error('Der Anmeldedienst der Entwicklungsumgebung läuft nicht.')
  if (!response.ok) throw new Error('Bitte einen Namen aus Buchstaben und Ziffern eingeben.')
  const { name, token, expiresIn } = (await response.json()) as { name: string; token: string; expiresIn: number }
  return { name, person: name, token, expiresAt: Date.now() + expiresIn * 1000 }
}

const provider: LoginProvider = {
  kind: 'name',
  signIn: async (name) => session(await call('login', { name })),
  refresh: async () => {
    const response = await call('refresh')
    return response.ok ? session(response) : null
  },
  signOut: async () => {
    if (!(await call('logout')).ok) throw new Error('Abmelden fehlgeschlagen')
  },
}
export default provider
