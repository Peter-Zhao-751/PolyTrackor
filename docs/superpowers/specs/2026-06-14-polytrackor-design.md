# PolyTrackor — Design Spec

- **Date:** 2026-06-14
- **Status:** Approved (brainstorming) — pending implementation plan
- **Owner:** Peter

## 1. Summary

PolyTrackor is an **automated TAS (tool-assisted speedrun) pipeline** for the web game
[PolyTrack](https://www.kodub.com/apps/polytrack) by Kodub. For a single official track, it
optimizes a frame-perfect input sequence against an **exact, headless copy of the game's own
physics**, encodes that sequence into a PolyTrack recording, and replays it into the real game
locally so the user can watch a bot drive the line.

The pipeline produces world-record-quality racing lines by search/optimization rather than by
human play.

## 2. Goal & success criteria

**v1 definition of done:** On one official track, the full pipeline runs
`extract → optimize → encode → replay in the real browser game`, and the car completes the track
with a finish time that:

1. **matches the simulator's predicted time exactly** (determinism contract holds), and
2. **beats a baseline centerline/human run**.

This single milestone exercises every component and proves the determinism contract.

## 3. Scope

**In scope (v1):**
- One pinned game version, one official track, end-to-end.
- Headless simulator wrapping the game's real WASM physics.
- An offline optimizer that emits a frame-indexed input sequence.
- A recording codec (binary `Lv` + plaintext TAS).
- A thin local autoplayer (browser extension/userscript) that replays the result for the user to watch.

**Out of scope (v1):**
- **Submitting runs to the official leaderboard.** This is an explicit non-goal — see §4.
- Generalizing across all tracks or custom/community tracks (planned later).
- Live closed-loop control / reacting to game state in real time (open-loop replay only).
- Multiplayer.

## 4. Ethics / Terms-of-Service stance

The user's chosen goal is a **local autoplayer they run and watch — not submitting** automated runs
to PolyTrack's official public leaderboard. Submitting bot-driven runs to the human leaderboard
would violate the game's terms and is treated as cheating (it displaces real players on a solo
developer's board). PolyTrackor therefore:

- **Never** calls any mutating/submission endpoint (`POST /leaderboard`, verification endpoints, etc.).
- Operates entirely locally against a pinned copy of the game.

If the goal ever changes, this stance must be revisited explicitly.

## 5. Key decisions (made during brainstorming)

| Decision | Choice | Rationale |
|---|---|---|
| Implementation language (sim + optimizer) | **Python** | Best ecosystem for optimization/RL; user is strong in Python. |
| Initial scope | **One track, end-to-end** | Prove the pipeline + determinism contract before generalizing. |
| End use | **Autoplayer, non-submitting** | Legitimate, fully local; see §4. |
| Control model | **Open-loop replay** | Physics is deterministic, so a precomputed input sequence replays exactly. |
| Simulator source | **(A) Headless WASM physics** | Only approach that *guarantees* the optimized inputs survive replay in the real game. |

Rejected simulator alternatives: **(B)** reimplement physics in Python — fastest but high risk of
determinism mismatch breaking replay; **(C)** drive the real game headless via Playwright — exact
but too slow to batch. (C) is retained only as a *validation harness* (see §8).

## 6. Background facts (confirmed via recon)

- PolyTrack's physics is **C++ compiled to WASM** (rewritten from Bullet in v0.6.0) and **deterministic**,
  gated by a built-in self-test and a physics **build number**.
- Inputs are **5 discrete toggles**: up / down / left / right / reset, recorded as state-change events
  at a frame number.
- Recording format (`Lv`): toggle events → delta-encoded frame numbers → deflate → URL-safe base64.
  Max 5,999,999 frames; submissions cap <10,000 chars.
- A plaintext TAS format already exists: `frame#,keys` (e.g. `500,wd`), with community tooling
  (`tas_to_ghost.py`) that injects a recording as a ghost for playback.

## 7. Architecture

Five units, each with one clear purpose, a defined interface, and independent testability.

### 7.1 `extractor/` — asset + track extraction
Pulls a **pinned** game version's physics WASM + JS glue and the chosen track's definition. Pins the
version and its physics build number (determinism is version-specific).
- **Interface:** `extract(version) -> {wasm, glue, tracks}`
- **Outputs:** `physics.wasm` (+ glue), `track.json` (decoded track code), recording-codec spec.

### 7.2 `polysim/` — headless deterministic simulator (the core)
Wraps the game's WASM physics with no rendering; gym-like API.
- **Interface:**
  - `reset(track) -> State`
  - `step(input_bitmask) -> State`  *(one physics tick; input = up/down/left/right/reset)*
  - `State = {pos, vel, rot, ang_vel, on_track, checkpoint_idx, finished, frame}`
  - `snapshot() -> Handle` / `restore(Handle)`  *(full physics-state save/restore for branching search)*
- **Requirements:** deterministic; **batchable** across worker processes for the optimizer.
- **Binding:** spike **(a)** a Node worker hosting WASM+glue over fast IPC (reuses the game's glue
  verbatim — lowest friction); keep **(b)** raw `.wasm` via `wasmtime-py` as the speed path.
- **Acceptance contract:** a recording built from a `step()` sequence replays in the *real* game to
  the **identical finish frame**. This equality is the component's acceptance test.

### 7.3 `optimizer/` — input-sequence optimizer
- **Interface:** `optimize(track, sim) -> InputSequence`
- **Staged, pluggable strategies:**
  1. **Seed** — a centerline / waypoint pure-pursuit controller to get *any* finishing run.
  2. **Parametric** — represent the plan as toggle-timing parameters per track segment; optimize with
     **CMA-ES / hill-climbing**. Objective = finish time + shaped penalties for off-track, missed
     checkpoints, or DNF.
  3. **Refinement (optional)** — local frame-level search / MCTS using state snapshots for the final
     few percent (the frame-perfect details).
- v1 targets stages 1–2; stage 3 is optional.

### 7.4 `codec/` — recording encode/decode
Port of the `Lv` format (toggle-events → delta frames → deflate → URL-safe base64) **and** a
plaintext-TAS (`frame#,keys`) reader/writer for human-editable, tool-interoperable files.
- **Interface:** `encode(InputSequence) -> recording_str`, `decode(recording_str) -> InputSequence`
- Shared by `polysim` (load TAS seeds) and `extension` (deliver result).

### 7.5 `extension/` — local autoplayer (thin JS)
Takes a recording and makes the real game play it back for the user to watch.
- **v1:** ghost/replay injection (the proven `tas_to_ghost` mechanism).
- **v2 (optional):** hook the game's per-frame input read to feed our toggles directly ("live bot" feel).
- **Never** calls submission/leaderboard endpoints.

## 8. Data flow

```
extractor ──> (physics.wasm, track.json) ──> polysim <──> optimizer  (millions of rollouts)
                                                              │
                                                       best InputSequence
                                                              │
                                                       codec.encode
                                                              │
                                                        recording.txt
                                                              │
                                                   extension injects / plays  ──> watch in real game
                                                              │
                                            validation: headless-replay (approach C)
                                            confirms  sim_time == real_game_time
```

## 9. Determinism contract, guards & error handling

- **Pin** game version + physics build number; **refuse to run** if the live game's build differs from
  what we optimized against (prompt the user to re-extract).
- **Golden-trace regression test:** a fixed input sequence must produce a byte-identical state trace on
  every run and match a stored golden trace.
- **Optimizer guards:** a candidate's time counts only if the run actually finishes and stays on-track;
  reject desyncs, off-track excursions, and DNFs.

## 10. Testing strategy

- **`polysim`:** golden-trace determinism test; round-trip vs the real game (headless replay, approach C)
  on a known TAS.
- **`codec`:** encode/decode round-trip == identity; cross-check against a real recording string emitted
  by the game.
- **`optimizer`:** on a trivial straight track the optimum is full-throttle; finish time improves
  monotonically across stages; never returns a non-finishing run.
- **End-to-end:** the v1 milestone in §2.

## 11. Early unknowns to resolve first

1. Exact physics **tick rate** and the precise **input-sampling model** (confirm from the WASM or by
   instrumenting a known TAS).
2. **WASM-glue extraction friction** (the bundle is minified) — mitigated by the existing
   reverse-engineered clean client and the AI-training fork.
3. **Snapshot/restore** feasibility of full physics state (required for MCTS; nice-to-have for CMA-ES).

## 12. Proposed repository layout

```
PolyTrackor/
  docs/superpowers/specs/2026-06-14-polytrackor-design.md
  extractor/      # asset + track extraction (Python, optional Node helper)
  polysim/        # headless sim wrapper (Python + Node worker / wasmtime-py)
  optimizer/      # CMA-ES / hill-climb / MCTS
  codec/          # Lv recording + plaintext TAS
  extension/      # thin JS userscript / browser extension
  tests/
  pyproject.toml
```

## 13. Prior art / references

- PolyTrack 0.6.0 devlog (C++ physics rewrite): https://kodub.itch.io/polytrack/devlog/1454034/polytrack-060-multiplayer-car-customization
- Reverse-engineered client + backend API docs: https://github.com/htmlunblockedgames/polytrack-0.5.2-clean/blob/main/API.md
- TAS format + tooling (`tas_to_ghost.py`): https://github.com/beatrixwashere/polytracktas
- AI-training fork: https://github.com/Hexcein-moonsters/polytrack (→ `polytrack_AI`)
- Modding tools mirror: https://github.com/polytrackmods/polytools
