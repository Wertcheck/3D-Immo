import { useEffect, useState } from 'react'
import { auth } from '../auth/session'
import { Button, Notice, TextField, errorText } from '../ui/kit'
import { Icon } from '../ui/icons'

export function SignIn() {
  const [name, setName] = useState('')
  useEffect(() => void (document.title = 'Anmelden | 3D-Immo'), [])
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  return (
    <main className="signin">
      <div className="card">
        <Icon name="house" size={40} />
        <h1>3D-Immo</h1>
        <p>Grundrisse zeichnen, in 3D ansehen und einrichten.</p>
        {auth.kind === 'none' ? <Notice>Die Anmeldung ist für diese Installation noch nicht eingerichtet.</Notice> : (
          <form onSubmit={(e) => {
            e.preventDefault()
            setBusy(true)
            auth.signIn(name.trim()).catch((x) => (setError(errorText(x)), setBusy(false)))
          }}>
            <TextField label="Name" hint="Entwicklungsanmeldung ohne Passwort, nur auf diesem Rechner." required autoFocus autoComplete="username"
              value={name} error={error} onChange={(e) => (setName(e.target.value), setError(null))} />
            <Button type="submit" look="primary" busy={busy}>Anmelden</Button>
          </form>
        )}
      </div>
    </main>
  )
}
