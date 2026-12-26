/** Einzige Stelle, die Routen und Formen der API kennt (`work/items/P4-001-ableitungen/contract.md`). */
import { auth } from '../auth/session'
import { tracked } from '../ui/saving'
import type { Building, Conflict, ModelOp, OpeningKind } from '../model/types'
import type { Catalog, DesignProposal, InteriorOp, VariantState, Wishes } from './interior'

export type Role = 'owner' | 'editor' | 'viewer'
export interface Organization { id: string; name: string; role: Role }
export interface Me { userId: string; organizations: Organization[] }
export interface Member { userId: string; role: Role }
export interface Project { id: string; organizationId: string; name: string }
export interface BuildingSummary { id: string; projectId: string; name: string; revision: string }
export type BuildingState = BuildingSummary & { model: Building }
export interface Asset {
  id: string; projectId: string; kind: 'floorplan' | 'photo'; name: string; contentType: string; size: number
  status: 'pending' | 'ready' | 'rejected'; reason: string | null
  info: { width: number; height: number; unit: 'px' | 'pt'; orientation: number; pages: number; previewWidth: number; previewHeight: number } | null
  createdAt: string
}
export interface VariantSummary { id: string; name: string; buildingId: string; revision: number; buildingRevisionId: string }
/** `author` ist `assistant` bei übernommenen Vorschlägen, `restoredFrom` die Revision, deren Stand zurückgeholt wurde. */
export interface VariantRevision { revision: number; author: 'user' | 'assistant'; restoredFrom: number | null; createdBy: string; createdAt: string }
export type ShareKind = 'plan_svg' | 'model_glb'
export interface ShareItemIn { kind: ShareKind; buildingId: string; levelId?: string; variantId?: string; title?: string }
export interface Share { id: string; name: string; expiresAt: string; createdAt: string; items: { id: string; kind: ShareKind; title: string }[] }
export interface SharedView { name: string; expiresAt: string; items: { id: string; kind: ShareKind; title: string }[] }
/** Erkannte Geometrie zur Anzeige in Koordinaten von `Asset.info`: Ursprung oben links, y nach unten. */
export interface AnalysisResult {
  unit: 'px' | 'pt'; width: number; height: number
  walls: { a: Pair; b: Pair; thickness: number; confidence: number }[]
  openings: { kind: OpeningKind; a: Pair; b: Pair; confidence: number }[]
  rooms: Pair[][]
  scaleHints: { ratio: number }[]
  /** Hinweise des Verfahrens, ohne Texte aus dem Plan. */
  warnings: string[]
}
type Pair = [x: number, y: number]
export interface Analysis {
  id: string; assetId: string; status: 'queued' | 'running' | 'done' | 'failed'; method: string; reason: string | null
  result: AnalysisResult | null; createdAt: string; finishedAt: string | null
  /** Daraus angelegte Etagen, auch inzwischen gelöschte; fehlt bei älteren Servern. */
  appliedLevelIds?: string[]
}
/** Knoten und Wände kommen immer mit. */
export interface Include { openings: boolean; rooms: boolean }
/** Auf `levelId` könnte etwas wieder da sein, das auf `deletedLevelId` gelöscht wurde; `candidates` sind mögliche Fundstellen. */
export interface Hint { id: string; levelId: string; deletionId: string; elementType: string; deletedLevelId: string; candidates: string[]; createdAt: string }
export type Unchecked = { deletionId: string; elementType: string; levelId: string | null }[]
export interface Applied { building: BuildingState; levelId: string; conflictIds: string[]; rejected: unknown[]
  /** Früher Gelöschtes, das sich nicht abgleichen liess; fehlt bei älteren Servern. */
  uncheckedDeletions?: Unchecked
}
interface Page<T> { items: T[]; nextCursor: string | null }

export class ApiError extends Error {
  constructor(
    readonly status: number, message: string, readonly detail = '',
    readonly extra: { currentRevision?: string | number; violations?: unknown[]; code?: string; errors?: unknown[]; shareId?: string } = {},
  ) {
    super(message)
  }
}

