/**
 * Anmeldung ohne Identity-Provider, nur für Entwicklung: holt Tokens beim Aussteller aus infra/dev und merkt sich
 * den Namen in einem HttpOnly-Cookie. Der Browser sieht nur kurzlebige Tokens.
 */
import { createHmac, randomBytes, timingSafeEqual } from 'node:crypto'
import type { IncomingMessage, ServerResponse } from 'node:http'
import type { Connect, Plugin } from 'vite'

const ISSUER = process.env.IMMO_DEV_TOKEN_URL ?? 'http://127.0.0.1:8090/nur-entwicklung/token'
const COOKIE = 'immo_dev'

async function session(name: string) {
  const subject = `web:${name}`
  const answer = await fetch(ISSUER, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ subject }),
  })
  if (!answer.ok) throw new Error('Token-Aussteller lehnt ab')
  const { accessToken, expiresIn } = (await answer.json()) as { accessToken: string; expiresIn: number }
  return { name, token: accessToken, expiresIn }
}

async function body(request: IncomingMessage) {
  let text = ''
  for await (const chunk of request) if ((text += chunk).length > 2000) throw new Error('zu gross')
  return JSON.parse(text) as { name?: unknown }
}

function handler(): Connect.NextHandleFunction {
  const cookieKey = randomBytes(32)
  const mac = (name: string) => createHmac('sha256', cookieKey).update(name).digest('base64url')
  const reply = (response: ServerResponse, status: number, value: unknown, cookie?: string) => {
    if (cookie !== undefined) response.setHeader('Set-Cookie', `${COOKIE}=${cookie}; Path=/dev-auth; HttpOnly; SameSite=Strict`)
    response.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' })
    response.end(JSON.stringify(value))
  }
  const remembered = (request: IncomingMessage) => {
    const [name = '', proof = ''] = (request.headers.cookie?.match(/immo_dev=([^;]+)/)?.[1] ?? '').split('.')
    const [a, b] = [Buffer.from(proof), Buffer.from(mac(name))]
    return name && a.length === b.length && timingSafeEqual(a, b) ? Buffer.from(name, 'base64url').toString() : null
  }
  return async (request, response, next) => {
    if (!request.url?.startsWith('/dev-auth/')) return next()
    // eigener Header erzwingt bei fremden Seiten eine (hier abgelehnte) CORS-Vorabfrage
    if (request.method !== 'POST' || request.headers['x-immo-dev'] !== '1') return reply(response, 403, {})
    try {
      if (request.url === '/dev-auth/logout') return reply(response, 200, {}, '; Max-Age=0')
      if (request.url === '/dev-auth/refresh') {
        const name = remembered(request)
        return name ? reply(response, 200, await session(name)) : reply(response, 401, {})
      }
      const { name } = await body(request)
      if (typeof name !== 'string' || !/^[\p{L}\p{N} ._-]{1,60}$/u.test(name)) return reply(response, 422, {})
      const id = Buffer.from(name).toString('base64url')
      return reply(response, 200, await session(name), `${id}.${mac(id)}`)
    } catch {
      return reply(response, 502, {})
    }
  }
}

export const devAuth = (): Plugin => ({
  name: 'immo-dev-auth',
  configureServer: (server) => void server.middlewares.use(handler()),
  configurePreviewServer: (server) => void server.middlewares.use(handler()),
})
