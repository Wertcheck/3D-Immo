import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, type VariantSummary } from '../api/client'
import type { Catalog, InteriorOp, Pose, VariantState } from '../api/interior'
import { endedText } from '../model/labels'
import { Index } from '../model/geometry'
import { spaceAt } from '../model/rooms'
import type { Level, Point } from '../model/types'
import type { Editing } from '../editor/useBuilding'
import Scene from '../scene/Scene'
import { Climb } from '../scene/Viewer'
import { Badge, Button, Empty, Loaded, Menu, NameDialog, Notice, Segmented, Select, useFeedback, useLoad } from '../ui/kit'
import { go } from '../ui/route'
import { allSaved } from '../ui/saving'
import { ghosts, keepInside, lookup, pairs, poseOps, takeAway, things } from './design'
import { FurnishPlan } from './FurnishPlan'
import { History } from './History'
import { CatalogTab, CheckTab, Inspector, StaleNotice, SuggestTab, SurfaceTab } from './Tabs'
import { useVariant, type Designing, type Nudge } from './useVariant'

interface Props { editing: Editing; level: Level; setLevel: (id: string) => void; onVariant: (id: string | null) => void }

export default function Furnish(props: Props) {
  const { editing, level, onVariant } = props
  const buildingId = editing.state.id
  const list = useLoad(async () => ({ catalog: await api.catalog(), variants: await api.variants(buildingId) }), [buildingId])
  const [id, setId] = useState<string | null>(null)
  const [naming, setNaming] = useState<'new' | 'copy' | 'rename' | null>(null)
  const { ask, fail, say } = useFeedback()
  const chosen = list.data?.variants.find((v) => v.id === id) ?? list.data?.variants[0]
  useEffect(() => onVariant(chosen?.id ?? null), [chosen?.id, onVariant])
  if (level.scaleStatus.value !== 'calibrated')
    return <Empty icon="scale" title="Zuerst den Maßstab festlegen" action={<Button look="primary" onClick={() => go(`/b/${buildingId}/plan`)}>Zum Grundriss</Button>}>Möbel haben echte Größen. Damit sie passen, braucht diese Etage ein bekanntes Maß.</Empty>
  if (!level.spaces.length)
    return <Empty icon="room" title="Diese Etage hat noch keinen Raum" action={<Button look="primary" onClick={() => go(`/b/${buildingId}/plan`)}>Zum Grundriss</Button>}>Schließen Sie einen Wandzug, dann entsteht ein Raum zum Einrichten.</Empty>
  const remove = async (v: VariantSummary) => {
    if (!await ask({ title: 'Variante löschen?', action: 'Löschen', danger: true, text: <p><strong>{v.name}</strong> wird mit allen Möbeln und Farben gelöscht. Der Grundriss bleibt; Freigabelinks mit dieser Variante enden.</p> })) return
    try {
      say(`Variante gelöscht${endedText(await api.deleteVariant(v.id))}`)
    } catch (e) { fail(e) }
    setId(null)
    list.reload()
  }
  return (
    <Loaded from={list}>
      {({ catalog, variants }) => (
        <>
          {!chosen ? <Empty icon="sofa" title="Einrichten" action={<Button look="primary" icon="plus" onClick={() => setNaming('new')}>Erste Variante anlegen</Button>}>
            Eine Variante ist ein Einrichtungsentwurf. Sie können mehrere anlegen und vergleichen; der Grundriss bleibt davon unberührt.
          </Empty> : <Room key={chosen.id} {...props} catalog={catalog} variants={variants} variant={chosen} choose={setId}
            manage={(what) => (what === 'delete' ? remove(chosen) : setNaming(what))} />}
          {naming && <NameDialog title={{ new: 'Neue Variante', copy: 'Variante kopieren', rename: 'Variante umbenennen' }[naming]} action={naming === 'rename' ? 'Speichern' : 'Anlegen'} initial={naming === 'copy' ? `${chosen?.name} Kopie` : naming === 'rename' ? chosen?.name ?? '' : ''} placeholder="z. B. Hell und offen" onClose={() => setNaming(null)}
            onSubmit={async (name) => {
              if (naming === 'rename' && chosen) return void (await api.renameVariant(chosen.id, name), list.reload())
              // eine Kopie soll alles enthalten, was zu sehen ist
              if (naming === 'copy') await allSaved('Deshalb wurde nichts kopiert.')
              const made = naming === 'copy' && chosen ? await api.duplicateVariant(chosen.id, name) : await api.createVariant(buildingId, name)
              setId(made.id)
              list.reload()
            }} />}
        </>
      )}
    </Loaded>
  )
}

