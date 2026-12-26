import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { api, ApiError, type Analysis, type AnalysisResult, type Applied, type Asset, type Include, type Project } from '../api/client'
import { saveBackdrop } from '../editor/backdrop'
import { backdropFor, commonThickness, summary, UNSURE } from '../model/detection'
import { levelName, uncheckedText } from '../model/labels'
import type { Level, OpeningKind } from '../model/types'
import { Badge, Button, Empty, FormDialog, Loaded, Loading, Notice, PageTitle, Select, TextField, errorText, useFeedback, useLoad } from '../ui/kit'
import { go } from '../ui/route'
import { useProposals } from './proposals'
import { useAssetImage } from './Project'

const busy = (a: Analysis) => a.status === 'queued' || a.status === 'running'

/** Grundriss erkennen: Fortschritt, Ergebnis über dem Plan und bewusste Übernahme als neue Etage. */
export default function DetectPage({ projectId, assetId }: { projectId: string; assetId: string }) {
  const load = useLoad(async () => {
    const [project, assets, runs] = await Promise.all([api.project(projectId), api.assets(projectId), api.analyses(assetId)])
    const asset = assets.find((a) => a.id === assetId)
    if (!asset) throw new ApiError(404, 'Diese Datei gibt es nicht mehr.')
    return { project, asset, latest: runs.sort((a, b) => b.createdAt.localeCompare(a.createdAt))[0] ?? null }
  }, [projectId, assetId])
  return <Loaded from={load} page>{({ project, asset, latest }) => <Detection project={project} asset={asset} first={latest} />}</Loaded>
}

function Detection({ project, asset, first }: { project: Project; asset: Asset; first: Analysis | null }) {
  const [run, setRun] = useState(first)
  const [lost, setLost] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const offered = useProposals()
  const { fail, say } = useFeedback()
  const since = useRef(Date.now())
  const [slow, setSlow] = useState(false)

  useEffect(() => {
    if (!run || !busy(run) || lost) return
    const control = new AbortController()
    const age = Date.now() - since.current
    setSlow(age > 60_000)
    // erst jede Sekunde, später seltener nachfragen
    const timer = setTimeout(() => api.analysis(run.id, control.signal).then(setRun, (e) => !control.signal.aborted && setLost(errorText(e))), age < 15_000 ? 1000 : 3000)
    return () => (clearTimeout(timer), control.abort())
  }, [run, lost])

  const start = async () => {
    setStarting(true)
    since.current = Date.now()
    try {
      setRun(await api.analyze(asset.id))
    } catch (e) { fail(e) }
    setStarting(false)
  }
  const cancel = async () => {
    if (!run) return
    setStarting(true)
    try {
      await api.deleteAnalysis(run.id)
      setRun(null)
      say('Auswertung abgebrochen')
    } catch (e) { fail(e) }
    setStarting(false)
  }
  const again = (text: string) => offered && <Button look="primary" icon="spark" busy={starting} onClick={start}>{text}</Button>
  return (
    <>
      <nav className="crumbs" aria-label="Pfad"><a href="#/">Übersicht</a><a href={`#/p/${project.id}`}>{project.name}</a></nav>
      <div className="page-head"><PageTitle>Wände erkennen</PageTitle></div>
      <p className="muted file-name">{asset.name}</p>
      {!run ? <div className="card"><Empty icon="spark" title="Noch nicht ausgewertet" action={again('Wände erkennen')}>
          {offered ? 'Das Verfahren sucht Wände, Türen, Fenster und Räume im Plan. Sie sehen das Ergebnis zuerst über dem Plan und entscheiden dann, ob Sie es übernehmen.' : 'Die automatische Erkennung ist auf diesem Server nicht eingeschaltet.'}
        </Empty></div>
        : lost ? <Notice tone="error" action={<Button onClick={() => setLost(null)}>Weiter abfragen</Button>}>{lost}</Notice>
          : busy(run) ? <div className="card detecting"><Loading text={run.status === 'queued' ? 'Wartet auf einen freien Platz …' : 'Der Plan wird ausgewertet …'} />
              <p className="muted">{slow ? 'Das dauert länger als üblich. Sie können die Seite verlassen und später zurückkommen; das Ergebnis bleibt gespeichert.' : 'Das dauert meist nur wenige Sekunden. Übernommen wird dabei nichts.'}</p>
              <Button busy={starting} onClick={cancel}>Abbrechen</Button></div>
            : run.status === 'failed' || !run.result ? <Notice tone="error" action={again('Erneut versuchen')}>{run.reason ?? 'Der Plan konnte nicht ausgewertet werden.'} Sie können ihn weiterhin von Hand nachzeichnen.</Notice>
              : <Result run={run} result={run.result} asset={asset} project={project} onRun={setRun} />}
    </>
  )
}

