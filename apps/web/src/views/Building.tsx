import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { AccountMenu, TopBar } from '../App'
import { api } from '../api/client'
import { PlanEditor } from '../editor/PlanEditor'
import { AddLevelDialog, FirstLevel } from '../editor/Levels'
import { Conflicts } from '../editor/Conflicts'
import { Hints } from '../editor/Hints'
import { useBuilding, type Editing } from '../editor/useBuilding'
import { levelName, levelShort, openText } from '../model/labels'
import type { Level } from '../model/types'
import { Button, Empty, Loaded, Loading, Menu, PageTitle, save, Segmented, useFeedback, useLoad } from '../ui/kit'
import { go, rewrite } from '../ui/route'
import { allSaved } from '../ui/saving'
import { ShareDialog } from './Shares'

const Viewer = lazy(() => import('../scene/Viewer'))
const Furnish = lazy(() => import('../furnish/Furnish'))

const MODES = [['plan', 'Grundriss', 'wall'], ['3d', '3D', 'box'], ['einrichten', 'Einrichten', 'sofa']] as const
type Mode = (typeof MODES)[number][0]

export default function BuildingPage({ id, mode, wanted, task }: { id: string; mode?: string | undefined; wanted?: string | undefined; task?: string | undefined }) {
  const load = useBuilding(id)
  if (!load.data && load.error) return <><TopBar /><main className="page"><Loaded from={load} page>{() => null}</Loaded></main></>
  return (
    <Loaded from={load}>
      {(editing) => <Workspace editing={editing} mode={MODES.find(([m]) => m === mode)?.[0] ?? 'plan'} wanted={wanted} task={task} />}
    </Loaded>
  )
}

export const byHeight = (levels: Level[]) => [...levels].sort((a, b) => a.elevation.value - b.elevation.value || a.index.value - b.index.value)

function Workspace({ editing, mode, wanted, task: given }: { editing: Editing; mode: Mode; wanted: string | undefined; task: string | undefined }) {
  const { state, model } = editing
  const levels = byHeight(model.levels)
  const [levelId, setLevel] = useState(() => (levels.find((l) => l.id === wanted) ?? levels.find((l) => l.index.value === 0) ?? levels[0])?.id)
  const level = levels.find((l) => l.id === levelId) ?? levels[0]
  const [dialog, setDialog] = useState<'level' | 'share' | 'conflicts' | null>(given === 'widersprueche' ? 'conflicts' : null)
  // Etage und Aufgabe aus der Adresse gelten nur beim Öffnen
  const [task, setTask] = useState(given)
  useEffect(() => {
    setTask(undefined)
    if (wanted) rewrite(`/b/${state.id}/${mode}`)
  }, [])
  const open = useLoad(() => api.conflicts(state.id), [state.id, state.revision])
  const hinted = useLoad(() => api.hints(state.id), [state.id, state.revision])
  const hints = (hinted.data ?? []).filter((h) => model.levels.some((l) => l.id === h.levelId))
  const todo = openText(open.data?.length ?? 0, hints.length)
  const [shown, setShown] = useState<{ id: string } | null>(null)
  const show = (at: string, id: string | null) => {
    setDialog(null)
    setLevel(at)
    setShown(id ? { id } : null)
    if (mode !== 'plan') go(`/b/${state.id}/plan`)
  }
  // Kalibrieren kann früher Gelöschtes aufdecken: nicht nur an der Zahl oben erkennbar machen
  const { say } = useFeedback()
  const known = useRef<{ asked: Set<string>; stamps: Map<string, string> } | null>(null)
  useEffect(() => {
    if (!open.data) return
    const returned = open.data.map((c) => c.conflict).filter((c) => c.deletionId && c.existingElement).map((c) => c.id)
    const stamps = new Map(state.model.levels.map((l) => [l.id, l.scaleStamp]))
    const before = known.current
    // eine zurückgeholte Etage bringt nur ihre alten Fragen mit
    const calibrated = before && [...stamps].some(([id, stamp]) => before.stamps.has(id) && before.stamps.get(id) !== stamp)
    if (calibrated && returned.some((id) => !before.asked.has(id)))
      say('Früher Gelöschtes ist vielleicht wieder dabei. Bitte entscheiden Sie oben über das Warnzeichen.')
    known.current = { asked: new Set([...before?.asked ?? [], ...returned]), stamps }
  }, [open.data])
  const [variantId, setVariant] = useState<string | null>(null)

  const { undo, redo } = editing
  useEffect(() => {
    if (mode !== 'plan') return
    const keys = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== 'z' && e.key.toLowerCase() !== 'y') return
      if ((e.target as HTMLElement).closest?.('input, select, textarea, dialog')) return
      e.preventDefault()
      if (e.shiftKey || e.key.toLowerCase() === 'y') redo()
      else undo()
    }
    addEventListener('keydown', keys)
    return () => removeEventListener('keydown', keys)
  }, [mode, undo, redo])

  return (
    <div className="workspace">
      <header className="workbar">
        <a className="button quiet compact" href={`#/p/${state.projectId}`} aria-label="Zurück zum Projekt" title="Zurück zum Projekt"><BackIcon /></a>
        <PageTitle hover>{state.name}</PageTitle>
        <Segmented className="modes" label="Ansicht" value={mode} options={MODES} onChange={(m) => (setShown(null), go(`/b/${state.id}/${m}`))} />
        {level && (
          <div className="level-picker">
            <select aria-label="Etage" value={level.id} onChange={(e) => (setShown(null), e.target.value === '+' ? setDialog('level') : setLevel(e.target.value))}>
              {[...levels].reverse().map((l) => <option key={l.id} value={l.id}>{levelName(l)}</option>)}
              <option value="+">Etage hinzufügen …</option>
            </select>
          </div>
        )}
        <span className="saving" role="status">{editing.saving ? 'Speichert …' : ''}</span>
        {mode === 'plan' && level && (
          <>
            <Button icon="undo" look="quiet" compact disabled={!editing.canUndo} onClick={undo} title="Rückgängig (Strg+Z)">Rückgängig</Button>
            <Button icon="redo" look="quiet" compact disabled={!editing.canRedo} onClick={redo} title="Wiederholen (Strg+Umschalt+Z)">Wiederholen</Button>
          </>
        )}
        {todo && <Button icon="warn" look="quiet" className="conflicts-button" aria-label={`${todo} klären`} onClick={() => setDialog('conflicts')}>{todo}</Button>}
        {(!!open.error && !open.data || !!hinted.error && !hinted.data) && <Button icon="warn" look="quiet" className="conflicts-button" aria-label="Offene Hinweise erneut laden" onClick={() => (open.reload(), hinted.reload())}>Hinweise laden</Button>}
        {level && <ExportMenu editing={editing} level={level} variantId={mode === 'einrichten' ? variantId : null} share={() => setDialog('share')} />}
        <AccountMenu />
      </header>
      {!level ? <FirstLevel editing={editing} /> : (
        <Suspense fallback={<Loading text="Ansicht wird vorbereitet …" />}>
          {mode === 'plan' ? <PlanEditor key={level.id} editing={editing} level={level} addLevel={() => setDialog('level')} start={task === 'massstab' ? 'scale' : undefined}
            reveal={shown} open={openText(open.data?.filter((c) => c.conflict.levelId === level.id).length ?? 0, hints.filter((h) => h.levelId === level.id).length)} />
            : editing.model.levels.every((l) => !l.walls.length)
              ? <Empty icon="wall" title="Noch nichts zu sehen" action={<Button look="primary" onClick={() => go(`/b/${state.id}/plan`)}>Grundriss zeichnen</Button>}>Zeichnen Sie zuerst ein paar Wände. Sie erscheinen hier sofort in 3D.</Empty>
              : mode === '3d' ? <Viewer building={model} level={level} setLevel={setLevel} />
                : <Furnish editing={editing} level={level} setLevel={setLevel} onVariant={setVariant} />}
        </Suspense>
      )}
      {dialog === 'level' && <AddLevelDialog editing={editing} close={() => setDialog(null)} onAdded={setLevel} />}
      {dialog === 'share' && <ShareDialog projectId={state.projectId} buildingId={state.id} onClose={() => setDialog(null)} />}
      {dialog === 'conflicts' && open.data && <Conflicts editing={editing} conflicts={open.data.map((c) => c.conflict)}
        hints={hints.length > 0 && <Hints editing={editing} hints={hints} show={show} reload={hinted.reload} />} close={() => setDialog(null)} />}
    </div>
  )
}
const BackIcon = () => <svg className="icon" width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 5l-7 7 7 7" /></svg>

