// Befunde der getrennten Web-QA (P4-004): je Befund ein Ablauf, der am alten Stand scheiterte
const { test, expect, signIn, client, building, tap, tool, panel, shot, spot } = require('./help.cjs')
const real = process.env.E2E_REAL === '1'
const phone = () => test.info().project.name === 'handy'

const level = async (call, id) => (await call('GET', `/v1/buildings/${id}`)).model.levels[0]
const slowly = (page, ms, then) => page.route('**/operations', async (r) => { await new Promise((d) => setTimeout(d, ms)); await then(r).catch(() => undefined) })
const setHeight = async (page, value) => { const f = page.getByLabel('Raumhöhe'); await f.fill(value); await f.press('Enter') }
const start = async (page, person, options) => {
  const call = await client(person)
  const made = await building(call, options)
  await signIn(page, person)
  return { call, b: made.building, ...made }
}
const openPlan = async (page, b) => {
  await page.goto(`/#/b/${b.id}/plan`)
  await panel(page)
  await expect(page.getByLabel('Raumhöhe')).toBeVisible()
}

test('H-1: scheitert das Speichern nach dem Verlassen, bleibt die Meldung', async ({ page, person }) => {
  const { b } = await start(page, person)
  await openPlan(page, b)
  await slowly(page, 700, (r) => r.abort())
  await setHeight(page, '2,55')
  await page.getByLabel('Zurück zum Projekt').click()
  await expect(page.getByRole('heading', { name: 'Gartenstraße 12' })).toBeVisible()
  await expect(page.getByText(/Eine Änderung an „Wohnung 3. OG“ wurde nicht gespeichert/)).toBeVisible()
})

test('H-1: Schließen warnt, solange noch gespeichert wird', async ({ page, person }) => {
  const { b, call } = await start(page, person)
  await openPlan(page, b)
  const asked = []
  page.on('dialog', (d) => (asked.push(d.type()), d.dismiss()))
  await slowly(page, 1200, (r) => r.continue())
  await setHeight(page, '2,45')
  await page.close({ runBeforeUnload: true })
  await expect.poll(() => asked).toEqual(['beforeunload'])
  expect(page.isClosed()).toBe(false)
  await expect.poll(async () => (await level(call, b.id)).defaultHeight.value).toBe(2450)
  // danach ohne Rückfrage
  await expect(page.getByText('Speichert …')).toHaveCount(0)
  await page.close({ runBeforeUnload: true })
  await expect.poll(() => page.isClosed()).toBe(true)
  expect(asked).toHaveLength(1)
})

