/**
 * Persistent headless physics host.
 * One JSON command per stdin line -> one JSON line on stdout.
 *
 * Commands:
 *   setup  — initialise physics with car verts, part configs, track data, start pose
 *   step   — advance one 1 ms frame with given controls; returns car state
 *   reset  — tear down and re-run the last setup (restores initial state)
 *
 * See polysim/host/protocol.md for the full command/response schema and the
 * 227-byte car-state buffer UNION caveat (pos vs finishFrames overlap).
 */

import { createRequire } from 'module';
import { readFileSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, resolve } from 'path';
import { createInterface } from 'readline';

const __dirname = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(__dirname, '..', '..');

// ── Browser global stubs (required by the emscripten glue) ──────────────────
globalThis.self ??= { location: { href: 'file://' + repoRoot + '/' } };
globalThis.performance ??= { now: () => Date.now() };

// ── Load PolyTrackPhysics factory (CJS glue) ─────────────────────────────────
const require = createRequire(import.meta.url);
const PolyTrackPhysics = require(resolve(repoRoot, 'assets/game/0.6.2/lib/polytrack_physics.js'));
const wasmBinary = readFileSync(resolve(repoRoot, 'assets/game/0.6.2/polytrack_physics.wasm'));

// ── Module-level state ───────────────────────────────────────────────────────
let mod, sp, frame, lastSetup;

// ── Physics state snapshots (for branching search / segment optimization) ─────
// The car + physics world live in the WASM linear memory; between step() calls the C stack is
// unwound, so a copy of the heap (plus the JS frame counter) fully captures the deterministic state.
const _snapshots = new Map();
let _snapId = 0;
function takeSnapshot() {
  const id = ++_snapId;
  _snapshots.set(id, { mem: mod.HEAPU8.slice(), frame });
  return id;
}
function restoreSnapshot(id) {
  const s = _snapshots.get(id);
  if (!s) throw new Error('no snapshot ' + id);
  mod.HEAPU8.set(s.mem);
  frame = s.frame;
}

/**
 * Initialise (or re-initialise) the WASM physics module from a setup descriptor.
 *
 * @param {object} s
 * @param {number}   s.massOffset      - car mass offset (float32)
 * @param {number[]} s.carVerts        - car convex-hull vertices (flat float32 array)
 * @param {Array<{id:number, verts:number[], start?:[number,number,number]}>} s.partConfigs
 * @param {string}   s.trackData       - base64-encoded track binary (19 bytes * numParts)
 * @param {number}   s.numParts        - number of track parts
 * @param {[number,number,number]} s.startPos  - car spawn position [x,y,z]
 * @param {[number,number,number,number]} s.startQuat - car spawn quaternion [x,y,z,w]
 */
async function setup(s) {
  lastSetup = s;
  mod = await PolyTrackPhysics({ wasmBinary });
  const { ccall, HEAPU8, HEAPF32 } = mod;
  const malloc = (n) => ccall('malloc', 'number', ['number'], [n]);

  // 1. Car collision shape
  const cv = Float32Array.from(s.carVerts);
  const cvp = malloc(cv.byteLength);
  HEAPF32.set(cv, cvp >> 2);
  ccall('initializeCarCollisionShape', 'void', ['number', 'number', 'number'],
        [s.massOffset, cvp, cv.length]);
  ccall('free', 'void', ['number'], [cvp]);

  // 2. Track part configurations (one per part type used on the track)
  for (const pc of s.partConfigs) {
    const pv = Float32Array.from(pc.verts);
    const pvp = malloc(pv.byteLength);
    HEAPF32.set(pv, pvp >> 2);
    const st = pc.start || [0, 0, 0];
    // Wire real detector (type/center/size) if present, else -1/zeros
    const detType = (pc.detector != null) ? pc.detector.type : -1;
    const detCX = (pc.detector != null) ? pc.detector.center[0] : 0;
    const detCY = (pc.detector != null) ? pc.detector.center[1] : 0;
    const detCZ = (pc.detector != null) ? pc.detector.center[2] : 0;
    const detSX = (pc.detector != null) ? pc.detector.size[0] : 0;
    const detSY = (pc.detector != null) ? pc.detector.size[1] : 0;
    const detSZ = (pc.detector != null) ? pc.detector.size[2] : 0;
    ccall('addTrackPartConfiguration', 'void',
          ['number','number','number','number',
           'number','number','number','number','number','number',
           'boolean','number','number','number'],
          [pc.id, pvp, pv.length, detType, detCX,detCY,detCZ, detSX,detSY,detSZ, !!pc.hasStart, st[0], st[1], st[2]]);
    ccall('free', 'void', ['number'], [pvp]);
  }

  // 3. Track data buffer (19 bytes/part, little-endian, base64-encoded by caller)
  const td = Buffer.from(s.trackData, 'base64');
  const tp = malloc(td.length);
  HEAPU8.set(td, tp);

  // 4. Mountain vertices (terrain mesh for ground contact)
  //    s.mountainVerts may be an array of floats; default to empty (no mountain).
  const mv = s.mountainVerts ? Float32Array.from(s.mountainVerts) : new Float32Array(0);
  const mp = mv.length > 0 ? malloc(mv.byteLength) : malloc(4);
  if (mv.length > 0) HEAPF32.set(mv, mp >> 2);
  const [mox, moy, moz] = s.mountainOffset || [0, 0, 0];

  // 5. Spawn car
  const [px, py, pz] = s.startPos;
  const [qx, qy, qz, qw] = s.startQuat;
  ccall('createCarModel', 'void',
        ['number','number','number','number','number','number',
         'number','number','number','number','number','number','number','number','number'],
        [1 /* carId */, mp, mv.length, mox, moy, moz,
         tp, s.numParts, px, py, pz, qx, qy, qz, qw]);

  ccall('free', 'void', ['number'], [mp]);
  ccall('free', 'void', ['number'], [tp]);

  // 6. Allocate car-state buffer (227 bytes, reused across steps)
  sp = malloc(227);
  frame = 0;
}

