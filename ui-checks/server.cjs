'use strict';
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const body = fs.readFileSync(path.join(__dirname, 'fixture.html'));
const server = http.createServer((req, res) => {
  if (req.url !== '/') { res.writeHead(404).end(); return; }
  res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' });
  res.end(body);
});
server.listen(4179, '127.0.0.1');
process.on('SIGTERM', () => server.close(() => process.exit(0)));
