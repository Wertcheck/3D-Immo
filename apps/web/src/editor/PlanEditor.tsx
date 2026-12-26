import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { add, bounds, cross, dist, dot, Index, lerp, round, sub, unit } from '../model/geometry'
import { Draft, UserError, type WallStyle } from '../model/draft'
import { FIXED, itemName, levelName, metres, parseLength, WALL, centimetres } from '../model/labels'
import { basisOffset, setSpan, span, type Basis, type Span } from '../model/measure'
import { faceAt, faces, middle } from '../model/rooms'
import { snap, type Snap } from '../model/snap'
import type { FixedKind, Item, Level, OpeningKind, Point, Ref, WallKind } from '../model/types'
import { Button, FormDialog, LengthField, Notice, Select, TextField, useFeedback } from '../ui/kit'
import { Icon, type IconName } from '../ui/icons'
import { useAssetImage } from '../views/Project'
import { loadBackdrop, saveBackdrop, stretch, type Backdrop } from './backdrop'
import { Canvas, type CanvasHandle, type Grab, type Screen } from './Canvas'
import { ClippedMarks, Dimension, LevelPlan, RoomLabels, WallLengths } from './LevelPlan'
import { Panel } from './Panel'
import { onWall, pick, wallAt } from './pick'
import { useRemove } from './remove'
import type { Editing } from './useBuilding'

export type Tool = 'select' | 'wall' | OpeningKind | 'room' | 'solid' | 'measure' | 'scale' | 'backdrop' | 'backdrop-scale'
const TOOLS: [Tool, string, IconName, string][] = [
  ['select', 'Auswählen', 'select', 'V'], ['wall', 'Wand', 'wall', 'W'], ['door', 'Tür', 'door', 'T'], ['window', 'Fenster', 'window', 'F'],
  ['passage', 'Durchgang', 'passage', 'D'], ['room', 'Raum', 'room', 'R'], ['solid', 'Einbau', 'box', 'E'], ['measure', 'Maß', 'ruler', 'M'],
  ['scale', 'Maßstab', 'scale', 'S'],
]
const THICKNESS: Record<WallKind, number> = { exterior: 300, interior: 120, unknown: 200 }
const EMPTY = { x0: -500, y0: -500, x1: 10_500, y1: 8500 }

type Pending =
  | { kind: 'measure'; span: Span }
  | { kind: 'scale'; one: string; two: string }
  | { kind: 'backdrop'; a: Point; b: Point }

