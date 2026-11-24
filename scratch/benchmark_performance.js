// Benchmark script with GPU acceleration enabled
const { spawn } = require('child_process');
const http = require('http');

const CHROME_PATH = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const PORT = 9222;
const TARGET_URL = "http://127.0.0.1:5000/";

function getJson(url) {
  return new Promise((resolve, reject) => {
    http.get(url, (res) => {
      let data = '';
      res.on('data', chunk => data += chunk);
      res.on('end', () => {
        try {
          resolve(JSON.parse(data));
        } catch (e) {
          reject(e);
        }
      });
    }).on('error', reject);
  });
}

function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

async function runBenchmark() {
  console.log("=== MACHINE WHISPERER PERFORMANCE BENCHMARK (GPU HW ACCEL) ===");

  const chromeProc = spawn(CHROME_PATH, [
    `--remote-debugging-port=${PORT}`,
    '--headless=new',
    '--enable-gpu',
    '--use-angle=d3d11',
    '--ignore-gpu-blocklist',
    '--disable-frame-rate-limit',
    '--disable-background-timer-throttling',
    '--disable-backgrounding-occluded-windows',
    '--disable-renderer-backgrounding',
    '--window-size=1920,1080',
    '--no-first-run',
    '--no-default-browser-check',
    '--user-data-dir=' + require('os').tmpdir() + '\\chrome_bench_' + Date.now(),
    'about:blank'
  ], { stdio: 'ignore' });

  try {
    let targets = null;
    for (let i = 0; i < 30; i++) {
      try {
        targets = await getJson(`http://127.0.0.1:${PORT}/json/list`);
        if (targets && targets.length > 0) break;
      } catch (e) {
        await sleep(200);
      }
    }

    if (!targets || targets.length === 0) {
      throw new Error("Could not connect to Chrome DevTools Protocol");
    }

    const pageTarget = targets.find(t => t.type === 'page') || targets[0];
    const wsUrl = pageTarget.webSocketDebuggerUrl;

    const ws = new WebSocket(wsUrl);

    let msgId = 1;
    const pending = new Map();

    ws.onmessage = (event) => {
      const data = JSON.parse(event.data);
      if (data.id && pending.has(data.id)) {
        const { resolve, reject } = pending.get(data.id);
        pending.delete(data.id);
        if (data.error) reject(data.error);
        else resolve(data.result);
      }
    };

    await new Promise((resolve, reject) => {
      ws.onopen = resolve;
      ws.onerror = reject;
    });

    function sendCmd(method, params = {}) {
      return new Promise((resolve, reject) => {
        const id = msgId++;
        pending.set(id, { resolve, reject });
        ws.send(JSON.stringify({ id, method, params }));
      });
    }

    await sendCmd('Page.enable');
    await sendCmd('Runtime.enable');
    await sendCmd('Page.navigate', { url: TARGET_URL });

    await sleep(2000);

    // Measure FPS during active continuous rendering (5s)
    const benchScript = `
      (new Promise((resolve) => {
        const frameDeltas = [];
        let last = performance.now();
        const start = performance.now();
        const DURATION = 4000;

        function tick(now) {
          const delta = now - last;
          last = now;
          if (delta > 0 && delta < 500) {
            frameDeltas.push(delta);
          }

          if (now - start < DURATION) {
            requestAnimationFrame(tick);
          } else {
            frameDeltas.sort((a, b) => a - b);
            const sum = frameDeltas.reduce((a, b) => a + b, 0);
            const avgDelta = sum / frameDeltas.length;
            const avgFps = 1000 / avgDelta;
            const p50 = frameDeltas[Math.floor(frameDeltas.length * 0.5)];
            const p95 = frameDeltas[Math.floor(frameDeltas.length * 0.95)];
            const p99 = frameDeltas[Math.floor(frameDeltas.length * 0.99)];
            const min = frameDeltas[0];
            const max = frameDeltas[frameDeltas.length - 1];

            resolve({
              frames: frameDeltas.length,
              avgFps: avgFps.toFixed(2),
              avgDelta: avgDelta.toFixed(2),
              p50: p50.toFixed(2),
              p95: p95.toFixed(2),
              p99: p99.toFixed(2),
              min: min.toFixed(2),
              max: max.toFixed(2),
              jitterCount: frameDeltas.filter(d => d > 20).length,
              memory: window.performance.memory ? (window.performance.memory.usedJSHeapSize / 1048576).toFixed(2) : null
            });
          }
        }
        requestAnimationFrame(tick);
      }))
    `;

    const result = await sendCmd('Runtime.evaluate', {
      expression: benchScript,
      awaitPromise: true,
      returnByValue: true
    });

    console.log("Result:", result.result.value);

    ws.close();
  } finally {
    chromeProc.kill('SIGKILL');
  }
}

runBenchmark().catch(console.error);
