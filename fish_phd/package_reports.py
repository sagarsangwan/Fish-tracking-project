"""DOCX and XLSX deliverable builders (no PDF) for per-video, per-dose, and 3-dose outputs."""

from __future__ import annotations

import csv
import datetime
import json
import os
from pathlib import Path
import platform
import statistics
import tempfile
from typing import Any


def _find_latest_cropped_attempt(internal_dose_dir: Path, video_id: str) -> Path | None:
    attempts_dir = internal_dose_dir / video_id / "attempts"
    if not attempts_dir.is_dir():
        return None
    candidates = sorted(attempts_dir.glob("run_*"), reverse=True)
    for run_dir in candidates:
        att_file = run_dir / "attempt.json"
        meta_file = run_dir / "run_metadata.json"
        if not att_file.is_file() or not meta_file.is_file():
            continue
        att = json.loads(att_file.read_text(encoding="utf-8"))
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        if att.get("status") == "COMPLETED" and meta.get("analysis_mode") == "PRE_CROPPED_VIDEO":
            return run_dir
    return None


def load_dose_video_records(
    internal_root: Path,
    export_root: Path,
    dose_number: int,
) -> list[dict[str, Any]]:
    internal_dose_dir = internal_root / f"Dose_{dose_number}"
    export_dose_dir = export_root / f"Dose_{dose_number}"
    records: list[dict[str, Any]] = []
    for vid_idx in range(1, 5):
        video_id = f"Video_{vid_idx:03d}"
        attempt_dir = _find_latest_cropped_attempt(internal_dose_dir, video_id)
        if attempt_dir is None:
            continue
        csv_path = export_dose_dir / video_id / "07_Frame_Metrics.csv"
        if not csv_path.is_file():
            csv_path = attempt_dir / "trajectory.csv"
        if not csv_path.is_file():
            continue

        att = json.loads((attempt_dir / "attempt.json").read_text(encoding="utf-8"))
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

        records.append(
            {
                "dose_number": dose_number,
                "dose_label": f"Dose {dose_number}",
                "video_id": video_id,
                "run_id": att.get("run_id", attempt_dir.name),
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
                "events": events,
                "temporal_windows": temporal_windows,
                "zone_visits": zone_visits,
                "qc_details": qc_details,
                "rows": rows,
                "attempt_dir": attempt_dir,
                "export_dir": export_dose_dir / video_id,
            }
        )
    return records


def _excel_styles():
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    thin = Side(style="thin", color="BFBFBF")
    return {
        "header_fill": PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid"),
        "sub_fill": PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid"),
        "warn_fill": PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid"),
        "header_font": Font(name="Calibri", size=11, bold=True, color="FFFFFF"),
        "title_font": Font(name="Calibri", size=13, bold=True),
        "bold_font": Font(name="Calibri", size=10.5, bold=True),
        "body_font": Font(name="Calibri", size=10),
        "italic_font": Font(name="Calibri", size=10, italic=True),
        "border": Border(left=thin, right=thin, top=thin, bottom=thin),
        "center": Alignment(horizontal="center", vertical="center", wrap_text=True),
        "wrap": Alignment(vertical="center", wrap_text=True),
    }


