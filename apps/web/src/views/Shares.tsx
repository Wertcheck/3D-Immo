import { useRef, useState } from 'react'
import { api, ApiError, type Share, type ShareItemIn } from '../api/client'
import { date, dateTime, levelName } from '../model/labels'
import { Badge, Button, Dialog, FormDialog, Loaded, Loading, Notice, Select, TextField, useFeedback, useLoad } from '../ui/kit'
import { Icon } from '../ui/icons'
import { allSaved, allSettled } from '../ui/saving'

export function ShareSection({ projectId, version }: { projectId: string; version: number }) {
  const { ask, say, fail } = useFeedback()
  const list = useLoad(() => api.shares(projectId), [projectId, version])
  const [creating, setCreating] = useState(false)
  const revoke = async (s: Share) => {
    if (!await ask({ title: 'Freigabe beenden?', action: 'Freigabe beenden', danger: true, text: <p>Der Link <strong>{s.name}</strong> funktioniert danach nicht mehr.</p> })) return
    try {
      await api.deleteShare(s.id)
      say('Freigabe beendet')
    } catch (e) { fail(e) }
    list.reload()
  }
  return (
    <section className="card">
      <div className="card-head"><h2>Freigaben</h2><Button icon="share" onClick={() => setCreating(true)}>Link erstellen</Button></div>
      <Loaded from={list}>
        {(shares) => shares.length ? (
          <ul className="rows">
            {shares.map((s) => {
              const over = new Date(s.expiresAt) < new Date()
              return (
                <li key={s.id}><Icon name="share" />
                  <span className="grow"><strong>{s.name}</strong><small>{s.items.map((i) => i.title).join(', ')}</small></span>
                  <Badge tone={over ? 'neutral' : 'good'}>{over ? 'Abgelaufen' : `Bis ${date(s.expiresAt)}`}</Badge>
                  <Button look="quiet" icon="trash" compact onClick={() => revoke(s)}>{`Freigabe ${s.name} beenden`}</Button>
                </li>
              )
            })}
          </ul>
        ) : <p className="muted">Mit einem Link zeigen Sie anderen einen Grundriss oder ein 3D-Modell, ohne dass sie sich anmelden müssen.</p>}
      </Loaded>
      {creating && <ShareDialog projectId={projectId} onClose={() => (setCreating(false), list.reload())} />}
    </section>
  )
}

const MAX_ITEMS = 10

/** Alles Freigebbare eines Projekts; Varianten nur für das vorgewählte Gebäude. */
async function choices(projectId: string, only?: string) {
  await allSettled()
  const buildings = (await api.buildings(projectId)).filter((b) => !only || b.id === only)
  return Promise.all(buildings.map(async (b) => {
    const [{ model }, variants] = await Promise.all([api.building(b.id), api.variants(b.id).catch(() => [])])
    const calibrated = model.levels.length > 0 && model.levels.every((l) => l.scaleStatus.value === 'calibrated')
    const items: { key: string; text: string; item: ShareItemIn; blocked?: string }[] = [
      ...model.levels.map((l) => ({ key: `${b.id}|${l.id}`, text: `Grundriss ${levelName(l)}`, item: { kind: 'plan_svg' as const, buildingId: b.id, levelId: l.id } })),
      ...(model.levels.length ? [{ key: b.id, text: '3D-Modell, leer', item: { kind: 'model_glb' as const, buildingId: b.id }, ...(calibrated ? {} : { blocked: 'erst nach dem Festlegen des Maßstabs' }) }] : []),
      ...(calibrated ? variants.map((v) => ({ key: `${b.id}/${v.id}`, text: `3D-Modell mit „${v.name}“`, item: { kind: 'model_glb' as const, buildingId: b.id, variantId: v.id } })) : []),
    ]
    return { id: b.id, name: b.name, items }
  }))
}

