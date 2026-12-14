import { constants } from 'node:fs';
import { open } from 'node:fs/promises';
import { parseResearch } from '../src/domain/research.ts';

export function researchReader(env: NodeJS.ProcessEnv, clock = Date.now) {
  if (env.BTC15_RESEARCH !== '1') return undefined;
  const file = env.BTC15_RESEARCH_FILE;
  return async () => {
    if (!file) return { samples: [], comparisons: [], synthetic: false };
    const handle = await open(file, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
    try {
      const stat = await handle.stat();
      if (!stat.isFile() || stat.size > 4_194_304) throw Error('Invalid export');
      const buffer = Buffer.alloc(stat.size + 1);
      const { bytesRead } = await handle.read(buffer);
      if (bytesRead !== stat.size) throw Error('Changed export');
      return parseResearch(JSON.parse(buffer.toString('utf8', 0, bytesRead)), clock());
    } finally {
      await handle.close();
    }
  };
}
