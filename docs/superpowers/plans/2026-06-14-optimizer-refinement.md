# Optimizer Refinement (Plan 4.1) — Design + Implementation Plan

- **Date:** 2026-06-14
- **Status:** Implementing (design revised after empirical landscape probing — §2)
- **Depends on:** Plan 4 (optimizer infra) merged to `main`.
- **Motivating finding:** naive **global CMA-ES over all toggle-times does NOT beat a real human
  seed**. `finish_frame` is an *integer*; tiny input perturbations don't change it (flat fitness →
  CMA-ES flat-fitness early-stop) and large ones DNF. Both prior demo runs improved 0 frames.

## 1. Goal & three deliverables

Make the optimizer find a line **faster than its seed**. Per the spec §5 `refine.py` + the resume note:

1. **Continuous objective** — progress *along the racing line* at a fixed frame budget, instead of the
   integer finish frame. Gives the search a gradient (esp. in the off-track regime).
2. **Local integer refinement** (`refine.py`) — coordinate-/window-wise hill-climbing on integer
   toggle frames. **This is the engine that actually beats the seed** (see §2).
3. **Disable CMA-ES flat-fitness early-stop** — so a flat region doesn't terminate the run.

## 2. Empirical landscape (measured on the real Summer 5 seed — drives the design)

Single-toggle frame sweeps on the 49894-frame seed (rolled to seed+600, true finish per move):

| toggle (frame) | behaviour under ±1..±10 frame nudges |
|---|---|
| idx40 (4933), idx293 (45389), idx313 (47325), idx323 (48321) | **+0** every nudge — flat fitness |
| idx117 (14444), idx169 (24447), idx207 (34140) | **DNF** every nudge — off-track cliff |
| **idx273 (41465)** | **+1 → −6 frames (49894→49888); −1 → −5; ±2 → DNF** |

Conclusions:
- The landscape is **flat-or-cliff with rare razor-thin (±1) improving moves.** CMA-ES's continuous
  Gaussian can't reliably land an exact ±1 integer move and is punished by the surrounding DNF cliff —
  this is *why* global CMA-ES scored 0. **Integer coordinate descent can pick these up** (idx273 +1
  already buys 6 frames). So `refine` is the centerpiece; CMA-ES is a coarse/secondary pre-stage.
- The real seed **has headroom** reachable by `refine` — the headline demo needs **no detuning**.
  **VERIFIED RESULT:** refining just the 11-toggle window [41000,42000] takes Summer 5 from the seed's
  **49894 → 49884 (−10 frames)**, and the refined `.lv` re-sims to exactly 49884. (Where the original
  global CMA-ES got 0.) Full-run refine would likely find more.

Other measured facts (ground truth for the objective):
- `rollout().last_pos` **is the real car world position** (frame 1000 = `(0.3,25.3,−149)` ≈ start
  `(0,25,−160)`; the full path traces a sensible out-and-back). Valid only when `finished==False`.
- The `checkpoints` byte is **garbage when not finished** — popcount is non-monotone nonsense; do NOT
  use it to anchor progress.
