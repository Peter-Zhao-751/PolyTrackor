# polysim — Python Wrapper + Real-Track Fidelity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a Python `polysim` that drives PolyTrack's real headless physics, and prove **fidelity** — load a real official track + a real recording and reproduce the game's exact finish frame.

**Architecture:** Reuse Plan 1's proven Node ccall harness behind a persistent **Node physics server** (stdin/stdout JSON-lines); a Python `PolySim` client spawns it and exposes `reset/step/state`. Decode a real **track code** and a real **recording (`Lv`)** — both formats live in minified `main.bundle.js` and need a short read-out — then assert the sim's finish frame equals a leaderboard run's known frame count.

**Tech Stack:** Python 3.12 (uv venv, pytest), Node v25 (physics host, no npm deps), `zlib`/`base64` (stdlib) for recordings. Builds on `main` (Plan 1 merged).

> ⚠️ **Investigation honesty note:** Tasks 4 and 5 require reading minified `main.bundle.js` (the `Lv` recording codec and the track-code decoder). Their *commands and success criteria* are concrete; their *exact bit layouts* are discovered, not assumed. Do not hardcode a layout you haven't confirmed against a real round-trip.

> 🔒 **ToS guard:** Read-only network only (download static assets; one read-only `GET` of a public leaderboard entry for a ground-truth recording). **Never** call a mutating/submission endpoint.

> **Reference:** `docs/superpowers/findings/2026-06-14-physics-spike-findings.md` documents the ccall API, the 19-byte/part track format, the 227-byte car-state buffer, the worker message protocol, and the 1000 Hz timestep. Read it first.

> ✅ **STATUS / RESUME POINT (2026-06-14):** **Tasks 1–4 DONE and merged to `main`** (all tested):
> Task 1 Node physics server (`polysim/host/server.mjs`), Task 2 Python `PolySim` bridge (`polysim/bridge.py`),
> Tasks 3+4 the `Lv` recording decoder (`codec/recording.py`, byte-exact round-trip, 13 tests). Ground truth
> acquired + pinned in findings: **official track Summer 5** (`tracks/official/summer5.track`, trackId
> `7603aaef…`), top run entry `11855520`, **frames = 49894** (recording decodes cleanly, 331 events).
> Leaderboard/recordings API recipe + 1000 Hz confirmation are in findings. (`summer5.track` is downloaded to
> `assets/game/0.6.2/tracks/official/`.)
>
> **Remaining: Tasks 5 (track geometry), 6 (fidelity), 7 (API).** Task 5 is now better-scoped than originally
> written: official-track collision meshes come straight from the **GLB models** (`models/road.glb`,
> `blocks.glb`, `planes.glb`, `car.glb` — draco-compressed; fetch from `app-polytrack.kodub.com/0.6.2/models/`;
> the low-poly model vertices ARE the collision mesh — there is NO hull/simplification step). So Task 5 =
> download + draco-decode the GLBs → map part-id → mesh → decode the official track's **save string** (another
> RE like `Lv`, in `main.bundle.js`) → assemble the `setup` payload the Node server consumes. Then Task 6
> feeds the 331-event Summer 5 recording and asserts sim finish-frame == **49894**. Start a fresh branch off `main`.
>
> Note: `summer5.track` is a `PolyTrack24`-prefixed base64url **save string** — that's the format Task 5's
> track-code decoder must crack (find the `PolyTrack24` decoder in `main.bundle.js`).

---

### Task 1: Node physics server (persistent stdin/stdout)

**Files:**
- Create: `polysim/host/server.mjs`
- Create: `polysim/host/protocol.md` (documents the JSON-lines protocol)

Refactor the proven `polysim/host/worker_host.mjs` setup into a long-lived server: read one JSON command per line on stdin, write one JSON result per line on stdout.

- [ ] **Step 1: Write the server**

