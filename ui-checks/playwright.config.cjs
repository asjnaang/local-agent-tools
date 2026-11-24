const { defineConfig } = require('@playwright/test');
const fs = require('node:fs');
const chrome = process.env.AGENTIC_MEDIA_CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
if (!fs.existsSync(chrome)) throw new Error('Existing Chrome executable not found; set AGENTIC_MEDIA_CHROME. No browser is downloaded automatically.');
module.exports = defineConfig({
  testDir: './tests',
  outputDir: './artifacts/test-results',
  workers: 1,
  retries: 0,
  updateSnapshots: 'none',
  timeout: 20000,
  expect: { timeout: 5000, toHaveScreenshot: { maxDiffPixels: 0, animations: 'disabled' } },
  reporter: [['json', { outputFile: './artifacts/results.json' }]],
  use: {
    browserName: 'chromium',
    launchOptions: { executablePath: chrome },
    baseURL: 'http://127.0.0.1:4179',
    viewport: { width: 1000, height: 700 },
    deviceScaleFactor: 1,
    colorScheme: 'light',
    locale: 'en-US',
    timezoneId: 'UTC',
    reducedMotion: 'reduce',
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure'
  },
  webServer: {
    command: 'node server.cjs',
    url: 'http://127.0.0.1:4179',
    reuseExistingServer: false,
    timeout: 10000,
    stdout: 'ignore',
    stderr: 'pipe'
  }
});
