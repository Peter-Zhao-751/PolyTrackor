# Autoplayer Extension (Plan 5) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Chrome MV3 extension that makes the real PolyTrack game replay our optimizer's seed + optimized lines as two side-by-side ghost cars on Summer 5 (read-only, non-submitting).

**Architecture:** A page-context shim wraps `fetch`/`XMLHttpRequest`; when armed, for the Summer 5 leaderboard reads it **clones a real leaderboard entry as a template** and injects our two recordings (so we never hardcode `carStyle`/`verifiedState`), and for `recordings?ids=` it returns our Lv strings. The substitution logic lives in a pure, unit-tested module (`extension/shim.js`); the content script + popup are thin glue that feed it the two recordings and an armed flag.

**Tech Stack:** Vanilla JS (ES modules), Chrome MV3, Node's built-in test runner (`node --test`) for the pure logic. Recordings are the optimizer's `.lv` strings (already valid game recordings — no transform). Reference: spec `docs/superpowers/specs/2026-06-14-autoplayer-design.md`; the game bundle `assets/game/0.6.2/main.bundle.js`.

**API shapes (RE'd from the bundle):**
- `GET https://vps.kodub.com/v6/leaderboard?version=0.6.2&trackId=<TID>&skip=&amount=&onlyVerified=` → `{ total:number, entries:[{ id, userId, nickname, frames, time, carStyle, verifiedState, countryCode }] }`
- `GET https://vps.kodub.com/v6/recordings?version=0.6.2&ids=<id1,id2>` → `[{ recording, verifiedState, frames, carStyle }]` (array aligned to ids; `null` for missing)
- `GET https://vps.kodub.com/v6/leaderboardUserEntry?version=0.6.2&...` → `{ position, frames, id }`
- Summer 5 `trackId = 7603aaeffa1989a649dfaa8e1804bed4481b49df233e377687d0669899566e52`

---

### Task 1: `shim.js` — endpoint classification

**Files:**
- Create: `extension/shim.js`
- Test: `tests/test_autoplayer_shim.mjs`

- [ ] **Step 1: Write the failing test**

```js
// tests/test_autoplayer_shim.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { classifyUrl } from "../extension/shim.js";

const TID = "7603aaeffa1989a649dfaa8e1804bed4481b49df233e377687d0669899566e52";

test("classifies the leaderboard list for the active track", () => {
  const u = `https://vps.kodub.com/v6/leaderboard?version=0.6.2&trackId=${TID}&skip=0&amount=10&onlyVerified=false`;
  assert.deepEqual(classifyUrl(u, TID), { kind: "leaderboard", trackId: TID, ids: null });
});

test("classifies recordings and parses ids", () => {
  const u = `https://vps.kodub.com/v6/recordings?version=0.6.2&ids=-1,-2`;
  assert.deepEqual(classifyUrl(u, TID), { kind: "recordings", trackId: null, ids: ["-1", "-2"] });
});

