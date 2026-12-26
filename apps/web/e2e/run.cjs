// Startet Testserver, Build und Vorschau und danach Playwright. Weitere Argumente gehen an Playwright.
// Mit --serve bleiben die Server zum Ausprobieren stehen; E2E_REAL=1 benutzt die laufende Umgebung aus infra/dev.
const { spawn } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')

const web = path.resolve(__dirname, '..')
const out = path.join(web, 'node_modules/.e2e')
const python = process.env.IMMO_PYTHON ?? 'python3'
const [api, port] = [Number(process.env.E2E_API_PORT ?? 8110), Number(process.env.E2E_PORT ?? 4180)]
const real = process.env.E2E_REAL === '1' // gegen die laufende Umgebung aus infra/dev
const env = { ...process.env, PORT: String(api), E2E_URL: `http://127.0.0.1:${port}` }
if (real) (env.IMMO_API ??= 'http://127.0.0.1:8000', env.IMMO_DEV_TOKEN_URL ??= 'http://127.0.0.1:8090/nur-entwicklung/token')
else (env.IMMO_API = `http://127.0.0.1:${api}`, env.IMMO_DEV_TOKEN_URL = `${env.IMMO_API}/nur-entwicklung/token`)
env.E2E_API = env.IMMO_API
const vite = path.join(web, 'node_modules/vite/bin/vite.js')
const children = []
const start = (command, args, stdio = 'ignore') => {
  const child = spawn(command, args, { cwd: web, env, stdio })
  children.push(child)
  return child
}
const done = (child) => new Promise((resolve) => child.once('exit', (code) => resolve(code ?? 1)))
async function up(url) {
  for (let i = 0; i < 100; i++) {
    if (await fetch(url).then(() => true, () => false)) return
    await new Promise((r) => setTimeout(r, 100))
  }
  throw new Error(`${url} antwortet nicht`)
}

/** Referenzwohnung aus den Modellhilfen der Unit-Tests. */
async function seed() {
  const { createServer } = await import('vite')
  const server = await createServer({ root: web, configFile: false, server: { middlewareMode: true }, appType: 'custom', logLevel: 'error', optimizeDeps: { noDiscovery: true } })
  const { reference } = await server.ssrLoadModule('/test/plan.ts')
  fs.mkdirSync(out, { recursive: true })
  fs.writeFileSync(path.join(out, 'reference.json'), JSON.stringify(reference()))
  await server.close()
}

async function main() {
  const [args, serve] = [process.argv.slice(2).filter((a) => !['--serve', '--messung'].includes(a)), process.argv.includes('--serve')]
  if (!real) start(python, ['-B', path.join(__dirname, 'server.py')], ['ignore', 'ignore', 'inherit'])
  const built = await done(spawn(process.execPath, [vite, 'build', '--mode', 'e2e', '--logLevel', 'warn'], { cwd: web, env, stdio: 'inherit' }))
  if (built) return built
  await seed()
  start(process.execPath, [vite, 'preview', '--mode', 'e2e', '--outDir', 'node_modules/.e2e-dist', '--port', String(port), '--strictPort'])
  await Promise.all([up(`${env.E2E_API}/v1/me`), up(env.E2E_URL)])
  if (serve) return console.log(`App: ${env.E2E_URL}  Testserver: ${env.E2E_API}`), new Promise(() => undefined)
  const config = process.argv.includes('--messung') ? 'messung.config.cjs' : 'playwright.config.cjs'
  return done(start('playwright', ['test', '-c', path.join(__dirname, config), ...args], 'inherit'))
}
const stop = (code) => {
  for (const c of children) c.kill()
  process.exit(code)
}
process.on('SIGINT', () => stop(130)).on('SIGTERM', () => stop(143))
main().then(stop, (e) => (console.error(e), stop(1)))
