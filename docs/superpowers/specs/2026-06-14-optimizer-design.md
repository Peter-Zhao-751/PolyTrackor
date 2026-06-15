# PolyTrackor Optimizer — Design Spec

- **Date:** 2026-06-14
- **Status:** Approved (brainstorming) — pending implementation plan
- **Depends on:** Plan 1 (headless physics) + Plan 3 (`polysim` + fidelity), both merged to `main`.

## 1. Summary

Build the **racing-line optimizer** (Plan 4): given a track and a **seed run**, search for an input
sequence that finishes in fewer frames, evaluated against the fidelity-proven `polysim`. v1 seeds from
the **user's own exported Summer 5 replay** and must produce a line that **beats that seed**, confirmed
in-sim and spot-checked in the real game. Throughout, it writes **replayable checkpoint recordings** of
each improvement so the progression can be watched later in the extension.

## 2. Goal & success criteria (v1 "done")

On **Summer 5**, seeded from the user's personal replay:
1. The optimizer produces an input sequence with **`finish_frame` strictly less than the seed's**.
2. The result `finished == True` and stays on-track in `polysim`, and is **reproducible** (determinism).
3. It is encoded to a valid `.lv` recording and **spot-checked in the real game** (the real game finishes
   on the same frame `polysim` predicted — extending the Plan 3 fidelity guarantee from a human run to an
   optimized one).
4. **Improvement checkpoints** are written as replayable `.lv` files with a manifest.

## 3. Scope

**In:**
- Staged optimizer: **seed → CMA-ES (toggle-time parameterization) → light local refinement**.
- A **batch `rollout`** path in the Node host (one message per candidate, not 50k) + a **parallel worker pool**.
- **Checkpoint artifacts:** best-run `.lv` recordings (seed, each new best, every N generations) + manifest,
  plus periodic **optimizer-state** snapshots for resume.
- **Validation:** in-sim (finish + beats-seed + reproducible) and a **semi-manual in-game spot-check**.
- Seed ingestion from the **user's exported PolyTrack replay**.

**Out (later plans / stretch):**
- The **full automated in-game replay extension** = Plan 5 (v1 does a manual/scripted spot-check).
- **Reinforcement learning** and **cross-track generalization**.
- **Frame-perfect MCTS** refinement (v1 keeps refinement light).
- **Save/restore partial re-sim** (stretch; not required for v1).

## 4. Key decisions (from brainstorming)

| Decision | Choice | Rationale |
|---|---|---|
| Method | **Staged CMA-ES + light refinement** | Most sample-efficient for single-track WR; CMA-ES > vanilla GA on this black-box. |
| Seed | **User's own exported Summer 5 replay** | Unambiguously the user's data; beating *their* time is the motivating goal. |
| v1 bar | **Beat the seed + validate in-game** | Proves the full loop end-to-end before chasing the absolute WR. |
| Parameterization | **Toggle event times** | Compact (~hundreds of params, matches the recording), local nudges = TAS-style tweaks. |
| Checkpointing | **Replayable best-run `.lv` per improvement + manifest** | Watch the line get faster in the extension; also state-resume for long runs. |

## 5. Architecture (components, each one job)

**Optimization core (`optimizer/`):**
- `seed.py` — parse the user's exported Summer 5 replay → the seed input sequence / toggle events. *(The
  exact replay-export wrapper is a small early RE step — see §10; it may just wrap the `Lv` we already decode.)*
- `parameterize.py` — the search vector ⇄ input sequence. v1 vector = **toggle event times** (seeded from
  the run); supports nudging times and optional add/remove of a toggle.
- `objective.py` — input sequence → `polysim` rollout → **cost**. Finished: `finish_frame`. Not finished:
  `BIG − progress` (furthest checkpoint + arc-length to the next, from `codec.track`), plus off-track/DNF
  penalties. Reads the 227-byte car-state buffer.
- `cmaes.py` — CMA-ES loop (the `cma` library) over the toggle-time vector; evaluates a population in
  parallel via the worker pool.
- `refine.py` — local hill-climbing on raw toggles for frame-perfect polish *(light in v1)*.
- `checkpoints.py` — write best-run `.lv` artifacts + `manifest.json`; serialize/restore CMA-ES state.
- `run.py` — orchestrates seed → CMA-ES → (refine) → best → `codec.recording.encode` → `optimized.lv`; CLI.
- `validate.py` — re-confirm in-sim; emit the recording + the in-game spot-check procedure.