/**
 * Advance one 1 ms physics frame and return the car state.
 *
 * Car-state buffer UNION (227 bytes):
 *   [11]    u8 flags: bit0=started, bit1=finished
 *   [12-13] uint16 frame counter   (valid when NOT finished)
 *   [12-14] 3-byte finishFrames    (valid ONLY when finished; overlaps above)
 *   [14-25] position {x,y,z} f32  (valid ONLY when NOT finished; overlaps finishFrames byte 14)
 *
 * Consumers MUST check `finished`:
 *   - if finished===true:  `finishFrames` is trustworthy; `pos` values are NOT meaningful.
 *   - if finished===false: `pos` is trustworthy; `finishFrames` is NOT meaningful.
 *
 * @param {object} c - controls
 * @param {boolean} [c.up]    - accelerate
 * @param {boolean} [c.right] - steer right
 * @param {boolean} [c.down]  - brake/reverse
 * @param {boolean} [c.left]  - steer left
 * @param {boolean} [c.reset] - reset car to start
 * @returns {{frame:number, pos:[number,number,number], finished:boolean, finishFrames:number, started:boolean}}
 */
function step(c) {
  const { ccall, HEAPU8 } = mod;
  ccall('updateCarModel', 'void',
        ['number','boolean','boolean','boolean','boolean','boolean','number'],
        [1, !!c.up, !!c.right, !!c.down, !!c.left, !!c.reset, sp]);
  frame++;

  // Read the state buffer as a union (see JSDoc above)
  const dv = new DataView(HEAPU8.buffer, sp, 227);
  const flags = dv.getUint8(11);
  const finished = (flags & 0b10) !== 0;

  // finishFrames: 3-byte little-endian at [12-14] (only valid when finished)
  const finishFrames = dv.getUint8(12) | (dv.getUint8(13) << 8) | (dv.getUint8(14) << 16);

  // pos: float32 x/y/z at [14]/[18]/[22] (only valid when NOT finished)
  const pos = [
    dv.getFloat32(14, true),
    dv.getFloat32(18, true),
    dv.getFloat32(22, true),
  ];

  return { frame, pos, finished, finishFrames, started: (flags & 1) !== 0 };
}

/**
 * Run a full input sequence in a fresh simulation and return a summary.
 *
 * Resets to a fresh module (same as re-sending the last setup), replays the
 * provided sparse toggle events up to maxFrames or until the car finishes,
 * then returns a one-shot summary without any per-frame round-trips.
 *
 * @param {object} m
 * @param {Array<[number, string, boolean]>} m.events - sparse input events
 *   as [frame, name, pressed] triples.  name is one of "up","right","down",
 *   "left","reset".  Only frames where an input *changes* need to appear.
 * @param {number} m.maxFrames - hard frame limit; stops before the car finishes
 *   if this is reached first.
 * @returns {{finished:boolean, finish_frame:number|null, frames_run:number,
 *            checkpoints:number, last_pos:[number,number,number]|null}}
 *
 * NOTE: `checkpoints` is read from byte 4 of the car-state buffer and is a
 * best-effort proxy for progress (raw byte, not a popcounted bit-mask).
 * It is only used for DNF progress shaping in the optimizer and is NOT
 * validated by the 49894 regression test.
 */
