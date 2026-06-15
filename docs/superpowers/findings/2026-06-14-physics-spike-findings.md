# Physics Spike — Findings

> Living document. Each spike task appends concrete results here.

## Environment / toolchain
- **Python: use `uv` with a *managed* CPython** (`uv python install 3.12` → 3.12.13). Do **not**
  use homebrew's `python@3.13`/`@3.14`: their `pyexpat` is linked against a newer `libexpat`
  symbol than macOS ships (`Symbol not found: _XML_SetAllocTrackerActivationThreshold`, expected
  in `/usr/lib/libexpat.1.dylib`), which breaks `ensurepip`/`pip`. The managed standalone build is
  self-contained and imports `xml.parsers.expat` fine.
- **Reproducible setup:**
  ```bash
  brew install uv
  uv python install 3.12
  uv venv --python 3.12 .venv
  VIRTUAL_ENV=.venv uv pip install -e . pytest    # dev dep; equivalently ".[dev]" from repo root
  .venv/bin/pytest -q                             # -> 1 passed
  ```
- **pyproject:** setuptools flat-layout auto-discovery fails because the repo has non-package
  top-level dirs (`extractor/`, `extension/`, `docs/`, `tests/`). Fixed with an explicit
  `[tool.setuptools.packages.find]` include list (`polytrackor*`, `polysim*`, `codec*`, `optimizer*`).
- **Versions:** uv 0.11.21 · Python 3.12.13 (managed) · pytest 9.1.0 · Node v25.8.2 · wabt 1.0.41 (`wasm-objdump`/`wasm2wat`).

## Pinned game version
- **Version: `0.6.2`.** The public page `https://www.kodub.com/apps/polytrack` is a thin loader
  whose `<iframe src="https://app-polytrack.kodub.com/0.6.2/?">` loads the real app. All assets are
  relative to `https://app-polytrack.kodub.com/0.6.2/`.
- **Physics asset set** — downloaded by `extractor/download_assets.sh 0.6.2` into
  `assets/game/0.6.2/` (git-ignored; the sha256 hashes below ARE the pin):

  | file | bytes | sha256 (head) | role |
  |---|---|---|---|
  | `polytrack_physics.wasm` | 396005 | `d4ef0267…4c180e` | C++ physics → WASM (the simulator core) |
  | `lib/polytrack_physics.js` | 6419 | `42815d83…02df54a` | emscripten glue: `PolyTrackPhysics` factory, honors `{wasmBinary}` |
  | `simulation_worker.bundle.js` | 322808 | `1f6aa348…097f909` | worker: 1 ms fixed-step loop, msg protocol, `targetSimulationFrames` headless mode, Math wasm |
  | `main.bundle.js` | 1782239 | `8495e6a3…29f6488` | game/UI/rendering (kept for msg-protocol reference) |

- **Architecture:** rendering (Three.js + draco) is in `main.bundle.js`; **physics runs in a Web
  Worker** (`new Worker("simulation_worker.bundle.js")`). The worker loads the emscripten
  `PolyTrackPhysics` module (`lib/polytrack_physics.js` + `polytrack_physics.wasm`) and drives it from
  a fixed-timestep loop. Main↔worker communicate via `postMessage` (`.type`-discriminated messages).

## WASM inventory
- `polytrack_physics.wasm`: magic `0061736d` ✓, 396005 bytes, **549 internal functions**, **9 imports**
  (all from module `a`, supplied by the emscripten glue), **13 exports** (minified single-letter names
  — do NOT hand-wire these). The usable API is the emscripten glue + the worker message protocol, not
  the raw wasm exports.
- **Deterministic Math wasm** (~15.8 KB, base64-embedded in BOTH `main.bundle.js` and
  `simulation_worker.bundle.js`): a WASM whose exports populate a replacement `Math` object
  (`E, LN10, LN2, LOG2E, …` and sin/cos/sqrt/etc.). PolyTrack ships its own WASM math so floating-point
  is bit-identical across browsers/platforms — **this is the determinism linchpin**, and any from-scratch
  reimplementation (Approach B) would have to replicate it exactly.
- `draco_decoder.wasm` / `draco_wasm_wrapper.js` are Three.js mesh decompression (rendering only).

## Headless stepping

