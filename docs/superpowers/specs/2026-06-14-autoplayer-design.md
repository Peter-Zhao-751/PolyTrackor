# PolyTrackor Autoplayer (Plan 5) — Design Spec

- **Date:** 2026-06-14
- **Status:** Approved (brainstorming) — pending implementation plan
- **Depends on:** Plans 1/3/4 + Plan 4.1 (optimizer beats the seed: Summer 5 49894 → 49884/49866) on `main` / `feat/optimizer-refinement`.
- **Implements:** the `extension/` unit of the overall design (`2026-06-14-polytrackor-design.md` §7.5), v1 = ghost/replay injection.

## 1. Summary

A **Chrome MV3 browser extension** that makes the real PolyTrack game replay our optimizer's output so
the user can **watch the bot drive**. v1 shows the **human seed (49894) and the optimized line (49866)
as two ghost cars side-by-side** on Summer 5, so you can see where the 28 frames are gained. Because
the game **re-simulates each recording with its own physics** to render the replay, watching the
optimized `.lv` *is* simultaneously the in-game **fidelity spot-check** (it must finish on the frame
`polysim` predicted). **Read-only / non-submitting** — never POSTs to the leaderboard.

## 2. Goal & success criteria (v1 "done")

On Summer 5, with the extension installed and armed:
1. The game's **Watch** flow shows two ghosts labelled `optimized (49866)` and `seed (49894)`.
2. Both ghosts drive the track and **finish on exactly the frames `polysim` predicted** (49866 / 49894),
   extending the fidelity guarantee from a human run to an optimized one, in the *real* game.
3. The extension **never** issues a write/submit request; all interception is on read (`GET`) responses
   the browser receives locally.
4. The two `.lv`s load from the optimizer's artifacts (`runs/<track>/optimized.lv` + the seed) or by
   drag-in.

## 3. Scope

**In (v1):**
- MV3 extension scoped to the PolyTrack origin; popup to load two recordings + arm/disarm.
- A **page-context fetch/XHR shim** that substitutes the Summer 5 leaderboard read responses with our
  two entries so the game's own ghost-watching UI renders them.
- A `.lv` loader (drag-in file, or read a `runs/<track>/manifest.json` to pick seed + optimized).

**Out (later / stretch):**
- **Submitting** anything to the leaderboard (permanent non-goal — §5).
- The **input-feed hook** ("live bot" that drives the actual player car) — that's the overall design's
  extension v2.
- The **full progression viewer** (seed → every intermediate best → optimized). v1 is seed-vs-optimized
  only; the manifest currently holds just seed + final, so a progression viewer would also need a refine
  enhancement to checkpoint each improvement.
- **Generalizing across tracks** and **Firefox packaging** (the shim is portable; packaging is a later add).
- **Automated** in-game verification (Playwright headless replay, overall design §8 approach C) — a
  fast-follow that can turn the manual watch into a CI spot-check.

## 4. Key decisions

| Decision | Choice | Rationale |
|---|---|---|
| Vehicle | **Chrome MV3 extension** | User's pick; polished, reusable; `extension/` is reserved for it. |
| Injection | **Read-only leaderboard interception** (primary) | Only mechanism that cleanly yields **two side-by-side ghosts** via the game's own Watch UI + rendering. |
| Fallback | **localStorage `record_` write** | Simple, fully offline single-ghost path; also used to set the "self" PB. |
| Experience | **Seed vs optimized, two ghosts** | See *where* the 28 frames are gained; doubles as the fidelity spot-check. |
| Transform | **None** | Our `.lv` already IS a valid game recording string (`codec.recording`); the game decodes it. |

## 5. Ethics / ToS (unchanged from overall design §4)

Strictly **local and read-only**. The shim rewrites **only `GET` response bodies our own browser
receives**, to display our own optimized run as ghosts; it issues **no** mutating/submit/verify request
(`POST /leaderboard`, verification endpoints, etc.). This is local display spoofing, not leaderboard
manipulation — no bot run ever reaches the public board. If the goal ever changes, revisit explicitly.

