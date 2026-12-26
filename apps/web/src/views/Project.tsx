import { useEffect, useRef, useState } from 'react'
import { useMe } from '../App'
import { api, type Asset, type Project } from '../api/client'
import { date, endedText } from '../model/labels'
import { Badge, Button, Empty, Loaded, Loading, Menu, NameDialog, Notice, PageTitle, save, useFeedback, useLoad, errorText } from '../ui/kit'
import { Icon } from '../ui/icons'
import { go } from '../ui/route'
import { canDetect, useDetect } from './proposals'
import { ShareSection } from './Shares'

export function ProjectPage({ id }: { id: string }) {
  const { me } = useMe()
  const { ask, say, fail } = useFeedback()
  const load = useLoad(() => api.project(id), [id])
  const [renaming, setRenaming] = useState(false)
  // Löschen von Dateien und Gebäuden beendet Freigaben: Liste neu laden
  const [version, setVersion] = useState(0)
  return (
    <Loaded from={load} page>
      {(p: Project) => {
        const organization = me.organizations.find((o) => o.id === p.organizationId)
        const owner = organization?.role === 'owner'
        const remove = async () => {
          if (!await ask({ title: 'Projekt löschen?', action: 'Endgültig löschen', danger: true, typed: p.name, text: <p>Alle Gebäude, Dateien und Freigaben in <strong>{p.name}</strong> werden gelöscht. Das lässt sich nicht rückgängig machen.</p> })) return
          try {
            say(`Projekt gelöscht${endedText(await api.deleteProject(p.id))}`)
            go(`/o/${p.organizationId}`)
          } catch (e) { fail(e) }
        }
        return (
          <>
            <nav className="crumbs" aria-label="Pfad"><a href="#/">Übersicht</a><a href={`#/o/${p.organizationId}`}>{organization?.name ?? 'Organisation'}</a></nav>
            <div className="page-head"><PageTitle>{p.name}</PageTitle>
              <Menu label="Projekt verwalten">{(close) => (
                <>
                  <Button look="quiet" onClick={() => (close(), setRenaming(true))}>Umbenennen</Button>
                  {owner && <Button look="quiet" icon="trash" onClick={() => (close(), remove())}>Projekt löschen</Button>}
                </>
              )}</Menu>
            </div>
            <Buildings projectId={p.id} owner={owner} onDeleted={() => setVersion((v) => v + 1)} />
            <Assets projectId={p.id} owner={owner} onDeleted={() => setVersion((v) => v + 1)} />
            <ShareSection projectId={p.id} version={version} />
            {renaming && <NameDialog title="Projekt umbenennen" action="Speichern" initial={p.name} onClose={() => setRenaming(false)}
              onSubmit={async (name) => load.set(await api.renameProject(p.id, name))} />}
          </>
        )
      }}
    </Loaded>
  )
}

function Buildings({ projectId, owner, onDeleted }: { projectId: string; owner: boolean; onDeleted: () => void }) {
  const { ask, say, fail } = useFeedback()
  const list = useLoad(() => api.buildings(projectId), [projectId])
  const [creating, setCreating] = useState(false)
  const remove = async (id: string, name: string) => {
    if (!await ask({ title: 'Gebäude löschen?', action: 'Endgültig löschen', danger: true, text: <p><strong>{name}</strong> wird mit Verlauf und allen Einrichtungsvarianten gelöscht. Freigabelinks mit Inhalten daraus enden. Das lässt sich nicht rückgängig machen.</p> })) return
    try {
      say(`Gebäude gelöscht${endedText(await api.deleteBuilding(id))}`)
      onDeleted()
    } catch (e) { fail(e) }
    list.reload()
  }
  return (
    <section className="card">
      <div className="card-head"><h2>Gebäude</h2>{!!list.data?.length && <Button icon="plus" onClick={() => setCreating(true)}>Neues Gebäude</Button>}</div>
      <Loaded from={list}>
        {(buildings) => buildings.length ? (
          <ul className="tiles">
            {buildings.map((b) => (
              <li key={b.id} className="with-menu"><a className="tile big" href={`#/b/${b.id}/plan`}><Icon name="house" size={28} /><span>{b.name}</span></a>
                {owner && <Menu label={`${b.name} verwalten`}>{(close) => <Button look="quiet" icon="trash" onClick={() => (close(), remove(b.id, b.name))}>Löschen</Button>}</Menu>}
              </li>
            ))}
          </ul>
        ) : (
          <Empty icon="house" title="Noch kein Gebäude" action={<Button look="primary" icon="plus" onClick={() => setCreating(true)}>Gebäude anlegen</Button>}>
            Eine Wohnung, ein Haus oder ein einzelner Raum: Hier zeichnen Sie den Grundriss und richten ihn ein.
          </Empty>
        )}
      </Loaded>
      {creating && <NameDialog title="Neues Gebäude" action="Anlegen" placeholder="z. B. Wohnung 3. OG links" onClose={() => setCreating(false)}
        onSubmit={async (name) => go(`/b/${(await api.createBuilding(projectId, name)).id}/plan`)} />}
    </section>
  )
}

const TYPES = ['image/png', 'image/jpeg', 'application/pdf']

