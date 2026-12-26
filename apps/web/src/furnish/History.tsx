import { useState } from 'react'
import { useMe } from '../App'
import { api, type VariantRevision } from '../api/client'
import { dateTime } from '../model/labels'
import { Badge, Button, Dialog, Empty, Loaded, Notice, useFeedback, useLoad } from '../ui/kit'
import type { Designing } from './useVariant'

/** Frühere Stände einer Variante; Zurückholen legt einen neuen Stand an, verloren geht nichts. */
export function History({ design, close }: { design: Designing; close: () => void }) {
  const { me } = useMe()
  const { say } = useFeedback()
  const { id, revision } = design.state.variant
  const [older, setOlder] = useState<VariantRevision[]>([])
  const load = useLoad(async () => ({ list: await api.variantHistory(id, revision) }), [id, revision])
  const restore = async (r: VariantRevision) => {
    if (!await design.restore(r.revision)) return
    say('Früherer Stand zurückgeholt')
    close()
  }
  const what = (r: VariantRevision) => r.restoredFrom !== null ? `Stand ${r.restoredFrom} zurückgeholt` : r.revision === 0 ? 'Angelegt' : r.author === 'assistant' ? 'Vorschlag übernommen' : 'Geändert'
  return (
    <Dialog title="Frühere Stände" onClose={close} wide>
      <Loaded from={load}>
        {({ list }) => !list ? <Empty icon="info" title="Noch kein Verlauf">Dieser Server merkt sich frühere Stände noch nicht. Mit Rückgängig nehmen Sie die Schritte aus diesem Besuch zurück.</Empty> : (
          <>
            <Notice>Holen Sie einen Stand zurück, entsteht daraus ein neuer. Die übrigen bleiben erhalten. Der Name der Variante ändert sich nicht.</Notice>
            <ul className="rows">
              {[...list, ...older].map((r) => (
                <li key={r.revision}>
                  <span className="grow"><strong>Stand {r.revision}: {what(r)}</strong><small>{dateTime(r.createdAt)}, {r.createdBy === me.userId ? 'von Ihnen' : 'von einem anderen Mitglied'}</small></span>
                  {r.revision === revision ? <Badge tone="good">Aktuell</Badge> : <Button busy={design.busy} aria-label={`Stand ${r.revision} zurückholen`} onClick={() => void restore(r)}>Zurückholen</Button>}
                </li>
              ))}
            </ul>
            <Older id={id} below={(older.at(-1) ?? list.at(-1))?.revision ?? 0} onMore={(more) => setOlder([...older, ...more])} />
          </>
        )}
      </Loaded>
    </Dialog>
  )
}

function Older({ id, below, onMore }: { id: string; below: number; onMore: (list: VariantRevision[]) => void }) {
  const { fail } = useFeedback()
  const [busy, setBusy] = useState(false)
  if (below <= 0) return null
  return <Button busy={busy} onClick={() => {
    setBusy(true)
    void api.variantHistory(id, below - 1).then((more) => onMore(more ?? []), fail).finally(() => setBusy(false))
  }}>Ältere anzeigen</Button>
}
