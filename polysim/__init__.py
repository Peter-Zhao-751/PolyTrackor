"""polysim — headless, fidelity-verified PolyTrack physics simulation.

- ``PolySim``: drive the real game's WASM physics headless (``setup``/``step``/``reset``)
  through the Node host (``polysim/host/server.mjs``).
- ``run_recording_on_track``: replay a recording on a decoded track and report the finish
  frame — proven bit-exact against the real game on **Summer 5** (finish frame 49894).
"""
from polysim.bridge import PolySim
from polysim.fidelity import run_recording_on_track

__all__ = ["PolySim", "run_recording_on_track"]
