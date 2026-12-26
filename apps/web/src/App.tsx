import { Component, createContext, lazy, Suspense, use, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react'
import { api, type Me } from './api/client'
import { auth } from './auth/session'
import { Button, Empty, FeedbackProvider, Loaded, Loading, Menu, Segmented, useFeedback, useLoad } from './ui/kit'
import { Icon } from './ui/icons'
import { useRoute } from './ui/route'
import { unsaved } from './ui/saving'
import { getTheme, setTheme } from './ui/theme'
import { Home, OrganizationPage } from './views/Organizations'
import { ProjectPage } from './views/Project'
import { SignIn } from './views/SignIn'

const BuildingPage = lazy(() => import('./views/Building'))
const DetectPage = lazy(() => import('./views/Detect'))
const SharedPage = lazy(() => import('./views/Shared'))

interface MeState { me: Me; reload: () => void }
const MeContext = createContext<MeState | null>(null)
export const useMe = () => useContext(MeContext)!

export const useSession = () => useSyncExternalStore(auth.subscribe, auth.get)

export function App() {
  const route = useRoute()
  return (
    // Meldungen und Rückfragen überdauern den Seitenwechsel
    <FeedbackProvider>
      <Crash key={route[0]}>
        <Suspense fallback={<Loading />}>
          {route[0] === 's' ? <SharedPage token={route[1] ?? ''} /> : <Private route={route} />}
        </Suspense>
      </Crash>
    </FeedbackProvider>
  )
}

let restored: Promise<unknown> | undefined

function Private({ route }: { route: string[] }) {
  // eine bestehende Sitzung einmal je Seitenaufruf wieder aufnehmen
  use((restored ??= auth.refresh().catch(() => null)))
  const session = useSession()
  // die Seite lädt gleich neu
  if (auth.ended.aborted) return <Loading />
  return session ? <SignedIn route={route} /> : <SignIn />
}

function SignedIn({ route }: { route: string[] }) {
  const me = useLoad(() => api.me(), [])
  const [page, id, tab, item, task] = route
  useEffect(() => void window.scrollTo(0, 0), [page, id, item])
  return (
    <Loaded from={me} page>
      {(data) => (
        <MeContext value={{ me: data, reload: me.reload }}>
          {page === 'b' && id ? <BuildingPage key={id} id={id} mode={tab} wanted={item} task={task} /> : (
            <>
              <TopBar />
              <main className="page">
                {page === 'o' && id ? <OrganizationPage key={id} id={id} />
                  : page === 'p' && id && tab === 'erkennen' && item ? <DetectPage key={item} projectId={id} assetId={item} />
                  : page === 'p' && id ? <ProjectPage key={id} id={id} />
                    : page ? <Empty icon="info" title="Diese Seite gibt es nicht" action={<a className="button" href="#/">Zur Übersicht</a>} />
                      : <Home />}
              </main>
            </>
          )}
        </MeContext>
      )}
    </Loaded>
  )
}

export const TopBar = () => (
  <header className="topbar">
    <a href="#/" className="brand"><Icon name="house" size={24} /><span>3D-Immo</span></a>
    <AccountMenu />
  </header>
)

export function AccountMenu() {
  const { me } = useMe()
  const session = useSession()
  const { ask, fail, say } = useFeedback()
  const signOut = async () => {
    if (unsaved() && !await ask({ title: 'Trotzdem abmelden?', action: 'Abmelden', danger: true, text: 'Es wird noch etwas gespeichert oder hochgeladen. Wenn Sie sich jetzt abmelden, geht es verloren.' })) return
    await auth.signOut().catch(() => fail(new Error('Abmelden braucht eine Verbindung zum Server. Sie sind noch angemeldet. Bitte erneut versuchen.')))
  }
  const [theme, choose] = useState(getTheme)
  return (
    <Menu label="Konto und Darstellung" icon="user">
      {() => (
        <>
          <div className="menu-head"><strong>{session?.name}</strong>
            <Button icon="copy" look="quiet" onClick={() => void navigator.clipboard.writeText(me.userId).then(() => say('Nutzerkennung kopiert'), () => say(`Ihre Nutzerkennung: ${me.userId}`))}>Nutzerkennung kopieren</Button>
          </div>
          <div className="menu-head"><span id="theme">Darstellung</span>
            <Segmented label="Darstellung" value={theme} options={[['system', 'Automatisch'], ['light', 'Hell'], ['dark', 'Dunkel']]}
              onChange={(t) => (setTheme(t), choose(t))} />
          </div>
          <Button look="quiet" onClick={() => void signOut()}>Abmelden</Button>
        </>
      )}
    </Menu>
  )
}

class Crash extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false }
  static getDerivedStateFromError = () => ({ failed: true })
  override render() {
    return this.state.failed
      ? <main className="page"><Empty icon="warn" title="Diese Ansicht konnte nicht angezeigt werden" action={<Button look="primary" onClick={() => location.reload()}>Neu laden</Button>}>
          Gespeicherte Änderungen sind nicht verloren.
        </Empty></main>
      : this.props.children
  }
}