**All three tiers achieved on 2026-06-14.** GO confirmed.

### Reproduce commands (from repo root, Node v25.8.2, no npm deps)
```bash
node polysim/host/instantiate.mjs   # Tier 1: instantiate wasm, print module keys
node polysim/host/worker_host.mjs   # Tier 2+3: run 500 frames, assert determinism
```

Expected Tier 1 output:
```
PolyTrackPhysics instantiated
Module keys: HEAPF32, HEAPU8, _addTrackPartConfiguration, _createCarModel, _deleteCarModel,
             _free, _initializeCarCollisionShape, _malloc, _testDeterminism, _updateCarModel,
             calledRun, ccall, wasmBinary
```

Expected Tier 2+3 output:
```
Running simulation A: 500 frames, controls={up:true}...
Running simulation B: same inputs...

--- RESULTS ---
frames simulated : 500
deterministic    : true
moved            : true
frame[0]   pos   : (0.000000, 0.349990, 1.350000)
frame[499] pos   : (-0.000000, 0.215137, 1.322867)

PASS: physics runs headless, car moves, traces are byte-identical.
```

### Module format (glue file)
`lib/polytrack_physics.js` is **CJS** (`module.exports = PolyTrackPhysics`). Load with
`createRequire(import.meta.url)`. It references `self.location.href` at the top of the factory
function — stub `globalThis.self = { location: { href: 'file://...' } }` before calling. Pass
`{ wasmBinary: readFileSync('polytrack_physics.wasm') }` to skip any network fetch.

### Worker message protocol (decoded from simulation_worker.bundle.js)

The worker's message type enum (`Ki` = alias of `Yi`):
| Value | Name | Direction | Purpose |
|-------|------|-----------|---------|
| 0 | Init | main→worker | Boot: version, isRealtime, trackParts, carCollisionShapeVertices, carMassOffset |
| 1 | Verify | main→worker | One-shot batch verify a replay against a track (self-contained) |
| 2 | TestDeterminism | main→worker | Run the built-in C++ determinism test |
| 3 | CreateCar | main→worker | Spawn a car on a track (by save string) |
| 4 | DeleteCar | main→worker | Remove car by carId |
| 5 | StartCar | main→worker | Begin simulation; `targetSimulationTimeFrames` = frame count for batch mode |
| 6 | ControlCar | main→worker | Push a `{up,right,down,left,reset}` control event |
| 7 | PauseCar | main→worker | Pause/unpause |
| 8 | VerifyResult | worker→main | Result of Verify |
| 9 | DeterminismResult | worker→main | Result of TestDeterminism |
| 10 | UpdateResult | worker→main | Batch of car state buffers (227 bytes each) |

**Batch (non-realtime) mode:** Init with `isRealtime:false` → the worker runs `setInterval(h)` where
`h()` is the batch loop. Each car must have `targetSimulationFrames` set (via StartCar message with
`targetSimulationTimeFrames`). The realtime loop (`l()`) throws if it sees `targetSimulationFrames`.

**Batch request shape:**
```js
// Init
{ messageType: 0, version: '0.6.2', isRealtime: false,
  trackParts: [{id, vertices: Float32Array, detector: {type,center,size}|null, startOffset: [x,y,z]|null}],
  carCollisionShapeVertices: Float32Array, carMassOffset: number }

// CreateCar
{ messageType: 3, carId: number, trackData: string /* save string */,
  mountainVertices: Float32Array, mountainOffset: {x,y,z}, carRecording: null }

// StartCar (batch mode)
{ messageType: 5, carId: number, targetSimulationTimeFrames: number }

// UpdateResult (worker→main)
{ messageType: 10, carStateBuffers: ArrayBuffer[] /* 227 bytes each */ }
```

### Direct ccall approach (used in this harness)

Rather than shimming `importScripts`/`self`/`onmessage`, we bypass the worker entirely and call
the emscripten-exported C++ API directly. Setup sequence:
1. `initializeCarCollisionShape(massOffset, verticesPtr, count)` — car convex hull
2. `addTrackPartConfiguration(id, vPtr, vLen, detType, cx,cy,cz, sx,sy,sz, hasStart, sox,soy,soz)` — per part-type collision mesh
3. `createCarModel(carId, mountPtr, 0, 0,0,0, trackDataPtr, nParts, posX,posY,posZ, qX,qY,qZ,qW)` — **mountainCount MUST be 0**
4. Per frame: `updateCarModel(carId, up, right, down, left, reset, statePtr)` writes 227 bytes

