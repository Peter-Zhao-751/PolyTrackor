import json, pathlib
from optimizer.validate import validate_recording

FX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "summer5_ground_truth.json").read_text())

def test_validate_seed_recording():
    v = validate_recording(FX["save_string"], FX["recording_lv"])
    assert v["finished"] is True and v["finish_frame"] == FX["frames"]
    assert "injection_steps" in v