export function ShareDialog({ projectId, buildingId, onClose }: { projectId: string; buildingId?: string; onClose: () => void }) {
  const { say } = useFeedback()
  const load = useLoad(() => choices(projectId, buildingId), [projectId, buildingId])
  const [name, setName] = useState('')
  const [days, setDays] = useState('30')
  const [chosen, setChosen] = useState<Set<string>>(new Set())
  const [titles, setTitles] = useState<Record<string, string>>({})
  const created = useRef(false)
  const sent = useRef<{ what: string; until: string } | null>(null)
  const [done, setDone] = useState<{ link: string; until: string } | null>(null)
  if (done) {
    return (
      <Dialog title="Link ist bereit" onClose={onClose}>
        <Notice tone="warn">Kopieren Sie den Link jetzt. Aus Sicherheitsgründen wird er nur dieses eine Mal angezeigt.</Notice>
        <TextField label="Freigabelink" readOnly value={done.link} onFocus={(e) => e.target.select()} hint={`Gültig bis ${dateTime(done.until)}. Wer den Link hat, kann die Inhalte ansehen.`} />
        <footer>
          <Button look="primary" icon="copy" onClick={() => void navigator.clipboard.writeText(done.link).then(() => say('Link kopiert'), () => say('Bitte den Link markieren und kopieren'))}>Link kopieren</Button>
          <Button onClick={onClose}>Fertig</Button>
        </footer>
      </Dialog>
    )
  }
  const items = load.data?.flatMap((b) => b.items).filter((i) => chosen.has(i.key)).map(({ key, item }) => {
    const title = titles[key]?.trim()
    return title ? { ...item, title } : item
  }) ?? []
  return (
    // schliesst nach dem Erstellen nicht, sondern zeigt den Link
    <FormDialog title="Link zum Teilen erstellen" action="Link erstellen" disabled={!items.length || items.length > MAX_ITEMS} onClose={() => { if (!created.current) onClose() }} onSubmit={async () => {
      // fünf Minuten Abstand zur Obergrenze des Servers, falls die Uhr hier vorgeht
      // ein zweiter Versuch schickt genau dasselbe, damit der Server ihn wiedererkennt
      const what = JSON.stringify([name, days, items])
      if (sent.current?.what !== what) sent.current = { what, until: new Date(Date.now() + Number(days) * 86_400_000 - 300_000).toISOString() }
      const { until } = sent.current
      await allSaved('Deshalb wurde kein Link erstellt.')
      const { token } = await api.createShare(projectId, name.trim(), until, items).catch((e) => {
        // Eine Quelle oder Variante hat sich währenddessen geändert: Auswahl mit dem neuen Stand abgleichen
        if (e instanceof ApiError && e.status === 409) load.reload()
        throw e instanceof ApiError && e.status === 409 ? new Error(`${e.message}. Die Auswahl hier ist jetzt aktuell.`) : e
      })
      created.current = true
      setDone({ link: `${location.origin}${location.pathname}#/s/${token}`, until })
    }}>
      <TextField label="Bezeichnung" hint="Sehen auch die Empfänger." required maxLength={200} placeholder="z. B. Entwurf für Familie Berger" value={name} onChange={(e) => setName(e.target.value)} />
      <Select label="Gültig" value={days} onChange={(e) => setDays(e.target.value)} options={[['1', '1 Tag'], ['7', '7 Tage'], ['30', '30 Tage']]} />
      <fieldset><legend>Was soll sichtbar sein?</legend>
        {load.data ? load.data.some((b) => b.items.length) ? load.data.map((b) => (
          <div key={b.id}>{!buildingId && <h4>{b.name}</h4>}
            {b.items.map((i) => (
              <div key={i.key}><label className="check"><input type="checkbox" checked={chosen.has(i.key)} disabled={!!i.blocked} onChange={(e) => {
                const next = new Set(chosen)
                if (e.target.checked) next.add(i.key)
                else next.delete(i.key)
                setChosen(next)
              }} /><span>{i.text}{i.blocked && <small> ({i.blocked})</small>}</span></label>
                {chosen.has(i.key) && <TextField label={`Titel für ${i.text} (freiwillig)`} maxLength={70} placeholder={i.item.kind === 'plan_svg' ? 'sonst „Grundriss 1“' : 'sonst „3D-Modell 1“'}
                  value={titles[i.key] ?? ''} onChange={(e) => setTitles({ ...titles, [i.key]: e.target.value })} />}
              </div>
            ))}
          </div>
        )) : <p className="muted">Es gibt noch nichts zum Freigeben. Zeichnen Sie zuerst einen Grundriss.</p> : <Loading />}
      </fieldset>
      {items.length > MAX_ITEMS && <Notice tone="warn">Höchstens {MAX_ITEMS} Inhalte je Link.</Notice>}
      <Notice><strong>Raumnamen sind im Plan lesbar</strong>, auch solche wie „Zimmer Lena“. Der Name des Gebäudes erscheint nicht. Der Link zeigt den heutigen Stand, spätere Änderungen nicht.</Notice>
    </FormDialog>
  )
}
