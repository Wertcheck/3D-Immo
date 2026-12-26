import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'
import { devAuth } from './tools/dev-auth.ts'

/** Für den ausliefernden Webserver (README); `vite preview` benutzt dieselben Werte. */
const SECURITY_HEADERS = {
  'Content-Security-Policy': [
    "default-src 'none'", "script-src 'self'", "style-src 'self'", "img-src 'self' blob:", "font-src 'self'",
    "connect-src 'self'", "base-uri 'none'", "form-action 'none'", "frame-ancestors 'none'",
  ].join('; '),
  'Referrer-Policy': 'no-referrer',
  'X-Content-Type-Options': 'nosniff',
  'X-Robots-Tag': 'noindex',
}

export default defineConfig(({ command, mode }) => {
  // Entwicklungsanmeldung nur im Dev-Server und im E2E-Build, nie im normalen Build
  const dev = command === 'serve' && mode !== 'production' || mode === 'e2e'
  const proxy = { '/v1': { target: process.env.IMMO_API ?? 'http://127.0.0.1:8000' } }
  return {
    plugins: [react(), ...(dev ? [devAuth()] : [])],
    resolve: {
      alias: { '#login': fileURLToPath(new URL(dev ? './src/auth/dev.ts' : './src/auth/none.ts', import.meta.url)) },
    },
    server: { host: 'localhost', port: 5173, proxy },
    preview: { host: '127.0.0.1', port: 4173, proxy, headers: SECURITY_HEADERS },
    build: { outDir: mode === 'e2e' ? 'node_modules/.e2e-dist' : 'dist', emptyOutDir: true, chunkSizeWarningLimit: 1000 },
    test: { include: ['test/**/*.test.ts'], environment: 'node' },
  }
})
