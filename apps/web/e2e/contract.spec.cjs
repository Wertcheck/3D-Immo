// Antwortcodes und Formen der Routen, die die Web-App benutzt: gleich gegen Testserver und echte API
const { test, expect, client, building, samplePlan } = require('./help.cjs')

test('Vertrag mit der API', async ({ person }) => {
  test.skip(test.info().project.name === 'handy', 'ohne Oberfläche')
  const call = await client(person)
  const { building: b, org, project, seed } = await building(call)
  const level = b.model.levels[0]
  const missing = '00000000-0000-4000-8000-000000000000'
  const expected = async (status, method, url, body, keys) => {
    const r = await call.raw(method, url, body)
    const type = r.headers.get('content-type') ?? ''
    const answer = /json/.test(type) ? await r.json() : null
    expect.soft(r.status, `${method} ${url}: ${JSON.stringify(answer)?.slice(0, 300)}`).toBe(status)
    if (status >= 400) {
      expect.soft(type, url).toContain('application/problem+json')
      expect.soft(Object.keys(answer).sort(), `${method} ${url}`).toEqual(expect.arrayContaining(['detail', 'status', 'title', 'type']))
    }
    if (keys) expect.soft(Object.keys(answer).sort().join(' '), `${method} ${url}`).toBe(keys)
    return answer
  }
  const PAGE = 'items nextCursor'
  const SUMMARY = 'id name projectId revision'
  const [plan, own] = [`/v1/buildings/${b.id}`, `/v1/organizations/${org.id}`]

  const me = await expected(200, 'GET', '/v1/me', null, 'organizations userId')
  await expected(200, 'GET', own, null, 'id name role')
  await expected(200, 'GET', `${own}/members`, null, PAGE)
  await expected(422, 'POST', '/v1/organizations', { name: '  ' })
  await expected(422, 'POST', '/v1/organizations', { name: 'A', fremd: 1 })
  expect.soft((await expected(409, 'PUT', `${own}/members/${me.userId}`, { role: 'viewer' })).detail).toContain('mindestens einen Owner')
  await expected(404, 'PUT', `${own}/members/${missing}`, { role: 'editor' })
  await expected(404, 'DELETE', `${own}/members/${missing}`)
  await expected(422, 'PUT', `${own}/members/${me.userId}`, { role: 'chef' })
  await expected(200, 'PATCH', `/v1/projects/${project.id}`, { name: 'Neu' }, 'id name organizationId')
  await expected(404, 'GET', `/v1/projects/${missing}`)
  await expected(422, 'GET', '/v1/projects/kaputt')

  await expected(200, 'GET', plan, null, `id model name projectId revision`)
  const { items } = await expected(200, 'GET', `/v1/projects/${project.id}/buildings`, null, PAGE)
  expect.soft(Object.keys(items[0]).sort().join(' ')).toBe(SUMMARY)
  const height = (value) => ({ op: 'SetAttribute', elementId: level.id, field: 'default_height', value })
  const changed = await expected(201, 'POST', `${plan}/operations`, { baseRevision: b.revision, operations: [height(2700)] }, 'id model name projectId revision uncheckedDeletions')
  const old = await expected(409, 'POST', `${plan}/operations`, { baseRevision: b.revision, operations: [height(2800)] }, 'currentRevision detail status title type')
  expect.soft([old.detail, old.currentRevision]).toEqual(['Veraltete Basisrevision', changed.revision])
  const refused = await expected(422, 'POST', `${plan}/operations`, { baseRevision: changed.revision, operations: [{ op: 'SetAttribute', elementId: level.walls[0].id, field: 'height', value: -5 }] })
  expect.soft(refused.detail).toMatch(/^(Operation abgewiesen|Ungültige Operation)/)
  expect.soft((await expected(422, 'POST', `${plan}/operations`, { baseRevision: changed.revision, operations: [{ op: 'Unbekannt' }] })).detail).toBe('Ungültige Operation')
  expect.soft((await expected(422, 'POST', `${plan}/operations`, { baseRevision: changed.revision, operations: [] })).detail).toBe('Ungültige Anfrage')
  const revisions = await expected(200, 'GET', `${plan}/revisions?limit=1`, null, PAGE)
  expect.soft([Object.keys(revisions.items[0]).sort().join(' '), revisions.nextCursor]).toEqual(['createdBy id parentId seq', '0'])
  await expected(200, 'GET', `${plan}/revisions/${b.revision}`, null, 'id model parentId')
  await expected(404, 'GET', `${plan}/revisions/gibtesnicht`)
  const undone = await expected(201, 'POST', `${plan}/undo`, { baseRevision: changed.revision })
  expect.soft(undone.model.levels[0].defaultHeight.value).toBe(level.defaultHeight.value)
  await expected(201, 'POST', `${plan}/restore`, { baseRevision: undone.revision, revisionId: changed.revision })
  await expected(404, 'POST', `${plan}/restore`, { baseRevision: (await call('GET', plan)).revision, revisionId: 'gibtesnicht' })
  await expected(200, 'GET', `${plan}/conflicts?status=open`, null, PAGE)

  const file = { kind: 'floorplan', contentType: 'image/png', size: 100, sha256: '0'.repeat(64), name: 'a.png' }
  const { asset } = await expected(201, 'POST', `/v1/projects/${project.id}/assets`, file, 'asset expiresAt uploadUrl')
  expect.soft(Object.keys(asset).sort().join(' ')).toBe('contentType createdAt id info kind name projectId reason sha256 size status')
  await expected(422, 'POST', `/v1/projects/${project.id}/assets`, { ...file, contentType: 'image/gif' })
  await expected(409, 'POST', `/v1/assets/${asset.id}/complete`, {})
  await expected(409, 'GET', `/v1/assets/${asset.id}/preview`)
  const { floorplanProposals } = await expected(200, 'GET', '/v1/features', null, 'floorplanProposals')
  if (floorplanProposals) {
    await expected(409, 'POST', `/v1/assets/${asset.id}/analyses`, {})
    await expected(200, 'GET', `/v1/assets/${asset.id}/analyses`, null, PAGE)
    await expected(404, 'GET', `/v1/analyses/${missing}`)
  }

  const variant = await expected(201, 'POST', `${plan}/variants`, { name: 'V' })
  const one = `/v1/variants/${variant.id}`
  const listed = await expected(200, 'GET', `${plan}/variants`, null, PAGE)
  expect.soft(Object.keys(listed.items[0]).sort().join(' ')).toBe('buildingId buildingRevisionId id name revision')
  await expected(200, 'GET', one, null, 'report resolved variant')
  const spaceId = seed.spaces.find((s) => s.name === 'Wohnzimmer').id
  const proposal = await expected(200, 'POST', `${one}/suggest`, { spaceId, wishes: { usage: 'living' } })
  await expected(200, 'POST', `${one}/operations`, { baseRevision: 0, operations: proposal.operations, assistantProposal: true }, 'report resolved variant')
  await expected(409, 'POST', `${one}/operations`, { baseRevision: 0, operations: proposal.operations }, 'currentRevision detail status title type')
  expect.soft((await expected(422, 'POST', `${one}/operations`, { baseRevision: 1, operations: [{ type: 'RemoveFurniture', id: 'fehlt' }] })).detail).toMatch(/^Abgewiesen: /)
  await expected(201, 'POST', `${one}/duplicate`, { name: 'Kopie' })
  // Neuerungen aus P4-004: ältere Server kennen sie noch nicht
  if ((await call.raw('PATCH', one, { name: 'Neuer Name' })).status !== 405) {
    await expected(200, 'PATCH', one, { name: 'Neuer Name' }, 'buildingId buildingRevisionId id name revision')
    const { items: stands } = await expected(200, 'GET', `${one}/revisions`, null, PAGE)
    expect.soft(Object.keys(stands[0]).sort().join(' ')).toBe('author buildingRevisionId createdAt createdBy restoredFrom revision')
    expect.soft(stands.map((r) => [r.revision, r.author])).toEqual([[0, 'user'], [1, 'assistant']])
    const back = await expected(200, 'POST', `${one}/restore`, { baseRevision: 1, revision: 0 }, 'report resolved variant')
    expect.soft([back.variant.revision, back.variant.name, Object.values(back.variant.rooms).flatMap((r) => r.furniture)]).toEqual([2, 'Neuer Name', []])
    await expected(200, 'POST', `${one}/undo`, { baseRevision: 2 }, 'report resolved variant')
    await expected(409, 'POST', `${one}/undo`, { baseRevision: 2 })
    await expected(404, 'POST', `${one}/restore`, { baseRevision: 3, revision: 99 })
    if (floorplanProposals) await expected(404, 'DELETE', `/v1/analyses/${missing}`)
  }

  await expected(200, 'GET', `${plan}/levels/${level.id}/plan.svg`)
  await expected(404, 'GET', `${plan}/levels/fehlt/plan.svg`)
  await expected(200, 'GET', `${plan}/model.glb?variant=${variant.id}`)
  await expected(201, 'POST', `${plan}/operations`, { baseRevision: (await call('GET', plan)).revision, operations: [height(2650)] })
  expect.soft((await expected(409, 'GET', `${plan}/model.glb?variant=${variant.id}`)).code).toBe('stale_building')

  const share = { name: 'Link', expiresAt: new Date(Date.now() + 86_400_000).toISOString(), items: [{ kind: 'plan_svg', buildingId: b.id, levelId: level.id }] }
  const made = await expected(201, 'POST', `/v1/projects/${project.id}/shares`, share, 'share token')
  expect.soft(Object.keys(made.share).sort().join(' ')).toBe('createdAt createdBy expiresAt id items name projectId')
  expect.soft([made.share.items[0].title, Object.keys(made.share.items[0]).sort().join(' ')]).toEqual(['Grundriss 1', 'id kind title'])
  await expected(422, 'POST', `/v1/projects/${project.id}/shares`, { ...share, expiresAt: '2020-01-01T00:00:00Z' })
  await expected(422, 'POST', `/v1/projects/${project.id}/shares`, { ...share, items: [] })
  const guest = (path, token) => fetch(process.env.E2E_API + path, { headers: { 'X-Share-Token': token } })
  expect.soft(Object.keys(await (await guest('/v1/shared', made.token)).json()).sort().join(' ')).toBe('expiresAt items name')
  expect.soft([(await guest('/v1/shared', 'falsch')).status, (await guest(`/v1/shared/objects/${missing}`, made.token)).status]).toEqual([404, 404])

  // Idempotency-Key: eine Wiederholung legt nichts doppelt an
  const twice = async (url, body, id) => {
    const key = crypto.randomUUID()
    const go = async (b) => { const r = await call.raw('POST', url, b, { 'Idempotency-Key': key }); return [r.status, await r.json()] }
    const [[s1, one], [s2, two], [s3, other]] = [await go(body), await go(body), await go({ ...body, name: 'Anders' })]
    expect.soft([s1, s3, other.code], url).toEqual([201, 422, 'idempotency_key_reused'])
    return { first: id(one), status: s2, again: two, same: s2 === 201 && id(two), shape: [one, two].map((x) => Object.keys(x).sort().join(' ')), go }
  }
  for (const [url, body, id] of [[`${own}/projects`, { name: 'P' }, (x) => x.id], [`/v1/projects/${project.id}/buildings`, { name: 'G' }, (x) => x.id],
    [`/v1/projects/${project.id}/assets`, file, (x) => x.asset.id], [`${plan}/variants`, { name: 'W' }, (x) => x.id]]) {
    const r = await twice(url, body, id)
    expect.soft([r.same, r.shape[1]], url).toEqual([r.first, r.shape[0]])
    if (url.endsWith('/variants')) {
      await call('DELETE', `/v1/variants/${r.first}`)
      const [status, answer] = await r.go(body)
      expect.soft([status, answer.code]).toEqual([409, 'idempotency_target_deleted'])
    }
  }
  const shared = await twice(`/v1/projects/${project.id}/shares`, share, (x) => x.share.id)
  expect.soft([shared.status, shared.again.code, shared.again.shareId]).toEqual([409, 'share_already_created', shared.first])
  await call('DELETE', `/v1/shares/${shared.first}`)

  // Kalibrieren geht nur allein, Etage löschen mit Bestätigtem nur ausdrücklich
  const twin = await call('POST', `/v1/projects/${project.id}/buildings`, { name: 'Zweites' })
  const two = `/v1/buildings/${twin.id}`
  const CHANGED = 'id model name projectId revision uncheckedDeletions'
  let now = await call('POST', `${two}/operations`, { baseRevision: twin.revision, operations: seed.operations.slice(0, 100) })
  const floor = now.model.levels[0]
  const ends = [floor.walls[0].startNode, floor.walls[0].endNode]
  const [from, to] = ends.map((id) => floor.nodes.find((n) => n.id === id).position.value)
  const calibrate = { op: 'CalibrateScale', levelId: floor.id, measurementId: 'mass', first: { ref: 'node', nodeId: ends[0] }, second: { ref: 'node', nodeId: ends[1] }, value: Math.round(Math.hypot(from.x - to.x, from.y - to.y) * 1.1) }
  const raise = { op: 'SetAttribute', elementId: floor.id, field: 'default_height', value: 2700 }
  expect.soft((await expected(422, 'POST', `${two}/operations`, { baseRevision: now.revision, operations: [calibrate, raise] })).detail).toBe('CalibrateScale muss die einzige Operation einer Anfrage sein')
  now = await expected(201, 'POST', `${two}/operations`, { baseRevision: now.revision, operations: [calibrate] }, CHANGED)
  expect.soft(now.model.levels[0].measurements.map((m) => m.id)).toEqual(['mass'])
  // Wand teilen: Ecke neu oder vorhanden, beide Teile erben, gelöscht wird nichts
  const cut = async (status, wallId, position, nodeId, ids) => expected(status, 'POST', `${two}/operations`, { baseRevision: now.revision, operations: [{ op: 'SplitWall', wallId, nodeId, position, newWallIds: ids }] })
  {
    const l = now.model.levels[0]
    const at = (id) => l.nodes.find((n) => n.id === id).position.value
    const wall = l.walls.find((w) => !l.openings.some((o) => o.hostWall === w.id) && w.id !== floor.walls[0].id)
    const [a, b] = [at(wall.startNode), at(wall.endNode)]
    const middle = { x: Math.round((a.x + b.x) / 2), y: Math.round((a.y + b.y) / 2) }
    expect.soft((await cut(422, wall.id, { x: middle.x + 900, y: middle.y + 900 }, 'mitte', ['h1', 'h2'])).detail).toContain('Teilungsstelle')
    expect.soft((await cut(422, wall.id, null, 'fehlt', ['h1', 'h2'])).detail).toContain('Knoten')
    now = await cut(201, wall.id, middle, 'mitte', ['h1', 'h2'])
    const after = now.model.levels[0]
    expect.soft(after.walls.filter((w) => ['h1', 'h2'].includes(w.id)).map((w) => [w.id, w.startNode, w.endNode])).toEqual([['h1', wall.startNode, 'mitte'], ['h2', 'mitte', wall.endNode]])
    expect.soft([after.walls.some((w) => w.id === wall.id), after.spaces.map((s) => s.id)]).toEqual([false, l.spaces.map((s) => s.id)])
  }
  const away = { op: 'DeleteLevel', levelId: floor.id }
  expect.soft((await expected(422, 'POST', `${two}/operations`, { baseRevision: now.revision, operations: [away] })).detail).toContain('Auf der Etage liegt Bestätigtes')
  now = await expected(201, 'POST', `${two}/operations`, { baseRevision: now.revision, operations: [{ ...away, confirmSupersede: true }] }, CHANGED)
  expect.soft(now.model.levels).toEqual([])

  const hints = await call.raw('GET', `${two}/hints`)
  const hinted = hints.status === 200 // ältere Server führen keine Hinweise
  if (hinted) {
    expect.soft(await hints.json()).toEqual({ items: [], nextCursor: null })
    await expected(404, 'DELETE', `${two}/hints/${missing}`)
  }
  // eine Erkennung bis zur Übernahme
  if (floorplanProposals) {
    const data = await samplePlan()
    const sha256 = Buffer.from(await crypto.subtle.digest('SHA-256', data)).toString('hex')
    const up = await call('POST', `/v1/projects/${project.id}/assets`, { ...file, size: data.length, sha256 })
    const target = new URL(up.uploadUrl, process.env.E2E_API)
    expect.soft((await fetch(target, { method: 'PUT', headers: { 'Content-Type': 'image/png' }, body: data })).status).toBe(204)
    await expected(200, 'POST', `/v1/assets/${up.asset.id}/complete`, {})
    let run = await expected(202, 'POST', `/v1/assets/${up.asset.id}/analyses`, {})
    await expect.poll(async () => (run = await call('GET', `/v1/analyses/${run.id}`)).status, { timeout: 30_000 }).toBe('done')
    const apply = `/v1/analyses/${run.id}/apply`
    const taken = await expected(201, 'POST', apply, { buildingId: twin.id, baseRevision: now.revision, include: { openings: false, rooms: true } }, 'appliedLevelIds building conflictIds levelId rejected uncheckedDeletions')
    const made = taken.building.model.levels.find((l) => l.id === taken.levelId)
    expect.soft([taken.appliedLevelIds, made.scaleStatus.value, made.walls.length > 4, made.openings]).toEqual([[taken.levelId], 'uncalibrated', true, []])
    await expected(409, 'POST', apply, { buildingId: twin.id, baseRevision: now.revision })

    // gelöschte Wand, gleicher Plan noch einmal: jede Nennung steht auch in der Liste der Hinweise
    const wall = made.walls.find((w) => !made.spaces.some((s) => s.boundary.value.flat().some((x) => x.wallId === w.id)))
    const gone = wall ? [{ op: 'DeleteElement', elementId: wall.id }] : [...made.spaces.map((s) => ({ op: 'DeleteElement', elementId: s.id })), { op: 'DeleteElement', elementId: made.walls[0].id }]
    now = await expected(201, 'POST', `${two}/operations`, { baseRevision: taken.building.revision, operations: gone }, CHANGED)
    const again = await expected(201, 'POST', apply, { buildingId: twin.id, baseRevision: now.revision })
    expect.soft(again.conflictIds.length + again.uncheckedDeletions.length).toBeGreaterThan(0)
    if (hinted) {
      const { items: every } = await expected(200, 'GET', `${two}/hints?limit=100`, null, PAGE)
      const list = every.filter((h) => h.levelId === again.levelId)
      expect.soft(list.map((h) => h.deletionId).sort()).toEqual(again.uncheckedDeletions.map((d) => d.deletionId).sort())
      for (const h of list) expect.soft(Object.keys(h).sort().join(' ')).toBe('candidates createdAt deletedLevelId deletionId elementType id levelId')
      for (const d of again.uncheckedDeletions) expect.soft(Object.keys(d).sort().join(' ')).toBe('candidates deletionId elementType levelId')
      if (list.length) {
        await expected(204, 'DELETE', `${two}/hints/${list[0].id}`)
        await expected(404, 'DELETE', `${two}/hints/${list[0].id}`)
      }
    }
  }

  const gone = await call.raw('DELETE', plan)
  expect.soft([gone.status, gone.headers.get('x-ended-shares')]).toEqual([204, '1'])
  expect.soft((await guest('/v1/shared', made.token)).status).toBe(404)
  await expected(404, 'GET', one)

  // andere Person, dann mit der Rolle "Nur Freigaben"
  const other = await client(`${person} Gast`)
  const { userId } = await other('GET', '/v1/me')
  expect.soft((await other.raw('GET', own)).status).toBe(404)
  await call('PUT', `${own}/members/${userId}`, { role: 'viewer' })
  expect.soft([(await other.raw('GET', own)).status, (await other.raw('GET', `${own}/projects`)).status]).toEqual([200, 403])
})
