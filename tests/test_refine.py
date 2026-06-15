"""Tests for optimizer.refine — local integer hill-climb over toggle frames.

Uses a synthetic injected ``evaluate`` (separable per-coordinate cost with a known integer optimum)
so the algorithm is tested fast and deterministically, without the physics sim.
"""
from codec.recording import encode_recording
from optimizer.refine import refine

SEED = [(10, "up", True), (20, "up", False), (30, "left", True), (40, "left", False)]
TARGET = [13, 18, 30, 44]  # per-event target frames (monotonic per input -> valid)


def make_evaluate():
    calls = {"n": 0}

    def evaluate(event_lists):
        calls["n"] += len(event_lists)
        out = []
        for ev in event_lists:
            frames = [f for (f, _, _) in ev]
            out.append(float(sum(abs(f - t) for f, t in zip(frames, TARGET))))
        return out

    return evaluate, calls


def test_refine_finds_known_integer_optimum():
    evaluate, _ = make_evaluate()
    best_events, best_cost = refine(SEED, evaluate, deltas=(-3, -2, -1, 1, 2, 3), max_passes=50)
    assert [f for (f, _, _) in best_events] == TARGET
    assert best_cost == 0.0


def test_refine_never_worsens_and_output_reencodes():
    evaluate, _ = make_evaluate()
    init = evaluate([SEED])[0]
    best_events, best_cost = refine(SEED, evaluate, max_passes=50)
    assert best_cost <= init
    lv = encode_recording(best_events)  # validity: the result is a legal recording
    assert isinstance(lv, str) and len(lv) > 0


def test_refine_is_deterministic():
    e1, _ = make_evaluate()
    e2, _ = make_evaluate()
    r1 = refine(SEED, e1, max_passes=50)
    r2 = refine(SEED, e2, max_passes=50)
    assert r1[0] == r2[0]
    assert r1[1] == r2[1]


def test_refine_stops_at_local_optimum_without_exhausting_passes():
    # When already optimal, refine should stop immediately (one confirming pass), not loop max_passes.
    evaluate, calls = make_evaluate()
    optimal = [(13, "up", True), (18, "up", False), (30, "left", True), (44, "left", False)]
    _, best_cost = refine(optimal, evaluate, deltas=(-1, 1), max_passes=100)
    assert best_cost == 0.0
    # 1 initial eval + exactly one non-improving pass (8 neighbours) -> well under the 100-pass cap.
    assert calls["n"] < 50


def test_refine_respects_max_evals_budget():
    evaluate, calls = make_evaluate()
    refine(SEED, evaluate, deltas=(-3, -2, -1, 1, 2, 3), max_passes=50, max_evals=30)
    assert calls["n"] <= 30 + 24  # stops within one pass of the budget (24 neighbours/pass)


def test_refine_window_finds_coordinated_move_single_coord_cannot():
    # up & left are independent (monotonic clamp is per-input). From (10,10) every single-toggle move
    # increases cost; only shifting BOTH together (window of 2) reaches the (11,11) optimum.
    seed = [(10, "up", True), (10, "left", True)]

    def evaluate(event_lists):
        out = []
        for ev in event_lists:
            d = {n: f for f, n, _ in ev}
            out.append(100.0 * (d["up"] - d["left"]) ** 2 + (d["up"] - 11) ** 2)
        return out

    _, no_win = refine(seed, evaluate, deltas=(-1, 1), windows=(), max_passes=20)
    _, with_win = refine(seed, evaluate, deltas=(-1, 1), windows=(2,), max_passes=20)
    assert no_win == 1.0       # single-coord is stuck
    assert with_win == 0.0     # block-shift escapes


def test_refine_restricts_to_given_coords():
    # Only coordinate 0 may move; the rest stay put (lets a demo refine just a window cheaply).
    evaluate, _ = make_evaluate()
    best_events, _ = refine(SEED, evaluate, deltas=(-3, -2, -1, 1, 2, 3), coords=[0], max_passes=50)
    frames = [f for (f, _, _) in best_events]
    assert frames[0] == TARGET[0]        # coord 0 reached its target (13)
    assert frames[1:] == [20, 30, 40]    # the other toggles are untouched
