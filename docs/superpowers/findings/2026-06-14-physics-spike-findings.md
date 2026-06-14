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
- **Planned approach (pending harness proof in Task 5):** instantiate the physics in Node via
  `PolyTrackPhysics({ wasmBinary: fs.readFileSync('polytrack_physics.wasm') })` — the glue honors
  `wasmBinary`, so no browser `fetch`/`instantiateStreaming` is needed — OR run
  `simulation_worker.bundle.js` under a Node `self`/`onmessage`/`postMessage` shim and drive it with
  the `targetSimulationFrames` batch mode. Read car state back from its outputs.
- **Determinism check:** identical inputs → byte-identical state trace across two runs.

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
- (filled in Task 7, after the headless-stepping harness proves deterministic stepping)
