/**
 * Tier 1 — Instantiate PolyTrackPhysics headless in Node.
 *
 * The glue file (lib/polytrack_physics.js) is CJS (module.exports = PolyTrackPhysics).
 * It references `self.location.href` at the top of the factory, so we must stub `self`
 * before requiring the module.
 *
 * We pass { wasmBinary } so the factory never calls fetch() or importScripts().
 */

import { createRequire } from 'module';
import { readFileSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, resolve } from 'path';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);
const repoRoot = resolve(__dirname, '..', '..');

// Stub browser globals that the glue reads at module-parse time or factory-call time.
// The glue does: r = self.location.href; at the start of PolyTrackPhysics().
// We only need self.location.href — the factory checks it but immediately overwrites
// with wasmBinary path if wasmBinary is provided.
if (typeof globalThis.self === 'undefined') {
  globalThis.self = {
    location: { href: 'file://' + repoRoot + '/' },
  };
}
// performance.now() is required by the module at init time
if (typeof globalThis.performance === 'undefined') {
  globalThis.performance = { now: () => Date.now() };
}

const require = createRequire(import.meta.url);
const PolyTrackPhysics = require(resolve(repoRoot, 'assets/game/0.6.2/lib/polytrack_physics.js'));

const wasmBinary = readFileSync(resolve(repoRoot, 'assets/game/0.6.2/polytrack_physics.wasm'));

const mod = await PolyTrackPhysics({ wasmBinary });

console.log('PolyTrackPhysics instantiated');
console.log('Module keys:', Object.keys(mod).sort().join(', '));
