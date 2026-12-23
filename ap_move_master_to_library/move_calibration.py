# Generated-by: Claude Code (Claude Sonnet 4.5)
"""
Main module for copying and organizing master calibration frames.

This module provides the CLI entry point and core logic for organizing
master calibration frames by type and optical configuration.
"""

import argparse
import logging
import os
import sys

from ap_common.filesystem import copy_file
from ap_common.logging_config import setup_logging
from ap_common.metadata import get_filtered_metadata
from ap_common.normalization import denormalize_header
from ap_common.progress import progress_iter, ProgressTracker
from ap_common.utils import camelCase, replace_env_vars

from ap_common.constants import (
    DEFAULT_CALIBRATION_PATTERNS,
    MASTER_CALIBRATION_TYPES,
    NORMALIZED_HEADER_TYPE,
)

from . import config

# Exit code constants
EXIT_SUCCESS = 0
EXIT_ERROR = 1

# Configure logging
logger = logging.getLogger(__name__)

# Set default description width for aligned progress bars
ProgressTracker.set_default_desc_width(20)


def _build_filename(datum: dict, file_extension: str) -> str:
    """
    Builds a filename from metadata properties.

    Args:
        datum: Metadata dictionary
        file_extension: File extension to append

    Returns:
        Filename string
    """
    # Use camelCase for type prefix (e.g., "MASTER BIAS" -> "masterBias")
    output_filename = camelCase(datum[NORMALIZED_HEADER_TYPE])

    # Add metadata to filename
    for key in config.FILENAME_PROPERTIES[datum[NORMALIZED_HEADER_TYPE]]:
        if key in datum and datum[key] is not None:
            p = denormalize_header(key)
            if p is None:
                p = str(key).upper()
            output_filename += f"_{p}_{datum[key]}"

    output_filename += file_extension
    return output_filename


def _build_bias_path(datum: dict, dest_dir: str, filename: str) -> str:
    """
    Builds destination path for MASTER BIAS frames.

    Args:
        datum: Metadata dictionary
        dest_dir: Destination base directory
        filename: Filename to use

    Returns:
        Full destination path
    """
    return os.path.join(
        dest_dir,
        datum[NORMALIZED_HEADER_TYPE],
        datum[config.NORMALIZED_HEADER_CAMERA],
        filename,
    )


def _build_dark_path(datum: dict, dest_dir: str, filename: str) -> str:
    """
    Builds destination path for MASTER DARK frames.

    Args:
        datum: Metadata dictionary
        dest_dir: Destination base directory
        filename: Filename to use

    Returns:
        Full destination path
    """
    return os.path.join(
        dest_dir,
        datum[NORMALIZED_HEADER_TYPE],
        datum[config.NORMALIZED_HEADER_CAMERA],
        filename,
    )


def _build_flat_path(datum: dict, dest_dir: str, filename: str) -> str:
    """
    Builds destination path for MASTER FLAT frames.

    Args:
        datum: Metadata dictionary
        dest_dir: Destination base directory
        filename: Filename to use

    Returns:
        Full destination path
    """
    date_subdir = f"DATE_{datum[config.NORMALIZED_HEADER_DATE]}"

    dest_path_parts = [
        dest_dir,
        datum[NORMALIZED_HEADER_TYPE],
        datum[config.NORMALIZED_HEADER_CAMERA],
    ]
    if (
        config.NORMALIZED_HEADER_OPTIC in datum
        and datum[config.NORMALIZED_HEADER_OPTIC] is not None
        and len(datum[config.NORMALIZED_HEADER_OPTIC]) > 0
    ):
        dest_path_parts.append(datum[config.NORMALIZED_HEADER_OPTIC])
    dest_path_parts.append(date_subdir)
    dest_path_parts.append(filename)

    return os.path.join(*dest_path_parts)


def _check_path_component(name: str, value, source_file: str) -> None:
    """
    Rejects header values that would escape their path position.

    Raises:
        ValueError: If value has a path separator, a drive, or is '.' or '..'
    """
    text = str(value)
    seps = ("/", "\\")  # both, on every platform: covers os.sep and os.altsep
    if (
        any(sep in text for sep in seps)
        or text in (".", "..")
        or os.path.splitdrive(text)[0]
    ):
        raise ValueError(f"Unsafe '{name}' metadata value {text!r} in {source_file}")


