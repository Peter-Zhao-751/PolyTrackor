/**
 * Tier 2 & 3 — Drive physics headless via direct ccall, prove determinism.
 *
 * Strategy: bypass the worker/message-protocol complexity entirely and call
 * the WASM C++ API directly via mod.ccall(). This is cleaner than shimming
 * the worker's importScripts/self/onmessage environment.
 *
 * C++ API (from worker source RE):
 *   initializeCarCollisionShape(massOffset:f32, verticesPtr:i32, count:i32) -> void
 *   addTrackPartConfiguration(id, vPtr, vLen, detType, cx,cy,cz, sx,sy,sz,
 *                              hasStart:bool, sox,soy,soz) -> void
 *   createCarModel(carId, mountainPtr, mountainCount, mountOffX,Y,Z,
 *                  trackDataPtr, numberOfParts, posX,Y,Z, quatX,Y,Z,W) -> void
 *   updateCarModel(carId, up, right, down, left, reset, statePtr:i32) -> void
 *   deleteCarModel(carId) -> void
 *   testDeterminism() -> bool
 *
 * Track data binary format (19 bytes/part, little-endian):
 *   u8  typeId   (Za enum: Start=5, Straight=0, etc.)
 *   i32 x        (grid coord)
 *   i32 y
 *   i32 z
 *   u8  rotation (0-3)
 *   u8  rotAxis  (Ka: YPositive=0)
 *   i32 checkpointOrder  (-1 if null)
 *
 * Car state buffer: 227 bytes written by updateCarModel.
 * Buffer layout (from main.bundle.js VO() decoder RE):
 *   [0-3]   int32 LE: carId
 *   [4-6]   3 bytes: checkpoint bits
 *   [7-10]  float32: time
 *   [11]    byte: flags (bit0=started, bit1=finished, bits3-6=wheelContact[0-3])
 *   [12-13] uint16: d (if not finished)
 *   [14-25] position {x,y,z} as float32 LE  (empirically verified)
 *   [26-41] quaternion {x,y,z,w} as float32 LE
 *
 * Start transform for Za.Start at grid (0,0,0), rotation=0, axis=YPositive:
 *   position = (0*5 + 0, 0*5 + 0.35, 0*5 + 1.35) = (0, 0.35, 1.35)
 *   quaternion = eo[0][0] * fromEuler(0,PI,0) = identity * 180degY = (0,1,0,0)
 *
 * IMPORTANT: mountainCount MUST be 0. Passing any non-zero count with a stub
 * buffer causes a WASM assertion crash (C++ validates mountain mesh data).
 *
 * Usage:
 *   node polysim/host/worker_host.mjs
 *
 * Exits 0 on PASS (deterministic=true AND moved=true), 1 on FAIL.
 */

import { createRequire } from 'module';
import { readFileSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, resolve } from 'path';

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);
const repoRoot = resolve(__dirname, '..', '..');

// ── Browser global stubs ────────────────────────────────────────────────────
// The glue reads self.location.href at factory-call time (before wasmBinary check).
if (typeof globalThis.self === 'undefined') {
  globalThis.self = { location: { href: 'file://' + repoRoot + '/' } };
}
if (typeof globalThis.performance === 'undefined') {
  globalThis.performance = { now: () => Date.now() };
}

// ── Load PolyTrackPhysics factory ───────────────────────────────────────────
// The glue is CJS (module.exports = PolyTrackPhysics).
const require = createRequire(import.meta.url);
const PolyTrackPhysics = require(
  resolve(repoRoot, 'assets/game/0.6.2/lib/polytrack_physics.js')
);
const wasmBinary = readFileSync(
  resolve(repoRoot, 'assets/game/0.6.2/polytrack_physics.wasm')
);

// ── Helpers ─────────────────────────────────────────────────────────────────

/**
 * Read position from the 227-byte car state buffer produced by updateCarModel.
 * Layout: [0-3] carId | [4-6] cpBits | [7-10] timeF32 | [11] flags |
 *         [12-13] d(uint16) | [14-17] pos.x | [18-21] pos.y | [22-25] pos.z
 */
function readPosition(heapU8, statePtr) {
  const v = new DataView(heapU8.buffer, statePtr + 14, 12);
  return { x: v.getFloat32(0, true), y: v.getFloat32(4, true), z: v.getFloat32(8, true) };
}

/**
 * Run nFrames of 1ms physics steps with constant controls.
 * Returns an array of [x, y, z] positions per frame.
 * Each call instantiates a fresh WASM module to guarantee isolation.
 */
