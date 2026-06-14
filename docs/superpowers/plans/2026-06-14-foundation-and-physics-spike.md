# Foundation & Physics Spike — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Scaffold the PolyTrackor repo, pin and extract one PolyTrack version, and prove we can step the game's WASM physics headless and deterministically — ending in an explicit go/no-go for the simulator approach.

**Architecture:** This is the de-risking phase (Plan 1 of 5). Most tasks are *investigation with concrete success criteria* rather than pre-written feature code, because the exact WASM exports, glue, and tick model are unknown until we open the bundle. Each task produces a verifiable artifact and appends to a findings doc. The genuinely code-shaped pieces (repo scaffold, a tick-rate helper) are done test-first.

**Tech Stack:** Python 3.11+ (venv + pytest), Node.js (WASM host harness), `wabt`/`wasm-tools` (static WASM inspection), curl (asset download). macOS/darwin.

> ⚠️ **Spike honesty note:** Tasks 4–6 are reverse-engineering. The *commands and success criteria* are concrete, but their *findings* (export names, memory layout, tick rate) are discovered, not assumed. Do not hardcode export names you haven't dumped — list them at runtime and identify them.

> 🔒 **ToS guard (applies to every task):** Read-only is fine (download static assets, `GET` a public leaderboard entry for a frame/time ratio). **Never** call a mutating/submission endpoint. We are not submitting anything.

---

### Task 1: Scaffold the repo and prove the test harness

**Files:**
- Create: `pyproject.toml`
- Create: `.gitignore`
- Create: `polytrackor/__init__.py`
- Create: `tests/__init__.py`
- Create: `tests/test_harness.py`
- Create: `docs/superpowers/findings/2026-06-14-physics-spike-findings.md`

- [ ] **Step 1: Create the directory skeleton**

Run:
```bash
cd /Users/peter/Desktop/PolyTrackor
mkdir -p polytrackor extractor polysim codec optimizer extension tests docs/superpowers/findings
```
Expected: directories exist (`ls -d polytrackor extractor polysim codec optimizer extension tests`).

- [ ] **Step 2: Write `pyproject.toml`**

```toml
[project]
name = "polytrackor"
version = "0.0.1"
description = "Automated TAS pipeline for PolyTrack (local, non-submitting)"
requires-python = ">=3.11"
dependencies = []

[project.optional-dependencies]
dev = ["pytest>=8"]

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.pytest.ini_options]
testpaths = ["tests"]
```

- [ ] **Step 3: Write `.gitignore`**

```gitignore
__pycache__/
*.pyc
.venv/
node_modules/
# Pinned game assets are large/binary; keep them out of git, track their hashes in findings.
assets/game/
*.wasm
```

- [ ] **Step 4: Create empty package markers**

```bash
: > polytrackor/__init__.py
: > tests/__init__.py
```

- [ ] **Step 5: Write the failing harness test**

`tests/test_harness.py`:
```python
def test_pytest_runs():
    # Sanity: proves venv + pytest are wired up before any real work.
    assert 1 + 1 == 2
```

- [ ] **Step 6: Create venv, install dev deps, run the test**

Run (macOS: homebrew `python@3.13/3.14` ship a broken `pyexpat` that breaks `pip`, so use `uv` + a managed standalone CPython):
```bash
brew install uv
uv python install 3.12
uv venv --python 3.12 /Users/peter/Desktop/PolyTrackor/.venv
VIRTUAL_ENV=/Users/peter/Desktop/PolyTrackor/.venv uv pip install -e /Users/peter/Desktop/PolyTrackor pytest
/Users/peter/Desktop/PolyTrackor/.venv/bin/pytest -q
```
Expected: `1 passed`. (Requires the `[tool.setuptools.packages.find]` block in `pyproject.toml` or the editable build fails on flat-layout auto-discovery.)

- [ ] **Step 7: Seed the findings doc**

`docs/superpowers/findings/2026-06-14-physics-spike-findings.md`:
```markdown
# Physics Spike — Findings

> Living document. Each spike task appends concrete results here.

## Pinned game version
- (filled in Task 3)

## WASM inventory
- (filled in Task 4)

## Headless stepping
- (filled in Task 5)

## Tick rate
- (filled in Task 6)

## Go / No-Go
- (filled in Task 7)
```

- [ ] **Step 8: Commit**

```bash
git add -A
git commit -m "chore: scaffold repo, test harness, findings doc"
```

---

### Task 2: Verify required tooling is present

**Files:** none (environment check; append results to findings doc).

