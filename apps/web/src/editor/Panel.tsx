import { useState } from 'react'
import { api, type Asset } from '../api/client'
import { attributesOf, standing, unverified } from '../model/provenance'
import { clippedOpenings, extent, Index, spaceArea, vagueSpaces } from '../model/geometry'
import { centimetres, FIELD, FIXED, HINGE, itemName, levelName, METHOD, metres, OPENING, squareMetres, USAGE, VERIFICATION, WALL } from '../model/labels'
import type { Item, Level, ModelOp } from '../model/types'
import { Badge, Button, Empty, LazyText, LengthField, Loaded, Notice, Select, useLoad } from '../ui/kit'
import { UploadButton } from '../views/Project'
import type { Backdrop } from './backdrop'
import type { Tool } from './PlanEditor'
import type { Editing } from './useBuilding'

interface Props {
  editing: Editing; level: Level; item: Item | undefined
  select: (id: string | null) => void; remove: () => void; addLevel: () => void; removeLevel: () => void; setTool: (t: Tool) => void
  backdrop: Backdrop | null; setBackdrop: (b: Backdrop | null) => void
  lengths: boolean; setLengths: (on: boolean) => void
}

export const Panel = (props: Props) => (props.item ? <Properties key={props.item.id} {...props} item={props.item} /> : <Overview {...props} />)

const entries = <T extends string>(names: Record<T, string>) => Object.entries(names) as [T, string][]