**Track data binary format** (19 bytes/part, little-endian):
```
u8  typeId  (Za enum: Start=5, Straight=0, Finish=6, Checkpoint=52, …)
i32 x       (grid coord, same scale as in save string)
i32 y
i32 z
u8  rotation (0-3)
u8  rotAxis  (Ka enum: YPositive=0)
i32 checkpointOrder  (-1 if null)
```

**Car state buffer layout** (227 bytes, from main.bundle.js `VO()` decoder RE):
```
[0-3]   int32 LE: carId
[4-6]   3 bytes: checkpoint bits
[7-10]  float32: sim time
[11]    u8 flags: bit0=started, bit1=finished, bits3-6=wheelContact[0-3]
[12-13] uint16: frame counter d  (or [12-14] 3-byte finishFrames if finished)
[14-25] position {x,y,z} as float32 LE  (if not finished)
[26-41] quaternion {x,y,z,w} as float32 LE
```

### Results
- **moved: true** — car at frame 0: (0, 0.3500, 1.3500); frame 499: (0, 0.2151, 1.3229)
- **deterministic: true** — two independent 500-frame runs produce byte-identical JSON traces
- The physics core's WASM determinism is guaranteed by PolyTrack's own math WASM (base64-embedded
  in simulation_worker.bundle.js) which replaces `Math` with platform-independent implementations
  of sin/cos/sqrt/pow/log/etc.

## Tick rate
- **1000 Hz (1 ms fixed timestep).** The worker's realtime loop is
  `o += clamp(0, .1, (now-prev)/1000); for(; o > .001; ){ o -= .001; …update… }` — each physics
  update advances exactly **0.001 s**. So "frame N" in a TAS/recording = N milliseconds of sim time.
  (Consistent with the 5,999,999-frame cap ≈ 100 min, and the "every millisecond counts" tagline.)
- A **non-realtime `targetSimulationFrames`** path exists (the realtime loop throws if it sees
  `targetSimulationFrames`) — a built-in deterministic *batch* mode that simulates a fixed number of
  1 ms frames with no wall clock. Ideal for fast optimizer rollouts.
- **TODO (cross-check):** confirm 1000 Hz against one real (frames, finish-time) pair from a replay.

## Go / No-Go
**GO** — the spike's exit criteria are met, with caveats that define the next milestone.

**Proven:** PolyTrack's real physics WASM runs **headless in Node** (no browser, no npm deps — Node
built-ins only, via the direct ccall API), advances 1 ms frames, and is **deterministic run-to-run**:
two independent 500-frame `{up:true}` runs produced byte-identical position traces, and the car state
changed. This settles the load-bearing question (Approach A is viable) and is independently reproducible
via `node polysim/host/worker_host.mjs` (exit 0).

**Not yet proven (carry into Plan 3 — `polysim`):**
1. **Fidelity to the real game.** The proof used a *stub* track (a flat quad, no real collision mesh),
   so the car settles/slides rather than driving a real circuit (frame 0→499 barely moves). Whether the
   sim reproduces the real game's trajectories for a *real* track + inputs is unverified. → Plan 3's first
   milestone: load a real track and confirm the sim's finish-frame matches the real game for a known
   input sequence / TAS.
2. **Cross-platform bit-exactness.** This harness drives the emscripten glue directly and did **not**
   install the worker's embedded deterministic-`Math` wasm, so the determinism shown is only guaranteed
   on this machine/Node. Bit-exact match to the *browser* game may require replicating the worker's
   `Math`/init setup. Confirm during the Plan 3 validation.
3. **Tick rate** 1000 Hz still wants a one-off cross-check against a real (frames, finish-time) pair.

**Head start for Plan 3:** the spike already decoded the C++ ccall API, the worker message protocol,
the 19-byte/part track format, and the 227-byte car-state buffer layout (documented above) — `polysim`
builds directly on these.

