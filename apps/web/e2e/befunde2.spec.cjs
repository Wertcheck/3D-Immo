// Befunde der zweiten getrennten Web-QA (P2-004): je Befund ein Ablauf, der am alten Stand scheiterte
const { test, expect, signIn, client, building, tap, tool, panel, shot, samplePlan, loseAnswer, returned } = require('./help.cjs')
const real = process.env.E2E_REAL === '1'
const noApply = real && process.env.E2E_NEW !== '1'

const upload = async (page, project) => {
  await page.goto(`/#/p/${project.id}`)
  await page.getByLabel('Grundriss hochladen').setInputFiles({ name: 'Plan.png', mimeType: 'image/png', buffer: await samplePlan() })
  await page.getByRole('button', { name: 'Wände in Plan.png erkennen' }).click()
  await page.getByRole('button', { name: 'Als neue Etage übernehmen' }).click({ timeout: 30_000 })
  return page.getByRole('dialog')
}
const levels = async (call, id) => (await call('GET', `/v1/buildings/${id}`)).model.levels
const saved = (page) => expect(page.getByText('Speichert …')).toHaveCount(0)
/** Gibt zwei Ecken der untersten Wand den angegebenen Abstand. */
const calibrate = async (page, level, value) => {
  const at = level.nodes.map((n) => n.position.value)
  const low = at.filter((p) => p.y - Math.min(...at.map((q) => q.y)) < 5).sort((a, b) => a.x - b.x)
  for (const p of [low[0], low.at(-1)]) await tap(page, p.x, p.y)
  await page.getByLabel('Länge in m').fill(value)
  await page.getByRole('button', { name: 'Übernehmen' }).click()
}

test('N-1: wer nur zeichnet und nichts löscht, bekommt keine Hinweise zu Gelöschtem', async ({ page, person }) => {
  test.skip(noApply, 'braucht die Übernahme')
  const call = await client(person)
  const { building: b, project } = await building(call, { reference: false })
  await signIn(page, person)
  await page.goto(`/#/b/${b.id}/plan`)
  await page.getByRole('button', { name: /Mit echten/ }).click()
  await expect(page.getByText('Anfangspunkt')).toBeVisible()
  const draw = async (...points) => { for (const [x, y] of points) await tap(page, x, y); await saved(page) }
  await draw([0, 1000], [8000, 1000], [8000, 6300], [0, 6300], [0, 1000])
  await page.getByLabel('Wandart').selectOption('interior')
  await draw([4000, 1000], [4000, 6300])
  await tool(page, 'Wand')
  await draw([4000, 3600], [8000, 3600])
  await expect.poll(async () => (await levels(call, b.id)).map((l) => [l.walls.length, l.spaces.length])).toEqual([[10, 3]])

  const dialog = await upload(page, project)
  await dialog.getByRole('button', { name: 'Übernehmen' }).click()
  await expect(page.getByRole('heading', { name: /1. Obergeschoss in .* angelegt/ })).toBeVisible()
  await expect(page.getByText(/früher Gelöschtes|früher gelöscht|Widersprüche/i)).toHaveCount(0)
  await page.getByRole('button', { name: 'Maßstab festlegen' }).click()
  await expect(page.locator('.scale-note')).toHaveText('Ohne Maßstab')
  const upper = async () => (await levels(call, b.id)).find((l) => l.index.value === 1)
  await calibrate(page, await upper(), '8,00')
  await expect.poll(async () => (await upper()).scaleStatus.value).toBe('calibrated')
  await saved(page)
  await page.waitForTimeout(600)
  expect(await page.getByText(/früher Gelöschtes|früher gelöscht/i).count()).toBe(0)
  await expect(page.locator('.conflicts-button')).toHaveCount(0)
  for (const list of ['hints', 'conflicts']) expect((await call('GET', `/v1/buildings/${b.id}/${list}`)).items).toEqual([])
})

