/** Alles, was die App von einer Anmeldung braucht. Der OIDC-Anbieter ist offen (Q-09). */
export interface Session {
  name: string
  /** Eindeutige Kennung der Person beim Anbieter; bleibt bei jeder Erneuerung gleich. */
  person: string
  /** Kurzlebig; liegt nur im Arbeitsspeicher. */
  token: string
  expiresAt: number
}

export interface LoginProvider {
  /** `none`: Es gibt noch keine Anmeldung. */
  kind: 'name' | 'none'
  signIn(name: string): Promise<Session>
  /** Sitzung erneuern; null, wenn keine besteht. */
  refresh(): Promise<Session | null>
  signOut(): Promise<void>
}