function Properties({ editing, level, item, select, remove }: Props & { item: Item }) {
  const calibrated = level.scaleStatus.value === 'calibrated'
  const index = new Index(level)
  const set = (field: string, value: unknown) => void editing.edit([{ op: 'SetAttribute', elementId: item.id, field, value }])
  const pickOne = <T extends string>(label: string, field: string, value: T, names: Record<T, string>) =>
    <Select label={label} value={value} options={entries(names)} onChange={(e) => set(field, e.target.value)} />
  const short = item.type === 'opening' ? clippedOpenings(index).get(item.id) : undefined
  const plain = 'Erst nach dem Festlegen des Maßstabs'
  const length = (label: string, field: string, value: number, min = 10, scaled = true, max = 20_000) => scaled && !calibrated
    ? <p className="muted">{label}: {plain.charAt(0).toLowerCase() + plain.slice(1)}.</p>
    : <LengthField label={label} value={value} min={min} max={max} onCommit={(mm) => set(field, mm)} />
  return (
    <div className="panel-body">
      <div className="panel-head"><h2>{itemName(item)}</h2><Button icon="close" look="quiet" compact onClick={() => select(null)}>Auswahl aufheben</Button></div>
      {item.type === 'node' && (calibrated ? (
        <div className="pair">
          {(['x', 'y'] as const).map((axis) => <LengthField key={axis} label={axis === 'x' ? 'Rechts' : 'Oben'} unit="m" min={-1e7} value={item.position.value[axis]}
            onCommit={(mm) => editing.change(level.id, (d) => d.move(new Map([[item.id, { ...item.position.value, [axis]: mm }]])))} />)}
        </div>
      ) : <p className="muted">Ziehen Sie die Ecke im Plan oder benutzen Sie die Pfeiltasten.</p>)}
      {item.type === 'wall' && (
        <>
          {calibrated && <LengthField label="Länge (Wandmitte zu Wandmitte)" unit="m" min={100} max={200_000} value={Math.round(index.length(item))} hint="Die angrenzende Seite wandert mit."
            onCommit={(mm) => editing.change(level.id, (d) => d.setLength(item.startNode, item.endNode, mm))} />}
          {pickOne('Art', 'kind', item.kind.value, { ...WALL, unknown: 'Unbekannt' })}
          <div className="pair">{length('Dicke', 'thickness', item.thickness.value, 10, true, 3000)}{length('Höhe', 'height', item.height.value, 100, false)}</div>
          <Openings level={level} wallId={item.id} select={select} />
        </>
      )}
      {item.type === 'opening' && (
        <>
          {short !== undefined && <Notice tone="warn">{short ? `Reicht in eine Wandecke und wird deshalb schmaler gezeichnet${calibrated ? `: ${centimetres(short)} statt ${centimetres(item.width.value)}` : ''}.` : 'Liegt ganz in einer Wandecke und fehlt deshalb in Plan und 3D.'} Verschieben Sie die Öffnung von der Ecke weg oder verkleinern Sie sie.</Notice>}
          {pickOne('Art', 'kind', item.kind.value, OPENING)}
          <div className="pair">{length('Breite', 'width', item.width.value, 100)}{length('Höhe', 'height', item.height.value, 100, false)}</div>
          <div className="pair">{length('Unterkante', 'sillHeight', item.sillHeight.value, 0, false)}{length('Abstand vom Wandanfang', 'offset', item.offset.value, 0, true, 1_000_000)}</div>
          {item.kind.value === 'door' && <Select label="Anschlag" value={item.hinge?.value ?? ''} options={[...(item.hinge ? [] : [['', 'Unbekannt'] as const]), ...entries(HINGE)]} onChange={(e) => e.target.value && set('hinge', e.target.value)} />}
        </>
      )}
      {item.type === 'space' && (
        <>
          <LazyText label="Name" value={item.name.value} maxLength={200} onCommit={(v) => set('name', v)} />
          <Select label="Nutzung" value={item.usage.value} onChange={(e) => {
            const usage = e.target.value
            const ops: ModelOp[] = [{ op: 'SetAttribute', elementId: item.id, field: 'usage', value: usage }]
            // Platzhalternamen wie "Raum 2" weichen dem naheliegenden Namen
            if (/^Raum \d+$/.test(item.name.value) && usage !== 'other') ops.push({ op: 'SetAttribute', elementId: item.id, field: 'name', value: USAGE[usage]! })
            void editing.edit(ops)
          }} options={[...(item.usage.value in USAGE ? [] : [[item.usage.value, item.usage.value || 'Ohne Angabe'] as const]), ...entries(USAGE)]} />
          {calibrated && !spaceArea(index, item) && <Notice tone="warn">{VAGUE}</Notice>}
          <dl className="facts"><div><dt>Fläche</dt><dd>{calibrated ? spaceArea(index, item) ? `ca. ${squareMetres(spaceArea(index, item))}` : 'Nicht bestimmbar' : plain}</dd></div>
            <div><dt>Raumhöhe</dt><dd>{metres(level.defaultHeight.value)}</dd></div></dl>
          <p className="muted">Fläche aus der Zeichnung berechnet, kein Aufmaß.</p>
        </>
      )}
      {item.type === 'fixed_element' && (
        <>
          {pickOne('Art', 'kind', item.kind.value, FIXED)}
          <div className="pair">{length('Höhe', 'height', item.height.value, 10, false)}{length('Unterkante', 'baseHeight', item.baseHeight.value, 0, false)}</div>
        </>
      )}
      {item.type === 'measurement' && calibrated && (
        <><LengthField label="Maß" unit="m" value={item.value.value} disabled onCommit={() => undefined} hint="Zum Ändern löschen und neu eintragen." />
          {item.value.verification === 'unverified' && <Button icon="check" onClick={() => editing.edit([{ op: 'ConfirmMeasurement', measurementId: item.id }])}>Maß bestätigen</Button>}</>
      )}
      <Origin item={item} editing={editing} />
      {item.type !== 'node' && <Button icon="trash" look="danger" onClick={remove}>Löschen</Button>}
    </div>
  )
}

const Openings = ({ level, wallId, select }: { level: Level; wallId: string; select: (id: string) => void }) => {
  const list = level.openings.filter((o) => o.hostWall === wallId)
  return list.length ? <div className="chips">{list.map((o) => <Button key={o.id} onClick={() => select(o.id)}>{itemName(o)}</Button>)}</div> : null
}

/** Herkunft und Prüfstand jeder Angabe. */
function Origin({ item, editing }: { item: Item | Level; editing: Editing }) {
  const open = unverified(item)
  const all = attributesOf(item)
  return (
    <details className="origin">
      <summary>Herkunft der Angaben <Badge tone={open.length ? 'warn' : 'good'}>{open.length ? `${open.length} ungeprüft` : 'Geprüft'}</Badge></summary>
      <table><thead><tr><th>Angabe</th><th>Herkunft</th><th>Stand</th></tr></thead>
        <tbody>{all.map(({ field, meta }) => (
          <tr key={field}><td>{FIELD[field] ?? field}</td><td>{METHOD[meta.provenance.method]}</td>
            <td>{standing(meta)}{meta.verification !== 'unverified' && <small> {VERIFICATION[meta.verification]}</small>}</td></tr>
        ))}</tbody></table>
      {open.length > 0 && item.type !== 'measurement' && item.type !== 'level' && (
        <Button icon="check" onClick={() => editing.edit(open.map(({ field, value }) => (field === 'position'
          ? { op: 'MoveNode', nodeId: item.id, position: value as { x: number; y: number } }
          : { op: 'SetAttribute', elementId: item.id, field, value })))}>Alle Angaben bestätigen</Button>
      )}
    </details>
  )
}

