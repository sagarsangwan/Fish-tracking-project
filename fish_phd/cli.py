from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from .models import ExperimentalDesign, WorkflowError
from .project import FishPhDProject


def _json_parameters(value: str | None) -> dict[str, Any]:
    if not value:
        return {}
    candidate = Path(value)
    text = candidate.read_text(encoding="utf-8") if candidate.is_file() else value
    payload = json.loads(text)
    if not isinstance(payload, dict):
        raise ValueError("Processing parameters must be a JSON object")
    return payload


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fish-phd",
        description="Approval-driven multi-video fish behavioral analysis",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="Initialize a persisted results project")
    init.add_argument("project", type=Path)

    status = sub.add_parser("status", help="Show persisted project state")
    status.add_argument("project", type=Path)

    wizard = sub.add_parser("wizard", help="Launch the sequential interactive workflow")
    wizard.add_argument("--project", type=Path, default=Path("FISH_PHD_RESULTS"))

    design = sub.add_parser("set-design", help="Update the confirmed experimental design")
    design.add_argument("project", type=Path)
    design.add_argument("design", choices=[item.value for item in ExperimentalDesign])
    design.add_argument("--independent-unit")
    design.add_argument("--aggregation-strategy")

    discover = sub.add_parser("discover", help="Configure and recursively discover a dose folder")
    discover.add_argument("project", type=Path)
    discover.add_argument("dose", type=int, choices=(1, 2, 3))
    discover.add_argument("folder", type=Path)

    metadata = sub.add_parser("metadata", help="Update optional video metadata")
    metadata.add_argument("project", type=Path)
    metadata.add_argument("dose", type=int, choices=(1, 2, 3))
    metadata.add_argument("video_id")
    for name in (
        "fish-id",
        "subject-id",
        "tank-id",
        "trial-id",
        "recording-timestamp",
        "treatment-session",
        "dose-exposure-sequence",
    ):
        metadata.add_argument(f"--{name}")

    exclude = sub.add_parser("exclude", help="Exclude one video with a recorded reason")
    exclude.add_argument("project", type=Path)
    exclude.add_argument("dose", type=int, choices=(1, 2, 3))
    exclude.add_argument("video_id")
    exclude.add_argument("reason")

    include = sub.add_parser("include", help="Re-include a nonduplicate video")
    include.add_argument("project", type=Path)
    include.add_argument("dose", type=int, choices=(1, 2, 3))
    include.add_argument("video_id")

    process = sub.add_parser("process", help="Process one video into a new immutable attempt")
    process.add_argument("project", type=Path)
    process.add_argument("dose", type=int, choices=(1, 2, 3))
    process.add_argument("video_id")
    process.add_argument("--parameters", help="JSON object or path to a JSON file")

    for command, help_text in (
        ("approve-run", "Approve an attempt and make it active"),
        ("restore-run", "Restore an earlier approved attempt"),
    ):
        item = sub.add_parser(command, help=help_text)
        item.add_argument("project", type=Path)
        item.add_argument("dose", type=int, choices=(1, 2, 3))
        item.add_argument("video_id")
        item.add_argument("run_id")

    reject = sub.add_parser("reject-run", help="Reject a non-active attempt")
    reject.add_argument("project", type=Path)
    reject.add_argument("dose", type=int, choices=(1, 2, 3))
    reject.add_argument("video_id")
    reject.add_argument("run_id")
    reject.add_argument("reason")

    undo = sub.add_parser("undo-selection", help="Undo the latest active-result selection")
    undo.add_argument("project", type=Path)
    undo.add_argument("dose", type=int, choices=(1, 2, 3))
    undo.add_argument("video_id")

    approve_dose = sub.add_parser("approve-dose", help="Approve one QC-complete dose")
    approve_dose.add_argument("project", type=Path)
    approve_dose.add_argument("dose", type=int, choices=(1, 2, 3))

    rollback_dose = sub.add_parser("rollback-dose", help="Roll back a dose approval")
    rollback_dose.add_argument("project", type=Path)
    rollback_dose.add_argument("dose", type=int, choices=(1, 2, 3))
    rollback_dose.add_argument("reason")

    report = sub.add_parser("report", help="Generate final descriptive comparison and eligibility")
    report.add_argument("project", type=Path)

    refresh = sub.add_parser(
        "refresh-derived",
        help="Recompute derived events, charts (10-16), and reports from existing trajectory.csv without decoding video",
    )
    refresh.add_argument("attempt_dir", type=Path)
    refresh.add_argument("--export-dir", type=Path)
    refresh.add_argument("--video-id")
    refresh.add_argument("--parameters", help="JSON object or path to a JSON file")
    refresh.add_argument("--seek-qc-frames", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "init":
            project = FishPhDProject.initialize(args.project)
            print(json.dumps(project.status(), indent=2))
            return 0
        if args.command == "wizard":
            from .wizard import run_wizard

            return run_wizard(args.project)
        if args.command == "refresh-derived":
            from .tracking import recompute_derived_artifacts_from_csv

            out = recompute_derived_artifacts_from_csv(
                args.attempt_dir,
                video_id=args.video_id,
                parameter_overrides=_json_parameters(args.parameters),
                use_source_video_for_qc_sheet=bool(args.seek_qc_frames),
            )
            if args.export_dir:
                import os
                import shutil
                from .control_group import _summarize_csv_metrics
                from .package_reports import build_video_docx, build_video_excel

                exp = args.export_dir
                exp.mkdir(parents=True, exist_ok=True)
                for src_n, dst_n in (
                    ("spatial_heatmap.png", "02_Spatial_Heatmap.png"),
                    ("trajectory.png", "03_Swimming_Trajectory.png"),
                    ("velocity_plot.png", "04_Swimming_Speed.png"),
                    ("zone_occupancy.png", "05_Zone_Occupancy.png"),
                    ("behavior_dashboard.png", "06_Behavior_Dashboard.png"),
                    ("behavior_over_time.png", "10_Behavior_Over_Time.png"),
                    ("zone_occupancy_timeline.png", "11_Zone_Occupancy_Timeline.png"),
                    ("freezing_events_timeline.png", "12_Freezing_Events_Timeline.png"),
                    ("first_zone_entry.png", "13_First_Zone_Entry.png"),
                    ("freezing_by_zone.png", "14_Freezing_By_Zone.png"),
                    ("normalized_depth_over_time.png", "15_Normalized_Depth_Over_Time.png"),
                    ("qc_contact_sheet.png", "16_QC_Contact_Sheet.png"),
                    ("quality_summary.md", "17_Quality_Summary.md"),
                ):
                    src_f = args.attempt_dir / src_n
                    dst_f = exp / dst_n
                    if src_f.is_file():
                        if dst_f.exists():
                            dst_f.unlink()
                        try:
                            os.link(src_f, dst_f)
                        except OSError:
                            shutil.copy2(src_f, dst_f)
                import csv as _csv
                meta = json.loads((args.attempt_dir / "run_metadata.json").read_text(encoding="utf-8"))
                qc = json.loads((args.attempt_dir / "quality_report.json").read_text(encoding="utf-8"))
                ev = json.loads((args.attempt_dir / "events.json").read_text(encoding="utf-8"))
                tw = json.loads((args.attempt_dir / "temporal_windows.json").read_text(encoding="utf-8")).get("temporal_windows")
                zv = json.loads((args.attempt_dir / "zone_visits.json").read_text(encoding="utf-8")).get("zone_visits")
                qcd = json.loads((args.attempt_dir / "qc_details.json").read_text(encoding="utf-8"))
                with (args.attempt_dir / "trajectory.csv").open(newline="", encoding="utf-8") as fh:
                    rows = list(_csv.DictReader(fh))
                warmup = int(qc.get("warmup_frames_excluded", 60))
                extra = _summarize_csv_metrics(rows, warmup, out["metrics"], qc)
                vid_rec = {
                    "dose_label": exp.parent.name,
                    "video_id": args.video_id or exp.name,
                    "filename": Path(meta["input_path"]).name,
                    "sha256": "",
                    "width": int(meta["frame_width_px"]),
                    "height": int(meta["frame_height_px"]),
                    "divider_y": int(meta["zone_divider_y_px"]),
                    "fps": float(meta["fps"]),
                    "decoded_frames": int(meta["decoded_frame_count"]),
                    "duration_s": float(rows[-1]["timestamp_seconds"]) if rows else 0.0,
                    "warmup_frames": warmup,
                    "metrics": out["metrics"],
                    "quality": qc,
                    "events": ev,
                    "temporal_windows": tw,
                    "zone_visits": zv,
                    "qc_details": qcd,
                    "rows": rows,
                    "export_dir": exp,
                    **extra,
                }
                build_video_docx(vid_rec, exp / "08_Video_Report.docx")
                build_video_excel(vid_rec, exp / "09_Video_Metrics.xlsx")
            print(json.dumps({"refreshed_figures": out["figures"]}, indent=2))
            return 0
        project = FishPhDProject.open(args.project)
        if args.command == "status":
            payload = project.status()
            payload["incomplete_attempt_directories"] = project.list_incomplete_attempts()
            print(json.dumps(payload, indent=2))
        elif args.command == "set-design":
            project.set_experimental_design(
                ExperimentalDesign(args.design),
                independent_unit=args.independent_unit,
                aggregation_strategy=args.aggregation_strategy,
            )
        elif args.command == "discover":
            project.configure_dose(args.dose, args.folder)
            print(json.dumps(project.discover_dose(args.dose), indent=2))
        elif args.command == "metadata":
            values = {
                key: value
                for key, value in {
                    "fish_id": args.fish_id,
                    "subject_id": args.subject_id,
                    "tank_id": args.tank_id,
                    "trial_id": args.trial_id,
                    "recording_timestamp": args.recording_timestamp,
                    "treatment_session": args.treatment_session,
                    "dose_exposure_sequence": args.dose_exposure_sequence,
                }.items()
                if value is not None
            }
            project.update_video_metadata(args.dose, args.video_id, **values)
        elif args.command == "exclude":
            project.set_video_included(args.dose, args.video_id, False, reason=args.reason)
        elif args.command == "include":
            project.set_video_included(args.dose, args.video_id, True)
        elif args.command == "process":
            from .tracking import OpenCVVideoProcessor

            processor = OpenCVVideoProcessor(
                progress_callback=lambda current, total: print(
                    f"Processed {current}/{total or '?'} frames", file=sys.stderr
                )
            )
            result = project.process_video(
                args.dose,
                args.video_id,
                processor,
                parameters=_json_parameters(args.parameters),
            )
            print(json.dumps(result, indent=2))
        elif args.command == "approve-run":
            project.approve_attempt(args.dose, args.video_id, args.run_id)
        elif args.command == "reject-run":
            project.reject_attempt(args.dose, args.video_id, args.run_id, args.reason)
        elif args.command == "restore-run":
            project.restore_attempt(args.dose, args.video_id, args.run_id)
        elif args.command == "undo-selection":
            project.undo_active_selection(args.dose, args.video_id)
        elif args.command == "approve-dose":
            project.approve_dose(args.dose)
        elif args.command == "rollback-dose":
            project.rollback_dose_approval(args.dose, args.reason)
        elif args.command == "report":
            print(json.dumps(project.generate_final_reports(), indent=2))
        return 0
    except (WorkflowError, ValueError, OSError, json.JSONDecodeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