`polysim/host/server.mjs`:
```javascript
// Persistent headless physics host. One JSON command per stdin line -> one JSON line on stdout.
// Commands:
//   {"cmd":"setup","carVerts":[...],"massOffset":0,"partConfigs":[{id,verts:[...],hasStart,start:[x,y,z]}],
//      "trackData":"<base64 of 19-byte/part buffer>","numParts":N,"startPos":[x,y,z],"startQuat":[x,y,z,w]}
//   {"cmd":"step","up":bool,"right":bool,"down":bool,"left":bool,"reset":bool}  -> {frame,pos:[x,y,z],finished,finishFrames,started}
//   {"cmd":"reset"}  (re-runs last setup, fresh module)
import { createRequire } from 'module';
import { readFileSync } from 'fs';
import { fileURLToPath } from 'url';
import { dirname, resolve } from 'path';
import { createInterface } from 'readline';

const __dirname = dirname(fileURLToPath(import.meta.url));
const repoRoot = resolve(__dirname, '..', '..');
globalThis.self ??= { location: { href: 'file://' + repoRoot + '/' } };
globalThis.performance ??= { now: () => Date.now() };
const require = createRequire(import.meta.url);
const PolyTrackPhysics = require(resolve(repoRoot, 'assets/game/0.6.2/lib/polytrack_physics.js'));
const wasmBinary = readFileSync(resolve(repoRoot, 'assets/game/0.6.2/polytrack_physics.wasm'));

let mod, sp, frame, lastSetup;

async function setup(s) {
  lastSetup = s;
  mod = await PolyTrackPhysics({ wasmBinary });
  const { ccall, HEAPU8, HEAPF32 } = mod;
  const malloc = (n) => ccall('malloc', 'number', ['number'], [n]);
  // car collision shape
  const cv = Float32Array.from(s.carVerts);
  const cvp = malloc(cv.byteLength); HEAPF32.set(cv, cvp >> 2);
  ccall('initializeCarCollisionShape', 'void', ['number','number','number'], [s.massOffset, cvp, cv.length]);
  ccall('free', 'void', ['number'], [cvp]);
  // track part configs
  for (const pc of s.partConfigs) {
    const pv = Float32Array.from(pc.verts);
    const pvp = malloc(pv.byteLength); HEAPF32.set(pv, pvp >> 2);
    const st = pc.start || [0,0,0];
    ccall('addTrackPartConfiguration', 'void',
      ['number','number','number','number','number','number','number','number','number','number','boolean','number','number','number'],
      [pc.id, pvp, pv.length, -1, 0,0,0, 0,0,0, !!pc.hasStart, st[0],st[1],st[2]]);
    ccall('free', 'void', ['number'], [pvp]);
  }
  // track data
  const td = Buffer.from(s.trackData, 'base64');
  const tp = malloc(td.length); HEAPU8.set(td, tp);
  const mp = malloc(4);
  const [px,py,pz] = s.startPos, [qx,qy,qz,qw] = s.startQuat;
  ccall('createCarModel', 'void',
    ['number','number','number','number','number','number','number','number','number','number','number','number','number','number','number'],
    [1, mp, 0, 0,0,0, tp, s.numParts, px,py,pz, qx,qy,qz,qw]);
  ccall('free', 'void', ['number'], [mp]); ccall('free', 'void', ['number'], [tp]);
  sp = malloc(227); frame = 0;
}

function step(c) {
  const { ccall, HEAPU8 } = mod;
  ccall('updateCarModel', 'void', ['number','boolean','boolean','boolean','boolean','boolean','number'],
    [1, !!c.up, !!c.right, !!c.down, !!c.left, !!c.reset, sp]);
  frame++;
  const dv = new DataView(HEAPU8.buffer, sp, 227);
  const flags = dv.getUint8(11);
  const finished = (flags & 0b10) !== 0;
  const finishFrames = dv.getUint8(12) | (dv.getUint8(13) << 8) | (dv.getUint8(14) << 16);
  return { frame, pos: [dv.getFloat32(14, true), dv.getFloat32(18, true), dv.getFloat32(22, true)],
           finished, finishFrames, started: (flags & 1) !== 0 };
}

const rl = createInterface({ input: process.stdin });
for await (const line of rl) {
  if (!line.trim()) continue;
  const m = JSON.parse(line);
  try {
    if (m.cmd === 'setup') { await setup(m); process.stdout.write(JSON.stringify({ ok: true }) + '\n'); }
    else if (m.cmd === 'reset') { await setup(lastSetup); process.stdout.write(JSON.stringify({ ok: true }) + '\n'); }
    else if (m.cmd === 'step') { process.stdout.write(JSON.stringify(step(m)) + '\n'); }
    else process.stdout.write(JSON.stringify({ error: 'unknown cmd' }) + '\n');
  } catch (e) { process.stdout.write(JSON.stringify({ error: String(e && e.message || e) }) + '\n'); }
}
```