def build_video_excel(video: dict[str, Any], output_path: Path) -> Path:
    """Create 09_Video_Metrics.xlsx with 4 sheets: BEHAVIORAL SUMMARY, FRAME-LEVEL DATA, CHARTS, METHODS AND LIMITATIONS."""
    import openpyxl
    from openpyxl.chart import BarChart, LineChart, Reference
    from openpyxl.utils import get_column_letter

    st = _excel_styles()
    wb = openpyxl.Workbook()

    # Sheet 2 first so Sheet 1 formulas know exact row count
    ws_frames = wb.create_sheet(title="FRAME-LEVEL DATA")
    f_headers = [
        "Frame number",
        "Timestamp (s)",
        "Centroid X (px)",
        "Centroid Y (px)",
        "Raw Zone",
        "Velocity (px/s)",
        "Detection status",
        "QC warnings",
        "Interval dt (s)",
        "Movement state",
        "Stable Zone",
        "Normalized Depth (%)",
    ]
    ws_frames.append(f_headers)
    for col_idx in range(1, len(f_headers) + 1):
        c = ws_frames.cell(row=1, column=col_idx)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.alignment = st["center"]

    rows = video["rows"]
    warmup = video["warmup_frames"]
    total_rows = 1
    for idx, r in enumerate(rows):
        frame_num = int(r["frame"])
        ts = float(r["timestamp_seconds"])
        status = r["detection_status"]
        x_val = float(r["x"]) if r["x"] else None
        y_val = float(r["y"]) if r["y"] else None
        zone = r["zone"] or "UNKNOWN"
        vel = float(r["speed"]) if r["speed"] else None
        stable_zone = r.get("stable_zone") or "NOT AVAILABLE"
        nd_raw = r.get("normalized_depth_percent")
        nd_val = float(nd_raw) if nd_raw not in (None, "") else (round(100.0 * y_val / video["height"], 4) if y_val is not None and video["height"] > 0 else None)
        cand_count = int(r.get("candidate_count") or 0)

        warns: list[str] = []
        if status == "MISSING":
            warns.append("MISSING_DETECTION")
        if vel is not None and vel > 5000.0:
            warns.append("IMPLAUSIBLE_SPEED")
        if cand_count > 1:
            warns.append(f"MULTI_CANDIDATE({cand_count})")
        warn_str = "; ".join(warns) if warns else ("WARMUP" if status == "WARMUP" else "OK")

        if frame_num <= warmup:
            dt_val = 0.0
            move_state = "WARMUP"
        else:
            dt_val = max(0.0, float(rows[idx + 1]["timestamp_seconds"]) - ts) if idx + 1 < len(rows) else 0.0
            if status != "DETECTED":
                move_state = "MISSING"
            elif vel is None:
                move_state = "DETECTED_NO_SPEED"
            elif vel < 15.0:
                move_state = "LOW_MOVEMENT"
            elif vel > 100.0:
                move_state = "HIGH_SPEED"
            else:
                move_state = "MODERATE"

        ws_frames.append([frame_num, ts, x_val, y_val, zone, vel, status, warn_str, dt_val, move_state, stable_zone, nd_val])
        total_rows += 1

    ws_frames.freeze_panes = "A2"
    for c_i, w in enumerate((13, 14, 14, 14, 11, 14, 16, 26, 13, 18, 15, 20), start=1):
        ws_frames.column_dimensions[get_column_letter(c_i)].width = w

    # Sheet 1 — BEHAVIORAL SUMMARY
    ws_sum = wb.active
    ws_sum.title = "BEHAVIORAL SUMMARY"
    ws_sum["A1"] = f"{video['dose_label']} — {video['video_id']} ({video['filename']})"
    ws_sum["A1"].font = st["title_font"]
    ws_sum["A2"] = (
        f"Resolution: {video['width']}x{video['height']} px | Divider Y = {video['divider_y']} px | "
        f"FPS: {video['fps']:.4f} | Mode: PRE_CROPPED_VIDEO"
    )
    ws_sum["A2"].font = st["italic_font"]

    for c_i, h in enumerate(["Metric", "Value", "Unit", "Validation Status"], start=1):
        c = ws_sum.cell(row=4, column=c_i, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.alignment = st["center"]
        c.border = st["border"]

    fr_zone = f"'FRAME-LEVEL DATA'!$E$2:$E${total_rows}"
    fr_stat = f"'FRAME-LEVEL DATA'!$G$2:$G${total_rows}"
    fr_dt = f"'FRAME-LEVEL DATA'!$I$2:$I${total_rows}"
    fr_move = f"'FRAME-LEVEL DATA'!$J$2:$J${total_rows}"
    m = video["metrics"]
    q = video["quality"]

    ev = video.get("events")
    fe = ev.get("first_entries", {}) if ev else {}
    zvs = ev.get("zone_visit_summary", {}) if ev else {}
    fs = ev.get("freezing_summary", {}) if ev else {}
    tw = video.get("temporal_windows")
    zv = video.get("zone_visits")
    qcd = video.get("qc_details")

    def _entry_display(entry: dict[str, Any]) -> Any:
        if not entry:
            return "NOT AVAILABLE (Legacy)"
        return entry["timestamp_s"] if entry.get("timestamp_s") is not None else entry.get("status", "UNKNOWN")

    sum_rows = [
        ("Latency to Enter Top Zone (First Observed)", m["latency_to_designated_zone"]["value"], "s", "UNVALIDATED_CANDIDATE", "0.000"),
        ("Time Spent on Top (seconds)", f'=SUMIFS({fr_dt},{fr_stat},"DETECTED",{fr_zone},"TOP")', "s", "UNVALIDATED_CANDIDATE", "0.000"),
        ("Time Spent on Bottom (seconds)", f'=SUMIFS({fr_dt},{fr_stat},"DETECTED",{fr_zone},"BOTTOM")', "s", "UNVALIDATED_CANDIDATE", "0.000"),
        ("Top Occupancy (%)", "=100*B6/(B6+B7)", "%", "UNVALIDATED_CANDIDATE", "0.00"),
        ("Bottom Occupancy (%)", "=100*B7/(B6+B7)", "%", "UNVALIDATED_CANDIDATE", "0.00"),
        ("Zone Transitions (Raw 1-frame Switches)", m["zone_transitions"]["value"], "count", "UNVALIDATED_CANDIDATE (Raw)", "0"),
        ("Low-Movement Duration (seconds)", m["low_movement_total_duration"]["value"], "s", "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY", "0.000"),
        ("Low-Movement Duration in Top (seconds)", f'=SUMIFS({fr_dt},{fr_stat},"DETECTED",{fr_zone},"TOP",{fr_move},"LOW_MOVEMENT")', "s", "PROVISIONAL_UNVALIDATED (all <15 px/s intervals)", "0.000"),
        ("Low-Movement Duration in Bottom (seconds)", f'=SUMIFS({fr_dt},{fr_stat},"DETECTED",{fr_zone},"BOTTOM",{fr_move},"LOW_MOVEMENT")', "s", "PROVISIONAL_UNVALIDATED (all <15 px/s intervals)", "0.000"),
        ("Freezing Zone", "Provisional: see Behavioral Events & Freezing Statistics", "pending", "PROVISIONAL_UNVALIDATED_PROXY", "@"),
        ("Mean Swimming Speed", m["mean_swimming_speed"]["value"], "px/s", "UNVALIDATED_CANDIDATE", "0.00"),
        ("Total Tracked Distance", m["total_tracked_distance"]["value"], "px", "UNVALIDATED_CANDIDATE", "#,##0.00"),
        ("Tracking Coverage (%)", f'=100*COUNTIFS({fr_stat},"DETECTED")/(COUNTIFS({fr_stat},"DETECTED")+COUNTIFS({fr_stat},"MISSING"))', "%", "SOFTWARE_QC_METRIC", "0.00"),
        ("Quality-Control Status", q["status"], "status", "SOFTWARE_QC_METRIC", "@"),
        ("First Observed TOP (s)", _entry_display(fe.get("first_observed_top")) if ev else "NOT AVAILABLE (Legacy)", "s", "UNVALIDATED_CANDIDATE", "0.000"),
        ("First Observed BOTTOM (s)", _entry_display(fe.get("first_observed_bottom")) if ev else "NOT AVAILABLE (Legacy)", "s", "UNVALIDATED_CANDIDATE", "0.000"),
        ("First Genuine TOP Entry (BOTTOM -> TOP) (s)", _entry_display(fe.get("first_bottom_to_top_crossing")) if ev else "NOT AVAILABLE (Legacy)", "s", "UNVALIDATED_CANDIDATE (Hysteresis + Dwell)", "0.000"),
        ("First Genuine BOTTOM Entry (TOP -> BOTTOM) (s)", _entry_display(fe.get("first_top_to_bottom_crossing")) if ev else "NOT AVAILABLE (Legacy)", "s", "UNVALIDATED_CANDIDATE (Hysteresis + Dwell)", "0.000"),
        ("Reliable Zone Transitions (Hysteresis + Dwell)", zvs.get("reliable_transitions") if ev else "NOT AVAILABLE (Legacy)", "count", "UNVALIDATED_CANDIDATE (Stabilized)", "0"),
        ("Low-Movement Qualifying Bouts (count)", fs.get("bout_count") if ev else "NOT AVAILABLE (Legacy)", "count", "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY", "0"),
        ("Mean Low-Movement Bout Duration (s)", fs.get("mean_bout_duration_s") if ev else "NOT AVAILABLE (Legacy)", "s", "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY", "0.000"),
        ("Longest Low-Movement Bout (s)", fs.get("max_bout_duration_s") if ev else "NOT AVAILABLE (Legacy)", "s", "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY", "0.000"),
        ("Max Tracking Gap Duration (s)", qcd.get("max_tracking_gap_s") if qcd else "NOT AVAILABLE (Legacy)", "s", "SOFTWARE_QC_METRIC", "0.000"),
    ]
    for offset, (label, val, unit, vstat, nfmt) in enumerate(sum_rows):
        r = 5 + offset
        c1 = ws_sum.cell(row=r, column=1, value=label)
        c2 = ws_sum.cell(row=r, column=2, value=val)
        c3 = ws_sum.cell(row=r, column=3, value=unit)
        c4 = ws_sum.cell(row=r, column=4, value=vstat)
        c1.font = st["bold_font"]
        c2.font = st["body_font"]
        c3.font = st["body_font"]
        c4.font = st["body_font"]
        c2.number_format = nfmt
        for c in (c1, c2, c3, c4):
            c.border = st["border"]
        if label == "Freezing Zone":
            c2.fill = st["warn_fill"]
            c2.alignment = st["wrap"]

    for c_i, w in enumerate((42, 34, 14, 48), start=1):
        ws_sum.column_dimensions[get_column_letter(c_i)].width = w

    # Sheet 3 — CHARTS
    ws_charts = wb.create_sheet(title="CHARTS")
    ws_charts["A1"] = f"{video['dose_label']} {video['video_id']} Editable Charts"
    ws_charts["A1"].font = st["title_font"]

    c_occ = BarChart()
    c_occ.title = "Top vs Bottom Occupancy (%)"
    c_occ.y_axis.title = "%"
    c_occ.add_data(Reference(ws_sum, min_col=2, max_col=2, min_row=8, max_row=9), titles_from_data=False)
    c_occ.set_categories(Reference(ws_sum, min_col=1, max_col=1, min_row=8, max_row=9))
    c_occ.legend = None
    c_occ.width = 13
    c_occ.height = 7.5
    ws_charts.add_chart(c_occ, "A3")

    c_low = BarChart()
    c_low.title = "Provisional Low-Movement Duration (<15 px/s)"
    c_low.y_axis.title = "Seconds (s)"
    c_low.add_data(Reference(ws_sum, min_col=2, max_col=2, min_row=12, max_row=13), titles_from_data=False)
    c_low.set_categories(Reference(ws_sum, min_col=1, max_col=1, min_row=12, max_row=13))
    c_low.legend = None
    c_low.width = 13
    c_low.height = 7.5
    ws_charts.add_chart(c_low, "I3")

    c_cov = BarChart()
    c_cov.title = "Tracking Coverage (%)"
    c_cov.y_axis.title = "%"
    c_cov.add_data(Reference(ws_sum, min_col=2, max_col=2, min_row=17, max_row=17), titles_from_data=False)
    c_cov.set_categories(Reference(ws_sum, min_col=1, max_col=1, min_row=17, max_row=17))
    c_cov.legend = None
    c_cov.width = 13
    c_cov.height = 7.5
    ws_charts.add_chart(c_cov, "A19")

    c_vel = LineChart()
    c_vel.title = "Instantaneous Velocity Over Frames (px/s)"
    c_vel.y_axis.title = "Velocity (px/s)"
    c_vel.x_axis.title = "Frame"
    c_vel.add_data(Reference(ws_frames, min_col=6, max_col=6, min_row=1, max_row=total_rows), titles_from_data=True)
    c_vel.width = 16
    c_vel.height = 7.5
    ws_charts.add_chart(c_vel, "I19")

    # Sheet 4 — METHODS AND LIMITATIONS
    ws_m = wb.create_sheet(title="METHODS AND LIMITATIONS")
    ws_m["A1"] = "Methods, Thresholds, Coordinate Convention & Limitations"
    ws_m["A1"].font = st["title_font"]
    for idx, (k, v) in enumerate(
        [
            ("Algorithm", "OpenCV MOG2 (history=500, varThreshold=50, detectShadows=False), 7x7 blur, 5x5 morphology, largest contour >= 150 px^2 centroid."),
            ("FPS & Timing", f"Source FPS = {video['fps']:.4f}; container presentation timestamps preserved when monotonic."),
            ("Coordinate Convention", f"PRE_CROPPED_VIDEO on {video['width']}x{video['height']} px frame; Y=0 at top, divider_y={video['divider_y']} px; TOP if y < {video['divider_y']}, BOTTOM if y >= {video['divider_y']}, UNKNOWN if undetected."),
            ("Thresholds & Units", "Warmup = 60 frames; Low-movement < 15.0 px/s; High-speed > 100.0 px/s; min bout >= 0.5 s; implausible speed > 5000.0 px/s. Uncalibrated pixel units (px, px/s)."),
            ("QC Findings", "; ".join(q["findings"]) or "None"),
            ("Scientific Validation Status", "Behavioral metrics are UNVALIDATED_CANDIDATE proxies; half-height divider is a geometric rule, not proof of tracking accuracy."),
        ],
        start=3,
    ):
        c1 = ws_m.cell(row=idx, column=1, value=k)
        c2 = ws_m.cell(row=idx, column=2, value=v)
        c1.font = st["bold_font"]
        c2.font = st["body_font"]
        c1.border = st["border"]
        c2.border = st["border"]
        c2.alignment = st["wrap"]
        ws_m.row_dimensions[idx].height = 36
    ws_m.column_dimensions["A"].width = 28
    ws_m.column_dimensions["B"].width = 100

    # --- 5 New Editable Worksheets ---
    # 1. Behavioral Events
    ws_be = wb.create_sheet(title="Behavioral Events")
    ws_be["A1"] = f"Behavioral Events & Event Timeline — {video['dose_label']} {video['video_id']}"
    ws_be["A1"].font = st["title_font"]
    for ci, h in enumerate(["Event Type", "Event ID / Label", "Start (s)", "End (s)", "Duration (s)", "Zone / Status", "Notes / Validation"], start=1):
        c = ws_be.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    r_be = 4
    if ev:
        for lbl, key in (
            ("FIRST OBSERVED TOP", "first_observed_top"),
            ("FIRST OBSERVED BOTTOM", "first_observed_bottom"),
            ("FIRST BOTTOM-TO-TOP CROSSING", "first_bottom_to_top_crossing"),
            ("FIRST TOP-TO-BOTTOM CROSSING", "first_top_to_bottom_crossing"),
        ):
            info = fe.get(key, {})
            ts_v = info.get("timestamp_s")
            for ci, val in enumerate([lbl, key, ts_v if ts_v is not None else info.get("status", "UNKNOWN"), ts_v, 0.0, info.get("status", ""), f"Initial zone: {fe.get('initial_stable_zone', 'UNKNOWN')}"], start=1):
                c = ws_be.cell(row=r_be, column=ci, value=val)
                c.border = st["border"]
            r_be += 1
        for b in ev.get("freezing_events", []):
            for ci, val in enumerate(["LOW_MOVEMENT_BOUT", f"Bout_{b['event_id']}", b["start_timestamp_s"], b["end_timestamp_s"], b["duration_s"], f"{b['predominant_zone']} (onset:{b['zone_at_onset']})", b["validation_label"]], start=1):
                c = ws_be.cell(row=r_be, column=ci, value=val)
                c.border = st["border"]
            r_be += 1
    else:
        ws_be.cell(row=4, column=1, value="NOT AVAILABLE (Legacy / Unrefreshed Run)").border = st["border"]
    for ci, w in enumerate((30, 22, 14, 14, 14, 24, 42), start=1):
        ws_be.column_dimensions[get_column_letter(ci)].width = w

    # 2. Temporal Windows
    ws_tw = wb.create_sheet(title="Temporal Windows")
    ws_tw["A1"] = "Temporal Behavior Analysis (Configurable Time Windows)"
    ws_tw["A1"].font = st["title_font"]
    tw_headers = ["Window", "Start (s)", "End (s)", "TOP Occupancy (%)", "BOTTOM Occupancy (%)", "Mean Speed (px/s)", "Distance (px)", "Low-Move Proxy (s)", "Reliable Entries", "Coverage (%)"]
    for ci, h in enumerate(tw_headers, start=1):
        c = ws_tw.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    if tw:
        for idx_w, w in enumerate(tw, start=4):
            vals = [f"W{w['window_index']} ({int(w['start_s'])}-{int(w['end_s'])}s)", w["start_s"], w["end_s"], w["top_occupancy_pct"], w["bottom_occupancy_pct"], w["mean_speed_px_s"], w["distance_px"], w["low_movement_duration_s"], w["zone_entries"], w["tracking_coverage_pct"]]
            for ci, val in enumerate(vals, start=1):
                c = ws_tw.cell(row=idx_w, column=ci, value=val)
                c.border = st["border"]
        last_tw = 3 + len(tw)
        ch_tw = BarChart()
        ch_tw.title = "Windowed TOP vs BOTTOM Occupancy (%)"
        ch_tw.y_axis.title = "%"
        ch_tw.add_data(Reference(ws_tw, min_col=4, max_col=5, min_row=3, max_row=last_tw), titles_from_data=True)
        ch_tw.set_categories(Reference(ws_tw, min_col=1, min_row=4, max_row=last_tw))
        ch_tw.width = 16
        ch_tw.height = 7.5
        ws_tw.add_chart(ch_tw, f"A{last_tw + 2}")
    else:
        ws_tw.cell(row=4, column=1, value="NOT AVAILABLE (Legacy / Unrefreshed Run)").border = st["border"]
    for ci, w in enumerate((16, 11, 11, 18, 19, 17, 15, 18, 16, 14), start=1):
        ws_tw.column_dimensions[get_column_letter(ci)].width = w

    # 3. Tracking QC
    ws_qc = wb.create_sheet(title="Tracking QC")
    ws_qc["A1"] = "Tracking Quality Control — Missing Intervals & Suspicious Jumps"
    ws_qc["A1"].font = st["title_font"]
    for ci, h in enumerate(["QC Metric / Interval Type", "Frames", "Start (s)", "End (s)", "Duration (s) / Value", "Notes"], start=1):
        c = ws_qc.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    r_qc = 4
    if qcd:
        for lbl, val, note in (
            ("Detection Coverage (%)", round(q["detection_coverage"] * 100.0, 2), "Software QC metric (not ground-truth accuracy)"),
            ("Missing Intervals Count", qcd["missing_interval_count"], f"Max gap: {qcd['max_tracking_gap_s']:.3f} s"),
            ("Suspicious Centroid Jumps", qcd["suspicious_jump_count"], "Exceeds max jump fraction or speed threshold"),
            ("Multi-Candidate Frames", qcd["multi_candidate_frame_count"], "Frames with >1 contour above min area"),
        ):
            for ci, vv in enumerate([lbl, "-", "-", "-", val, note], start=1):
                ws_qc.cell(row=r_qc, column=ci, value=vv).border = st["border"]
            r_qc += 1
        for inv in qcd.get("invalid_measurement_intervals", []):
            for ci, vv in enumerate([inv["type"], f"{inv['start_frame']}-{inv['end_frame']}", inv["start_timestamp_s"], inv["end_timestamp_s"], inv["duration_s"], f"dx={inv.get('displacement_px', '')}"], start=1):
                ws_qc.cell(row=r_qc, column=ci, value=vv).border = st["border"]
            r_qc += 1
    else:
        ws_qc.cell(row=4, column=1, value="NOT AVAILABLE (Legacy / Unrefreshed Run)").border = st["border"]
    for ci, w in enumerate((28, 16, 12, 12, 18, 44), start=1):
        ws_qc.column_dimensions[get_column_letter(ci)].width = w

    # 4. Zone Visit Statistics
    ws_zv = wb.create_sheet(title="Zone Visit Statistics")
    ws_zv["A1"] = "Stabilized Zone Visits (Hysteresis & Minimum Dwell Filtered)"
    ws_zv["A1"].font = st["title_font"]
    for ci, h in enumerate(["Visit ID", "Zone", "Entry Type", "Entry (s)", "Exit (s)", "Duration (s)", "Coverage", "Validity"], start=1):
        c = ws_zv.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    if zv is not None:
        r_zv = 4
        for v in zv:
            for ci, vv in enumerate([v["visit_id"], v["zone"], v["entry_type"], v["entry_timestamp_s"], v["exit_timestamp_s"], v["duration_s"], round(v["detection_coverage"] * 100.0, 2), v["validity"]], start=1):
                ws_zv.cell(row=r_zv, column=ci, value=vv).border = st["border"]
            r_zv += 1
        r_zv += 1
        for lbl, val in (
            ("TOP Visits Total", zvs.get("top_visits_total")),
            ("TOP Crossings (from BOTTOM)", zvs.get("top_entries_from_opposite")),
            ("Mean TOP Visit (s)", zvs.get("mean_top_visit_duration_s")),
            ("Longest TOP Visit (s)", zvs.get("longest_top_visit_duration_s")),
            ("BOTTOM Visits Total", zvs.get("bottom_visits_total")),
            ("BOTTOM Crossings (from TOP)", zvs.get("bottom_entries_from_opposite")),
            ("Mean BOTTOM Visit (s)", zvs.get("mean_bottom_visit_duration_s")),
            ("Longest BOTTOM Visit (s)", zvs.get("longest_bottom_visit_duration_s")),
        ):
            ws_zv.cell(row=r_zv, column=1, value=lbl).border = st["border"]
            ws_zv.cell(row=r_zv, column=2, value=val).border = st["border"]
            r_zv += 1
    else:
        ws_zv.cell(row=4, column=1, value="NOT AVAILABLE (Legacy / Unrefreshed Run)").border = st["border"]
    for ci, w in enumerate((16, 12, 24, 13, 13, 14, 12, 18), start=1):
        ws_zv.column_dimensions[get_column_letter(ci)].width = w

    # 5. Freezing Statistics
    ws_frz = wb.create_sheet(title="Freezing Statistics")
    ws_frz["A1"] = "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY Statistics (Unvalidated)"
    ws_frz["A1"].font = st["title_font"]
    for ci, h in enumerate(["Summary Metric / Event ID", "Start (s)", "End (s)", "Duration (s)", "Onset Zone", "Predominant Zone", "Coverage", "QC / Status"], start=1):
        c = ws_frz.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    if ev:
        summary_block = [
            ("Total Low-Movement Duration (s)", None, None, fs.get("total_duration_s"), "-", "ALL", "-", fs.get("validation_label")),
            ("Duration in TOP (s)", None, None, fs.get("duration_in_top_s"), "-", "TOP", "-", fs.get("validation_label")),
            ("Duration in BOTTOM (s)", None, None, fs.get("duration_in_bottom_s"), "-", "BOTTOM", "-", fs.get("validation_label")),
            ("Qualifying Bout Count", None, None, fs.get("bout_count"), "-", "ALL", "-", fs.get("validation_label")),
            ("Mean Bout Duration (s)", None, None, fs.get("mean_bout_duration_s"), "-", "ALL", "-", fs.get("validation_label")),
            ("Longest Bout Duration (s)", None, None, fs.get("max_bout_duration_s"), "-", "ALL", "-", fs.get("validation_label")),
        ]
        r_fz = 4
        for row_vals in summary_block:
            for ci, vv in enumerate(row_vals, start=1):
                ws_frz.cell(row=r_fz, column=ci, value=vv).border = st["border"]
            r_fz += 1
        for b in ev.get("freezing_events", []):
            for ci, vv in enumerate([f"Bout_{b['event_id']}", b["start_timestamp_s"], b["end_timestamp_s"], b["duration_s"], b["zone_at_onset"], b["predominant_zone"], round(b["valid_tracking_coverage"] * 100.0, 2), b["qc_status"]], start=1):
                ws_frz.cell(row=r_fz, column=ci, value=vv).border = st["border"]
            r_fz += 1
        ch_fz = BarChart()
        ch_fz.title = "Provisional Low-Movement Proxy by Zone (s)"
        ch_fz.y_axis.title = "Seconds (s)"
        ch_fz.add_data(Reference(ws_frz, min_col=4, max_col=4, min_row=5, max_row=6), titles_from_data=False)
        ch_fz.set_categories(Reference(ws_frz, min_col=1, min_row=5, max_row=6))
        ch_fz.legend = None
        ch_fz.width = 14
        ch_fz.height = 7.5
        ws_frz.add_chart(ch_fz, "J3")
    else:
        ws_frz.cell(row=4, column=1, value="NOT AVAILABLE (Legacy / Unrefreshed Run)").border = st["border"]
    for ci, w in enumerate((30, 12, 12, 14, 13, 17, 12, 36), start=1):
        ws_frz.column_dimensions[get_column_letter(ci)].width = w

    wb._sheets = [ws_sum, ws_frames, ws_charts, ws_m, ws_be, ws_tw, ws_qc, ws_zv, ws_frz]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path


def _add_doc_table(doc: Any, headers: list[str], rows: list[list[Any]], widths: list[float] | None = None) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Table Grid"
    table.autofit = False
    for ci, h in enumerate(headers):
        cell = table.rows[0].cells[ci]
        shd = OxmlElement("w:shd")
        shd.set(qn("w:fill"), "1F4E78")
        cell._tc.get_or_add_tcPr().append(shd)
        run = cell.paragraphs[0].add_run(str(h))
        run.bold = True
        run.font.name = "Calibri"
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(255, 255, 255)
        if widths and ci < len(widths):
            cell.width = Inches(widths[ci])
    for ri, row in enumerate(rows, start=1):
        for ci, val in enumerate(row):
            cell = table.rows[ri].cells[ci]
            if ri % 2 == 0:
                shd = OxmlElement("w:shd")
                shd.set(qn("w:fill"), "F2F5FA")
                cell._tc.get_or_add_tcPr().append(shd)
            run = cell.paragraphs[0].add_run(str(val))
            run.font.name = "Calibri"
            run.font.size = Pt(8.8)
            if widths and ci < len(widths):
                cell.width = Inches(widths[ci])


def _add_doc_fig(doc: Any, img_path: Path, fig_num: int, caption: str, width_in: float = 5.7) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt

    if not img_path.is_file():
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(img_path), width=Inches(width_in))
    pc = doc.add_paragraph()
    pc.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r1 = pc.add_run(f"Figure {fig_num}. ")
    r1.bold = True
    r1.font.size = Pt(9.2)
    r2 = pc.add_run(caption)
    r2.italic = True
    r2.font.size = Pt(9.2)


