import { useState } from 'react'
import { newLevel } from '../model/draft'
import { levelName, parseLength } from '../model/labels'
import type { Level } from '../model/types'
import { FormDialog, Select, TextField } from '../ui/kit'
import { Icon } from '../ui/icons'
import { go } from '../ui/route'
import { useProposals } from '../views/proposals'
import type { Editing } from './useBuilding'

const create = async (editing: Editing, level: Level) => {
  const ok = await editing.edit([{ op: 'AddElement', levelId: null, element: level }])
  if (!ok) throw new Error('Die Etage konnte nicht angelegt werden.')
  return level.id
}

/** Erster Schritt eines neuen Gebäudes: Wie soll gezeichnet werden? */
export function FirstLevel({ editing }: { editing: Editing }) {
  const [busy, setBusy] = useState(false)
  const proposals = useProposals()
  const start = (calibrated: boolean) => {
    setBusy(true)
    create(editing, newLevel(0, 0, 2500, calibrated)).catch(() => setBusy(false))
  }
  return (
    <main className="start">
      <h2>Wie möchten Sie beginnen?</h2>
      <div className="choices">
        <button type="button" disabled={busy} onClick={() => start(true)}><Icon name="ruler" size={34} /><strong>Mit echten Maßen zeichnen</strong>
          <span>Sie haben gemessen oder kennen die Maße. Alle Längen gelten sofort in Metern.</span></button>
        <button type="button" disabled={busy} onClick={() => start(false)}><Icon name="image" size={34} /><strong>Einen Plan nachzeichnen</strong>
          <span>Sie laden einen Grundriss hoch und zeichnen darüber. Ein bekanntes Maß legt danach den Maßstab fest.</span></button>
        {proposals && <button type="button" disabled={busy} onClick={() => go(`/p/${editing.state.projectId}`)}><Icon name="spark" size={34} /><strong>Einen Plan erkennen lassen</strong>
          <span>Wählen Sie im Projekt beim Grundriss „Wände erkennen“. Sie prüfen den Vorschlag und übernehmen ihn selbst.</span></button>}
      </div>
    </main>
  )
}

export function AddLevelDialog({ editing, close, onAdded }: { editing: Editing; close: () => void; onAdded: (id: string) => void }) {
  const levels = [...editing.model.levels].sort((a, b) => a.index.value - b.index.value)
  const [low, top] = [levels[0], levels.at(-1)]
  const [place, setPlace] = useState('up')
  const [height, setHeight] = useState('2,50')
  const [scale, setScale] = useState('yes')
  const mm = parseLength(height)
  const build = () => {
    if (mm === null || mm < 1500 || mm > 10_000) throw new Error('Die Raumhöhe muss zwischen 1,50 m und 10 m liegen.')
    const slab = 250
    return place === 'up'
      ? newLevel((top?.index.value ?? -1) + 1, top ? top.elevation.value + top.defaultHeight.value + slab : 0, mm, scale === 'yes')
      : newLevel((low?.index.value ?? 1) - 1, (low?.elevation.value ?? 0) - mm - slab, mm, scale === 'yes')
  }
  return (
    <FormDialog title="Etage hinzufügen" action="Hinzufügen" onClose={close} onSubmit={async () => onAdded(await create(editing, build()))}>
      <Select label="Lage" value={place} onChange={(e) => setPlace(e.target.value)} options={[
        ['up', `Oben: ${levelName(newLevel((top?.index.value ?? -1) + 1, 0, 1, true))}`],
        ['down', `Unten: ${levelName(newLevel((low?.index.value ?? 1) - 1, 0, 1, true))}`]]} />
      <TextField label="Raumhöhe in m" value={height} inputMode="decimal" onChange={(e) => setHeight(e.target.value)} />
      <Select label="Zeichnen" value={scale} onChange={(e) => setScale(e.target.value)} options={[['yes', 'Mit echten Maßen'], ['no', 'Plan nachzeichnen, Maßstab später festlegen']]} />
    </FormDialog>
  )
}
