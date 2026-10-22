"""Interactive Tank Calibration Review and Manual Correction Tool for Fish PhD.

Usage:
    python calibrate_gui.py                          # Launches mouse-driven interactive GUI
    python calibrate_gui.py --list                   # Lists all video calibrations with QC status
    python calibrate_gui.py --batch                  # Runs batch calibration on all 12 videos
    python calibrate_gui.py --approve-all            # Approves all proposed calibrations
    python calibrate_gui.py --approve <dose> <vid>   # Approves a specific video (e.g. --approve 1 Video_001)
    python calibrate_gui.py --show [1|2|3|master]    # Opens the contact sheet image directly
"""

import argparse
import json
import os
from pathlib import Path
import sys

from fish_phd.calibration import (
    DOSE_FOLDER_MAPPING,
    CalibrationReviewSession,
    batch_calibrate_workspace,
    launch_review_gui,
    load_calibration,
    save_calibration,
)


def list_calibrations(workspace: Path) -> None:
    session = CalibrationReviewSession(workspace)
    print("\n" + "=" * 90)
    print(f"{'DOSE':<8} {'VIDEO ID':<12} {'STATUS':<28} {'CONF':<8} {'ASPECT':<8} {'TILT':<8} {'FILENAME'}")
    print("=" * 90)
    for item in session.items:
        g = item["geometry"]
        print(
            f"Dose_{item['dose_id']:<3} {item['video_id']:<12} {g.status:<28} "
            f"{g.confidence * 100:>5.1f}%  {g.aspect_ratio:>6.2f}  {g.tilt_degrees:>5.1f}deg  {item['video_path'].name}"
        )
    print("=" * 90)
    review_dir = workspace / "FISH_PHD_RESULTS" / "Calibration_Review"
    print(f"\nReview Previews Directory: {review_dir}")
    print(f"Master Contact Sheet: {review_dir / 'All_Doses_Master_ContactSheet.png'}\n")


def approve_single(workspace: Path, dose_id: str, video_id: str) -> None:
    geom = load_calibration(workspace, dose_id, video_id)
    if geom is None:
        print(f"Error: Calibration for Dose {dose_id} - {video_id} not found.")
        return
    geom.status = "APPROVED"
    save_calibration(workspace, dose_id, video_id, geom)
    session = CalibrationReviewSession(workspace)
    for it in session.items:
        if it["dose_id"] == dose_id and it["video_id"] == video_id:
            session._update_preview(it)
            break
    print(f"Approved Dose {dose_id} - {video_id}.")


def approve_all(workspace: Path) -> None:
    session = CalibrationReviewSession(workspace)
    count = 0
    for it in session.items:
        g = it["geometry"]
        g.status = "APPROVED"
        save_calibration(workspace, it["dose_id"], it["video_id"], g)
        session._update_preview(it)
        count += 1
    print(f"Successfully approved all {count} calibrations.")


def show_sheet(workspace: Path, sheet_key: str) -> None:
    review_dir = workspace / "FISH_PHD_RESULTS" / "Calibration_Review"
    if sheet_key == "master":
        target = review_dir / "All_Doses_Master_ContactSheet.png"
    elif sheet_key in ("1", "2", "3"):
        target = review_dir / f"Dose_{sheet_key}_ContactSheet.png"
    else:
        target = review_dir / "All_Doses_Master_ContactSheet.png"

    if not target.exists():
        print(f"Contact sheet not found: {target}")
        return

    print(f"Opening contact sheet: {target}")
    try:
        os.startfile(str(target))
    except Exception:
        print(f"Contact sheet image path: {target}")


def main() -> None:
    workspace = Path(__file__).resolve().parent

    parser = argparse.ArgumentParser(description="Fish PhD Tank Calibration Review & Correction Tool")
    parser.add_argument("--batch", action="store_true", help="Run batch calibration across all 3 dose folders")
    parser.add_argument("--list", action="store_true", help="List all calibrations with QC scores")
    parser.add_argument("--approve-all", action="store_true", help="Approve all proposed calibrations")
    parser.add_argument("--approve", nargs=2, metavar=("DOSE", "VIDEO_ID"), help="Approve specific video")
    parser.add_argument("--show", nargs="?", const="master", help="Open contact sheet image (1, 2, 3, or master)")
    parser.add_argument("--gui", action="store_true", help="Launch interactive mouse-driven GUI")

    args = parser.parse_args()

    if args.batch:
        print("Running automatic batch calibration across all 3 dose folders...")
        summary = batch_calibrate_workspace(workspace)
        print("Batch calibration complete!")
        print(f"Total videos detected: {summary['total_videos_detected']}")
        print(f"Calibrations proposed: {summary['calibrations_proposed']}")
        print(f"High confidence: {summary['high_confidence_count']}")
        print(f"Needs inspection: {summary['needs_inspection_count']}")
        print(f"Incompatible views: {summary['incompatible_view_count']}")
        if summary.get("master_contact_sheet"):
            print(f"Master Contact Sheet: {summary['master_contact_sheet']}")
    elif args.list:
        list_calibrations(workspace)
    elif args.approve_all:
        approve_all(workspace)
    elif args.approve:
        approve_single(workspace, args.approve[0], args.approve[1])
    elif args.show:
        show_sheet(workspace, args.show)
    else:
        print("Launching interactive calibration review GUI...")
        launch_review_gui(workspace)


if __name__ == "__main__":
    main()