const KIND: Record<OpeningKind, [one: string, many: string]> = { door: ['Tür', 'Türen'], window: ['Fenster', 'Fenster'], passage: ['Durchgang', 'Durchgänge'] }

/** Öffnungen unterscheiden sich in Form und Farbe: Tür mit Punkt, Fenster doppelt, Durchgang gestrichelt. */
function Mark({ kind, a, b, t }: { kind: OpeningKind; a: [number, number]; b: [number, number]; t: number }) {
  const line = { x1: a[0], y1: a[1], x2: b[0], y2: b[1] }
  return (
    <g className={`found-${kind}`}>
      <line {...line} strokeWidth={t * 1.5} className="base" />
      {kind === 'passage' ? <line {...line} strokeWidth={t} className="tone" strokeDasharray={`${t * 0.8} ${t * 0.5}`} /> : <line {...line} strokeWidth={t} className="tone" />}
      {kind === 'window' && <line {...line} strokeWidth={t * 0.35} className="base" />}
      {kind === 'door' && <circle cx={(a[0] + b[0]) / 2} cy={(a[1] + b[1]) / 2} r={t * 0.95} className="dot" />}
    </g>
  )
}
const Wall = ({ a, b, t, unsure }: { a: [number, number]; b: [number, number]; t: number; unsure: boolean }) => (
  <g className={`found-wall${unsure ? ' unsure' : ''}`}><line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} strokeWidth={t} /><line x1={a[0]} y1={a[1]} x2={b[0]} y2={b[1]} className="axis" /></g>
)
const Sample = ({ children, text }: { children: ReactNode; text: string }) => (
  <li><svg viewBox="0 0 44 20" width="44" height="20" aria-hidden="true">{children}</svg><span>{text}</span></li>
)

