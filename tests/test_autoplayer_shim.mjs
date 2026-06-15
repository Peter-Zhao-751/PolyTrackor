import test from "node:test";
import assert from "node:assert/strict";
import { classifyUrl, injectLeaderboard, injectRecordings, GHOST_IDS } from "../extension/shim.js";

const TID = "7603aaeffa1989a649dfaa8e1804bed4481b49df233e377687d0669899566e52";

const GHOSTS = [
  { id: -1, nickname: "optimized", frames: 49866, recording: "LV_OPT" },
  { id: -2, nickname: "seed",      frames: 49894, recording: "LV_SEED" },
];

test("injectLeaderboard prepends both ghosts and bumps total", () => {
  const real = { total: 5, entries: [
    { id: 100, userId: "u", nickname: "WR", frames: 49000, time: 49000, carStyle: { a: 1 }, verifiedState: 2, countryCode: "US" },
  ]};
  const out = injectLeaderboard(real, GHOSTS);
  assert.equal(out.total, 7);
  assert.deepEqual(out.entries.slice(0, 2).map(e => e.id), [-1, -2]);
  assert.equal(out.entries[0].frames, 49866);
  assert.equal(out.entries[0].nickname, "optimized");
  assert.deepEqual(out.entries[0].carStyle, { a: 1 });   // cloned from the template
  assert.equal(out.entries[0].verifiedState, 2);          // cloned -> watchable
  assert.equal(out.entries[2].id, 100);                   // real entries preserved after ours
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

test("GHOST_IDS uses negative sentinels that won't collide with real ids", () => {
  assert.ok(GHOST_IDS.optimized < 0 && GHOST_IDS.seed < 0);
  assert.notEqual(GHOST_IDS.optimized, GHOST_IDS.seed);
});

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