test('N-2: die erste Rückfrage nach "Zum Grundriss" bleibt stehen', async ({ page, person }) => {
  test.skip(noApply, 'braucht die Übernahme')
  const call = await client(person)
  const { building: b, project } = await building(call, { reference: false })
  await signIn(page, person)
  const dialog = await upload(page, project)
  await dialog.getByRole('button', { name: 'Übernehmen' }).click()
  const [level] = await (await expect.poll(() => levels(call, b.id)).toHaveLength(1), levels(call, b.id))
  const stays = async (title) => {
    await expect(page.getByRole('dialog').getByRole('heading', { name: title })).toBeVisible()
    await page.waitForTimeout(400)
    await expect(page.getByRole('dialog').getByRole('heading', { name: title })).toBeVisible()
    await page.getByRole('dialog').getByRole('button', { name: 'Abbrechen' }).last().click()
  }
  const reopen = async (more = '') => {
    await page.goto(`/#/p/${project.id}`)
    await expect(page.getByRole('heading', { name: 'Gartenstraße 12' })).toBeVisible()
    await page.goto(`/#/b/${b.id}/plan/${level.id}${more}`)
    await expect(page.locator('.level-plan')).toBeVisible()
  }
  await page.getByRole('button', { name: 'Zum Grundriss' }).click()
  await page.getByRole('button', { name: 'Rückgängig' }).click()
  await stays('Frühere Änderung zurücknehmen?')

  await reopen()
  await panel(page)
  await page.getByText(/Alle Elemente/).click()
  const once = level.walls.find((w) => level.spaces.filter((s) => s.boundary.value.flat().some((x) => x.wallId === w.id)).length === 1)
  await page.locator('section', { has: page.getByRole('heading', { name: 'Wände', exact: true }) }).locator('.element-list button').nth(level.walls.findIndex((w) => w.id === once.id)).click()
  await panel(page, false)
  await page.getByRole('application').focus()
  await page.keyboard.press('Delete')
  await stays('Wand löschen?')

  await reopen('/massstab')
  await calibrate(page, level, '0,40')
  await stays(/Ungewöhnliche Größe/)
})

test('N-3: Eingetipptes gilt auch, wenn man mit Zurück weggeht', async ({ page, person }) => {
  const call = await client(person)
  const { building: b, project } = await building(call)
  await signIn(page, person)
  const height = async () => (await levels(call, b.id))[0].defaultHeight.value
  const type = async (text) => {
    await page.goto(`/#/p/${project.id}`)
    await expect(page.getByRole('heading', { name: 'Gartenstraße 12' })).toBeVisible()
    await page.goto(`/#/b/${b.id}/plan`)
    await panel(page)
    await page.getByLabel('Raumhöhe').fill(text)
  }
  await type('2,61')
  await page.goBack()
  await expect.poll(height).toBe(2610)
  await type('2,75')
  await page.getByLabel('Raumhöhe').press('Escape')
  await page.goBack()
  await expect(page.getByRole('heading', { name: 'Gartenstraße 12' })).toBeVisible()
  await page.waitForTimeout(500)
  expect(await height()).toBe(2610)
})

test('N-4: verlorene Antwort beim Übernehmen: der zweite Versuch nennt die angelegte Etage', async ({ page, person }) => {
  test.skip(noApply, 'braucht die Übernahme')
  const call = await client(person)
  const { building: b, project } = await building(call)
  await signIn(page, person)
  const dialog = await upload(page, project)
  await loseAnswer(page, '**/apply')
  await dialog.getByRole('button', { name: 'Übernehmen' }).click()
  await expect(dialog.getByText(/inzwischen schon übernommen/)).toBeVisible()
  await expect(dialog.getByText(/in diesem Gebäude schon übernommen: 1. Obergeschoss/)).toBeVisible()
  await expect(dialog.getByText(/bitte noch einmal übernehmen/)).toHaveCount(0)
  await shot(page, 'q4-schon-uebernommen')
  await dialog.getByRole('button', { name: 'Abbrechen' }).click()
  await expect(page.getByText(/schon einmal übernommen/)).toBeVisible()
  expect(await levels(call, b.id)).toHaveLength(2)
})