- [ ] **Step 2: Smoke-test the server by hand**

Run (from repo root):
```bash
printf '%s\n' \
  '{"cmd":"setup","carVerts":[-0.5,0,-1,0.5,0,-1,0.5,0.6,-1,-0.5,0.6,-1,-0.5,0,1,0.5,0,1,0.5,0.6,1,-0.5,0.6,1],"massOffset":0,"partConfigs":[{"id":5,"verts":[-2.5,0,-2.5,2.5,0,-2.5,2.5,0,2.5,-2.5,0,-2.5,2.5,0,2.5,-2.5,0,2.5],"hasStart":true,"start":[0,0.35,1.35]}],"trackData":"BQAAAAAAAAAAAAAAAAD/////","numParts":1,"startPos":[0,0.35,1.35],"startQuat":[0,1,0,0]}' \
  '{"cmd":"step","up":true}' \
  '{"cmd":"step","up":true}' | node polysim/host/server.mjs
```
Expected: a `{"ok":true}` line then two state lines with a `pos` array. (The `trackData` above is the base64 of the one-Start-tile 19-byte buffer from Plan 1.)

- [ ] **Step 3: Document the protocol**

Write `polysim/host/protocol.md` describing each command and the state fields (frame, pos, finished, finishFrames, started), citing the 227-byte buffer layout from the findings doc.

- [ ] **Step 4: Commit**

```bash
git add polysim/host/server.mjs polysim/host/protocol.md
git commit -m "feat(polysim): persistent Node physics host with JSON-lines protocol"
```

---

### Task 2: Python bridge (`PolySim`)

**Files:**
- Create: `polysim/bridge.py`
- Create: `tests/test_bridge.py`

