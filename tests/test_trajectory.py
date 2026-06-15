"""Tests for optimizer.trajectory — seed-reference progress signal."""
import json
import pathlib

import numpy as np
import pytest

from optimizer.trajectory import ReferenceProgress, build_reference


def straight_ref(n=100):
    # Straight line along +x: ref[i] = (i, 0, 0).
    return np.stack([np.arange(n, dtype=float), np.zeros(n), np.zeros(n)], axis=1)


def test_progress_frame_accurate_on_straight():
    rp = ReferenceProgress(straight_ref(100))
    assert abs(rp.progress(np.array([40.0, 0, 0]), frame_hint=40) - 40.0) < 1e-6


def test_progress_monotone_increasing_along_straight():
    rp = ReferenceProgress(straight_ref(100))
    prev = -1.0
    for f in range(0, 100, 5):
        s = rp.progress(np.array([float(f), 0, 0]), frame_hint=f)
        assert s >= prev
        prev = s


def test_progress_subframe_continuity():
    # Progress must vary continuously between integer frames (the gradient CMA-ES needs).
    rp = ReferenceProgress(straight_ref(100))
    s1 = rp.progress(np.array([40.0, 0, 0]), 40)
    s2 = rp.progress(np.array([40.5, 0, 0]), 40)
    s3 = rp.progress(np.array([41.0, 0, 0]), 40)
    assert s1 < s2 < s3
    assert abs(s2 - 40.5) < 1e-6


def test_progress_widens_window_on_edge():
    # A point far from the hint must still be found: the window widens off its edge.
    rp = ReferenceProgress(straight_ref(100))
    s = rp.progress(np.array([90.0, 0, 0]), frame_hint=10, window=5)
    assert abs(s - 90.0) < 1e-3


def test_progress_looping_does_not_snap_backward():
    # A circular path returns near its start; a point late in the loop (spatially near the start)
    # must project to the LATE frames, anchored by frame_hint — not snap back to the early ones.
    th = np.linspace(0, 2 * np.pi, 200, endpoint=False)
    ref = np.stack([np.cos(th), np.sin(th), np.zeros_like(th)], axis=1)
    rp = ReferenceProgress(ref)
    s = rp.progress(ref[190], frame_hint=190, window=20)
    assert s > 150


def test_progress_handles_short_reference():
    rp = ReferenceProgress(straight_ref(1))
    # Single-point reference: progress is defined and finite.
    assert rp.progress(np.array([0.0, 0, 0]), frame_hint=0) == 0.0


def test_progress_hint_beyond_reference_does_not_crash():
    # A non-finisher's frames_run hint can exceed the reference length (build_reference stops at the
    # finish, but the refine budget is seed_frame + margin).  Must clamp, not crash on an empty window.
    rp = ReferenceProgress(straight_ref(50))
    s = rp.progress(np.array([49.0, 0, 0]), frame_hint=120, window=1)
    assert 0.0 <= s <= 49.0


def test_progress_negative_hint_does_not_crash():
    rp = ReferenceProgress(straight_ref(50))
    s = rp.progress(np.array([0.0, 0, 0]), frame_hint=-100, window=1)
    assert 0.0 <= s <= 49.0


# --- integration: build the real seed reference from the sim ---

FX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "summer5_ground_truth.json").read_text())
_PARTTYPES = json.loads(
    (pathlib.Path(__file__).resolve().parents[1] / "assets" / "game" / "0.6.2" / "parttypes.json").read_text()
)


def test_build_reference_traces_the_seed():
    from polysim.fidelity import build_track_setup
    from codec.recording import decode_recording

    setup = build_track_setup(FX["save_string"], _PARTTYPES)
    events = decode_recording(FX["recording_lv"])
    ref = build_reference(setup, events, FX["frames"] + 10)
    # One row per simulated (pre-finish) frame; ends just before the finish frame.
    assert ref.shape[1] == 3
    assert FX["frames"] - 5 <= len(ref) <= FX["frames"]
    # Frame 0 sits at the start platform (world ~ (0, 25, -160)).
    assert np.linalg.norm(ref[0] - np.array([0.0, 25.0, -160.0])) < 20.0
