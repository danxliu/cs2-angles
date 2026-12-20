import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const webDir = process.cwd();
const apiDir = path.join(webDir, 'src', 'app', 'api');
const backupDir = path.join(webDir, '.api-static-bak');
const outDir = path.join(webDir, 'out');
const basePath = process.env.NEXT_PUBLIC_BASE_PATH ?? '/cs2-angles';

let moved = false;
try {
  if (fs.existsSync(backupDir)) {
    throw new Error(`Backup directory already exists at ${backupDir}. Restore it before rebuilding.`);
  }
  if (fs.existsSync(apiDir)) {
    fs.renameSync(apiDir, backupDir);
    moved = true;
  }

  const nextBin = path.join(webDir, 'node_modules', 'next', 'dist', 'bin', 'next');
  const result = spawnSync(process.execPath, [nextBin, 'build'], {
    cwd: webDir,
    stdio: 'inherit',
    env: {
      ...process.env,
      STATIC_EXPORT: '1',
      NEXT_PUBLIC_STATIC: '1',
      NEXT_PUBLIC_BASE_PATH: basePath,
    },
  });

  if (result.status !== 0) {
    process.exitCode = result.status ?? 1;
  } else {
    fs.writeFileSync(path.join(outDir, '.nojekyll'), '', 'utf8');
    console.log(`Static export ready in ${outDir} (basePath=${basePath || '/'})`);
  }
} finally {
  if (moved && fs.existsSync(backupDir)) {
    fs.renameSync(backupDir, apiDir);
  }
}