- A **part-center centerline** is unusable: the track loops back so the finish-approach passes *near
  the start*, breaking naive nearest-segment projection (and the "1 frame before finish ⇒ near the
  finish part" assumption is false — pos there is `(−1.7,5.3,−197)`, behind the start).

## 3. Progress signal — `optimizer/trajectory.py` (reference = the seed's own line)

Don't guess a centerline. Use the **seed's dense per-frame trajectory** as the reference racing line.

- `build_reference(setup, seed_events, n_frames) -> np.ndarray (F,3)`: step the seed frame-by-frame
  once (~1.5 s for 49893 frames), recording `pos` each frame. Cheap, deterministic, exact racing line.
- `ReferenceProgress(ref).progress(last_pos, frame_hint, window=W) -> float`: window-projection.
  Search seed frames `[hint−W, hint+W]` for the nearest reference point to `last_pos`; project onto the
  adjacent segment for sub-frame continuity; return that **seed-frame index** as the progress value.
  - **Anchor by `frame_hint = frames_run`** (where the candidate stopped / went off-track) — reliable,
    unlike the checkpoint byte. Widen the window if the argmin lands on a window edge.
  - Progress is in **seed-frame units**: a candidate whose position matches where the seed was at a
    *later* frame is *ahead* (faster). Validated: the seed projected onto itself gives progress ≈
    budget, monotone (err −1), except at self-intersections (handled by the frames_run anchor + widen).

## 4. Continuous objective — `optimizer/objective.py`

Keep `rollout_cost` (discrete; existing tests pin it). **Add** `make_progress_cost(ref_progress, *, ceil=CEIL)`
→ `cost(result)`:

```
finished        → float(finish_frame)                         # ranked by frame; always << ceil
not finished    → ceil - ref_progress.progress(last_pos,      # more progress (further along seed
                                                frames_run)    #   line) → lower cost; continuous
```
`CEIL = 1e9` ≫ any finish frame (~5e4) and ≫ F, so **every non-finisher costs more than every
finisher** (no ordering inversion), yet non-finishers/DNFs are ordered continuously by how far along
the line they got — the gradient that steers the search away from cliffs and toward finishing.

**Budget:** CMA-ES rolls candidates to `max_frames = seed_frame − margin`; reaching the line's end by
that budget = finishing faster than the seed.

## 5. Refinement — `optimizer/refine.py` (centerpiece)

`refine(seed_events, evaluate, *, deltas=(-3,-2,-1,1,2,3), window_shifts=(±1 over small windows),
max_passes, max_evals) -> (best_events, best_cost)`. `evaluate(list_of_event_lists) -> list_of_costs`
is injected (real = pool+`make_progress_cost` at `max_frames=seed_frame+margin` so finishers report the
true frame; unit tests pass a synthetic evaluate).

- Operate on the **toggle-time vector** (reuse `parameterize`); `vector_to_events` guarantees validity
  (int ≥ 0, per-input monotonic, alternation preserved for `encode_recording`).
- Each **pass**: neighbours = {nudge coord *i* by each δ} ∪ {shift a contiguous window by ±1};
  evaluate ALL neighbours in one **batched pool call**; take the single **best-improving** move
  (greedy). Repeat until no neighbour improves, or `max_passes`/`max_evals`.
- Integer moves *change the integer finish frame* (idx273+1 → −6) — the frame-perfect polish CMA-ES
  misses. The progress term breaks ties / orders DNFs so refine can still rank a flat plateau.
- Deterministic (no RNG) → the demo result is reproducible.

## 6. CMA-ES — `optimizer/cmaes.py`

Add `ignore_flat_stop=False` + `opts=None`. When set: merge tolerance opts suppressing flat-fitness/
stagnation terminations, and only `break` on `es.stop()` if a *non-flat* condition fired
(`set(stop) ⊄ {tolfun, tolfunhist, tolfunrel, tolflatfitness, tolstagnation}`). Real stops (`tolx`,
`ftarget`, `conditioncov`, numerical) still halt. Default `False` → `test_cmaes` unchanged.

## 7. Orchestration — `optimizer/run.py`

`optimize_track(..., refine=False, cma_gens=…, refine_max_evals=…, budget_margin=1)`:
1. Build setup; roll seed → `seed_frame`; build the **reference trajectory**.
2. *(optional)* **CMA-ES coarse stage** over toggle-times, continuous objective, budget =
   `seed_frame−budget_margin`, `ignore_flat_stop=True`; checkpoint new-best finishers.
3. **Refine stage** (the workhorse) from the best-so-far (seed if CMA found nothing); checkpoint
   improvements.
4. `best` initialised to the seed ⇒ result **never worse than the seed** (keeps `test_optimize_e2e`
   green). Default `refine=False` keeps the 3-gen e2e fast; the CLI/demo enable refine.

## 8. Tests (TDD order)

1. `trajectory`: a known straight reference → `progress` monotone & frame-accurate; window widen on edge.
2. `objective`: `make_progress_cost` — finisher < any non-finisher; more progress → lower cost; the
   existing `rollout_cost` tests still pass.
3. `cmaes`: a flat-then-sloped synthetic objective — `ignore_flat_stop=True` runs past the plateau and
   beats the default early-stop; the quadratic test stays green.
4. `refine`: synthetic injected `evaluate` with a known better integer assignment — refine finds it,
   never returns a worse cost, output re-encodes; greedy best-move + batching verified.
5. **demo (slow/opt-in):** `refine` on the real Summer 5 seed → `finish_frame < 49894`; plus a fast
   deterministic detuned/short case for CI.

## 8b. Critique resolutions (adversarial design-critique workflow, all verified by re-measurement)

- **Finish hover-zone corruption (NEW, verified):** rollouts whose `max_frames` lands in the last
  ~40 frames before the seed's finish are unreliable — measured `budget=49880 → finished=True,
  finish_frame=49894, frames_run=33` (the car loops back near the finish gate at z≈−197 for the final
  frames; ending a rollout mid-zone flickers the finish flag). *(The synthesizer's exact example,
  budget 49892, did NOT reproduce — it's a clean deterministic DNF; the zone is real but not that
  specific frame.)* **Fix:** CMA budget = `seed_frame − budget_margin` with `budget_margin` default
  **100** (B well below the hover zone); refine rolls to `seed_frame + margin` (above the zone, where
  finishes break cleanly). Plus the guards below.
- **M3 guards in `make_progress_cost`:** if `finished` but `finish_frame > budget + small`, treat as
  suspect (worst non-finisher) not a win; if `not finished` but `last_pos is None`, treat as worst
  non-finisher (don't call progress(None)). Defensive `assert` that finishers have `last_pos is None`.
- **M4 frames_run off-by-one (verified):** the *finished* path reports `fr` not `fr+1`; the
  *non-finished* path is correct (`frames_run == max_frames`). **Resolution:** use `finish_frame` for
  finishers and `frames_run` only as the non-finisher projection anchor (where it's correct). Do NOT
  touch `server.mjs` (its 49894 regression pins `finish_frame`, not `frames_run`).
- **S1 computed CEIL:** `CEIL = 10 * F` (F = reference length in frames) — proportional to scale,
  guarantees every non-finisher (`CEIL − progress ≥ 9F`) > every finisher (`≤ ~F`); no magic 1e9.
- **S3 looping monotonicity:** add a synthetic looping-reference test for `progress` (the frames_run
  anchor + window keeps it from snapping to a nearby earlier pass).
- **M1/M5/S2 (centerline) — superseded:** the critics flagged the part-center centerline + checkpoint
  byte as unsound (correct — independently confirmed: popcount non-monotone, never reaches 8). The §3
  pivot to the **seed-trajectory reference anchored by `frames_run`** removes that dependency entirely.

## 8c. Post-implementation review (second workflow; result independently reproduced)

A second adversarial workflow reviewed the *implemented* code and independently re-ran the suite + demo
(reproduced 49894→49884 exactly; 77→79 passed/1 skipped). Outcome:
- **Fixed (must-fix):** `ReferenceProgress.progress` crashed (`argmin` of empty slice) when the
  `frames_run` hint exceeds the reference length F (refine budget = `seed_frame+margin` > F). Fixed by
  **clamping the hint into `[0, F-1]`** (the reviewer's `if lo>=hi: break` was itself buggy — leaves
  `j` undefined). Covered by `test_progress_hint_beyond_reference_does_not_crash` (+ negative hint).
- **Applied (recommended):** S1 — defensive `assert last_pos is None` for finishers in
  `make_progress_cost` (union invariant); S2 — docstring now states the ordering precondition
  (`budget < 9F`, always true here since `budget ~= F`).
- **Dropped (verified false):** the "cost-ordering invariant violated" and "`budget+1` lets corruption
  through" must-fix claims — both rest on `budget >> F`, which cannot occur (budget and F are both
  `seed_frame`-derived); the `49880 < budget` case they cited as "corruption" is the genuine −10 win.

## 9. Failure modes guarded against

- **Flat-or-cliff landscape** → integer `refine` (finds ±1 moves); progress term orders DNFs.
- **Checkpoint-byte garbage / self-intersecting track** → reference = seed trajectory, anchored by
  `frames_run`, window-widen on edge (NOT a part-center centerline, NOT the checkpoint byte).
- **Invalid recordings** → all candidates routed through `vector_to_events`; encode exercised in tests.
- **Cost-ordering inversion** → `CEIL ≫ frame + F`.
- **Subagent over-claim** (memory warning) → the beat-the-seed number is verified independently by a
  separate review workflow re-running the suite + demo.
