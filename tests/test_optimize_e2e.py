import json, pathlib
from optimizer.run import optimize_track
FX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "summer5_ground_truth.json").read_text())
def test_optimizer_does_not_regress_seed(tmp_path):
    res = optimize_track(
        save_string=FX["save_string"], seed_lv=FX["recording_lv"],
        track="summer5", runs_root=tmp_path, gens=3, workers=2, sigma0=5.0,
    )
    assert res["finished"] is True
    assert res["finish_frame"] <= FX["frames"]          # never worse than the seed
    assert (tmp_path / "summer5" / "manifest.json").exists()
