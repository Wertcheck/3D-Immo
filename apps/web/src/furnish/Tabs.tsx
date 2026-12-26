/** Inhalte der Seitenleiste beim Einrichten. */
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { api } from '../api/client'
import type { Catalog, CatalogItem, DesignProposal, FurnitureParams, InteriorOp, SurfaceTarget, Violation } from '../api/interior'
import { newId } from '../model/draft'
import { date, euro, parseEuro, USAGE } from '../model/labels'
import { planSymbol } from '../model/symbols'
import type { Space } from '../model/types'
import { Badge, Button, Empty, FormDialog, LengthField, Notice, Select, TextField, useFeedback } from '../ui/kit'
import { things, type Lookup, type Thing } from './design'
import type { Designing } from './useVariant'

export const STYLE: Record<string, string> = { modern: 'Modern', scandinavian: 'Skandinavisch', industrial: 'Industriell', classic: 'Klassisch', natural: 'Natürlich' }
const CATEGORY: Record<string, string> = {
  seating: 'Sitzen', table: 'Tische', storage: 'Stauraum', sleeping: 'Schlafen', media: 'Medien', textile: 'Textilien', decor: 'Deko', sanitary: 'Bad', appliance: 'Geräte', kitchen: 'Küche', light: 'Licht',
}

const EURO = 'Bitte einen Betrag in ganzen Euro eingeben, zum Beispiel 1500 oder 1.500.'

export function CatalogTab({ catalog, design, room }: { catalog: Catalog; design: Designing; room: Space }) {
  const [text, setText] = useState('')
  const [category, setCategory] = useState('')
  const [style, setStyle] = useState('modern')
  const usage = room.usage.value
  const known = usage in USAGE && usage !== 'other'
  const families = useMemo(() => {
    const found = new Map<string, CatalogItem[]>()
    const wanted = text.trim().toLowerCase()
    for (const i of [...catalog.items, ...catalog.lights]) {
      if (wanted ? !i.name.toLowerCase().includes(wanted) : category ? i.category !== category : known && !i.usages.includes(usage)) continue
      found.set(i.family, [...(found.get(i.family) ?? []), i])
    }
    return [...found.values()]
  }, [catalog, text, category, usage, known])
  const place = (i: CatalogItem) => {
    const base = { id: newId('m'), spaceId: room.id, itemId: i.id }
    const material = style !== 'modern' ? i.styles[style] : undefined
    const make = (anchor: { at: 'center' } | { at: 'wall'; align?: 'corner' }): InteriorOp[] => [i.light
      ? { type: 'AddLight', ...base, anchor } : { type: 'AddFurniture', ...base, anchor, ...(material ? { params: { materialId: material } } : {}) }]
    const [middle, wall] = [make({ at: 'center' }), make({ at: 'wall' })]
    const loose = i.mount === 'ceiling' || (i.mount === 'floor' && ['table', 'rug', 'chair', 'stool'].includes(i.shape))
    void design.apply(...(loose ? [middle, wall] : i.shape === 'plant' || (i.light && i.mount === 'floor') ? [make({ at: 'wall', align: 'corner' }), wall, middle] : [wall, middle]))
  }
  return (
    <div className="panel-body">
      <div className="pair"><TextField label="Suche" type="search" value={text} placeholder="z. B. Sofa" onChange={(e) => setText(e.target.value)} />
        <Select label="Stil" value={style} options={Object.entries(STYLE)} onChange={(e) => setStyle(e.target.value)} /></div>
      <Select label="Kategorie" value={category} onChange={(e) => setCategory(e.target.value)} options={[['', known ? `Passend für ${USAGE[usage]}` : 'Alles'], ...Object.entries(CATEGORY)]} />
      {!families.length && <Empty icon="sofa" title="Nichts gefunden">Versuchen Sie einen anderen Begriff.</Empty>}
      <ul className="catalog">
        {families.map((sizes) => {
          const [i] = sizes as [CatalogItem]
          const color = catalog.materials.find((m) => m.id === i.styles[style])?.color ?? '#ccc'
          const [w, d] = [i.width.default, i.depth.default]
          return (
            <li key={i.family}>
              <svg className="symbol" viewBox={`${-Math.max(w, d) / 2 - 60} ${-Math.max(w, d) / 2 - 60} ${Math.max(w, d) + 120} ${Math.max(w, d) + 120}`} aria-hidden="true">
                <g transform="scale(1 -1)"><rect x={-w / 2} y={-d / 2} width={w} height={d} fill={color} /><path d={planSymbol(i.shape, w, d)} /></g></svg>
              <div className="grow"><strong>{i.name.replace(/ \d+x\d+ cm$/, '')}</strong>
                <small>{euro(Math.min(...sizes.map((s) => s.price.low)))} bis {euro(Math.max(...sizes.map((s) => s.price.high)))}</small>
                <div className="chips">{sizes.map((s) => <button type="button" key={s.id} disabled={design.busy} onClick={() => place(s)} aria-label={`${s.name} hinzufügen`} title={`Höhe ${s.height.default / 10} cm`}>{Math.round(s.width.default / 10)}×{Math.round(s.depth.default / 10)}</button>)}</div></div>
            </li>
          )
        })}
      </ul>
      <p className="muted">Größen in cm (Breite × Tiefe). Preise sind frei gewählte Beispielwerte ({date(catalog.priceAsOf)}), keine Angebote.</p>
    </div>
  )
}