- [ ] **Step 1: Check Node**

Run: `node --version`
Expected: prints `v18`+ (any modern LTS). If missing: `brew install node`.

- [ ] **Step 2: Check a WASM inspector**

Run: `wasm-objdump --version || wasm-tools --version`
Expected: one prints a version. If both missing, install one:
- `brew install wabt` (gives `wasm-objdump`, `wasm2wat`), **or**
- `cargo install wasm-tools`

- [ ] **Step 3: Record tool versions in findings**

Append the `node`/`wasm-objdump` versions under a new `## Tooling` section of the findings doc. These pin the reproducibility of later steps.

- [ ] **Step 4: Commit**

```bash
git add docs/superpowers/findings/2026-06-14-physics-spike-findings.md
git commit -m "docs: record spike tooling versions"
```

---

### Task 3: Pin and download one game version's assets

**Files:**
- Create: `extractor/download_assets.sh`
- Assets land in `assets/game/<version>/` (git-ignored).

- [ ] **Step 1: Discover the asset URLs**

Run:
```bash
curl -sL https://www.kodub.com/apps/polytrack -o /tmp/polytrack.html
grep -oE '(src|href)="[^"]+\.(js|wasm)"' /tmp/polytrack.html
```
Expected: a list of hashed asset paths (e.g. `.../main.<hash>.js`, a `.wasm`). Note the exact filenames — the hashes ARE the version pin.

> If the HTML is a thin loader that pulls assets via JS at runtime, instead open the page in a browser, open DevTools → Network, reload, and copy the `.js`/`.wasm` request URLs. Record them in findings.

- [ ] **Step 2: Write the download script**

`extractor/download_assets.sh`:
```bash
#!/usr/bin/env bash
# Usage: extractor/download_assets.sh <version-label> <url1> [url2 ...]
# Downloads pinned PolyTrack assets into assets/game/<version-label>/ and records sha256.
set -euo pipefail
label="$1"; shift
dir="assets/game/${label}"
mkdir -p "$dir"
for url in "$@"; do
  fname="$(basename "${url%%\?*}")"
  echo "downloading $fname"
  curl -sL "$url" -o "$dir/$fname"
done
echo "--- sha256 ---"
shasum -a 256 "$dir"/*
```

- [ ] **Step 3: Run it with the discovered URLs**

Run:
```bash
chmod +x extractor/download_assets.sh
extractor/download_assets.sh v0_6_x <paste each js/wasm URL from Step 1>
```
Expected: files in `assets/game/v0_6_x/`, and a printed sha256 list.

- [ ] **Step 4: Record the pin in findings**

Under `## Pinned game version`, record: the version label, each asset filename, its sha256, and the date pulled. This is the determinism anchor — everything downstream is valid only against this pin.

- [ ] **Step 5: Commit (script + findings only; assets are git-ignored)**

```bash
git add extractor/download_assets.sh docs/superpowers/findings/2026-06-14-physics-spike-findings.md
git commit -m "feat(extractor): pin and download a game version's assets"
```

---

### Task 4: Inventory the physics WASM (static analysis)

**Files:**
- Create: `extractor/wasm_inventory.sh`
- Appends to findings doc.

- [ ] **Step 1: Dump the WASM's exports, imports, and memory**

`extractor/wasm_inventory.sh`:
```bash
#!/usr/bin/env bash
# Usage: extractor/wasm_inventory.sh <path-to-wasm>
set -euo pipefail
wasm="$1"
echo "=== EXPORTS ==="; wasm-objdump -x "$wasm" | sed -n '/Export\[/,/^$/p'
echo "=== IMPORTS ==="; wasm-objdump -x "$wasm" | sed -n '/Import\[/,/^$/p'
echo "=== MEMORY  ==="; wasm-objdump -x "$wasm" | sed -n '/Memory\[/,/^$/p'
```

Run:
```bash
chmod +x extractor/wasm_inventory.sh
extractor/wasm_inventory.sh assets/game/v0_6_x/*.wasm | tee /tmp/wasm_inventory.txt
```
Expected: lists of exported/imported functions. Physics builds typically export an init/new-world function, a step/tick function (called once per frame, takes a small int = input bitmask), and getters for car position/velocity.

- [ ] **Step 2: Identify candidate physics functions**

From the dump, list the 3–8 exports most likely to be: world/init, step/tick, set-input, get-position, get-velocity, snapshot/restore. Use name hints (even mangled C++ names often contain `step`, `tick`, `update`, `World`, `Car`, `pos`, `vel`) and arity (the step fn takes ~1 int and returns void/int).