/** Gleiche Aussage wie im Export: packages/geometry lässt solche Flächen ebenfalls weg. */
const VAGUE = 'Die Fläche dieses Raums lässt sich nicht berechnen: Wände berühren oder überschneiden sich, ohne an einer Ecke verbunden zu sein, oder sie sind dicker als der Raum. Im exportierten Plan steht dann keine Fläche, im 3D-Modell fehlt der Boden. Verbinden oder verschieben Sie die Wand, oder verringern Sie ihre Dicke.'

function Overview(props: Props) {
  const { editing, level, select, addLevel, removeLevel, lengths, setLengths, setTool } = props
  const calibrated = level.scaleStatus.value === 'calibrated'
  const index = new Index(level)
  const clipped = clippedOpenings(index)
  const total = level.spaces.reduce((sum, s) => sum + spaceArea(index, s), 0)
  const set = (field: string, value: unknown) => void editing.edit([{ op: 'SetAttribute', elementId: level.id, field, value }])
  const size = extent(level)
  const vague = calibrated ? vagueSpaces(level) : []
  const short = level.openings.filter((o) => clipped.has(o.id))
  return (
    <div className="panel-body">
      <div className="panel-head"><h2>{levelName(level)}</h2><Badge tone={calibrated ? 'good' : 'warn'}>{calibrated ? 'Mit Maßstab' : 'Ohne Maßstab'}</Badge></div>
      <dl className="facts">
        <div><dt>Räume</dt><dd>{level.spaces.length}</dd></div>
        <div><dt>Fläche</dt><dd>{calibrated ? `ca. ${squareMetres(total)}${vague.length ? ` ohne ${vague.length === 1 ? 'einen Raum' : `${vague.length} Räume`}` : ''}` : 'offen'}</dd></div>
        {calibrated && size && <div><dt>Außenmaß mit Wänden</dt><dd>{metres(size.w)} × {metres(size.h)}</dd></div>}
      </dl>
      {!level.walls.length && <Empty icon="wall" title="Los geht’s">Wählen Sie „Wand“ und setzen Sie nacheinander die Ecken. Sobald sich der Wandzug schließt, entsteht ein Raum.</Empty>}
      {short.length > 0 && <Notice tone="warn">{short.length === 1 ? 'Eine Öffnung reicht' : `${short.length} Öffnungen reichen`} in eine Wandecke (im Plan mit * markiert) und {short.length === 1 ? 'ist' : 'sind'} schmaler dargestellt oder nicht zu sehen.
        <span className="chips">{short.map((o) => <Button key={o.id} onClick={() => select(o.id)}>{itemName(o)}</Button>)}</span></Notice>}
      {vague.length > 0 && <Notice tone="warn">{vague.length === 1 ? 'Für einen Raum lässt' : `Für ${vague.length} Räume lässt`} sich keine Fläche berechnen, weil dort Wände zu nah beieinander liegen.
        <span className="chips">{vague.map((s) => <Button key={s.id} onClick={() => select(s.id)}>{s.name.value}</Button>)}</span></Notice>}
      <LengthField label="Raumhöhe" unit="m" min={500} max={20_000} value={level.defaultHeight.value} hint="Gilt für neue Wände und die Decke." onCommit={(mm) => set('defaultHeight', mm)} />
      {editing.model.levels.length > 1 && <LengthField label="Höhenlage des Fußbodens" unit="m" min={-100_000} max={1_000_000} value={level.elevation.value} hint="Gegenüber dem Erdgeschoss oder der untersten gezeichneten Etage." onCommit={(mm) => set('elevation', mm)} />}
      {calibrated && <label className="check"><input type="checkbox" checked={lengths} onChange={(e) => setLengths(e.target.checked)} /><span>Wandlängen anzeigen (Wandmitte)</span></label>}
      <details open={!level.walls.length || !!props.backdrop}><summary>Vorlage zum Nachzeichnen</summary><BackdropPanel {...props} calibrated={calibrated} /></details>
      <details><summary>Alle Elemente ({level.walls.length + level.openings.length + level.spaces.length + level.fixedElements.length + level.stairs.length + level.measurements.length})</summary>
        <ElementList level={level} index={index} select={select} calibrated={calibrated} />
      </details>
      <Origin item={level} editing={editing} />
      <div className="row"><Button icon="scale" onClick={() => setTool('scale')} disabled={!level.walls.length}>{calibrated ? 'Maßstab neu festlegen' : 'Maßstab festlegen'}</Button>
        <Button icon="layers" onClick={addLevel}>Etage hinzufügen</Button>
        <Button icon="trash" look="danger" onClick={removeLevel}>Etage löschen</Button></div>
    </div>
  )
}