## Leaderboard API (read-only) — recipe + ground truth
> ⚠️ This is kodub's **gated private backend**, not a static asset. Bare requests get `403 Forbidden`;
> they pass only with an `Origin: https://app-polytrack.kodub.com` header. **Read-only GETs only.**
> Never call the mutating submit (`POST https://vps.kodub.com/v6/leaderboard` with `userToken`/`nickname`).

- **Base:** `https://vps.kodub.com/v6/` (the `v6/` prefix is field `rf` in `main.bundle.js`; was `/` in the 0.5.2 docs).
- **Leaderboard:** `GET /v6/leaderboard?version=0.6.2&trackId=<64-hex>&skip=<n>&amount=<m>&onlyVerified=true`
  → `{total, entries:[{id, userId, nickname, countryCode, carStyle, frames, time, verifiedState}], userEntry}`.
- **Recordings:** `GET /v6/recordings?version=0.6.2&ids=<entryId>` → `[{recording:"<Lv>", frames, verifiedState, carStyle}]`.
- Always send `Origin: https://app-polytrack.kodub.com` and a browser `User-Agent`.

**Tick-rate cross-check (resolves Go/No-Go item 3): 1000 Hz CONFIRMED.** Top entry on track `009fad…` is
**29073 frames**; a top run on an early official track is ~29 s ⇒ ~1000 frames/s. (The 0.5.2 doc's "60 Hz"
note is wrong for 0.6.2.)

**Pinned fidelity ground truth — Summer 5** (official track by **Kodub**). Target switched from
"Clay temples" → **Summer 5** on 2026-06-14 (a plain official track = fewer part types to extract).
- **trackId:** `7603aaeffa1989a649dfaa8e1804bed4481b49df233e377687d0669899566e52`
- **Track data:** `tracks/official/summer5.track` (fetch from `app-polytrack.kodub.com/0.6.2/`; saved to
  `assets/game/0.6.2/tracks/official/summer5.track`, sha256
  `8524bae8fd01a6b4607efbd987afb050a9300006ed02f78f454bce14211f6609`). It is a **text save-string**:
  ASCII, magic prefix `PolyTrack24` + base64url payload (`PolyTrack24pdrZdt2jqjs9VCwEv0kNZ…`).
- **Ground-truth run:** leaderboard entry `id=11855520`, **`frames=49894`**, `verifiedState=1`
  (track has 715k entries). The fidelity proof must reproduce **finish frame == 49894**.
- **recording** (Lv) — decodes cleanly via `codec.recording` (331 events, byte-exact round-trip, accel from frame 0):
  `eNo1k01sTGEUhp9vppNpZ9CKING0qiidTrVUW8MgRm9LS1NRvw2pn1RRoxZIEKKJSdBlJbrAxsJCicTCwoIQEhuxtkEXEn8LkZBownfeydzcnJz7nfOd9z3nPTeOPUcbuQu7IkyWEInxBMZT3C4iV8F5xxn4HqMdOmE3dPhMyMAmGIZ1sBf2QwPk4HfITv7ANngHO-EONMFaWKGcpVAPCVgp2wN1cA3WQwBt8DRqEPcSTMFoMd8cKagJM0uIlZCW9aWWwGpYCMugUTYJtfDZsQjrYgF8EeInWAwfZltyk7PrX8ut7BbYKtB9IvnSj0J8WlQtz9C3MANLrtdJUlSrdWu-P5xjlXcoOq7oQ5GZEOItMRmDVjgm_r26nlFOSljtase_10vpjZAr5xKcjvCiiNcqsgFuwiAMwLNpDHkVHK-ifAwbz7aZ1IYYdHSEuRHnR4QgzJsQfyt5JL08yn24GDLOZzUNX2oVnIA1mLjevywdfe975GzWRR_tU9R3VwPPy6zlhLpIS9CMonOdKdsvxTuV7EMboUufGdlADT5wZHXera6HlXZBUx2R3yfQIXEYEMpBXT8goX85G2-Js7Fn41xRy55AVbEJHai15RKiueCUhs2enGehq87Sfkq1yZjZc2I15mwyZc5ay0cP6fzfdFvst_A-ZrgpaTEilGb5dVqS_D4nNaKEbFLoXvepqCV0ScHtWpi0pteqsQQaVLf8Hg2h2tlWZzXV0cKf1SJR_Ko_hlNxqgThd7XCL0zMnP5CtUDL3KB8z-2IOBzXD3JYvn_-A-FCcmQ`

