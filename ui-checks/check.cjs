'use strict';
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const path = require('node:path');
const root = __dirname;
const artifacts = path.join(root, 'artifacts');
fs.mkdirSync(artifacts, { recursive: true });
const resultPath = path.join(artifacts, 'results.json');
if (fs.existsSync(resultPath)) fs.unlinkSync(resultPath);
const run = spawnSync(process.execPath, [require.resolve('@playwright/test/cli'), 'test'], { cwd: root, encoding: 'utf8', timeout: 120000 });
fs.writeFileSync(path.join(artifacts, 'last-run.log'), (run.stdout || '') + (run.stderr || '') + (run.error ? String(run.error) : ''));
let report;
try { report = JSON.parse(fs.readFileSync(resultPath, 'utf8')); } catch { report = {}; }
const stats = report.stats || {};
const failures = [];
function collect(suites) {
  for (const suite of suites || []) {
    for (const spec of suite.specs || []) {
      for (const test of spec.tests || []) {
        if (test.status !== 'expected') failures.push({ title: spec.title, status: test.status, message: (test.results?.at(-1)?.error?.message || '').replace(/\u001b\[[0-9;]*m/g, '').slice(0, 1000) });
      }
    }
    collect(suite.suites);
  }
}
collect(report.suites);
console.log(JSON.stringify({ passed: run.status === 0 && !run.error, expected: stats.expected || 0, unexpected: stats.unexpected || 0, skipped: stats.skipped || 0, duration_ms: stats.duration || 0, failures, report: resultPath, log: path.join(artifacts, 'last-run.log'), error: run.error ? String(run.error) : undefined }));
process.exit(run.status === 0 && !run.error ? 0 : 1);
