"""End-to-end proof that the refinement actually beats a real human seed.

The fast test refines the real Summer 5 seed over a small frame-window that the landscape probe showed
contains a +-1-frame improving move (near frame 41465) — a deterministic, real-physics demonstration
that the optimizer finds a line faster than the seed.  The full-pipeline demo is opt-in (slow).
"""
import json
import os
import pathlib

import pytest

from codec.recording import decode_recording, encode_recording
from optimizer.objective import make_progress_cost
from optimizer.pool import RolloutPool
from optimizer.refine import refine
from optimizer.trajectory import ReferenceProgress, build_reference
from polysim.fidelity import build_track_setup

FX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "summer5_ground_truth.json").read_text())
_PARTTYPES = json.loads(
    (pathlib.Path(__file__).resolve().parents[1] / "assets" / "game" / "0.6.2" / "parttypes.json").read_text()
)


def _setup_pool_cost(workers):
    setup = build_track_setup(FX["save_string"], _PARTTYPES)
    events = decode_recording(FX["recording_lv"])
    pool = RolloutPool(setup, workers=workers)
    seed_frame = pool.map_rollouts([events], max_frames=6_000_000)[0]["finish_frame"]
    cap = seed_frame + 100
    ref = ReferenceProgress(build_reference(setup, events, seed_frame + 10))
    cost = make_progress_cost(ref, budget=cap)

    def evaluate(elists):
        return [cost(r) for r in pool.map_rollouts(elists, max_frames=cap)]

    return pool, events, seed_frame, evaluate


def test_refine_beats_real_seed_in_window():
    pool, events, seed_frame, evaluate = _setup_pool_cost(workers=8)
    try:
        # Refine only the toggles in [41000, 42000] — the probe found a +1-frame win at ~41465.
        coords = [i for i, (f, _, _) in enumerate(events) if 41000 <= f <= 42000]
        assert coords, "expected toggles in the headroom window"
        best_events, best_cost = refine(
            events, evaluate, deltas=(-2, -1, 1, 2), coords=coords, max_passes=3
        )
        assert best_cost < seed_frame  # strictly faster than the human seed
        # The refined line re-encodes and re-sims to exactly the claimed frame.
        resim = pool.map_rollouts([decode_recording(encode_recording(best_events))],
                                  max_frames=seed_frame + 100)[0]
        assert resim["finished"] and resim["finish_frame"] == int(best_cost)
    finally:
        pool.close()


@pytest.mark.skipif(
    not os.environ.get("POLYTRACKOR_SLOW"),
    reason="full-pipeline demo is slow; set POLYTRACKOR_SLOW=1 to run",
)
def test_full_refine_beats_real_seed():
    pool, events, seed_frame, evaluate = _setup_pool_cost(workers=8)
    try:
        best_events, best_cost = refine(events, evaluate, deltas=(-3, -2, -1, 1, 2, 3), max_passes=8)
        assert best_cost < seed_frame
    finally:
        pool.close()