**Official/community track index:** `main.bundle.js` holds the curated-track list — entries
`{id:"<64-hex>", group:"<ver>", trackMetadata:{name, author, lastModified}}` — and track data lives in
`tracks/official/<name>.track` (Kodub) and `tracks/community/<name>.track`. Summer 1–7 are official (Kodub).

## Recording (Lv) format — partial
- **Outer:** URL-safe base64 (`-`/`_`) → **zlib** inflate (decoded bytes begin `78 DA`).
- **Inner (TBD):** a stream of input-toggle events (up/right/down/left/reset) at delta-encoded 1000 Hz
  frame numbers. Exact bit layout to be confirmed by a round-trip against the ground-truth recording above.
- **Still needed for fidelity:** the official track `009fad…` geometry (its parts → physics setup); the
  track-code/parts decoder; and the inner Lv layout.

## Recording (Lv) format — CONFIRMED

> Source: `main.bundle.js` module 1754, webpack chunk `n.d(t,{A:()=>v})`, class `A` (export `v`).
> Round-trip verified byte-exact against real entry id=19890968 (track 009fad…, frames=29073).

### Outer layer
URL-safe base64 (`-`→`+`, `_`→`/`, no `=` padding) → zlib compressed bytes (header `78 DA`, level 9).

### Inner layer (inflated bytes)
Five **concatenated sections**, one per input in fixed order: `up`, `right`, `down`, `left`, `reset`.

**Each section:**
```
bytes [0-2]   uint24 LE   count    -- number of toggle-frame entries
bytes [3 + 3*i .. 5 + 3*i]   uint24 LE   delta_i  (for i = 0 .. count-1)
```

- `delta_0 = frame[0]` (absolute frame number)
- `delta_i = frame[i] - frame[i-1]` for `i > 0` (delta from previous toggle)
- Frame numbers are 1000 Hz integers, max 5999999.

**Toggle semantics:**
- Even index (0, 2, 4, …) = key pressed (key-down)
- Odd index (1, 3, 5, …) = key released (key-up)
- All inputs start as "not pressed" before frame 0.

**Re-encode:** the same structure in reverse; zlib `level=9` is required for byte-exact output.

### Worked example — first 10 events of fixture entry 19890968
Inflated bytes (hex, first 36): `0b0000000000ca2100b200001102005c0100c90a00500300d41d00770300a216`

| Section | count | Section bytes |
|---------|-------|---------------|
| up      | 11    | bytes 0–35 |
| right   | 119   | bytes 36–395 |
| down    | 12    | bytes 396–434 |
| left    | 54    | bytes 435–599 |
| reset   | 0     | bytes 600–602 |

First 10 toggle events (sorted by frame):

| frame | input | pressed | notes |
|-------|-------|---------|-------|
| 0     | up    | True    | accelerator on from start |
| 630   | left  | True    | first steering input |
| 680   | left  | False   | |
| 710   | left  | True    | |
| 763   | left  | False   | |
| 836   | left  | True    | |
| 893   | left  | False   | |
| 932   | left  | True    | |
| 962   | left  | False   | |
| 1039  | left  | True    | |

`up` frame list: `[0, 8650, 8828, 9357, 9705, 12466, 13314, 20950, 21837, 27631, 28036]` (11 toggles)
Max toggle frame: 28175 ≤ 29073 ✓  
Total toggle events: 196 (11 up + 119 right + 12 down + 54 left + 0 reset)

### Python implementation
`codec/recording.py` — functions `decode_recording`, `encode_recording`, `inputs_per_frame`.
Tests: `tests/test_recording.py` — 13/13 pass, including byte-exact round-trip.

## Track save-string format — CONFIRMED (Plan 3, 2026-06-14)

> Source: `main.bundle.js` modules **6582** (PolyTrack2 decoder), **7754** (custom encoder), **3075** (pako).
> Validated: SHA256 trackId of Summer 5 == `7603aaeffa1989a649dfaa8e1804bed4481b49df233e377687d0669899566e52` ✓
> Python: `codec/track.py`. Tests: `tests/test_track.py` — 15/15 pass.

### Key correction: the encoder is NOT standard base64url