- [ ] **Step 3: Record the candidate map in findings**

Under `## WASM inventory`, write a table: `export name | guessed role | arity | confidence`. This is the map Task 5 wires up.

- [ ] **Step 4: Commit**

```bash
git add extractor/wasm_inventory.sh docs/superpowers/findings/2026-06-14-physics-spike-findings.md
git commit -m "feat(extractor): inventory WASM exports + candidate physics map"
```

---

### Task 5: Prove headless stepping + determinism (the crux)

**Files:**
- Create: `polysim/host/list_exports.mjs`
- Create: `polysim/host/step_probe.mjs`
- Appends to findings doc.

> This is the make-or-break task. Two routes; try the cheap one first.
> **Route 1 (load WASM directly in Node):** works if the physics module is self-contained.
> **Route 2 (load the game's JS glue under a headless shim):** fallback if the WASM needs the game's TS glue (jsdom + a stubbed/`headless-gl` WebGL context, rendering disabled).

- [ ] **Step 1: List exports at runtime (no hardcoded names)**

`polysim/host/list_exports.mjs`:
```javascript
// Usage: node polysim/host/list_exports.mjs <path-to-wasm>
import { readFile } from "node:fs/promises";

const wasmPath = process.argv[2];
const bytes = await readFile(wasmPath);
let imports = {};
try {
  await WebAssembly.instantiate(bytes, imports);
} catch (e) {
  // Surface required imports so we know what env the module expects.
  console.log("Instantiation needs imports. First error:", e.message);
}
const mod = await WebAssembly.compile(bytes);
console.log("EXPORTS:", WebAssembly.Module.exports(mod));
console.log("IMPORTS:", WebAssembly.Module.imports(mod));
```

Run: `node polysim/host/list_exports.mjs assets/game/v0_6_x/*.wasm`
Expected: prints the export/import lists. Confirms whether the module instantiates with empty imports (Route 1 viable) or needs glue (Route 2).

- [ ] **Step 2: Write a stepping probe wired to the Task 4 candidates**

`polysim/host/step_probe.mjs` (fill the 3 names marked `<<…>>` from the Task 4 findings table — do not guess; use the dumped names):
```javascript
// Usage: node polysim/host/step_probe.mjs <path-to-wasm>
// Proves: init a world, step it N times with a fixed input, read a state value out.
import { readFile } from "node:fs/promises";

const wasmPath = process.argv[2];
const bytes = await readFile(wasmPath);
const { instance } = await WebAssembly.instantiate(bytes, {/* add imports if Step 1 required them */});
const x = instance.exports;

const init = x["<<init_export_from_findings>>"];
const step = x["<<step_export_from_findings>>"];
const getX = x["<<get_pos_x_export_from_findings>>"];

function run(inputBitmask, frames) {
  const world = init();                 // adapt signature per findings (may take track/seed args)
  const trace = [];
  for (let f = 0; f < frames; f++) {
    step(world, inputBitmask);          // adapt arg order/signature per findings
    trace.push(getX(world));
  }
  return trace;
}

const a = run(0b0001 /* up/accelerate */, 200);
const b = run(0b0001, 200);
console.log("last X:", a.at(-1));
console.log("moved:", Math.abs(a.at(-1) - a[0]) > 1e-9);
console.log("deterministic:", JSON.stringify(a) === JSON.stringify(b));
```

- [ ] **Step 3: Run the probe**

Run: `node polysim/host/step_probe.mjs assets/game/v0_6_x/*.wasm`
Expected (success criteria for the whole spike):
- `moved: true` — holding accelerate advances the car's position.
- `deterministic: true` — identical inputs produce a byte-identical trace.

If the module needs glue (Route 1 fails), switch to Route 2: write `polysim/host/step_probe_glue.mjs` that imports the game's `.js` under jsdom with rendering disabled, and call the same init/step through the glue. Record which route worked.

- [ ] **Step 4: Record the result in findings**

Under `## Headless stepping`: which route worked, the wired export signatures (init/step/getX), the `moved`/`deterministic` results, and any imports the module required. If snapshot/restore exports exist, note them (needed later for MCTS).

- [ ] **Step 5: Commit**

```bash
git add polysim/host/ docs/superpowers/findings/2026-06-14-physics-spike-findings.md
git commit -m "feat(polysim): prove headless deterministic stepping of game physics"
```

---

### Task 6: Measure the physics tick rate

**Files:**
- Create: `polysim/tickrate.py`
- Create: `tests/test_tickrate.py`
- Appends to findings doc.

> The recording format counts *frames*; the leaderboard shows *time*. Tick rate = frames / seconds. We compute it from a known (frames, time) pair, then sanity-check by counting steps over known wall-clock in the browser.

- [ ] **Step 1: Write the failing test**

`tests/test_tickrate.py`:
```python
from polysim.tickrate import tick_rate_hz

def test_tick_rate_from_frames_and_time():
    # A run that took 2500 frames and finished in 25.0 s implies 100 Hz.
    assert tick_rate_hz(frames=2500, seconds=25.0) == 100.0

def test_tick_rate_rejects_zero_time():
    import pytest
    with pytest.raises(ValueError):
        tick_rate_hz(frames=2500, seconds=0.0)
```

- [ ] **Step 2: Run it, verify it fails**

Run: `.venv/bin/pytest tests/test_tickrate.py -q`
Expected: FAIL (`ModuleNotFoundError: polysim.tickrate`).

- [ ] **Step 3: Implement**

`polysim/__init__.py`: `:` (empty file — create it).
`polysim/tickrate.py`:
```python
def tick_rate_hz(frames: int, seconds: float) -> float:
    """Physics ticks per second, inferred from a known (frames, finish-time) pair."""
    if seconds <= 0:
        raise ValueError("seconds must be > 0")
    return frames / seconds
```

- [ ] **Step 4: Run it, verify it passes**

Run: `.venv/bin/pytest tests/test_tickrate.py -q`
Expected: `2 passed`.

- [ ] **Step 5: Get a real (frames, time) pair and compute the rate**

Read-only options (no mutation):
- Open the game, do any run, and from the replay/leaderboard read its frame count and finish time; **or**
- `GET` one public leaderboard entry (read-only) and read `frames` + time.

Plug the real numbers through `tick_rate_hz` and record the result. Cross-check: in the browser console, count physics steps over ~10 s of real play (instrument the step call) — it should match.

- [ ] **Step 6: Record tick rate in findings**

Under `## Tick rate`: the measured Hz, the source pair, and the cross-check. This number defines what "frame N" means in every TAS file.

- [ ] **Step 7: Commit**

```bash
git add polysim/__init__.py polysim/tickrate.py tests/test_tickrate.py docs/superpowers/findings/2026-06-14-physics-spike-findings.md
git commit -m "feat(polysim): measure and record physics tick rate"
```

---

### Task 7: Go/No-Go decision

**Files:** appends to findings doc.

- [ ] **Step 1: Evaluate the spike against its exit criteria**

Confirm from findings:
1. A version is pinned with recorded hashes. ✅/❌
2. WASM exports inventoried, physics candidates identified. ✅/❌
3. Headless stepping works and is deterministic (`moved` + `deterministic` both true). ✅/❌
4. Tick rate measured. ✅/❌

- [ ] **Step 2: Write the decision**

Under `## Go / No-Go`, write GO or NO-GO with one line of justification.
- **GO** (criteria 3 + 4 met) → proceed to Plan 3 (`polysim/` full env wrapper) and Plan 2 (`codec/`, independent — can already start).
- **NO-GO** (headless stepping blocked) → fall back: either pursue Route 2 harder, or escalate to simulator approach **C** (drive the real game headless via Playwright) for v1 while continuing to crack the WASM. Record which.

- [ ] **Step 3: Commit**

```bash
git add docs/superpowers/findings/2026-06-14-physics-spike-findings.md
git commit -m "docs: physics spike go/no-go decision"
```

---

## Self-review (done by plan author)

- **Spec coverage:** This plan covers spec §7.1 (extractor: pin+download+inventory), the §7.2 acceptance-contract *precondition* (headless deterministic stepping), and §11 unknowns #1 (tick rate) and #2 (extraction friction). `codec` §7.4, full `polysim` env §7.2, `optimizer` §7.3, and `extension` §7.5 are explicitly deferred to Plans 2–5.
- **Placeholder scan:** The only intentional fill-ins are the three `<<…>>` export names in Task 5 Step 2 — these are *required* to be discovered in Task 4 (hardcoding them blind would be the real failure), and the task says so explicitly.
- **Type consistency:** `tick_rate_hz(frames, seconds)` is defined and used consistently; `polysim/__init__.py` is created before import.
- **Exit criteria** are concrete and observable (`moved`/`deterministic` booleans, recorded Hz).