function Result({ run, result: r, asset, project, onRun }: { run: Analysis; result: AnalysisResult; asset: Asset; project: Project; onRun: (run: Analysis) => void }) {
  const image = useAssetImage(asset.id)
  const [shown, setShown] = useState(true)
  const [large, setLarge] = useState(false)
  const [applying, setApplying] = useState(false)
  const [applied, setApplied] = useState<Applied | null>(null)
  const next = useRef<HTMLHeadingElement>(null)
  useEffect(() => { if (applied) next.current?.focus() }, [applied])
  const frame = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const f = frame.current
    if (f && large) f.scrollTo((f.scrollWidth - f.clientWidth) / 2, (f.scrollHeight - f.clientHeight) / 2)
  }, [large])
  const n = useMemo(() => summary(r), [r])
  const t = commonThickness(r)
  const count = (k: OpeningKind) => `${n[k]} ${KIND[k][n[k] === 1 ? 0 : 1]}`
  const text = `${n.walls} ${n.walls === 1 ? 'Wand' : 'Wände'}, ${count('door')}, ${count('window')}, ${count('passage')}, ${n.rooms} ${n.rooms === 1 ? 'Raum' : 'Räume'}`
  const [sa, sb]: [[number, number], [number, number]] = [[4, 10], [40, 10]]
  return (
    <div className="detection">
      <section className="card" aria-label="Erkennung über dem Plan">
        <div className="card-head"><Badge tone="warn">Vorschlag ohne Maßstab</Badge>
          <label className="check"><input type="checkbox" checked={shown} onChange={(e) => setShown(e.target.checked)} /><span>Erkennung einblenden</span></label></div>
        <div ref={frame} className={`plan-image found${large ? ' large' : ''}`} tabIndex={large ? 0 : undefined}>
          <svg viewBox={`0 0 ${r.width} ${r.height}`} role="img" aria-label={`Plan ${asset.name}${shown ? ` mit erkannter Geometrie: ${text}` : ''}`}>
            {image && 'url' in image && <image href={image.url} width={r.width} height={r.height} preserveAspectRatio="none" />}
            {shown && <>
              {r.rooms.map((ring, i) => <polygon key={i} className="found-room" points={ring.map((p) => p.join()).join(' ')} />)}
              {r.walls.map((w, i) => <Wall key={i} a={w.a} b={w.b} t={w.thickness} unsure={w.confidence < UNSURE} />)}
              {r.openings.map((o, i) => <Mark key={i} kind={o.kind} a={o.a} b={o.b} t={t} />)}
            </>}
          </svg>
        </div>
        {image && 'error' in image && <Notice tone="error">{image.error}</Notice>}
        <ul className="legend" aria-label="Legende">
          <Sample text={`${n.walls} ${n.walls === 1 ? 'Wand' : 'Wände'}`}><Wall a={sa} b={sb} t={9} unsure={false} /></Sample>
          {(['door', 'window', 'passage'] as const).map((k) => <Sample key={k} text={count(k)}><Mark kind={k} a={sa} b={sb} t={7} /></Sample>)}
          <Sample text={`${n.rooms} ${n.rooms === 1 ? 'Raum' : 'Räume'}`}><rect className="found-room" x="3" y="2" width="38" height="16" /></Sample>
          {r.walls.some((w) => w.confidence < UNSURE) && <Sample text="unsichere Wand"><Wall a={sa} b={sb} t={9} unsure /></Sample>}
        </ul>
        <Button className="plan-zoom" icon={large ? 'zoomOut' : 'plus'} onClick={() => setLarge(!large)}>{large ? 'Ganzer Plan' : 'Vergrößern'}</Button>
      </section>
      <section className="card" aria-label="Prüfen und übernehmen">
        {applied ? <Next applied={applied} heading={next} /> : (
          <>
            <h2>Bitte prüfen</h2>
            <p>Das ist ein automatischer Vorschlag und kann falsch sein. Vergleichen Sie ihn mit dem Plan, bevor Sie ihn übernehmen.</p>
            <Notice tone="warn"><strong>Türen genau ansehen.</strong> Manche Türen erscheinen als Durchgang oder fehlen ganz. In welche Richtung eine Tür aufgeht, wird nie erkannt.</Notice>
            {(r.warnings.length > 0 || n.unsure > 0) && <div><h3>Hinweise zu diesem Plan</h3><ul className="bullets">
              {r.warnings.map((w) => <li key={w}>{w}</li>)}
              {n.unsure > 0 && <li>{n.unsure === 1 ? 'Ein Fund ist' : `${n.unsure} Funde sind`} besonders unsicher</li>}
            </ul></div>}
            <p className="muted">{r.scaleHints.length ? `Im Plan steht ${r.scaleHints.map((h) => `1:${h.ratio}`).join(' und ')}. Das wird nicht verwendet, weil Ausdrucke und Dateien oft verkleinert sind. ` : ''}Längen und Flächen gibt es erst, wenn Sie nach der Übernahme ein bekanntes Maß eintragen. Höhen sind angenommen.</p>
            {!!run.appliedLevelIds?.length && <Notice>Diesen Vorschlag haben Sie oder ein anderes Mitglied schon einmal übernommen. Die Etage kann inzwischen wieder gelöscht sein. Jede weitere Übernahme legt eine neue an.</Notice>}
            {n.walls ? <Button look="primary" icon="layers" onClick={() => setApplying(true)}>Als neue Etage übernehmen</Button>
              : <Notice>Ohne erkannte Wand gibt es nichts zu übernehmen. Sie können den Plan im Gebäude als Vorlage nachzeichnen.</Notice>}
          </>
        )}
      </section>
      {applying && <ApplyDialog run={run} project={project} onClose={() => setApplying(false)} onKnown={onRun} onApplied={(a) => {
        const level = a.building.model.levels.find((l) => l.id === a.levelId)
        const under = level && backdropFor(r, asset, level)
        if (under) saveBackdrop(a.levelId, under)
        setApplied(a)
        onRun({ ...run, appliedLevelIds: [...(run.appliedLevelIds ?? []), a.levelId] })
      }} />}
    </div>
  )
}