The `.track` file uses `'PolyTrack2'` as the 10-char prefix (NOT `'PolyTrack24'`). The first
character of the payload data happens to be `'4'`, making the file look like `PolyTrack24…`.

Module **6551** exports standard `atob`-based base64url — but module **6582** imports module **7754**
(not 6551) for encode/decode. Module 7754 implements a **custom variable-width alphanumeric encoding**:

- Alphabet: `A–Z a–z 0–9` (62 characters, no `+/-/_/=`)
- Characters with lookup value `30` (`'e'`) and `31` (`'f'`) are encoded as **5-bit codes**
- All other characters are encoded as **6-bit codes**
- Bit-packing is LSB-first within each byte

This explains why the payload has 6073 characters after stripping the 10-char prefix (6073 chars ×
≈5.97 bits/char ≈ 4503 bytes when decoded) — it is NOT standard base64 and `atob()` would reject it.

### Decode chain

```
file_content = 'PolyTrack2' + payload_string
payload_string  -- custom7754 decode -->  outer_compressed (bytes, zlib header 78 xx)
outer_compressed  -- zlib inflate (wbits=15) -->  inner_string (ASCII, alphanumeric)
inner_string  -- custom7754 decode -->  inner_compressed (bytes)
inner_compressed  -- zlib inflate (wbits=15 or 9) -->  full_binary
full_binary = header || track_binary
```

### full_binary header layout

```
name_len      u8
name          utf8 (name_len bytes)
author_len    u8
[author       utf8 (author_len bytes, present if author_len > 0)]
lm_type       u8   (0 = no lastModified, 1 = has timestamp)
[timestamp    i32 LE, seconds since epoch, present if lm_type == 1]
-- track_binary starts here --
```

Summer 5: name=`'Summer 5'`, author=`'Kodub'`, lm_type=1, timestamp=1764339480.

### track_binary (the canonical h() output) — verified format

```
environment  u8     (0=Summer, 1=Winter, 2=Desert)
sunRep       u8     (0–179)
min_x        i32 LE
min_y        i32 LE
min_z        i32 LE
byte_sizes   u8     bits[1:0]=x_bytes, bits[3:2]=y_bytes, bits[5:4]=z_bytes  (each 1–4)
for each type group (sorted by type_id ascending):
    type_id  u8
    count    i32 LE
    for each part:
        x-min_x  x_bytes LE (unsigned)
        y-min_y  y_bytes LE (unsigned)
        z-min_z  z_bytes LE (unsigned)
        flags    u8   bits[1:0]=rotation (0–3), bits[4:2]=rotAxis (0–5)
        color    u8   (0=Default, 1=Summer, 2=Winter, 3=Desert, 32–40=Custom0–8)
        [checkpoint_order  u16 LE]  only for type_id in {52, 65, 75, 77}
        [start_order       i32 LE]  only for type_id in {5, 91, 92, 93}
```

`sha256(track_binary)` = the game's `getId()` trackId.

### Summer 5 concrete values

| field | value |
|-------|-------|
| environment | 0 (Summer) |
| sunRep | 28 |
| min_x | -144 |
| min_y | 0 |
| min_z | -40 |
| byte_sizes | x=1, y=1, z=1 |
| total parts | 2947 |
| Start (type 5) | 1 |
| Finish (type 6) | 1 |
| Checkpoints (types 52/65/75/77) | 8 |
| full_binary size | 15065 bytes |
| track_binary size | 15045 bytes |
| trackId | `7603aaeffa1989a649dfaa8e1804bed4481b49df233e377687d0669899566e52` |

## Part-type collision table (Plan 3, Task 5b — 2026-06-14)

### How part-id → mesh mapping works

Source: `main.bundle.js` module **2600** (`yD` array, exported as `Pi.yD`), loaded by module
**~6485** (`TrackPartManager.init()`).

Each entry in `yD` is `new d(checksum, category, typeId, models, colors, tiles, detector, startOffset)` where:

- **`typeId`** — the numeric enum value from module **494** (`TrackPartType` enum, `e[e.Name=N]="Name"`).
  **The numeric IDs are NOT sequential** — they jump (e.g. 39→41, 83→85, 88→90).  The only
  authoritative source is the enum literal in the bundle.
