"""Autonomous Full Behavioral Analysis Pipeline for Fish PhD across All 3 Doses.

Executes:
1. Discovery of videos across the three dose groups (preferring cropped inputs in PRE_CROPPED_VIDEO mode).
2. Bypass of legacy tank calibration in PRE_CROPPED_VIDEO mode (using fixed 50/50 Y = height // 2 divider),
   while preserving LEGACY_CALIBRATED mode for older uncropped recordings.
3. Sequential video tracking, metrics calculation, and visualization generation.
4. Export of clean research-ready deliverables to FISH_PHD_RESULTS/.
5. Generation of multi-dose comparisons and final research conclusion report.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import time
from typing import Any

from fish_phd.calibration import DOSE_FOLDER_MAPPING, load_calibration
from fish_phd.discovery import discover_dose_folder
from fish_phd.project import FishPhDProject
from fish_phd.tracking import (
    ANALYSIS_MODE_LEGACY_CALIBRATED,
    ANALYSIS_MODE_PRE_CROPPED,
    DEFAULT_PARAMETERS,
    OpenCVVideoProcessor,
)


def run_full_pipeline(
    workspace_root: Path,
    *,
    analysis_mode: str = ANALYSIS_MODE_PRE_CROPPED,
    max_frames: int | None = None,
    doses: tuple[int, ...] = (1, 2, 3),
    auto_approve: bool = True,
) -> dict[str, Any]:
    workspace = workspace_root.resolve()
    internal_dir = workspace / ".fish_phd_internal"
    results_dir = workspace / "FISH_PHD_RESULTS"
    results_dir.mkdir(parents=True, exist_ok=True)
    is_pre_cropped = analysis_mode == ANALYSIS_MODE_PRE_CROPPED
    doses = tuple(doses)

    print("=" * 80)
    print(f"STARTING FISH BEHAVIORAL ANALYSIS PIPELINE (DOSES: {doses})")
    print("=" * 80)
    print(f"Workspace:     {workspace}")
    print(f"Internal:      {internal_dir}")
    print(f"Export Root:   {results_dir}")
    print(f"Analysis Mode: {analysis_mode}")
    print(f"Auto-Approve:  {auto_approve}")
    if max_frames is not None:
        print(f"Smoke Limit:   {max_frames} frames/video")
    print("=" * 80)

    # 1. Initialize or open project facade
    if not (internal_dir / "project_state.json").exists():
        project = FishPhDProject.initialize(internal_dir, export_root=results_dir)
    else:
        project = FishPhDProject.open(internal_dir, export_root=results_dir)

    if is_pre_cropped:
        stale_doses = project.mark_legacy_runs_stale(ANALYSIS_MODE_PRE_CROPPED)
        if stale_doses:
            print(f"Marked legacy calibrated outputs stale for Dose(s): {stale_doses}")

    # 2. Configure and discover videos in the requested dose folders
    discovered_counts: dict[str, int] = {}
    for dose_num in doses:
        if is_pre_cropped:
            dose_folder = discover_dose_folder(workspace, dose_num, prefer_cropped=True)
        else:
            folder_name = DOSE_FOLDER_MAPPING[str(dose_num)]
            dose_folder = workspace / folder_name
            if not dose_folder.exists():
                raise RuntimeError(f"Dose folder missing: {dose_folder}")
        project.configure_dose(dose_num, dose_folder, allow_exploratory=True)
        videos = project.discover_dose(dose_num, prefer_cropped=is_pre_cropped)
        active_videos = [
            v for v in videos if v.get("included") and not v.get("duplicate_of") and v.get("available", True)
        ]
        discovered_counts[f"Dose_{dose_num}"] = len(active_videos)
        print(f"Dose {dose_num}: Discovered {len(active_videos)} active video(s) in '{dose_folder.name}'")

    print("\nTotal Active Videos Discovered:", sum(discovered_counts.values()))
    print(f"Proceeding with sequential video tracking across doses {doses}...\n")

    execution_summary: dict[str, Any] = {
        "start_time": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
        "analysis_mode": analysis_mode,
        "doses_requested": list(doses),
        "discovered_counts": discovered_counts,
        "processed_videos": [],
        "failed_videos": [],
        "dose_runs": {},
    }

    processed_ids_by_dose: dict[int, list[str]] = {}

    # 3. Process each requested dose sequentially
    for dose_num in doses:
        dose_label = f"Dose_{dose_num}"
        print("=" * 80)
        print(f"PROCESSING {dose_label.upper()}")
        print("=" * 80)

        def make_parameters(video_id: str) -> dict[str, Any]:
            params = dict(DEFAULT_PARAMETERS)
            params["analysis_mode"] = analysis_mode
            if max_frames is not None:
                params["max_frames"] = max_frames
            if is_pre_cropped:
                params["roi_polygon_px"] = None
                params["dividing_line_px"] = None
                params["zone_divider_y_px"] = None
                params["calibration_status"] = "BYPASSED_PRE_CROPPED_VIDEO"
                return params

            geom = load_calibration(workspace, str(dose_num), video_id)
            if geom is not None:
                params.update({
                    "roi_polygon_px": geom.polygon_px,
                    "dividing_line_px": geom.calculate_dividing_line(),
                    "zone_divider_fraction": geom.zone_divider_fraction,
                    "calibration_status": "PROVISIONAL_UNVERIFIED",
                    "calibration_confidence": geom.confidence,
                    "calibration_qc_findings": geom.qc_findings,
                })
            return params

        def processor_factory(video_id: str) -> OpenCVVideoProcessor:
            def progress(current: int, total: int) -> None:
                pct = (current / total * 100) if total else 0
                if current % max(1, (total // 10)) == 0 or current == total:
                    print(f"  [{dose_label} {video_id}] Frame {current}/{total} ({pct:.0f}%)", flush=True)
            return OpenCVVideoProcessor(progress_callback=progress)

        t_dose_start = time.time()
        batch_result = project.process_dose(
            dose_num,
            processor_factory=processor_factory,
            parameters=make_parameters,
        )
        t_dose_elapsed = time.time() - t_dose_start

        processed_ids_by_dose[dose_num] = []
        # Record video results
        for res in batch_result.get("video_results", []):
            if res.get("processing_status") == "COMPLETED":
                processed_ids_by_dose[dose_num].append(res["video_id"])
                execution_summary["processed_videos"].append({
                    "dose": dose_label,
                    "video_id": res["video_id"],
                    "relative_path": res["relative_path"],
                    "qc_status": res["qc_status"],
                })
            else:
                execution_summary["failed_videos"].append({
                    "dose": dose_label,
                    "video_id": res["video_id"],
                    "relative_path": res["relative_path"],
                    "error": res["error"],
                })

        dose_run_id = batch_result["run_id"]
        print(f"\nProcessing completed for dose run '{dose_run_id}' ({dose_label})...")
        if auto_approve:
            try:
                project.approve_dose_run(dose_num, allow_exploratory=True)
            except Exception as e:
                print(f"Notice: Dose run approval note: {e}")
        else:
            print(f"Pending approval preserved for {dose_label} run '{dose_run_id}' (auto-approve disabled).")
        execution_summary["dose_runs"][dose_label] = dose_run_id
        print(f"Completed {dose_label} in {t_dose_elapsed / 60:.1f} minutes.\n")

    # 4. Generate Final Multi-Dose Comparisons and Synthesis Report only when all 3 doses ran
    if set(doses) == {1, 2, 3}:
        print("=" * 80)
        print("GENERATING FINAL MULTI-DOSE COMPARISONS AND SYNTHESIS REPORT")
        print("=" * 80)
        try:
            final_outputs = project.generate_final_reports(include_dashboard=True, allow_exploratory=True)
            print("Successfully generated final comparison reports:")
            for out in final_outputs:
                print(f"  - {out}")
        except Exception as exc:
            print(f"Warning during final comparison generation: {exc}")

    execution_summary["end_time"] = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())

    # 5. Verification of Deliverables
    print("\n" + "=" * 80)
    print("VERIFYING PRESENTATION-READY EXPORT DIRECTORIES")
    print("=" * 80)
    all_verified = True
    for dose_num in doses:
        dose_dir = results_dir / f"Dose_{dose_num}"
        for video_id in processed_ids_by_dose.get(dose_num, []):
            vid_dir = dose_dir / video_id
            expected_files = [
                "01_Tracked_Video.mp4",
                "02_Spatial_Heatmap.png",
                "03_Swimming_Trajectory.png",
                "04_Swimming_Speed.png",
                "05_Zone_Occupancy.png",
                "06_Behavior_Dashboard.png",
                "07_Frame_Metrics.csv",
                "08_Video_Report.md",
            ]
            for fn in expected_files:
                f_path = vid_dir / fn
                if not f_path.exists():
                    print(f"Missing expected deliverable: {f_path}")
                    all_verified = False

        summary_csv = dose_dir / f"Dose_{dose_num}_Summary.csv"
        dashboard_png = dose_dir / f"Dose_{dose_num}_Dashboard.png"
        if not summary_csv.exists() or not dashboard_png.exists():
            print(f"Missing dose summary/dashboard in {dose_dir}")
            all_verified = False

    if set(doses) == {1, 2, 3}:
        conclusion_dir = results_dir / "Final_Conclusion"
        expected_final_files = [
            "01_Dose_Comparison.csv",
            "02_Dose_Comparison_Dashboard.png",
            "03_Speed_Comparison.png",
            "04_Occupancy_Comparison.png",
            "05_Movement_Comparison.png",
            "06_Final_Research_Report.md",
        ]
        for fn in expected_final_files:
            f_path = conclusion_dir / fn
            if not f_path.exists():
                print(f"Missing final deliverable: {f_path}")
                all_verified = False

    if all_verified:
        print("ALL PROCESSED VIDEOS AND DELIVERABLES VERIFIED!")
    else:
        print("Warning: Some expected deliverables could not be verified.")

    return execution_summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fish PhD Behavioral Analysis Pipeline")
    parser.add_argument(
        "--mode",
        choices=[ANALYSIS_MODE_PRE_CROPPED, ANALYSIS_MODE_LEGACY_CALIBRATED],
        default=ANALYSIS_MODE_PRE_CROPPED,
        help="Processing mode (default: PRE_CROPPED_VIDEO)",
    )
    parser.add_argument(
        "--dose",
        type=int,
        choices=(1, 2, 3),
        nargs="+",
        default=[1, 2, 3],
        help="Dose number(s) to process (default: 1 2 3)",
    )
    parser.add_argument(
        "--no-approve",
        action="store_true",
        help="Keep processed dose runs pending approval instead of auto-approving",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        default=None,
        help="Optional frame cap per video for quick smoke tests",
    )
    args = parser.parse_args()
    workspace = Path(__file__).resolve().parent
    summary = run_full_pipeline(
        workspace,
        analysis_mode=args.mode,
        max_frames=args.max_frames,
        doses=tuple(args.dose),
        auto_approve=not args.no_approve,
    )
    print("\nPipeline execution finished successfully.")