/** Nach der Übernahme: Massstab, Widersprüche, Prüfung. */
function Next({ applied: a, heading }: { applied: Applied; heading: React.Ref<HTMLHeadingElement> }) {
  const level = a.building.model.levels.find((l) => l.id === a.levelId)
  const rejected = a.rejected.length
  const path = `/b/${a.building.id}/plan/${a.levelId}`
  return (
    <>
      <h2 ref={heading} tabIndex={-1}>{level ? `${levelName(level)} in „${a.building.name}“ angelegt` : 'Nichts übernommen'}</h2>
      {rejected > 0 && <Notice tone="warn">{rejected === 1 ? 'Ein Element passte' : `${rejected} Elemente passten`} nicht und {rejected === 1 ? 'wurde' : 'wurden'} ausgelassen.</Notice>}
      {a.conflictIds.length > 0 && <Notice tone="warn" action={<Button onClick={() => go(`${path}/widersprueche`)}>Widersprüche klären</Button>}>
        {a.conflictIds.length === 1 ? 'Ein Fund widerspricht' : `${a.conflictIds.length} Funde widersprechen`} früheren Entscheidungen, zum Beispiel weil Sie das Element gelöscht hatten. Nichts davon wird ohne Sie geändert.</Notice>}
      {!!a.uncheckedDeletions?.length && <Notice tone="warn"><strong>Bitte auf früher Gelöschtes achten.</strong> Es ließ sich nicht sicher prüfen, {uncheckedText(a.uncheckedDeletions)}. Die Hinweise bleiben im Gebäude über das Warnzeichen erreichbar, bis Sie sie abhaken. Auch mit Maßstab lässt sich nicht alles vergleichen.</Notice>}
      {level && <>
        <ol className="bullets">
          <li><strong>Maßstab festlegen:</strong> zwei Ecken antippen, deren Abstand Sie kennen. Vorher gibt es keine Maße und keine Möbel.</li>
          <li><strong>Türen und Fenster prüfen:</strong> Art, Anschlag und Höhen im Editor berichtigen. Ungeprüftes ist dort schraffiert oder gestrichelt.</li>
        </ol>
        <Button look="primary" icon="scale" onClick={() => go(`${path}/massstab`)}>Maßstab festlegen</Button>
      </>}
      <Button onClick={() => go(level ? path : `/b/${a.building.id}/plan`)}>Zum Grundriss</Button>
    </>
  )
}

