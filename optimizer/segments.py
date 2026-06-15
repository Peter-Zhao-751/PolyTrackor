"""Per-segment optimization with physics save/restore.

Split a run at checkpoint crossings; from each segment's *entry snapshot* run an aggressive local
search (affordable because each candidate only sims the ~5k-frame segment, not the whole 50k run),
seeded by the current-best line and optionally by other fast runs ("leaders"). Chain segments,
carrying the exit state forward.

EMPIRICAL FINDING (2026-06-14): the GREEDY form here (minimize frames to reach each boundary
*position*) does NOT beat the whole-run optimum (49866). A segment that reaches a boundary position
faster generally arrives in an incompatible *state* (velocity/heading), so the next segment can't
reconnect and the chain breaks (measured: seg0 "found" −1082 frames, then every downstream segment
DNF'd). The racing line is **globally state-coupled** — segment times are not independent, so
decomposition can't capture the cross-run section headroom. Beating 49866 would need a full
state-aware global search (beam/MCTS over the whole run with exit-state pruning), uncertain payoff.

What IS solid and reused here: checkpoint-boundary detection, input carry-in across boundaries, and
the snapshot/restore + `segment` host command — the infrastructure for any future global search.
"""
from __future__ import annotations

import numpy as np

from codec.track import decode_track
from optimizer.refine import refine
from optimizer.trajectory import build_reference
from polysim.bridge import PolySim

_PART_SIZE = 5
_BIG = 1e9


def sequential_nearest_frames(traj, points):
    """For each point in order, the frame (>= the previous point's) of closest approach on ``traj``.

    Sequential anchoring keeps boundaries monotonic even when the path loops back near itself.
    """
    traj = np.asarray(traj, dtype=float)
    out = []
    prev = 0
    for p in points:
        seg = traj[prev:]
        if len(seg) == 0:
            out.append(max(0, len(traj) - 1))
            continue
        j = int(np.argmin(np.sum((seg - np.asarray(p, dtype=float)) ** 2, axis=1)))
        i = prev + j
        out.append(i)
        prev = i
    return out


def checkpoint_world_points(save_string):
    """Checkpoint centers (grid*5 world coords), in checkpoint_order."""
    parts = decode_track(save_string)
    cps = sorted((p for p in parts if p.checkpoint_order is not None), key=lambda p: p.checkpoint_order)
    return [(p.x * _PART_SIZE, p.y * _PART_SIZE, p.z * _PART_SIZE) for p in cps]


def _held_before(events, lo):
    """Inputs that are held (last toggle a press) just before frame `lo` — the segment's carry-in state."""
    state = {}
    for f, n, p in sorted(events, key=lambda e: e[0]):
        if f >= lo:
            break
        state[n] = p
    return [n for n, p in state.items() if p]


def _slice_local(events, lo, hi, margin):
    """A source line's events within [lo, hi+margin), rebased to local frame 0, with the carry-in held
    inputs prepended at local frame 0 (else a key held across the boundary would be dropped)."""
    held = [(0, n, True) for n in _held_before(events, lo)]
    body = [(f - lo, n, p) for (f, n, p) in events if lo <= f < hi + margin]
    return held + body


def optimize_by_segments(setup, save_string, seed_events, *, leaders=(),
                         deltas=(-3, -2, -1, 1, 2, 3), windows=(2, 3, 5), seg_passes=6,
                         reach_dist=320.0, seg_margin=400, log=None):
    """Greedy per-segment search seeded by the current-best line + `leaders`.

    For each checkpoint segment, refine candidate input-sequences from the segment's entry snapshot
    (cheap via save/restore), pick the fastest on-track one, carry its exit state forward. Returns
    (chained_events, finish_frame).
    """
    log = log or (lambda *a: None)
    cps = checkpoint_world_points(save_string)

    def line_bounds(line):
        traj = build_reference(setup, line, max((f for f, _, _ in line), default=0) + 2000)
        cf = sequential_nearest_frames(traj, cps)
        return traj, [0] + cf + [len(traj)]

    ref, seed_bounds = line_bounds(seed_events)
    F = len(ref)
    # Each line (seed + leaders) sliced at ITS OWN checkpoint boundaries, so a leader's "segment i" is
    # really its own cp_i->cp_{i+1} driving (not the seed's frame window).
    lines = [(seed_events, seed_bounds)] + [(l, line_bounds(l)[1]) for l in leaders]
    # Target the SEED's own position at each boundary (dist ~0 for the seed; reliable, and it makes
    # variants reconnect to the line at each checkpoint). Final segment -> reach the finish.
    targets = [tuple(ref[min(seed_bounds[i + 1], F - 1)]) for i in range(len(cps))] + [None]

    sim = PolySim(); sim.setup(setup)
    try:
        entry_snap = sim.snapshot()
        cur_abs = 0
        chained: list = []
        finish_frame = None
        for i, target in enumerate(targets):
            max_seg = (seed_bounds[i + 1] - seed_bounds[i]) + seg_margin + 800
            # candidate seeds (local, 0-based), each line sliced at ITS OWN boundaries, de-duplicated
            seeds, seen = [], set()
            for (line, lb) in lines:
                seg = _slice_local(line, lb[i], lb[i + 1], seg_margin)
                key = tuple(seg)
                if key not in seen:
                    seen.add(key); seeds.append(seg)

            def evaluate(seg_lists, _t=target, _m=max_seg):
                out = []
                for seg in seg_lists:
                    sim.restore(entry_snap)
                    r = sim.segment(seg, _m, target=_t)
                    if _t is None:
                        out.append(float(r["finishFrame"]) if r["finished"] else _BIG)
                    elif r["framesToTarget"] < 0 or (r["minDist"] is not None and r["minDist"] > reach_dist):
                        out.append(_BIG)
                    else:
                        out.append(float(r["framesToTarget"]))
                return out

            best_cost, best_seg = _BIG, None
            for seg in seeds:
                rseg, c = refine(seg, evaluate, deltas=deltas, windows=windows, max_passes=seg_passes)
                if c < best_cost:
                    best_cost, best_seg = c, rseg
            if best_seg is None or best_cost >= _BIG:
                best_seg = seeds[0]
                best_cost = evaluate([best_seg])[0]

            # commit: find the exit frame, snapshot the exit state, append events up to it
            sim.restore(entry_snap)
            r = sim.segment(best_seg, max_seg, target=target)
            if target is None:
                exit_local = r["framesRun"]
                finish_frame = r["finishFrame"]
            else:
                exit_local = max(0, r["framesToTarget"])
            sim.restore(entry_snap)
            sim.segment(best_seg, exit_local, target=None)   # advance exactly to the exit
            entry_snap = sim.snapshot()
            chained += [(f + cur_abs, n, p) for (f, n, p) in best_seg if f < exit_local]
            cur_abs += exit_local
            log(f"  seg {i} target={'FIN' if target is None else i} cost={best_cost:.0f} exit_local={exit_local} cum={cur_abs}")
    finally:
        sim.close()
    return chained, finish_frame