export function PlanEditor({ editing, level, addLevel, start, open, reveal }: {
  editing: Editing; level: Level; addLevel: () => void; start?: Tool | undefined
  /** Was zu dieser Etage noch offen ist und mit ihr entfällt. */
  open: string
  /** Element, das von aussen gezeigt werden soll. */
  reveal?: { id: string } | null
}) {
  const { fail, say, ask } = useFeedback()
  const calibrated = level.scaleStatus.value === 'calibrated'
  const [tool, setToolState] = useState<Tool>(start ?? (level.walls.length ? 'select' : 'wall'))
  const [selected, select] = useState<string | null>(null)
  const [first, setFirst] = useState<{ p: Point; item?: Item } | null>(null)
  const [hover, setHover] = useState<{ p: Point; snap?: Snap; radius: number } | null>(null)
  const [preview, setPreview] = useState<Level | null>(null)
  const [wallKind, setWallKind] = useState<WallKind>('exterior')
  const [thickness, setThickness] = useState(THICKNESS.exterior)
  const [solid, setSolid] = useState<string>('kitchen')
  const [lengths, setLengths] = useState(true)
  const [panel, setPanel] = useState(false)
  const [pending, setPending] = useState<Pending | null>(null)
  const [backdrop, setBackdropState] = useState<Backdrop | null>(() => loadBackdrop(level.id))
  const image = useAssetImage(backdrop?.asset ?? null)
  const canvas = useRef<CanvasHandle>(null)
  const side = useRef<HTMLElement>(null)
  useEffect(() => void (side.current && (side.current.scrollTop = 0)), [selected])
  const shown = preview ?? level
  const index = useMemo(() => new Index(shown), [shown])
  const item = useMemo(() => findItem(shown, selected), [shown, selected])
  const setBackdrop = useCallback((b: Backdrop | null) => (setBackdropState(b), saveBackdrop(level.id, b)), [level.id])

  const setTool = useCallback((t: Tool) => {
    setToolState(t)
    setFirst(null)
    if (t !== 'select') select(null)
  }, [])
  const choose = useCallback((id: string | null, open = true) => {
    select(id)
    if (id && open) setPanel(true)
  }, [])

  const remove = useRemove(editing)
  const removeSelected = useCallback(async () => {
    if (item && await remove(level, item)) select(null)
  }, [item, level, remove])

  const removeLevel = useCallback(async () => {
    const parts = [[level.walls.length, 'Wand', 'Wände'], [level.openings.length, 'Öffnung', 'Öffnungen'], [level.spaces.length, 'Raum', 'Räume']] as const
    const inside = parts.filter(([n]) => n).map(([n, one, many]) => `${n} ${n === 1 ? one : many}`).join(', ')
    if (!await ask({ title: `${levelName(level)} löschen?`, action: 'Etage löschen', danger: true, text: `Die Etage wird mit allem darin gelöscht${inside ? ` (${inside})` : ''}, auch mit bestätigten Maßen und von Hand Gezeichnetem. Möbel darin fallen beim Einrichten weg.${open && ` Damit entfällt auch, was zu dieser Etage noch offen ist: ${open}.`} Mit Rückgängig holen Sie die Etage zurück.` })) return
    if (await editing.edit([{ op: 'DeleteLevel', levelId: level.id, confirmSupersede: true }])) say(`${levelName(level)} gelöscht`)
  }, [level, editing, open, ask, say])

  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest?.('input, select, textarea, dialog') || e.ctrlKey || e.metaKey || e.altKey) return
      if (e.key === 'Escape') return first ? setFirst(null) : tool !== 'select' ? setTool('select') : select(null)
      if ((e.key === 'Delete' || e.key === 'Backspace') && item) return void (e.preventDefault(), removeSelected())
      const t = TOOLS.find(([, , , k]) => k === e.key.toUpperCase())
      if (t) setTool(t[0])
    }
    addEventListener('keydown', keys)
    return () => removeEventListener('keydown', keys)
  }, [first, tool, item, setTool, removeSelected])

  useEffect(() => {
    if (!reveal) return
    setTool('select')
    choose(reveal.id)
    // die Leinwand passt sich beim ersten Anzeigen erst ein
    const timer = setTimeout(() => { const p = placeOf(index, findItem(level, reveal.id)); if (p) canvas.current?.show(p) }, 100)
    return () => clearTimeout(timer)
  }, [reveal])

  const style: WallStyle = { thickness, height: level.defaultHeight.value, kind: wallKind }
  const drawing = tool === 'wall' || tool === 'solid'
  const snapped = (p: Point, radius: number) => snap(index, p, { radius, grid: calibrated ? 50 : 0, from: tool === 'wall' ? first?.p : null })

  const drawWall = (from: Point, to: Point) => {
    let closed = false
    editing.change(level.id, (d) => {
      const made = new Set(d.wall(from, to, style))
      closed = d.rooms((f) => f.rings.flat().some((s) => made.has(s.wallId))).length > 0
    }).then((ok) => ok || setFirst(null))
    setFirst(closed ? null : { p: to })
    if (closed) say('Raum erkannt und angelegt')
  }

  const tap = (p: Point, radius: number) => {
    try {
      switch (tool) {
        case 'select': return choose(pick(index, p, radius)?.id ?? null)
        case 'wall': {
          const s = snapped(p, radius)
          if (!first) return setFirst({ p: s.point })
          if (dist(first.p, s.point) < 10) return setFirst(null)
          return drawWall(first.p, s.point)
        }
        case 'door': case 'window': case 'passage': {
          const wall = wallAt(index, p, radius * 1.5)
          if (!wall) throw new UserError('Bitte eine Wand antippen.')
          const { along, side } = onWall(index, wall, p)
          let id = ''
          const hinge = tool === 'door' ? (`${along < index.length(wall) / 2 ? 'start' : 'end'}_${side}` as const) : null
          return void editing.change(level.id, (d) => (id = d.opening(wall.id, tool, along, hinge))).then((ok) => ok && choose(id, false))
        }
        case 'room': {
          const space = pick(index, p, radius, ['space'])
          if (space) return choose(space.id)
          const face = faceAt(faces(level), p)
          if (!face) throw new UserError('Hier ist keine geschlossene Fläche. Räume brauchen ringsum Wände.')
          let id = ''
          return void editing.change(level.id, (d) => (id = d.room(face))).then((ok) => ok && choose(id))
        }
        case 'solid': {
          const s = snapped(p, radius)
          if (!first) return setFirst({ p: s.point })
          let id = ''
          const stair = solid.startsWith('stair:')
          const height = { kitchen: 900, sanitary: 850, radiator: 600 }[solid] ?? level.defaultHeight.value
          setFirst(null)
          return void editing.change(level.id, (d) => (id = d.box(stair ? { stairTo: solid.slice(6) } : (solid as FixedKind), first.p, s.point, height))).then((ok) => ok && choose(id, false))
        }
        case 'measure': case 'scale': {
          if (tool === 'measure' && !calibrated) throw new UserError('Legen Sie zuerst den Maßstab fest.')
          const hit = pick(index, p, radius * 1.3, tool === 'scale' ? ['node'] : ['node', 'wall'])
          if (!hit) throw new UserError(tool === 'scale' ? 'Bitte eine Ecke antippen.' : 'Bitte eine Ecke oder eine Wand antippen.')
          if (!first?.item) return setFirst({ p: hit.type === 'node' ? hit.position.value : p, item: hit })
          setFirst(null)
          if (tool === 'measure') setPending({ kind: 'measure', span: span(index, first.item, hit) })
          else if (hit.id !== first.item.id) setPending({ kind: 'scale', one: first.item.id, two: hit.id })
          return
        }
        case 'backdrop-scale':
          if (!first) return setFirst({ p })
          setFirst(null)
          return setPending({ kind: 'backdrop', a: first.p, b: p })
      }
    } catch (e) {
      fail(e)
    }
  }

  const grab = (p: Point, radius: number, mouse: boolean): Grab | null => {
    if (tool === 'backdrop' && backdrop) {
      return { move: (q) => setBackdropState({ ...backdrop, x: backdrop.x + q.x - p.x, y: backdrop.y + q.y - p.y }), end: () => setBackdropState((b) => (saveBackdrop(level.id, b), b)), cancel: () => setBackdropState(backdrop) }
    }
    if (tool !== 'select') return null
    const hit = pick(index, p, radius, ['node', 'opening', 'solid', 'wall'])
    // mit dem Finger erst auswählen, dann ziehen: sonst verschiebt jede Wischgeste den Plan
    const own = selected && pick(index, p, radius * 1.3, ['node', 'opening', 'solid', 'wall'])?.id === selected
    if (!hit || (!mouse && !own && !(item?.type === 'wall' && hit.type === 'node' && [item.startNode, item.endNode].includes(hit.id)))) return null
    const work = (q: Point) => dragOps(level, hit, p, q, radius, calibrated)
    let last: ((d: Draft) => void) | null = null
    return {
      move: (q) => {
        const next = work(q)
        try {
          const d = new Draft(level)
          next(d)
          last = next
          setPreview(d.level)
        } catch { /* ungültige Zwischenlage: letzte gültige bleibt stehen */ }
      },
      end: () => {
        if (last) editing.change(level.id, last)
        setPreview(null)
        select(hit.id)
      },
      cancel: () => setPreview(null),
    }
  }

  const arrow = (delta: Point): boolean => {
    if (tool !== 'select' || !item || item.type === 'space' || item.type === 'measurement') return false
    editing.change(level.id, nudge(item, delta))
    return true
  }

  const describe = (p: Point, radius: number) => {
    const hit = pick(index, p, radius)
    const where = calibrated ? `${metres(p.x)} rechts, ${metres(p.y)} oben` : `${Math.round(p.x)}, ${Math.round(p.y)}`
    return hit ? `${itemName(hit)}, ${where}` : where
  }

  const ghost = hover && tool !== 'select'
  const face = ghost && tool === 'room' && !pick(index, hover.p, 0, ['space']) ? faceAt(faces(level), hover.p) : undefined
  const target = ghost && (tool === 'door' || tool === 'window' || tool === 'passage') ? wallAt(index, hover.p, hover.radius * 1.5) : undefined
  const box = useMemo(() => {
    const b = bounds(level)
    const seen = backdrop ? { x0: backdrop.x, x1: backdrop.x + backdrop.w * backdrop.scale, y0: backdrop.y - backdrop.h * backdrop.scale, y1: backdrop.y } : null
    if (!b) return seen ?? EMPTY
    return seen ? { x0: Math.min(b.x0, seen.x0), y0: Math.min(b.y0, seen.y0), x1: Math.max(b.x1, seen.x1), y1: Math.max(b.y1, seen.y1) } : b
  }, [level, backdrop])

  const above = editing.model.levels.filter((l) => l.id !== level.id && l.elevation.value > level.elevation.value).sort((a, b) => a.elevation.value - b.elevation.value)[0]
  const hint = HINTS[tool]?.(first !== null)

  const overlay = (screen: Screen): ReactNode => (
    <>
      <RoomLabels level={shown} screen={screen} />
      <ClippedMarks level={shown} screen={screen} />
      {lengths && screen.view.s > 0.02 && <WallLengths level={shown} screen={screen} />}
      {!lengths && item?.type === 'wall' && <WallLengths level={shown} screen={screen} only={item.id} />}
      {shown.measurements.filter((m) => m.status === 'active').map((m) => {
        const ends = measured(index, m.first, m.second)
        if (!ends) return null
        const [a, b] = ends.map(screen.at) as [Point, Point]
        return <g key={m.id} className={`measure${m.id === selected ? ' selected' : ''}`}><path d={`M${a.x} ${a.y}L${b.x} ${b.y}`} />
          {calibrated && <Dimension a={ends[0]} b={ends[1]} text={metres(m.value.value)} screen={screen} offset={5} strong />}</g>
      })}
      {(tool === 'select' ? shown.nodes : drawing || tool === 'scale' || tool === 'measure' ? shown.nodes : []).map((n) => {
        const p = screen.at(n.position.value)
        const big = n.id === selected || (item?.type === 'wall' && [item.startNode, item.endNode].includes(n.id))
        return <circle key={n.id} className={`node${n.id === selected ? ' selected' : ''}`} cx={p.x} cy={p.y} r={big ? 7 : 3.5} />
      })}
      {hover?.snap && drawing && (() => {
        const p = screen.at(hover.snap.point)
        return (
          <g className="snap">
            {hover.snap.guides.map((g, i) => { const q = screen.at(g); return <path key={i} className="guide" d={`M${q.x} ${q.y}L${p.x} ${p.y}`} /> })}
            <circle cx={p.x} cy={p.y} r={hover.snap.kind === 'node' ? 9 : 5} />
          </g>
        )
      })()}
      {first && (() => {
        const p = screen.at(first.p)
        const end = hover ? hover.snap?.point ?? hover.p : null
        const q = end && screen.at(end)
        return (
          <g className="ghost">
            {q && tool === 'wall' && <path d={`M${p.x} ${p.y}L${q.x} ${q.y}`} strokeWidth={Math.max(3, thickness * screen.view.s)} />}
            {q && tool === 'solid' && <rect x={Math.min(p.x, q.x)} y={Math.min(p.y, q.y)} width={Math.abs(p.x - q.x)} height={Math.abs(p.y - q.y)} />}
            {q && !drawing && <path d={`M${p.x} ${p.y}L${q.x} ${q.y}`} strokeWidth={2} />}
            {end && calibrated && tool === 'wall' && <Dimension a={first.p} b={end} screen={screen} text={metres(dist(first.p, end))} offset={(thickness / 2) * screen.view.s + 6} strong />}
            {end && calibrated && tool === 'solid' && q && <text className="dimension strong" x={(p.x + q.x) / 2} y={Math.min(p.y, q.y) - 6}>{`${centimetres(Math.abs(end.x - first.p.x))} × ${centimetres(Math.abs(end.y - first.p.y))}`}</text>}
            <circle cx={p.x} cy={p.y} r={6} />
          </g>
        )
      })()}
      {target && hover && (() => {
        const spot = onWall(index, target, hover.p)
        const p = screen.at(spot.at(spot.along))
        return <g className="snap"><circle cx={p.x} cy={p.y} r={9} /></g>
      })()}
      {face && <path className="face" fillRule="evenodd" d={face.points.map((r) => `M${r.map(screen.at).map((p) => `${p.x} ${p.y}`).join('L')}Z`).join('')} />}
      {!calibrated && !!shown.walls.length && <text className="scale-note" x="12" y="22">Ohne Maßstab</text>}
    </>
  )

  return (
    <div className={`editor${panel ? ' with-panel' : ''}`}>
      <nav className="tools" aria-label="Werkzeuge">
        {TOOLS.map(([t, text, icon, key]) => (
          <button key={t} type="button" aria-pressed={tool === t} title={`${text} (${key})`} onClick={() => setTool(t)}><Icon name={icon} /><span>{text}</span></button>
        ))}
      </nav>
      <div className="stage">
        {(hint || tool === 'wall' || tool === 'solid') && (
          <div className={`options${first && tool === 'wall' ? ' drawing' : ''}`}>
            {hint && <p role="status">{hint}</p>}
            {tool === 'wall' && (
              <>
                <div className="setup"><Select label="Wandart" value={wallKind} options={Object.entries(WALL).map(([k, t]) => [k, k === 'unknown' ? 'Unbekannt' : t] as const)}
                  onChange={(e) => (setWallKind(e.target.value as WallKind), setThickness(THICKNESS[e.target.value as WallKind]))} /></div>
                {calibrated && <div className="setup"><LengthField label="Dicke" value={thickness} min={20} max={1500} onCommit={setThickness} /></div>}
                {first && calibrated && <ByNumbers onAdd={(length, angle) => {
                  const a = (angle * Math.PI) / 180
                  drawWall(first.p, round(add(first.p, { x: Math.cos(a), y: Math.sin(a) }, length)))
                }} />}
              </>
            )}
            {tool === 'solid' && <Select label="Art" value={solid} onChange={(e) => setSolid(e.target.value)}
              options={[...Object.entries(FIXED), ...(above ? [[`stair:${above.id}`, 'Treppe nach oben'] as const] : [])]} />}
            {first && <Button onClick={() => setFirst(null)}>Beenden</Button>}
            {tool.startsWith('backdrop') && <Button look="primary" onClick={() => setTool('select')}>Fertig</Button>}
          </div>
        )}
        <Canvas ref={canvas} label={`Grundriss, Werkzeug ${TOOLS.find(([t]) => t === tool)?.[1] ?? 'Vorlage'}`} box={box} className={`tool-${tool}`}
          step={100} overlay={overlay} onTap={tap} onGrab={grab} onArrow={arrow} describe={describe}
          onHover={(p, radius) => setHover(p && { p, radius, ...(drawing ? { snap: snapped(p, radius) } : {}) })}>
          {backdrop?.visible && image && 'url' in image && (
            <image href={image.url} x={backdrop.x} y={-backdrop.y} width={backdrop.w * backdrop.scale} height={backdrop.h * backdrop.scale}
              opacity={backdrop.opacity} transform="scale(1 -1)" preserveAspectRatio="none" />
          )}
          <LevelPlan level={shown} selected={selected} />
        </Canvas>
        {!calibrated && level.walls.length > 0 && tool === 'select' && (
          <div className="stage-note"><Notice tone="warn" action={<Button onClick={() => setTool('scale')}>Maßstab festlegen</Button>}>Noch ohne Maßstab: Längen und Flächen fehlen, bis Sie ein bekanntes Maß eintragen.</Notice></div>
        )}
        <Button className="panel-toggle" icon="list" onClick={() => setPanel(!panel)}>{panel ? 'Ausblenden' : 'Details'}</Button>
      </div>
      <aside className="panel" aria-label="Details" ref={side}>
        <Panel editing={editing} level={level} item={item} select={(id) => { choose(id); const p = id && placeOf(index, findItem(level, id)); if (p) canvas.current?.show(p) }}
          remove={removeSelected} addLevel={addLevel} removeLevel={removeLevel} setTool={setTool}
          backdrop={backdrop} setBackdrop={setBackdrop} lengths={lengths} setLengths={setLengths} />
      </aside>
      {pending?.kind === 'measure' && <MeasureDialog span={pending.span} close={() => setPending(null)} save={async (value) => {
        if (await editing.change(level.id, (d) => setSpan(d, pending.span, value))) say('Maß eingetragen')
      }} />}
      {pending?.kind === 'scale' && <ScaleDialog index={index} one={pending.one} two={pending.two} again={calibrated} close={() => setPending(null)} save={async (value) => {
        const length = dist(index.at(pending.one), index.at(pending.two))
        const b = bounds(level)!
        const [w, h] = [b.x1 - b.x0, b.y1 - b.y0].map((side) => (side * value) / length) as [number, number]
        if ((Math.max(w, h) < 1500 || Math.max(w, h) > 200_000) && !await ask({ title: 'Ungewöhnliche Größe', action: 'Trotzdem übernehmen', text: `Der ganze Grundriss wäre damit ${metres(w)} × ${metres(h)} groß. Haben Sie sich vielleicht bei der Einheit vertan? Ohne Zusatz gelten Meter.` })) throw new UserError('Nicht übernommen. Bitte das Maß prüfen.')
        const id = `d_${crypto.randomUUID()}`
        const ok = await editing.edit([{ op: 'CalibrateScale', levelId: level.id, measurementId: id, first: { ref: 'node', nodeId: pending.one }, second: { ref: 'node', nodeId: pending.two }, value }])
        if (!ok) return
        if (backdrop) setBackdrop(stretch(backdrop, value / length))
        say('Maßstab festgelegt')
        setTool('select')
        setTimeout(() => canvas.current?.fit())
      }} />}
      {pending?.kind === 'backdrop' && backdrop && <LengthDialog title="Vorlage anpassen" text="Wie lang ist die gewählte Strecke in Wirklichkeit?" close={() => setPending(null)}
        save={(value) => (setBackdrop(stretch(backdrop, value / dist(pending.a, pending.b), pending.a)), setTool('select'))} />}
    </div>
  )
}