function ElementList({ level, index, select, calibrated }: { level: Level; index: Index; select: (id: string) => void; calibrated: boolean }) {
  const groups: [string, { id: string; text: string }[]][] = [
    ['Räume', level.spaces.map((s) => ({ id: s.id, text: s.name.value + (calibrated ? `, ${spaceArea(index, s) ? squareMetres(spaceArea(index, s)) : 'Fläche unklar'}` : '') }))],
    ['Wände', level.walls.map((w, i) => ({ id: w.id, text: `${itemName(w)} ${i + 1}${calibrated ? `, ${metres(index.length(w))}` : ''}` }))],
    ['Öffnungen', level.openings.map((o, i) => ({ id: o.id, text: `${itemName(o)} ${i + 1}` }))],
    ['Einbauten', [...level.fixedElements, ...level.stairs].map((f, i) => ({ id: f.id, text: `${itemName(f)} ${i + 1}` }))],
    ['Maße', level.measurements.map((m) => ({ id: m.id, text: `${calibrated ? metres(m.value.value) : 'Maß'}${m.status === 'superseded' ? ' (überholt)' : ''}` }))],
  ]
  return <>{groups.filter(([, list]) => list.length).map(([name, list]) => (
    <section key={name}><h3>{name}</h3><ul className="element-list">{list.map((e) => <li key={e.id}><button type="button" onClick={() => select(e.id)}>{e.text}</button></li>)}</ul></section>
  ))}</>
}

function BackdropPanel({ editing, backdrop, setBackdrop, setTool, calibrated }: Props & { calibrated: boolean }) {
  const projectId = editing.state.projectId
  const list = useLoad(() => api.assets(projectId), [projectId])
  const [choosing, setChoosing] = useState(false)
  const take = (a: Asset) => {
    if (!a.info) return
    const [w, h] = [a.info.previewWidth, a.info.previewHeight]
    // Annahme bis zum Kalibrieren: der Plan ist rund 12 m breit
    const scale = 12_000 / w
    setBackdrop({ asset: a.id, x: 0, y: h * scale, scale, opacity: 0.5, visible: true, w, h })
    setChoosing(false)
  }
  if (backdrop && !choosing) {
    return (
      <div className="stack">
        <label className="check"><input type="checkbox" checked={backdrop.visible} onChange={(e) => setBackdrop({ ...backdrop, visible: e.target.checked })} /><span>Vorlage anzeigen</span></label>
        <label className="field"><span>Deckkraft</span><input type="range" min="0.1" max="1" step="0.05" value={backdrop.opacity} onChange={(e) => setBackdrop({ ...backdrop, opacity: Number(e.target.value) })} /></label>
        <div className="row"><Button onClick={() => setTool('backdrop')}>Verschieben</Button>
          {calibrated && <Button icon="ruler" onClick={() => setTool('backdrop-scale')}>Größe anpassen</Button>}
          <Button onClick={() => setChoosing(true)}>Andere wählen</Button><Button onClick={() => setBackdrop(null)}>Entfernen</Button></div>
        <p className="muted">Lage und Deckkraft merkt sich nur dieses Gerät.</p>
      </div>
    )
  }
  return (
    <div className="stack">
      <Loaded from={list}>{(assets) => {
        const plans = assets.filter((a) => a.status === 'ready' && a.info)
        return plans.length ? <ul className="element-list">{plans.map((a) => <li key={a.id}><button type="button" onClick={() => take(a)}>{a.name}</button></li>)}</ul> : <p className="muted">Noch kein Grundriss im Projekt.</p>
      }}</Loaded>
      <UploadButton projectId={projectId} kind="floorplan" onDone={(a) => (list.reload(), take(a))}>Grundriss hochladen</UploadButton>
    </div>
  )
}