def build_destination_path(
    source_file: str, dest_dir: str, datum: dict, debug: bool = False
) -> str:
    """
    Builds the destination path for a calibration frame based on its type and metadata.

    Args:
        source_file: Source file path
        dest_dir: Destination base directory
        datum: Metadata dictionary for the file
        debug: Print debug information

    Returns:
        Full destination path for the file

    Raises:
        ValueError: If required metadata is missing for the given frame type
    """
    # Check for required 'type' field
    if NORMALIZED_HEADER_TYPE not in datum:
        raise ValueError(
            f"Missing '{NORMALIZED_HEADER_TYPE}' metadata in {source_file}"
        )

    frame_type = datum[NORMALIZED_HEADER_TYPE]

    # Validate frame type
    if frame_type not in config.REQUIRED_PROPERTIES:
        raise ValueError(f"Unknown frame type '{frame_type}' in {source_file}")

    # Get file extension
    file_extension = os.path.splitext(source_file)[1]

    # Validate required metadata
    required_props = config.REQUIRED_PROPERTIES[frame_type]
    for prop in required_props:
        if prop not in datum or datum[prop] is None:
            raise ValueError(f"Missing required '{prop}' metadata for {source_file}")

    # Header values become path parts: reject anything that could leave dest_dir
    for prop in [
        config.NORMALIZED_HEADER_CAMERA,
        config.NORMALIZED_HEADER_OPTIC,
        config.NORMALIZED_HEADER_DATE,
        *config.FILENAME_PROPERTIES[frame_type],
    ]:
        if datum.get(prop) is not None:
            _check_path_component(prop, datum[prop], source_file)

    # Build filename
    filename = _build_filename(datum, file_extension)

    # Build path based on type
    if frame_type == config.TYPE_MASTER_BIAS:
        dest_path = _build_bias_path(datum, dest_dir, filename)
    elif frame_type == config.TYPE_MASTER_DARK:
        dest_path = _build_dark_path(datum, dest_dir, filename)
    elif frame_type == config.TYPE_MASTER_FLAT:
        dest_path = _build_flat_path(datum, dest_dir, filename)

    dest_path = os.path.normpath(dest_path)
    root = os.path.abspath(dest_dir)
    if os.path.commonpath([root, os.path.abspath(dest_path)]) != root:
        raise ValueError(f"Destination for {source_file} is outside {dest_dir}")
    return dest_path


def _check_for_collisions(copy_list: list) -> list:
    """
    Checks for existing destination files.

    Args:
        copy_list: List of (source_file, dest_file) tuples

    Returns:
        List of existing destination files
    """
    existing_files = []
    for source_file, dest_file in copy_list:
        if os.path.exists(dest_file):
            existing_files.append(dest_file)
    return existing_files


def _find_duplicate_destinations(copy_list: list) -> list:
    """
    Finds destinations that more than one source maps to.

    Args:
        copy_list: List of (source_file, dest_file) tuples

    Returns:
        List of destination files that would be overwritten within the run
    """
    seen = set()
    duplicates = []
    for _, dest_file in copy_list:
        key = os.path.normcase(dest_file)
        if key in seen and dest_file not in duplicates:
            duplicates.append(dest_file)
        seen.add(key)
    return duplicates


def _print_summary(stats: dict, dryrun: bool, quiet: bool = False):
    """
    Prints summary statistics to stdout.

    Args:
        stats: Statistics dictionary
        dryrun: Whether this was a dry run
        quiet: Suppress the summary (the dry run notice is never suppressed)
    """
    if not quiet:
        for frame_type in MASTER_CALIBRATION_TYPES:
            print(
                f"{frame_type}: scanned={stats[frame_type]['scanned']}, "
                f"copied={stats[frame_type]['copied']}, "
                f"skipped={stats[frame_type]['skipped']}"
            )

        total_scanned = sum(s["scanned"] for s in stats.values())
        total_copied = sum(s["copied"] for s in stats.values())
        total_skipped = sum(s["skipped"] for s in stats.values())

        print(
            f"TOTAL: scanned={total_scanned}, copied={total_copied}, "
            f"skipped={total_skipped}"
        )

    if dryrun:
        print("(DRY RUN - no files were actually copied)")


def _plan_copies(
    source_dir: str, dest_dir: str, frame_type: str, stats: dict, debug: bool
) -> list:
    """
    Scans for frames of one type and builds their (source, destination) pairs.

    Files with missing or unsafe metadata are skipped and counted.
    """
    logger.debug(f"Scanning for {frame_type} frames...")

    metadata = get_filtered_metadata(
        dirs=[source_dir],
        patterns=DEFAULT_CALIBRATION_PATTERNS,
        recursive=True,
        required_properties=[],
        filters={NORMALIZED_HEADER_TYPE: frame_type},
        debug=debug,
        profileFromPath=False,
    )

    stats[frame_type]["scanned"] = len(metadata)

    logger.debug(f"Found {len(metadata)} {frame_type} frames")

    copy_list = []
    for source_file, datum in metadata.items():
        try:
            dest_file = build_destination_path(
                source_file=source_file,
                dest_dir=dest_dir,
                datum=datum,
                debug=debug,
            )
            copy_list.append((source_file, dest_file))
        except (ValueError, KeyError) as e:  # fmt: skip
            logger.warning(f"Skipping {source_file}: {e}")
            stats[frame_type]["skipped"] += 1
    return copy_list