const GROUPS: Record<string, string> = { paint: 'Farben', wood: 'Holz', tile: 'Fliesen', stone: 'Stein', soft_floor: 'Teppich und Kork', textile: 'Stoffe', leather: 'Leder', metal: 'Metall', other: 'Weitere' }
function Swatches({ catalog, use, value, onPick, label }: { catalog: Catalog; use: 'wall' | 'floor' | 'ceiling' | 'furniture'; value: string | null; onPick: (id: string) => void; label: string }) {
  const groups = Map.groupBy(catalog.materials.filter((m) => m.surfaces.includes(use)), (m) => m.category)
  return (
    <div role="group" aria-label={label}>{[...groups].map(([g, list]) => (
      <div key={g} className="swatches"><small>{GROUPS[g] ?? g}</small><div>{list.map((m) => (
        <button key={m.id} type="button" aria-pressed={value === m.id} aria-label={m.name} title={m.name} onClick={() => onPick(m.id)}>
          <svg viewBox="0 0 10 10" aria-hidden="true"><rect width="10" height="10" fill={m.color} /></svg></button>
      ))}</div></div>
    ))}</div>
  )
}

export function SurfaceTab({ catalog, design, room, look }: { catalog: Catalog; design: Designing; room: Space; look: Lookup }) {
  const [at, setAt] = useState('floor')
  const walls = useMemo(() => {
    const seen = new Map<string, SurfaceTarget>()
    for (const s of room.boundary.value.flat()) seen.set(`${s.wallId}:${s.side}`, { surface: 'wall', wallId: s.wallId, side: s.side })
    return [...seen]
  }, [room])
  const targets: SurfaceTarget[] = at === 'floor' || at === 'ceiling' ? [{ surface: at }] : at === 'walls' ? walls.map(([, t]) => t) : [walls.find(([k]) => k === at)?.[1] ?? { surface: 'floor' }]
  const set = design.state.variant.rooms[room.id]?.surfaces ?? []
  const chosen = targets.map((t) => set.find((s) => s.target.surface === t.surface && (s.target.wallId ?? null) === (t.wallId ?? null) && (s.target.side ?? null) === (t.side ?? null)))
  const value = chosen.length && chosen.every((c) => c?.materialId === chosen[0]?.materialId) ? chosen[0]?.materialId ?? null : null
  const used = chosen.filter((c) => c !== undefined)
  return (
    <div className="panel-body">
      <Select label="Fläche" value={at} onChange={(e) => setAt(e.target.value)} options={[['floor', 'Boden'], ['walls', 'Alle Wände'], ['ceiling', 'Decke'], ...walls.map(([k], i) => [k, `Wand ${i + 1}`] as const)]} />
      <p className="row"><span className="grow">Gewählt: <strong>{value ? look.material.get(value) : used.length ? 'verschieden' : 'Standard'}</strong></span>
        {used.length > 0 && <Button onClick={() => design.apply(used.map((c) => ({ type: 'ClearSurface', spaceId: room.id, target: c!.target })))}>Zurücksetzen</Button>}</p>
      <Swatches catalog={catalog} use={targets[0]!.surface} value={value} label="Material" onPick={(materialId) => design.apply(targets.map((target) => ({ type: 'SetSurface', spaceId: room.id, target, materialId })))} />
    </div>
  )
}