const HINTS: Partial<Record<Tool, (started: boolean) => string>> = {
  wall: (s) => (s ? 'Nächsten Punkt setzen. Doppelt auf dieselbe Stelle beendet den Wandzug.' : 'Anfangspunkt der Wand setzen.'),
  door: () => 'Wand an der Stelle der Tür antippen, auf der Seite, zu der sie aufgeht.', window: () => 'Wand an der Stelle des Fensters antippen.',
  passage: () => 'Wand an der Stelle des Durchgangs antippen.', room: () => 'In eine umschlossene Fläche tippen, um einen Raum anzulegen.',
  solid: (s) => (s ? 'Gegenüberliegende Ecke setzen.' : 'Erste Ecke des Einbaus setzen.'),
  measure: (s) => (s ? 'Zweite Ecke oder gegenüberliegende Wand antippen.' : 'Zwei Ecken oder zwei Wände antippen, um den Abstand einzutragen.'),
  scale: (s) => (s ? 'Zweite Ecke antippen.' : 'Zwei Ecken antippen, deren Abstand Sie kennen.'),
  backdrop: () => 'Vorlage mit der Maus oder dem Finger verschieben.', 'backdrop-scale': (s) => (s ? 'Ende der Strecke antippen.' : 'Anfang einer bekannten Strecke auf der Vorlage antippen.'),
}

