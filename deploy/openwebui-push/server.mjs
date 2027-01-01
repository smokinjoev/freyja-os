import http from 'node:http';
import { readFile } from 'node:fs/promises';
import { Readable } from 'node:stream';
const origin = process.env.PUBLIC_ORIGIN;
if (!origin || new URL(origin).protocol !== 'https:') throw new Error('PUBLIC_ORIGIN must be HTTPS');
const env = JSON.parse(await readFile(new URL('./public-config.json', import.meta.url)));
const SW = await readFile(new URL('./upstream/web/oc-sw.js', import.meta.url), 'utf8');
const PAGE = await readFile(new URL('./upstream/web/oc-push.js', import.meta.url), 'utf8');
// Keep upstream's cookie/account/origin checks intact; only its fixed upstream destination changes.
const workerSource = (await readFile(new URL('./upstream/examples/cloudflare-worker/src/index.js', import.meta.url), 'utf8'))
  .replace(/^import .*;$/gm, '').replace('export default', 'return');
const upstreamFetch = (input, init) => {
  const target = new URL(typeof input === 'string' || input instanceof URL ? input : input.url);
  if (target.origin !== origin) throw new Error('Unexpected upstream origin');
  target.protocol = 'http:'; target.host = '127.0.0.1:3001';
  const headers = new Headers(init?.headers || input.headers);
  headers.set('host', new URL(origin).host);
  headers.set('x-forwarded-proto', 'https');
  return fetch(target, { ...init, headers });
};
const worker = new Function('SW', 'PAGE', 'fetch', workerSource)(SW, PAGE, upstreamFetch);
const special = new Set(['/oc-sw.js', '/static/loader.js', '/oc-push-state']);
const server = http.createServer(async (req, res) => {
  if (!special.has(new URL(req.url, origin).pathname)) {
    const proxy = http.request({hostname:'127.0.0.1', port:3001, path:req.url, method:req.method, headers:req.headers}, response => {
      res.writeHead(response.statusCode, response.headers); response.pipe(res);
    });
    proxy.on('error', () => { if (!res.headersSent) res.writeHead(502); res.end(); });
    req.on('aborted', () => proxy.destroy()); req.pipe(proxy); return;
  }
  try {
    let size = 0; const chunks = [];
    for await (const chunk of req) {
      size += chunk.length;
      if (size > 1048576) { res.writeHead(413); res.end(); return; }
      chunks.push(chunk);
    }
    const request = new Request(new URL(req.url, origin), {method:req.method, headers:req.headers,
      ...(!['GET','HEAD'].includes(req.method) ? {body:Buffer.concat(chunks)} : {})});
    const response = await worker.fetch(request, env);
    res.writeHead(response.status, Object.fromEntries(response.headers));
    if (response.body) Readable.fromWeb(response.body).pipe(res); else res.end();
  } catch { if (!res.headersSent) res.writeHead(502); res.end(); }
});
server.on('upgrade', (req, socket, head) => {
  const proxy = http.request({hostname:'127.0.0.1', port:3001, path:req.url, method:req.method, headers:req.headers});
  proxy.on('upgrade', (response, upstream, upstreamHead) => {
    socket.write(`HTTP/1.1 ${response.statusCode} ${response.statusMessage}\r\n` +
      Object.entries(response.headers).map(([k,v]) => `${k}: ${v}\r\n`).join('') + '\r\n');
    if (head.length) upstream.write(head);
    if (upstreamHead.length) socket.write(upstreamHead);
    upstream.on('error', () => socket.destroy()); socket.on('error', () => upstream.destroy());
    socket.on('close', () => upstream.destroy()); upstream.on('close', () => socket.destroy());
    socket.pipe(upstream).pipe(socket);
  });
  proxy.on('response', response => { socket.end(`HTTP/1.1 ${response.statusCode} Rejected\r\nConnection: close\r\n\r\n`); response.resume(); });
  proxy.on('error', () => socket.destroy()); proxy.end();
});
server.listen(3002, '127.0.0.1', () => console.log('Open WebUI push adapter listening on 127.0.0.1:3002'));
