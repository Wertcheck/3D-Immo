import { useState } from 'react'
import { useMe } from '../App'
import { api, type Member, type Organization, type Role } from '../api/client'
import { Badge, Button, Empty, FormDialog, Loaded, Menu, NameDialog, Notice, PageTitle, save, Select, TextField, useFeedback, useLoad } from '../ui/kit'
import { Icon } from '../ui/icons'
import { go } from '../ui/route'

export const ROLE: Record<Role, string> = { owner: 'Verwaltung', editor: 'Bearbeitung', viewer: 'Nur Freigaben' }

export function Home() {
  const { me, reload } = useMe()
  const [creating, setCreating] = useState(false)
  return (
    <>
      <div className="page-head"><PageTitle>Übersicht</PageTitle>
        {me.organizations.length > 0 && <Button icon="plus" onClick={() => setCreating(true)}>Neue Organisation</Button>}
      </div>
      {me.organizations.length === 0 ? (
        <Empty icon="house" title="Willkommen!" action={<Button look="primary" icon="plus" onClick={() => setCreating(true)}>Organisation anlegen</Button>}>
          Legen Sie eine Organisation an, zum Beispiel für Ihr Büro oder Ihren Haushalt. Darin sammeln Sie Projekte und laden andere ein.
          Wenn Sie zu einer bestehenden Organisation gehören sollen, geben Sie deren Verwaltung Ihre Nutzerkennung (oben rechts im Kontomenü).
        </Empty>
      ) : <div className="stack">{me.organizations.map((o) => <OrganizationCard key={o.id} organization={o} />)}</div>}
      {creating && <NameDialog title="Neue Organisation" action="Anlegen" placeholder="z. B. Büro Lindenhof" onClose={() => setCreating(false)}
        onSubmit={async (name) => { const o = await api.createOrganization(name); reload(); go(`/o/${o.id}`) }} />}
    </>
  )
}

function OrganizationCard({ organization: o }: { organization: Organization }) {
  return (
    <section className="card">
      <div className="card-head"><h2><a href={`#/o/${o.id}`}>{o.name}</a></h2><Badge>{ROLE[o.role]}</Badge></div>
      {o.role === 'viewer' ? <ViewerNotice /> : <Projects organization={o} />}
    </section>
  )
}
const ViewerNotice = () => <Notice>Mit Ihrer Rolle sehen Sie Inhalte nur über Freigabelinks, die Ihnen jemand schickt.</Notice>

function Projects({ organization }: { organization: Organization }) {
  const list = useLoad(() => api.projects(organization.id), [organization.id])
  const [creating, setCreating] = useState(false)
  return (
    <Loaded from={list}>
      {(projects) => (
        <>
          <ul className="tiles">
            {projects.map((p) => (
              <li key={p.id}><a className="tile" href={`#/p/${p.id}`}><Icon name="folder" /><span>{p.name}</span></a></li>
            ))}
            <li><button type="button" className="tile add" onClick={() => setCreating(true)}><Icon name="plus" /><span>{projects.length ? 'Neues Projekt' : 'Erstes Projekt anlegen'}</span></button></li>
          </ul>
          {creating && <NameDialog title="Neues Projekt" action="Anlegen" placeholder="z. B. Wohnung Gartenstraße 12" onClose={() => setCreating(false)}
            onSubmit={async (name) => go(`/p/${(await api.createProject(organization.id, name)).id}`)} />}
        </>
      )}
    </Loaded>
  )
}

/** Rechte je Rolle in einem Satz. */
const MAY: Record<Role, string> = { owner: 'Darf alles, auch löschen und Mitglieder verwalten.', editor: 'Darf Projekte bearbeiten, einrichten und freigeben.', viewer: 'Sieht nur Inhalte aus Freigabelinks.' }

export function OrganizationPage({ id }: { id: string }) {
  const { reload } = useMe()
  const { ask, say, fail } = useFeedback()
  const load = useLoad(() => api.organization(id), [id])
  const [busy, setBusy] = useState(false)
  const download = async () => {
    setBusy(true)
    try {
      save(await api.exportOrganization(id), `immo-export-${new Date().toISOString().slice(0, 10)}.zip`)
      say('Datenexport heruntergeladen')
    } catch (e) { fail(e) }
    setBusy(false)
  }
  const remove = async (o: Organization) => {
    if (!await ask({
      title: 'Organisation löschen?', action: 'Endgültig löschen', danger: true, typed: o.name,
      text: <p>Alle Projekte, Gebäude, Dateien, Varianten und Freigaben von <strong>{o.name}</strong> werden für alle Mitglieder gelöscht. Das lässt sich nicht rückgängig machen. Laden Sie vorher bei Bedarf den Datenexport herunter.</p>,
    })) return
    try {
      await api.deleteOrganization(o.id)
      say('Organisation gelöscht')
      reload()
      go('/')
    } catch (e) { fail(e) }
  }
  return (
    <Loaded from={load} page>
      {(o) => (
        <>
          <nav className="crumbs" aria-label="Pfad"><a href="#/">Übersicht</a></nav>
          <div className="page-head"><PageTitle>{o.name}</PageTitle><Badge>{ROLE[o.role]}</Badge></div>
          {o.role === 'viewer' ? <ViewerNotice /> : (
            <section className="card"><h2>Projekte</h2><Projects organization={o} /></section>
          )}
          {o.role === 'owner' && (
            <>
              <Members organizationId={o.id} onOwn={() => (reload(), load.reload())} />
              <section className="card"><h2>Daten</h2>
                <p>Der Export enthält alle Projekte, Gebäude mit Verlauf und Dateien als ZIP.</p>
                <div className="row">
                  <Button icon="download" busy={busy} onClick={download}>Datenexport herunterladen</Button>
                  <Button icon="trash" look="danger" onClick={() => remove(o)}>Organisation löschen</Button>
                </div>
              </section>
            </>
          )}
        </>
      )}
    </Loaded>
  )
}

