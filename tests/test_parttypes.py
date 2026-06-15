"""
tests/test_parttypes.py — Part-type collision-mesh table validation.

Asserts:
  1. parttypes.json covers all 55 Summer-5 type IDs.
  2. Start (type 5) has a non-null startOffset.
  3. Finish (type 6) has a non-null detector with type=1 (Finish).
  4. Both checkpoint types present on Summer 5 (52, 77) have non-null detectors.
  5. carVerts is non-empty.
  6. massOffset is the expected value (0.6).
  7. All part vertex lists are non-empty and have length divisible by 3.
  8. Total parts count is plausible (covers all 185 defined types).
"""

import json
import pathlib
import pytest

PARTTYPES_PATH = pathlib.Path(__file__).parent.parent / "assets/game/0.6.2/parttypes.json"

# Summer 5 distinct type IDs (from codec/track.py decoding of summer5.track)
SUMMER5_TYPE_IDS = [
    0, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21,
    22, 23, 25, 26, 29, 31, 32, 33, 34, 35, 36, 37, 38, 39, 41, 52, 53, 55,
    58, 59, 62, 63, 64, 68, 71, 73, 77, 85, 86, 94, 101, 115, 116, 130, 168, 171,
]

DETECTOR_TYPE_CHECKPOINT = 0
DETECTOR_TYPE_FINISH = 1


@pytest.fixture(scope="module")
def parttypes():
    if not PARTTYPES_PATH.exists():
        pytest.skip(
            f"parttypes.json not found at {PARTTYPES_PATH}. "
            "Run: node extractor/build_parttypes.mjs"
        )
    with open(PARTTYPES_PATH) as f:
        return json.load(f)


def test_summer5_coverage(parttypes):
    """All 55 Summer-5 type IDs must be present in the table."""
    parts = parttypes["parts"]
    missing = [tid for tid in SUMMER5_TYPE_IDS if str(tid) not in parts]
    assert missing == [], (
        f"Missing {len(missing)} Summer-5 part types: {missing}"
    )


def test_start_has_start_offset(parttypes):
    """Start (type 5) must have a non-null startOffset."""
    start = parttypes["parts"]["5"]
    assert start["startOffset"] is not None, "Start (id=5) startOffset must not be null"
    so = start["startOffset"]
    assert len(so) == 3, f"startOffset must be [x,y,z], got: {so}"
    # From main.bundle.js: new Pq0(0, .35, 1.35)
    assert abs(so[1] - 0.35) < 1e-4, f"Start y offset expected ~0.35, got {so[1]}"
    assert abs(so[2] - 1.35) < 1e-4, f"Start z offset expected ~1.35, got {so[2]}"


def test_finish_has_detector(parttypes):
    """Finish (type 6) must have a non-null Finish detector."""
    finish = parttypes["parts"]["6"]
    det = finish.get("detector")
    assert det is not None, "Finish (id=6) detector must not be null"
    assert det["type"] == DETECTOR_TYPE_FINISH, (
        f"Finish detector type must be {DETECTOR_TYPE_FINISH} (Finish), got {det['type']}"
    )
    assert len(det["center"]) == 3, "detector.center must be [x,y,z]"
    assert len(det["size"]) == 3, "detector.size must be [x,y,z]"


def test_checkpoint_52_has_detector(parttypes):
    """Checkpoint (type 52) must have a non-null Checkpoint detector."""
    cp = parttypes["parts"]["52"]
    det = cp.get("detector")
    assert det is not None, "Checkpoint (id=52) detector must not be null"
    assert det["type"] == DETECTOR_TYPE_CHECKPOINT, (
        f"Checkpoint detector type must be {DETECTOR_TYPE_CHECKPOINT} (Checkpoint), got {det['type']}"
    )


def test_checkpoint_wide_77_has_detector(parttypes):
    """PlaneCheckpointWide (type 77) must have a non-null Checkpoint detector."""
    cp = parttypes["parts"]["77"]
    det = cp.get("detector")
    assert det is not None, "PlaneCheckpointWide (id=77) detector must not be null"
    assert det["type"] == DETECTOR_TYPE_CHECKPOINT, (
        f"PlaneCheckpointWide detector type must be {DETECTOR_TYPE_CHECKPOINT}, got {det['type']}"
    )


def test_car_verts_non_empty(parttypes):
    """carVerts must be a non-empty float list."""
    cv = parttypes.get("carVerts", [])
    assert len(cv) > 0, "carVerts must not be empty"
    assert len(cv) % 3 == 0, f"carVerts length must be divisible by 3, got {len(cv)}"


def test_mass_offset(parttypes):
    """massOffset must be 0.6 (from ot.massOffset = .6 in main.bundle.js)."""
    assert parttypes["massOffset"] == pytest.approx(0.6), (
        f"massOffset expected 0.6, got {parttypes['massOffset']}"
    )


def test_all_part_verts_plausible(parttypes):
    """Every part must have a non-empty vertex list whose length is divisible by 3."""
    bad = []
    for id_str, part in parttypes["parts"].items():
        verts = part.get("verts", [])
        if len(verts) == 0:
            bad.append(f"id={id_str}:empty")
        elif len(verts) % 3 != 0:
            bad.append(f"id={id_str}:len={len(verts)}")
    assert bad == [], f"Parts with bad vertex data: {bad}"


def test_total_parts_count(parttypes):
    """The table should contain at least 55 entries (Summer-5 minimum) and cover
    all 185 defined part types from the yD array."""
    n = len(parttypes["parts"])
    assert n >= 55, f"Expected at least 55 parts, got {n}"
    # Full coverage: 185 distinct configs in yD
    assert n >= 185, f"Expected full coverage of 185 part types, got {n}"


def test_start_wide_has_start_offset(parttypes):
    """StartWide (type 91) must also have a startOffset (it appears on some tracks)."""
    sw = parttypes["parts"].get("91")
    if sw is None:
        pytest.skip("StartWide (id=91) not in table")
    assert sw["startOffset"] is not None, "StartWide (id=91) startOffset must not be null"
