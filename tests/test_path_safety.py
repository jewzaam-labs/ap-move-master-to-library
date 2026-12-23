"""
Tests that header-derived values cannot escape the destination directory.
"""

import os

import pytest

from ap_move_master_to_library.move_calibration import build_destination_path


def _flat(**overrides):
    datum = {
        "type": "MASTER FLAT",
        "camera": "CAM",
        "date": "2026-01-27",
        "filter": "L",
    }
    datum.update(overrides)
    return datum


@pytest.mark.parametrize(
    "overrides",
    [
        {"camera": "../../evil"},
        {"camera": r"..\..\evil"},
        {"camera": ".."},
        {"optic": "/abs"},
        {"optic": r"..\x"},
        {"date": "../2026"},
        {"filter": "../../x"},
        {"filter": r"..\x"},
        pytest.param(
            {"camera": "C:evil"},
            marks=pytest.mark.skipif(os.name != "nt", reason="drive letters"),
        ),
    ],
)
def test_hostile_metadata_rejected(overrides, tmp_path):
    with pytest.raises(ValueError):
        build_destination_path("f.xisf", str(tmp_path), _flat(**overrides))


def test_safe_metadata_stays_inside(tmp_path):
    path = build_destination_path(
        "f.xisf", str(tmp_path), _flat(optic="RedCat 51", filter="Ha")
    )
    assert os.path.commonpath([str(tmp_path), path]) == str(tmp_path)