async function runSimulation(controls, nFrames) {
  const mod = await PolyTrackPhysics({ wasmBinary });
  const { ccall, HEAPU8, HEAPF32 } = mod;

  // 1. initializeCarCollisionShape — minimal convex hull (8 vertices of a car-shaped box)
  const carVerts = new Float32Array([
    -0.5, 0.0, -1.0,   0.5, 0.0, -1.0,   0.5, 0.6, -1.0,  -0.5, 0.6, -1.0,
    -0.5, 0.0,  1.0,   0.5, 0.0,  1.0,   0.5, 0.6,  1.0,  -0.5, 0.6,  1.0,
  ]);
  const cvp = ccall('malloc', 'number', ['number'], [carVerts.byteLength]);
  HEAPF32.set(carVerts, cvp >> 2);
  ccall('initializeCarCollisionShape', 'void', ['number', 'number', 'number'],
        [0.0, cvp, carVerts.length]);
  ccall('free', 'void', ['number'], [cvp]);

  // 2. addTrackPartConfiguration for Za.Start = 5
  //    Minimal flat quad (2 triangles = 6 vertices) as collision mesh.
  //    The car still dynamics-simulates with no accurate track collision, but
  //    the C++ track-part registry lookup succeeds.
  //    startOffset = (0, 0.35, 1.35) from the lo() constructor in worker source.
  const partVerts = new Float32Array([
    -2.5, 0, -2.5,   2.5, 0, -2.5,   2.5, 0,  2.5,
    -2.5, 0, -2.5,   2.5, 0,  2.5,  -2.5, 0,  2.5,
  ]);
  const pvp = ccall('malloc', 'number', ['number'], [partVerts.byteLength]);
  HEAPF32.set(partVerts, pvp >> 2);
  ccall('addTrackPartConfiguration', 'void',
        ['number','number','number','number',
         'number','number','number','number','number','number',
         'boolean','number','number','number'],
        [5 /* Za.Start */, pvp, partVerts.length,
         -1 /* no detector */, 0, 0, 0, 0, 0, 0,
         true /* hasStartOffset */, 0, 0.35, 1.35]);
  ccall('free', 'void', ['number'], [pvp]);

  // 3. Build 19-byte track data buffer: one Start tile at grid (0,0,0)
  //    Format: u8 typeId | i32 x | i32 y | i32 z | u8 rotation | u8 rotAxis | i32 checkpointOrder
  const trackBuf = Buffer.alloc(19);
  let off = 0;
  trackBuf.writeUInt8(5, off); off += 1;        // Za.Start = 5
  trackBuf.writeInt32LE(0, off); off += 4;       // x = 0
  trackBuf.writeInt32LE(0, off); off += 4;       // y = 0
  trackBuf.writeInt32LE(0, off); off += 4;       // z = 0
  trackBuf.writeUInt8(0, off); off += 1;         // rotation = 0
  trackBuf.writeUInt8(0, off); off += 1;         // rotAxis = Ka.YPositive = 0
  trackBuf.writeInt32LE(-1, off); off += 4;      // checkpointOrder = -1 (null)

  const tp = ccall('malloc', 'number', ['number'], [trackBuf.length]);
  HEAPU8.set(trackBuf, tp);

  // 4. Mountain vertices — MUST pass count=0. Non-zero count with stub data crashes.
  const mp = ccall('malloc', 'number', ['number'], [4]);

  // 5. createCarModel
  //    Start position/quaternion from getStartTransform() for Za.Start at (0,0,0) rot=0:
  //      position = (0*5+0, 0*5+0.35, 0*5+1.35) = (0, 0.35, 1.35)
  //      quaternion = eo[YPositive=0][rot=0] * fromEuler(0,PI,0)
  //                 = identity * (0,1,0,0) = (0,1,0,0)
  ccall('createCarModel', 'void',
        ['number','number','number','number','number','number',
         'number','number','number','number','number','number','number','number','number'],
        [1 /* carId */,
         mp, 0 /* mountainPtr, mountainCount=0 */,
         0, 0, 0 /* mountainOffset */,
         tp, 1 /* trackDataPtr, numberOfParts=1 */,
         0, 0.35, 1.35 /* position */,
         0, 1, 0, 0 /* quaternion x,y,z,w */]);
  ccall('free', 'void', ['number'], [mp]);
  ccall('free', 'void', ['number'], [tp]);

  // 6. Simulate nFrames at 1 ms/step
  const sp = ccall('malloc', 'number', ['number'], [227]);
  const trace = [];
  const { up = false, right = false, down = false, left = false, reset = false } = controls;

  for (let f = 0; f < nFrames; f++) {
    ccall('updateCarModel', 'void',
          ['number','boolean','boolean','boolean','boolean','boolean','number'],
          [1, up, right, down, left, reset, sp]);
    const pos = readPosition(HEAPU8, sp);
    trace.push([pos.x, pos.y, pos.z]);
  }

  ccall('deleteCarModel', 'void', ['number'], [1]);
  ccall('free', 'void', ['number'], [sp]);
  return trace;
}

// ── Main ───────────────────────────────────────────────────────────────────
const N_FRAMES = 500; // 500 ms of simulation time

console.log(`Running simulation A: ${N_FRAMES} frames, controls={up:true}...`);
const traceA = await runSimulation({ up: true }, N_FRAMES);

console.log(`Running simulation B: same inputs...`);
const traceB = await runSimulation({ up: true }, N_FRAMES);

// ── Assertions ─────────────────────────────────────────────────────────────
const jsonA = JSON.stringify(traceA);
const jsonB = JSON.stringify(traceB);
const deterministic = jsonA === jsonB;

const frame0 = traceA[0];
const frameN = traceA[N_FRAMES - 1];
// Position must change by more than floating-point noise
const moved = frame0.some((v, i) => Math.abs(v - frameN[i]) > 1e-6);

// ── Report ─────────────────────────────────────────────────────────────────
console.log();
console.log('--- RESULTS ---');
console.log(`frames simulated : ${N_FRAMES}`);
console.log(`deterministic    : ${deterministic}`);
console.log(`moved            : ${moved}`);
console.log(`frame[0]   pos   : (${frame0.map(v => v.toFixed(6)).join(', ')})`);
console.log(`frame[499] pos   : (${frameN.map(v => v.toFixed(6)).join(', ')})`);

if (deterministic && moved) {
  console.log('\nPASS: physics runs headless, car moves, traces are byte-identical.');
  process.exit(0);
} else if (!moved) {
  console.error('\nFAIL: car state did not change — physics may not be initialised correctly.');
  process.exit(1);
} else {
  console.error('\nFAIL: traces differ between runs — not deterministic.');
  process.exit(1);
}