/** Dateiauswahl mit Fortschritt; meldet die geprüfte Datei. */
export function UploadButton({ projectId, kind, children, onDone }: { projectId: string; kind: Asset['kind']; children: string; onDone: (asset: Asset) => void }) {
  const { fail, say } = useFeedback()
  const input = useRef<HTMLInputElement>(null)
  const [step, setStep] = useState<string | null>(null)
  const upload = async (file: File | undefined) => {
    if (!file) return
    const allowed = kind === 'photo' ? TYPES.slice(0, 2) : TYPES
    if (!allowed.includes(file.type)) return fail(new Error(kind === 'photo' ? 'Bitte ein Foto als JPEG oder PNG wählen.' : 'Bitte ein Bild (PNG, JPEG) oder ein PDF wählen.'))
    try {
      onDone(await api.upload(projectId, file, kind, setStep))
      say('Datei hinzugefügt')
    } catch (e) { fail(e) }
    setStep(null)
  }
  return (
    <>
      <input ref={input} type="file" hidden aria-label={children} accept={(kind === 'photo' ? TYPES.slice(0, 2) : TYPES).join()}
        onChange={(e) => (upload(e.target.files?.[0]), (e.target.value = ''))} />
      <Button icon="upload" busy={step !== null} onClick={() => input.current?.click()}>{step ?? children}</Button>
    </>
  )
}

export function useAssetImage(asset: string | null) {
  const [state, setState] = useState<{ id: string; url: string } | { id: string; error: string } | null>(null)
  useEffect(() => {
    if (!asset) return
    let url: string | null = null
    let gone = false
    api.preview(asset).then(
      (file) => { if (!gone) setState({ id: asset, url: (url = URL.createObjectURL(file)) }) },
      (e) => { if (!gone) setState({ id: asset, error: errorText(e) }) },
    )
    return () => {
      gone = true
      if (url) URL.revokeObjectURL(url)
    }
  }, [asset])
  return state?.id === asset ? state : null
}

function Assets({ projectId, owner, onDeleted }: { projectId: string; owner: boolean; onDeleted: () => void }) {
  const { ask, say, fail } = useFeedback()
  const list = useLoad(() => api.assets(projectId), [projectId])
  const detect = useDetect()
  const remove = async (a: Asset) => {
    if (!await ask({ title: 'Datei löschen?', action: 'Löschen', danger: true, text: <><p><strong>{a.name}</strong> wird endgültig gelöscht. Gezeichnete Wände bleiben erhalten.</p><p>Dabei enden <strong>alle Freigabelinks dieses Projekts</strong>. Bei Bedarf erstellen Sie danach neue.</p></> })) return
    try {
      say(`Datei gelöscht${endedText(await api.deleteAsset(a.id))}`)
      onDeleted()
    } catch (e) { fail(e) }
    list.reload()
  }
  return (
    <section className="card">
      <div className="card-head"><h2>Pläne und Fotos</h2>
        <div className="row"><UploadButton projectId={projectId} kind="floorplan" onDone={list.reload}>Grundriss hochladen</UploadButton>
          <UploadButton projectId={projectId} kind="photo" onDone={list.reload}>Foto hochladen</UploadButton></div>
      </div>
      <Loaded from={list}>
        {(assets) => assets.length ? (
          <ul className="gallery">{assets.map((a) => <AssetTile key={a.id} asset={a} owner={owner} remove={() => remove(a)} detect={detect && canDetect(a) ? () => detect(a) : undefined}
            download={() => api.original(a.id).then((f) => save(f, a.name), fail)} />)}</ul>
        ) : <p className="muted">Laden Sie einen Grundriss als Bild oder PDF hoch, um ihn nachzuzeichnen. Vorhandene Metadaten wie Aufnahmeorte entfernt der Server.</p>}
      </Loaded>
    </section>
  )
}

function AssetTile({ asset: a, owner, remove, download, detect }: { asset: Asset; owner: boolean; remove: () => void; download: () => void; detect?: (() => void) | undefined }) {
  const image = useAssetImage(a.status === 'ready' ? a.id : null)
  return (
    <li className="with-menu">
      <div className="thumb">
        {a.status === 'ready' ? image ? 'url' in image ? <img src={image.url} alt={`Vorschau ${a.name}`} /> : <small>{image.error}</small> : <Loading />
          : <Notice tone={a.status === 'rejected' ? 'error' : 'info'}>{a.status === 'rejected' ? a.reason ?? 'Abgelehnt' : 'Upload nicht abgeschlossen'}</Notice>}
      </div>
      <div className="caption"><span title={a.name}>{a.name}</span><Badge>{a.kind === 'floorplan' ? 'Grundriss' : 'Foto'}</Badge><small>{date(a.createdAt)}</small>
        {detect && <Button icon="spark" onClick={detect} aria-label={`Wände in ${a.name} erkennen`}>Wände erkennen</Button>}</div>
      {owner && <Menu label={`${a.name} verwalten`}>{(close) => (
        <>
          {a.status === 'ready' && <Button look="quiet" icon="download" onClick={() => (close(), download())}>Original herunterladen</Button>}
          <Button look="quiet" icon="trash" onClick={() => (close(), remove())}>Löschen</Button>
        </>
      )}</Menu>}
    </li>
  )
}