- [ ] **Step 1: Write the failing test** (mirrors Plan 1's determinism proof, but from Python)

`tests/test_bridge.py`:
```python
from polysim.bridge import PolySim

# One Start tile at (0,0,0); base64 of the 19-byte track buffer from Plan 1.
STUB_SETUP = dict(
    carVerts=[-0.5,0,-1, 0.5,0,-1, 0.5,0.6,-1, -0.5,0.6,-1, -0.5,0,1, 0.5,0,1, 0.5,0.6,1, -0.5,0.6,1],
    massOffset=0.0,
    partConfigs=[dict(id=5, verts=[-2.5,0,-2.5, 2.5,0,-2.5, 2.5,0,2.5, -2.5,0,-2.5, 2.5,0,2.5, -2.5,0,2.5],
                      hasStart=True, start=[0,0.35,1.35])],
    trackData="BQAAAAAAAAAAAAAAAAD/////", numParts=1, startPos=[0,0.35,1.35], startQuat=[0,1,0,0],
)

def _trace(controls, n):
    sim = PolySim()
    sim.setup(STUB_SETUP)
    t = [tuple(sim.step(**controls)["pos"]) for _ in range(n)]
    sim.close()
    return t

def test_headless_runs_and_is_deterministic():
    a = _trace(dict(up=True), 500)
    b = _trace(dict(up=True), 500)
    assert a == b                        # determinism
    assert a[0] != a[-1]                 # the car moved
```

- [ ] **Step 2: Run it, verify it fails**

Run: `.venv/bin/pytest tests/test_bridge.py -q`
Expected: FAIL (`ModuleNotFoundError: polysim.bridge`).

- [ ] **Step 3: Implement the bridge**

`polysim/bridge.py`:
```python
"""Python client for the Node physics host (polysim/host/server.mjs)."""
import json
import subprocess
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
_SERVER = _REPO / "polysim" / "host" / "server.mjs"


class PolySim:
    def __init__(self) -> None:
        self._p = subprocess.Popen(
            ["node", str(_SERVER)],
            cwd=str(_REPO),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True, bufsize=1,
        )

    def _rpc(self, msg: dict) -> dict:
        assert self._p.stdin and self._p.stdout
        self._p.stdin.write(json.dumps(msg) + "\n")
        self._p.stdin.flush()
        line = self._p.stdout.readline()
        if not line:
            raise RuntimeError("physics host died: " + (self._p.stderr.read() if self._p.stderr else ""))
        out = json.loads(line)
        if "error" in out:
            raise RuntimeError(out["error"])
        return out

    def setup(self, setup: dict) -> None:
        self._rpc({"cmd": "setup", **setup})

    def step(self, *, up=False, right=False, down=False, left=False, reset=False) -> dict:
        return self._rpc({"cmd": "step", "up": up, "right": right, "down": down, "left": left, "reset": reset})

    def reset(self) -> None:
        self._rpc({"cmd": "reset"})

    def close(self) -> None:
        if self._p.poll() is None:
            self._p.terminate()
            self._p.wait(timeout=5)
```

- [ ] **Step 4: Run it, verify it passes**

Run: `.venv/bin/pytest tests/test_bridge.py -q`
Expected: PASS (2 assertions; ~1-2 s for 1000 steps over the pipe).

- [ ] **Step 5: Commit**

```bash
git add polysim/bridge.py tests/test_bridge.py
git commit -m "feat(polysim): Python PolySim bridge over the Node physics host"
```

---

### Task 3: Recording (`Lv`) codec — recon the exact layout

**Files:**
- Modify: `docs/superpowers/findings/2026-06-14-physics-spike-findings.md` (append `## Recording (Lv) format`)

This is **investigation** — produce a precise spec before writing the decoder in Task 4.

- [ ] **Step 1: Locate the `Lv` codec in the bundle**

Run:
```bash
J=assets/game/0.6.2/main.bundle.js
grep -oE '.{60}(inflate|deflate|pako|Inflate|Deflate).{60}' "$J" | head
grep -oE '.{40}fromCharCode.{80}' "$J" | head
```
Find the encode/decode routines for the recording string. Identify: the base64 variant (URL-safe?), the compression (raw deflate vs zlib), and the per-event binary layout (how the 5 input ids map to bits, and how delta-frames are encoded — fixed width or varint).

- [ ] **Step 2: Confirm with a real round-trip**

Get one real recording string (Task 5 provides a fixture, or grab one now via a read-only leaderboard GET). Decode it by hand in `node -e`/`python` using the layout you inferred; re-encode; confirm you get the identical string back. Only a clean round-trip confirms the layout.

- [ ] **Step 3: Write the spec into findings**

Append a `## Recording (Lv) format` section: base64 variant, compression, exact event layout (bit fields), and the delta-frame encoding — with one worked example (input string → decoded toggle list).

- [ ] **Step 4: Commit**

```bash
git add docs/superpowers/findings/2026-06-14-physics-spike-findings.md
git commit -m "docs(codec): reverse-engineer the Lv recording format"
```

---

### Task 4: Recording decoder (`codec/recording.py`)

**Files:**
- Create: `codec/__init__.py` (empty)
- Create: `codec/recording.py`
- Create: `tests/test_recording.py`

- [ ] **Step 1: Write the failing test** (uses the worked example recorded in Task 3's findings)

`tests/test_recording.py`:
```python
from codec.recording import decode_recording, inputs_per_frame

# Replace REAL_LV and EXPECTED_TOGGLES with the worked example from the Task 3 findings section.
REAL_LV = "<paste the real recording string from the Task 3 findings worked example>"
EXPECTED_TOGGLES = None  # e.g. [(0, "up", True), (412, "up", False), ...] from findings

def test_decode_matches_worked_example():
    toggles = decode_recording(REAL_LV)
    assert toggles == EXPECTED_TOGGLES

def test_inputs_per_frame_expands_toggles():
    # up pressed at frame 0, released at frame 3 -> frames 0,1,2 have up=True
    frames = inputs_per_frame([(0, "up", True), (3, "up", False)], total_frames=4)
    assert frames[0]["up"] and frames[2]["up"] and not frames[3]["up"]
```

> The implementer fills `REAL_LV`/`EXPECTED_TOGGLES` from the Task 3 findings worked example — they are concrete values produced there, not guesses.

- [ ] **Step 2: Run it, verify it fails**

Run: `.venv/bin/pytest tests/test_recording.py -q`
Expected: FAIL (`ModuleNotFoundError: codec.recording`).

- [ ] **Step 3: Implement the decoder per the Task 3 spec**

`codec/recording.py` — implement `decode_recording(lv: str) -> list[tuple[int,str,bool]]` (URL-safe base64 → inflate → parse toggle events per the confirmed layout) and `inputs_per_frame(toggles, total_frames) -> list[dict]` (expand toggles into per-frame `{up,right,down,left,reset}` booleans by carrying state forward). Use stdlib `base64` and `zlib` only.

- [ ] **Step 4: Run it, verify it passes**

Run: `.venv/bin/pytest tests/test_recording.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add codec/__init__.py codec/recording.py tests/test_recording.py
git commit -m "feat(codec): decode Lv recordings into per-frame inputs"
```

---

### Task 5: Real track + ground-truth recording

**Files:**
- Create: `codec/track.py`
- Create: `tests/fixtures/ground_truth.json` (the pinned fidelity fixture)
- Modify: findings doc (append `## Track code format`)

This is **investigation + code**: decode a real official track into the physics' part-configs + 19-byte track data, and capture a ground-truth run.

- [ ] **Step 1: Find an official track + a ground-truth run (read-only)**

Recon the official track codes (in `main.bundle.js`) and the leaderboard API (read-only `GET`; see the API notes in `htmlunblockedgames/polytrack-0.5.2-clean/API.md`). Capture, for ONE official track: its track code/save-string, one leaderboard recording (`Lv` string), and that run's **frame count** (the finish time in frames). Save all three to `tests/fixtures/ground_truth.json`.

- [ ] **Step 2: Reverse-engineer the track-code → parts decoding**

In `main.bundle.js`, find how a track save-string decodes into parts (`type`, grid `x,y,z`, `rotation`, `rotAxis`, `checkpointOrder`) and how each part type maps to its collision mesh + start offset (the inputs to `addTrackPartConfiguration`) and the 19-byte track-data record (per the findings format). Append a `## Track code format` section to findings with the layout + a worked example.

- [ ] **Step 3: Implement `codec/track.py`**

Implement `decode_track(code: str) -> Track` where `Track` exposes everything `server.mjs`'s `setup` needs: `partConfigs` (id, verts, hasStart, start), the base64 `trackData`, `numParts`, and the start `pos`/`quat`. Reuse the per-part-type collision meshes discovered in Step 2 (extract them once into a data table in this module).

- [ ] **Step 4: Test the decoder structurally**

`tests/test_track.py`: assert `decode_track(<fixture code>)` returns the expected number of parts, that the first part is the Start tile (id 5) with the start transform from Plan 1 `(0,0.35,1.35)` / quat `(0,1,0,0)`, and that `trackData` is `19 * numParts` bytes.

- [ ] **Step 5: Commit**

```bash
git add codec/track.py tests/test_track.py tests/fixtures/ground_truth.json docs/superpowers/findings/2026-06-14-physics-spike-findings.md
git commit -m "feat(codec): decode official track codes into physics setup; pin ground-truth fixture"
```

---

### Task 6: Fidelity validation (the milestone)

**Files:**
- Create: `polysim/fidelity.py`
- Create: `tests/test_fidelity.py`

- [ ] **Step 1: Write the failing test**

`tests/test_fidelity.py`:
```python
import json
from pathlib import Path
from polysim.fidelity import run_recording_on_track

FIX = json.loads((Path(__file__).parent / "fixtures" / "ground_truth.json").read_text())

def test_sim_reproduces_real_game_finish_frame():
    result = run_recording_on_track(FIX["track_code"], FIX["recording_lv"])
    assert result["finished"] is True
    # Bit-exact fidelity: our headless sim finishes on the SAME frame the real game recorded.
    assert result["finish_frame"] == FIX["frame_count"]
```

- [ ] **Step 2: Run it, verify it fails**

Run: `.venv/bin/pytest tests/test_fidelity.py -q`
Expected: FAIL (`ModuleNotFoundError: polysim.fidelity`).

- [ ] **Step 3: Implement the harness**

`polysim/fidelity.py`: `run_recording_on_track(track_code, recording_lv)` → use `codec.track.decode_track` to build the setup, `PolySim.setup` it, decode the recording with `codec.recording` into per-frame inputs, `step` frame-by-frame feeding those inputs until `finished` (or input exhaustion), and return `{finished, finish_frame, pos}`. `finish_frame` comes from the state buffer's `finishFrames`.

- [ ] **Step 4: Run it, verify it passes**

Run: `.venv/bin/pytest tests/test_fidelity.py -q`
Expected: PASS — **the sim's finish frame equals the real run's frame count.** This is the fidelity proof.

> If it does NOT match: the physics is the same WASM, so the discrepancy is in track-decode (Task 5), recording-decode (Task 4), input timing, or the missing worker `Math`/init wiring (see the Plan 1 go/no-go caveat #2). Debug there. A near-miss by a constant offset usually means a frame-indexing off-by-one in recording expansion; a large divergence usually means a track-decode error.

- [ ] **Step 5: Commit**

```bash
git add polysim/fidelity.py tests/test_fidelity.py
git commit -m "feat(polysim): fidelity proof — sim reproduces real game's finish frame"
```

---

### Task 7: polysim public API

**Files:**
- Modify: `polysim/__init__.py`

- [ ] **Step 1: Export the surface**

`polysim/__init__.py`:
```python
from polysim.bridge import PolySim
from polysim.fidelity import run_recording_on_track

__all__ = ["PolySim", "run_recording_on_track"]
```

- [ ] **Step 2: Verify the whole suite is green**

Run: `.venv/bin/pytest -q`
Expected: all tests pass.

- [ ] **Step 3: Commit**

```bash
git add polysim/__init__.py
git commit -m "feat(polysim): expose PolySim + fidelity entry points"
```

---

## Self-review (done by plan author)

- **Spec coverage:** Implements spec §7.2 (`polysim` gym-like wrapper — here `reset/step/state` over the Node bridge) and the §7.2 acceptance contract (sim finish-frame == real game). Pulls forward minimal §7.4 `codec` (recording decode + track decode) because fidelity needs them as *inputs*; the full `Lv` *encoder* + plaintext-TAS stays in the later codec plan. Resolves Plan 1 go/no-go caveat #1 (fidelity) and surfaces #2 (Math/init) as the debug lead in Task 6.
- **Placeholder scan:** The only fill-ins are Task 4's `REAL_LV`/`EXPECTED_TOGGLES` and Task 5's fixture/meshes — all *produced concretely* by the Task 3/Task 5 investigation steps and explicitly sourced there (hardcoding them blind is called out as the failure mode). Tasks 3 and 5 are flagged as investigation up front.
- **Type consistency:** `PolySim.setup(dict)` / `.step(**controls)->dict` / `.reset()` / `.close()` are consistent across Tasks 1, 2, 6. `decode_track`→ the exact dict shape `server.mjs` `setup` consumes. `decode_recording`/`inputs_per_frame` signatures match between Tasks 4 and 6. State field names (`finished`, `finishFrames`/`finish_frame`, `pos`) trace to the findings buffer layout.
