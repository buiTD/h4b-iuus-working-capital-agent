// Round-robin proxy: simulates Vercel serverless instances that each own a separate /tmp app DB.
// Usage: node rr-proxy.mjs <listenPort> <backendPort1> <backendPort2> ...
import http from "node:http";
const targets = process.argv.slice(3).map(Number);
let i = 0;
http.createServer((req, res) => {
  const port = targets[i++ % targets.length];
  const p = http.request({ host: "127.0.0.1", port, path: req.url, method: req.method, headers: req.headers }, (r) => {
    res.writeHead(r.statusCode, { ...r.headers, "x-instance": String(port) }); r.pipe(res);
  });
  p.on("error", (e) => { res.writeHead(502); res.end(String(e)); });
  req.pipe(p);
}).listen(Number(process.argv[2]));