const NEW = 'neu'
function ApplyDialog({ run, project, onClose, onKnown, onApplied }: { run: Analysis; project: Project; onClose: () => void; onKnown: (run: Analysis) => void; onApplied: (a: Applied) => void }) {
  const list = useLoad(() => api.buildings(project.id), [project.id])
  const [choice, setChoice] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [include, setInclude] = useState<Include>({ openings: true, rooms: true })
  const id = choice ?? list.data?.[0]?.id ?? NEW
  // Stand, den der Nutzer sieht: Darauf bezieht sich die Übernahme
  const target = useLoad(async () => {
    const [building, now] = await Promise.all([id === NEW ? null : api.building(id), api.analysis(run.id).catch(() => run)])
    return { building, applied: now.appliedLevelIds ?? [] }
  }, [id])
  const current = target.data?.building?.id === id ? target.data.building : null
  const applied = target.data?.applied ?? run.appliedLevelIds ?? []
  const place = above(current?.model.levels ?? [])
  const before = current?.model.levels.filter((l) => applied.includes(l.id)) ?? []
  return (
    <FormDialog title="Als neue Etage übernehmen" action="Übernehmen" onClose={onClose} disabled={!list.data || (id !== NEW && !current)} onSubmit={async () => {
      let into = current
      if (id === NEW) {
        into = await api.createBuilding(project.id, name.trim())
        // scheitert die Übernahme, steht das neue Gebäude beim nächsten Versuch zur Wahl
        setChoice(into.id)
        list.reload()
      }
      try {
        // ältere Server kennen keine Auswahl: nur mitschicken, wenn etwas abgewählt ist
        onApplied(await api.applyAnalysis(run.id, into!.id, into!.revision, include.openings && include.rooms ? undefined : include))
      } catch (e) {
        if (e instanceof ApiError && e.status === 422 && JSON.stringify(e.extra.errors ?? '').includes('include')) throw new Error('Dieser Server kann noch keine Auswahl übernehmen. Bitte alles übernehmen und Überflüssiges danach löschen.')
        // die Antwort kann verloren gegangen sein, obwohl die Etage schon angelegt ist
        const now = await api.analysis(run.id).catch(() => null)
        target.reload()
        if (now?.appliedLevelIds?.some((l) => !applied.includes(l))) {
          onKnown(now)
          throw new Error('Dieser Plan ist inzwischen schon übernommen. Schließen Sie dieses Fenster und öffnen Sie das Gebäude. Ein weiteres Übernehmen legt noch eine Etage an.')
        }
        if (!(e instanceof ApiError && e.status === 409)) throw e
        throw new Error(e.detail.startsWith('Veraltet') ? 'Das Gebäude wurde inzwischen geändert. Der neueste Stand ist geladen, bitte noch einmal übernehmen.' : e.message)
      }
    }}>
      {list.data ? <Select label="Gebäude" value={id} onChange={(e) => setChoice(e.target.value)} options={[...list.data.map((b) => [b.id, b.name] as const), [NEW, 'Neues Gebäude …']]} />
        : list.error ? <Notice tone="error">{errorText(list.error)}</Notice> : <Loading />}
      {list.data && id === NEW && <TextField label="Name des neuen Gebäudes" required maxLength={200} placeholder="z. B. Wohnung 3. OG links" autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} />}
      {target.error !== null && id !== NEW && <Notice tone="error">{errorText(target.error)}</Notice>}
      <fieldset><legend>Was soll übernommen werden?</legend>
        <label className="check"><input type="checkbox" checked disabled /><span>Wände <small>(immer dabei)</small></span></label>
        {([['openings', 'Türen, Fenster und Durchgänge'], ['rooms', 'Räume']] as const).map(([k, text]) => (
          <label key={k} className="check"><input type="checkbox" checked={include[k]} onChange={(e) => setInclude({ ...include, [k]: e.target.checked })} /><span>{text}</span></label>))}
      </fieldset>
      {before.length > 0 && <Notice tone="warn">Dieser Plan ist in diesem Gebäude schon übernommen: <strong>{before.map(levelName).join(', ')}</strong>. Es entsteht eine weitere Etage.</Notice>}
      <Notice>Es entsteht eine neue Etage: <strong>{place}</strong>. Vorhandene Etagen bleiben unverändert. Mit Rückgängig nehmen Sie die Übernahme zurück.</Notice>
    </FormDialog>
  )
}
/** Der Server legt die Etage über alle vorhandenen. */
const above = (levels: Level[]) => levelName({ index: { value: Math.max(-1, ...levels.map((l) => l.index.value)) + 1 } } as Level)