export function SuggestTab({ design, room, look, onPreview }: { design: Designing; room: Space; look: Lookup; onPreview: (ops: InteriorOp[] | null) => void }) {
  const { fail, say } = useFeedback()
  const usage = room.usage.value
  const [wish, setWish] = useState({ text: '', style: '', usage: usage in USAGE && usage !== 'other' ? usage : '', budget: '', replace: true })
  const [proposal, setProposal] = useState<DesignProposal | null>(null)
  const [skipped, setSkipped] = useState<Set<number>>(new Set())
  const [busy, setBusy] = useState(false)
  const chosen = useMemo(() => proposal?.operations.filter((_, i) => !skipped.has(i)) ?? null, [proposal, skipped])
  useEffect(() => onPreview(chosen), [chosen, onPreview])
  useEffect(() => () => onPreview(null), [onPreview])
  const outdated = proposal && proposal.baseRevision !== design.state.variant.revision
  const ask = async () => {
    const budget = wish.budget.trim() ? parseEuro(wish.budget) : undefined
    if (budget === null) return fail(new Error(EURO))
    setBusy(true)
    try {
      setProposal(await api.suggest(design.state.variant.id, room.id, { text: wish.text, replace: wish.replace, ...(wish.style ? { style: wish.style } : {}), ...(wish.usage ? { usage: wish.usage } : {}), ...(budget ? { budget } : {}) }))
      setSkipped(new Set())
    } catch (e) { fail(e) }
    setBusy(false)
  }
  if (proposal) {
    return (
      <div className="panel-body">
        <h3>Vorschlag für {room.name.value}</h3>
        <p className="muted">{STYLE[proposal.style] ?? proposal.style}, {USAGE[proposal.usage] ?? proposal.usage}. Noch ist nichts geändert. Nehmen Sie den Haken bei allem weg, was Sie nicht möchten.</p>
        {outdated && <Notice tone="warn">Die Variante wurde inzwischen geändert. Bitte neu vorschlagen lassen.</Notice>}
        {!proposal.operations.length && <Empty icon="spark" title="Kein passender Vorschlag">In diesem Raum ist für diese Wünsche kein Platz.</Empty>}
        <ul className="checklist">
          {bundles(proposal.operations).map((ids) => (
            <li key={ids[0]}><label className="check"><input type="checkbox" checked={!skipped.has(ids[0]!)} onChange={(e) => {
              const next = new Set(skipped)
              for (const i of ids) {
                if (e.target.checked) next.delete(i)
                else next.add(i)
              }
              setSkipped(next)
            }} /><span>{describeOp(proposal.operations[ids[0]!]!, look, design)}</span></label></li>
          ))}
        </ul>
        {proposal.cost.high !== null && proposal.cost.low !== null && <p>Neue Möbel: etwa {euro(proposal.cost.low)} bis {euro(proposal.cost.high)} <small>(Beispielpreise)</small></p>}
        {proposal.warnings.map((w, i) => <Notice key={i} tone="warn">{w.message}</Notice>)}
        {proposal.notes.map((n) => <Notice key={n}>{n}</Notice>)}
        <div className="row sticky">
          <Button look="primary" icon="check" disabled={!chosen?.length || !!outdated} busy={design.busy} onClick={async () => {
            if (await design.accept(chosen!)) (setProposal(null), say('Vorschlag übernommen'))
          }}>{skipped.size ? 'Auswahl übernehmen' : 'Übernehmen'}</Button>
          <Button onClick={() => setProposal(null)}>Verwerfen</Button>
        </div>
      </div>
    )
  }
  return (
    <form className="panel-body" onSubmit={(e) => (e.preventDefault(), void ask())}>
      <p className="muted">Beschreiben Sie kurz, was Ihnen gefällt. Sie erhalten eine Liste, aus der Sie auswählen.</p>
      <label className="field"><span>Wünsche</span><textarea rows={3} maxLength={2000} value={wish.text} placeholder="z. B. gemütlich, viel Holz, Platz zum Lesen" onChange={(e) => setWish({ ...wish, text: e.target.value })} /></label>
      <div className="pair">
        <Select label="Nutzung" value={wish.usage} onChange={(e) => setWish({ ...wish, usage: e.target.value })} options={[['', 'Automatisch'], ...Object.entries(USAGE).filter(([k]) => k !== 'other')]} />
        <Select label="Stil" value={wish.style} onChange={(e) => setWish({ ...wish, style: e.target.value })} options={[['', 'Automatisch'], ...Object.entries(STYLE)]} />
      </div>
      <TextField label="Höchstens in Euro (freiwillig)" inputMode="numeric" value={wish.budget} onChange={(e) => setWish({ ...wish, budget: e.target.value })} />
      <label className="check"><input type="checkbox" checked={wish.replace} onChange={(e) => setWish({ ...wish, replace: e.target.checked })} /><span>Vorhandene Möbel ersetzen, außer gesperrte</span></label>
      <Button type="submit" look="primary" icon="spark" busy={busy}>Vorschlag machen</Button>
    </form>
  )
}

