// Pure substitution logic for the PolyTrackor autoplayer shim.
// No DOM/network here so it unit-tests under `node --test`.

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

// Sentinel ids for our two ghosts — negative so they never collide with real recording ids.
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
    time: g.frames,             // the game reads `frames`; keep `time` consistent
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
