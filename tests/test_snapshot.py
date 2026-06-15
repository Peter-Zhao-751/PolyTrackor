"""Physics state save/restore (snapshot/restore) — enables branching search / segment optimization."""
import json
import pathlib

from codec.recording import decode_recording, inputs_per_frame
from polysim.bridge import PolySim
from polysim.fidelity import build_track_setup

FX = json.loads((pathlib.Path(__file__).parent / "fixtures" / "summer5_ground_truth.json").read_text())
_PARTTYPES = json.loads(
    (pathlib.Path(__file__).resolve().parents[1] / "assets" / "game" / "0.6.2" / "parttypes.json").read_text()
)


def _step(sim, frame_inputs, start, n):
    last = None
    for i in range(n):
        inp = frame_inputs[start + i]
        last = sim.step(up=inp["up"], right=inp["right"], down=inp["down"], left=inp["left"], reset=inp["reset"])
    return last


def test_restore_reproduces_branch_exactly():
    setup = build_track_setup(FX["save_string"], _PARTTYPES)
    fi = inputs_per_frame(decode_recording(FX["recording_lv"]), 9000)
    sim = PolySim()
    try:
        sim.setup(setup)
        _step(sim, fi, 0, 5000)
        snap = sim.snapshot()
        a = _step(sim, fi, 5000, 2000)
        sim.restore(snap)
        b = _step(sim, fi, 5000, 2000)
        sim.restore(snap)          # restore again -> identical a third time
        c = _step(sim, fi, 5000, 2000)
    finally:
        sim.close()
    assert a["pos"] == b["pos"] == c["pos"]
    assert a["frame"] == b["frame"] == c["frame"]
