import 'dotenv/config';
import express from 'express';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createServer as createViteServer } from 'vite';
import { createReadOnlyBridgeRouter } from './server/readOnlyProxy.ts';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

async function startServer() {
  const app = express();
  const port = 3000;

  app.disable('x-powered-by');
  app.set('trust proxy', 1);

  // Same-origin read-only proxy API (no arbitrary URLs, no secrets leaked to client)
  app.use('/api/bridge', createReadOnlyBridgeRouter(process.env));

  if (process.env.NODE_ENV !== 'production') {
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  } else {
    const distPath = path.resolve(__dirname, 'dist');
    app.use(express.static(distPath));
    app.get('*', (_req, res) => {
      res.sendFile(path.join(distPath, 'index.html'));
    });
  }

  app.listen(port, '0.0.0.0', () => {
    console.log(`BTC / 15 paper terminal listening on http://localhost:${port}`);
  });
}

startServer().catch((err) => {
  console.error('Failed to start BTC / 15 server:', err);
  process.exit(1);
});
