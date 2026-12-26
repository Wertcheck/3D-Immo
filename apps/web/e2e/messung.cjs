// Bildrate der Referenzwohnung (rund 100 m², 60 Objekte): `npm run e2e -- --messung`
const { test, expect, signIn, client, building, shot } = require('./help.cjs')

test('Bildrate', async ({ page, person }) => {
  test.setTimeout(180_000)
  const call = await client(person)
  const { building: b, seed } = await building(call)
  const { id } = await call('POST', `/v1/buildings/${b.id}/variants`, { name: 'Referenz' })
  let count = 0
  let revision = 0
  const apply = async (operations) => {
    const state = await call('POST', `/v1/variants/${id}/operations`, { baseRevision: revision, operations })
    ;[revision, count] = [state.variant.revision, state.resolved.objects.length]
  }
  for (const s of seed.spaces) await apply((await call('POST', `/v1/variants/${id}/suggest`, { spaceId: s.id, wishes: { style: 'scandinavian' } })).operations)
  const { items } = await call('GET', '/v1/catalog')
  const small = items.filter((i) => ['chair', 'plant', 'picture', 'cabinet', 'shelf'].includes(i.shape)).sort((x, y) => x.width.default * x.depth.default - y.width.default * y.depth.default)
  for (let n = 0; count < 60 && n < 400; n++) {
    const item = small[n % small.length]
    await apply([{ type: 'AddFurniture', id: `mess_${n}_xxxxxxxx`, spaceId: seed.spaces[n % seed.spaces.length].id, itemId: item.id, anchor: { at: 'wall' } }]).catch(() => null)
  }
  expect(count).toBeGreaterThanOrEqual(60)
  await page.addInitScript(() => {
    window.calls = [0, 0]
    for (const name of ['drawElements', 'drawArrays']) {
      const old = WebGL2RenderingContext.prototype[name]
      WebGL2RenderingContext.prototype[name] = function (...a) {
        window.calls[0]++
        window.calls[1] += (name === 'drawArrays' ? a[2] : a[1]) / 3
        return old.apply(this, a)
      }
    }
  })
  await signIn(page, person)
  await page.goto(`/#/b/${b.id}/einrichten`)
  await expect(page.locator('.piece').first()).toBeVisible()
  await shot(page, '90-messung-plan')
  const measure = (walk) => page.evaluate(async (walking) => {
    const canvas = document.querySelector('.scene canvas')
    const r = canvas.getBoundingClientRect()
    const fire = (type, x) => canvas.dispatchEvent(new PointerEvent(type, { bubbles: true, pointerId: 1, pointerType: 'mouse', button: 0, buttons: 1, clientX: x, clientY: r.y + r.height / 2 }))
    canvas.setPointerCapture = canvas.releasePointerCapture = () => undefined
    const frame = () => new Promise(requestAnimationFrame)
    const gl = canvas.getContext('webgl2')
    const debug = gl.getExtension('WEBGL_debug_renderer_info')
    if (walking) document.body.dispatchEvent(new KeyboardEvent('keydown', { code: 'ArrowLeft', bubbles: true }))
    else fire('pointerdown', r.x + 200)
    const times = []
    await frame()
    window.calls = [0, 0]
    let last = await frame()
    const from = last
    let drawn = 0
    for (let i = 1; performance.now() - from < 6000; i++) {
      if (!walking) fire('pointermove', r.x + 200 + i * 2)
      const now = await frame()
      // nur Bilder zählen, in denen wirklich gezeichnet wurde
      if (window.calls[0] === drawn) continue
      drawn = window.calls[0]
      times.push(now - last)
      last = now
    }
    if (walking) document.body.dispatchEvent(new KeyboardEvent('keyup', { code: 'ArrowLeft', bubbles: true }))
    else fire('pointerup', r.x)
    const sorted = times.sort((a, b) => a - b)
    return { bilder: times.length, 'Bilder/s': +(1000 * times.length / (last - from)).toFixed(1), 'Median ms': +sorted[times.length >> 1].toFixed(1), 'p95 ms': +sorted[Math.floor(times.length * 0.95)].toFixed(1),
      'Aufrufe je Bild': Math.round(window.calls[0] / times.length), 'Dreiecke je Bild': Math.round(window.calls[1] / times.length), groesse: `${canvas.width}x${canvas.height}`, grafik: debug ? gl.getParameter(debug.UNMASKED_RENDERER_WEBGL) : '?' }
  }, walk)
  for (const [name, text] of [['3D', 'von aussen'], ['Rundgang', 'Rundgang'], ['Abend', 'Rundgang abends']]) {
    if (name === 'Abend') await page.getByRole('button', { name: 'Tag' }).click()
    else await page.locator('.options').getByRole('button', { name, exact: true }).click()
    await page.waitForTimeout(1500)
    await shot(page, `91-messung-${name}`)
    console.log(`${count} Objekte, ${text}:`, JSON.stringify(await measure(name !== '3D')))
  }
})
