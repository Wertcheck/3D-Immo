const fs = require('node:fs')
const path = require('node:path')
const { test: base, expect } = require('playwright/test')

const API = process.env.E2E_API
let count = 0

/** Jeder Test hat eine eigene Person und prüft nebenbei auf Seitenfehler und CSP-Verstösse. */
exports.test = base.extend({
  person: async ({ page }, use, info) => {
    const person = `E2E ${info.project.name} ${info.workerIndex} ${++count} ${Date.now()}`
    const errors = []
    page.on('pageerror', (e) => errors.push(`Seitenfehler: ${e.message}`))
    page.on('console', (m) => /Content Security Policy|Uncaught|Warning:|unique "key"/.test(m.text()) && errors.push(m.text()))
    await use(person)
    expect(errors).toEqual([])
  },
})
exports.expect = expect

exports.signIn = async (page, person) => {
  await page.goto('/')
  await page.getByLabel('Name').fill(person)
  await page.getByRole('button', { name: 'Anmelden' }).click()
  await expect(page.getByRole('heading', { name: 'Übersicht' })).toBeVisible()
}

/** Direkter Zugriff auf den Testserver als dieselbe Person. */
exports.client = async (person) => {
  const { accessToken } = await (await fetch(process.env.IMMO_DEV_TOKEN_URL, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ subject: `web:${person}` }) })).json()
  const raw = (method, url, body, extra = {}) => fetch(API + url, { method, headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json', ...extra }, ...(body ? { body: JSON.stringify(body) } : {}) })
  const call = async (method, url, body) => {
    const r = await raw(method, url, body)
    if (!r.ok) throw new Error(`${method} ${url}: ${r.status} ${await r.text()}`)
    return r.status === 204 ? null : r.json()
  }
  return Object.assign(call, { raw })
}
/** Organisation, Projekt und Gebäude, auf Wunsch mit der Referenzwohnung. */
exports.building = async (call, { reference = true } = {}) => {
  const org = await call('POST', '/v1/organizations', { name: 'Testbüro' })
  const project = await call('POST', `/v1/organizations/${org.id}/projects`, { name: 'Gartenstraße 12' })
  let building = await call('POST', `/v1/projects/${project.id}/buildings`, { name: 'Wohnung 3. OG' })
  const seed = JSON.parse(fs.readFileSync(path.join(__dirname, '../node_modules/.e2e/reference.json'), 'utf8'))
  if (reference) for (let i = 0; i < seed.operations.length; i += 100)
    building = await call('POST', `/v1/buildings/${building.id}/operations`, { baseRevision: building.revision, operations: seed.operations.slice(i, i + 100) })
  return { org, project, building, seed }
}

/** Ein Grundriss als Bild: aus dem Testserver oder aus E2E_PLAN. */
exports.samplePlan = async () => process.env.E2E_PLAN ? fs.readFileSync(process.env.E2E_PLAN) : Buffer.from(await (await fetch(`${process.env.E2E_API}/test/plan.png`)).arrayBuffer())

/** Klickt oder tippt an eine Stelle des Plans in mm. */
const spot = (page, x, y) => page.locator('.canvas > svg').evaluate(async (svg, [x, y]) => {
  // eine Werkzeugleiste kann die Leinwand gerade verschieben: zwei Bilder abwarten
  for (let i = 0; i < 3; i++) await new Promise(requestAnimationFrame)
  const box = svg.getBoundingClientRect()
  const [s, , , , tx, ty] = svg.querySelector(':scope > g[transform^="matrix"]').getAttribute('transform').slice(7, -1).split(' ').map(Number)
  return { x: box.x + x * s + tx, y: box.y - y * s + ty }
}, [x, y])
exports.spot = spot
exports.tap = async (page, x, y) => {
  const p = await spot(page, x, y)
  if (base.info().project.use.hasTouch) await page.touchscreen.tap(p.x, p.y)
  else await page.mouse.click(p.x, p.y)
}
exports.tool = (page, name) => page.getByRole('navigation', { name: 'Werkzeuge' }).getByRole('button', { name, exact: true }).click()

/** Auf dem Handy liegen die Angaben in einer einblendbaren Leiste. */
exports.panel = async (page, open = true) => {
  if (base.info().project.name !== 'handy') return
  const toggle = page.getByRole('button', { name: /^(Details|Ausblenden)$/ })
  await expect(toggle).toBeVisible()
  if ((await toggle.textContent() === 'Details') === open) await toggle.click()
}

const shots = process.env.E2E_SHOTS
exports.shot = async (page, name) => {
  if (!shots) return
  await page.waitForTimeout(350)
  await page.screenshot({ path: path.join(shots, `${name}-${base.info().project.name}.png`) })
}

/** Küche gelöscht, dann kommt an ihrer Stelle eine Wand mit Tür aus einem Plan ohne Maßstab. */
exports.returned = async (page, person) => {
  const call = await exports.client(person)
  let { building: b } = await exports.building(call)
  const meta = { provenance: { method: 'manual', createdAt: '2027-01-01T00:00:00Z' }, confidence: 1, verification: 'user_confirmed' }
  const v = (value) => ({ value, ...meta })
  const run = async (...operations) => (b = await call('POST', `/v1/buildings/${b.id}/operations`, { baseRevision: b.revision, operations }))
  const outline = [[4200, 4000], [5800, 4000], [5800, 4700], [4200, 4700]].map(([x, y]) => ({ x, y }))
  await run({ op: 'AddElement', levelId: b.model.levels[0].id, element: { type: 'fixed_element', id: 'kueche', existence: meta, kind: v('kitchen'), outline: v(outline), height: v(900), baseHeight: v(0) } })
  await run({ op: 'DeleteElement', elementId: 'kueche' })
  await call('POST', `/test/buildings/${b.id}/returned`)
  b = await call('GET', `/v1/buildings/${b.id}`)
  await exports.signIn(page, person)
  const at = (ref) => ({ ref: 'node', nodeId: ref })
  const calibrate = { op: 'CalibrateScale', levelId: 'L9', measurementId: 'mass', first: at('na'), second: at('nb'), value: 1600 }
  const level = async () => (await call('GET', `/v1/buildings/${b.id}`)).model.levels.find((l) => l.id === 'L9')
  return { b, run, calibrate, level, call }
}

/** Der Server legt an, die Antwort geht einmal verloren. */
exports.loseAnswer = (page, url) => {
  let lost = false
  return page.route(url, async (r) => {
    if (lost || r.request().method() !== 'POST') return r.fallback()
    lost = true
    await r.fetch()
    await r.abort()
  })
}
