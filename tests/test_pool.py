"""
Tests for optimizer.pool.RolloutPool — parallel rollout workers.
"""
import json
import pathlib

from optimizer.pool import RolloutPool
from polysim.fidelity import build_track_setup
from codec.recording import decode_recording

_D = pathlib.Path(__file__).parent
_REPO = _D.parent
FX = json.loads((_D / "fixtures" / "summer5_ground_truth.json").read_text())
PARTTYPES = json.loads((_REPO / "assets" / "game" / "0.6.2" / "parttypes.json").read_text())


def test_pool_matches_single():
    setup = build_track_setup(FX["save_string"], PARTTYPES)
    seed = decode_recording(FX["recording_lv"])
    pool = RolloutPool(setup, workers=2)
    res = pool.map_rollouts([seed, seed], max_frames=FX["frames"] + 100)
    pool.close()
    assert [r["finish_frame"] for r in res] == [49894, 49894]