test('H-1: Rückfrage bleibt nach dem Verlassen stehen und gilt', async ({ page, person }) => {
  test.skip(phone(), 'gleicher Ablauf')
  const { b, call } = await start(page, person)
  const l = await level(call, b.id)
  const at = (x, y) => l.nodes.find((n) => n.position.value.x === x && n.position.value.y === y).id
  await call('POST', `/v1/buildings/${b.id}/operations`, { baseRevision: b.revision, operations: [{ op: 'AddElement', levelId: l.id, element: {
    type: 'measurement', id: 'd_test', existence: l.nodes[0].existence, kind: 'distance', first: { ref: 'node', nodeId: at(0, 0) }, second: { ref: 'node', nodeId: at(0, 5200) },
    value: { ...l.defaultHeight, value: 5200 }, status: 'active' } }] })
  await openPlan(page, b)
  await slowly(page, 600, (r) => r.continue())
  await page.getByText(/Alle Elemente/).click()
  await page.getByRole('button', { name: /^Außenwand .*5,20 m/ }).first().click()
  await page.getByLabel(/Länge \(Wandmitte/).fill('5,50')
  await page.keyboard.press('Enter')
  await page.getByLabel('Zurück zum Projekt').click()
  await expect(page.getByRole('heading', { name: 'Gartenstraße 12' })).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Bestätigtes Maß ändern?' })).toBeVisible()
  await page.getByRole('button', { name: 'Trotzdem ändern' }).click()
  await expect.poll(async () => {
    const { nodes } = await level(call, b.id)
    const ys = nodes.map((n) => n.position.value.y)
    return ys.includes(5500) || ys.includes(-300)
  }).toBe(true)
})

const furnished = async (page, person) => {
  const all = await start(page, person)
  const { call, b, seed } = all
  const variant = await call('POST', `/v1/buildings/${b.id}/variants`, { name: 'Entwurf' })
  const { items } = await call('GET', '/v1/catalog')
  const item = items.find((i) => i.shape === 'table')
  await call('POST', `/v1/variants/${variant.id}/operations`, { baseRevision: 0, operations: [{ type: 'AddFurniture', id: 'm_tisch', spaceId: seed.spaces.find((s) => s.name === 'Wohnzimmer').id, itemId: item.id, pose: { x: 3300, y: 2600, z: 0, rotationDeg: 0 } }] })
  await page.goto(`/#/b/${b.id}/einrichten`)
  await expect(page.locator('.piece')).toHaveCount(1)
  const pose = async () => Object.values((await call('GET', `/v1/variants/${variant.id}`)).variant.rooms).flatMap((r) => r.furniture)[0].pose
  return { ...all, variant, pose }
}

test('H-2: schnelle Eingaben beim Einrichten kommen alle an', async ({ page, person }) => {
  const { pose } = await furnished(page, person)
  const states = []
  page.on('response', (r) => /\/operations$/.test(r.url()) && states.push(r.status()))
  await tap(page, 3300, 2600)
  await expect(page.getByRole('button', { name: '+15°' })).toBeVisible()
  await page.getByRole('application').focus()
  for (let i = 0; i < 5; i++) await page.keyboard.press('ArrowRight')
  await expect.poll(async () => (await pose()).x).toBe(3800)
  for (let i = 0; i < 3; i++) await page.getByRole('button', { name: '+15°' }).click()
  await expect.poll(async () => (await pose()).rotationDeg).toBe(45)
  // auch was beim Tippen noch wartete, nimmt Rückgängig einzeln zurück
  for (const [x, turned] of [[3800, 30], [3800, 15], [3800, 0], [3700, 0], [3600, 0]]) {
    await page.keyboard.press('Control+z')
    await expect.poll(async () => { const p = await pose(); return [p.x, p.rotationDeg] }).toEqual([x, turned])
  }
  await page.keyboard.press('Control+y')
  await expect.poll(async () => (await pose()).x).toBe(3700)
  expect(states.filter((s) => s >= 400)).toEqual([])
})

test('M-1: Budget nimmt nur eindeutige ganze Euro und behält die Eingabe', async ({ page, person }) => {
  const { call, variant } = await furnished(page, person)
  const budget = async () => (await call('GET', `/v1/variants/${variant.id}`)).variant.budget
  await page.getByRole('button', { name: /^Prüfen/ }).click()
  await page.getByRole('button', { name: 'Rahmen festlegen' }).click()
  const field = page.getByLabel('Betrag in Euro')
  for (const wrong of ['1500.50', '12,50', '1.50', '0']) {
    await field.fill(wrong)
    await page.getByRole('button', { name: 'Speichern' }).click()
    await expect(page.getByText(/in ganzen Euro eingeben/)).toBeVisible()
  }
  expect(await budget()).toBeNull()
  // scheitert das Speichern, bleibt der Dialog mit der Eingabe offen
  await page.route('**/operations', (r) => r.abort())
  await field.fill('1.500 €')
  await page.getByRole('button', { name: 'Speichern' }).click()
  await expect(page.getByText(/Rahmen wurde nicht gespeichert/)).toBeVisible()
  await expect(field).toHaveValue('1.500 €')
  await page.unroute('**/operations')
  await page.getByRole('button', { name: 'Speichern' }).click()
  await expect.poll(async () => (await budget())?.limit).toBe(1500)
})

test('M-2: Rückgängig nimmt fremde Änderungen nicht stillschweigend zurück', async ({ page, person }) => {
  const { b, call } = await start(page, person)
  await openPlan(page, b)
  const height = page.getByLabel('Raumhöhe')
  const stored = async () => (await level(call, b.id)).defaultHeight.value
  await call('POST', `/v1/buildings/${b.id}/operations`, { baseRevision: b.revision, operations: [{ op: 'SetAttribute', elementId: b.model.levels[0].id, field: 'default_height', value: 2900 }] })
  await setHeight(page, '2,50')
  await expect(page.getByText(/In der Zwischenzeit wurde etwas geändert/)).toBeVisible()
  await expect(height).toHaveValue(/2,90/)
  const undo = page.getByRole('button', { name: 'Rückgängig' })
  await undo.click()
  await expect(page.getByRole('heading', { name: 'Frühere Änderung zurücknehmen?' })).toBeVisible()
  await page.getByRole('button', { name: 'Abbrechen' }).click()
  expect(await stored()).toBe(2900)
  // Eigenes geht ohne Rückfrage, Fremdes erst nach Bestätigung
  await setHeight(page, '2,70')
  await expect.poll(stored).toBe(2700)
  await undo.click()
  await expect.poll(stored).toBe(2900)
  await undo.click()
  await page.getByRole('button', { name: 'Zurücknehmen' }).click()
  await expect.poll(stored).toBe(2600)
})

test('M-3 und M-4: eigene Rolle und Verlassen', async ({ page, person }) => {
  const { call, org } = await start(page, person, { reference: false })
  const second = await client(`${person} Kollege`)
  const { userId } = await second('GET', '/v1/me')
  await page.goto(`/#/o/${org.id}`)
  const own = page.getByLabel('Rolle von Ihnen')
  // einzige Verwaltung: Ablehnung bleibt sichtbar, die Seite auch
  await page.getByRole('listitem').filter({ hasText: 'Sie' }).getByLabel('Weitere Aktionen').click()
  await page.getByRole('button', { name: 'Organisation verlassen' }).click()
  await page.getByRole('button', { name: 'Verlassen', exact: true }).click()
  await expect(page.getByText(/mindestens eine Person mit der Rolle „Verwaltung“/)).toBeVisible()
  await expect(page).toHaveURL(/#\/o\//)
  await call('PUT', `/v1/organizations/${org.id}/members/${userId}`, { role: 'owner' })
  await own.selectOption('viewer')
  await expect(page.getByRole('heading', { name: 'Eigene Rolle ändern?' })).toBeVisible()
  await page.getByRole('button', { name: 'Abbrechen' }).click()
  await expect(own).toHaveValue('owner')
  await own.selectOption('viewer')
  await page.getByRole('button', { name: 'Rolle ändern' }).click()
  await expect(page.getByText('Rolle geändert')).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Mitglieder' })).toHaveCount(0)
  await expect(page.getByText(/nur über Freigabelinks/)).toBeVisible()
})

test('M-4: Meldung übersteht den Seitenwechsel', async ({ page, person }) => {
  const { project } = await start(page, person, { reference: false })
  await page.goto(`/#/p/${project.id}`)
  await page.getByLabel('Projekt verwalten').click()
  await page.getByRole('button', { name: 'Projekt löschen' }).click()
  await page.getByLabel(/Zum Bestätigen/).fill(project.name)
  await page.getByRole('button', { name: 'Endgültig löschen' }).click()
  await expect(page.getByRole('heading', { name: 'Testbüro' })).toBeVisible()
  await expect(page.getByText(/^Projekt gelöscht/)).toBeVisible()
})

test('M-5: nicht bestimmbare Fläche wird erklärt, wie im Export', async ({ page, person }) => {
  const { b, call } = await start(page, person, { reference: false })
  await page.goto(`/#/b/${b.id}/plan`)
  await page.getByRole('button', { name: /Mit echten Maßen/ }).click()
  await expect(page.getByText('Anfangspunkt der Wand setzen.')).toBeVisible()
  // freistehender Raum, dessen Wand 10 mm in der Außenwand steckt
  let count = 0
  const newId = (n) => `${n}_test_${++count}`
  await expect.poll(async () => (await call('GET', `/v1/buildings/${b.id}`)).model.levels.length).toBe(1)
  const now = await call('GET', `/v1/buildings/${b.id}`)
  const l = now.model.levels[0]
  const meta = l.existence
  const v = (value) => ({ ...meta, value })
  const ops = []
  const add = (element) => (ops.push({ op: 'AddElement', levelId: l.id, element: { existence: meta, ...element } }), element.id)
  const ring = (points, t) => {
    const nodes = points.map(([x, y]) => add({ type: 'node', id: newId('n'), position: v({ x, y }) }))
    return nodes.map((n, i) => ({ wallId: add({ type: 'wall', id: newId('w'), startNode: n, endNode: nodes[(i + 1) % 4], thickness: v(t), height: v(2500), alignment: v('center'), kind: v('unknown') }), side: 'left', fromNode: n, toNode: nodes[(i + 1) % 4] }))
  }
  const outer = ring([[0, 1500], [7000, 1500], [7000, 7500], [0, 7500]], 300)
  const inner = ring([[2000, 5000], [5000, 5000], [5000, 7300], [2000, 7300]], 120)
  const hole = [...inner].reverse().map((s) => ({ ...s, side: 'right', fromNode: s.toNode, toNode: s.fromNode }))
  add({ type: 'space', id: 's_aussen', name: v('Halle'), usage: v('living'), boundary: v([outer, hole]) })
  add({ type: 'space', id: 's_innen', name: v('Kammer'), usage: v('other'), boundary: v([inner]) })
  await call('POST', `/v1/buildings/${b.id}/operations`, { baseRevision: now.revision, operations: ops })
  const svg = await (await call.raw('GET', `/v1/buildings/${b.id}/levels/${l.id}/plan.svg`)).text()
  expect(svg).toContain('Fläche nicht bestimmbar')
  await page.reload()
  await expect(page.locator('.level-plan .space')).toHaveCount(2)
  await panel(page)
  await expect(page.getByText(/Für einen Raum lässt sich keine Fläche berechnen/)).toBeVisible()
  await expect(page.locator('.facts').getByText('ca. 6,3 m² ohne einen Raum')).toBeVisible()
  await expect(page.locator('.canvas').getByText('Fläche unklar')).toBeVisible()
  await page.locator('.notice').getByRole('button', { name: 'Halle' }).click()
  await expect(page.getByText(/im 3D-Modell fehlt der Boden/)).toBeVisible()
  await shot(page, 'm5')
  await page.goto(`/#/b/${b.id}/3d`)
  await expect(page.getByText(/fehlt der Boden von Halle/)).toBeVisible()
})

test('M-6: gesperrte und fehlende Seiten haben einen Ausweg', async ({ page, person }) => {
  await signIn(page, person)
  for (const place of ['b/00000000-0000-4000-8000-000000000000/plan', 'p/00000000-0000-4000-8000-000000000000', 'o/00000000-0000-4000-8000-000000000000']) {
    await page.goto(`/#/${place}`)
    await expect(page.getByRole('heading', { name: 'Hier gibt es für Sie nichts zu sehen' })).toBeVisible()
    await expect(page.getByLabel('Konto und Darstellung')).toBeVisible()
    await page.getByRole('link', { name: 'Zur Übersicht' }).click()
    await expect(page.getByRole('heading', { name: 'Übersicht' })).toBeVisible()
  }
})

test('M-7: Export wartet auf laufende Änderungen', async ({ page, person }) => {
  const { b } = await start(page, person)
  await openPlan(page, b)
  await page.getByText(/Alle Elemente/).click()
  await page.getByRole('button', { name: /^Wohnzimmer/ }).click()
  await slowly(page, 900, (r) => r.continue())
  await page.getByLabel('Name').fill('Atelier')
  await page.getByLabel('Name').press('Enter')
  await page.getByLabel('Teilen und exportieren').click()
  const file = page.waitForEvent('download')
  await page.getByRole('button', { name: /als SVG/ }).click()
  const text = require('node:fs').readFileSync(await (await file).path(), 'utf8')
  expect([text.includes('Atelier'), text.includes('Wohnzimmer')]).toEqual([true, false])
})

test('M-8: bei 200 % Zoom bleibt der Plan beim Einrichten brauchbar', async ({ page, person }) => {
  test.skip(phone(), 'eigene Fenstergröße')
  await page.setViewportSize({ width: 680, height: 425 })
  await furnished(page, person)
  const drawn = await page.locator('.level-plan').boundingBox()
  await shot(page, 'm8')
  expect(drawn.width).toBeGreaterThan(250)
  expect(drawn.height).toBeGreaterThan(190)
  await expect(page.getByLabel('Suche')).toBeInViewport()
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0)
})

test('Kleinigkeiten: Fokus, Titel, Doppelklick, Maße', async ({ page, person }) => {
  const { b, call, project } = await start(page, person, { reference: false })
  await page.goto(`/#/p/${project.id}`)
  await expect(page).toHaveTitle('Gartenstraße 12 | 3D-Immo')
  await page.locator('.tile.big').focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveTitle('Wohnung 3. OG | 3D-Immo')
  await expect(page.getByRole('heading', { level: 1 })).toBeFocused()
  if (!phone()) {
    // der zweite Klick trifft schon den Plan
    await page.getByRole('button', { name: /Mit echten Maßen/ }).dblclick()
    await expect(page.getByText('Anfangspunkt der Wand setzen.')).toBeVisible()
    await page.waitForTimeout(300)
    await expect(page.getByText('Anfangspunkt der Wand setzen.')).toBeVisible()
    await tap(page, 1000, 1000)
    await page.getByLabel('Länge in m').fill('99999')
    await page.getByRole('button', { name: 'Setzen' }).click()
    await expect(page.getByText('höchstens 200 m')).toBeVisible()
    await page.getByLabel('Länge in m').fill('5')
    await page.getByRole('button', { name: 'Setzen' }).click()
    await expect.poll(async () => (await level(call, b.id)).walls.length).toBe(1)
    await page.keyboard.press('Escape')
    await tool(page, 'Auswählen')
    await tap(page, 3500, 1000)
    await page.getByLabel('Dicke').fill('4000')
    await page.getByLabel('Dicke').press('Enter')
    await expect(page.getByText(/Erlaubt sind 1 cm bis 300 cm/)).toBeVisible()
    await page.getByLabel('Dicke').press('Escape')
    await page.getByRole('button', { name: 'Auswahl aufheben' }).click()
    await expect(page.getByText('5,00 m × 0,30 m')).toBeVisible() // Außenmaß mit Wanddicke
    await tool(page, 'Maßstab')
    await tap(page, 1000, 1000)
    await tap(page, 6000, 1000)
    await page.getByLabel('Länge in m').fill('0,30')
    await page.getByLabel('Gemessen von').selectOption('axis')
    await page.getByRole('button', { name: 'Übernehmen' }).click()
    await expect(page.getByRole('heading', { name: 'Ungewöhnliche Größe' })).toBeVisible()
    await page.getByRole('dialog', { name: 'Ungewöhnliche Größe' }).getByRole('button', { name: 'Abbrechen' }).click()
    await expect(page.getByText(/Nicht übernommen/)).toBeVisible()
  }
})

test('Abmelden ohne Verbindung bleibt ehrlich', async ({ page, person }) => {
  await signIn(page, person)
  await page.route('**/dev-auth/logout', (r) => r.abort())
  await page.getByLabel('Konto und Darstellung').click()
  await page.getByRole('button', { name: 'Abmelden' }).click()
  await expect(page.getByText(/Sie sind noch angemeldet/)).toBeVisible()
  await page.unroute('**/dev-auth/logout')
  await page.getByRole('button', { name: 'Abmelden' }).click()
  await expect(page.getByRole('button', { name: 'Anmelden' })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('button', { name: 'Anmelden' })).toBeVisible()
})