/** Gleiches Material auf mehreren Wänden ist eine Entscheidung. */
const bundles = (ops: InteriorOp[]) => [...Map.groupBy(ops.keys(), (i) => {
  const op = ops[i]!
  return op.type === 'SetSurface' && op.target.surface === 'wall' ? `Wand ${op.materialId}` : String(i)
}).values()]

function describeOp(op: InteriorOp, look: Lookup, design: Designing): ReactNode {
  const item = 'itemId' in op ? look.item.get(op.itemId) : undefined
  switch (op.type) {
    case 'AddFurniture': case 'AddLight': return <><strong>{item?.name ?? 'Möbel'}</strong>{op.type === 'AddFurniture' && op.params?.materialId && <small> in {look.material.get(op.params.materialId)}</small>}</>
    case 'RemoveFurniture': case 'RemoveLight': {
      const old = Object.values(design.state.variant.rooms).flatMap((r) => [...r.furniture, ...r.lights]).find((f) => f.id === op.id)
      return <>Entfernen: {look.item.get(old?.itemId ?? '')?.name ?? 'Möbel'}</>
    }
    case 'SetSurface': return <>{{ floor: 'Boden', ceiling: 'Decke', wall: 'Wände' }[op.target.surface]}: <strong>{look.material.get(op.materialId)}</strong></>
    default: return 'Änderung'
  }
}

