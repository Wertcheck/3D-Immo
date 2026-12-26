import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { api, ApiError } from '../api/client'
import { date } from '../model/labels'
import { Badge, Button, Empty, Loaded, Loading, Segmented, useLoad } from '../ui/kit'
import { Icon } from '../ui/icons'

const ModelViewer = lazy(() => import('../scene/ModelViewer'))

/** Öffentliche Ansicht eines Freigabelinks, ohne Anmeldung. */
export default function Shared({ token }: { token: string }) {
  const load = useLoad(() => api.shared(token), [token])
  const [open, setOpen] = useState<string | null>(null)
  useEffect(() => void (document.title = `${load.data?.name ?? 'Freigabe'} | 3D-Immo`), [load.data])
  if (load.error instanceof ApiError && [401, 403, 404, 410].includes(load.error.status))
    return <main className="page"><Empty icon="lock" title="Dieser Link ist nicht mehr gültig">Er ist abgelaufen, wurde beendet oder unvollständig kopiert. Bitten Sie die Person, die ihn geschickt hat, um einen neuen.</Empty></main>
  return (
    <Loaded from={load}>
      {(view) => {
        const item = view.items.find((i) => i.id === open) ?? view.items[0]
        return (
          <div className="shared">
            <header className="topbar"><span className="brand"><Icon name="house" size={24} /><span>{view.name}</span></span><Badge>Gültig bis {date(view.expiresAt)}</Badge></header>
            {view.items.length > 1 && <Segmented label="Inhalt" className="scroll" value={item!.id} onChange={setOpen}
              options={view.items.map((i) => [i.id, i.title || (i.kind === 'plan_svg' ? 'Grundriss' : '3D-Modell'), i.kind === 'plan_svg' ? 'wall' : 'box'] as const)} />}
            <main>{item ? <SharedItem key={item.id} token={token} item={item} /> : <Empty icon="info" title="Diese Freigabe ist leer" />}</main>
            <footer><small>Unverbindliche Darstellung, kein Aufmaß.</small></footer>
          </div>
        )
      }}
    </Loaded>
  )
}

function SharedItem({ token, item }: { token: string; item: { id: string; kind: string; title: string } }) {
  const load = useLoad(() => api.sharedObject(token, item.id), [token, item.id])
  return <Loaded from={load}>{(file) => item.kind === 'plan_svg' ? <Plan file={file} title={item.title} />
    : <Suspense fallback={<Loading text="3D-Ansicht wird vorbereitet …" />}><ModelViewer file={file} title={item.title} /></Suspense>}</Loaded>
}

/** Als Bild eingebunden kann ein SVG weder Skripte ausführen noch etwas nachladen. */
function Plan({ file, title }: { file: Blob; title: string }) {
  const [url, setUrl] = useState<string>()
  const [large, setLarge] = useState(false)
  const frame = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const f = frame.current
    if (f && large) f.scrollTo((f.scrollWidth - f.clientWidth) / 2, (f.scrollHeight - f.clientHeight) / 2)
  }, [large])
  useEffect(() => {
    const next = URL.createObjectURL(new Blob([file], { type: 'image/svg+xml' }))
    setUrl(next)
    return () => URL.revokeObjectURL(next)
  }, [file])
  return (
    <>
      <div ref={frame} className={`plan-image${large ? ' large' : ''}`} tabIndex={large ? 0 : undefined}>{url && <img src={url} alt={title || 'Grundriss'} />}</div>
      <Button className="plan-zoom" icon={large ? 'zoomOut' : 'plus'} onClick={() => setLarge(!large)}>{large ? 'Ganzer Plan' : 'Vergrößern'}</Button>
    </>
  )
}
