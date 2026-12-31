"""Control-group processing and 4-group (Control + Dose 1-3) deliverable builders."""

from __future__ import annotations

import csv
import datetime
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import tempfile
from typing import Any

from .discovery import discover_video_paths, fingerprint_file, read_video_metadata
from .package_reports import (
    _add_doc_fig,
    _add_doc_table,
    _excel_styles,
    build_video_docx,
    build_video_excel,
    load_dose_video_records,
)
from .reporting import _write_dose_dashboard, write_video_report
from .storage import write_csv_atomic, write_json_atomic
from .tracking import ANALYSIS_MODE_PRE_CROPPED, DEFAULT_PARAMETERS, OpenCVVideoProcessor


def _summarize_csv_metrics(
    rows: list[dict[str, Any]],
    warmup: int,
    metrics: dict[str, Any],
    qc: dict[str, Any],
) -> dict[str, Any]:
    scored = rows[warmup:]
    top_s = 0.0
    bottom_s = 0.0
    low_top_s = 0.0
    low_bottom_s = 0.0
    low_all_s = 0.0
    for cur, nxt in zip(scored, scored[1:]):
        dt = float(nxt["timestamp_seconds"]) - float(cur["timestamp_seconds"])
        if dt <= 0:
            continue
        zone = cur["zone"]
        if cur["x"] and cur["y"] and zone in ("TOP", "BOTTOM"):
            if zone == "TOP":
                top_s += dt
            else:
                bottom_s += dt
            if cur["speed"] and float(cur["speed"]) < 15.0:
                low_all_s += dt
                if zone == "TOP":
                    low_top_s += dt
                else:
                    low_bottom_s += dt
    valid_obs_s = top_s + bottom_s
    transitions = int(metrics["zone_transitions"]["value"] or 0)
    trans_per_min = (transitions / (valid_obs_s / 60.0)) if valid_obs_s > 0 else 0.0
    detected_frames = sum(1 for r in scored if r["detection_status"] == "DETECTED")
    missing_frames = sum(1 for r in scored if r["detection_status"] == "MISSING")
    lat_val = metrics["latency_to_designated_zone"]["value"]
    if detected_frames == 0:
        lat_status = "INSUFFICIENT_TRACKING"
    elif lat_val is None:
        lat_status = "NO_ENTRY_IN_WINDOW"
    else:
        lat_status = "OBSERVED_ENTRY"
    return {
        "scored_frames": len(scored),
        "detected_frames": detected_frames,
        "missing_frames": missing_frames,
        "top_s": top_s,
        "bottom_s": bottom_s,
        "valid_obs_s": valid_obs_s,
        "low_top_s": low_top_s,
        "low_bottom_s": low_bottom_s,
        "low_all_s": low_all_s,
        "transitions_per_min": trans_per_min,
        "latency_status": lat_status,
    }


def _export_video_artifacts(attempt_dir: Path, export_video_dir: Path, video_meta: dict[str, Any], attempt_rec: dict[str, Any]) -> None:
    export_video_dir.mkdir(parents=True, exist_ok=True)
    mapping = [
        ("tracked_output.mp4", "01_Tracked_Video.mp4"),
        ("spatial_heatmap.png", "02_Spatial_Heatmap.png"),
        ("trajectory.png", "03_Swimming_Trajectory.png"),
        ("velocity_plot.png", "04_Swimming_Speed.png"),
        ("zone_occupancy.png", "05_Zone_Occupancy.png"),
        ("behavior_dashboard.png", "06_Behavior_Dashboard.png"),
        ("trajectory.csv", "07_Frame_Metrics.csv"),
        ("behavior_over_time.png", "10_Behavior_Over_Time.png"),
        ("zone_occupancy_timeline.png", "11_Zone_Occupancy_Timeline.png"),
        ("freezing_events_timeline.png", "12_Freezing_Events_Timeline.png"),
        ("first_zone_entry.png", "13_First_Zone_Entry.png"),
        ("freezing_by_zone.png", "14_Freezing_By_Zone.png"),
        ("normalized_depth_over_time.png", "15_Normalized_Depth_Over_Time.png"),
        ("qc_contact_sheet.png", "16_QC_Contact_Sheet.png"),
        ("quality_summary.md", "17_Quality_Summary.md"),
    ]
    for src_name, dst_name in mapping:
        src = attempt_dir / src_name
        dst = export_video_dir / dst_name
        if src.is_file():
            if dst.exists():
                dst.unlink()
            try:
                os.link(src, dst)
            except OSError:
                shutil.copy2(src, dst)
    write_video_report(export_video_dir / "08_Video_Report.md", video_meta, attempt_rec)


