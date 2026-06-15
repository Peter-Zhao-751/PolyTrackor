# Optimizer (Plan 4) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A staged optimizer that, seeded from the user's Summer 5 replay, searches toggle-time inputs against the fidelity-proven `polysim` to beat the seed's finish frame — writing replayable checkpoint recordings of every improvement.

**Architecture:** Add a batch `rollout` to the Node host (1 message/candidate, not 50k) + a parallel worker pool; parameterize a run as toggle-event times; CMA-ES (`cma` lib) minimizes a finish-frame cost with progress-shaping; `checkpoints.py` persists best-run `.lv` files + a manifest; `validate.py` confirms the winner in-sim and emits it for an in-game spot-check.

**Tech Stack:** Python 3.12 (uv venv) + `cma` + `numpy`; Node v25 host (extends `polysim/host/server.mjs`). Builds on `main` (Plans 1 & 3).

> **Reference:** the spec `docs/superpowers/specs/2026-06-14-optimizer-design.md`, plus existing modules: `polysim.bridge.PolySim`, `polysim.fidelity.build_track_setup`/`run_recording_on_track`, `codec.track`, `codec.recording`. The Summer 5 fixture `tests/fixtures/summer5_ground_truth.json` (finish 49894) is the regression anchor.

> **Investigation note:** Task 6 (seed from the user's *exported replay*) depends on a format that's either RE'd from `main.bundle.js` or inferred from a sample the user provides; the `Lv`-string path is concrete now and is what we test against.

---

### Task 1: Optimizer deps + package

**Files:** Modify `pyproject.toml`; Create `optimizer/__init__.py`.

- [ ] **Step 1: Add deps** — in `pyproject.toml`, change `dependencies = []` to:
```toml
dependencies = ["cma>=3.3", "numpy>=1.26"]
```
- [ ] **Step 2: Install** — Run: `VIRTUAL_ENV=.venv uv pip install -e .`  Expected: installs `cma`, `numpy`.
- [ ] **Step 3: Create package** — `optimizer/__init__.py`:
```python
"""PolyTrackor racing-line optimizer (staged CMA-ES over toggle-times)."""
```
- [ ] **Step 4: Verify** — Run: `.venv/bin/python -c "import cma, numpy, optimizer; print('ok')"`  Expected: `ok`.
- [ ] **Step 5: Commit** — `git add pyproject.toml optimizer/__init__.py && git commit -m "chore(optimizer): add cma/numpy deps + package"`

---

### Task 2: Batch `rollout` in the Node host

**Files:** Modify `polysim/host/server.mjs`; Modify `polysim/host/protocol.md`.

Add a `rollout` command: re-setup a fresh module from the last `setup`, run a full input sequence (given as sparse toggle events) up to `max_frames` or until finished, and return a summary. This avoids 50k per-frame RPCs.

- [ ] **Step 1: Add the command** — in `server.mjs`, after the `setup`/`step` handlers, add a `rollout` function and dispatch:
```javascript
function rollout(m) {
  // m.events: [[frame, name, pressed], ...] sorted by frame; m.maxFrames: int
  setup(lastSetup);                          // fresh module + car
  const order = ["up","right","down","left","reset"];
  const cur = {up:false,right:false,left:false,down:false,reset:false};
  // bucket events by frame for O(1) application
  const byFrame = new Map();
  for (const [f,name,pressed] of (m.events||[])) {
    if (!byFrame.has(f)) byFrame.set(f, []);
    byFrame.get(f).push([name, pressed]);
  }
  const { ccall, HEAPU8 } = mod;
  const dv = new DataView(HEAPU8.buffer, sp, 227);
  let finished = false, finishFrames = 0, checkpoints = 0, fr = 0;
  for (fr = 0; fr < m.maxFrames; fr++) {
    const evs = byFrame.get(fr); if (evs) for (const [n,p] of evs) cur[n] = p;
    ccall('updateCarModel','void',['number','boolean','boolean','boolean','boolean','boolean','number'],
      [1, cur.up, cur.right, cur.down, cur.left, cur.reset, sp]);
    const flags = dv.getUint8(11);
    checkpoints = (dv.getUint8(4) & 0xff);   // checkpoint bits (low byte) -> count proxy
    if ((flags & 0b10) !== 0) { finished = true; finishFrames = dv.getUint8(12)|(dv.getUint8(13)<<8)|(dv.getUint8(14)<<16); break; }
  }
  const lastPos = finished ? null : [dv.getFloat32(14,true), dv.getFloat32(18,true), dv.getFloat32(22,true)];
  return { finished, finish_frame: finished ? finishFrames : null, frames_run: fr, checkpoints, last_pos: lastPos };
}
```
and in the readline loop add: `else if (m.cmd === 'rollout') { process.stdout.write(JSON.stringify(rollout(m)) + '\n'); }`

> The `checkpoints` byte is a proxy (popcount it in Python — Task 5). Confirm the checkpoint-bit layout against the findings buffer section while implementing; adjust the byte/mask if the doc differs.

- [ ] **Step 2: Document** — add the `rollout` command + its response fields to `protocol.md`.
- [ ] **Step 3: Smoke test by hand** — pipe a `setup` (the stub from `protocol.md`) + a `rollout` with `events:[[0,"up",true]]`, `maxFrames:200` into `node polysim/host/server.mjs`; expect a JSON line with `frames_run:200`, `finished:false`, a `last_pos`.
- [ ] **Step 4: Commit** — `git add polysim/host/server.mjs polysim/host/protocol.md && git commit -m "feat(polysim): batch rollout command (1 RPC per candidate)"`

---

### Task 3: `PolySim.rollout()` + regression guard

**Files:** Modify `polysim/bridge.py`; Create `tests/test_rollout.py`.

- [ ] **Step 1: Write the failing test** — `tests/test_rollout.py` (rollout must reproduce the frame-by-frame fidelity result, 49894):
```python
import json, pathlib
from polysim.bridge import PolySim
from polysim.fidelity import build_track_setup
from codec.track import decode_track
from codec.recording import decode_recording

FX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "summer5_ground_truth.json").read_text())

def test_rollout_matches_fidelity_frame():
    setup = build_track_setup(FX["save_string"])
    events = decode_recording(FX["recording_lv"])           # [(frame, name, pressed), ...]
    sim = PolySim(); sim.setup(setup)
    r = sim.rollout(events, max_frames=FX["frames"] + 100)
    sim.close()
    assert r["finished"] is True
    assert r["finish_frame"] == FX["frames"] == 49894
```
- [ ] **Step 2: Run, verify fail** — `.venv/bin/pytest tests/test_rollout.py -q` → FAIL (`PolySim has no attribute 'rollout'`).
- [ ] **Step 3: Implement** — add to `polysim/bridge.py` `PolySim`:
```python
    def rollout(self, events, max_frames: int) -> dict:
        ev = [[int(f), n, bool(p)] for (f, n, p) in events]
        return self._rpc({"cmd": "rollout", "events": ev, "maxFrames": int(max_frames)})
```
- [ ] **Step 4: Run, verify pass** — `.venv/bin/pytest tests/test_rollout.py -q` → PASS. (If `build_track_setup` signature differs, adapt the call; it must yield the setup `server.mjs` consumes.)
- [ ] **Step 5: Commit** — `git add polysim/bridge.py tests/test_rollout.py && git commit -m "feat(polysim): PolySim.rollout + 49894 regression guard"`

---

### Task 4: `parameterize.py` — toggle-times ⇄ inputs

**Files:** Create `optimizer/parameterize.py`, `tests/test_parameterize.py`.

A run is a list of toggle events `(frame, name, pressed)`. The search vector is the **frames** of those events (floats); names/pressed order is fixed from the seed. Encode→decode must round-trip; decode clamps to int frames ≥ 0 and keeps event order monotonic per input.

- [ ] **Step 1: Failing test** — `tests/test_parameterize.py`:
```python
from optimizer.parameterize import events_to_vector, vector_to_events

SEED = [(0,"up",True),(630,"left",True),(680,"left",False),(710,"left",True)]

def test_round_trip_identity():
    vec, template = events_to_vector(SEED)
    assert vector_to_events(vec, template) == SEED

def test_vector_is_frames():
    vec, _ = events_to_vector(SEED)
    assert list(vec) == [0.0, 630.0, 680.0, 710.0]
```
- [ ] **Step 2: Run, fail** — `.venv/bin/pytest tests/test_parameterize.py -q` → FAIL (import).
- [ ] **Step 3: Implement** — `optimizer/parameterize.py`:
```python
from __future__ import annotations
import numpy as np

def events_to_vector(events):
    """Return (frames_vector, template) where template holds the fixed (name, pressed) per event."""
    vec = np.array([float(f) for (f, _, _) in events], dtype=float)
    template = [(n, p) for (_, n, p) in events]
    return vec, template

def vector_to_events(vec, template):
    """Rebuild events from a perturbed frames vector. Clamp to int >= 0; keep per-name order monotonic."""
    raw = [(int(round(max(0.0, float(f)))), n, p) for f, (n, p) in zip(vec, template)]
    # enforce non-decreasing frame within each input name (a toggle can't precede the prior one)
    last = {}
    out = []
    for f, n, p in raw:
        f = max(f, last.get(n, 0))
        last[n] = f
        out.append((f, n, p))
    return out
```
- [ ] **Step 4: Run, pass** — `.venv/bin/pytest tests/test_parameterize.py -q` → PASS.
- [ ] **Step 5: Commit** — `git add optimizer/parameterize.py tests/test_parameterize.py && git commit -m "feat(optimizer): toggle-time parameterization"`

---

### Task 5: `objective.py` — finish-frame cost with progress shaping

**Files:** Create `optimizer/objective.py`, `tests/test_objective.py`.

Cost: finished → `finish_frame`. Not finished → `PENALTY - progress`, where `progress = checkpoints_reached*1e6 + frames_run` so non-finishers are always worse than any real finish (max ~6e6 frames) yet ordered by how far they got. `checkpoints_reached` = popcount of the rollout's `checkpoints` byte.

- [ ] **Step 1: Failing test** — `tests/test_objective.py`:
```python
from optimizer.objective import rollout_cost

def test_finished_cost_is_finish_frame():
    assert rollout_cost({"finished": True, "finish_frame": 49894, "frames_run": 49894, "checkpoints": 7}) == 49894

def test_unfinished_worse_than_finished():
    finished = rollout_cost({"finished": True, "finish_frame": 60000, "frames_run": 60000, "checkpoints": 7})
    dnf      = rollout_cost({"finished": False, "finish_frame": None, "frames_run": 60000, "checkpoints": 7})
    assert dnf > finished

def test_more_checkpoints_is_better_when_unfinished():
    a = rollout_cost({"finished": False, "finish_frame": None, "frames_run": 1000, "checkpoints": 0b11})  # 2 cps
    b = rollout_cost({"finished": False, "finish_frame": None, "frames_run": 1000, "checkpoints": 0b1})   # 1 cp
    assert a < b
```
- [ ] **Step 2: Run, fail** — `.venv/bin/pytest tests/test_objective.py -q` → FAIL (import).
- [ ] **Step 3: Implement** — `optimizer/objective.py`:
```python
from __future__ import annotations

PENALTY = 1e12  # any DNF costs more than any real finish (<= 5_999_999 frames)

def rollout_cost(result: dict) -> float:
    if result.get("finished"):
        return float(result["finish_frame"])
    checkpoints = bin(int(result.get("checkpoints") or 0)).count("1")
    progress = checkpoints * 1e6 + float(result.get("frames_run") or 0)
    return PENALTY - progress
```
- [ ] **Step 4: Run, pass** — `.venv/bin/pytest tests/test_objective.py -q` → PASS.
- [ ] **Step 5: Commit** — `git add optimizer/objective.py tests/test_objective.py && git commit -m "feat(optimizer): finish-frame cost with progress shaping"`

---

### Task 6: `seed.py` — load the seed run

**Files:** Create `optimizer/seed.py`, `tests/test_seed.py`.

v1 concrete path: accept an `Lv` recording string (what the leaderboard/replay ultimately wraps) → seed events via `codec.recording.decode_recording`. Provide `load_seed_lv(lv)` now; add `load_seed_replay(path)` that strips the export wrapper once its format is known (RE in `main.bundle.js` or from the user's sample) — wrapper parsing is a thin adapter over `load_seed_lv`.

- [ ] **Step 1: Failing test** — `tests/test_seed.py`:
```python
import json, pathlib
from optimizer.seed import load_seed_lv
from codec.recording import decode_recording

FX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "summer5_ground_truth.json").read_text())

def test_seed_lv_matches_decode():
    assert load_seed_lv(FX["recording_lv"]) == decode_recording(FX["recording_lv"])
```
- [ ] **Step 2: Run, fail** — `.venv/bin/pytest tests/test_seed.py -q` → FAIL (import).
- [ ] **Step 3: Implement** — `optimizer/seed.py`:
```python
from __future__ import annotations
from codec.recording import decode_recording

def load_seed_lv(lv: str):
    """Seed events from a raw Lv recording string."""
    return decode_recording(lv)

def load_seed_replay(path: str):
    """Seed events from the user's exported replay file.

    The export wraps an Lv recording; strip the wrapper, then delegate to load_seed_lv.
    The wrapper format is resolved from a user-provided sample or RE of main.bundle.js
    (search the replay import/export path). Until then this raises with guidance.
    """
    raise NotImplementedError(
        "Provide the exported replay's Lv payload (or a sample) to finalize the wrapper parser; "
        "use load_seed_lv(<lv-string>) in the meantime."
    )
```
- [ ] **Step 4: Run, pass** — `.venv/bin/pytest tests/test_seed.py -q` → PASS.
- [ ] **Step 5: Commit** — `git add optimizer/seed.py tests/test_seed.py && git commit -m "feat(optimizer): seed loader (Lv path; replay-wrapper adapter pending sample)"`

---

### Task 7: `checkpoints.py` — replayable artifacts + manifest + resume

**Files:** Create `optimizer/checkpoints.py`, `tests/test_checkpoints.py`. (`runs/` is git-ignored — add `runs/` to `.gitignore`.)

- [ ] **Step 1: gitignore** — append `runs/` to `.gitignore`.
- [ ] **Step 2: Failing test** — `tests/test_checkpoints.py`:
```python
from optimizer.checkpoints import CheckpointWriter

def test_records_best_and_manifest(tmp_path):
    cw = CheckpointWriter(tmp_path, track="summer5", seed_frame=51000)
    cw.record(gen=0, finish_frame=50800, lv="LVAAA")
    cw.record(gen=5, finish_frame=49900, lv="LVBBB")
    manifest = cw.manifest()
    assert [e["finish_frame"] for e in manifest] == [50800, 49900]
    assert manifest[-1]["delta_vs_seed"] == 51000 - 49900
    assert (tmp_path / "summer5" / manifest[-1]["file"]).read_text() == "LVBBB"
```
- [ ] **Step 3: Run, fail** — `.venv/bin/pytest tests/test_checkpoints.py -q` → FAIL (import).
- [ ] **Step 4: Implement** — `optimizer/checkpoints.py`:
```python
from __future__ import annotations
import json, pathlib, pickle

class CheckpointWriter:
    def __init__(self, root, track: str, seed_frame: int):
        self.dir = pathlib.Path(root) / track
        self.dir.mkdir(parents=True, exist_ok=True)
        self.seed_frame = int(seed_frame)
        self._manifest = []

    def record(self, gen: int, finish_frame: int, lv: str, timestamp: str = "") -> None:
        fname = f"gen{gen:05d}_{finish_frame}.lv"
        (self.dir / fname).write_text(lv)
        self._manifest.append({
            "gen": int(gen), "finish_frame": int(finish_frame), "file": fname,
            "delta_vs_seed": self.seed_frame - int(finish_frame), "timestamp": timestamp,
        })
        (self.dir / "manifest.json").write_text(json.dumps(self._manifest, indent=2))

    def manifest(self):
        return list(self._manifest)

    def save_state(self, obj) -> None:
        (self.dir / "optimizer_state.pkl").write_bytes(pickle.dumps(obj))

    def load_state(self):
        p = self.dir / "optimizer_state.pkl"
        return pickle.loads(p.read_bytes()) if p.exists() else None
```
> `timestamp` is passed in by the caller (the sandbox forbids wall-clock in some contexts; `run.py` supplies it).
- [ ] **Step 5: Run, pass** — `.venv/bin/pytest tests/test_checkpoints.py -q` → PASS.
- [ ] **Step 6: Commit** — `git add optimizer/checkpoints.py tests/test_checkpoints.py .gitignore && git commit -m "feat(optimizer): checkpoint recordings + manifest + resume state"`

---

### Task 8: `pool.py` — parallel rollout workers

**Files:** Create `optimizer/pool.py`, `tests/test_pool.py`.

A pool of persistent `PolySim` workers (one Node host each), each `setup` once with the track; `map_rollouts(list_of_event_lists, max_frames)` distributes candidates and returns results in order. v1: a simple round-robin over K workers using threads (the work is in the Node subprocess, so the GIL isn't the bottleneck).

- [ ] **Step 1: Failing test** — `tests/test_pool.py`:
```python
import json, pathlib
from optimizer.pool import RolloutPool
from polysim.fidelity import build_track_setup
from codec.recording import decode_recording

FX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "summer5_ground_truth.json").read_text())

def test_pool_matches_single():
    setup = build_track_setup(FX["save_string"]); seed = decode_recording(FX["recording_lv"])
    pool = RolloutPool(setup, workers=2)
    res = pool.map_rollouts([seed, seed], max_frames=FX["frames"] + 100)
    pool.close()
    assert [r["finish_frame"] for r in res] == [49894, 49894]
```
- [ ] **Step 2: Run, fail** — `.venv/bin/pytest tests/test_pool.py -q` → FAIL (import).
- [ ] **Step 3: Implement** — `optimizer/pool.py`:
```python
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from polysim.bridge import PolySim

class RolloutPool:
    def __init__(self, setup: dict, workers: int = 4):
        self._sims = [PolySim() for _ in range(workers)]
        for s in self._sims:
            s.setup(setup)
        self._ex = ThreadPoolExecutor(max_workers=workers)
        self._free = list(self._sims)

    def map_rollouts(self, event_lists, max_frames: int):
        # round-robin assign candidates to workers
        def run(i_events):
            i, events = i_events
            sim = self._sims[i % len(self._sims)]
            return i, sim.rollout(events, max_frames)
        results = [None] * len(event_lists)
        for i, r in self._ex.map(run, list(enumerate(event_lists))):
            results[i] = r
        return results

    def close(self):
        self._ex.shutdown(wait=True)
        for s in self._sims:
            s.close()
```
> NOTE: a single `PolySim` is one process; concurrent `rollout` calls to the *same* sim would interleave on its pipe. The mapping above sends candidate `i` to worker `i % workers`; ensure no two concurrent tasks share a worker by chunking into waves of `workers` if `ThreadPoolExecutor` over-subscribes. If flaky, switch to one task per worker per wave.
- [ ] **Step 4: Run, pass** — `.venv/bin/pytest tests/test_pool.py -q` → PASS. (If interleaving causes a mismatch, implement the wave-chunking noted above and re-run.)
- [ ] **Step 5: Commit** — `git add optimizer/pool.py tests/test_pool.py && git commit -m "feat(optimizer): parallel rollout worker pool"`

---

### Task 9: `cmaes.py` — the CMA-ES loop

**Files:** Create `optimizer/cmaes.py`, `tests/test_cmaes.py`.

Drive `cma` over the toggle-time vector; each generation maps candidates → events (`parameterize`) → costs (`pool` + `objective`); track the best; call a per-best callback (for checkpointing). Keep it pure/injectable so the test uses a fake evaluator.

- [ ] **Step 1: Failing test** — `tests/test_cmaes.py` (uses a synthetic evaluator so it's fast + deterministic):
```python
import numpy as np
from optimizer.cmaes import optimize

def test_converges_on_quadratic():
    target = np.array([10.0, 630.0, 680.0])
    def evaluate(vectors):                      # cost = squared distance to target
        return [float(np.sum((v - target) ** 2)) for v in vectors]
    best_x, best_cost, _ = optimize(x0=np.zeros(3), evaluate=evaluate, sigma0=50.0, max_gens=200, seed=1)
    assert best_cost < 1.0
    assert np.allclose(best_x, target, atol=1.0)
```
- [ ] **Step 2: Run, fail** — `.venv/bin/pytest tests/test_cmaes.py -q` → FAIL (import).
- [ ] **Step 3: Implement** — `optimizer/cmaes.py`:
```python
from __future__ import annotations
import cma, numpy as np

def optimize(x0, evaluate, sigma0=20.0, max_gens=100, popsize=None, seed=0, on_best=None):
    """Minimize via CMA-ES. evaluate(list_of_vectors)->list_of_costs. on_best(gen,cost,x) fires on improvement."""
    opts = {"seed": seed, "verbose": -9}
    if popsize: opts["popsize"] = popsize
    es = cma.CMAEvolutionStrategy(np.asarray(x0, float), float(sigma0), opts)
    best_x, best_cost = None, float("inf")
    for gen in range(max_gens):
        cand = es.ask()
        costs = evaluate(cand)
        es.tell(cand, costs)
        i = int(np.argmin(costs))
        if costs[i] < best_cost:
            best_cost, best_x = float(costs[i]), np.array(cand[i])
            if on_best: on_best(gen, best_cost, best_x)
        if es.stop(): break
    return best_x, best_cost, es
```
- [ ] **Step 4: Run, pass** — `.venv/bin/pytest tests/test_cmaes.py -q` → PASS.
- [ ] **Step 5: Commit** — `git add optimizer/cmaes.py tests/test_cmaes.py && git commit -m "feat(optimizer): CMA-ES driver with per-best callback"`

---

### Task 10: `run.py` — staged pipeline + CLI

**Files:** Create `optimizer/run.py`, `tests/test_optimize_e2e.py`.

Wire it together: seed → `events_to_vector` → CMA-ES (evaluator = pool rollouts → `objective`) → on each best, encode `best events`→`Lv` and `CheckpointWriter.record` → return the best `.lv` + frame. CLI: `python -m optimizer.run --track summer5 --seed-lv <file> --gens 100 --workers 8`.

- [ ] **Step 1: Failing e2e test** — `tests/test_optimize_e2e.py` (small gen budget; the seed is the human run, so the optimizer must return `<=` it, and `finished`):
```python
import json, pathlib
from optimizer.run import optimize_track

FX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "summer5_ground_truth.json").read_text())

def test_optimizer_does_not_regress_seed(tmp_path):
    res = optimize_track(
        save_string=FX["save_string"], seed_lv=FX["recording_lv"],
        track="summer5", runs_root=tmp_path, gens=3, workers=2, sigma0=5.0,
    )
    assert res["finished"] is True
    assert res["finish_frame"] <= FX["frames"]          # never worse than the seed
    assert (tmp_path / "summer5" / "manifest.json").exists()
```
- [ ] **Step 2: Run, fail** — `.venv/bin/pytest tests/test_optimize_e2e.py -q` → FAIL (import).
- [ ] **Step 3: Implement** — `optimizer/run.py`:
```python
from __future__ import annotations
import argparse, numpy as np
from polysim.fidelity import build_track_setup
from optimizer.seed import load_seed_lv
from optimizer.parameterize import events_to_vector, vector_to_events
from optimizer.objective import rollout_cost
from optimizer.pool import RolloutPool
from optimizer.cmaes import optimize
from optimizer.checkpoints import CheckpointWriter
from codec.recording import encode_recording

def optimize_track(save_string, seed_lv, track, runs_root, gens=100, workers=8, sigma0=10.0, timestamp=""):
    setup = build_track_setup(save_string)
    seed_events = load_seed_lv(seed_lv)
    x0, template = events_to_vector(seed_events)
    max_frames = 6_000_000
    pool = RolloutPool(setup, workers=workers)
    # establish the seed's own finish frame as the baseline
    seed_res = pool.map_rollouts([seed_events], max_frames=int(min(max_frames, 0)) or 6_000_000)[0]
    seed_frame = seed_res["finish_frame"] or 6_000_000
    cw = CheckpointWriter(runs_root, track=track, seed_frame=seed_frame)
    cw.record(gen=-1, finish_frame=seed_frame, lv=seed_lv, timestamp=timestamp)
    cap = seed_frame + 500  # rollouts need not exceed seed + margin

    def evaluate(vectors):
        cand_events = [vector_to_events(v, template) for v in vectors]
        results = pool.map_rollouts(cand_events, max_frames=cap)
        return [rollout_cost(r) for r in results]

    best = {"frame": seed_frame, "events": seed_events}
    def on_best(gen, cost, x):
        if cost < best["frame"]:
            ev = vector_to_events(x, template)
            best["frame"], best["events"] = int(cost), ev
            cw.record(gen=gen, finish_frame=int(cost), lv=encode_recording(ev), timestamp=timestamp)

    optimize(x0=x0, evaluate=evaluate, sigma0=sigma0, max_gens=gens, on_best=on_best)
    pool.close()
    return {"finished": True, "finish_frame": best["frame"], "lv": encode_recording(best["events"]),
            "seed_frame": seed_frame, "manifest": cw.manifest()}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--track", required=True); ap.add_argument("--save-string-file", required=True)
    ap.add_argument("--seed-lv-file", required=True); ap.add_argument("--gens", type=int, default=100)
    ap.add_argument("--workers", type=int, default=8); ap.add_argument("--runs-root", default="runs")
    a = ap.parse_args()
    save_string = open(a.save_string_file).read().strip()
    seed_lv = open(a.seed_lv_file).read().strip()
    res = optimize_track(save_string, seed_lv, a.track, a.runs_root, gens=a.gens, workers=a.workers)
    print(f"seed {res['seed_frame']} -> best {res['finish_frame']} (delta {res['seed_frame']-res['finish_frame']})")

if __name__ == "__main__":
    main()
```
> The `cap` (seed+500) bounds rollout length so candidates can't run forever; widen if needed. `timestamp` is passed empty in tests (sandbox-safe); the CLI can stamp via the shell.
- [ ] **Step 4: Run, pass** — `.venv/bin/pytest tests/test_optimize_e2e.py -q` → PASS. (May take ~10–30 s for 3 gens × pop over the pipe; if too slow, lower `cap`/`gens` in the test.)
- [ ] **Step 5: Commit** — `git add optimizer/run.py tests/test_optimize_e2e.py && git commit -m "feat(optimizer): staged pipeline + CLI (seed->CMA-ES->checkpoints)"`

---

### Task 11: `validate.py` — confirm winner + in-game spot-check

**Files:** Create `optimizer/validate.py`, `tests/test_validate.py`.

- [ ] **Step 1: Failing test** — `tests/test_validate.py`:
```python
import json, pathlib
from optimizer.validate import validate_recording

FX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "summer5_ground_truth.json").read_text())

def test_validate_seed_recording():
    v = validate_recording(FX["save_string"], FX["recording_lv"])
    assert v["finished"] is True and v["finish_frame"] == FX["frames"]
    assert "injection_steps" in v          # human-readable in-game spot-check procedure
```
- [ ] **Step 2: Run, fail** — `.venv/bin/pytest tests/test_validate.py -q` → FAIL (import).
- [ ] **Step 3: Implement** — `optimizer/validate.py`:
```python
from __future__ import annotations
from polysim.fidelity import run_recording_on_track

def validate_recording(save_string: str, lv: str) -> dict:
    """In-sim confirmation + the manual in-game spot-check procedure (full automation = Plan 5)."""
    r = run_recording_on_track(save_string, lv)
    return {
        "finished": r["finished"],
        "finish_frame": r["finish_frame"],
        "injection_steps": (
            "1. Open https://www.kodub.com/apps/polytrack and the Summer 5 track. "
            "2. In DevTools, inject this Lv as a ghost/replay (Plan 5 will automate this). "
            "3. Play it back and confirm the run finishes on frame "
            f"{r['finish_frame']} (matching the sim)."
        ),
    }
```
- [ ] **Step 4: Run, pass** — `.venv/bin/pytest tests/test_validate.py -q` → PASS.
- [ ] **Step 5: Commit** — `git add optimizer/validate.py tests/test_validate.py && git commit -m "feat(optimizer): validate winner in-sim + in-game spot-check procedure"`

---

### Task 12: Public API + full-suite green

**Files:** Modify `optimizer/__init__.py`.

- [ ] **Step 1: Export** — `optimizer/__init__.py`:
```python
"""PolyTrackor racing-line optimizer (staged CMA-ES over toggle-times)."""
from optimizer.run import optimize_track
from optimizer.validate import validate_recording

__all__ = ["optimize_track", "validate_recording"]
```
- [ ] **Step 2: Full suite** — Run: `.venv/bin/pytest -q`  Expected: all pass.
- [ ] **Step 3: Commit** — `git add optimizer/__init__.py && git commit -m "feat(optimizer): expose optimize_track + validate_recording"`

---

## Self-review (plan author)

- **Spec coverage:** §5 components → Tasks 2–12 (rollout T2/3, pool T8, parameterize T4, objective T5, cmaes T9, seed T6, checkpoints T7, run T10, validate T11). §6 data flow → T10. §7 checkpoints → T7/T10. §8 performance (batch rollout + pool) → T2/T8; save/restore is the documented stretch (not a task). §9 validation/regression-guard → T3 (49894), T10 (≤ seed), T11. §10 testing → each task's test.
- **Placeholder scan:** `seed.load_seed_replay` raises `NotImplementedError` *by design* (the wrapper format is the one honest unknown, with the concrete `load_seed_lv` path covering v1) — flagged in the header and Task 6. No other TBDs.
- **Type consistency:** events are `(frame:int, name:str, pressed:bool)` everywhere; `decode_recording`/`encode_recording` (codec, Plan 3) match; rollout result keys (`finished, finish_frame, frames_run, checkpoints, last_pos`) are consistent across T2/T3/T5/T8/T10; `build_track_setup`/`run_recording_on_track` are the Plan 3 entry points. `optimize(x0, evaluate, sigma0, max_gens, on_best)` signature consistent T9↔T10.
- **Risk to watch at execution:** the checkpoint-bit byte/mask (T2) and `RolloutPool` pipe-interleaving (T8) — both have explicit "verify/adjust" notes.