function rollout(m) {
  setup(lastSetup);                          // fresh module + car (reuses existing setup())
  const cur = {up:false,right:false,left:false,down:false,reset:false};
  const byFrame = new Map();
  for (const [f,name,pressed] of (m.events||[])) {
    if (!byFrame.has(f)) byFrame.set(f, []);
    byFrame.get(f).push([name, pressed]);
  }
  const { ccall, HEAPU8 } = mod;
  const dv = new DataView(HEAPU8.buffer, sp, 227);
  let finished=false, finishFrames=0, checkpoints=0, fr=0;
  for (fr=0; fr<m.maxFrames; fr++) {
    const evs = byFrame.get(fr); if (evs) for (const [n,p] of evs) cur[n]=p;
    ccall('updateCarModel','void',['number','boolean','boolean','boolean','boolean','boolean','number'],
      [1, cur.up, cur.right, cur.down, cur.left, cur.reset, sp]);
    const flags = dv.getUint8(11);
    checkpoints = dv.getUint8(4) & 0xff;       // proxy; popcounted in Python (only used for DNF progress shaping)
    if ((flags & 0b10) !== 0) { finished=true; finishFrames = dv.getUint8(12)|(dv.getUint8(13)<<8)|(dv.getUint8(14)<<16); break; }
  }
  const lastPos = finished ? null : [dv.getFloat32(14,true), dv.getFloat32(18,true), dv.getFloat32(22,true)];
  return { finished, finish_frame: finished ? finishFrames : null, frames_run: fr, checkpoints, last_pos: lastPos };
}

/**
 * Run a sparse input sequence from the CURRENT physics state (caller restores a snapshot first — this
 * does NOT reset), tracking the closest approach to an optional target point. One RPC for a whole
 * segment instead of thousands of per-frame round-trips. Used by the per-segment optimizer.
 */
function segment(m) {
  const cur = { up: false, right: false, left: false, down: false, reset: false };
  const byFrame = new Map();
  for (const [f, name, pressed] of (m.events || [])) {
    if (!byFrame.has(f)) byFrame.set(f, []);
    byFrame.get(f).push([name, pressed]);
  }
  const { ccall, HEAPU8 } = mod;
  const dv = new DataView(HEAPU8.buffer, sp, 227);
  const hasTarget = Array.isArray(m.target);
  const tx = hasTarget ? m.target[0] : 0, ty = hasTarget ? m.target[1] : 0, tz = hasTarget ? m.target[2] : 0;
  let bestD2 = Infinity, bestF = -1, finished = false, finishFrames = 0, fr = 0;
  for (fr = 0; fr < m.maxFrames; fr++) {
    const evs = byFrame.get(fr); if (evs) for (const [n, p] of evs) cur[n] = p;
    ccall('updateCarModel', 'void', ['number','boolean','boolean','boolean','boolean','boolean','number'],
      [1, cur.up, cur.right, cur.down, cur.left, cur.reset, sp]);
    frame++;
    const flags = dv.getUint8(11);
    if ((flags & 0b10) !== 0) { finished = true; finishFrames = dv.getUint8(12)|(dv.getUint8(13)<<8)|(dv.getUint8(14)<<16); break; }
    if (hasTarget) {
      const x = dv.getFloat32(14, true), y = dv.getFloat32(18, true), z = dv.getFloat32(22, true);
      const d2 = (x-tx)*(x-tx) + (y-ty)*(y-ty) + (z-tz)*(z-tz);
      if (d2 < bestD2) { bestD2 = d2; bestF = fr; }
    }
  }
  return { framesToTarget: bestF, minDist: hasTarget ? Math.sqrt(bestD2) : null,
           finished, finishFrame: finished ? finishFrames : null, framesRun: fr };
}

// ── JSON-lines command loop ──────────────────────────────────────────────────
const rl = createInterface({ input: process.stdin });

for await (const line of rl) {
  if (!line.trim()) continue;
  let m;
  try {
    m = JSON.parse(line);
  } catch (e) {
    process.stdout.write(JSON.stringify({ error: 'invalid JSON: ' + String(e.message) }) + '\n');
    continue;
  }
  try {
    if (m.cmd === 'setup') {
      await setup(m);
      process.stdout.write(JSON.stringify({ ok: true }) + '\n');
    } else if (m.cmd === 'reset') {
      if (!lastSetup) throw new Error('no prior setup to reset to');
      await setup(lastSetup);
      process.stdout.write(JSON.stringify({ ok: true }) + '\n');
    } else if (m.cmd === 'step') {
      process.stdout.write(JSON.stringify(step(m)) + '\n');
    } else if (m.cmd === 'rollout') {
      process.stdout.write(JSON.stringify(rollout(m)) + '\n');
    } else if (m.cmd === 'snapshot') {
      process.stdout.write(JSON.stringify({ id: takeSnapshot() }) + '\n');
    } else if (m.cmd === 'restore') {
      restoreSnapshot(m.id);
      process.stdout.write(JSON.stringify({ ok: true }) + '\n');
    } else if (m.cmd === 'segment') {
      process.stdout.write(JSON.stringify(segment(m)) + '\n');
    } else {
      process.stdout.write(JSON.stringify({ error: 'unknown cmd: ' + m.cmd }) + '\n');
    }
  } catch (e) {
    process.stdout.write(JSON.stringify({ error: String(e && e.message || e) }) + '\n');
  }
}