**Simulator additions (`polysim/`):**
- `host/server.mjs` — **add a `rollout` command**: take a full input sequence, step it headlessly, return
  `{finished, finish_frame, off_track, checkpoints, last_pos, …}`. Collapses ~50k RPCs → 1 per candidate.
- `bridge.py` — add `rollout(setup, input_frames) -> dict`.
- `pool.py` *(new)* — a pool of `PolySim` worker processes for parallel population evaluation.

**Deps:** `cma`, `numpy` (pip, into the existing uv venv).

## 6. Data flow

```
user's Summer 5 replay ──seed.py──> seed input sequence ──parameterize──> toggle-time vector (x0)
        │
   cmaes.py  ⟲  for each candidate: parameterize→inputs → pool→polysim.rollout → objective→cost   (parallel)
        │                                   │
        │                         checkpoints.py: on new best / every N gen → write runs/summer5/<gen>_<frame>.lv + manifest
        ▼
   best vector → inputs → codec.recording.encode → runs/summer5/optimized.lv
        │
   validate.py: in-sim re-confirm (frame < seed, finished, reproducible) + in-game spot-check (real game == predicted frame)
```

## 7. Checkpointing (first-class feature)

- **Improvement recordings:** `checkpoints.py` writes the best-so-far input sequence as a `.lv` under
  `runs/<track>/` — at the **seed**, on **every new best**, and **every N generations** — named
  `<gen>_<finish_frame>.lv`, with a `runs/<track>/manifest.json` listing `{gen, finish_frame, timestamp,
  file, delta_vs_seed}`. Purpose: replay the progression in the extension (Plan 5) to *see* the line improve.
- **Resume state:** periodically serialize the CMA-ES state (`optimizer_state.pkl`) so a long run can stop/resume.

## 8. Performance

The bottleneck is sim throughput. v1 addresses it with: (a) the **batch `rollout`** command (1 RPC/candidate),
(b) a **parallel worker pool** sized to cores. **Save/restore partial re-sim** (re-run only the suffix after a
late tweak) is a *stretch* for the refinement stage, gated on whether the WASM physics state can be snapshotted.

## 9. Validation & error handling

- **Reject** any candidate that doesn't finish or leaves the track (cost ordering keeps non-finishers worse
  than any finisher, with progress-shaping so the search can climb toward finishing).
- **`rollout` regression guard:** the batch `rollout` must produce the *same* `finish_frame` as the existing
  frame-by-frame fidelity path — cross-checked on the seed (must reproduce its known frame). This protects the
  speedup from silently diverging.
- **Determinism:** the winning sequence yields the same frame on re-run.
- **In-game spot-check:** the optimized `.lv` replays in the real game on the predicted frame.

## 10. Testing strategy

- `objective`: finishing cost < any non-finishing cost; full-throttle beats idle on a straight; progress
  shaping monotonic in checkpoints reached.
- `parameterize`: toggle-times ⇄ input-sequence round-trip identity; seed vector reconstructs the seed inputs.
- `rollout`: **equals the frame-by-frame result** (regression-guards §9) — reproduces the seed's exact frame.
- `cmaes`: converges on a synthetic convex objective; on Summer 5 returns `finish_frame ≤ seed`.
- `checkpoints`: a new best writes a `.lv` + manifest entry; resume restores CMA-ES state and continues.
- **End-to-end:** seed user replay → optimize → `finish_frame < seed` → valid `.lv` → in-sim reproducible.

## 11. Early unknowns / stretch

1. **Replay-export format** of the user's run (small RE in `main.bundle.js`, or inferred from a sample the
   user provides) — likely wraps the `Lv` we already decode.
2. **Save/restore** of WASM physics state (enables partial re-sim; stretch).
3. How much CMA-ES alone beats a personal run vs needing the refinement stage (seed has headroom since a
   personal run isn't frame-perfect).

## 12. Proposed repo layout

```
optimizer/
  seed.py  parameterize.py  objective.py  cmaes.py  refine.py  checkpoints.py  run.py  validate.py
polysim/
  host/server.mjs   # + rollout command
  bridge.py         # + rollout()
  pool.py           # new: parallel worker pool
runs/<track>/       # generated: <gen>_<frame>.lv + manifest.json + optimizer_state.pkl  (git-ignored)
tests/  test_objective.py  test_parameterize.py  test_rollout.py  test_cmaes.py  test_checkpoints.py  test_optimize_e2e.py
```
