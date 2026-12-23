"""
Tests for run-level behavior: exit status, whole-run checks and summary output.
"""

import os

import pytest

from ap_move_master_to_library.move_calibration import (
    EXIT_ERROR,
    EXIT_SUCCESS,
    copy_calibration_frames,
    main,
)

MODULE = "ap_move_master_to_library.move_calibration"

BIAS = {"type": "MASTER BIAS", "camera": "CAM", "gain": 100}
FLAT = {"type": "MASTER FLAT", "camera": "CAM", "date": "2026-01-27", "filter": "L"}


def _metadata(by_type):
    def fake(*args, **kwargs):
        return by_type.get(kwargs["filters"]["type"], {})

    return fake


def _run(mocker, by_type, **kwargs):
    mocker.patch(f"{MODULE}.get_filtered_metadata", side_effect=_metadata(by_type))
    return copy_calibration_frames(**kwargs)


def test_main_returns_success(mocker, tmp_path):
    mocker.patch(f"{MODULE}.copy_calibration_frames", return_value=0)
    mocker.patch("sys.argv", ["prog", str(tmp_path), str(tmp_path)])
    assert main() == EXIT_SUCCESS


def test_main_returns_error_when_copies_failed(mocker, tmp_path):
    mocker.patch(f"{MODULE}.copy_calibration_frames", return_value=2)
    mocker.patch("sys.argv", ["prog", str(tmp_path), str(tmp_path)])
    assert main() == EXIT_ERROR


def test_copy_failures_are_counted(mocker, tmp_path):
    mocker.patch(f"{MODULE}.copy_file", side_effect=OSError("disk full"))
    failed = _run(
        mocker,
        {"MASTER BIAS": {"/src/b.xisf": BIAS}},
        source_dir=str(tmp_path),
        dest_dir=str(tmp_path),
    )
    assert failed == 1


def test_no_overwrite_checks_all_types_before_copying(mocker, tmp_path):
    # Bias is processed after flat: the flat must not be copied before the abort
    bias_dest = tmp_path / "MASTER BIAS" / "CAM"
    bias_dest.mkdir(parents=True)
    (bias_dest / "masterBias_GAIN_100.xisf").write_text("existing")
    mock_copy = mocker.patch(f"{MODULE}.copy_file")

    with pytest.raises(FileExistsError):
        _run(
            mocker,
            {
                "MASTER BIAS": {"/src/b.xisf": BIAS},
                "MASTER FLAT": {"/src/f.xisf": FLAT},
            },
            source_dir=str(tmp_path),
            dest_dir=str(tmp_path),
            no_overwrite=True,
        )

    mock_copy.assert_not_called()


def test_summary_printed_when_run_aborts(mocker, tmp_path, capsys):
    mocker.patch(f"{MODULE}.copy_file")
    dest = tmp_path / "MASTER BIAS" / "CAM"
    dest.mkdir(parents=True)
    (dest / "masterBias_GAIN_100.xisf").write_text("existing")

    with pytest.raises(FileExistsError):
        _run(
            mocker,
            {"MASTER BIAS": {"/src/b.xisf": BIAS}},
            source_dir=str(tmp_path),
            dest_dir=str(tmp_path),
            no_overwrite=True,
        )

    assert "TOTAL: scanned=1" in capsys.readouterr().out


def test_dryrun_notice_not_suppressed_by_quiet(mocker, tmp_path, capsys):
    mocker.patch(f"{MODULE}.copy_file")
    _run(
        mocker,
        {},
        source_dir=str(tmp_path),
        dest_dir=str(tmp_path),
        dryrun=True,
        quiet=True,
    )
    out = capsys.readouterr().out
    assert "DRY RUN" in out
    assert "TOTAL" not in out


def test_sources_sharing_a_destination_abort_with_no_overwrite(mocker, tmp_path):
    mock_copy = mocker.patch(f"{MODULE}.copy_file")
    with pytest.raises(FileExistsError, match="duplicate"):
        _run(
            mocker,
            {"MASTER BIAS": {"/src/a.xisf": BIAS, "/src/b.xisf": dict(BIAS)}},
            source_dir=str(tmp_path),
            dest_dir=os.path.join(str(tmp_path), "dest"),
            no_overwrite=True,
        )
    mock_copy.assert_not_called()


def test_sources_sharing_a_destination_are_reported(mocker, tmp_path, caplog):
    mocker.patch(f"{MODULE}.copy_file")
    _run(
        mocker,
        {"MASTER BIAS": {"/src/a.xisf": BIAS, "/src/b.xisf": dict(BIAS)}},
        source_dir=str(tmp_path),
        dest_dir=os.path.join(str(tmp_path), "dest"),
    )
    assert "same destination" in caplog.text