def build_video_docx(video: dict[str, Any], output_path: Path) -> Path:
    """Create 08_Video_Report.docx with embedded figures, editable tables, QC summary, and limitations."""
    import cv2
    import docx
    from docx.shared import Inches, Pt, RGBColor

    doc = docx.Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)
    for sec in doc.sections:
        sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Inches(0.75)

    h = doc.add_heading(f"{video['dose_label']} — {video['video_id']} Behavioral Analysis Report", level=0)
    h.runs[0].font.color.rgb = RGBColor(31, 78, 120)

    doc.add_heading("1. Video Information", level=1)
    _add_doc_table(
        doc,
        ["Field", "Value"],
        [
            ["Dose Group", video["dose_label"]],
            ["Video ID", video["video_id"]],
            ["Source Filename", video["filename"]],
            ["Source SHA-256", video["sha256"]],
            ["Cropped Resolution", f"{video['width']} x {video['height']} px"],
            ["Zone Divider (height // 2)", f"Y = {video['divider_y']} px"],
            ["Frame Rate (FPS)", f"{video['fps']:.4f} fps"],
            ["Decoded Frames / Scored Frames", f"{video['decoded_frames']} / {video['scored_frames']} (warmup excluded: {video['warmup_frames']})"],
            ["Duration", f"{video['duration_s']:.2f} s ({video['duration_s']/60:.2f} min)"],
            ["QC Status", video["quality"]["status"]],
        ],
        [2.4, 4.5],
    )

    doc.add_heading("2. Detection & Zone Methodology", level=1)
    doc.add_paragraph(
        f"Processed in PRE_CROPPED_VIDEO mode (Python {platform.python_version()}, OpenCV {cv2.__version__}). "
        f"The entire {video['width']} x {video['height']} px frame serves as the analysis ROI. MOG2 background subtraction "
        f"(history=500, varThreshold=50) with 7x7 Gaussian blur and 5x5 elliptical morphology extracts the largest contour "
        f"(>= 150 px^2). Centroids with y < {video['divider_y']} px are classified TOP; y >= {video['divider_y']} px are BOTTOM; "
        "missing or warmup frames are UNKNOWN and excluded from occupancy denominators."
    )

    doc.add_heading("3. Behavioral & QC Measurements", level=1)
    m = video["metrics"]
    q = video["quality"]
    occ = m["zone_occupancy"]["value"] or {}
    top_occ_pct = occ.get("TOP", 0.0) * 100.0
    bot_occ_pct = occ.get("BOTTOM", 0.0) * 100.0
    lat_val = m["latency_to_designated_zone"]["value"]
    lat_str = (
        f"{lat_val:.3f}"
        if lat_val is not None
        else ("Insufficient tracking" if video["detected_frames"] == 0 else "No entry in window")
    )
    mean_spd = m["mean_swimming_speed"]["value"]
    mean_spd_str = f"{mean_spd:.2f}" if mean_spd is not None else "N/A"
    ev = video.get("events")
    fe = ev.get("first_entries", {}) if ev else {}
    zvs = ev.get("zone_visit_summary", {}) if ev else {}
    fs = ev.get("freezing_summary", {}) if ev else {}
    qcd = video.get("qc_details")
    tw = video.get("temporal_windows")
    zv = video.get("zone_visits")

    def _fmt_ev_ts(entry: dict[str, Any] | None) -> str:
        if not ev or not entry:
            return "NOT AVAILABLE"
        if entry.get("timestamp_s") is not None:
            return f"{entry['timestamp_s']:.3f} ({entry['status']})"
        return str(entry.get("status", "UNKNOWN"))

    _add_doc_table(
        doc,
        ["Metric", "Value", "Unit", "Validation Status"],
        [
            ["First Observed TOP (Latency proxy)", _fmt_ev_ts(fe.get("first_observed_top")) if ev else lat_str, "s", "UNVALIDATED_CANDIDATE"],
            ["First Observed BOTTOM", _fmt_ev_ts(fe.get("first_observed_bottom")), "s", "UNVALIDATED_CANDIDATE"],
            ["First Genuine TOP Entry (BOTTOM -> TOP)", _fmt_ev_ts(fe.get("first_bottom_to_top_crossing")), "s", "UNVALIDATED_CANDIDATE (Hysteresis+Dwell)"],
            ["First Genuine BOTTOM Entry (TOP -> BOTTOM)", _fmt_ev_ts(fe.get("first_top_to_bottom_crossing")), "s", "UNVALIDATED_CANDIDATE (Hysteresis+Dwell)"],
            ["Time Spent on Top", f"{video['top_s']:.2f}", "s", "UNVALIDATED_CANDIDATE"],
            ["Time Spent on Bottom", f"{video['bottom_s']:.2f}", "s", "UNVALIDATED_CANDIDATE"],
            ["Top Occupancy", f"{top_occ_pct:.2f}", "%", "UNVALIDATED_CANDIDATE"],
            ["Bottom Occupancy", f"{bot_occ_pct:.2f}", "%", "UNVALIDATED_CANDIDATE"],
            ["Zone Transitions (Raw 1-frame Switches)", str(m["zone_transitions"]["value"]), "count", "UNVALIDATED_CANDIDATE (Raw)"],
            ["Reliable Zone Transitions (Hysteresis+Dwell)", str(zvs.get("reliable_transitions")) if ev else "NOT AVAILABLE", "count", "UNVALIDATED_CANDIDATE (Stabilized)"],
            ["Low-Movement Bouts (>=0.5 s, <15 px/s)", f"{m['low_movement_total_duration']['value']:.2f}", "s", "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY"],
            ["Low-Movement Bout Count / Mean / Longest", f"{fs.get('bout_count')} / {fs.get('mean_bout_duration_s'):.2f}s / {fs.get('max_bout_duration_s'):.2f}s" if ev else "NOT AVAILABLE", "count / s", "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY"],
            ["Low-Movement TOP (<15 px/s intervals)", f"{video['low_top_s']:.2f}", "s", "PROVISIONAL_UNVALIDATED"],
            ["Low-Movement BOTTOM (<15 px/s intervals)", f"{video['low_bottom_s']:.2f}", "s", "PROVISIONAL_UNVALIDATED"],
            ["Mean Swimming Speed", mean_spd_str, "px/s", "UNVALIDATED_CANDIDATE"],
            ["Total Tracked Distance", f"{m['total_tracked_distance']['value']:.2f}", "px", "UNVALIDATED_CANDIDATE"],
            ["Tracking Detection Coverage", f"{q['detection_coverage']*100:.2f}", "%", "SOFTWARE_QC_METRIC"],
            ["Detected / Missing Scored Frames", f"{video['detected_frames']} / {video['missing_frames']}", "frames", "SOFTWARE_QC_METRIC"],
            ["Max Tracking Gap Duration", f"{qcd.get('max_tracking_gap_s', 0.0):.3f}" if qcd else "NOT AVAILABLE", "s", "SOFTWARE_QC_METRIC"],
            ["Invalid Gap Intervals / Implausible Speeds / Jumps / Multi-Cand", f"{q['invalid_tracking_interval_count']} / {q['implausible_speed_interval_count']} / {q['sudden_jump_interval_count']} / {q['multi_candidate_frame_count']}", "count", "SOFTWARE_QC_METRIC"],
        ],
        [2.5, 1.5, 0.7, 2.2],
    )

    doc.add_heading("4. Zone Visits, Temporal Windows & Provisional Freezing Events", level=1)
    if ev and zv is not None:
        doc.add_paragraph(
            f"Stabilized Zone Visits: TOP visits = {zvs.get('top_visits_total')} "
            f"(genuine entries from BOTTOM = {zvs.get('top_entries_from_opposite')}, "
            f"mean = {zvs.get('mean_top_visit_duration_s') or 0.0:.2f}s, longest = {zvs.get('longest_top_visit_duration_s') or 0.0:.2f}s); "
            f"BOTTOM visits = {zvs.get('bottom_visits_total')} "
            f"(genuine entries from TOP = {zvs.get('bottom_entries_from_opposite')}, "
            f"mean = {zvs.get('mean_bottom_visit_duration_s') or 0.0:.2f}s, longest = {zvs.get('longest_bottom_visit_duration_s') or 0.0:.2f}s)."
        )
        if tw:
            _add_doc_table(
                doc,
                ["Window", "TOP (%)", "BOTTOM (%)", "Speed (px/s)", "Dist (px)", "Low-Mov (s)", "Entries", "Cov (%)"],
                [
                    [
                        f"{int(w['start_s'])}-{int(w['end_s'])}s",
                        f"{w['top_occupancy_pct']:.1f}" if w["top_occupancy_pct"] is not None else "N/A",
                        f"{w['bottom_occupancy_pct']:.1f}" if w["bottom_occupancy_pct"] is not None else "N/A",
                        f"{w['mean_speed_px_s']:.1f}" if w["mean_speed_px_s"] is not None else "N/A",
                        f"{w['distance_px']:.0f}",
                        f"{w['low_movement_duration_s']:.2f}",
                        str(w["zone_entries"]),
                        f"{w['tracking_coverage_pct']:.1f}",
                    ]
                    for w in tw[:24]
                ],
                [0.95, 0.75, 0.85, 0.9, 0.85, 0.85, 0.65, 0.75],
            )
    else:
        doc.add_paragraph("Detailed zone visits, 30s temporal windows, and freezing event logs: NOT AVAILABLE (Legacy / Unrefreshed Run).")

    doc.add_heading("5. Generated Figures", level=1)
    vdir = video["export_dir"]
    fig_idx = 1
    for fn, cap in (
        ("02_Spatial_Heatmap.png", f"{video['dose_label']} {video['video_id']} spatial detection density heatmap ({video['width']}x{video['height']} px, divider Y={video['divider_y']} px)."),
        ("03_Swimming_Trajectory.png", f"{video['dose_label']} {video['video_id']} 2D swimming trajectory in cropped pixel coordinates."),
        ("04_Swimming_Speed.png", f"{video['dose_label']} {video['video_id']} gap-aware swimming speed (px/s) over time (s)."),
        ("05_Zone_Occupancy.png", f"{video['dose_label']} {video['video_id']} valid detected frame counts in TOP and BOTTOM zones."),
        ("06_Behavior_Dashboard.png", f"{video['dose_label']} {video['video_id']} consolidated four-panel behavioral dashboard."),
        ("10_Behavior_Over_Time.png", f"{video['dose_label']} {video['video_id']} 30s temporal window behavior profile."),
        ("11_Zone_Occupancy_Timeline.png", f"{video['dose_label']} {video['video_id']} stabilized zone occupancy and crossing timeline."),
        ("12_Freezing_Events_Timeline.png", f"{video['dose_label']} {video['video_id']} provisional low-movement / freezing proxy timeline (gaps excluded)."),
        ("13_First_Zone_Entry.png", f"{video['dose_label']} {video['video_id']} first observed occupancy vs first genuine zone crossing."),
        ("14_Freezing_By_Zone.png", f"{video['dose_label']} {video['video_id']} provisional low-movement duration and bouts by zone."),
        ("15_Normalized_Depth_Over_Time.png", f"{video['dose_label']} {video['video_id']} normalized 2D vertical swimming depth (% of crop height)."),
        ("16_QC_Contact_Sheet.png", f"{video['dose_label']} {video['video_id']} tracking QC inspection sheet."),
    ):
        if (vdir / fn).is_file():
            _add_doc_fig(doc, vdir / fn, fig_idx, cap, 5.5)
            fig_idx += 1

    doc.add_heading("6. Quality-Control Summary & Scientific Limitations", level=1)
    doc.add_paragraph("QC Findings: " + ("; ".join(q["findings"]) if q["findings"] else "None."))
    doc.add_paragraph(
        f"Observations: Valid detections spent {bot_occ_pct:.2f}% of time in BOTTOM "
        f"and {top_occ_pct:.2f}% in TOP (mean speed {mean_spd_str} px/s). "
        "Limitations: Behavioral measurements are uncalibrated pixel-space proxies (UNVALIDATED_CANDIDATE); subject/tank "
        "metadata are absent; the half-height divider is a geometric rule and not evidence of tracking accuracy."
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(output_path)
    return output_path


def build_dose_summary_excel(
    internal_root: Path,
    export_root: Path,
    dose_number: int,
    output_path: Path,
) -> Path:
    """Create Dose_N_Summary.xlsx with 5 sheets matching Phase 5 specification."""
    import openpyxl
    from openpyxl.chart import BarChart, Reference
    from openpyxl.utils import get_column_letter

    videos = load_dose_video_records(internal_root, export_root, dose_number)
    st = _excel_styles()
    wb = openpyxl.Workbook()

    # Sheet 4 first: Frame-Level Data References
    ws_fr = wb.create_sheet(title="Frame-Level Data References")
    fr_headers = ["Video ID", "Frame", "Timestamp (s)", "Centroid X (px)", "Centroid Y (px)", "Zone", "Speed (px/s)", "Status", "Movement State", "dt (s)"]
    ws_fr.append(fr_headers)
    for ci in range(1, len(fr_headers) + 1):
        c = ws_fr.cell(row=1, column=ci)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.alignment = st["center"]
    total_fr = 1
    for vid in videos:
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

    # Sheet 2: Video-by-Video Comparison
    ws_vid = wb.create_sheet(title="Video-by-Video Comparison")
    ws_vid["A1"] = f"Dose {dose_number} — Video-by-Video Comparison (PRE_CROPPED_VIDEO)"
    ws_vid["A1"].font = st["title_font"]
    v_headers = ["Metric", *[v["video_id"] for v in videos], "Unit", "Validation Status"]
    for ci, h in enumerate(v_headers, start=1):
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
    cols = [get_column_letter(2 + i) for i in range(len(videos))]

    rows_spec = [
        (4, "Latency to Enter Top Zone", "s", "UNVALIDATED_CANDIDATE", [v["metrics"]["latency_to_designated_zone"]["value"] for v in videos], "0.000"),
        (5, "Time Spent on Top", "s", "UNVALIDATED_CANDIDATE", [f'=SUMIFS({fr_d},{fr_v},{c}$3,{fr_s},"DETECTED",{fr_z},"TOP")' for c in cols], "0.000"),
        (6, "Time Spent on Bottom", "s", "UNVALIDATED_CANDIDATE", [f'=SUMIFS({fr_d},{fr_v},{c}$3,{fr_s},"DETECTED",{fr_z},"BOTTOM")' for c in cols], "0.000"),
        (7, "Top Occupancy Percentage", "%", "UNVALIDATED_CANDIDATE", [f"=100*{c}5/({c}5+{c}6)" for c in cols], "0.00"),
        (8, "Bottom Occupancy Percentage", "%", "UNVALIDATED_CANDIDATE", [f"=100*{c}6/({c}5+{c}6)" for c in cols], "0.00"),
        (9, "Zone Transitions (Raw 1-frame Switches)", "count", "UNVALIDATED_CANDIDATE (Raw)", [v["metrics"]["zone_transitions"]["value"] for v in videos], "0"),
        (10, "Low-Movement Bouts (>=0.5s, <15px/s)", "s", "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY", [v["metrics"]["low_movement_total_duration"]["value"] for v in videos], "0.000"),
        (11, "Low-Movement TOP (<15px/s intervals)", "s", "PROVISIONAL_UNVALIDATED", [f'=SUMIFS({fr_d},{fr_v},{c}$3,{fr_s},"DETECTED",{fr_z},"TOP",{fr_m},"LOW_MOVEMENT")' for c in cols], "0.000"),
        (12, "Low-Movement BOTTOM (<15px/s intervals)", "s", "PROVISIONAL_UNVALIDATED", [f'=SUMIFS({fr_d},{fr_v},{c}$3,{fr_s},"DETECTED",{fr_z},"BOTTOM",{fr_m},"LOW_MOVEMENT")' for c in cols], "0.000"),
        (13, "Mean Swimming Speed", "px/s", "UNVALIDATED_CANDIDATE", [v["metrics"]["mean_swimming_speed"]["value"] for v in videos], "0.00"),
        (14, "Total Tracked Distance", "px", "UNVALIDATED_CANDIDATE", [v["metrics"]["total_tracked_distance"]["value"] for v in videos], "#,##0.00"),
        (15, "Tracking Coverage (%)", "%", "SOFTWARE_QC_METRIC", [f'=100*COUNTIFS({fr_v},{c}$3,{fr_s},"DETECTED")/(COUNTIFS({fr_v},{c}$3,{fr_s},"DETECTED")+COUNTIFS({fr_v},{c}$3,{fr_s},"MISSING"))' for c in cols], "0.00"),
        (16, "Invalid Detections (Scored Frames)", "frames", "SOFTWARE_QC_METRIC", [f'=COUNTIFS({fr_v},{c}$3,{fr_s},"MISSING")' for c in cols], "0"),
        (17, "Reliable Zone Transitions (Hysteresis+Dwell)", "count", "UNVALIDATED_CANDIDATE (Stabilized v2.0)", [v["events"]["zone_visit_summary"]["reliable_transitions"] if v.get("events") else "NOT AVAILABLE" for v in videos], "0"),
        (18, "First Genuine TOP Crossing (B->T) (s)", "s", "UNVALIDATED_CANDIDATE (v2.0)", [v["events"]["first_entries"]["first_bottom_to_top_crossing"]["timestamp_s"] if (v.get("events") and v["events"]["first_entries"]["first_bottom_to_top_crossing"]["timestamp_s"] is not None) else ("NOT AVAILABLE" if not v.get("events") else v["events"]["first_entries"]["first_bottom_to_top_crossing"]["status"]) for v in videos], "0.000"),
        (19, "First Genuine BOTTOM Crossing (T->B) (s)", "s", "UNVALIDATED_CANDIDATE (v2.0)", [v["events"]["first_entries"]["first_top_to_bottom_crossing"]["timestamp_s"] if (v.get("events") and v["events"]["first_entries"]["first_top_to_bottom_crossing"]["timestamp_s"] is not None) else ("NOT AVAILABLE" if not v.get("events") else v["events"]["first_entries"]["first_top_to_bottom_crossing"]["status"]) for v in videos], "0.000"),
        (20, "Qualifying Freezing Proxy Bouts", "count", "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY", [v["events"]["freezing_summary"]["bout_count"] if v.get("events") else "NOT AVAILABLE" for v in videos], "0"),
        (21, "Longest Freezing Proxy Bout (s)", "s", "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY", [v["events"]["freezing_summary"]["max_bout_duration_s"] if v.get("events") else "NOT AVAILABLE" for v in videos], "0.000"),
        (22, "Max Tracking Gap (s)", "s", "SOFTWARE_QC_METRIC (v2.0)", [v["qc_details"]["max_tracking_gap_s"] if v.get("qc_details") else "NOT AVAILABLE" for v in videos], "0.000"),
    ]
    for r_i, lbl, unit, vstat, vals, fmt in rows_spec:
        ws_vid.cell(row=r_i, column=1, value=lbl).font = st["bold_font"]
        ws_vid.cell(row=r_i, column=1).border = st["border"]
        for i, val in enumerate(vals):
            c = ws_vid.cell(row=r_i, column=2 + i, value=val)
            c.font = st["body_font"]
            c.border = st["border"]
            c.number_format = fmt
        cu = ws_vid.cell(row=r_i, column=2 + len(videos), value=unit)
        cs = ws_vid.cell(row=r_i, column=3 + len(videos), value=vstat)
        cu.border = st["border"]
        cs.border = st["border"]
    for ci, w in enumerate([40] + [15] * len(videos) + [14, 34], start=1):
        ws_vid.column_dimensions[get_column_letter(ci)].width = w

    # Sheet 1: Dose Summary (referencing Sheet 2)
    ws_sum = wb.active
    ws_sum.title = "Dose Summary"
    ws_sum["A1"] = f"Dose {dose_number} Descriptive Summary (n={len(videos)} Videos; Biological N Unconfirmed)"
    ws_sum["A1"].font = st["title_font"]
    for ci, h in enumerate(["Metric", "Mean", "Median", "Min", "Max", "Unit", "Validation Status"], start=1):
        c = ws_sum.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    last_vcol = get_column_letter(1 + len(videos))
    unit_col = get_column_letter(2 + len(videos))
    stat_col = get_column_letter(3 + len(videos))
    for offset, src_r in enumerate(range(4, 23)):
        r = 4 + offset
        rng_ref = f"'Video-by-Video Comparison'!B{src_r}:{last_vcol}{src_r}"
        ws_sum.cell(row=r, column=1, value=f"='Video-by-Video Comparison'!A{src_r}").border = st["border"]
        if src_r >= 17:
            # Never mix legacy/unavailable runs with recalculated v2.0 metrics
            n_req = len(videos)
            ws_sum.cell(row=r, column=2, value=f'=IF(COUNT({rng_ref})<{n_req},"NOT AVAILABLE",AVERAGE({rng_ref}))').border = st["border"]
            ws_sum.cell(row=r, column=3, value=f'=IF(COUNT({rng_ref})<{n_req},"NOT AVAILABLE",MEDIAN({rng_ref}))').border = st["border"]
            ws_sum.cell(row=r, column=4, value=f'=IF(COUNT({rng_ref})<{n_req},"NOT AVAILABLE",MIN({rng_ref}))').border = st["border"]
            ws_sum.cell(row=r, column=5, value=f'=IF(COUNT({rng_ref})<{n_req},"NOT AVAILABLE",MAX({rng_ref}))').border = st["border"]
        else:
            ws_sum.cell(row=r, column=2, value=f"=AVERAGE({rng_ref})").border = st["border"]
            ws_sum.cell(row=r, column=3, value=f"=MEDIAN({rng_ref})").border = st["border"]
            ws_sum.cell(row=r, column=4, value=f"=MIN({rng_ref})").border = st["border"]
            ws_sum.cell(row=r, column=5, value=f"=MAX({rng_ref})").border = st["border"]
        ws_sum.cell(row=r, column=6, value=f"='Video-by-Video Comparison'!{unit_col}{src_r}").border = st["border"]
        ws_sum.cell(row=r, column=7, value=f"='Video-by-Video Comparison'!{stat_col}{src_r}").border = st["border"]
        for ci in range(2, 6):
            ws_sum.cell(row=r, column=ci).number_format = "0.00"
    for ci, w in enumerate((40, 14, 14, 14, 14, 14, 34), start=1):
        ws_sum.column_dimensions[get_column_letter(ci)].width = w

    # Sheet 3: Editable Comparison Charts
    ws_ch = wb.create_sheet(title="Editable Comparison Charts")
    ws_ch["A1"] = f"Dose {dose_number} Editable Comparison Charts"
    ws_ch["A1"].font = st["title_font"]
    cats = Reference(ws_vid, min_col=2, max_col=1 + len(videos), min_row=3)

    def _ch(title: str, y_lbl: str, r1: int, r2: int, anc: str) -> None:
        ch = BarChart()
        ch.title = title
        ch.y_axis.title = y_lbl
        ch.add_data(Reference(ws_vid, min_col=1, max_col=1 + len(videos), min_row=r1, max_row=r2), from_rows=True, titles_from_data=True)
        ch.set_categories(cats)
        ch.width = 14
        ch.height = 7.5
        ws_ch.add_chart(ch, anc)

    _ch("Top vs Bottom Occupancy (%)", "%", 7, 8, "A3")
    _ch("Time Spent in Each Zone (s)", "Seconds (s)", 5, 6, "I3")
    _ch("Mean Swimming Speed (px/s)", "px/s", 13, 13, "A19")
    _ch("Low-Movement Duration (<15 px/s) TOP vs BOTTOM", "Seconds (s)", 11, 12, "I19")
    _ch("Tracking Coverage (%)", "%", 15, 15, "A35")

    # Sheet 5: Methods and QC
    ws_mq = wb.create_sheet(title="Methods and QC")
    ws_mq["A1"] = f"Dose {dose_number} Methods & Quality Control"
    ws_mq["A1"].font = st["title_font"]
    for ci, h in enumerate(["Video ID", "Filename", "Resolution", "Divider Y", "FPS", "QC Status", "Findings"], start=1):
        c = ws_mq.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    for idx, v in enumerate(videos, start=4):
        for ci, val in enumerate(
            [v["video_id"], v["filename"], f"{v['width']}x{v['height']}", v["divider_y"], round(v["fps"], 4), v["quality"]["status"], "; ".join(v["quality"]["findings"]) or "None"],
            start=1,
        ):
            c = ws_mq.cell(row=idx, column=ci, value=val)
            c.border = st["border"]
            c.alignment = st["wrap"]
    for ci, w in enumerate((12, 26, 14, 12, 12, 12, 65), start=1):
        ws_mq.column_dimensions[get_column_letter(ci)].width = w

    wb._sheets = [ws_sum, ws_vid, ws_ch, ws_fr, ws_mq]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(output_path)
    return output_path


def build_dose_research_docx(
    internal_root: Path,
    export_root: Path,
    dose_number: int,
    output_docx: Path,
) -> Path:
    """Create Dose_N_Research_Report.docx with all 14 required sections and real embedded figures."""
    import cv2
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor

    videos = load_dose_video_records(internal_root, export_root, dose_number)
    doc = docx.Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)
    for sec in doc.sections:
        sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Inches(0.75)

    # 1. Cover page
    tp = doc.add_paragraph()
    tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tr = tp.add_run(f"\n\nAutomated Fish Behavioral Analysis — Dose {dose_number}")
    tr.bold = True
    tr.font.size = Pt(22)
    tr.font.color.rgb = RGBColor(31, 78, 120)
    mp = doc.add_paragraph()
    mp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    mp.add_run(
        f"Pre-Cropped Novel Tank Test (NTT) Behavioral Analysis\n"
        f"Scope: Dose {dose_number} ({len(videos)} Videos) | Mode: PRE_CROPPED_VIDEO (Y = height // 2)\n"
        f"Date: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} | fish-phd 0.1.0 | Python {platform.python_version()} | OpenCV {cv2.__version__}\n"
        "Scientific Status: Exploratory Candidate Behavioral Proxies Only"
    )
    doc.add_page_break()

    # 2. Video inventory
    doc.add_heading("1. Video Inventory", level=1)
    _add_doc_table(
        doc,
        ["Video ID", "Filename", "Resolution", "Divider Y", "FPS", "Frames", "Duration (s)", "QC Status", "SHA-256 (12)"],
        [[v["video_id"], v["filename"], f"{v['width']}x{v['height']}", v["divider_y"], f"{v['fps']:.4f}", v["decoded_frames"], f"{v['duration_s']:.2f}", f"{v['quality']['status']} ({v['quality']['detection_coverage']*100:.1f}%)", v["sha256"][:12]] for v in videos],
        [0.7, 1.35, 0.78, 0.58, 0.58, 0.55, 0.65, 1.05, 0.76],
    )

    # 3-5. Tools, tracking, equations
    doc.add_heading("2. Software, Tracking Methodology & Metric Equations", level=1)
    doc.add_paragraph(
        f"Executed in Python {platform.python_version()} with OpenCV {cv2.__version__}, NumPy, Matplotlib, OpenPyXL, and python-docx. "
        "Each manually cropped video is treated as the full tank ROI (PRE_CROPPED_VIDEO) with horizontal divider_y = height // 2. "
        "MOG2 background subtraction (history=500, varThreshold=50, blur 7x7, 5x5 elliptical morphology, min contour 150 px^2) extracts the centroid (x, y). "
        "TOP: y < divider_y; BOTTOM: y >= divider_y; UNKNOWN: missing/warmup frames (excluded from occupancy denominators). "
        "Speed = sqrt(dx^2 + dy^2) / dt across strictly adjacent valid frames (gaps never bridged)."
    )

    # 6. Tables with actual measurements
    doc.add_heading(f"3. Dose {dose_number} Behavioral Measurements", level=1)
    _add_doc_table(
        doc,
        ["Metric", *[v["video_id"] for v in videos], "Unit", "Validation"],
        [
            ["Latency to Top", *[f"{v['metrics']['latency_to_designated_zone']['value']:.3f}" for v in videos], "s", "UNVALIDATED_CANDIDATE"],
            ["Time on Top", *[f"{v['top_s']:.2f}" for v in videos], "s", "UNVALIDATED_CANDIDATE"],
            ["Time on Bottom", *[f"{v['bottom_s']:.2f}" for v in videos], "s", "UNVALIDATED_CANDIDATE"],
            ["Top Occupancy", *[f"{v['metrics']['zone_occupancy']['value']['TOP']*100:.2f}" for v in videos], "%", "UNVALIDATED_CANDIDATE"],
            ["Bottom Occupancy", *[f"{v['metrics']['zone_occupancy']['value']['BOTTOM']*100:.2f}" for v in videos], "%", "UNVALIDATED_CANDIDATE"],
            ["Zone Transitions (Raw Switches)", *[str(v["metrics"]["zone_transitions"]["value"]) for v in videos], "count", "UNVALIDATED_CANDIDATE (Raw)"],
            ["Reliable Transitions (Hysteresis+Dwell)", *[str(v["events"]["zone_visit_summary"]["reliable_transitions"]) if v.get("events") else "NOT AVAILABLE" for v in videos], "count", "UNVALIDATED_CANDIDATE (v2.0)"],
            ["First Genuine TOP Crossing (B->T)", *[f"{v['events']['first_entries']['first_bottom_to_top_crossing']['timestamp_s']:.2f}" if (v.get("events") and v["events"]["first_entries"]["first_bottom_to_top_crossing"]["timestamp_s"] is not None) else ("NOT AVAILABLE" if not v.get("events") else str(v["events"]["first_entries"]["first_bottom_to_top_crossing"]["status"])) for v in videos], "s", "UNVALIDATED_CANDIDATE (v2.0)"],
            ["Low-Mov Bouts (>=0.5s)", *[f"{v['metrics']['low_movement_total_duration']['value']:.2f}" for v in videos], "s", "PROVISIONAL_UNVALIDATED"],
            ["Low-Mov TOP (<15px/s)", *[f"{v['low_top_s']:.2f}" for v in videos], "s", "PROVISIONAL_UNVALIDATED"],
            ["Low-Mov BOTTOM (<15px/s)", *[f"{v['low_bottom_s']:.2f}" for v in videos], "s", "PROVISIONAL_UNVALIDATED"],
            ["Mean Speed", *[f"{v['metrics']['mean_swimming_speed']['value']:.2f}" for v in videos], "px/s", "UNVALIDATED_CANDIDATE"],
            ["Total Distance", *[f"{v['metrics']['total_tracked_distance']['value']:.2f}" for v in videos], "px", "UNVALIDATED_CANDIDATE"],
            ["Tracking Coverage", *[f"{v['quality']['detection_coverage']*100:.2f}" for v in videos], "%", "SOFTWARE_QC_METRIC"],
        ],
        [1.9, *[0.75] * len(videos), 0.55, 1.55],
    )

    # 7-10. Embedded Heatmaps, Trajectories, Occupancy, Speed Figures
    doc.add_heading(f"4. Dose {dose_number} Spatial Heatmaps, Trajectories, Occupancy & Speed", level=1)
    fig_n = 1
    for v in videos:
        doc.add_heading(f"4.{v['video_id'][-1]} {v['video_id']} ({v['filename']})", level=2)
        for fn, desc in (
            ("02_Spatial_Heatmap.png", f"Dose {dose_number} {v['video_id']} spatial heatmap ({v['width']}x{v['height']} px, divider Y={v['divider_y']} px)."),
            ("03_Swimming_Trajectory.png", f"{v['video_id']} 2D swimming trajectory (px)."),
            ("04_Swimming_Speed.png", f"{v['video_id']} swimming speed (px/s) over time (s)."),
            ("05_Zone_Occupancy.png", f"{v['video_id']} TOP vs BOTTOM frame counts."),
        ):
            _add_doc_fig(doc, v["export_dir"] / fn, fig_n, desc, 5.2)
            fig_n += 1

    # 11-13. Within-dose comparison, QC limitations, conclusions
    doc.add_heading(f"5. Within-Dose Comparison, Tracking-Quality Limitations & Conclusions", level=1)
    _add_doc_fig(doc, export_root / f"Dose_{dose_number}" / f"Dose_{dose_number}_Dashboard.png", fig_n, f"Dose {dose_number} tracking coverage overview.", 5.5)
    _add_doc_table(
        doc,
        ["Video", "QC", "Coverage", "Missing", "Gaps", ">5000px/s", "Jumps", "Multi-Cand", "Findings"],
        [[v["video_id"], v["quality"]["status"], f"{v['quality']['detection_coverage']*100:.2f}%", str(v["missing_frames"]), str(v["quality"]["invalid_tracking_interval_count"]), str(v["quality"]["implausible_speed_interval_count"]), str(v["quality"]["sudden_jump_interval_count"]), str(v["quality"]["multi_candidate_frame_count"]), "; ".join(v["quality"]["findings"]) or "None"] for v in videos],
        [0.65, 0.55, 0.65, 0.55, 0.45, 0.65, 0.45, 0.65, 2.4],
    )
    bot_vals = [v["metrics"]["zone_occupancy"]["value"]["BOTTOM"] * 100.0 for v in videos]
    spd_vals = [v["metrics"]["mean_swimming_speed"]["value"] for v in videos]
    doc.add_paragraph(
        f"Descriptive Summary (Dose {dose_number}): Video-level BOTTOM occupancy ranged from {min(bot_vals):.2f}% to {max(bot_vals):.2f}% "
        f"(mean {statistics.fmean(bot_vals):.2f}%). Mean swimming speed ranged from {min(spd_vals):.2f} to {max(spd_vals):.2f} px/s "
        f"(mean {statistics.fmean(spd_vals):.2f} px/s). All behavioral metrics are UNVALIDATED_CANDIDATE pixel-space proxies; "
        "experimental design is UNKNOWN and biological replicate counts are unconfirmed."
    )

    # 14. References
    doc.add_heading("6. Verified References", level=1)
    for ref in (
        "Bradski, G. (2000). The OpenCV Library. Dr. Dobb's Journal of Software Tools.",
        "Cachat, J., et al. (2010). Measuring behavioral and endocrine responses to novelty stress in adult zebrafish. Nature Protocols, 5(11), 1786–1799.",
        "Zivkovic, Z. (2004). Improved adaptive Gaussian mixture model for background subtraction. ICPR, 2, 28–31.",
        "Zivkovic, Z., & van der Heijden, F. (2006). Efficient adaptive density estimation per image pixel for the task of background subtraction. Pattern Recognition Letters, 27(7), 773–780.",
    ):
        doc.add_paragraph(ref, style="List Bullet")

    output_docx.parent.mkdir(parents=True, exist_ok=True)
    doc.save(output_docx)
    return output_docx


