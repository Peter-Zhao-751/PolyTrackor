"""
Regression test: PolySim.rollout() must reproduce the known finish frame (49894)
for the Summer 5 ground-truth recording.

This proves that the batch rollout path is deterministically equivalent to the
proven frame-by-frame path in test_fidelity.py.
"""

import json
import pathlib

from polysim.bridge import PolySim
from polysim.fidelity import build_track_setup
from codec.recording import decode_recording

_REPO = pathlib.Path(__file__).parent.parent
FX = json.loads((_REPO / "tests" / "fixtures" / "summer5_ground_truth.json").read_text())
_PARTTYPES = json.loads((_REPO / "assets" / "game" / "0.6.2" / "parttypes.json").read_text())


def test_rollout_matches_fidelity_frame():
    # build_track_setup requires parttypes as second argument
    setup = build_track_setup(FX["save_string"], _PARTTYPES)
    events = decode_recording(FX["recording_lv"])
    sim = PolySim()
    sim.setup(setup)
    r = sim.rollout(events, max_frames=FX["frames"] + 100)
    sim.close()
    assert r["finished"] is True
    assert r["finish_frame"] == FX["frames"] == 49894
