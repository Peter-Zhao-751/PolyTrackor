"""
Fidelity test: reproduce the real game's finish frame for Summer 5.

Ground truth: leaderboard entry 11855520, finish_frame == 49894.

The test loads the saved fixture (save string + recording), runs the
headless sim, and asserts the sim produces the same finish frame as
the real game.
"""

from __future__ import annotations

import json
import pathlib

import pytest

from polysim.fidelity import run_recording_on_track

# ---------------------------------------------------------------------------
# Fixture
# ---------------------------------------------------------------------------

_REPO_ROOT = pathlib.Path(__file__).parent.parent
_FIXTURE_PATH = _REPO_ROOT / "tests" / "fixtures" / "summer5_ground_truth.json"


@pytest.fixture(scope="module")
def summer5_fixture() -> dict:
    with open(_FIXTURE_PATH) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def fidelity_result(summer5_fixture: dict) -> dict:
    """Run the full simulation once; cache for all tests in this module."""
    return run_recording_on_track(
        summer5_fixture["save_string"],
        summer5_fixture["recording_lv"],
    )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestSummer5Fidelity:
    def test_car_finishes(self, fidelity_result: dict) -> None:
        """The car must cross the finish line."""
        assert fidelity_result["finished"] is True, (
            f"Car did not finish after {fidelity_result['frames_simulated']} frames"
        )

    def test_finish_frame_exact(
        self, summer5_fixture: dict, fidelity_result: dict
    ) -> None:
        """The finish frame must exactly match the ground truth (49894)."""
        expected = summer5_fixture["frames"]  # 49894
        actual = fidelity_result["finish_frame"]
        assert actual == expected, (
            f"Finish frame mismatch: got {actual}, expected {expected}. "
            f"Frames simulated: {fidelity_result['frames_simulated']}"
        )