function ExportMenu({ editing: { state, model }, level, variantId, share }: { editing: Editing; level: Level; variantId: string | null; share: () => void }) {
  const { fail, say } = useFeedback()
  const [busy, setBusy] = useState(false)
  const run = async (file: () => Promise<Blob>, name: string) => {
    setBusy(true)
    try {
      // sonst enthielte die Datei den Stand vor der letzten Änderung
      await allSaved('Deshalb wurde keine Datei heruntergeladen.')
      save(await file(), `${state.name} ${name}`)
      say('Datei heruntergeladen')
    } catch (e) { fail(e) }
    setBusy(false)
  }
  const calibrated = model.levels.every((l) => l.scaleStatus.value === 'calibrated')
  return (
    <Menu label="Teilen und exportieren" icon="share">
      {(close) => (
        <>
          <Button look="quiet" icon="share" onClick={() => (close(), share())}>Link zum Teilen erstellen</Button>
          <hr />
          <Button look="quiet" icon="download" busy={busy} onClick={() => (close(), run(() => api.planFile(state.id, level.id, 'pdf'), `${levelShort(level)}.pdf`))}>{`Plan ${levelShort(level)} als PDF`}</Button>
          <Button look="quiet" icon="download" busy={busy} onClick={() => (close(), run(() => api.planFile(state.id, level.id, 'svg'), `${levelShort(level)}.svg`))}>{`Plan ${levelShort(level)} als SVG`}</Button>
          <Button look="quiet" icon="download" busy={busy} disabled={!calibrated} onClick={() => (close(), run(() => api.modelFile(state.id, variantId ?? undefined), 'Modell.glb'))}>{variantId ? '3D-Modell mit Einrichtung (GLB)' : '3D-Modell (GLB)'}</Button>
          {!calibrated && <small className="menu-note">Das 3D-Modell gibt es, sobald der Maßstab aller Etagen festgelegt ist.</small>}
        </>
      )}
    </Menu>
  )
}
