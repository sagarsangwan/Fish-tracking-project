"""Dose-level Excel workbook and DOCX/PDF research report builders."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


def _load_dose1_video_records(
    internal_dose_dir: Path,
    export_dose_dir: Path,
    *,
    run_id: str = "run_002",
) -> list[dict[str, Any]]:
    videos: list[dict[str, Any]] = []
    for video_id in ("Video_001", "Video_002", "Video_003", "Video_004"):
        attempt_dir = internal_dose_dir / video_id / "attempts" / run_id
        csv_path = export_dose_dir / video_id / "07_Frame_Metrics.csv"
        meta = json.loads((attempt_dir / "run_metadata.json").read_text(encoding="utf-8"))
        qc = json.loads((attempt_dir / "quality_report.json").read_text(encoding="utf-8"))
        metrics = json.loads((attempt_dir / "metrics.json").read_text(encoding="utf-8"))
        with csv_path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))

        warmup = int(qc.get("warmup_frames_excluded", 60))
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

        videos.append(
            {
                "video_id": video_id,
                "filename": Path(meta["input_path"]).name,
                "input_path": meta["input_path"],
                "sha256": json.loads((attempt_dir / "attempt.json").read_text(encoding="utf-8")).get(
                    "input_fingerprint_sha256"
                ),
                "width": int(meta["frame_width_px"]),
                "height": int(meta["frame_height_px"]),
                "divider_y": int(meta["zone_divider_y_px"]),
                "fps": float(meta["fps"]),
                "decoded_frames": int(meta["decoded_frame_count"]),
                "duration_s": float(rows[-1]["timestamp_seconds"]) if rows else 0.0,
                "warmup_frames": warmup,
                "scored_frames": len(scored),
                "detected_frames": sum(1 for r in scored if r["detection_status"] == "DETECTED"),
                "missing_frames": sum(1 for r in scored if r["detection_status"] == "MISSING"),
                "top_s": top_s,
                "bottom_s": bottom_s,
                "low_top_s": low_top_s,
                "low_bottom_s": low_bottom_s,
                "low_all_s": low_all_s,
                "metrics": metrics,
                "quality": qc,
                "rows": rows,
                "export_dir": export_dose_dir / video_id,
            }
        )
    return videos


def build_dose1_excel_workbook(
    internal_dose_dir: Path,
    export_dose_dir: Path,
    output_path: Path,
    *,
    run_id: str = "run_002",
) -> Path:
    """Build FISH_PHD_RESULTS/Dose_1/Dose_1_Behavioral_Metrics.xlsx with 5 worksheets."""
    import openpyxl
    from openpyxl.chart import BarChart, Reference
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    videos = _load_dose1_video_records(internal_dose_dir, export_dose_dir, run_id=run_id)
    wb = openpyxl.Workbook()

    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    sub_fill = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
    warn_fill = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=11, bold=True)
    body_font = Font(name="Calibri", size=10)
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # ------------------------------------------------------------------
    # SHEET 3 FIRST (so we know exact row count for formulas on Sheet 2)
    # ------------------------------------------------------------------
    ws_frames = wb.create_sheet(title="FRAME-LEVEL DATA")
    frame_headers = [
        "Video ID",
        "Frame number",
        "Timestamp (s)",
        "Centroid X (px)",
        "Centroid Y (px)",
        "Zone",
        "Speed (px/s)",
        "Detection valid/invalid",
        "Movement state",
        "Interval dt (s)",
    ]
    ws_frames.append(frame_headers)
    for col_idx in range(1, len(frame_headers) + 1):
        c = ws_frames.cell(row=1, column=col_idx)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    total_frame_rows = 1
    for vid in videos:
        rows = vid["rows"]
        warmup = vid["warmup_frames"]
        vid_id = vid["video_id"]
        for idx, row in enumerate(rows):
            frame_num = int(row["frame"])
            ts = float(row["timestamp_seconds"])
            status = row["detection_status"]
            x_val = float(row["x"]) if row["x"] else None
            y_val = float(row["y"]) if row["y"] else None
            zone = row["zone"] or "UNKNOWN"
            speed_val = float(row["speed"]) if row["speed"] else None

            if frame_num <= warmup:
                det_valid = "WARMUP"
                move_state = "WARMUP"
                dt_val = 0.0
            else:
                det_valid = "VALID" if status == "DETECTED" else "INVALID"
                if status != "DETECTED":
                    move_state = "MISSING"
                elif speed_val is None:
                    move_state = "DETECTED_NO_SPEED"
                elif speed_val < 15.0:
                    move_state = "LOW_MOVEMENT"
                elif speed_val > 100.0:
                    move_state = "HIGH_SPEED"
                else:
                    move_state = "MODERATE"
                if idx + 1 < len(rows):
                    dt_val = max(0.0, float(rows[idx + 1]["timestamp_seconds"]) - ts)
                else:
                    dt_val = 0.0

            ws_frames.append(
                [
                    vid_id,
                    frame_num,
                    ts,
                    x_val,
                    y_val,
                    zone,
                    speed_val,
                    det_valid,
                    move_state,
                    dt_val,
                ]
            )
            total_frame_rows += 1

    ws_frames.freeze_panes = "A2"
    for col_idx, width in enumerate((12, 13, 15, 15, 15, 11, 14, 21, 20, 14), start=1):
        ws_frames.column_dimensions[get_column_letter(col_idx)].width = width

    # ------------------------------------------------------------------
    # SHEET 2 — PER-VIDEO METRICS (with formulas referencing Sheet 3)
    # ------------------------------------------------------------------
    ws_metrics = wb.create_sheet(title="PER-VIDEO METRICS")
    ws_metrics["A1"] = "Dose 1 Cropped-Video Behavioral Metrics (PRE_CROPPED_VIDEO, Y = height // 2)"
    ws_metrics["A1"].font = Font(name="Calibri", size=13, bold=True)
    ws_metrics["A2"] = (
        "All values are derived from FISH_PHD_RESULTS/Dose_1/Video_001..004/07_Frame_Metrics.csv "
        "and FRAME-LEVEL DATA. Missing detections (UNKNOWN) are excluded from occupancy denominators."
    )
    ws_metrics["A2"].font = Font(name="Calibri", size=10, italic=True)

    m_headers = ["Metric", "Video_001", "Video_002", "Video_003", "Video_004", "Unit", "Validation Status"]
    for col_idx, h in enumerate(m_headers, start=1):
        c = ws_metrics.cell(row=4, column=col_idx, value=h)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border

    # Row map in PER-VIDEO METRICS:
    # 5: Latency to Enter Top Zone
    # 6: Time Spent on Top
    # 7: Time Spent on Bottom
    # 8: Top Occupancy Percentage
    # 9: Bottom Occupancy Percentage
    # 10: Zone Transitions
    # 11: Freezing Zone
    # 12: Low-Movement Duration (Qualifying Bouts >= 0.5 s)
    # 13: Low-Movement Duration — TOP Zone (speed < 15 px/s, all intervals)
    # 14: Low-Movement Duration — BOTTOM Zone (speed < 15 px/s, all intervals)
    # 15: Mean Swimming Speed
    # 16: Total Tracked Distance
    # 17: Tracking Coverage
    # 18: Median Swimming Speed
    # 19: Spatial Exploration
    # 20: High-Speed Bouts
    # 21: High-Speed Total Duration
    # 22: Invalid Detection Count (Scored Frames)
    # 23: Invalid Tracking Gap Intervals
    # 24: Implausible Speed Jumps (> 5000 px/s)
    # 25: Sudden Centroid Jumps (> 40% frame diagonal)
    # 26: Multi-Candidate Contour Frames

    fr_end = total_frame_rows
    fr_vid = f"'FRAME-LEVEL DATA'!$A$2:$A${fr_end}"
    fr_det = f"'FRAME-LEVEL DATA'!$H$2:$H${fr_end}"
    fr_zone = f"'FRAME-LEVEL DATA'!$F$2:$F${fr_end}"
    fr_move = f"'FRAME-LEVEL DATA'!$I$2:$I${fr_end}"
    fr_dt = f"'FRAME-LEVEL DATA'!$J$2:$J${fr_end}"

    metric_specs = [
        (5, "Latency to Enter Top Zone", "s", "UNVALIDATED_CANDIDATE",
         [v["metrics"]["latency_to_designated_zone"]["value"] for v in videos], "0.000"),
        (6, "Time Spent on Top", "s", "UNVALIDATED_CANDIDATE",
         [f"=SUMIFS({fr_dt},{fr_vid},B$4,{fr_det},\"VALID\",{fr_zone},\"TOP\")",
          f"=SUMIFS({fr_dt},{fr_vid},C$4,{fr_det},\"VALID\",{fr_zone},\"TOP\")",
          f"=SUMIFS({fr_dt},{fr_vid},D$4,{fr_det},\"VALID\",{fr_zone},\"TOP\")",
          f"=SUMIFS({fr_dt},{fr_vid},E$4,{fr_det},\"VALID\",{fr_zone},\"TOP\")"], "0.000"),
        (7, "Time Spent on Bottom", "s", "UNVALIDATED_CANDIDATE",
         [f"=SUMIFS({fr_dt},{fr_vid},B$4,{fr_det},\"VALID\",{fr_zone},\"BOTTOM\")",
          f"=SUMIFS({fr_dt},{fr_vid},C$4,{fr_det},\"VALID\",{fr_zone},\"BOTTOM\")",
          f"=SUMIFS({fr_dt},{fr_vid},D$4,{fr_det},\"VALID\",{fr_zone},\"BOTTOM\")",
          f"=SUMIFS({fr_dt},{fr_vid},E$4,{fr_det},\"VALID\",{fr_zone},\"BOTTOM\")"], "0.000"),
        (8, "Top Occupancy Percentage", "%", "UNVALIDATED_CANDIDATE",
         [f"=100*{col}6/({col}6+{col}7)" for col in ("B", "C", "D", "E")], "0.00"),
        (9, "Bottom Occupancy Percentage", "%", "UNVALIDATED_CANDIDATE",
         [f"=100*{col}7/({col}6+{col}7)" for col in ("B", "C", "D", "E")], "0.00"),
        (10, "Zone Transitions", "count", "UNVALIDATED_CANDIDATE",
         [v["metrics"]["zone_transitions"]["value"] for v in videos], "0"),
        (11, "Freezing Zone", "definition pending", "NOT_ESTABLISHED_UNVALIDATED",
         ["Definition unconfirmed (see TOP/BOTTOM low-movement rows)"] * 4, "@"),
        (12, "Low-Movement Duration", "s", "UNVALIDATED_CANDIDATE (bouts >= 0.5 s, speed < 15 px/s)",
         [v["metrics"]["low_movement_total_duration"]["value"] for v in videos], "0.000"),
        (13, "Low-Movement Duration — TOP Zone (speed < 15 px/s)", "s", "PROVISIONAL_UNVALIDATED (all <15 px/s intervals)",
         [f"=SUMIFS({fr_dt},{fr_vid},{col}$4,{fr_det},\"VALID\",{fr_zone},\"TOP\",{fr_move},\"LOW_MOVEMENT\")"
          for col in ("B", "C", "D", "E")], "0.000"),
        (14, "Low-Movement Duration — BOTTOM Zone (speed < 15 px/s)", "s", "PROVISIONAL_UNVALIDATED (all <15 px/s intervals)",
         [f"=SUMIFS({fr_dt},{fr_vid},{col}$4,{fr_det},\"VALID\",{fr_zone},\"BOTTOM\",{fr_move},\"LOW_MOVEMENT\")"
          for col in ("B", "C", "D", "E")], "0.000"),
        (15, "Mean Swimming Speed", "px/s", "UNVALIDATED_CANDIDATE",
         [v["metrics"]["mean_swimming_speed"]["value"] for v in videos], "0.00"),
        (16, "Total Tracked Distance", "px", "UNVALIDATED_CANDIDATE",
         [v["metrics"]["total_tracked_distance"]["value"] for v in videos], "#,##0.00"),
        (17, "Tracking Coverage", "proportion", "SOFTWARE_QC_METRIC",
         [f"=COUNTIFS({fr_vid},{col}$4,{fr_det},\"VALID\")/(COUNTIFS({fr_vid},{col}$4,{fr_det},\"VALID\")+COUNTIFS({fr_vid},{col}$4,{fr_det},\"INVALID\"))"
          for col in ("B", "C", "D", "E")], "0.0000"),
        (18, "Median Swimming Speed", "px/s", "UNVALIDATED_CANDIDATE",
         [v["metrics"]["median_swimming_speed"]["value"] for v in videos], "0.00"),
        (19, "Spatial Exploration (10x10 grid)", "proportion", "UNVALIDATED_CANDIDATE",
         [v["metrics"]["spatial_exploration"]["value"] for v in videos], "0.00"),
        (20, "High-Speed Bouts (speed > 100 px/s, >= 0.5 s)", "count", "UNVALIDATED_CANDIDATE",
         [v["metrics"]["high_speed_bouts"]["value"] for v in videos], "0"),
        (21, "High-Speed Total Duration", "s", "UNVALIDATED_CANDIDATE",
         [v["metrics"]["high_speed_total_duration"]["value"] for v in videos], "0.000"),
        (22, "Invalid / Missing Detections (Scored Frames)", "frames", "SOFTWARE_QC_METRIC",
         [f"=COUNTIFS({fr_vid},{col}$4,{fr_det},\"INVALID\")" for col in ("B", "C", "D", "E")], "0"),
        (23, "Invalid Tracking Gap Intervals", "count", "SOFTWARE_QC_METRIC",
         [v["quality"]["invalid_tracking_interval_count"] for v in videos], "0"),
        (24, "Implausible Speed Jumps (> 5000 px/s)", "count", "SOFTWARE_QC_METRIC",
         [v["quality"]["implausible_speed_interval_count"] for v in videos], "0"),
        (25, "Sudden Centroid Jumps (> 40% frame diagonal)", "count", "SOFTWARE_QC_METRIC",
         [v["quality"]["sudden_jump_interval_count"] for v in videos], "0"),
        (26, "Multi-Candidate Contour Frames", "frames", "SOFTWARE_QC_METRIC",
         [v["quality"]["multi_candidate_frame_count"] for v in videos], "0"),
    ]

    for row_idx, label, unit, val_status, values, num_fmt in metric_specs:
        c0 = ws_metrics.cell(row=row_idx, column=1, value=label)
        c0.font = bold_font if row_idx in (5, 6, 7, 8, 9, 10, 11, 12, 15, 16, 17) else body_font
        c0.border = border
        for idx, val in enumerate(values, start=2):
            cell = ws_metrics.cell(row=row_idx, column=idx, value=val)
            cell.font = body_font
            cell.border = border
            cell.number_format = num_fmt
            if row_idx == 11:
                cell.fill = warn_fill
                cell.alignment = Alignment(wrap_text=True, vertical="center")
        cu = ws_metrics.cell(row=row_idx, column=6, value=unit)
        cu.font = body_font
        cu.border = border
        cv_cell = ws_metrics.cell(row=row_idx, column=7, value=val_status)
        cv_cell.font = body_font
        cv_cell.border = border

    # Descriptive Dose 1 Summary sub-table on Sheet 2 (rows 29+)
    ws_metrics["A28"] = "Dose 1 Descriptive Summary Across Recordings (Non-Independent Video Summaries)"
    ws_metrics["A28"].font = Font(name="Calibri", size=12, bold=True)
    sum_headers = ["Metric", "Mean (n=4)", "Median (n=4)", "Min", "Max", "Unit", "Note"]
    for col_idx, h in enumerate(sum_headers, start=1):
        c = ws_metrics.cell(row=29, column=col_idx, value=h)
        c.fill = sub_fill
        c.font = bold_font
        c.border = border
    for offset, src_row in enumerate((5, 6, 7, 8, 9, 10, 12, 13, 14, 15, 16, 17)):
        r = 30 + offset
        ws_metrics.cell(row=r, column=1, value=f"=A{src_row}").border = border
        ws_metrics.cell(row=r, column=2, value=f"=AVERAGE(B{src_row}:E{src_row})").border = border
        ws_metrics.cell(row=r, column=3, value=f"=MEDIAN(B{src_row}:E{src_row})").border = border
        ws_metrics.cell(row=r, column=4, value=f"=MIN(B{src_row}:E{src_row})").border = border
        ws_metrics.cell(row=r, column=5, value=f"=MAX(B{src_row}:E{src_row})").border = border
        ws_metrics.cell(row=r, column=6, value=f"=F{src_row}").border = border
        ws_metrics.cell(row=r, column=7, value="Descriptive video summary only; n=4 videos is not biological N").border = border
        for c_i in range(2, 6):
            ws_metrics.cell(row=r, column=c_i).number_format = "0.00"

    for col_idx, width in enumerate((48, 16, 16, 16, 16, 18, 46), start=1):
        ws_metrics.column_dimensions[get_column_letter(col_idx)].width = width

    # ------------------------------------------------------------------
    # SHEET 1 — ORIGINAL FORMAT (active first sheet)
    # ------------------------------------------------------------------
    ws_orig = wb.active
    ws_orig.title = "ORIGINAL FORMAT"
    ws_orig["A1"] = "NOVEL TANK TEST (NTT) — BEHAVIORAL RECORDING SHEET (DOSE 1)"
    ws_orig["A1"].font = Font(name="Calibri", size=14, bold=True)
    ws_orig["A2"] = (
        "Reference PDF headings preserved. CONTROL is retained strictly as a template reference label "
        "from the supplied sheet and NOT as a confirmed experimental group assignment for Dose 1."
    )
    ws_orig["A2"].font = Font(name="Calibri", size=10, italic=True)
    ws_orig["A2"].fill = warn_fill

    orig_headers = [
        "PARAMETER (REFERENCE SHEET)",
        "CONTROL (Template Reference Label Only)",
        "Dose 1 — Video_001",
        "Dose 1 — Video_002",
        "Dose 1 — Video_003",
        "Dose 1 — Video_004",
        "Dose 1 Mean (n=4)",
        "Unit & Clarification",
    ]
    for col_idx, h in enumerate(orig_headers, start=1):
        c = ws_orig.cell(row=4, column=col_idx, value=h)
        c.fill = header_fill
        c.font = header_font
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = border

    orig_rows = [
        (
            "1. LATENCY TO ENTER TOP ZONE",
            "Not measured in this Dose 1 run",
            "='PER-VIDEO METRICS'!B5",
            "='PER-VIDEO METRICS'!C5",
            "='PER-VIDEO METRICS'!D5",
            "='PER-VIDEO METRICS'!E5",
            "=AVERAGE(C5:F5)",
            "seconds (first valid TOP detection after 60-frame warmup)",
        ),
        (
            "2. TIME SPENT ON TOP (IN SEC.)",
            "Not measured in this Dose 1 run",
            "='PER-VIDEO METRICS'!B6",
            "='PER-VIDEO METRICS'!C6",
            "='PER-VIDEO METRICS'!D6",
            "='PER-VIDEO METRICS'!E6",
            "=AVERAGE(C6:F6)",
            "seconds (valid TOP-zone timestamp duration; UNKNOWN excluded)",
        ),
        (
            "3. FREEZING ZONE",
            "Not measured in this Dose 1 run",
            "Unconfirmed definition (TOP low-mov: "
            "&TEXT('PER-VIDEO METRICS'!B13,\"0.00\")&\"s / BOT: \"&TEXT('PER-VIDEO METRICS'!B14,\"0.00\")&\"s)\"",
            "Unconfirmed definition (TOP low-mov: "
            "&TEXT('PER-VIDEO METRICS'!C13,\"0.00\")&\"s / BOT: \"&TEXT('PER-VIDEO METRICS'!C14,\"0.00\")&\"s)\"",
            "Unconfirmed definition (TOP low-mov: "
            "&TEXT('PER-VIDEO METRICS'!D13,\"0.00\")&\"s / BOT: \"&TEXT('PER-VIDEO METRICS'!D14,\"0.00\")&\"s)\"",
            "Unconfirmed definition (TOP low-mov: "
            "&TEXT('PER-VIDEO METRICS'!E13,\"0.00\")&\"s / BOT: \"&TEXT('PER-VIDEO METRICS'!E14,\"0.00\")&\"s)\"",
            "See Sheet 2 rows 11–14",
            "FREEZING ZONE definition unconfirmed; provisional low-movement (<15 px/s) split by TOP/BOTTOM shown",
        ),
    ]
    # Fix string concatenation formulas for row 7
    for idx_v, col_let in enumerate(("B", "C", "D", "E"), start=2):
        orig_rows[2] = (
            orig_rows[2][0],
            orig_rows[2][1],
            *(
                f'="Unconfirmed (TOP <15px/s: "&TEXT(\'PER-VIDEO METRICS\'!{c}13,"0.00")&"s | BOT <15px/s: "&TEXT(\'PER-VIDEO METRICS\'!{c}14,"0.00")&"s)"'
                for c in ("B", "C", "D", "E")
            ),
            orig_rows[2][6],
            orig_rows[2][7],
        )

    for r_offset, row_vals in enumerate(orig_rows):
        r = 5 + r_offset
        for c_idx, val in enumerate(row_vals, start=1):
            cell = ws_orig.cell(row=r, column=c_idx, value=val)
            cell.font = bold_font if c_idx == 1 else body_font
            cell.border = border
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            if c_idx in (3, 4, 5, 6, 7) and r in (5, 6):
                cell.number_format = "0.000"
            if r == 7:
                cell.fill = warn_fill

    ws_orig["A9"] = "Dose 1 Input Traceability"
    ws_orig["A9"].font = Font(name="Calibri", size=12, bold=True)
    for col_idx, h in enumerate(
        ["Video ID", "Cropped Filename", "Resolution (px)", "Divider Y (px)", "FPS", "Duration (s)", "QC Status", "Source SHA-256 (prefix)"],
        start=1,
    ):
        c = ws_orig.cell(row=10, column=col_idx, value=h)
        c.fill = sub_fill
        c.font = bold_font
        c.border = border
    for i, vid in enumerate(videos):
        r = 11 + i
        vals = [
            vid["video_id"],
            vid["filename"],
            f"{vid['width']} x {vid['height']}",
            vid["divider_y"],
            round(vid["fps"], 4),
            round(vid["duration_s"], 2),
            vid["quality"]["status"],
            (vid["sha256"] or "")[:16],
        ]
        for c_idx, val in enumerate(vals, start=1):
            c = ws_orig.cell(row=r, column=c_idx, value=val)
            c.font = body_font
            c.border = border

    for col_idx, width in enumerate((32, 28, 26, 26, 26, 26, 20, 44), start=1):
        ws_orig.column_dimensions[get_column_letter(col_idx)].width = width

    # ------------------------------------------------------------------
    # SHEET 4 — CHARTS
    # ------------------------------------------------------------------
    ws_charts = wb.create_sheet(title="CHARTS")
    ws_charts["A1"] = "Dose 1 Editable Behavioral & Quality Control Charts"
    ws_charts["A1"].font = Font(name="Calibri", size=13, bold=True)

    cats = Reference(ws_metrics, min_col=2, max_col=5, min_row=4)

    def _add_bar_chart(title: str, y_title: str, min_row: int, max_row: int, anchor: str) -> None:
        chart = BarChart()
        chart.type = "col"
        chart.style = 10
        chart.title = title
        chart.y_axis.title = y_title
        chart.x_axis.title = "Dose 1 Video"
        data = Reference(ws_metrics, min_col=1, max_col=5, min_row=min_row, max_row=max_row)
        chart.add_data(data, from_rows=True, titles_from_data=True)
        chart.set_categories(cats)
        chart.width = 14
        chart.height = 8
        ws_charts.add_chart(chart, anchor)

    _add_bar_chart("Top vs Bottom Zone Occupancy (%)", "Occupancy (%)", 8, 9, "A3")
    _add_bar_chart("Time Spent in Each Zone (s)", "Time (s)", 6, 7, "J3")
    _add_bar_chart("Mean Swimming Speed (px/s)", "Speed (px/s)", 15, 15, "A20")
    _add_bar_chart("Provisional Low-Movement Duration (<15 px/s) by Zone", "Duration (s)", 13, 14, "J20")
    _add_bar_chart("Tracking Detection Coverage (Proportion)", "Coverage (0-1)", 17, 17, "A37")

    # ------------------------------------------------------------------
    # SHEET 5 — METHODS AND LIMITATIONS
    # ------------------------------------------------------------------
    ws_methods = wb.create_sheet(title="METHODS AND LIMITATIONS")
    ws_methods["A1"] = "Methods, Definitions, Validation Status, and Scientific Limitations (Dose 1)"
    ws_methods["A1"].font = Font(name="Calibri", size=13, bold=True)
    for col_idx, h in enumerate(["Topic", "Details"], start=1):
        c = ws_methods.cell(row=3, column=col_idx, value=h)
        c.fill = header_fill
        c.font = header_font
        c.border = border

    methods_rows = [
        ("Video Preprocessing",
         "Videos in 1st dose NTT Videos/ were manually cropped by the researcher to the water-filled tank area "
         "(resolutions: 700x360, 678x352, 688x364, 690x370). Original uncropped files (.trashed-*) were ignored and preserved untouched."),
        ("Cropped-Frame Assumption",
         "analysis_mode = PRE_CROPPED_VIDEO treats the entire cropped frame width x height as the analysis ROI and completely bypasses prior full-frame calibration polygons and perspective transforms."),
        ("Zone Division Formula",
         "divider_y = frame_height // 2 (Video_001: 180 px, Video_002: 176 px, Video_003: 182 px, Video_004: 185 px). "
         "TOP if centroid_y < divider_y; BOTTOM if centroid_y >= divider_y; UNKNOWN when fish is undetected or in warmup."),
        ("Fish Detection Algorithm",
         "OpenCV MOG2 background subtraction (history=500, varThreshold=50, detectShadows=False), 7x7 Gaussian blur, "
         "5x5 elliptical morphological opening (1x) and closing (2x), largest contour >= 150 px^2, moment centroid (m10/m00, m01/m00). Warmup excluded: first 60 frames."),
        ("Metric Formulas & Units",
         "Latency to TOP: first valid TOP-zone timestamp (s). Zone Occupancy: sum(valid dt in zone) / sum(valid dt in TOP or BOTTOM). "
         "Speed: Euclidean displacement between consecutive valid frames divided by dt (px/s); gaps are never bridged. Distance: sum of valid consecutive step distances (px)."),
        ("Freezing Zone Clarification",
         "The biological definition of 'FREEZING ZONE' from the reference recording sheet is not confirmed. "
         "Do not equate low-speed pixel intervals with biological freezing without construct validation. Provisional low-movement (< 15.0 px/s) durations are reported separately for TOP and BOTTOM."),
        ("Quality Control Limitations",
         "All 4 Dose 1 videos carry QC status REVIEW: Video_001 (75.11% coverage, 290 gap intervals, 6 sudden jumps > 314.9 px, 12 implausible speeds, 468 multi-candidate frames), "
         "Video_002 (99.10% coverage, 5 implausible speeds, 506 multi-candidate frames), Video_003 (83.50% coverage, 4 implausible speeds), Video_004 (99.11% coverage, 2 implausible speeds, 1038 multi-candidate frames)."),
        ("Validation & Scientific Guardrails",
         "Tracking Coverage, Invalid Detections, Jumps, and Multi-Candidate Counts are SOFTWARE_QC_METRICs. "
         "All behavioral metrics (Latency, Zone Occupancy, Speed, Distance, Low-Movement) are UNVALIDATED_CANDIDATE proxies. "
         "Experimental design is UNKNOWN; no biological replicates (subject_id, fish_id, tank_id) or spatial cm/px scale are confirmed. Do not treat Dose 1 as Control or infer treatment effects."),
    ]
    for idx, (topic, details) in enumerate(methods_rows, start=4):
        c1 = ws_methods.cell(row=idx, column=1, value=topic)
        c2 = ws_methods.cell(row=idx, column=2, value=details)
        c1.font = bold_font
        c2.font = body_font
        c1.border = border
        c2.border = border
        c1.alignment = Alignment(vertical="top", wrap_text=True)
        c2.alignment = Alignment(vertical="top", wrap_text=True)
        ws_methods.row_dimensions[idx].height = 48

    ws_methods.column_dimensions["A"].width = 30
    ws_methods.column_dimensions["B"].width = 110

    wb._sheets = [ws_orig, ws_metrics, ws_frames, ws_charts, ws_methods]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path


def _add_styled_table(
    doc: Any,
    headers: list[str],
    rows: list[list[Any]],
    *,
    col_widths_inches: list[float] | None = None,
) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Table Grid"
    table.autofit = False

    for c_idx, header in enumerate(headers):
        cell = table.rows[0].cells[c_idx]
        shading = OxmlElement("w:shd")
        shading.set(qn("w:fill"), "1F4E78")
        cell._tc.get_or_add_tcPr().append(shading)
        p = cell.paragraphs[0]
        run = p.add_run(str(header))
        run.bold = True
        run.font.name = "Calibri"
        run.font.size = Pt(9.5)
        run.font.color.rgb = RGBColor(255, 255, 255)
        if col_widths_inches and c_idx < len(col_widths_inches):
            cell.width = Inches(col_widths_inches[c_idx])

    for r_idx, row in enumerate(rows, start=1):
        for c_idx, val in enumerate(row):
            cell = table.rows[r_idx].cells[c_idx]
            if r_idx % 2 == 0:
                shading = OxmlElement("w:shd")
                shading.set(qn("w:fill"), "F2F5FA")
                cell._tc.get_or_add_tcPr().append(shading)
            p = cell.paragraphs[0]
            run = p.add_run(str(val))
            run.font.name = "Calibri"
            run.font.size = Pt(9)
            if col_widths_inches and c_idx < len(col_widths_inches):
                cell.width = Inches(col_widths_inches[c_idx])


def _add_figure(
    doc: Any,
    image_path: Path,
    *,
    fig_num: int,
    caption: str,
    width_inches: float = 6.1,
) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt

    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.add_run().add_picture(str(image_path), width=Inches(width_inches))

    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_num = p_cap.add_run(f"Figure {fig_num}. ")
    r_num.bold = True
    r_num.font.name = "Calibri"
    r_num.font.size = Pt(9.5)
    r_txt = p_cap.add_run(caption)
    r_txt.italic = True
    r_txt.font.name = "Calibri"
    r_txt.font.size = Pt(9.5)


def build_dose1_research_report(
    internal_dose_dir: Path,
    export_dose_dir: Path,
    output_docx_path: Path,
    *,
    run_id: str = "run_002",
) -> Path:
    """Create FISH_PHD_RESULTS/Dose_1/Dose_1_Research_Report.docx with embedded figures & tables."""
    import datetime
    import platform
    import statistics
    import tempfile

    import cv2
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    videos = _load_dose1_video_records(internal_dose_dir, export_dose_dir, run_id=run_id)
    doc = docx.Document()

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)

    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.8)
        section.right_margin = Inches(0.8)

    # Cover Page
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_r = title_p.add_run("\n\nAutomated Fish Behavioral Analysis — Dose 1")
    title_r.bold = True
    title_r.font.name = "Calibri"
    title_r.font.size = Pt(22)
    title_r.font.color.rgb = RGBColor(31, 78, 120)

    sub_p = doc.add_paragraph()
    sub_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub_r = sub_p.add_run(
        "Cropped-Frame Novel Tank Test (NTT) Computer-Vision Tracking & Exploratory Descriptive Report\n"
    )
    sub_r.italic = True
    sub_r.font.size = Pt(12)

    meta_p = doc.add_paragraph()
    meta_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta_p.add_run(
        f"Experimental Scope: Dose 1 Only (Video_001 – Video_004)\n"
        f"Analysis Mode: PRE_CROPPED_VIDEO (Fixed 50/50 Horizontal Divider at Y = height // 2)\n"
        f"Processing Run ID: {run_id}\n"
        f"Report Date: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
        f"Software: fish-phd 0.1.0 | Python {platform.python_version()} | OpenCV {cv2.__version__}\n"
        f"Scientific Status: Exploratory / Candidate Behavioral Proxies Only (Not Independently Validated)"
    )

    doc.add_page_break()

    # Table of Contents Field (updated automatically when opened/exported in Word)
    toc_h = doc.add_heading("Table of Contents", level=1)
    toc_p = doc.add_paragraph()
    run_toc = toc_p.add_run()
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = 'TOC \\o "1-3" \\h \\z \\u'
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run_toc._r.append(fld_begin)
    run_toc._r.append(instr)
    run_toc._r.append(fld_sep)
    run_toc._r.append(fld_end)
    doc.add_paragraph(
        "(Note: Table of Contents updates automatically in Microsoft Word or LibreOffice Writer.)"
    ).runs[0].italic = True

    doc.add_page_break()

    # 1. Introduction and Analysis Objective
    doc.add_heading("1. Introduction and Analysis Objective", level=1)
    doc.add_paragraph(
        "This report documents automated computer-vision behavioral tracking for Dose 1 of the Novel Tank Test (NTT) "
        "zebrafish experiment using newly cropped video recordings confined to the water-filled tank volume. "
        "Previous legacy full-frame automatic tank calibration results were archived outside the public deliverables folder "
        "and superseded by PRE_CROPPED_VIDEO mode. Because each video frame now contains only the tank water region, "
        "the full cropped frame serves directly as the region of interest (ROI) with a fixed geometric vertical division at "
        "half the video height (Y = height // 2). This report presents descriptive, exploratory measurements strictly for "
        "the four Dose 1 recordings without comparison to Dose 2 or Dose 3 and without inferential hypothesis testing."
    )

    # 2. Experimental Video Inventory
    doc.add_heading("2. Experimental Video Inventory", level=1)
    doc.add_paragraph(
        "Table 1 summarizes the four verified cropped Dose 1 input recordings. Metadata fields for subject_id, fish_id, "
        "tank_id, and dose_concentration were not supplied and are recorded as null."
    )
    inv_rows = [
        [
            v["video_id"],
            v["filename"],
            f"{v['width']} x {v['height']}",
            f"{v['divider_y']}",
            f"{v['fps']:.4f}",
            f"{v['decoded_frames']}",
            f"{v['duration_s']:.2f}",
            f"{v['quality']['status']} ({v['quality']['detection_coverage']*100:.2f}%)",
            (v["sha256"] or "")[:12],
        ]
        for v in videos
    ]
    doc.add_paragraph("Table 1. Dose 1 cropped video inventory, dimensions, timing, and QC status.").runs[0].bold = True
    _add_styled_table(
        doc,
        ["Video ID", "Cropped Filename", "Resolution (px)", "Divider Y (px)", "FPS", "Frames", "Duration (s)", "QC Status (Coverage)", "SHA-256 (12)"],
        inv_rows,
        col_widths_inches=[0.75, 1.35, 0.8, 0.6, 0.6, 0.55, 0.65, 1.0, 0.7],
    )

    # 3. Software and Tools Used
    doc.add_heading("3. Software and Tools Used", level=1)
    doc.add_paragraph(
        f"Processing and reporting were executed in Python {platform.python_version()} ({platform.platform()}) using the "
        f"fish-phd 0.1.0 pipeline, OpenCV {cv2.__version__} for video decoding, MOG2 background subtraction, morphological "
        "filtering, contour moment extraction, and annotated MP4 rendering; NumPy and Matplotlib for trajectory, heatmap, "
        "speed, and occupancy plotting; OpenPyXL for multi-sheet Excel deliverables; and python-docx for report generation."
    )

    # 4. Detection and Tracking Methodology
    doc.add_heading("4. Detection and Tracking Methodology", level=1)
    doc.add_paragraph(
        "Each video was processed sequentially from frame 1 without spatial resizing. Per-frame timestamps use OpenCV's "
        "container presentation timestamp (CAP_PROP_POS_MSEC / 1000) whenever strictly monotonic, falling back to "
        "prior_timestamp + 1 / average_fps otherwise. Frames 1–60 were excluded as background-model warmup (status: WARMUP). "
        "Each frame was converted to grayscale, smoothed with a 7x7 Gaussian blur, and segmented with MOG2 "
        "(history=500, varThreshold=50.0, detectShadows=False). Foreground masks underwent elliptical 5x5 morphological "
        "opening (1 iteration) and closing (2 iterations). External contours with area >= 150 px^2 were retained, and the "
        "largest eligible contour's moments (m10/m00, m01/m00) defined the centroid (x, y). Frames with no eligible contour "
        "were marked MISSING and assigned zone = UNKNOWN."
    )

    # 5. Mathematical Definitions of Behavioral Metrics
    doc.add_heading("5. Mathematical Definitions of Behavioral Metrics", level=1)
    metric_def_rows = [
        ["Latency to Enter Top Zone", "s", "Timestamp of first valid TOP-zone detection after warmup exclusion."],
        ["Time Spent on Top / Bottom", "s", "Sum of valid timestamp intervals dt = t_{i+1} - t_i where frame i is DETECTED in TOP or BOTTOM."],
        ["Top / Bottom Occupancy (%)", "%", "100 * Time_Zone / (Time_TOP + Time_BOTTOM). UNKNOWN/MISSING frames are excluded from denominator."],
        ["Total Tracked Distance", "px", "Sum of Euclidean displacements sqrt((x_i-x_{i-1})^2 + (y_i-y_{i-1})^2) across strictly adjacent valid frames."],
        ["Mean Swimming Speed", "px/s", "Total Tracked Distance divided by summed valid adjacent-frame elapsed time (gap-aware, never bridged)."],
        ["Median Swimming Speed", "px/s", "Median of adjacent-valid-frame speeds sqrt(dx^2 + dy^2) / dt."],
        ["Zone Transitions", "count", "Count of adjacent valid frames where zone changes between TOP and BOTTOM."],
        ["Spatial Exploration", "proportion", "Fraction of 10x10 equal image-grid cells visited by at least one valid centroid."],
        ["Low-Movement Duration (Provisional)", "s", "Qualifying bouts >= 0.5 s with speed < 15.0 px/s; plus separate TOP/BOTTOM sums of all < 15.0 px/s intervals."],
        ["Tracking Detection Coverage", "proportion", "Detected scored frames divided by total scored frames (total_frames - 60 warmup frames)."],
    ]
    doc.add_paragraph("Table 2. Mathematical definitions, units, and gap-handling rules for Dose 1 metrics.").runs[0].bold = True
    _add_styled_table(
        doc,
        ["Metric", "Unit", "Operational Definition"],
        metric_def_rows,
        col_widths_inches=[2.0, 0.85, 4.05],
    )

    # 6. Cropped-Frame Upper/Lower Zone Methodology + Representative Frame
    doc.add_heading("6. Cropped-Frame Upper/Lower Zone Methodology", level=1)
    doc.add_paragraph(
        "Under PRE_CROPPED_VIDEO mode, every video's height and width are read directly from its stream header, "
        "and the horizontal zone boundary is fixed at divider_y = height // 2 (Video_001: 180 px, Video_002: 176 px, "
        "Video_003: 182 px, Video_004: 185 px). Centroids with y < divider_y are labeled TOP; centroids with y >= divider_y "
        "are labeled BOTTOM; undetected frames are labeled UNKNOWN. The half-height divider is a geometric rule, not evidence "
        "that the fish was correctly detected."
    )

    fig_counter = 1
    with tempfile.TemporaryDirectory() as tmp_frames:
        sample_path = Path(tmp_frames) / "rep_frame_v2.png"
        cap = cv2.VideoCapture(str(export_dose_dir / "Video_002" / "01_Tracked_Video.mp4"))
        cap.set(cv2.CAP_PROP_POS_FRAMES, 250)
        ok, rep_frame = cap.read()
        cap.release()
        if ok and rep_frame is not None:
            cv2.imwrite(str(sample_path), rep_frame)
            _add_figure(
                doc,
                sample_path,
                fig_num=fig_counter,
                caption=(
                    "Representative annotated cropped frame (Video_002, frame 251, 678 x 352 px) showing the green "
                    "horizontal divider at Y = 176 px separating TOP ZONE (above) and BOTTOM ZONE (below), the red "
                    "recent trajectory trail, and the green tracked centroid marker on the fish."
                ),
                width_inches=5.4,
            )
            fig_counter += 1

        # 7-11. Per-Video Results & Embedded Real Figures
        doc.add_heading("7. Per-Video Results and Embedded Figures", level=1)
        for v in videos:
            vid = v["video_id"]
            m = v["metrics"]
            q = v["quality"]
            doc.add_heading(f"7.{vid[-1]} {vid} ({v['filename']})", level=2)
            doc.add_paragraph(
                f"Resolution: {v['width']} x {v['height']} px (divider Y = {v['divider_y']} px) | "
                f"FPS: {v['fps']:.4f} | Scored Frames: {v['scored_frames']} (Detected: {v['detected_frames']}, "
                f"Missing: {v['missing_frames']}, Coverage: {q['detection_coverage']*100:.2f}%) | "
                f"TOP Occupancy: {m['zone_occupancy']['value']['TOP']*100:.2f}% ({v['top_s']:.2f} s) | "
                f"BOTTOM Occupancy: {m['zone_occupancy']['value']['BOTTOM']*100:.2f}% ({v['bottom_s']:.2f} s) | "
                f"Mean Speed: {m['mean_swimming_speed']['value']:.2f} px/s | "
                f"Total Distance: {m['total_tracked_distance']['value']:.2f} px | QC Status: {q['status']}."
            )
            vdir = v["export_dir"]
            for fname, desc in (
                ("02_Spatial_Heatmap.png", f"2D spatial detection density heatmap for {vid} ({v['width']}x{v['height']} px, divider Y={v['divider_y']} px; color bar = valid frame count)."),
                ("03_Swimming_Trajectory.png", f"Reconstructed 2D swimming trajectory for {vid} in cropped pixel coordinates (px) with divider at Y={v['divider_y']} px."),
                ("04_Swimming_Speed.png", f"Gap-aware instantaneous swimming speed (px/s) over video time (s) for {vid}."),
                ("05_Zone_Occupancy.png", f"Valid detected frame counts in TOP vs BOTTOM zones for {vid} (UNKNOWN excluded)."),
                ("06_Behavior_Dashboard.png", f"Consolidated four-panel behavioral summary dashboard for {vid} (trajectory, vertical depth vs time, speed, zone counts)."),
            ):
                _add_figure(doc, vdir / fname, fig_num=fig_counter, caption=desc, width_inches=5.6)
                fig_counter += 1

    # 8. Consolidated Behavioral Metrics Tables
    doc.add_heading("8. Consolidated Dose 1 Behavioral Metrics Tables", level=1)
    doc.add_paragraph(
        "Table 3 reports per-video descriptive measurements extracted directly from 07_Frame_Metrics.csv. "
        "All behavioral metrics carry validation status UNVALIDATED_CANDIDATE; QC metrics carry SOFTWARE_QC_METRIC."
    )
    t3_rows = [
        ["Latency to Enter Top Zone", *[f"{v['metrics']['latency_to_designated_zone']['value']:.3f}" for v in videos], "s", "UNVALIDATED_CANDIDATE"],
        ["Time Spent on Top", *[f"{v['top_s']:.2f}" for v in videos], "s", "UNVALIDATED_CANDIDATE"],
        ["Time Spent on Bottom", *[f"{v['bottom_s']:.2f}" for v in videos], "s", "UNVALIDATED_CANDIDATE"],
        ["Top Occupancy Percentage", *[f"{v['metrics']['zone_occupancy']['value']['TOP']*100:.2f}" for v in videos], "%", "UNVALIDATED_CANDIDATE"],
        ["Bottom Occupancy Percentage", *[f"{v['metrics']['zone_occupancy']['value']['BOTTOM']*100:.2f}" for v in videos], "%", "UNVALIDATED_CANDIDATE"],
        ["Zone Transitions", *[f"{v['metrics']['zone_transitions']['value']}" for v in videos], "count", "UNVALIDATED_CANDIDATE"],
        ["Low-Movement Bouts (>=0.5 s, <15 px/s)", *[f"{v['metrics']['low_movement_total_duration']['value']:.2f}" for v in videos], "s", "UNVALIDATED_CANDIDATE"],
        ["Low-Movement TOP (<15 px/s intervals)", *[f"{v['low_top_s']:.2f}" for v in videos], "s", "PROVISIONAL_UNVALIDATED"],
        ["Low-Movement BOTTOM (<15 px/s intervals)", *[f"{v['low_bottom_s']:.2f}" for v in videos], "s", "PROVISIONAL_UNVALIDATED"],
        ["Mean Swimming Speed", *[f"{v['metrics']['mean_swimming_speed']['value']:.2f}" for v in videos], "px/s", "UNVALIDATED_CANDIDATE"],
        ["Median Swimming Speed", *[f"{v['metrics']['median_swimming_speed']['value']:.2f}" for v in videos], "px/s", "UNVALIDATED_CANDIDATE"],
        ["Total Tracked Distance", *[f"{v['metrics']['total_tracked_distance']['value']:.2f}" for v in videos], "px", "UNVALIDATED_CANDIDATE"],
        ["Tracking Coverage", *[f"{v['quality']['detection_coverage']*100:.2f}" for v in videos], "%", "SOFTWARE_QC_METRIC"],
    ]
    doc.add_paragraph("Table 3. Per-video behavioral and QC measurements for Dose 1 (Video_001–Video_004).").runs[0].bold = True
    _add_styled_table(
        doc,
        ["Metric", "Video_001", "Video_002", "Video_003", "Video_004", "Unit", "Validation Status"],
        t3_rows,
        col_widths_inches=[2.1, 0.72, 0.72, 0.72, 0.72, 0.55, 1.47],
    )

    # Dose 1 descriptive summary table
    def _desc_row(name: str, vals: list[float], unit: str) -> list[str]:
        return [
            name,
            f"{statistics.fmean(vals):.2f}",
            f"{statistics.median(vals):.2f}",
            f"{min(vals):.2f}",
            f"{max(vals):.2f}",
            unit,
        ]

    t4_rows = [
        _desc_row("Latency to Enter Top Zone", [v["metrics"]["latency_to_designated_zone"]["value"] for v in videos], "s"),
        _desc_row("Time Spent on Top", [v["top_s"] for v in videos], "s"),
        _desc_row("Time Spent on Bottom", [v["bottom_s"] for v in videos], "s"),
        _desc_row("Top Occupancy (%)", [v["metrics"]["zone_occupancy"]["value"]["TOP"] * 100.0 for v in videos], "%"),
        _desc_row("Bottom Occupancy (%)", [v["metrics"]["zone_occupancy"]["value"]["BOTTOM"] * 100.0 for v in videos], "%"),
        _desc_row("Mean Swimming Speed", [v["metrics"]["mean_swimming_speed"]["value"] for v in videos], "px/s"),
        _desc_row("Total Tracked Distance", [v["metrics"]["total_tracked_distance"]["value"] for v in videos], "px"),
        _desc_row("Tracking Coverage (%)", [v["quality"]["detection_coverage"] * 100.0 for v in videos], "%"),
    ]
    doc.add_paragraph("\nTable 4. Dose 1 descriptive video-level summary (n=4 recordings; biological independence not established).").runs[0].bold = True
    _add_styled_table(
        doc,
        ["Metric", "Mean", "Median", "Minimum", "Maximum", "Unit"],
        t4_rows,
        col_widths_inches=[2.3, 0.9, 0.9, 0.9, 0.9, 0.7],
    )

    # 9. Data-Quality Assessment
    doc.add_heading("9. Data-Quality Assessment", level=1)
    doc.add_paragraph(
        "All four Dose 1 videos completed processing without runtime crashes, and all four carry QC status REVIEW "
        "requiring researcher inspection. Video_002 (99.10% coverage) and Video_004 (99.11% coverage) achieved high "
        "detection coverage with 5 and 2 implausible-speed intervals respectively, though Video_004 had 1,038 frames with "
        "multiple competing contours. Video_003 (83.50% coverage, 1,520 missing scored frames) and Video_001 (75.11% "
        "coverage, 2,226 missing scored frames, 290 gap intervals, 12 implausible speeds, 6 sudden jumps > 314.9 px) "
        "showed substantial tracking gaps and left-edge artifact clusters visible on Video_001's heatmap."
    )
    qc_rows = [
        [
            v["video_id"],
            v["quality"]["status"],
            f"{v['quality']['detection_coverage']*100:.2f}%",
            str(v["missing_frames"]),
            str(v["quality"]["invalid_tracking_interval_count"]),
            str(v["quality"]["implausible_speed_interval_count"]),
            str(v["quality"]["sudden_jump_interval_count"]),
            str(v["quality"]["multi_candidate_frame_count"]),
            "; ".join(v["quality"]["findings"]) or "None",
        ]
        for v in videos
    ]
    doc.add_paragraph("Table 5. Dose 1 per-video automated tracking quality control (QC) summary.").runs[0].bold = True
    _add_styled_table(
        doc,
        ["Video", "QC", "Coverage", "Missing", "Gaps", ">5000px/s", "Jumps", "Multi-Cand", "QC Findings"],
        qc_rows,
        col_widths_inches=[0.65, 0.55, 0.65, 0.55, 0.45, 0.65, 0.48, 0.65, 2.37],
    )
    _add_figure(
        doc,
        export_dose_dir / "Dose_1_Dashboard.png",
        fig_num=fig_counter,
        caption="Dose 1 tracking-QC and detection coverage overview across Video_001–Video_004.",
        width_inches=5.6,
    )

    # 10. Dose 1 Descriptive Findings
    doc.add_heading("10. Dose 1 Descriptive Findings", level=1)
    doc.add_paragraph(
        "Across the four Dose 1 recordings, valid detections spent a majority of observed time in the lower half of the "
        "cropped tank: BOTTOM occupancy ranged from 58.22% (Video_004) to 80.79% (Video_003), with a video-level mean "
        "of 66.95% (TOP mean: 33.05%). Latency to first detected TOP-zone presence after the 60-frame warmup ranged from "
        "2.00 s (Video_003) to 5.60 s (Video_002). Mean swimming speed ranged from 168.63 px/s (Video_003) to 256.48 px/s "
        "(Video_002). No comparison to Dose 2, Dose 3, or a confirmed Control group is made here."
    )

    # 11. Scientific Limitations
    doc.add_heading("11. Scientific Limitations", level=1)
    for item in (
        "Unvalidated Tracking Accuracy: MOG2 centroid tracking has not yet been benchmarked against human frame-by-frame annotations on these videos; Video_001 and Video_003 show 24.89% and 16.50% missing scored frames respectively, and Video_004 shows 1,038 multi-candidate frames.",
        "Missing Experimental Metadata: subject_id, fish_id, tank_id, and dose_concentration are null, and experimental_design is UNKNOWN; the four videos cannot be assumed to be independent biological replicates.",
        "Pixel-Space Units: No physical calibration scale (cm/px) was supplied; distances (px) and speeds (px/s) are in uncalibrated image coordinates and crop sizes vary slightly across videos (widths 678–700 px, heights 352–370 px).",
        "Unconfirmed Freezing Zone Definition: The reference recording sheet's 'FREEZING ZONE' label lacks an established operational definition; provisional low-movement (< 15 px/s) durations are reported separately rather than claiming biological freezing.",
        "No Control or Treatment Claims: Dose 1 is not treated as a confirmed Control group, and no stress diagnosis or treatment effect is claimed.",
    ):
        doc.add_paragraph(item, style="List Bullet")

    # 12. Conclusions for Dose 1 Only
    doc.add_heading("12. Conclusions (Dose 1 Only)", level=1)
    doc.add_paragraph(
        "All four cropped Dose 1 videos were successfully processed under PRE_CROPPED_VIDEO mode with consistent half-height "
        "zone geometry (Y = height // 2), eliminating the earlier full-frame calibration mismatch. Descriptive outputs show "
        "higher BOTTOM-zone than TOP-zone occupancy across all four recordings (58.22%–80.79%), but Video_001 and Video_003 "
        "require visual inspection for missed detections and left-wall/jump artifacts before any biological conclusions are drawn. "
        "Recommended next steps: (1) inspect 01_Tracked_Video.mp4 for Video_001 and Video_003, (2) supply confirmed subject/tank/dose "
        "metadata and physical tank dimensions (cm) for metric scaling, and (3) confirm the operational definition of 'FREEZING ZONE'."
    )

    # 13. References
    doc.add_heading("13. References", level=1)
    for ref in (
        "Bradski, G. (2000). The OpenCV Library. Dr. Dobb's Journal of Software Tools.",
        "Cachat, J., Stewart, A., Grossman, L., Gaikwad, S., Kadri, F., Chung, K. M., Wu, N., Wong, K., Roy, S., Suciu, C., Goodspeed, J., Elegante, M., Bartels, B., Elkhayat, S., Tien, D., Tan, J., Denmark, A., Gilder, T., Kyzar, E., Dileo, J., Frank, K., Chang, K., Utterback, E., Hart, P., & Kalueff, A. V. (2010). Measuring behavioral and endocrine responses to novelty stress in adult zebrafish. Nature Protocols, 5(11), 1786–1799.",
        "Zivkovic, Z. (2004). Improved adaptive Gaussian mixture model for background subtraction. Proceedings of the 17th International Conference on Pattern Recognition (ICPR), 2, 28–31.",
        "Zivkovic, Z., & van der Heijden, F. (2006). Efficient adaptive density estimation per image pixel for the task of background subtraction. Pattern Recognition Letters, 27(7), 773–780.",
    ):
        doc.add_paragraph(ref, style="List Bullet")

    output_docx_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(output_docx_path)
    return output_docx_path