type RoomProps = Props & { catalog: Catalog; variants: VariantSummary[]; variant: VariantSummary; choose: (id: string) => void; manage: (what: 'new' | 'copy' | 'rename' | 'delete') => void }

function Room(props: RoomProps) {
  const load = useVariant(props.variant.id, props.editing.state.revision)
  return <Loaded from={load}>{(design) => <Studio {...props} design={design} />}</Loaded>
}

const TABS = [['catalog', 'Möbel', 'sofa'], ['surfaces', 'Flächen', 'palette'], ['suggest', 'Vorschlag', 'spark'], ['check', 'Prüfen', 'check']] as const

function Studio({ editing, level, setLevel, catalog, variants, variant, choose, manage, design }: RoomProps & { design: Designing }) {
  const { state } = design
  const look = useMemo(() => lookup(catalog), [catalog])
  const [view, setView] = useState<'plan' | '3d' | 'walk'>('plan')
  const [evening, setEvening] = useState(false)
  const [tab, setTab] = useState<(typeof TABS)[number][0]>('catalog')
  const [selected, select] = useState<string | null>(null)
  const [roomId, setRoom] = useState<string | null>(null)
  const [proposed, setProposed] = useState<InteriorOp[] | null>(null)
  const [compare, setCompare] = useState<{ with: string; show: 'before' | 'after' } | null>(null)
  const [history, setHistory] = useState(false)
  const other = useLoad(async () => (compare?.with ? api.variant(compare.with) : null), [compare?.with])
  const room = level.spaces.find((s) => s.id === roomId) ?? [...level.spaces].sort((a, b) => b.boundary.value.flat().length - a.boundary.value.flat().length)[0]!
  const { report, resolved } = state
  const all = things(state.variant)
  const thing = all.find((t) => t.it.id === selected)
  const placed = useMemo(() => pairs(resolved).filter((p) => p.instance.levelId === level.id), [resolved, level.id])
  const before = compare?.show === 'before'
  const design3d = before ? (compare.with ? other.data?.resolved ?? null : null) : resolved
  const shown = before ? (design3d ? pairs(design3d).filter((p) => p.instance.levelId === level.id) : []) : placed
  const preview = useMemo(() => (proposed ? ghosts(proposed, look, level) : []), [proposed, look, level])
  const warned = useMemo(() => new Set(report.soft.flatMap((v) => v.instanceIds)), [report])
  const readOnly = before || report.stale
  const problems = report.hard.length + report.soft.length + report.orphans.length

  const panel = useRef<HTMLElement>(null)
  useEffect(() => void (panel.current && (panel.current.scrollTop = 0)), [selected, tab])
  const { undo, redo } = design
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest?.('input, select, textarea, dialog')) return
      if (e.key === 'Escape') select(null)
      if (!(e.ctrlKey || e.metaKey) || !['z', 'y'].includes(e.key.toLowerCase())) return
      e.preventDefault()
      if (e.shiftKey || e.key.toLowerCase() === 'y') redo()
      else undo()
    }
    addEventListener('keydown', keys)
    return () => removeEventListener('keydown', keys)
  })

  const index = useMemo(() => new Index(level), [level])
  const find = (id: string) => placed.find((p) => p.instance.id === id)
  const adjust = (id: string, to: Point): Point => {
    const p = find(id)
    if (!p) return to
    return keepInside(level, (spaceAt(index, to) ?? level.spaces.find((s) => s.id === p.instance.spaceId))?.id, { width: p.object.width, depth: p.object.depth, rotation: p.object.rotation_deg }, to)
  }
  const plan = (id: string, to: (pose: Required<Pose>) => Partial<Pose>, snap?: number) =>
    (current: VariantState) => poseOps(current, id, to, (s, t, pose) => {
      const box = pairs(s.resolved).find((p) => p.instance.id === id)?.object
      const at = box ? keepInside(level, (spaceAt(index, pose) ?? { id: t.spaceId }).id, { width: box.width, depth: box.depth, rotation: pose.rotationDeg }, pose, snap) : { x: pose.x, y: pose.y }
      return { at, spaceId: spaceAt(index, at)?.id ?? t.spaceId }
    })
  const move = (id: string, to: Point) => { if (!readOnly) void design.apply(plan(id, () => ({ x: to.x, y: to.y }))) }
  // ohne Fang, sonst käme man mit kleinen Schritten nicht von der Wand weg
  const nudge = (id: string, { x, y, turn }: Partial<Nudge>) => {
    if (!readOnly) design.nudge(id, { x: x ?? 0, y: y ?? 0, turn: turn ?? 0 }, (by) => plan(id, (p) => ({ x: p.x + by.x, y: p.y + by.y, rotationDeg: p.rotationDeg + by.turn }), by.turn ? undefined : 0))
  }
  const onPreview = useCallback((ops: InteriorOp[] | null) => setProposed(ops), [])
  const remove = async () => { if (thing && await design.apply([takeAway(thing)])) select(null) }

  return (
    <div className={`editor furnish with-panel${compare ? ' comparing' : ''}`} onKeyDown={(e) => {
      if ((e.key === 'Delete' || e.key === 'Backspace') && thing && !(e.target as HTMLElement).closest('input, select, textarea')) void remove()
      if (e.key.toLowerCase() === 'r' && thing && !thing.light && !(e.target as HTMLElement).closest('input, select, textarea')) nudge(thing.it.id, { turn: 90 })
    }}>
      <div className="stage">
        <div className="options">
          <div className="variant-picker">
            <Select label="Variante" value={variant.id} onChange={(e) => choose(e.target.value)} options={variants.map((v) => [v.id, v.name] as const)} />
            <Menu label="Variante verwalten">{(close) => (
              <>
                <Button look="quiet" icon="plus" onClick={() => (close(), manage('new'))}>Neue Variante</Button>
                <Button look="quiet" icon="copy" onClick={() => (close(), manage('copy'))}>Diese kopieren</Button>
                <Button look="quiet" onClick={() => (close(), manage('rename'))}>Umbenennen</Button>
                <Button look="quiet" icon="undo" onClick={() => (close(), setHistory(true))}>Frühere Stände</Button>
                <Button look="quiet" icon="compare" onClick={() => (close(), setCompare(compare ? null : { with: '', show: 'before' }))}>{compare ? 'Vergleich beenden' : 'Vorher und nachher vergleichen'}</Button>
                <hr /><Button look="quiet" icon="trash" onClick={() => (close(), manage('delete'))}>Löschen</Button>
              </>
            )}</Menu>
          </div>
          <Segmented label="Darstellung" value={view} onChange={setView} options={[['plan', 'Plan', 'wall'], ['3d', '3D', 'orbit'], ['walk', 'Rundgang', 'walk']]} />
          {view !== 'plan' && <Button icon={evening ? 'moon' : 'sun'} aria-pressed={evening} onClick={() => setEvening(!evening)}>{evening ? 'Abend' : 'Tag'}</Button>}
          {view === 'walk' && editing.model.levels.length > 1 && <Climb building={editing.model} level={level} setLevel={setLevel} />}
          <Button icon="undo" look="quiet" compact disabled={!design.canUndo} onClick={undo}>Rückgängig</Button>
          <Button icon="redo" look="quiet" compact disabled={!design.canRedo} onClick={redo}>Wiederholen</Button>
          <span className="saving" role="status">{design.busy ? 'Speichert …' : ''}</span>
        </div>
        {compare && (
          <div className="options compare">
            <Select label="Vergleichen mit" value={compare.with} onChange={(e) => setCompare({ with: e.target.value, show: 'before' })} options={[['', 'Leerer Raum'], ...variants.filter((v) => v.id !== variant.id).map((v) => [v.id, v.name] as const)]} />
            <Segmented label="Zeigen" value={compare.show} onChange={(show) => setCompare({ ...compare, show })} options={[['before', 'Vorher'], ['after', 'Nachher']]} />
            <Button onClick={() => setCompare(null)}>Beenden</Button>
          </div>
        )}
        {report.stale && <StaleNotice design={design} revision={editing.state.revision} />}
        {view === 'plan' ? (
          <FurnishPlan level={level} placed={shown} ghosts={before ? [] : preview} selected={before ? null : selected} room={room.id} warned={before ? new Set() : warned} readOnly={readOnly}
            name={(id) => look.item.get(id)?.name ?? 'Möbel'} onSelect={select} onRoom={setRoom} onMove={move} onNudge={nudge} adjust={adjust} />
        ) : (
          <Scene building={editing.model} level={level} walk={view === 'walk'} evening={evening} design={design3d} look={look} ghosts={before ? [] : preview} selected={before ? null : selected}
            onSelect={select} {...(readOnly ? {} : { onMove: move, adjust })} startRoom={room.id} label={`Eingerichtete Ansicht mit ${shown.length} Objekten. Alle Objekte lassen sich auch im Plan auswählen und bearbeiten.`} />
        )}
        {evening && !before && view !== 'plan' && !design3d?.lights.length && <div className="stage-note"><Notice>Noch keine Leuchten. Im Katalog unter „Licht“ finden Sie welche.</Notice></div>}
      </div>
      {history && <History design={design} close={() => setHistory(false)} />}
      <aside className="panel" aria-label="Einrichtung" ref={panel}>
        {thing && !before ? (
          <Inspector key={thing.it.id} thing={thing} catalog={catalog} design={design} look={look} close={() => select(null)} turn={(by) => nudge(thing.it.id, { turn: by })}
            violations={[...report.hard, ...report.soft].filter((v) => v.instanceIds.includes(thing.it.id))} />
        ) : (
          <>
            <div className="panel-top">
              <Select label="Raum" value={room.id} onChange={(e) => setRoom(e.target.value)} options={level.spaces.map((s) => [s.id, s.name.value] as const)} />
              <div className="tabs" role="group" aria-label="Bereich">
                {TABS.map(([t, text]) => <button key={t} type="button" aria-pressed={tab === t} onClick={() => setTab(t)}>{text}{t === 'check' && problems > 0 && <Badge tone={report.hard.length ? 'bad' : 'warn'}>{problems}</Badge>}</button>)}
              </div>
            </div>
            {before ? <div className="panel-body"><Notice action={<Button onClick={() => setCompare(null)}>Beenden</Button>}>Sie sehen die Vergleichsansicht.</Notice></div>
              : tab === 'catalog' ? <CatalogTab catalog={catalog} design={design} room={room} />
                : tab === 'surfaces' ? <SurfaceTab key={room.id} catalog={catalog} design={design} room={room} look={look} />
                  : tab === 'suggest' ? <SuggestTab key={room.id} design={design} room={room} look={look} onPreview={onPreview} />
                    : <CheckTab design={design} select={select} revision={editing.state.revision} />}
            {tab !== 'check' && !before && all.some((t) => t.spaceId === room.id) && <details className="panel-foot"><summary>Im Raum ({all.filter((t) => t.spaceId === room.id).length})</summary>
              <ul className="element-list">{all.filter((t) => t.spaceId === room.id).map((t) => <li key={t.it.id}><button type="button" onClick={() => select(t.it.id)}>{look.item.get(t.it.itemId)?.name ?? 'Möbel'}{!t.light && t.it.locked && ' (gesperrt)'}</button></li>)}</ul></details>}
          </>
        )}
      </aside>
    </div>
  )
}