export const findItem = (level: Level, id: string | null): Item | undefined =>
  id === null ? undefined : [...level.nodes, ...level.walls, ...level.openings, ...level.spaces, ...level.fixedElements, ...level.stairs, ...level.measurements].find((i) => i.id === id)

function placeOf(index: Index, item: Item | undefined): Point | null {
  switch (item?.type) {
    case 'node': return item.position.value
    case 'wall': return lerp(...index.axis(item), 0.5)
    case 'opening': return index.ends(item)?.[0] ?? null
    case 'space': return middle({ rings: item.boundary.value, points: index.rings(item) })
    case 'fixed_element': case 'stair': return item.outline.value[0] ?? null
    default: return null
  }
}

function measured(index: Index, a: Ref, b: Ref): [Point, Point] | null {
  if (a.ref === 'node' && b.ref === 'node') return index.nodes.has(a.nodeId) && index.nodes.has(b.nodeId) ? [index.at(a.nodeId), index.at(b.nodeId)] : null
  if (a.ref !== 'wall_side' || b.ref !== 'wall_side') return null
  const [one, two] = [index.walls.get(a.wallId), index.walls.get(b.wallId)]
  if (!one || !two) return null
  try {
    const s = span(index, one, two)
    return [s.a, s.b]
  } catch {
    return null
  }
}