export function CheckTab({ design, select, revision }: { design: Designing; select: (id: string) => void; revision: string }) {
  const { report } = design.state
  const [editing, setEditing] = useState(false)
  const { budget } = report
  const list = (all: Violation[], tone: 'error' | 'warn') => all.map((v, i) => (
    <Notice key={i} tone={tone} action={v.instanceIds[0] ? <Button look="quiet" onClick={() => select(v.instanceIds[0]!)}>Zeigen</Button> : undefined}>{v.message}</Notice>
  ))
  const lost = report.orphans.flatMap((o) => (o.instanceId ? [o.instanceId] : []))
  const lights = new Set(Object.values(design.state.variant.rooms).flatMap((r) => r.lights.map((l) => l.id)))
  return (
    <div className="panel-body">
      <section><div className="card-head"><h3>Budget</h3>
        <Badge tone={({ none: 'neutral', ok: 'good', tight: 'warn', over: 'bad', locked: 'neutral' } as const)[budget.status]}>{{ none: 'Kein Rahmen', ok: 'Im Rahmen', tight: 'Knapp', over: 'Überschritten', locked: 'Gesperrt' }[budget.status]}</Badge></div>
        {budget.status === 'locked' ? <p className="muted">Budget gibt es erst mit festgelegtem Maßstab.</p> : <>
          <dl className="facts"><div><dt>Rahmen</dt><dd>{budget.limit ? euro(budget.limit) : 'nicht festgelegt'}</dd></div>
            <div><dt>Geschätzt</dt><dd>{budget.low !== null && budget.high !== null ? `${euro(budget.low)} bis ${euro(budget.high)}` : 'offen'}</dd></div></dl>
          <Button icon="euro" onClick={() => setEditing(true)}>Rahmen festlegen</Button>
          <p className="muted">Beispielpreise ohne Material und Arbeit, Stand {date(budget.priceAsOf)}.</p></>}
      </section>
      <section><h3>Prüfung</h3>
        {report.stale && <StaleNotice design={design} revision={revision} />}
        {!report.hard.length && !report.soft.length && !report.orphans.length && !report.stale && <Notice>Alles passt: keine Überschneidungen, Türen und Wege sind frei.</Notice>}
        {list(report.hard, 'error')}{list(report.soft, 'warn')}
        {report.orphans.length > 0 && <Notice tone="warn" action={lost.length ? <Button onClick={() => design.apply(lost.map((id) => ({ type: lights.has(id) ? 'RemoveLight' : 'RemoveFurniture', id })))}>Entfernen</Button> : undefined}>
          {report.orphans.length === 1 ? 'Ein Eintrag gehört' : `${report.orphans.length} Einträge gehören`} zu Räumen oder Flächen, die es nicht mehr gibt.</Notice>}
        {report.notes.map((n) => <Notice key={n}>{n}</Notice>)}
        <p className="muted">Die Regeln sind Richtwerte und keine Bauvorschrift.</p>
      </section>
      {editing && <BudgetDialog limit={budget.limit} close={() => setEditing(false)} save={(limit) => design.apply([{ type: 'SetBudget', budget: limit ? { limit, currency: 'EUR' } : null }])} />}
    </div>
  )
}
export const StaleNotice = ({ design, revision }: { design: Designing; revision: string }) => (
  <Notice tone="warn" action={<Button look="primary" busy={design.busy} onClick={() => design.apply([{ type: 'RebaseVariant', buildingRevisionId: revision }])}>Anpassen</Button>}>
    Der Grundriss hat sich geändert. Passen Sie die Einrichtung an, um weiterzumachen. Nichts geht dabei verloren.
  </Notice>
)
function BudgetDialog({ limit, close, save }: { limit: number | null; close: () => void; save: (v: number | null) => Promise<boolean> }) {
  const [text, setText] = useState(limit ? String(limit) : '')
  return (
    <FormDialog title="Budgetrahmen" action="Speichern" onClose={close} onSubmit={async () => {
      const v = parseEuro(text)
      if (text.trim() && v === null) throw new Error(EURO)
      if (!await save(v)) throw new Error('Der Rahmen wurde nicht gespeichert. Bitte noch einmal versuchen.')
    }}><TextField label="Betrag in Euro" hint="Leer lassen, um den Rahmen zu entfernen." inputMode="numeric" autoFocus value={text} onChange={(e) => setText(e.target.value)} /></FormDialog>
  )
}

