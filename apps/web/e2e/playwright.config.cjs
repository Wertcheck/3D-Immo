const { defineConfig } = require('playwright/test')

module.exports = defineConfig({
  testDir: __dirname, testMatch: '*.spec.cjs', outputDir: '../node_modules/.e2e/results', workers: 3, fullyParallel: true, timeout: 45_000, reporter: 'list',
  expect: { timeout: 8000 },
  use: { actionTimeout: 8000, baseURL: process.env.E2E_URL, trace: 'off', video: 'off', screenshot: 'off', locale: 'de-DE', launchOptions: { args: ['--enable-unsafe-swiftshader'] } },
  projects: [
    { name: 'desktop', use: { viewport: { width: 1360, height: 850 } } },
    { name: 'handy', use: { viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 } },
  ],
})