## 6. Architecture (`extension/`, each file one job)

- **`manifest.json`** — MV3; `host_permissions` limited to the PolyTrack origin; registers the content
  script and exposes `inject.js` as a web-accessible resource; declares the popup.
- **`inject.js`** *(page context)* — the fetch/XHR shim. Wraps `window.fetch` and `XMLHttpRequest`;
  when **armed**, detects the Summer 5 **leaderboard list** and **`getRecordings`** `GET`s and returns
  our two synthetic entries (recording string + time + nickname + any `verified` flag the UI needs);
  everything else passes through untouched. The only unit needing RE.
- **`content.js`** *(content script)* — injects `inject.js` into the page; bridges popup ↔ shim via
  `window.postMessage` (recordings, active track id, armed state).
- **`popup.html` / `popup.js`** — load two recordings (drag-in `.lv`, or parse a `runs/<track>/manifest.json`
  to offer seed + optimized), choose the track, arm/disarm, and show predicted frames.

## 7. Data flow

```
runs/summer5/optimized.lv + seed .lv
        │  (drag-in or manifest)
     popup.js ──postMessage──> content.js ──inject──> inject.js (page shim, armed)
        │
   game requests Summer 5 leaderboard (GET) ──shim──> returns [optimized 49866, seed 49894]
        │
   user clicks Watch ──> game re-simulates both recordings ──> two ghosts drive
        │
   finish frames == 49866 / 49894  (in-game fidelity confirmation)
```

## 8. Validation & error handling

- **Version pin:** the recordings were optimized against game **v0.6.2**; if the live site's physics
  build differs, the replay could desync. The popup surfaces the pinned version and warns on mismatch
  (best-effort; full build-number gating is the overall design's determinism guard).
- **Pass-through safety:** the shim mutates only the matched Summer 5 read endpoints while armed; all
  other requests (and all non-GET) are untouched, so the game is fully functional with the extension
  installed. Disarming restores stock behaviour.
- **Recording validity:** the loaded `.lv` must `codec.recording.decode` cleanly (already guaranteed for
  optimizer output); the popup rejects malformed strings.
- **Fidelity is the acceptance test:** if a ghost finishes on a different frame than predicted, that's a
  real desync to investigate (it would contradict the Plan 3/4 fidelity proof).

## 9. Testing strategy

- **Shim logic (unit, Node/JSDOM):** given a mocked leaderboard response of the real shape, the shim
  returns our two entries for Summer 5 and passes other URLs through unchanged; non-GET is never touched.
- **`.lv` validity:** loaded recordings round-trip through `codec` (already covered by `tests/`).
- **Manual acceptance (= fidelity spot-check):** install, arm, open Summer 5, Watch → both ghosts finish
  at 49866 / 49894.
- **Optional fast-follow:** automate the spot-check with the Playwright headless-replay harness.

## 10. Early unknowns to resolve first (Plan task 0 — RE)

1. **Exact v6 leaderboard shapes:** the `leaderboard?version=…` list and `getRecordings` request/response
   JSON (entry fields: `recording`, `time`, `nickname`, `userToken`/`tokenHash`, `verified`, ids).
   Capture from a live session (read-only) or from `main.bundle.js` request assembly.
2. **Does official-track Watch require a `verified` state** we must set in the synthetic entries?
3. **`record_<hash>` key derivation** (the `polytrack_v4_prod_record_*` localStorage key — likely the
   track id hash) for the localStorage fallback / setting the "self" PB.

## 11. Proposed layout

```
extension/
  manifest.json     # MV3
  inject.js         # page-context fetch/XHR shim (the RE-heavy piece)
  content.js        # content script: injects inject.js, bridges popup<->page
  popup.html
  popup.js          # load 2 recordings (drag-in or runs/<track>/manifest.json), arm/disarm
tests/
  test_autoplayer_shim.*   # Node/JSDOM unit test of the substitution logic
```