export function Inspector({ thing, catalog, design, look, close, turn, violations }: {
  thing: Thing; catalog: Catalog; design: Designing; look: Lookup; close: () => void; turn: (by: number) => void; violations: Violation[]
}) {
  const { it, spaceId } = thing
  const item = look.item.get(it.itemId)
  const angle = Math.round(it.pose.rotationDeg)
  const remove = async () => { if (await design.apply([{ type: thing.light ? 'RemoveLight' : 'RemoveFurniture', id: it.id }])) close() }
  const params = thing.light ? {} : thing.it.params
  const set = (more: FurnitureParams) => void design.apply(({ variant }) => {
    const t = things(variant).find((x) => x.it.id === it.id)
    return t && !t.light ? [{ type: 'SetFurnitureParams', id: it.id, params: { ...t.it.params, ...more } }] : []
  })
  const size = (label: string, key: 'width' | 'depth' | 'height') => {
    const range = item![key]
    return range.min === range.max ? null : <LengthField label={label} value={params[key] ?? range.default} min={range.min} max={range.max} onCommit={(mm) => set({ [key]: mm })} />
  }
  return (
    <div className="panel-body">
      <div className="panel-head"><h2>{item?.name.replace(/ \d+x\d+ cm$/, '') ?? 'Unbekanntes Möbel'}</h2><Button icon="close" look="quiet" compact onClick={close}>Auswahl aufheben</Button></div>
      {violations.map((v, i) => <Notice key={i} tone={v.severity === 'hard' ? 'error' : 'warn'}>{v.message}</Notice>)}
      {!thing.light && (
        <>
          <div className="row" role="group" aria-label="Drehen">
            <Button icon="rotate" onClick={() => turn(90)}>90°</Button><Button onClick={() => turn(15)}>+15°</Button><Button onClick={() => turn(-15)}>−15°</Button>
            <span className="muted">{angle}°</span>
          </div>
          <div className="row">
            <Button onClick={() => design.apply([{ type: 'MoveFurniture', id: it.id, anchor: { at: 'wall' } }])}>An eine Wand stellen</Button>
            <Button icon={thing.it.locked ? 'lock' : 'unlock'} aria-pressed={thing.it.locked} onClick={() => design.apply([{ type: 'LockFurniture', id: it.id, locked: !thing.it.locked }])}>{thing.it.locked ? 'Gesperrt' : 'Sperren'}</Button>
          </div>
          <p className="muted">Gesperrte Möbel lässt ein Vorschlag unverändert.</p>
          {item && <div className="pair three">{size('Breite', 'width')}{size('Tiefe', 'depth')}{size('Höhe', 'height')}</div>}
          <h3>Material: {look.material.get(params.materialId ?? item?.styles.modern ?? '') ?? 'Standard'}</h3>
          <Swatches catalog={catalog} use="furniture" value={params.materialId ?? item?.styles.modern ?? null} label="Material" onPick={(materialId) => set({ materialId })} />
        </>
      )}
      {thing.light && item?.light && (
        <>
          <Slider label="Helligkeit" unit="lm" min={100} max={item.light.maxLumens} step={50} value={thing.it.lumens} onCommit={(lumens) => design.apply([{ type: 'SetLight', id: it.id, lumens }])} />
          <Slider label="Lichtfarbe (warm bis kalt)" unit="K" min={2200} max={6500} step={100} value={thing.it.kelvin} onCommit={(kelvin) => design.apply([{ type: 'SetLight', id: it.id, kelvin }])} />
        </>
      )}
      <div className="row">
        <Button icon="copy" onClick={() => {
          const base = { id: newId('m'), spaceId, itemId: it.itemId }
          const make = (at: 'wall' | 'center'): InteriorOp[] => [thing.light ? { type: 'AddLight', ...base, lumens: thing.it.lumens, kelvin: thing.it.kelvin, anchor: { at } } : { type: 'AddFurniture', ...base, params, anchor: { at } }]
          void design.apply(make('wall'), make('center'))
        }}>Noch eins</Button>
        <Button icon="trash" look="danger" onClick={remove}>Entfernen</Button>
      </div>
      {item && <p className="muted">Beispielpreis {euro(item.price.low)} bis {euro(item.price.high)}</p>}
    </div>
  )
}
/** Schieberegler, der erst beim Loslassen speichert. */
function Slider({ label, unit, value, onCommit, ...range }: { label: string; unit: string; min: number; max: number; step: number; value: number; onCommit: (v: number) => void }) {
  const [now, setNow] = useState(value)
  useEffect(() => setNow(value), [value])
  const commit = () => now !== value && onCommit(now)
  return <label className="field"><span>{label}: {now.toLocaleString('de-DE')} {unit}</span><input type="range" {...range} value={now} onChange={(e) => setNow(Number(e.target.value))} onPointerUp={commit} onKeyUp={commit} onBlur={commit} /></label>
}