const ROLES = Object.entries(ROLE) as [Role, string][]

/** `onOwn`: Die eigene Rolle hat sich geändert, also auch, was diese Seite zeigen darf. */
function Members({ organizationId, onOwn }: { organizationId: string; onOwn: () => void }) {
  const { me } = useMe()
  const { ask, say, fail } = useFeedback()
  const list = useLoad(() => api.members(organizationId), [organizationId])
  const [adding, setAdding] = useState(false)
  const act = async (work: () => Promise<unknown>, done: string) => {
    try {
      await work()
      say(done)
      return true
    } catch (e) {
      fail(e)
      list.reload()
      return false
    }
  }
  const change = async (m: Member, role: Role) => {
    const own = m.userId === me.userId
    if (own && !await ask({ title: 'Eigene Rolle ändern?', action: 'Rolle ändern', danger: true, text: `Sie bekommen die Rolle „${ROLE[role]}“ und verlieren die Verwaltung dieser Organisation. ${MAY[role]} Zurückgeben kann Ihnen die Verwaltung nur ein anderes Mitglied mit dieser Rolle.` })) return
    if (!await act(() => api.setMember(organizationId, m.userId, role), 'Rolle geändert')) return
    if (own) onOwn()
    else list.reload()
  }
  const remove = async (m: Member) => {
    const own = m.userId === me.userId
    if (!await ask({ title: own ? 'Organisation verlassen?' : 'Mitglied entfernen?', action: own ? 'Verlassen' : 'Entfernen', danger: true, text: own ? 'Sie verlieren sofort den Zugriff auf alle Projekte.' : 'Die Person verliert sofort den Zugriff auf alle Projekte.' })) return
    if (!await act(() => api.removeMember(organizationId, m.userId), own ? 'Sie haben die Organisation verlassen' : 'Mitglied entfernt')) return
    if (own) (onOwn(), go('/'))
    else list.reload()
  }
  return (
    <section className="card">
      <div className="card-head"><h2>Mitglieder</h2><Button icon="plus" onClick={() => setAdding(true)}>Mitglied hinzufügen</Button></div>
      <Loaded from={list}>
        {(members) => (
          <ul className="rows">
            {members.map((m) => (
              <li key={m.userId}>
                <Icon name="user" />
                <span className="grow">{m.userId === me.userId ? 'Sie' : <code title={m.userId}>{m.userId}</code>}</span>
                <select aria-label={`Rolle von ${m.userId === me.userId ? 'Ihnen' : m.userId}`} value={m.role}
                  onChange={(e) => void change(m, e.target.value as Role)}>
                  {ROLES.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
                </select>
                <Menu label="Weitere Aktionen">{(close) => <Button look="quiet" icon="trash" onClick={() => (close(), remove(m))}>{m.userId === me.userId ? 'Organisation verlassen' : 'Entfernen'}</Button>}</Menu>
              </li>
            ))}
          </ul>
        )}
      </Loaded>
      {adding && <AddMember close={() => setAdding(false)} add={async (user, role) => {
        await api.setMember(organizationId, user, role)
        say('Mitglied hinzugefügt')
        list.reload()
      }} />}
    </section>
  )
}

function AddMember({ close, add }: { close: () => void; add: (user: string, role: Role) => Promise<void> }) {
  const [user, setUser] = useState('')
  const [role, setRole] = useState<Role>('editor')
  return (
    <FormDialog title="Mitglied hinzufügen" action="Hinzufügen" onClose={close} onSubmit={() => {
      if (!/^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(user.trim())) throw new Error('Das ist keine gültige Nutzerkennung.')
      return add(user.trim().toLowerCase(), role)
    }}>
      <TextField label="Nutzerkennung" hint="Die Person findet sie nach der Anmeldung oben rechts im Kontomenü." required autoComplete="off" value={user} onChange={(e) => setUser(e.target.value)} />
      <Select label="Rolle" value={role} options={ROLES} onChange={(e) => setRole(e.target.value as Role)}
        hint={MAY[role]} />
    </FormDialog>
  )
}