/** Verschieben mit der Maus oder dem Finger als Änderung am Modell. */
function dragOps(level: Level, hit: Item, from: Point, to: Point, radius: number, calibrated: boolean): (d: Draft) => void {
  const grid = calibrated ? 50 : 1
  const delta = sub(to, from)
  const index = new Index(level)
  switch (hit.type) {
    case 'node': {
      const at = snap(index, to, { radius: radius * 0.7, grid: calibrated ? 50 : 0, skip: hit.id })
      return (d) => d.move(new Map([[hit.id, at.kind === 'node' || at.kind === 'wall' ? round(to) : at.point]]))
    }
    case 'wall': {
      const [a, b] = index.axis(hit)
      const u = unit(sub(b, a))
      const n = { x: -u.y, y: u.x }
      const shift = round({ x: n.x * Math.round(dot(delta, n) / grid) * grid, y: n.y * Math.round(dot(delta, n) / grid) * grid })
      return (d) => { if (shift.x || shift.y) d.shift(d.side([hit.startNode, hit.endNode], shift), shift) }
    }
    case 'opening': {
      const wall = index.walls.get(hit.hostWall)!
      const u = unit(sub(...([index.axis(wall)[1], index.axis(wall)[0]] as const)))
      return slide(hit, dot(delta, u), Math.floor(index.length(wall)), calibrated ? 10 : 1)
    }
    case 'fixed_element': case 'stair': {
      const by = { x: Math.round(delta.x / grid) * grid, y: Math.round(delta.y / grid) * grid }
      return nudge(hit, by)
    }
    default: return () => undefined
  }
}
const slide = (o: Extract<Item, { type: 'opening' }>, by: number, length: number, grid: number) => (d: Draft) => {
  const offset = Math.max(0, Math.min(length - o.width.value, Math.round((o.offset.value + by) / grid) * grid))
  if (offset !== o.offset.value) d.set(o.id, 'offset', offset)
}
/** Schrittweises Verschieben mit den Pfeiltasten. */
function nudge(item: Item, delta: Point): (d: Draft) => void {
  return (d) => {
    const now = findItem(d.level, item.id)
    switch (now?.type) {
      case 'node': return d.move(new Map([[now.id, round(add(now.position.value, delta))]]))
      case 'wall': {
        const [a, b] = d.index.axis(now)
        // längs einer Wand gibt es nichts zu schieben
        if (Math.abs(cross(unit(sub(b, a)), unit(delta))) < 0.05) return
        return d.shift(d.side([now.startNode, now.endNode], delta), delta)
      }
      case 'opening': {
        const wall = d.index.walls.get(now.hostWall)!
        const [a, b] = d.index.axis(wall)
        return slide(now, dot(delta, unit(sub(b, a))), Math.floor(dist(a, b)), 1)(d)
      }
      case 'fixed_element': case 'stair': return d.set(now.id, 'outline', now.outline.value.map((p) => round(add(p, delta))))
    }
  }
}

