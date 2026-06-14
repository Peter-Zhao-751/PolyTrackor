from polysim.bridge import PolySim

STUB_SETUP = dict(
    carVerts=[-0.5,0,-1, 0.5,0,-1, 0.5,0.6,-1, -0.5,0.6,-1, -0.5,0,1, 0.5,0,1, 0.5,0.6,1, -0.5,0.6,1],
    massOffset=0.0,
    partConfigs=[dict(id=5, verts=[-2.5,0,-2.5, 2.5,0,-2.5, 2.5,0,2.5, -2.5,0,-2.5, 2.5,0,2.5, -2.5,0,2.5],
                      hasStart=True, start=[0,0.35,1.35])],
    trackData="BQAAAAAAAAAAAAAAAAAA/////w==", numParts=1, startPos=[0,0.35,1.35], startQuat=[0,1,0,0],
)

def _trace(controls, n):
    sim = PolySim()
    sim.setup(STUB_SETUP)
    t = [tuple(sim.step(**controls)["pos"]) for _ in range(n)]
    sim.close()
    return t

def test_headless_runs_and_is_deterministic():
    a = _trace(dict(up=True), 500)
    b = _trace(dict(up=True), 500)
    assert a == b
    assert a[0] != a[-1]