/** Kennt der Server diese Route noch nicht? Fehlende Inhalte melden dagegen "Nicht gefunden". */
export const unknownRoute = (e: unknown) => e instanceof ApiError && (e.status === 405 || (e.status === 404 && e.detail === 'Not Found'))
const notYet = (what: string) => (e: unknown): never => {
  throw unknownRoute(e) ? new Error(`${what} geht auf diesem Server noch nicht.`) : e
}

const BASE = '/v1'
const wait = (ms: number) => new Promise((done) => setTimeout(done, ms))

interface Options { method?: string; body?: unknown; share?: string; signal?: AbortSignal; key?: string }

/** Der Server lässt je Nutzer vier Anfragen zugleich zu; Galerien und Ansichten würden das sonst überschreiten. */
const waiting: (() => void)[] = []
let running = 0
const send = (path: string, options?: Options) => (options?.method && options.method !== 'GET' ? tracked(limited(path, options)) : limited(path, options))
async function limited(path: string, options?: Options): Promise<Response> {
  if (running >= 3) await new Promise<void>((go) => waiting.push(go))
  else running++
  try {
    return await attempt(path, options)
  } finally {
    const next = waiting.shift()
    if (next) next()
    else running--
  }
}

async function attempt(path: string, { method = 'GET', body, share, signal, key }: Options = {}): Promise<Response> {
  for (let turn = 0; ; turn++) {
    const headers: Record<string, string> = {}
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    if (key) headers['Idempotency-Key'] = key
    if (share) headers['X-Share-Token'] = share
    else {
      const token = await auth.token()
      if (token) headers.Authorization = `Bearer ${token}`
    }
    let response: Response
    try {
      response = await fetch(BASE + path, {
        method, headers, signal: share ? signal ?? null : signal ? AbortSignal.any([signal, auth.ended]) : auth.ended, credentials: 'omit', referrerPolicy: 'no-referrer',
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      })
    } catch (error) {
      if (signal?.aborted || auth.ended.aborted) throw error
      throw new ApiError(0, 'Keine Verbindung zum Server. Bitte Internetverbindung prüfen und erneut versuchen.')
    }
    if (response.ok) return response
    if (response.status === 401 && !share && turn === 0 && (await auth.refresh())) continue
    // 429 weist ab, bevor etwas geschieht: erneut senden ist gefahrlos
    if (response.status === 429 && turn < 3) {
      const seconds = Number(response.headers.get('Retry-After')) || turn + 1
      if (seconds <= 5) {
        await wait(seconds * 1000)
        continue
      }
    }
    throw await problem(response)
  }
}

async function problem(response: Response): Promise<ApiError> {
  const body = (await response.json().catch(() => ({}))) as { detail?: unknown } & ApiError['extra']
  const detail = typeof body.detail === 'string' ? body.detail : ''
  return new ApiError(response.status, CODES[body.code ?? ''] ?? explain(response.status, detail), detail, body)
}

const CODES: Record<string, string> = {
  stale_building: 'Der Grundriss hat sich geändert. Bitte die Variante unter „Einrichten“ zuerst anpassen.',
  not_calibrated: 'Das geht erst, wenn der Maßstab aller Etagen festgelegt ist.',
}

function explain(status: number, detail: string): string {
  switch (status) {
    case 401: return 'Die Anmeldung ist abgelaufen. Bitte erneut anmelden.'
    case 403: return detail.includes('Kontingent')
      ? 'Das Kontingent ist ausgeschöpft. Bitte nicht mehr Benötigtes löschen.'
      : 'Dafür fehlt Ihnen die Berechtigung.'
    case 404: return 'Nicht gefunden. Vielleicht wurde der Inhalt gelöscht oder Sie haben keinen Zugriff.'
    case 409: return detail.includes('Owner') ? 'Die Organisation braucht mindestens eine Person mit der Rolle „Verwaltung“. Geben Sie diese Rolle zuerst jemand anderem.'
      : detail.startsWith('Veraltet')
      ? 'In der Zwischenzeit wurde etwas geändert. Der neueste Stand ist geladen, bitte die Änderung noch einmal ausführen.'
      : detail || 'Das passt nicht zum aktuellen Stand.'
    case 413: return 'Die Datei oder Anfrage ist zu groß.'
    case 422: return detail.startsWith('Ungültige') ? 'Damit kann der Server nichts anfangen. Bitte die Eingabe prüfen.' : detail.replace(/^(Operation a|A)bgewiesen: /, '') || 'Die Eingabe ist nicht gültig.'
    case 429: return 'Zu viele Anfragen auf einmal. Bitte kurz warten und erneut versuchen.'
    case 503: return 'Der Server ist gerade ausgelastet. Bitte in einem Moment erneut versuchen.'
    default: return `Es ist ein Fehler aufgetreten (${status}). Bitte erneut versuchen.`
  }
}

