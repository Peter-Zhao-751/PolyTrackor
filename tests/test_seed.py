import json, pathlib
from optimizer.seed import load_seed_lv
from codec.recording import decode_recording
FX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "summer5_ground_truth.json").read_text())
def test_seed_lv_matches_decode():
    assert load_seed_lv(FX["recording_lv"]) == decode_recording(FX["recording_lv"])