function ByNumbers({ onAdd }: { onAdd: (length: number, angle: number) => void }) {
  const [length, setLength] = useState('')
  const [angle, setAngle] = useState('0')
  const [bad, setBad] = useState<string | null>(null)
  return (
    <form className="by-numbers" onSubmit={(e) => {
      e.preventDefault()
      const [mm, degrees] = [parseLength(length), Number(angle.replace(',', '.'))]
      if (!mm || mm < 10 || !Number.isFinite(degrees)) return setBad('z. B. 4,20')
      if (mm > 200_000) return setBad('höchstens 200 m')
      setBad(null)
      setLength('')
      onAdd(mm, degrees)
    }}>
      <TextField label="Länge in m" value={length} error={bad} inputMode="decimal" autoComplete="off" onChange={(e) => setLength(e.target.value)} />
      <Select label="Richtung" value={angle} onChange={(e) => setAngle(e.target.value)} options={[['0', 'nach rechts'], ['90', 'nach oben'], ['180', 'nach links'], ['270', 'nach unten'], ['45', '45° rechts oben'], ['135', '45° links oben'], ['225', '45° links unten'], ['315', '45° rechts unten']]} />
      <Button type="submit">Setzen</Button>
    </form>
  )
}

function LengthDialog({ title, text, initial = '', action = 'Übernehmen', close, save, children }: { title: string; text: ReactNode; initial?: string; action?: string; close: () => void; save: (mm: number) => unknown; children?: ReactNode }) {
  const [value, setValue] = useState(initial)
  return (
    <FormDialog title={title} action={action} onClose={close} onSubmit={() => {
      const mm = parseLength(value)
      if (mm === null || mm < 10) throw new Error('Bitte eine Länge eingeben, z. B. 4,20 oder 420 cm.')
      return save(mm)
    }}>
      <div className="prose">{text}</div>
      <TextField label="Länge in m" value={value} required autoFocus inputMode="decimal" autoComplete="off" onFocus={(e) => e.target.select()} onChange={(e) => setValue(e.target.value)} />
      {children}
    </FormDialog>
  )
}