const json = async <T>(path: string, options?: Options) => (await send(path, options)).json() as Promise<T>
const post = <T>(path: string, body: unknown) => json<T>(path, { method: 'POST', body })

/** Schlüssel der Anlagen, deren Ausgang offen ist (Verbindung weg, Serverfehler). */
const unclear = new Map<string, string>()
/** Legt etwas an. Ging nur die Antwort verloren, liefert derselbe Versuch das schon Angelegte statt eines zweiten. */
async function create<T>(path: string, body: unknown): Promise<T> {
  const what = path + JSON.stringify(body)
  const key = unclear.get(what) ?? crypto.randomUUID()
  unclear.set(what, key)
  try {
    const made = await json<T>(path, { method: 'POST', body, key })
    unclear.delete(what)
    return made
  } catch (e) {
    if (e instanceof ApiError && e.status >= 400 && e.status < 500 && e.status !== 401 && e.status !== 429) unclear.delete(what)
    // inzwischen wieder gelöscht: neu anlegen
    if (e instanceof ApiError && e.extra.code === 'idempotency_target_deleted') return create(path, body)
    throw e
  }
}
/** Löscht und nennt die Zahl der dadurch beendeten Freigabelinks. */
const drop = async (path: string) => Number((await send(path, { method: 'DELETE' })).headers.get('X-Ended-Shares')) || 0
const blob = async (path: string, options?: Options) => (await send(path, options)).blob()

async function all<T>(path: string): Promise<T[]> {
  const items: T[] = []
  let cursor: string | null = null
  do {
    const query: string = `${path.includes('?') ? '&' : '?'}limit=100${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`
    const page: Page<T> = await json<Page<T>>(path + query)
    items.push(...page.items)
    cursor = page.nextCursor
  } while (cursor)
  return items
}

/** Der Server rechnet je Nutzer nur eine Modelländerung zugleich: nacheinander senden. */
let chain: Promise<unknown> = Promise.resolve()
function queued<T>(work: () => Promise<T>): Promise<T> {
  const next = chain.then(work, work)
  chain = next.catch(() => undefined)
  return next
}

/** Attributnamen heissen im Modell-JSON camelCase, als `field` einer Operation aber snake_case. */
const wire = (op: ModelOp): ModelOp => (op.op === 'SetAttribute' ? { ...op, field: op.field.replace(/[A-Z]/g, (c) => `_${c.toLowerCase()}`) } : op)

const hex = (data: ArrayBuffer) => [...new Uint8Array(data)].map((b) => b.toString(16).padStart(2, '0')).join('')

async function upload(projectId: string, file: File, kind: Asset['kind'], step: (text: string) => void): Promise<Asset> {
  step('Datei wird vorbereitet …')
  const data = await file.arrayBuffer()
  const sha256 = hex(await crypto.subtle.digest('SHA-256', data))
  const created = await create<{ asset: Asset; uploadUrl: string }>(`/projects/${projectId}/assets`, {
    kind, contentType: file.type, size: file.size, sha256, name: file.name,
  })
  step('Datei wird hochgeladen …')
  const url = new URL(created.uploadUrl, location.origin)
  // Uploads über die API laufen über denselben Ursprung wie alles andere
  const target = url.pathname.startsWith(`${BASE}/`) ? url.pathname + url.search : url.href
  const response = await fetch(target, {
    method: 'PUT', headers: { 'Content-Type': file.type }, body: data, signal: auth.ended, credentials: 'omit', referrerPolicy: 'no-referrer',
  }).catch(() => null)
  if (!response?.ok) throw response ? await problem(response) : new ApiError(0, 'Der Upload wurde unterbrochen. Bitte erneut versuchen.')
  step('Datei wird geprüft …')
  return post<Asset>(`/assets/${created.asset.id}/complete`, {})
}