def build_final_comparison_deliverables(
    internal_root: Path,
    export_root: Path,
) -> dict[str, Path]:
    """Create all 6 DOCX/XLSX/PNG deliverables in FISH_PHD_RESULTS/Final_Conclusion/ (no PDF)."""
    cache = Path(tempfile.gettempdir()) / "fish_phd_matplotlib_cache"
    cache.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(cache))
    import cv2
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import openpyxl
    from openpyxl.chart import BarChart, Reference
    from openpyxl.utils import get_column_letter

    all_videos: list[dict[str, Any]] = []
    by_dose: dict[int, list[dict[str, Any]]] = {}
    for d in (1, 2, 3):
        recs = load_dose_video_records(internal_root, export_root, d)
        by_dose[d] = recs
        all_videos.extend(recs)

    final_dir = export_root / "Final_Conclusion"
    final_dir.mkdir(parents=True, exist_ok=True)

    # --- 1. Generate Comparison PNG Charts (03..06) ---
    doses_labels = ["Dose 1", "Dose 2", "Dose 3"]

    def _dose_means(extractor):
        return [
            statistics.fmean([extractor(v) for v in by_dose[d]]) if by_dose[d] else 0.0
            for d in (1, 2, 3)
        ]

    # 03_Speed_Comparison.png
    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    means_spd = _dose_means(lambda v: v["metrics"]["mean_swimming_speed"]["value"])
    bars = ax.bar(doses_labels, means_spd, color=["#4c72b0", "#55a868", "#c44e52"], width=0.5)
    for d_idx, d in enumerate((1, 2, 3)):
        pts = [v["metrics"]["mean_swimming_speed"]["value"] for v in by_dose[d]]
        ax.scatter([d_idx] * len(pts), pts, color="#111111", zorder=4, s=28)
    for b in bars:
        ax.annotate(f"{b.get_height():.1f}", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=9)
    ax.set_ylabel("Mean Swimming Speed (px/s)")
    ax.set_title("Descriptive Video-Level Mean Swimming Speed Across Doses (n=4 videos/dose)")
    fig.tight_layout()
    p_speed = final_dir / "03_Speed_Comparison.png"
    fig.savefig(p_speed, dpi=180)
    plt.close(fig)

    # 04_Top_Bottom_Occupancy.png
    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    top_means = _dose_means(lambda v: v["metrics"]["zone_occupancy"]["value"]["TOP"] * 100.0)
    bot_means = _dose_means(lambda v: v["metrics"]["zone_occupancy"]["value"]["BOTTOM"] * 100.0)
    xs = [0, 1, 2]
    w = 0.34
    b1 = ax.bar([x - w / 2 for x in xs], top_means, width=w, label="TOP (%)", color="#4c72b0")
    b2 = ax.bar([x + w / 2 for x in xs], bot_means, width=w, label="BOTTOM (%)", color="#c44e52")
    for b in (*b1, *b2):
        ax.annotate(f"{b.get_height():.1f}%", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=8.5)
    ax.set_xticks(xs)
    ax.set_xticklabels(doses_labels)
    ax.set_ylim(0, 105)
    ax.set_ylabel("Occupancy (% of valid detected duration)")
    ax.set_title("Descriptive TOP vs BOTTOM Zone Occupancy Across Doses")
    ax.legend()
    fig.tight_layout()
    p_occ = final_dir / "04_Top_Bottom_Occupancy.png"
    fig.savefig(p_occ, dpi=180)
    plt.close(fig)

    # 05_Low_Movement_Comparison.png
    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    lt_means = _dose_means(lambda v: v["low_top_s"])
    lb_means = _dose_means(lambda v: v["low_bottom_s"])
    b1 = ax.bar([x - w / 2 for x in xs], lt_means, width=w, label="TOP (<15 px/s)", color="#64b5cd")
    b2 = ax.bar([x + w / 2 for x in xs], lb_means, width=w, label="BOTTOM (<15 px/s)", color="#dd8452")
    for b in (*b1, *b2):
        ax.annotate(f"{b.get_height():.2f}s", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=8.5)
    ax.set_xticks(xs)
    ax.set_xticklabels(doses_labels)
    ax.set_ylabel("Provisional Low-Movement Duration (s)")
    ax.set_title("Descriptive Provisional Low-Movement (<15 px/s) by Zone Across Doses")
    ax.legend()
    fig.tight_layout()
    p_low = final_dir / "05_Low_Movement_Comparison.png"
    fig.savefig(p_low, dpi=180)
    plt.close(fig)

    # 06_Tracking_Quality_Comparison.png
    fig, ax = plt.subplots(figsize=(10, 4.8))
    labels_all = [f"D{v['dose_number']}-{v['video_id'][-3:]}" for v in all_videos]
    cov_all = [v["quality"]["detection_coverage"] * 100.0 for v in all_videos]
    colors_all = ["#2e8b57" if v["quality"]["status"] == "PASS" else "#c44e52" for v in all_videos]
    bars = ax.bar(labels_all, cov_all, color=colors_all)
    ax.axhline(90.0, linestyle="--", color="#333333", label="QC Min Coverage (90%)")
    ax.set_ylim(0, 108)
    ax.set_ylabel("Tracking Coverage (%)")
    ax.set_title("Per-Video Tracking Coverage & QC Status Across All Three Doses")
    ax.legend()
    for b in bars:
        ax.annotate(f"{b.get_height():.1f}%", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 2), textcoords="offset points", ha="center", fontsize=8)
    fig.tight_layout()
    p_qc = final_dir / "06_Tracking_Quality_Comparison.png"
    fig.savefig(p_qc, dpi=180)
    plt.close(fig)

    # --- 2. Build 01_All_Doses_Comparison.xlsx (6 sheets) ---
    st = _excel_styles()
    wb = openpyxl.Workbook()

    # Sheet 1 — ALL DOSES SUMMARY
    ws1 = wb.active
    ws1.title = "ALL DOSES SUMMARY"
    ws1["A1"] = "All Three Doses — Per-Video Behavioral & QC Summary (PRE_CROPPED_VIDEO)"
    ws1["A1"].font = st["title_font"]
    s1_headers = [
        "Dose", "Video ID", "Source filename", "Video duration (s)", "Tracking coverage (%)",
        "Latency to top (s)", "Top duration (s)", "Bottom duration (s)", "Top occupancy (%)",
        "Bottom occupancy (%)", "Zone transitions", "Low-movement duration (s)",
        "Mean speed (px/s)", "Total distance (px)", "QC status",
    ]
    for ci, h in enumerate(s1_headers, start=1):
        c = ws1.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.alignment = st["center"]
        c.border = st["border"]

    for idx, v in enumerate(all_videos, start=4):
        m = v["metrics"]
        q = v["quality"]
        vals = [
            v["dose_label"],
            v["video_id"],
            v["filename"],
            round(v["duration_s"], 3),
            round(q["detection_coverage"] * 100.0, 2),
            round(m["latency_to_designated_zone"]["value"], 3),
            round(v["top_s"], 3),
            round(v["bottom_s"], 3),
            round(m["zone_occupancy"]["value"]["TOP"] * 100.0, 2),
            round(m["zone_occupancy"]["value"]["BOTTOM"] * 100.0, 2),
            m["zone_transitions"]["value"],
            round(v["low_all_s"], 3),
            round(m["mean_swimming_speed"]["value"], 2),
            round(m["total_tracked_distance"]["value"], 2),
            q["status"],
        ]
        for ci, val in enumerate(vals, start=1):
            c = ws1.cell(row=idx, column=ci, value=val)
            c.font = st["body_font"]
            c.border = st["border"]
    last_s1_row = 3 + len(all_videos)
    for ci, w in enumerate((10, 11, 25, 16, 18, 16, 15, 16, 16, 18, 15, 20, 16, 17, 12), start=1):
        ws1.column_dimensions[get_column_letter(ci)].width = w

    # Sheet 2 — DOSE-LEVEL DESCRIPTIVE STATISTICS
    ws2 = wb.create_sheet(title="DOSE-LEVEL DESCRIPTIVE STATS")
    ws2["A1"] = "Dose-Level Descriptive Statistics (Mean, Median, Min, Max; No SE/CI/p-values)"
    ws2["A1"].font = st["title_font"]
    for ci, h in enumerate(["Dose", "Metric", "n (videos)", "Mean", "Median", "Minimum", "Maximum", "Unit", "Independence Assumed"], start=1):
        c = ws2.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]

    s2_metrics = [
        ("Tracking coverage (%)", "E", "%"),
        ("Latency to top (s)", "F", "s"),
        ("Top duration (s)", "G", "s"),
        ("Bottom duration (s)", "H", "s"),
        ("Top occupancy (%)", "I", "%"),
        ("Bottom occupancy (%)", "J", "%"),
        ("Low-movement duration (s)", "L", "s"),
        ("Mean speed (px/s)", "M", "px/s"),
        ("Total distance (px)", "N", "px"),
    ]
    r_idx = 4
    # Store row indices for charts
    chart_tbl_start = 4
    for d in (1, 2, 3):
        d_lbl = f"Dose {d}"
        matching_rows = [i for i, v in enumerate(all_videos, start=4) if v["dose_number"] == d]
        r_start, r_end = min(matching_rows), max(matching_rows)
        for m_name, col_l, unit in s2_metrics:
            rng = f"'ALL DOSES SUMMARY'!{col_l}{r_start}:{col_l}{r_end}"
            vals = [
                d_lbl,
                m_name,
                f"=COUNT({rng})",
                f"=AVERAGE({rng})",
                f"=MEDIAN({rng})",
                f"=MIN({rng})",
                f"=MAX({rng})",
                unit,
                "NO",
            ]
            for ci, val in enumerate(vals, start=1):
                c = ws2.cell(row=r_idx, column=ci, value=val)
                c.border = st["border"]
                if ci in (4, 5, 6, 7):
                    c.number_format = "0.00"
            r_idx += 1

    # Clean compact Dose-Mean pivot block on Sheet 2 for Sheet 3 charts
    piv_row = r_idx + 2
    ws2.cell(row=piv_row, column=1, value="Chart Summary Table (Dose Means)").font = st["bold_font"]
    piv_headers = ["Dose", "Top occupancy (%)", "Bottom occupancy (%)", "Mean speed (px/s)", "Low-movement (s)", "Total distance (px)", "Tracking coverage (%)"]
    for ci, h in enumerate(piv_headers, start=1):
        c = ws2.cell(row=piv_row + 1, column=ci, value=h)
        c.fill = st["sub_fill"]
        c.font = st["bold_font"]
        c.border = st["border"]
    for d_i, d in enumerate((1, 2, 3)):
        rr = piv_row + 2 + d_i
        matching_rows = [i for i, v in enumerate(all_videos, start=4) if v["dose_number"] == d]
        rs, re = min(matching_rows), max(matching_rows)
        pvals = [
            f"Dose {d}",
            f"=AVERAGE('ALL DOSES SUMMARY'!I{rs}:I{re})",
            f"=AVERAGE('ALL DOSES SUMMARY'!J{rs}:J{re})",
            f"=AVERAGE('ALL DOSES SUMMARY'!M{rs}:M{re})",
            f"=AVERAGE('ALL DOSES SUMMARY'!L{rs}:L{re})",
            f"=AVERAGE('ALL DOSES SUMMARY'!N{rs}:N{re})",
            f"=AVERAGE('ALL DOSES SUMMARY'!E{rs}:E{re})",
        ]
        for ci, val in enumerate(pvals, start=1):
            c = ws2.cell(row=rr, column=ci, value=val)
            c.border = st["border"]
            if ci > 1:
                c.number_format = "0.00"
    for ci, w in enumerate((14, 28, 12, 14, 14, 14, 14, 10, 20), start=1):
        ws2.column_dimensions[get_column_letter(ci)].width = w

    # Sheet 3 — COMPARISON CHARTS
    ws3 = wb.create_sheet(title="COMPARISON CHARTS")
    ws3["A1"] = "Cross-Dose Editable Comparison Charts"
    ws3["A1"].font = st["title_font"]
    cats_d = Reference(ws2, min_col=1, min_row=piv_row + 2, max_row=piv_row + 4)

    def _add_cmp_chart(title: str, y_lbl: str, c1: int, c2: int, anc: str) -> None:
        ch = BarChart()
        ch.title = title
        ch.y_axis.title = y_lbl
        ch.add_data(Reference(ws2, min_col=c1, max_col=c2, min_row=piv_row + 1, max_row=piv_row + 4), titles_from_data=True)
        ch.set_categories(cats_d)
        ch.width = 14
        ch.height = 7.5
        ws3.add_chart(ch, anc)

    _add_cmp_chart("Top vs Bottom Occupancy (%)", "%", 2, 3, "A3")
    _add_cmp_chart("Mean Swimming Speed (px/s)", "px/s", 4, 4, "I3")
    _add_cmp_chart("Low-Movement Duration (<15 px/s)", "Seconds (s)", 5, 5, "A19")
    _add_cmp_chart("Total Movement Distance (px)", "px", 6, 6, "I19")
    _add_cmp_chart("Tracking Coverage (%)", "%", 7, 7, "A35")

    # Sheet 4 — ORIGINAL RESEARCH METRIC FORMAT
    ws4 = wb.create_sheet(title="ORIGINAL RESEARCH METRIC FORMAT")
    ws4["A1"] = "Original Behavioral Recording Sheet Labels (No Group Labeled CONTROL)"
    ws4["A1"].font = st["title_font"]
    for ci, h in enumerate(["PARAMETER", "Dose 1 Mean", "Dose 2 Mean", "Dose 3 Mean", "Operational Definition & Clarification"], start=1):
        c = ws4.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    orig_tbl = [
        ("1. LATENCY TO ENTER TOP ZONE", *[f"=AVERAGE('ALL DOSES SUMMARY'!F{4+4*i}:F{7+4*i})" for i in range(3)], "Seconds to first valid TOP detection after 60-frame warmup (no group assigned as CONTROL)."),
        ("2. TIME SPENT ON TOP (IN SEC.)", *[f"=AVERAGE('ALL DOSES SUMMARY'!G{4+4*i}:G{7+4*i})" for i in range(3)], "Sum of valid TOP-zone timestamp intervals (UNKNOWN excluded)."),
        ("3. FREEZING ZONE", "Provisional (<15px/s): see Sheet 1/2", "Provisional (<15px/s): see Sheet 1/2", "Provisional (<15px/s): see Sheet 1/2", "Operational definition of FREEZING ZONE unconfirmed; provisional low-movement (<15 px/s) duration reported separately without claiming biological freezing."),
    ]
    for r_i, vals in enumerate(orig_tbl, start=4):
        for ci, val in enumerate(vals, start=1):
            c = ws4.cell(row=r_i, column=ci, value=val)
            c.border = st["border"]
            c.alignment = st["wrap"]
            if r_i in (4, 5) and ci in (2, 3, 4):
                c.number_format = "0.00"
    for ci, w in enumerate((34, 18, 18, 18, 65), start=1):
        ws4.column_dimensions[get_column_letter(ci)].width = w

    # Sheet 5 — QC AND MISSING METADATA
    ws5 = wb.create_sheet(title="QC AND MISSING METADATA")
    ws5["A1"] = "Quality Control, Missing Tracking Data & Missing Metadata Registry"
    ws5["A1"].font = st["title_font"]
    for ci, h in enumerate(["Dose", "Video ID", "QC Status", "Coverage (%)", "Missing Frames", "Gaps", ">5000px/s", "Jumps", "Multi-Cand", "Experimental Design / Metadata Gaps", "QC Findings"], start=1):
        c = ws5.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    for idx, v in enumerate(all_videos, start=4):
        q = v["quality"]
        vals = [
            v["dose_label"], v["video_id"], q["status"], round(q["detection_coverage"] * 100.0, 2),
            v["missing_frames"], q["invalid_tracking_interval_count"], q["implausible_speed_interval_count"],
            q["sudden_jump_interval_count"], q["multi_candidate_frame_count"],
            "design=UNKNOWN; fish_id/subject_id/tank_id/dose_concentration=null; physical cm/px calibration=null",
            "; ".join(q["findings"]) or "None",
        ]
        for ci, val in enumerate(vals, start=1):
            c = ws5.cell(row=idx, column=ci, value=val)
            c.border = st["border"]
            c.alignment = st["wrap"]
    for ci, w in enumerate((10, 11, 10, 13, 14, 8, 11, 8, 11, 48, 52), start=1):
        ws5.column_dimensions[get_column_letter(ci)].width = w

    # Sheet 6 — METHODS
    ws6 = wb.create_sheet(title="METHODS")
    ws6["A1"] = "Methods, Formulas, Units & Scientific Limitations"
    ws6["A1"].font = st["title_font"]
    for idx, (k, v) in enumerate(
        [
            ("Analysis Mode", "PRE_CROPPED_VIDEO on all 12 manually cropped videos across Dose 1, Dose 2, and Dose 3."),
            ("Zone Division", "divider_y = frame_height // 2; TOP if y < divider_y; BOTTOM if y >= divider_y; UNKNOWN when undetected or in 60-frame warmup."),
            ("Tracking Algorithm", "OpenCV MOG2 (history=500, varThreshold=50, detectShadows=False), 7x7 Gaussian blur, 5x5 morphology, largest contour >= 150 px^2 centroid."),
            ("Metric Formulas", "Speed = sqrt(dx^2 + dy^2)/dt across adjacent valid frames (px/s); Occupancy = valid zone dt / valid (TOP+BOTTOM) dt; Distance = sum of valid adjacent step distances (px)."),
            ("Statistical Guardrails", "Experimental design is UNKNOWN; biological sample size N is unestablished; no ANOVA, t-tests, SE, CI, p-values, or stress/treatment claims are computed."),
        ],
        start=3,
    ):
        c1 = ws6.cell(row=idx, column=1, value=k)
        c2 = ws6.cell(row=idx, column=2, value=v)
        c1.font = st["bold_font"]
        c2.border = st["border"]
        c1.border = st["border"]
        c2.alignment = st["wrap"]
        ws6.row_dimensions[idx].height = 36
    ws6.column_dimensions["A"].width = 26
    ws6.column_dimensions["B"].width = 105

    p_xlsx = final_dir / "01_All_Doses_Comparison.xlsx"
    wb.save(p_xlsx)

    # --- 3. Build 02_All_Doses_Research_Report.docx ---
    doc = docx.Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)
    for sec in doc.sections:
        sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Inches(0.75)

    tp = doc.add_paragraph()
    tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tr = tp.add_run("\n\nAutomated Fish Behavioral Analysis Across Three Experimental Doses")
    tr.bold = True
    tr.font.size = Pt(22)
    tr.font.color.rgb = RGBColor(31, 78, 120)
    mp = doc.add_paragraph()
    mp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    mp.add_run(
        f"Cropped-Frame Novel Tank Test (NTT) Descriptive Multi-Dose Report\n"
        f"Scope: Dose 1 (4 videos), Dose 2 (4 videos), Dose 3 (4 videos) | Total: {len(all_videos)} videos\n"
        f"Mode: PRE_CROPPED_VIDEO | Date: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
        f"fish-phd 0.1.0 | Python {platform.python_version()} | OpenCV {cv2.__version__}\n"
        "Scientific Guardrail: Descriptive Video Summaries Only — No Inferential Statistics or Treatment Claims"
    )
    doc.add_page_break()

    doc.add_heading("1. Executive Summary", level=1)
    doc.add_paragraph(
        f"All {len(all_videos)} cropped experimental videos across Dose 1 (4), Dose 2 (4), and Dose 3 (4) completed "
        "computer-vision tracking in PRE_CROPPED_VIDEO mode without runtime errors. Legacy full-frame calibration outputs "
        "were archived prior to analysis. Because experimental_design is UNKNOWN, biological sample identifiers are absent, "
        "and tracking accuracy is unvalidated against manual ground truth, all results are presented strictly as descriptive "
        "video-level summaries in pixel units."
    )

    doc.add_heading("2. Experimental Video Inventory", level=1)
    _add_doc_table(
        doc,
        ["Dose", "Video ID", "Filename", "Resolution", "Div Y", "FPS", "Frames", "Dur (s)", "QC Status"],
        [[v["dose_label"], v["video_id"], v["filename"], f"{v['width']}x{v['height']}", v["divider_y"], f"{v['fps']:.3f}", v["decoded_frames"], f"{v['duration_s']:.1f}", f"{v['quality']['status']} ({v['quality']['detection_coverage']*100:.1f}%)"] for v in all_videos],
        [0.65, 0.72, 1.45, 0.78, 0.48, 0.55, 0.55, 0.55, 1.15],
    )

    doc.add_heading("3. Software, Detection & Measurement Methodology", level=1)
    doc.add_paragraph(
        f"Python {platform.python_version()} with OpenCV {cv2.__version__} (MOG2 background subtraction, 7x7 blur, 5x5 morphology, "
        "largest external contour >= 150 px^2). For each video, divider_y = height // 2 divides the cropped water tank into "
        "TOP (y < divider_y) and BOTTOM (y >= divider_y); missing and warmup (first 60) frames are UNKNOWN and excluded from "
        "occupancy denominators. Adjacent valid displacements yield gap-aware speed (px/s) and distance (px)."
    )

    fig_n = 1
    for d in (1, 2, 3):
        doc.add_heading(f"4.{d} Dose {d} Results", level=1 if False else 2)
        d_recs = by_dose[d]
        _add_doc_table(
            doc,
            ["Video ID", "Cov (%)", "Latency (s)", "Top (s)", "Bot (s)", "Top (%)", "Bot (%)", "Low-Mov (s)", "Speed (px/s)", "Dist (px)"],
            [[v["video_id"], f"{v['quality']['detection_coverage']*100:.2f}", f"{v['metrics']['latency_to_designated_zone']['value']:.2f}", f"{v['top_s']:.1f}", f"{v['bottom_s']:.1f}", f"{v['metrics']['zone_occupancy']['value']['TOP']*100:.1f}", f"{v['metrics']['zone_occupancy']['value']['BOTTOM']*100:.1f}", f"{v['low_all_s']:.2f}", f"{v['metrics']['mean_swimming_speed']['value']:.1f}", f"{v['metrics']['total_tracked_distance']['value']:.0f}"] for v in d_recs],
            [0.72, 0.62, 0.72, 0.58, 0.58, 0.6, 0.6, 0.72, 0.85, 0.85],
        )
        for v in d_recs:
            _add_doc_fig(doc, v["export_dir"] / "02_Spatial_Heatmap.png", fig_n, f"Dose {d} {v['video_id']} spatial heatmap ({v['width']}x{v['height']} px, divider Y={v['divider_y']} px).", 4.8)
            fig_n += 1
            _add_doc_fig(doc, v["export_dir"] / "03_Swimming_Trajectory.png", fig_n, f"Dose {d} {v['video_id']} swimming trajectory (px).", 4.8)
            fig_n += 1

    doc.add_heading("5. Cross-Dose Descriptive Comparison", level=1)
    cmp_rows = []
    for d in (1, 2, 3):
        recs = by_dose[d]
        cmp_rows.append([
            f"Dose {d}",
            str(len(recs)),
            f"{statistics.fmean([v['quality']['detection_coverage']*100 for v in recs]):.2f}%",
            f"{statistics.fmean([v['metrics']['zone_occupancy']['value']['TOP']*100 for v in recs]):.2f}%",
            f"{statistics.fmean([v['metrics']['zone_occupancy']['value']['BOTTOM']*100 for v in recs]):.2f}%",
            f"{statistics.fmean([v['metrics']['mean_swimming_speed']['value'] for v in recs]):.2f}",
            f"{statistics.fmean([v['metrics']['total_tracked_distance']['value'] for v in recs]):.1f}",
            f"{statistics.fmean([v['low_all_s'] for v in recs]):.2f}",
        ])
    _add_doc_table(
        doc,
        ["Dose", "Videos", "Mean Cov", "Mean TOP", "Mean BOTTOM", "Mean Speed (px/s)", "Mean Dist (px)", "Mean Low-Mov (s)"],
        cmp_rows,
        [0.65, 0.55, 0.8, 0.8, 0.9, 1.1, 1.05, 1.0],
    )
    for p_img, cap in (
        (p_speed, "Cross-dose descriptive mean swimming speed (px/s) with per-video points."),
        (p_occ, "Cross-dose descriptive TOP vs BOTTOM zone occupancy (%)."),
        (p_low, "Cross-dose provisional low-movement (<15 px/s) duration by zone (s)."),
        (p_qc, "Per-video tracking detection coverage (%) and QC status across all 12 videos."),
    ):
        _add_doc_fig(doc, p_img, fig_n, cap, 5.5)
        fig_n += 1

    doc.add_heading("6. Tracking Quality, Discussion, Limitations & Conclusions", level=1)
    doc.add_paragraph(
        "Quality Control: Tracking coverage and jump counts varied across recordings and must be reviewed before biological "
        "interpretation. Missing experimental metadata (subject_id, fish_id, tank_id, dose_concentration), UNKNOWN experimental "
        "design, uncalibrated pixel units, and unvalidated candidate metrics prevent inferential statistical testing (no ANOVA, "
        "t-tests, p-values, or treatment/stress claims). Conclusions remain descriptive and provisional pending manual annotation "
        "validation and experimental protocol confirmation."
    )

    doc.add_heading("7. Verified References", level=1)
    for ref in (
        "Bradski, G. (2000). The OpenCV Library. Dr. Dobb's Journal of Software Tools.",
        "Cachat, J., et al. (2010). Measuring behavioral and endocrine responses to novelty stress in adult zebrafish. Nature Protocols, 5(11), 1786–1799.",
        "Zivkovic, Z. (2004). Improved adaptive Gaussian mixture model for background subtraction. ICPR, 2, 28–31.",
        "Zivkovic, Z., & van der Heijden, F. (2006). Efficient adaptive density estimation per image pixel for the task of background subtraction. Pattern Recognition Letters, 27(7), 773–780.",
    ):
        doc.add_paragraph(ref, style="List Bullet")

    p_docx = final_dir / "02_All_Doses_Research_Report.docx"
    doc.save(p_docx)
    return {
        "excel": p_xlsx,
        "docx": p_docx,
        "speed_png": p_speed,
        "occ_png": p_occ,
        "low_png": p_low,
        "qc_png": p_qc,
    }