test('N-4: auch wenn die Verbindung länger fehlt', async ({ page, person }) => {
  test.skip(noApply, 'braucht die Übernahme')
  const call = await client(person)
  const { building: b, project } = await building(call)
  await signIn(page, person)
  const dialog = await upload(page, project)
  await expect(dialog.getByRole('button', { name: 'Übernehmen' })).toBeEnabled()
  await loseAnswer(page, '**/apply')
  await page.route(/\/v1\/(analyses|buildings)\/[^/]+$/, (r) => r.abort())
  await dialog.getByRole('button', { name: 'Übernehmen' }).click()
  await expect(dialog.getByText(/Keine Verbindung zum Server/).first()).toBeVisible()
  await page.unroute(/\/v1\/(analyses|buildings)\/[^/]+$/)
  await dialog.getByRole('button', { name: 'Übernehmen' }).click()
  await expect(dialog.getByText(/inzwischen schon übernommen/)).toBeVisible()
  expect(await levels(call, b.id)).toHaveLength(2)
})

test('N-5: scheitert das Speichern, gibt es keine Datei und keinen Erfolg', async ({ page, person }) => {
  const call = await client(person)
  const { building: b } = await building(call)
  await signIn(page, person)
  await page.goto(`/#/b/${b.id}/plan`)
  await panel(page)
  let loaded = 0
  page.on('download', () => loaded++)
  await page.route('**/operations', async (r) => { await new Promise((d) => setTimeout(d, 1200)); await r.abort() })
  await page.getByLabel('Raumhöhe').fill('2,71')
  await page.getByLabel('Raumhöhe').press('Enter')
  const file = async () => {
    await page.getByLabel('Teilen und exportieren').click()
    await page.getByRole('button', { name: /als SVG/ }).click()
  }
  await file()
  await expect(page.getByText(/Deshalb wurde keine Datei heruntergeladen/)).toBeVisible()
  await expect(page.getByText('Datei heruntergeladen', { exact: true })).toHaveCount(0)
  expect(loaded).toBe(0)
  // danach gilt wieder der gespeicherte Stand
  await file()
  await expect(page.getByText('Datei heruntergeladen', { exact: true })).toBeVisible()
  expect(loaded).toBe(1)
})

test('N-7: nach Escape steht der Fokus wieder am Menü', async ({ page, person }) => {
  const call = await client(person)
  const { building: b } = await building(call)
  await signIn(page, person)
  await page.goto(`/#/b/${b.id}/plan`)
  const menu = page.locator('summary[aria-label="Teilen und exportieren"]')
  await menu.focus()
  await page.keyboard.press('Enter')
  await page.keyboard.press('Tab')
  await page.keyboard.press('Enter')
  await expect(page.getByRole('heading', { name: 'Link zum Teilen erstellen' })).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(menu).toBeFocused()
})

test('N-8: eine zurückgeholte Etage meldet ihre alten Fragen nicht als neu', async ({ page, person }) => {
  test.skip(real, 'erkannte Etagen lassen sich nur im Testserver gezielt anlegen')
  const { b, level } = await returned(page, person)
  await page.goto(`/#/b/${b.id}/plan/L9`)
  await tool(page, 'Maßstab')
  await calibrate(page, await level(), '1,60')
  const news = page.getByText(/Früher Gelöschtes ist vielleicht wieder dabei/)
  await expect(news).toBeVisible()
  await expect(news).toHaveCount(0)
  // auch in einem neuen Besuch, der die Frage nie gesehen hat
  await page.reload()
  await page.getByLabel('Etage', { exact: true }).selectOption({ label: '1. Obergeschoss' })
  await panel(page)
  await page.getByRole('button', { name: 'Etage löschen' }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Etage löschen' }).click()
  await expect(page.getByText('1. Obergeschoss gelöscht')).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: 'Rückgängig' }).click()
  await page.getByRole('button', { name: 'Zurücknehmen' }).click()
  await expect(page.getByRole('button', { name: /1 Widerspruch/ })).toBeVisible()
  // sofort zählen: Eine Meldung verschwände von selbst
  await page.waitForTimeout(600)
  expect(await news.count()).toBe(0)
})