export const api = {
  me: () => json<Me>('/me'),
  createOrganization: (name: string) => post<Organization>('/organizations', { name }),
  organization: (id: string) => json<Organization>(`/organizations/${id}`),
  deleteOrganization: (id: string) => drop(`/organizations/${id}`),
  exportOrganization: (id: string) => blob(`/organizations/${id}/export`),
  members: (id: string) => all<Member>(`/organizations/${id}/members`),
  setMember: (id: string, userId: string, role: Role) =>
    json<Member>(`/organizations/${id}/members/${userId}`, { method: 'PUT', body: { role } }),
  removeMember: (id: string, userId: string) => drop(`/organizations/${id}/members/${userId}`),

  projects: (organizationId: string) => all<Project>(`/organizations/${organizationId}/projects`),
  createProject: (organizationId: string, name: string) => create<Project>(`/organizations/${organizationId}/projects`, { name }),
  project: (id: string) => json<Project>(`/projects/${id}`),
  renameProject: (id: string, name: string) => json<Project>(`/projects/${id}`, { method: 'PATCH', body: { name } }),
  deleteProject: (id: string) => drop(`/projects/${id}`),

  buildings: (projectId: string) => all<BuildingSummary>(`/projects/${projectId}/buildings`),
  createBuilding: (projectId: string, name: string) => create<BuildingState>(`/projects/${projectId}/buildings`, { name }),
  building: (id: string) => json<BuildingState>(`/buildings/${id}`),
  deleteBuilding: (id: string) => drop(`/buildings/${id}`),
  operate: (id: string, baseRevision: string, operations: ModelOp[]) =>
    queued(() => post<BuildingState & { uncheckedDeletions?: Unchecked }>(`/buildings/${id}/operations`, { baseRevision, operations: operations.map(wire) })),
  restore: (id: string, baseRevision: string, revisionId: string) =>
    queued(() => post<BuildingState>(`/buildings/${id}/restore`, { baseRevision, revisionId })),
  revision: (id: string, revisionId: string) => json<{ id: string; parentId: string | null }>(`/buildings/${id}/revisions/${revisionId}`),
  conflicts: (id: string) => all<{ id: string; status: string; conflict: Conflict }>(`/buildings/${id}/conflicts?status=open`),

  /** Offene Hinweise zu früher Gelöschtem; ältere Server führen keine. */
  hints: (id: string) => all<Hint>(`/buildings/${id}/hints`).catch((e) => {
    if (unknownRoute(e)) return [] as Hint[]
    throw e
  }),
  dismissHint: (id: string, hintId: string) => drop(`/buildings/${id}/hints/${hintId}`),

  assets: (projectId: string) => all<Asset>(`/projects/${projectId}/assets`),
  deleteAsset: (id: string) => drop(`/assets/${id}`),
  preview: (id: string) => blob(`/assets/${id}/preview`),
  original: (id: string) => blob(`/assets/${id}/original`),
  upload: (projectId: string, file: File, kind: Asset['kind'], step: (text: string) => void) => tracked(upload(projectId, file, kind, step)),

  /** Fehlt die Route (ältere API), gilt alles als abgeschaltet. */
  features: () => json<{ floorplanProposals?: boolean }>('/features').catch((e) => {
    if (e instanceof ApiError && e.status === 404) return {} as { floorplanProposals?: boolean }
    throw e
  }),
  /** Startet eine Erkennung oder liefert die laufende oder fertige. */
  analyze: (assetId: string) => post<Analysis>(`/assets/${assetId}/analyses`, {}),
  analyses: (assetId: string) => all<Analysis>(`/assets/${assetId}/analyses`),
  analysis: (id: string, signal?: AbortSignal) => json<Analysis>(`/analyses/${id}`, signal ? { signal } : {}),
  /** Bricht eine laufende Analyse ab oder verwirft ihr Ergebnis; übernommene Etagen bleiben. */
  deleteAnalysis: (id: string) => drop(`/analyses/${id}`).catch(notYet('Abbrechen')),
  applyAnalysis: (id: string, buildingId: string, baseRevision: string, include?: Include) =>
    queued(() => post<Applied>(`/analyses/${id}/apply`, { buildingId, baseRevision, ...(include ? { include } : {}) })),

  planFile: (id: string, levelId: string, type: 'svg' | 'pdf') => blob(`/buildings/${id}/levels/${levelId}/plan.${type}`),
  modelFile: (id: string, variantId?: string) => blob(`/buildings/${id}/model.glb${variantId ? `?variant=${encodeURIComponent(variantId)}` : ''}`),

  catalog: () => json<Catalog>('/catalog'),
  variants: (buildingId: string) => all<VariantSummary>(`/buildings/${buildingId}/variants`),
  createVariant: (buildingId: string, name: string) => create<{ id: string }>(`/buildings/${buildingId}/variants`, { name }),
  duplicateVariant: (id: string, name: string) => post<{ id: string }>(`/variants/${id}/duplicate`, { name }),
  deleteVariant: (id: string) => drop(`/variants/${id}`),
  variant: (id: string) => json<VariantState>(`/variants/${id}`),
  furnish: (id: string, baseRevision: number, operations: InteriorOp[], assistantProposal = false) =>
    queued(() => post<VariantState>(`/variants/${id}/operations`, { baseRevision, operations, ...(assistantProposal ? { assistantProposal } : {}) })),
  renameVariant: (id: string, name: string) => json<VariantSummary>(`/variants/${id}`, { method: 'PATCH', body: { name } }).catch(notYet('Umbenennen')),
  /** Höchstens 50 Stände bis `revision`, neueste zuerst; null, wenn der Server noch keinen Verlauf führt. */
  variantHistory: (id: string, revision: number) => json<Page<VariantRevision>>(`/variants/${id}/revisions?limit=50&cursor=${Math.max(-1, revision - 50)}`).then((p) => p.items.filter((r) => r.revision <= revision).reverse(), (e) => {
    if (unknownRoute(e)) return null
    throw e
  }),
  /** Nimmt die letzte Änderung zurück; ein zweites Mal hebt das wieder auf. */
  undoVariant: (id: string, baseRevision: number) => queued(() => post<VariantState>(`/variants/${id}/undo`, { baseRevision })).catch(notYet('Rückgängig nach dem Neuladen')),
  restoreVariant: (id: string, baseRevision: number, revision: number) => queued(() => post<VariantState>(`/variants/${id}/restore`, { baseRevision, revision })),
  suggest: (id: string, spaceId: string, wishes: Wishes) => queued(() => post<DesignProposal>(`/variants/${id}/suggest`, { spaceId, wishes })),

  shares: (projectId: string) => all<Share>(`/projects/${projectId}/shares`),
  async createShare(projectId: string, name: string, expiresAt: string, items: ShareItemIn[]) {
    const make = () => create<{ share: Share; token: string }>(`/projects/${projectId}/shares`, { name, expiresAt, items })
    return make().catch(async (e) => {
      // Der Link entstand schon, kam hier aber nie an und ist nicht mehr abrufbar: durch einen neuen ersetzen
      if (!(e instanceof ApiError && e.extra.code === 'share_already_created' && e.extra.shareId)) throw e
      await drop(`/shares/${e.extra.shareId}`)
      return make()
    })
  },
  deleteShare: (id: string) => drop(`/shares/${id}`),
  shared: (share: string) => json<SharedView>('/shared', { share }),
  sharedObject: (share: string, id: string) => blob(`/shared/objects/${id}`, { share }),
}
export type { Variant, VariantState } from './interior'