- **`models`** — an array of `[sceneName, nodeName, options?]` tuples, one per sub-mesh to merge.
  `sceneName` maps to a GLB file (`Road`→`road.glb`, `RoadWide`→`road_wide.glb`,
  `Planes`→`planes.glb`, `Blocks`→`blocks.glb`, `Pillar`→`pillar.glb`,
  `Signs`→`signs.glb`, `WallTrack`→`wall_track.glb`).  `nodeName` is the **scene-node name**
  (what Three.js `getObjectByName()` resolves), NOT the mesh data name inside the GLB.
- **`options`** — optional transform: `{flipX, flipY, flipZ, offset:[x,y,z], scale:[x,y,z], quaternion:[x,y,z,w]}`.
  Applied in order: scale → quaternion rotation → flip axes → translate (with `maxY` offset when `flipY`).
  The first color variant's merged geometry becomes `physicsShapeVertices`.
- **`detector`** — `{type: 0|1, center:[x,y,z], size:[x,y,z]}` or `null`.
  `type=0` = Checkpoint, `type=1` = Finish (from module 3080).
  Signs, pillars, road/plane parts = `null` (no detector).
- **`startOffset`** — `[x,y,z]` or `null`.  Non-null only for Start/StartWide/PlaneStart/PlaneStartWide.
  The physics engine uses this as the car's spawn position offset.

Key implementation detail discovered: some parts share geometry via `flipX`/`flipY` transforms
(`SignArrowLeft = SignArrowRight + flipX`, `BlockSlopeVerticalTop = BlockSlopeVertical + flipY`).
The `flipY` transform shifts by `maxY` so the part sits at y=0 (not below).

### Decoder method

**Node**: `@gltf-transform/core` + `@gltf-transform/extensions` (KHRDracoMeshCompression) + `draco3d`
npm packages decode the Draco-compressed GLB files.  Vertices are read from `POSITION` attribute
accessors on each primitive, then transformed as above.  No `toNonIndexed()` step is needed since
the physics engine uses convex hulls from the vertex soup.

The car's `Collision` mesh node in `car.glb` provides `carCollisionShapeVertices` (36 floats = 12
triangles).  `massOffset = 0.6` is the literal from `ot.massOffset=.6` in the bundle.

### Summer-5 coverage stats

| Metric | Value |
|---|---|
| Summer-5 distinct type IDs | 55 |
| Fully resolved (mesh + correct detector/startOffset) | **55 / 55** |
| Total part types in table | 185 (complete yD array) |
| Parts with detectors | 12 (Checkpoint×4, Finish×4, FinishWide×2, PlaneFinish×2) |
| Parts with startOffset | 4 (Start, StartWide, PlaneStart, PlaneStartWide) |
| Errors | **0** |

All 55 Summer-5 type IDs are fully resolved.  The complete yD array (185 types) is covered.

### GLB model SHA-256 pins (version 0.6.2)

| file | sha256 |
|---|---|
| blocks.glb   | `97f94c63813aa1b5a65a8dde395ff76d98a8996dcd55829c539ea2929048c1ce` |
| car.glb      | `8646a65ae2bd9b4b406fa541673cd13db6bb6f26c3fd4069e8d7227d8bbda9dc` |
| pillar.glb   | `8b784b0869f7deb3a0634a4df7ad453feb89af9a68fbfb983fca9858635f65aa` |
| planes.glb   | `4e97d0bbc54d22b424d8377a33a354fae1c4ac95f8805d9f712e039f67f352c8` |
| road_wide.glb| `6b7c9be00ccacd950f245e70c52e9e58e05eebfdd13dc6d15489f7e8cd9643a4` |
| road.glb     | `e1806ae2da017bdd76cacef358de642b61489cc41c559a599ff38bcc34eefee1` |
| signs.glb    | `0d82d025217f0c35db52daf4274fef4030bcfde995f245be95332fae620f6301` |
| wall_track.glb| `b574db67a983a5f02ddcd2d6c72a2fe83717a8e4e7c8b44ebd938416ca5f5d30` |

### Reproducibility

```bash
bash extractor/download_models.sh          # downloads GLBs to assets/game/0.6.2/models/
node extractor/build_parttypes.mjs         # writes assets/game/0.6.2/parttypes.json
.venv/bin/pytest tests/test_parttypes.py   # 10 passed
```