def _check_plan(copy_list: list, no_overwrite: bool):
    """
    Checks the whole copy plan before any file is copied.

    Sources that share a destination are always reported. With no_overwrite,
    both those and already existing destination files abort the run.

    Raises:
        FileExistsError: If no_overwrite is True and a destination is taken
    """
    duplicates = _find_duplicate_destinations(copy_list)
    if duplicates:
        logger.warning(
            "Multiple sources map to the same destination, only the last "
            "copy is kept:\n" + "\n".join(f"    {f}" for f in duplicates)
        )

    existing_files = _check_for_collisions(copy_list) if no_overwrite else []
    if existing_files:
        logger.error(
            "The following destination files already exist:\n"
            + "\n".join(f"    {f}" for f in existing_files)
        )
    if no_overwrite and (existing_files or duplicates):
        raise FileExistsError(
            f"Found {len(existing_files)} existing files and "
            f"{len(duplicates)} duplicate destinations. "
            "Use without --no-overwrite to overwrite them."
        )


def copy_calibration_frames(
    source_dir: str,
    dest_dir: str,
    *,
    debug: bool = False,
    dryrun: bool = False,
    no_overwrite: bool = False,
    quiet: bool = False,
) -> int:
    """
    Copies and organizes master calibration frames from source to destination.

    Args:
        source_dir: Source directory containing master calibration files
        dest_dir: Destination directory for organized library
        debug: Enable debug output
        dryrun: Perform dry run without copying files
        no_overwrite: If True, fail if any destination files already exist
        quiet: Suppress progress output

    Returns:
        Number of files that failed to copy

    Raises:
        FileExistsError: If no_overwrite is True and destination files exist
        ValueError: If required metadata is missing
    """
    # Replace environment variables
    source_dir = replace_env_vars(source_dir)
    dest_dir = replace_env_vars(dest_dir)

    # Validate directories
    if not os.path.isdir(source_dir):
        raise ValueError(f"Source directory does not exist: {source_dir}")

    logger.info(f"Scanning source directory: {source_dir}")

    # Track statistics
    stats = {
        config.TYPE_MASTER_BIAS: {"scanned": 0, "copied": 0, "skipped": 0},
        config.TYPE_MASTER_DARK: {"scanned": 0, "copied": 0, "skipped": 0},
        config.TYPE_MASTER_FLAT: {"scanned": 0, "copied": 0, "skipped": 0},
    }
    failed = 0

    # The summary is the only aggregate view of a run: print it on aborts too
    try:
        # Plan every type first so the checks cover the whole run
        plans = {
            frame_type: _plan_copies(source_dir, dest_dir, frame_type, stats, debug)
            for frame_type in MASTER_CALIBRATION_TYPES
        }
        _check_plan([pair for plan in plans.values() for pair in plan], no_overwrite)

        # Copy files
        for frame_type, copy_list in plans.items():
            for source_file, dest_file in progress_iter(
                copy_list, desc=f"Copying {frame_type}", enabled=not quiet
            ):
                logger.debug(f"Copy {source_file} -> {dest_file}")

                try:
                    copy_file(
                        from_file=source_file,
                        to_file=dest_file,
                        debug=debug,
                        dryrun=dryrun,
                    )
                    stats[frame_type]["copied"] += 1
                except Exception as e:
                    logger.error(f"Failed to copy {source_file}: {e}")
                    stats[frame_type]["skipped"] += 1
                    failed += 1
    finally:
        _print_summary(stats, dryrun, quiet)

    return failed


def main() -> int:
    """
    Main entry point for the ap-move-master-to-library CLI tool.
    """
    parser = argparse.ArgumentParser(
        description=(
            "Copy and organize master calibration frames "
            "from source to destination library"
        )
    )

    parser.add_argument(
        "source_dir",
        type=str,
        help="Source directory containing master calibration files",
    )
    parser.add_argument(
        "dest_dir",
        type=str,
        help="Destination directory for organized calibration library",
    )
    parser.add_argument("--debug", action="store_true", help="Enable debug output")
    parser.add_argument(
        "--dryrun",
        action="store_true",
        help="Perform dry run without copying files",
    )
    parser.add_argument(
        "--no-overwrite",
        action="store_true",
        help=(
            "Fail if destination files already exist "
            "(default: overwrite existing files)"
        ),
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Suppress progress output",
    )

    args = parser.parse_args()

    # Setup logging
    logger = setup_logging(
        name="ap_move_master_to_library", debug=args.debug, quiet=args.quiet
    )

    try:
        failed = copy_calibration_frames(
            source_dir=args.source_dir,
            dest_dir=args.dest_dir,
            debug=args.debug,
            dryrun=args.dryrun,
            no_overwrite=args.no_overwrite,
            quiet=args.quiet,
        )
    except Exception as e:
        logger.error(f"{e}")
        if args.debug:
            logger.exception("Full traceback:")
        sys.exit(EXIT_ERROR)

    if isinstance(failed, int) and failed > 0:
        logger.error(f"{failed} file(s) failed to copy")
        return EXIT_ERROR
    return EXIT_SUCCESS


if __name__ == "__main__":
    sys.exit(main())
