"""Tests for optimizer.segments — per-segment beam search over checkpoint boundaries."""
import numpy as np

from optimizer.segments import _held_before, _slice_local, sequential_nearest_frames


def test_held_before_carry_in():
    ev = [(10, "up", True), (50, "left", True), (60, "left", False)]
    assert set(_held_before(ev, 55)) == {"up", "left"}   # both pressed, left not yet released
    assert set(_held_before(ev, 65)) == {"up"}            # left released at 60
    assert _held_before(ev, 5) == []                       # nothing pressed yet


def test_slice_local_prepends_carry_in():
    # 'up' held since frame 10; slicing [40,90) must prepend a press@0 so throttle isn't dropped.
    ev = [(10, "up", True), (50, "left", True), (100, "up", False)]
    seg = _slice_local(ev, 40, 90, margin=0)
    assert (0, "up", True) in seg
    assert (10, "left", True) in seg            # 50 rebased to local 10
    assert all(0 <= f for f, _, _ in seg)


def test_chaining_seed_segments_reproduces_the_seed():
    # End-to-end: boundaries + carry-in + snapshot + the `segment` host command. Chaining the seed's
    # own segments with no refinement must reproduce its exact finish frame.
    import json
    import pathlib

    from optimizer.segments import optimize_by_segments
    from polysim.fidelity import build_track_setup
    from codec.recording import decode_recording

    here = pathlib.Path(__file__).parent
    fx = json.loads((here / "fixtures" / "summer5_ground_truth.json").read_text())
    pt = json.loads((here.parent / "assets" / "game" / "0.6.2" / "parttypes.json").read_text())
    setup = build_track_setup(fx["save_string"], pt)
    seed = decode_recording(fx["recording_lv"])
    _, ff = optimize_by_segments(setup, fx["save_string"], seed, leaders=(), seg_passes=0, reach_dist=120.0)
    assert ff == fx["frames"] == 49894


def test_sequential_nearest_picks_increasing_frames():
    # A trajectory moving along +x; waypoints at x=10,20,30 -> nearest frames 10,20,30.
    traj = np.stack([np.arange(40, dtype=float), np.zeros(40), np.zeros(40)], axis=1)
    pts = [(10, 0, 0), (20, 0, 0), (30, 0, 0)]
    assert sequential_nearest_frames(traj, pts) == [10, 20, 30]


def test_sequential_nearest_is_monotonic_through_a_loop():
    # A path that returns near an earlier point must NOT snap the later waypoint back.
    th = np.linspace(0, 2 * np.pi, 200, endpoint=False)
    traj = np.stack([np.cos(th), np.sin(th), np.zeros_like(th)], axis=1)
    # waypoint near angle ~0 (start) then near ~180deg then near ~340deg (close to start again)
    pts = [tuple(traj[5]), tuple(traj[100]), tuple(traj[190])]
    f = sequential_nearest_frames(traj, pts)
    assert f[0] < f[1] < f[2]            # strictly increasing despite the loop-back
    assert f[2] >= 180                    # the late waypoint anchored late, not snapped to ~frame 5
