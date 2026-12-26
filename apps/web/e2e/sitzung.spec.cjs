// Security M-1: Ein Seitenaufruf gehört einer Person; nach dem Abmelden läuft nichts von ihr weiter
const { test, expect, signIn, client, building, panel } = require('./help.cjs')
const PNG = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')

/** A und B in derselben Organisation: Der Server würde Änderungen von B annehmen. */
const two = async (person) => {
  const call = await client(person)
  const other = await client(`${person} B`)
  const made = await building(call)
  await call('PUT', `/v1/organizations/${made.org.id}/members/${(await other('GET', '/v1/me')).userId}`, { role: 'editor' })
  return { call, ...made }
}
/** Ohne Neuladen von aussen, wie jemand am selben Rechner. */
const change = async (page, person) => {
  await page.getByLabel('Konto und Darstellung').click()
  await page.getByRole('button', { name: 'Abmelden' }).click()
  await page.getByRole('dialog', { name: 'Trotzdem abmelden?' }).getByRole('button', { name: 'Abmelden' }).click()
  await page.getByLabel('Name').fill(`${person} B`)
  await page.getByRole('button', { name: 'Anmelden' }).click()
  await expect(page.getByLabel('Konto und Darstellung')).toBeVisible()
}

test('M-1: Wartende Änderungen von A kommen nach dem Wechsel zu B nicht an', async ({ page, person }) => {
  const { call, building: b } = await two(person)
  await signIn(page, person)
  await page.goto(`/#/b/${b.id}/plan`)
  await panel(page)
  await page.route('**/operations', async (r) => { await new Promise((d) => setTimeout(d, 2500)); await r.continue().catch(() => undefined) })
  for (const value of ['2,55', '2,60', '2,65']) {
    await page.getByLabel('Raumhöhe').fill(value)
    await page.getByLabel('Raumhöhe').press('Enter')
  }
  await change(page, person)
  await page.waitForTimeout(6000)
  const now = await call('GET', `/v1/buildings/${b.id}`)
  expect([now.revision, now.model.levels[0].defaultHeight.value]).toEqual([b.revision, b.model.levels[0].defaultHeight.value])
})

test('M-1: Ein laufender Upload von A endet mit dem Abmelden', async ({ page, person }) => {
  const { call, project } = await two(person)
  await signIn(page, person)
  await page.goto(`/#/p/${project.id}`)
  const sent = []
  page.on('request', (r) => /\/complete$/.test(r.url()) && sent.push(r.url()))
  await page.route('**/v1/uploads/**', async (r) => { await new Promise((d) => setTimeout(d, 2500)); await r.continue().catch(() => undefined) })
  await page.getByLabel('Grundriss hochladen').setInputFiles({ name: 'a.png', mimeType: 'image/png', buffer: PNG })
  await expect(page.getByText('Datei wird hochgeladen …')).toBeVisible()
  await change(page, person)
  await page.waitForTimeout(3500)
  expect(sent).toEqual([])
  expect((await call('GET', `/v1/projects/${project.id}/assets`)).items.filter((a) => a.status !== 'pending')).toEqual([])
})