def process_control_group(
    workspace_root: Path,
    *,
    control_folder_name: str = "NTT videos Control Group",
) -> list[dict[str, Any]]:
    """Process all valid cropped videos in the Control group sequentially, reusing completed attempts."""
    workspace = workspace_root.resolve()
    ctrl_src = workspace / control_folder_name
    if not ctrl_src.is_dir():
        raise FileNotFoundError(f"Control group folder missing: {ctrl_src}")

    internal_ctrl = workspace / ".fish_phd_internal" / "Control_Group"
    export_ctrl = workspace / "FISH_PHD_RESULTS" / "Control_Group"
    internal_ctrl.mkdir(parents=True, exist_ok=True)
    export_ctrl.mkdir(parents=True, exist_ok=True)

    state_path = internal_ctrl / "control_state.json"
    existing_state: dict[str, Any] = (
        json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else {"videos": []}
    )
    existing_by_rel = {v["relative_path"]: v for v in existing_state.get("videos", [])}

    video_paths = discover_video_paths(ctrl_src)
    state_videos: list[dict[str, Any]] = []
    next_num = max((int(v["video_id"].split("_")[-1]) for v in existing_state.get("videos", [])), default=0)

    for path in video_paths:
        rel = path.relative_to(ctrl_src).as_posix()
        sha = fingerprint_file(path)
        meta_info = read_video_metadata(path)
        prior = existing_by_rel.get(rel)
        if prior is None:
            next_num += 1
            prior = {
                "video_id": f"Video_{next_num:03d}",
                "relative_path": rel,
                "source_path": str(path.resolve()),
                "fingerprint_sha256": sha,
                "metadata": meta_info,
                "subject_id": None,
                "fish_id": None,
                "tank_id": None,
                "dose_concentration": None,
                "attempts": [],
            }
        else:
            prior["source_path"] = str(path.resolve())
            prior["fingerprint_sha256"] = sha
            prior["metadata"] = meta_info

        vid = prior["video_id"]
        attempt_dir = internal_ctrl / vid / "attempts" / "run_001"
        export_vdir = export_ctrl / vid

        # Check if valid completed attempt already exists for same SHA-256 and PRE_CROPPED_VIDEO
        reused = False
        att_json_path = attempt_dir / "attempt.json"
        meta_json_path = attempt_dir / "run_metadata.json"
        if att_json_path.is_file() and meta_json_path.is_file():
            att_old = json.loads(att_json_path.read_text(encoding="utf-8"))
            rm_old = json.loads(meta_json_path.read_text(encoding="utf-8"))
            if (
                att_old.get("status") == "COMPLETED"
                and att_old.get("input_fingerprint_sha256") == sha
                and rm_old.get("analysis_mode") == ANALYSIS_MODE_PRE_CROPPED
                and (attempt_dir / "tracked_output.mp4").is_file()
                and (attempt_dir / "trajectory.csv").is_file()
            ):
                reused = True
                print(f"[Control {vid}] Reusing existing completed run_001 ({rel})", flush=True)

        if not reused:
            print(f"[Control {vid}] Processing {rel} ...", flush=True)
            attempt_dir.mkdir(parents=True, exist_ok=True)
            params = {
                **DEFAULT_PARAMETERS,
                "analysis_mode": ANALYSIS_MODE_PRE_CROPPED,
                "roi_polygon_px": None,
                "dividing_line_px": None,
                "zone_divider_y_px": None,
                "calibration_status": "BYPASSED_PRE_CROPPED_VIDEO",
            }
            try:
                proc = OpenCVVideoProcessor(
                    progress_callback=lambda cur, tot, _vid=vid: (
                        print(f"  [Control {_vid}] Frame {cur}/{tot}", flush=True)
                        if tot and (cur % max(1, tot // 5) == 0 or cur == tot)
                        else None
                    )
                )
                res = proc.process(path, attempt_dir, params)
                after_sha = fingerprint_file(path)
                if after_sha != sha:
                    raise RuntimeError("Input video modified during processing")
                att_record = {
                    "run_id": "run_001",
                    "group": "Control_Group",
                    "video_id": vid,
                    "input_path": str(path.resolve()),
                    "input_fingerprint_sha256": sha,
                    "processing_parameters": params,
                    "status": "COMPLETED",
                    "quality_control": res["quality_control"],
                    "metrics_summary": res["metrics_summary"],
                    "completed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                }
                write_json_atomic(att_json_path, att_record)
                prior["attempts"] = [att_record]
                _export_video_artifacts(attempt_dir, export_vdir, prior, att_record)
            except Exception as exc:
                fail_rec = {
                    "run_id": "run_001",
                    "group": "Control_Group",
                    "video_id": vid,
                    "input_path": str(path.resolve()),
                    "input_fingerprint_sha256": sha,
                    "status": "FAILED",
                    "error": f"{type(exc).__name__}: {exc}",
                    "quality_control": {"status": "FAIL", "findings": [str(exc)]},
                    "metrics_summary": {},
                    "completed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                }
                write_json_atomic(att_json_path, fail_rec)
                prior["attempts"] = [fail_rec]
                print(f"  [Control {vid}] FAILED: {exc}", flush=True)
        else:
            att_old = json.loads(att_json_path.read_text(encoding="utf-8"))
            prior["attempts"] = [att_old]
            if not (export_vdir / "07_Frame_Metrics.csv").is_file():
                _export_video_artifacts(attempt_dir, export_vdir, prior, att_old)

        state_videos.append(prior)

    write_json_atomic(
        state_path,
        {
            "group": "Control_Group",
            "folder": str(ctrl_src.resolve()),
            "analysis_mode": ANALYSIS_MODE_PRE_CROPPED,
            "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "videos": state_videos,
        },
    )
    return state_videos


def load_control_video_records(internal_root: Path, export_root: Path) -> list[dict[str, Any]]:
    internal_ctrl = internal_root / "Control_Group"
    export_ctrl = export_root / "Control_Group"
    state = json.loads((internal_ctrl / "control_state.json").read_text(encoding="utf-8"))
    records: list[dict[str, Any]] = []
    for v in sorted(state["videos"], key=lambda x: x["video_id"]):
        vid = v["video_id"]
        attempt_dir = internal_ctrl / vid / "attempts" / "run_001"
        att = json.loads((attempt_dir / "attempt.json").read_text(encoding="utf-8"))
        if att.get("status") != "COMPLETED":
            continue
        meta = json.loads((attempt_dir / "run_metadata.json").read_text(encoding="utf-8"))
        qc = json.loads((attempt_dir / "quality_report.json").read_text(encoding="utf-8"))
        metrics = json.loads((attempt_dir / "metrics.json").read_text(encoding="utf-8"))
        ev_file = attempt_dir / "events.json"
        tw_file = attempt_dir / "temporal_windows.json"
        zv_file = attempt_dir / "zone_visits.json"
        qcd_file = attempt_dir / "qc_details.json"
        events = json.loads(ev_file.read_text(encoding="utf-8")) if ev_file.is_file() else None
        temporal_windows = (
            json.loads(tw_file.read_text(encoding="utf-8")).get("temporal_windows")
            if tw_file.is_file()
            else None
        )
        zone_visits = (
            json.loads(zv_file.read_text(encoding="utf-8")).get("zone_visits")
            if zv_file.is_file()
            else None
        )
        qc_details = json.loads(qcd_file.read_text(encoding="utf-8")) if qcd_file.is_file() else None
        csv_path = export_ctrl / vid / "07_Frame_Metrics.csv"
        with csv_path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        warmup = int(qc.get("warmup_frames_excluded", 60))
        extra = _summarize_csv_metrics(rows, warmup, metrics, qc)
        records.append(
            {
                "group_key": "Control_Group",
                "dose_number": 0,
                "dose_label": "Control",
                "video_id": vid,
                "run_id": "run_001",
                "filename": Path(meta["input_path"]).name,
                "input_path": meta["input_path"],
                "sha256": att.get("input_fingerprint_sha256", ""),
                "width": int(meta["frame_width_px"]),
                "height": int(meta["frame_height_px"]),
                "divider_y": int(meta["zone_divider_y_px"]),
                "fps": float(meta["fps"]),
                "decoded_frames": int(meta["decoded_frame_count"]),
                "duration_s": float(rows[-1]["timestamp_seconds"]) if rows else 0.0,
                "warmup_frames": warmup,
                "metrics": metrics,
                "quality": qc,
                "events": events,
                "temporal_windows": temporal_windows,
                "zone_visits": zone_visits,
                "qc_details": qc_details,
                "rows": rows,
                "attempt_dir": attempt_dir,
                "export_dir": export_ctrl / vid,
                **extra,
            }
        )
    return records


def build_control_group_deliverables(internal_root: Path, export_root: Path) -> dict[str, Any]:
    """Generate per-video DOCX/XLSX + Control_Dashboard.png, Control_Summary.xlsx, Control_Research_Report.docx."""
    import cv2
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor
    import openpyxl
    from openpyxl.chart import BarChart, Reference
    from openpyxl.utils import get_column_letter

    records = load_control_video_records(internal_root, export_root)
    export_ctrl = export_root / "Control_Group"

    # 1. Per-video DOCX & XLSX
    for rec in records:
        vdir = rec["export_dir"]
        if not (vdir / "08_Video_Report.docx").is_file():
            build_video_docx(rec, vdir / "08_Video_Report.docx")
        if not (vdir / "09_Video_Metrics.xlsx").is_file():
            build_video_excel(rec, vdir / "09_Video_Metrics.xlsx")

    # 2. Control_Dashboard.png
    dash_rows = [
        {
            "video_id": r["video_id"],
            "tracking_detection_coverage": r["quality"]["detection_coverage"],
            "qc_status": r["quality"]["status"],
        }
        for r in records
    ]
    dash_path = export_ctrl / "Control_Dashboard.png"
    _write_dose_dashboard(dash_path, dash_rows)

    # Also write Control_Summary.csv internally or in Control_Group? Keep internal JSON/CSV clean; write Control_Summary.xlsx
    st = _excel_styles()
    wb = openpyxl.Workbook()

    ws_fr = wb.create_sheet(title="Frame-Level Data References")
    ws_fr.append(["Video ID", "Frame", "Timestamp (s)", "Centroid X (px)", "Centroid Y (px)", "Zone", "Speed (px/s)", "Status", "Movement State", "dt (s)"])
    for ci in range(1, 11):
        c = ws_fr.cell(row=1, column=ci)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.alignment = st["center"]
    total_fr = 1
    for vid in records:
        rows = vid["rows"]
        warmup = vid["warmup_frames"]
        for idx, r in enumerate(rows):
            fn = int(r["frame"])
            ts = float(r["timestamp_seconds"])
            stat = r["detection_status"]
            xv = float(r["x"]) if r["x"] else None
            yv = float(r["y"]) if r["y"] else None
            zn = r["zone"] or "UNKNOWN"
            sp = float(r["speed"]) if r["speed"] else None
            if fn <= warmup:
                dt = 0.0
                ms = "WARMUP"
            else:
                dt = max(0.0, float(rows[idx + 1]["timestamp_seconds"]) - ts) if idx + 1 < len(rows) else 0.0
                ms = "MISSING" if stat != "DETECTED" else ("DETECTED_NO_SPEED" if sp is None else ("LOW_MOVEMENT" if sp < 15.0 else ("HIGH_SPEED" if sp > 100.0 else "MODERATE")))
            ws_fr.append([vid["video_id"], fn, ts, xv, yv, zn, sp, stat, ms, dt])
            total_fr += 1
    ws_fr.freeze_panes = "A2"
    for ci, w in enumerate((12, 11, 14, 14, 14, 11, 13, 13, 18, 12), start=1):
        ws_fr.column_dimensions[get_column_letter(ci)].width = w

    ws_vid = wb.create_sheet(title="Video-by-Video Comparison")
    ws_vid["A1"] = f"Control Group (Pre-Dose Baseline) — {len(records)} Videos (PRE_CROPPED_VIDEO)"
    ws_vid["A1"].font = st["title_font"]
    for ci, h in enumerate(["Metric", *[v["video_id"] for v in records], "Unit", "Validation Status"], start=1):
        c = ws_vid.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.alignment = st["center"]
        c.border = st["border"]

    fr_v = f"'Frame-Level Data References'!$A$2:$A${total_fr}"
    fr_z = f"'Frame-Level Data References'!$F$2:$F${total_fr}"
    fr_s = f"'Frame-Level Data References'!$H$2:$H${total_fr}"
    fr_m = f"'Frame-Level Data References'!$I$2:$I${total_fr}"
    fr_d = f"'Frame-Level Data References'!$J$2:$J${total_fr}"
    cols = [get_column_letter(2 + i) for i in range(len(records))]

    rows_spec = [
        (4, "Latency to Enter Top Zone", "s", "UNVALIDATED_CANDIDATE", [v["metrics"]["latency_to_designated_zone"]["value"] for v in records], "0.000"),
        (5, "Time Spent on Top", "s", "UNVALIDATED_CANDIDATE", [f'=SUMIFS({fr_d},{fr_v},{c}$3,{fr_s},"DETECTED",{fr_z},"TOP")' for c in cols], "0.000"),
        (6, "Time Spent on Bottom", "s", "UNVALIDATED_CANDIDATE", [f'=SUMIFS({fr_d},{fr_v},{c}$3,{fr_s},"DETECTED",{fr_z},"BOTTOM")' for c in cols], "0.000"),
        (7, "Top Occupancy Percentage", "%", "UNVALIDATED_CANDIDATE", [f"=100*{c}5/({c}5+{c}6)" for c in cols], "0.00"),
        (8, "Bottom Occupancy Percentage", "%", "UNVALIDATED_CANDIDATE", [f"=100*{c}6/({c}5+{c}6)" for c in cols], "0.00"),
        (9, "Zone Transitions (Raw 1-frame Switches)", "count", "UNVALIDATED_CANDIDATE (Raw)", [v["metrics"]["zone_transitions"]["value"] for v in records], "0"),
        (10, "Raw Transitions per Valid Minute", "count/min", "UNVALIDATED_CANDIDATE (Raw)", [f"={c}9/(({c}5+{c}6)/60)" for c in cols], "0.00"),
        (11, "Low-Movement Bouts (>=0.5s, <15px/s)", "s", "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY", [v["metrics"]["low_movement_total_duration"]["value"] for v in records], "0.000"),
        (12, "Low-Movement TOP (<15px/s intervals)", "s", "PROVISIONAL_UNVALIDATED", [f'=SUMIFS({fr_d},{fr_v},{c}$3,{fr_s},"DETECTED",{fr_z},"TOP",{fr_m},"LOW_MOVEMENT")' for c in cols], "0.000"),
        (13, "Low-Movement BOTTOM (<15px/s intervals)", "s", "PROVISIONAL_UNVALIDATED", [f'=SUMIFS({fr_d},{fr_v},{c}$3,{fr_s},"DETECTED",{fr_z},"BOTTOM",{fr_m},"LOW_MOVEMENT")' for c in cols], "0.000"),
        (14, "Mean Swimming Speed", "px/s", "UNVALIDATED_CANDIDATE", [v["metrics"]["mean_swimming_speed"]["value"] for v in records], "0.00"),
        (15, "Median Swimming Speed", "px/s", "UNVALIDATED_CANDIDATE", [v["metrics"]["median_swimming_speed"]["value"] for v in records], "0.00"),
        (16, "Total Tracked Distance", "px", "UNVALIDATED_CANDIDATE", [v["metrics"]["total_tracked_distance"]["value"] for v in records], "#,##0.00"),
        (17, "Tracking Coverage (%)", "%", "SOFTWARE_QC_METRIC", [f'=100*COUNTIFS({fr_v},{c}$3,{fr_s},"DETECTED")/(COUNTIFS({fr_v},{c}$3,{fr_s},"DETECTED")+COUNTIFS({fr_v},{c}$3,{fr_s},"MISSING"))' for c in cols], "0.00"),
        (18, "Invalid Detections (Scored Frames)", "frames", "SOFTWARE_QC_METRIC", [f'=COUNTIFS({fr_v},{c}$3,{fr_s},"MISSING")' for c in cols], "0"),
        (19, "Reliable Zone Transitions (Hysteresis+Dwell)", "count", "UNVALIDATED_CANDIDATE (v2.0)", [v["events"]["zone_visit_summary"]["reliable_transitions"] if v.get("events") else "NOT AVAILABLE" for v in records], "0"),
        (20, "First Genuine TOP Crossing (B->T) (s)", "s", "UNVALIDATED_CANDIDATE (v2.0)", [v["events"]["first_entries"]["first_bottom_to_top_crossing"]["timestamp_s"] if (v.get("events") and v["events"]["first_entries"]["first_bottom_to_top_crossing"]["timestamp_s"] is not None) else ("NOT AVAILABLE" if not v.get("events") else v["events"]["first_entries"]["first_bottom_to_top_crossing"]["status"]) for v in records], "0.000"),
        (21, "Qualifying Freezing Proxy Bouts", "count", "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY", [v["events"]["freezing_summary"]["bout_count"] if v.get("events") else "NOT AVAILABLE" for v in records], "0"),
        (22, "Max Tracking Gap (s)", "s", "SOFTWARE_QC_METRIC (v2.0)", [v["qc_details"]["max_tracking_gap_s"] if v.get("qc_details") else "NOT AVAILABLE" for v in records], "0.000"),
    ]
    for r_i, lbl, unit, vstat, vals, fmt in rows_spec:
        ws_vid.cell(row=r_i, column=1, value=lbl).font = st["bold_font"]
        ws_vid.cell(row=r_i, column=1).border = st["border"]
        for i, val in enumerate(vals):
            c = ws_vid.cell(row=r_i, column=2 + i, value=val)
            c.font = st["body_font"]
            c.border = st["border"]
            c.number_format = fmt
        ws_vid.cell(row=r_i, column=2 + len(records), value=unit).border = st["border"]
        ws_vid.cell(row=r_i, column=3 + len(records), value=vstat).border = st["border"]
    for ci, w in enumerate([40] + [14] * len(records) + [14, 34], start=1):
        ws_vid.column_dimensions[get_column_letter(ci)].width = w

    ws_sum = wb.active
    ws_sum.title = "Control Summary"
    ws_sum["A1"] = f"Control Group Descriptive Summary (n={len(records)} Videos; Biological N Unconfirmed)"
    ws_sum["A1"].font = st["title_font"]
    for ci, h in enumerate(["Metric", "Mean", "Median", "Min", "Max", "Unit", "Validation Status"], start=1):
        c = ws_sum.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    last_vcol = get_column_letter(1 + len(records))
    ucol = get_column_letter(2 + len(records))
    scol = get_column_letter(3 + len(records))
    for offset, src_r in enumerate(range(4, 23)):
        r = 4 + offset
        rng_ref = f"'Video-by-Video Comparison'!B{src_r}:{last_vcol}{src_r}"
        ws_sum.cell(row=r, column=1, value=f"='Video-by-Video Comparison'!A{src_r}").border = st["border"]
        if src_r >= 19:
            n_req = len(records)
            ws_sum.cell(row=r, column=2, value=f'=IF(COUNT({rng_ref})<{n_req},"NOT AVAILABLE",AVERAGE({rng_ref}))').border = st["border"]
            ws_sum.cell(row=r, column=3, value=f'=IF(COUNT({rng_ref})<{n_req},"NOT AVAILABLE",MEDIAN({rng_ref}))').border = st["border"]
            ws_sum.cell(row=r, column=4, value=f'=IF(COUNT({rng_ref})<{n_req},"NOT AVAILABLE",MIN({rng_ref}))').border = st["border"]
            ws_sum.cell(row=r, column=5, value=f'=IF(COUNT({rng_ref})<{n_req},"NOT AVAILABLE",MAX({rng_ref}))').border = st["border"]
        else:
            ws_sum.cell(row=r, column=2, value=f"=AVERAGE({rng_ref})").border = st["border"]
            ws_sum.cell(row=r, column=3, value=f"=MEDIAN({rng_ref})").border = st["border"]
            ws_sum.cell(row=r, column=4, value=f"=MIN({rng_ref})").border = st["border"]
            ws_sum.cell(row=r, column=5, value=f"=MAX({rng_ref})").border = st["border"]
        ws_sum.cell(row=r, column=6, value=f"='Video-by-Video Comparison'!{ucol}{src_r}").border = st["border"]
        ws_sum.cell(row=r, column=7, value=f"='Video-by-Video Comparison'!{scol}{src_r}").border = st["border"]
        for ci in range(2, 6):
            ws_sum.cell(row=r, column=ci).number_format = "0.00"
    for ci, w in enumerate((40, 14, 14, 14, 14, 14, 34), start=1):
        ws_sum.column_dimensions[get_column_letter(ci)].width = w

    ws_ch = wb.create_sheet(title="Editable Comparison Charts")
    ws_ch["A1"] = "Control Group Editable Charts"
    ws_ch["A1"].font = st["title_font"]
    cats = Reference(ws_vid, min_col=2, max_col=1 + len(records), min_row=3)
    for title, y_lbl, r1, r2, anc in (
        ("Top vs Bottom Occupancy (%)", "%", 7, 8, "A3"),
        ("Time Spent in Each Zone (s)", "s", 5, 6, "J3"),
        ("Mean Swimming Speed (px/s)", "px/s", 14, 14, "A19"),
        ("Low-Movement Duration (<15 px/s) TOP vs BOTTOM", "s", 12, 13, "J19"),
        ("Tracking Coverage (%)", "%", 17, 17, "A35"),
    ):
        ch = BarChart()
        ch.title = title
        ch.y_axis.title = y_lbl
        ch.add_data(Reference(ws_vid, min_col=1, max_col=1 + len(records), min_row=r1, max_row=r2), from_rows=True, titles_from_data=True)
        ch.set_categories(cats)
        ch.width = 15
        ch.height = 7.5
        ws_ch.add_chart(ch, anc)

    ws_mq = wb.create_sheet(title="Methods and QC")
    ws_mq["A1"] = "Control Group Methods & Quality Control"
    ws_mq["A1"].font = st["title_font"]
    for ci, h in enumerate(["Video ID", "Filename", "Resolution", "Divider Y", "FPS", "QC Status", "Findings"], start=1):
        c = ws_mq.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    for idx, v in enumerate(records, start=4):
        for ci, val in enumerate(
            [v["video_id"], v["filename"], f"{v['width']}x{v['height']}", v["divider_y"], round(v["fps"], 4), v["quality"]["status"], "; ".join(v["quality"]["findings"]) or "None"],
            start=1,
        ):
            c = ws_mq.cell(row=idx, column=ci, value=val)
            c.border = st["border"]
            c.alignment = st["wrap"]
    for ci, w in enumerate((12, 20, 14, 12, 12, 12, 65), start=1):
        ws_mq.column_dimensions[get_column_letter(ci)].width = w

    wb._sheets = [ws_sum, ws_vid, ws_ch, ws_fr, ws_mq]
    p_xlsx = export_ctrl / "Control_Summary.xlsx"
    wb.save(p_xlsx)

    # 3. Control_Research_Report.docx
    doc = docx.Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)
    for sec in doc.sections:
        sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Inches(0.75)

    tp = doc.add_paragraph()
    tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tr = tp.add_run("\n\nAutomated Fish Behavioral Analysis — Pre-Dose Control Group")
    tr.bold = True
    tr.font.size = Pt(22)
    tr.font.color.rgb = RGBColor(31, 78, 120)
    mp = doc.add_paragraph()
    mp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    mp.add_run(
        f"Pre-Cropped Novel Tank Test (NTT) Behavioral Analysis\n"
        f"Scope: Control Group ({len(records)} Videos) | Mode: PRE_CROPPED_VIDEO (Y = height // 2)\n"
        f"Date: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} | fish-phd 0.1.0 | Python {platform.python_version()} | OpenCV {cv2.__version__}\n"
        "Scientific Guardrail: Exploratory Descriptive Summaries Only — Biological Sample Independence Unestablished"
    )
    doc.add_page_break()

    doc.add_heading("1. Group Overview & Video Inventory", level=1)
    doc.add_paragraph(
        f"This report presents descriptive tracking outcomes across all {len(records)} manually cropped Control videos "
        "in NTT videos Control Group/. Because subject_id, fish_id, and tank_id metadata are absent, the 9 videos are not "
        "assumed to represent 9 independent biological fish."
    )
    _add_doc_table(
        doc,
        ["Video ID", "Filename", "Resolution", "Div Y", "FPS", "Frames", "Dur (s)", "QC Status", "SHA-256 (12)"],
        [[v["video_id"], v["filename"], f"{v['width']}x{v['height']}", v["divider_y"], f"{v['fps']:.4f}", v["decoded_frames"], f"{v['duration_s']:.2f}", f"{v['quality']['status']} ({v['quality']['detection_coverage']*100:.1f}%)", v["sha256"][:12]] for v in records],
        [0.7, 1.15, 0.78, 0.55, 0.6, 0.55, 0.65, 1.1, 0.8],
    )

    doc.add_heading("2. Methodology, Zone Division & Metric Equations", level=1)
    doc.add_paragraph(
        f"Python {platform.python_version()} and OpenCV {cv2.__version__} (MOG2 background subtraction, 7x7 Gaussian blur, "
        "5x5 morphology, largest contour >= 150 px^2 centroid). Entire cropped frames are used with divider_y = height // 2 "
        "(TOP: y < divider_y, BOTTOM: y >= divider_y, UNKNOWN: undetected/warmup frames excluded from occupancy denominators). "
        "Speed and distance use strictly consecutive valid frames without gap bridging."
    )

    doc.add_heading("3. Control Group Video-Wise Measurements", level=1)
    _add_doc_table(
        doc,
        ["Video", "Cov%", "Obs Top(s)", "Cross B->T(s)", "Top%", "Bot%", "Raw Tr/m", "Rel Trans", "LowMov(s)", "Speed(px/s)", "Dist(px)"],
        [[
            v["video_id"],
            f"{v['quality']['detection_coverage']*100:.1f}",
            f"{v['metrics']['latency_to_designated_zone']['value']:.2f}" if v["metrics"]["latency_to_designated_zone"]["value"] is not None else "No entry",
            f"{v['events']['first_entries']['first_bottom_to_top_crossing']['timestamp_s']:.2f}" if (v.get("events") and v["events"]["first_entries"]["first_bottom_to_top_crossing"]["timestamp_s"] is not None) else ("NOT AVAILABLE" if not v.get("events") else str(v["events"]["first_entries"]["first_bottom_to_top_crossing"]["status"])),
            f"{v['metrics']['zone_occupancy']['value'].get('TOP', 0.0)*100:.1f}",
            f"{v['metrics']['zone_occupancy']['value'].get('BOTTOM', 0.0)*100:.1f}",
            f"{v['transitions_per_min']:.2f}",
            str(v["events"]["zone_visit_summary"]["reliable_transitions"]) if v.get("events") else "NOT AVAILABLE",
            f"{v['low_all_s']:.2f}",
            f"{v['metrics']['mean_swimming_speed']['value']:.1f}",
            f"{v['metrics']['total_tracked_distance']['value']:.0f}",
        ] for v in records],
        [0.65, 0.50, 0.60, 0.72, 0.50, 0.50, 0.60, 0.65, 0.65, 0.73, 0.70],
    )

    doc.add_heading("4. Heatmaps, Trajectories, Occupancy & Speed Figures", level=1)
    fig_n = 1
    for v in records:
        doc.add_heading(f"4.{v['video_id'][-1]} {v['video_id']} ({v['filename']})", level=2)
        for fn, cap in (
            ("02_Spatial_Heatmap.png", f"Control {v['video_id']} spatial heatmap ({v['width']}x{v['height']} px, divider Y={v['divider_y']} px)."),
            ("03_Swimming_Trajectory.png", f"Control {v['video_id']} 2D swimming trajectory (px)."),
            ("04_Swimming_Speed.png", f"Control {v['video_id']} swimming speed (px/s) over time (s)."),
            ("05_Zone_Occupancy.png", f"Control {v['video_id']} TOP vs BOTTOM frame counts."),
        ):
            _add_doc_fig(doc, v["export_dir"] / fn, fig_n, cap, 5.1)
            fig_n += 1

    doc.add_heading("5. Quality Control, Within-Group Summary & Limitations", level=1)
    _add_doc_fig(doc, dash_path, fig_n, "Control group tracking detection coverage overview.", 5.5)
    _add_doc_table(
        doc,
        ["Video", "QC", "Coverage", "Missing", "Gaps", ">5000px/s", "Jumps", "Multi-Cand", "Findings"],
        [[v["video_id"], v["quality"]["status"], f"{v['quality']['detection_coverage']*100:.2f}%", str(v["missing_frames"]), str(v["quality"]["invalid_tracking_interval_count"]), str(v["quality"]["implausible_speed_interval_count"]), str(v["quality"]["sudden_jump_interval_count"]), str(v["quality"]["multi_candidate_frame_count"]), "; ".join(v["quality"]["findings"]) or "None"] for v in records],
        [0.65, 0.55, 0.65, 0.55, 0.45, 0.65, 0.45, 0.65, 2.4],
    )
    bot_vals = [v["metrics"]["zone_occupancy"]["value"].get("BOTTOM", 0.0) * 100.0 for v in records]
    spd_vals = [v["metrics"]["mean_swimming_speed"]["value"] for v in records]
    doc.add_paragraph(
        f"Descriptive Summary (Control, n={len(records)} videos): BOTTOM occupancy ranged from {min(bot_vals):.2f}% to {max(bot_vals):.2f}% "
        f"(mean {statistics.fmean(bot_vals):.2f}%, median {statistics.median(bot_vals):.2f}%). Mean swimming speed ranged from "
        f"{min(spd_vals):.2f} to {max(spd_vals):.2f} px/s (mean {statistics.fmean(spd_vals):.2f} px/s). All metrics remain uncalibrated "
        "pixel-space UNVALIDATED_CANDIDATE proxies without ground-truth tracking validation or biological replicate identifiers."
    )

    doc.add_heading("6. Verified References", level=1)
    for ref in (
        "Bradski, G. (2000). The OpenCV Library. Dr. Dobb's Journal of Software Tools.",
        "Cachat, J., et al. (2010). Measuring behavioral and endocrine responses to novelty stress in adult zebrafish. Nature Protocols, 5(11), 1786–1799.",
        "Zivkovic, Z. (2004). Improved adaptive Gaussian mixture model for background subtraction. ICPR, 2, 28–31.",
        "Zivkovic, Z., & van der Heijden, F. (2006). Efficient adaptive density estimation per image pixel for the task of background subtraction. Pattern Recognition Letters, 27(7), 773–780.",
    ):
        doc.add_paragraph(ref, style="List Bullet")

    p_docx = export_ctrl / "Control_Research_Report.docx"
    doc.save(p_docx)
    return {"records": records, "xlsx": p_xlsx, "docx": p_docx, "dashboard": dash_path}
