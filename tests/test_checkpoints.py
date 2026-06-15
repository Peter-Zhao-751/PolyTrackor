from optimizer.checkpoints import CheckpointWriter
def test_records_best_and_manifest(tmp_path):
    cw = CheckpointWriter(tmp_path, track="summer5", seed_frame=51000)
    cw.record(gen=0, finish_frame=50800, lv="LVAAA")
    cw.record(gen=5, finish_frame=49900, lv="LVBBB")
    m = cw.manifest()
    assert [e["finish_frame"] for e in m] == [50800, 49900]
    assert m[-1]["delta_vs_seed"] == 51000 - 49900
    assert (tmp_path / "summer5" / m[-1]["file"]).read_text() == "LVBBB"
