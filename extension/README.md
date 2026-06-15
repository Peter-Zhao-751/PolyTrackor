# PolyTrackor Autoplayer (Chrome MV3)

Watch the optimizer's **seed (49894)** and **optimized (49866)** lines as two ghosts on Summer 5.
**Read-only — never submits** anything to the leaderboard.

## How it works

A page-context shim wraps `fetch`/`XMLHttpRequest`. When *armed*, it intercepts only the Summer 5
leaderboard read responses (`vps.kodub.com/v6/leaderboard` and `…/recordings`) and injects our two
recordings as ghost entries — cloning a real entry as a template so it stays in sync with the live
schema. The game then re-simulates each recording with its own physics to render the replay, so
watching is simultaneously the in-game fidelity check (the ghosts must finish on the predicted frames).
All other requests (and every non-GET) pass through untouched.

The substitution logic lives in `shim.js` and is unit-tested: `npm run test:extension`.

## Install

1. `chrome://extensions` → enable **Developer mode** → **Load unpacked** → select this `extension/` folder.

## Use

1. Open PolyTrack and the **Summer 5** track.
2. Click the extension icon. Load `runs/summer5/optimized.lv` into **Optimized** and the seed recording
   into **Seed** (drag the `.lv` file in, or paste the Lv string). Adjust the frame numbers if needed.
3. Click **Arm + reload game**.
4. Open Summer 5's leaderboard and **Watch** — both ghosts drive; they must finish on **49866 / 49894**.

Disarm by reloading the page without arming (or remove the extension).

## Files

- `manifest.json` — MV3, scoped to the PolyTrack origins.
- `shim.js` — pure substitution logic (classify URL, inject ghosts). Unit-tested.
- `inject.js` — page-context fetch/XHR wrapper that uses `shim.js`.
- `content.js` — injects `inject.js` into the page; relays popup config.
- `popup.html` / `popup.js` — load the two recordings and arm.
