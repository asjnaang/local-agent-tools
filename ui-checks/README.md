# Local UI checks

This is a synthetic, local-only browser fixture for the media pipeline. It does not scan applications, connect to an emulator, or modify the user's Catalog application.

## Run

```sh
cd ui-checks
npm ci --ignore-scripts --no-audit --no-fund
node check.cjs
```

`node check.cjs` prints one JSON summary and exits 0 on success, 1 on test or startup failure. It keeps the full Playwright JSON, logs, traces and failure screenshots in `artifacts/`. `npm run check` adds npm's normal header around that JSON.

Tests use the already installed `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`. Set `AGENTIC_MEDIA_CHROME` to another trusted Chromium-family executable when necessary. No browser is downloaded automatically. The dependency is pinned to `@playwright/test` 1.65.0 with a lockfile; installation disables package lifecycle scripts.

The fixture server listens only on `127.0.0.1:4179`, rejects other paths, and exits with the test runner. An occupied port fails instead of reusing another service.

## Checks

- Source project shows the project field and hides installed-app controls.
- Installed mode shows two synthetic application choices and updates the displayed bundle ID.
- Two screenshot assertions compare each mode against committed reference images.
- The fixture draws its select arrows in CSS to keep platform-specific native glyphs out of the pixel comparison.

Normal checks never update reference screenshots. After inspecting an intended UI change, deliberately run `npm run baseline` to update them and review the resulting image diff. Keep Chrome version, macOS, fonts, viewport, device scale and rendering environment consistent; screenshots can differ after OS/browser changes. Pixel agreement alone does not establish functional correctness.

## Reuse in a real project

Use that project's existing Playwright tests, dependencies and app server. Save repeatable assertions once; subsequent checks should return concise results and relevant failure artifacts. Use accessibility/DOM queries for navigation and state; screenshots remain necessary for layout, clipping, canvas and visual review. Do not infer success in the user's application from this fixture's result.

For a source-controlled native Mac application, use its existing XCTest/XCUITest target through `xcodebuild test` and attach targeted screenshots to its result bundle. This repository has no native app test target. Screen-recording and Accessibility permissions may need human approval; this fixture grants neither.
