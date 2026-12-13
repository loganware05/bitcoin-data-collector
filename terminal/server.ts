import 'dotenv/config';
import express from 'express';
import path from 'node:path';
import { createReadOnlyBridgeRouter } from './server/readOnlyProxy.ts';
import { experimentReader } from './server/experiment.ts';
import { paperDirectory, PaperTracker } from './server/paperTracker.ts';
import { createReportReader, collectorRouter, loopbackGuard, tickDirectories } from './server/collector.ts';

async function startServer() {
  const app = express();
  const local = process.argv.includes('--collector');
  const port = Number(process.env.PORT || (local ? 4315 : 3000));
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('Invalid PORT');
  app.disable('x-powered-by');
  let startTracker: (() => void) | undefined;
  if (local) {
    if (process.env.BTC_SHARED_PREVIEW === 'true' || process.env.APP_URL?.includes('ais-pre-')) {
      throw new Error('Local reports cannot be served in a shared preview.');
    }
    app.use(loopbackGuard(port));
    const roots = tickDirectories(process.env);
    const reports = createReportReader(roots);
    const directory = paperDirectory(process.env);
    let tracker: PaperTracker | null = null;
    if (directory) startTracker = () => {
      try {
        const worker = new PaperTracker(directory, reports);
        tracker = worker;
        void worker.tick();
        setInterval(() => void worker.tick(), 10_000).unref();
      } catch {
        console.error('Paper tracker unavailable. Check the private ledger directory.');
      }
    };
    app.use('/api/bridge', collectorRouter(roots, Date.now, undefined, reports,
      directory ? () => tracker : undefined, experimentReader(process.env)));
  } else {
    app.set('trust proxy', 1);
    app.use('/api/bridge', createReadOnlyBridgeRouter(process.env));
  }
  if (local || process.argv.includes('--production') || process.env.NODE_ENV === 'production') {
    const dist = path.join(import.meta.dirname, 'dist');
    app.use(express.static(dist));
    app.get('*', (_req, res) => res.sendFile(path.join(dist, 'index.html')));
  } else {
    const { createServer } = await import('vite');
    const vite = await createServer({ server: { middlewareMode: true }, appType: 'spa' });
    app.use(vite.middlewares);
  }
  app.listen(port, local ? '127.0.0.1' : '0.0.0.0', () => {
    startTracker?.();
    console.log(`BTC / 15 paper terminal listening on http://127.0.0.1:${port}`);
  });
}

startServer().catch((err) => {
  console.error('Failed to start BTC / 15 server:', err.message);
  process.exit(1);
});