const MeasureDialog = ({ span: s, close, save }: { span: Span; close: () => void; save: (mm: number) => Promise<void> }) => (
  <LengthDialog title="Maß eintragen" action="Eintragen" initial={(s.length / 1000).toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 3, useGrouping: false })} close={close} save={save}
    text={<p>{s.kind === 'faces' ? 'Lichte Weite zwischen den Wandflächen.' : 'Abstand der Ecken von Wandmitte zu Wandmitte.'} Gezeichnet sind {metres(s.length)}. Weicht Ihr Maß ab, wird die zweite Seite passend verschoben.</p>} />
)

function ScaleDialog({ index, one, two, again, close, save }: { index: Index; one: string; two: string; again: boolean; close: () => void; save: (mm: number) => Promise<void> }) {
  const [basis, setBasis] = useState<Basis>('inner')
  const axis = dist(index.at(one), index.at(two))
  return (
    <LengthDialog title={again ? 'Maßstab neu festlegen' : 'Maßstab festlegen'} close={close}
      text={<p>Wie lang ist diese Strecke in Wirklichkeit? Der ganze Grundriss dieser Etage wird danach umgerechnet; Höhen bleiben gleich.</p>}
      save={(mm) => {
        const drawn = axis + basisOffset(index, one, two, basis)
        if (drawn <= 0) throw new Error('Die Strecke ist zu kurz für dieses Maß.')
        return save(Math.round((axis * mm) / drawn))
      }}>
      <Select label="Gemessen von" value={basis} onChange={(e) => setBasis(e.target.value as Basis)} hint="Gespeichert wird das daraus berechnete Maß von Wandmitte zu Wandmitte."
        options={[['inner', 'Innenkante zu Innenkante'], ['axis', 'Wandmitte zu Wandmitte'], ['outer', 'Außenkante zu Außenkante']]} />
    </LengthDialog>
  )
}
