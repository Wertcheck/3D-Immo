import type { LoginProvider } from './types'

const provider: LoginProvider = {
  kind: 'none',
  signIn: () => Promise.reject(new Error('Die Anmeldung ist noch nicht eingerichtet.')),
  refresh: () => Promise.resolve(null),
  signOut: () => Promise.resolve(),
}
export default provider