test("ignores a different track and unrelated urls", () => {
  assert.equal(classifyUrl(`https://vps.kodub.com/v6/leaderboard?version=0.6.2&trackId=deadbeef&skip=0&amount=10&onlyVerified=false`, TID), null);
  assert.equal(classifyUrl("https://example.com/x", TID), null);
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `node --test tests/test_autoplayer_shim.mjs`
Expected: FAIL — `classifyUrl` is not exported / module missing.

- [ ] **Step 3: Write minimal implementation**

```js
// extension/shim.js
// Pure substitution logic for the autoplayer shim. No DOM/network here so it unit-tests under node.

const LB_HOST = "vps.kodub.com";

export function classifyUrl(url, activeTrackId) {
  let u;
  try { u = new URL(url, "https://vps.kodub.com"); } catch { return null; }
  if (u.hostname !== LB_HOST) return null;
  const p = u.pathname;
  const q = u.searchParams;
  if (p.endsWith("/leaderboard")) {
    if (q.get("trackId") !== activeTrackId) return null;
    return { kind: "leaderboard", trackId: activeTrackId, ids: null };
  }
  if (p.endsWith("/recordings")) {
    const ids = (q.get("ids") || "").split(",").filter(Boolean);
    return { kind: "recordings", trackId: null, ids };
  }
  if (p.endsWith("/leaderboardUserEntry")) {
    if (q.get("trackId") !== activeTrackId) return null;
    return { kind: "userEntry", trackId: activeTrackId, ids: null };
  }
  return null;
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `node --test tests/test_autoplayer_shim.mjs`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add extension/shim.js tests/test_autoplayer_shim.mjs
git commit -m "feat(extension): autoplayer shim endpoint classification"
```

---

### Task 2: `shim.js` — inject our ghosts into the responses

**Files:**
- Modify: `extension/shim.js`
- Test: `tests/test_autoplayer_shim.mjs`

Our two ghosts use sentinel ids `-1` (optimized) and `-2` (seed) so they never collide with real recording ids. `injectLeaderboard` prepends them, cloning a real entry as a template (falling back to a built-in default if the board is empty). `injectRecordings` returns our Lv strings for the sentinel ids and `null` for any others requested.

- [ ] **Step 1: Write the failing test**

```js
// append to tests/test_autoplayer_shim.mjs
import { injectLeaderboard, injectRecordings, GHOST_IDS } from "../extension/shim.js";

const GHOSTS = [
  { id: GHOST_IDS.optimized, nickname: "optimized", frames: 49866, recording: "LV_OPT" },
  { id: GHOST_IDS.seed,      nickname: "seed",      frames: 49894, recording: "LV_SEED" },
];

test("injectLeaderboard prepends both ghosts and bumps total", () => {
  const real = { total: 5, entries: [
    { id: 100, userId: "u", nickname: "WR", frames: 49000, time: 49000, carStyle: { a: 1 }, verifiedState: 2, countryCode: "US" },
  ]};
  const out = injectLeaderboard(real, GHOSTS);
  assert.equal(out.total, 7);
  assert.deepEqual(out.entries.slice(0, 2).map(e => e.id), [GHOST_IDS.optimized, GHOST_IDS.seed]);
  assert.equal(out.entries[0].frames, 49866);
  assert.equal(out.entries[0].nickname, "optimized");
  assert.deepEqual(out.entries[0].carStyle, { a: 1 });        // cloned from the template
  assert.equal(out.entries[0].verifiedState, 2);              // cloned -> watchable
  assert.equal(out.entries[2].id, 100);                       // real entries preserved after ours
});

test("injectLeaderboard works on an empty board via the default template", () => {
  const out = injectLeaderboard({ total: 0, entries: [] }, GHOSTS);
  assert.equal(out.total, 2);
  assert.equal(out.entries.length, 2);
  assert.equal(typeof out.entries[0].carStyle, "object");
});

test("injectRecordings returns our Lv for sentinel ids, null otherwise, aligned to ids", () => {
  const out = injectRecordings(["-1", "999", "-2"], GHOSTS);
  assert.equal(out[0].recording, "LV_OPT");
  assert.equal(out[0].frames, 49866);
  assert.equal(out[1], null);
  assert.equal(out[2].recording, "LV_SEED");
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `node --test tests/test_autoplayer_shim.mjs`
Expected: FAIL — `injectLeaderboard` / `injectRecordings` / `GHOST_IDS` not exported.

- [ ] **Step 3: Write minimal implementation**

```js
// append to extension/shim.js
export const GHOST_IDS = { optimized: -1, seed: -2 };

const DEFAULT_TEMPLATE = {
  userId: "polytrackor", carStyle: { color: 0 }, verifiedState: 2, countryCode: "XX",
};

function entryFromGhost(g, template) {
  return {
    id: g.id,
    userId: template.userId,
    nickname: g.nickname,
    frames: g.frames,
    time: g.frames,                 // game reads `frames`; keep `time` consistent
    carStyle: template.carStyle,
    verifiedState: template.verifiedState,
    countryCode: template.countryCode,
  };
}

export function injectLeaderboard(real, ghosts) {
  const template = (real.entries && real.entries[0]) || DEFAULT_TEMPLATE;
  const ours = ghosts.map(g => entryFromGhost(g, template));
  return { total: (real.total || 0) + ours.length, entries: [...ours, ...(real.entries || [])] };
}

export function injectRecordings(ids, ghosts) {
  const byId = new Map(ghosts.map(g => [String(g.id), g]));
  return ids.map(id => {
    const g = byId.get(String(id));
    if (!g) return null;
    return { recording: g.recording, verifiedState: 2, frames: g.frames, carStyle: { color: 0 } };
  });
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `node --test tests/test_autoplayer_shim.mjs`
Expected: PASS (6 tests).

- [ ] **Step 5: Commit**

```bash
git add extension/shim.js tests/test_autoplayer_shim.mjs
git commit -m "feat(extension): inject seed+optimized ghosts into leaderboard/recordings responses"
```

---

### Task 3: `inject.js` — page-context fetch/XHR wrapper

**Files:**
- Create: `extension/inject.js`

This runs in the page (so it can wrap the game's own `fetch`/`XHR`). It holds armed state + the two ghosts, received via `window.postMessage`. It delegates all decisions to `shim.js`. Hard to unit-test (browser globals), so it is thin and verified by the manual acceptance run in Task 7.

- [ ] **Step 1: Implement**

```js
// extension/inject.js  (loaded as a module from a web-accessible URL set on window.__POLYTRACKOR_SHIM_URL__)
import { classifyUrl, injectLeaderboard, injectRecordings } from "/* replaced at load */ ";

const state = { armed: false, trackId: null, ghosts: [] };

window.addEventListener("message", (e) => {
  if (e.source !== window || !e.data || e.data.__polytrackor !== "config") return;
  state.armed = !!e.data.armed;
  state.trackId = e.data.trackId || state.trackId;
  state.ghosts = e.data.ghosts || state.ghosts;
});

function maybeTransform(url, text) {
  if (!state.armed) return null;
  const c = classifyUrl(url, state.trackId);
  if (!c) return null;
  try {
    if (c.kind === "leaderboard") return JSON.stringify(injectLeaderboard(JSON.parse(text), state.ghosts));
    if (c.kind === "recordings") return JSON.stringify(injectRecordings(c.ids, state.ghosts));
  } catch { return null; }
  return null;            // userEntry + anything else: pass through untouched
}

const realFetch = window.fetch;
window.fetch = async function (input, init) {
  const url = typeof input === "string" ? input : input.url;
  const res = await realFetch.apply(this, arguments);
  if (state.armed && classifyUrl(url, state.trackId)) {
    const text = await res.clone().text();
    const swapped = maybeTransform(url, text);
    if (swapped != null) return new Response(swapped, { status: 200, headers: res.headers });
  }
  return res;
};

const RealXHR = window.XMLHttpRequest;
window.XMLHttpRequest = class extends RealXHR {
  open(method, url, ...rest) { this.__ptUrl = url; this.__ptGet = String(method).toUpperCase() === "GET"; return super.open(method, url, ...rest); }
  get responseText() {
    const real = super.responseText;
    if (this.__ptGet && this.readyState === 4) {
      const swapped = maybeTransform(this.__ptUrl, real);
      if (swapped != null) return swapped;
    }
    return real;
  }
};
```

> The `import` specifier is a placeholder: Task 4 injects this file as a module whose import of `shim.js` resolves to the extension's web-accessible URL. Implement by having `content.js` fetch `inject.js` text, replace the import specifier with the real `chrome.runtime.getURL("shim.js")`, and inject it as a `<script type="module">`. (Verified in Task 4.)

- [ ] **Step 2: Sanity check (syntax)**

Run: `node --check extension/inject.js`
Expected: no output (valid syntax). (The import line will fail at runtime only in-page, not on `--check`.)

- [ ] **Step 3: Commit**

```bash
git add extension/inject.js
git commit -m "feat(extension): page-context fetch/XHR shim wiring"
```

---

### Task 4: `content.js` — inject the page shim + bridge messages

**Files:**
- Create: `extension/content.js`

- [ ] **Step 1: Implement**

```js
// extension/content.js  (content script; runs in the isolated world)
(async () => {
  const shimUrl = chrome.runtime.getURL("shim.js");
  let code = await (await fetch(chrome.runtime.getURL("inject.js"))).text();
  // Resolve inject.js's shim import to the real extension URL, then inject as a module.
  code = code.replace(/from\s+"[^"]*\/\* replaced at load \*\/\s*"/, `from "${shimUrl}"`);
  const blob = new Blob([code], { type: "text/javascript" });
  const url = URL.createObjectURL(blob);
  const s = document.createElement("script");
  s.type = "module"; s.src = url;
  (document.head || document.documentElement).appendChild(s);

  // Relay config from the popup (via chrome.runtime messaging) into the page (via postMessage).
  chrome.runtime.onMessage.addListener((msg) => {
    if (msg && msg.__polytrackor === "config") {
      window.postMessage({ ...msg }, "*");
    }
  });
})();
```

- [ ] **Step 2: Sanity check**

Run: `node --check extension/content.js`
Expected: no output.

- [ ] **Step 3: Commit**

```bash
git add extension/content.js
git commit -m "feat(extension): content script injects shim + relays popup config"
```

---

### Task 5: `popup.html` + `popup.js` — load recordings + arm

**Files:**
- Create: `extension/popup.html`, `extension/popup.js`

- [ ] **Step 1: Implement the popup UI**

```html
<!-- extension/popup.html -->
<!doctype html><html><head><meta charset="utf-8"><style>
body{font:14px system-ui;width:280px;padding:10px}label{display:block;margin:6px 0 2px}
input[type=text]{width:100%}.row{margin:8px 0}button{width:100%;padding:8px;margin-top:8px}
small{color:#666}
</style></head><body>
<h3>PolyTrackor Autoplayer</h3>
<div class="row"><label>Optimized .lv</label><input id="opt" type="text" placeholder="paste Lv or use file"><input id="optf" type="file" accept=".lv"></div>
<div class="row"><label>Seed .lv</label><input id="seed" type="text" placeholder="paste Lv or use file"><input id="seedf" type="file" accept=".lv"></div>
<div class="row"><label>Optimized frames</label><input id="optfr" type="text" value="49866"></div>
<div class="row"><label>Seed frames</label><input id="seedfr" type="text" value="49894"></div>
<button id="arm">Arm + reload game</button>
<small>Summer 5 only. Read-only; never submits. Open the track and click Watch.</small>
<script src="popup.js"></script></body></html>
```

```js
// extension/popup.js
const TID = "7603aaeffa1989a649dfaa8e1804bed4481b49df233e377687d0669899566e52";
const GHOST_IDS = { optimized: -1, seed: -2 };
const $ = id => document.getElementById(id);

function wireFile(textId, fileId) {
  $(fileId).addEventListener("change", async (e) => {
    const f = e.target.files[0]; if (f) $(textId).value = (await f.text()).trim();
  });
}
wireFile("opt", "optf"); wireFile("seed", "seedf");

$("arm").addEventListener("click", async () => {
  const ghosts = [
    { id: GHOST_IDS.optimized, nickname: "optimized", frames: parseInt($("optfr").value, 10), recording: $("opt").value.trim() },
    { id: GHOST_IDS.seed,      nickname: "seed",      frames: parseInt($("seedfr").value, 10), recording: $("seed").value.trim() },
  ].filter(g => g.recording);
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  await chrome.tabs.sendMessage(tab.id, { __polytrackor: "config", armed: true, trackId: TID, ghosts });
  chrome.tabs.reload(tab.id);
});
```

- [ ] **Step 2: Sanity check**

Run: `node --check extension/popup.js`
Expected: no output.

- [ ] **Step 3: Commit**

```bash
git add extension/popup.html extension/popup.js
git commit -m "feat(extension): popup to load recordings and arm the shim"
```

---

### Task 6: `manifest.json` — MV3 wiring

**Files:**
- Create: `extension/manifest.json`

- [ ] **Step 1: Implement**

```json
{
  "manifest_version": 3,
  "name": "PolyTrackor Autoplayer",
  "version": "0.1.0",
  "description": "Watch optimizer seed + optimized lines as ghosts in PolyTrack (read-only, non-submitting).",
  "permissions": ["activeTab", "tabs"],
  "host_permissions": ["https://www.kodub.com/*", "https://app-polytrack.kodub.com/*", "https://vps.kodub.com/*"],
  "action": { "default_popup": "popup.html" },
  "content_scripts": [{
    "matches": ["https://www.kodub.com/*", "https://app-polytrack.kodub.com/*"],
    "js": ["content.js"],
    "run_at": "document_start"
  }],
  "web_accessible_resources": [{
    "resources": ["inject.js", "shim.js"],
    "matches": ["https://www.kodub.com/*", "https://app-polytrack.kodub.com/*"]
  }]
}
```

- [ ] **Step 2: Validate JSON**

Run: `node -e "JSON.parse(require('fs').readFileSync('extension/manifest.json','utf8'));console.log('manifest ok')"`
Expected: `manifest ok`.

- [ ] **Step 3: Commit**

```bash
git add extension/manifest.json
git commit -m "feat(extension): MV3 manifest"
```

---

### Task 7: Test script, README, and manual acceptance

**Files:**
- Modify: `package.json` (add a test script)
- Create: `extension/README.md`

- [ ] **Step 1: Add the shim test script** — in `package.json` `"scripts"`, add:

```json
"test:extension": "node --test tests/test_autoplayer_shim.mjs"
```

- [ ] **Step 2: Run the full shim suite**

Run: `node --test tests/test_autoplayer_shim.mjs`
Expected: PASS (6 tests).

- [ ] **Step 3: Write `extension/README.md`** — load + use instructions:

```markdown
# PolyTrackor Autoplayer (Chrome MV3)

Watch the optimizer's seed (49894) and optimized (49866) lines as two ghosts on Summer 5. Read-only — never submits.

## Install
1. `chrome://extensions` → enable Developer mode → **Load unpacked** → select this `extension/` folder.

## Use
1. Open PolyTrack and the **Summer 5** track.
2. Click the extension icon. Load `runs/summer5/optimized.lv` into "Optimized" and the seed recording into "Seed" (drag the file or paste the Lv string).
3. Click **Arm + reload game**.
4. Open Summer 5's leaderboard and **Watch** — both ghosts drive; they must finish on 49866 / 49894 (the in-game fidelity check).

Disarm by reloading without arming (or remove the extension).
```

- [ ] **Step 4: Manual acceptance (= in-game fidelity spot-check)**

Load the unpacked extension, open Summer 5, arm with `runs/summer5/optimized.lv` + the seed, click Watch. Confirm both ghosts appear and finish on **49866 / 49894**. (If a ghost finishes on a different frame, that's a real desync to investigate — it would contradict the Plan 3/4 fidelity proof. Capture which frame and stop.)

- [ ] **Step 5: Commit**

```bash
git add package.json extension/README.md
git commit -m "chore(extension): test script + README + manual acceptance"
```

---

## Self-review (plan author)

- **Spec coverage:** §6 components → Task 6 (manifest), Task 3 (inject.js shim), Task 4 (content.js), Task 5 (popup). §7 data flow → Tasks 3–5. The leaderboard-interception mechanism (§4) → Tasks 1–2 (pure logic, TDD). §8 validation (pass-through, version note) → inject.js passes through non-matching/non-GET; README states the v0.6.2 pin. §9 testing → Tasks 1–2 unit tests + Task 7 manual acceptance. §10 RE unknowns → resolved inline (endpoint + response shapes in the header; `carStyle`/`verifiedState` avoided by cloning a real entry as a template).
- **Placeholder scan:** the one intentional placeholder (inject.js's `shim.js` import specifier) is explicitly resolved at load time by content.js (Task 4) and called out in both tasks. No other TBDs.
- **Type consistency:** ghost shape `{id, nickname, frames, recording}` is identical across shim.js (Tasks 1–2), inject.js (Task 3), and popup.js (Task 5). `GHOST_IDS = {optimized:-1, seed:-2}` matches between shim.js and popup.js. Response field names (`total/entries`, `id/nickname/frames/time/carStyle/verifiedState/countryCode`, `recording`) match the RE'd shapes.
- **Risk to watch at execution:** (a) whether official-track **Watch** is reachable from the leaderboard list with `verifiedState` cloned from a real entry — confirm during Task 7; if Watch needs a different path, the localStorage `record_<hash>` fallback (spec §4) is the backup. (b) `inject.js` must load **before** the game's bundle issues its first leaderboard fetch — `run_at: document_start` + injecting a module synchronously addresses this; verify in Task 7.
```
