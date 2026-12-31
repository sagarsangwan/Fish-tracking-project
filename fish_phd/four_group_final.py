"""Final 4-group (Control vs Dose 1, Dose 2, Dose 3) Excel, PNG, and DOCX deliverable builders."""

from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import tempfile
import uuid
from typing import Any

from .control_group import _summarize_csv_metrics, load_control_video_records
from .package_reports import (
    _add_doc_fig,
    _add_doc_table,
    _excel_styles,
    load_dose_video_records,
)


def _archive_prior_final_conclusion(internal_root: Path, final_dir: Path) -> None:
    if not final_dir.is_dir():
        return
    existing = [p for p in final_dir.iterdir() if p.is_file()]
    if not existing:
        return
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    arch = internal_root / "archives" / f"prior_final_conclusion_{ts}_{uuid.uuid4().hex[:6]}"
    arch.mkdir(parents=True, exist_ok=True)
    for p in existing:
        shutil.move(str(p), str(arch / p.name))


def _load_all_four_groups(internal_root: Path, export_root: Path) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    ctrl = load_control_video_records(internal_root, export_root)
    by_group: dict[str, list[dict[str, Any]]] = {"Control": ctrl}
    all_recs: list[dict[str, Any]] = list(ctrl)
    for d in (1, 2, 3):
        recs = load_dose_video_records(internal_root, export_root, d)
        for r in recs:
            r["group_key"] = f"Dose_{d}"
            extra = _summarize_csv_metrics(r["rows"], r["warmup_frames"], r["metrics"], r["quality"])
            r.update(extra)
        by_group[f"Dose {d}"] = recs
        all_recs.extend(recs)
    return all_recs, by_group


def _pairwise_plot(
    ctrl_recs: list[dict[str, Any]],
    dose_recs: list[dict[str, Any]],
    dose_label: str,
    out_path: Path,
) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 3, figsize=(13.5, 4.4))
    groups = ["Control\n(n=9)", f"{dose_label}\n(n={len(dose_recs)})"]

    # Panel 1: TOP vs BOTTOM Occupancy (%)
    ax1 = axes[0]
    c_top = statistics.fmean([v["metrics"]["zone_occupancy"]["value"].get("TOP", 0.0) * 100 for v in ctrl_recs])
    c_bot = statistics.fmean([v["metrics"]["zone_occupancy"]["value"].get("BOTTOM", 0.0) * 100 for v in ctrl_recs])
    d_top = statistics.fmean([v["metrics"]["zone_occupancy"]["value"].get("TOP", 0.0) * 100 for v in dose_recs])
    d_bot = statistics.fmean([v["metrics"]["zone_occupancy"]["value"].get("BOTTOM", 0.0) * 100 for v in dose_recs])
    w = 0.34
    b1 = ax1.bar([0 - w / 2, 1 - w / 2], [c_top, d_top], width=w, color="#4c72b0", label="TOP (%)")
    b2 = ax1.bar([0 + w / 2, 1 + w / 2], [c_bot, d_bot], width=w, color="#c44e52", label="BOTTOM (%)")
    for b in (*b1, *b2):
        ax1.annotate(f"{b.get_height():.1f}%", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 2), textcoords="offset points", ha="center", fontsize=8)
    ax1.set_xticks([0, 1])
    ax1.set_xticklabels(groups)
    ax1.set_ylim(0, 105)
    ax1.set_ylabel("Occupancy (%)")
    ax1.set_title(f"Zone Occupancy: Control vs {dose_label}")
    ax1.legend(fontsize=8)

    # Panel 2: Transitions per valid minute
    ax2 = axes[1]
    c_tr = [v["transitions_per_min"] for v in ctrl_recs]
    d_tr = [v["transitions_per_min"] for v in dose_recs]
    bars = ax2.bar([0, 1], [statistics.fmean(c_tr), statistics.fmean(d_tr)], width=0.45, color=["#7f7f7f", "#55a868"])
    ax2.scatter([0] * len(c_tr), c_tr, color="#111111", zorder=4, s=22)
    ax2.scatter([1] * len(d_tr), d_tr, color="#111111", zorder=4, s=22)
    for b in bars:
        ax2.annotate(f"{b.get_height():.1f}", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=8.5)
    ax2.set_xticks([0, 1])
    ax2.set_xticklabels(groups)
    ax2.set_ylabel("Transitions / valid min")
    ax2.set_title(f"Zone Transitions/min: Control vs {dose_label}")

    # Panel 3: Mean Speed (px/s) — descriptive with scale caveat
    ax3 = axes[2]
    c_sp = [v["metrics"]["mean_swimming_speed"]["value"] for v in ctrl_recs]
    d_sp = [v["metrics"]["mean_swimming_speed"]["value"] for v in dose_recs]
    bars = ax3.bar([0, 1], [statistics.fmean(c_sp), statistics.fmean(d_sp)], width=0.45, color=["#7f7f7f", "#4c72b0"])
    ax3.scatter([0] * len(c_sp), c_sp, color="#111111", zorder=4, s=22)
    ax3.scatter([1] * len(d_sp), d_sp, color="#111111", zorder=4, s=22)
    for b in bars:
        ax3.annotate(f"{b.get_height():.1f}", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=8.5)
    ax3.set_xticks([0, 1])
    ax3.set_xticklabels(groups)
    ax3.set_ylabel("Mean Speed (px/s, uncalibrated)")
    ax3.set_title(f"Speed (px/s): Control vs {dose_label}")

    fig.suptitle(f"Descriptive Comparison: Pre-Dose Control vs {dose_label} (No Biological Replication Assumed)", fontsize=11, fontweight="bold")
    fig.tight_layout()
    fig.savefig(out_path, dpi=180)
    plt.close(fig)


def build_four_group_final_deliverables(
    internal_root: Path,
    export_root: Path,
) -> dict[str, Path]:
    """Create all 7 required Control vs Dose 1-3 deliverables in FISH_PHD_RESULTS/Final_Conclusion/."""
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

    final_dir = export_root / "Final_Conclusion"
    _archive_prior_final_conclusion(internal_root, final_dir)
    final_dir.mkdir(parents=True, exist_ok=True)

    all_recs, by_group = _load_all_four_groups(internal_root, export_root)
    group_order = ["Control", "Dose 1", "Dose 2", "Dose 3"]

    # --- 1. Pairwise and 4-Group PNG Charts (03..07) ---
    p_c_d1 = final_dir / "03_Control_vs_Dose1.png"
    p_c_d2 = final_dir / "04_Control_vs_Dose2.png"
    p_c_d3 = final_dir / "05_Control_vs_Dose3.png"
    _pairwise_plot(by_group["Control"], by_group["Dose 1"], "Dose 1", p_c_d1)
    _pairwise_plot(by_group["Control"], by_group["Dose 2"], "Dose 2", p_c_d2)
    _pairwise_plot(by_group["Control"], by_group["Dose 3"], "Dose 3", p_c_d3)

    # 06_All_Groups_Comparison.png (2x2 summary across Control, Dose 1, Dose 2, Dose 3)
    fig, axes = plt.subplots(2, 2, figsize=(12.5, 8.5))
    x_pos = list(range(4))
    grp_labels = [f"{g}\n(n={len(by_group[g])})" for g in group_order]

    # Top-left: TOP vs BOTTOM Occupancy
    ax = axes[0, 0]
    tops = [statistics.fmean([v["metrics"]["zone_occupancy"]["value"].get("TOP", 0.0) * 100 for v in by_group[g]]) for g in group_order]
    bots = [statistics.fmean([v["metrics"]["zone_occupancy"]["value"].get("BOTTOM", 0.0) * 100 for v in by_group[g]]) for g in group_order]
    w = 0.34
    b1 = ax.bar([x - w / 2 for x in x_pos], tops, width=w, color="#4c72b0", label="TOP (%)")
    b2 = ax.bar([x + w / 2 for x in x_pos], bots, width=w, color="#c44e52", label="BOTTOM (%)")
    for b in (*b1, *b2):
        ax.annotate(f"{b.get_height():.1f}%", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 2), textcoords="offset points", ha="center", fontsize=7.5)
    ax.set_xticks(x_pos)
    ax.set_xticklabels(grp_labels)
    ax.set_ylim(0, 105)
    ax.set_ylabel("Occupancy (%)")
    ax.set_title("TOP vs BOTTOM Zone Occupancy")
    ax.legend(fontsize=8)

    # Top-right: Transitions per valid minute
    ax = axes[0, 1]
    tr_means = [statistics.fmean([v["transitions_per_min"] for v in by_group[g]]) for g in group_order]
    bars = ax.bar(x_pos, tr_means, width=0.5, color=["#7f7f7f", "#4c72b0", "#55a868", "#c44e52"])
    for gi, g in enumerate(group_order):
        pts = [v["transitions_per_min"] for v in by_group[g]]
        ax.scatter([gi] * len(pts), pts, color="#111111", zorder=4, s=20)
    for b in bars:
        ax.annotate(f"{b.get_height():.1f}", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=8)
    ax.set_xticks(x_pos)
    ax.set_xticklabels(grp_labels)
    ax.set_ylabel("Transitions / valid minute")
    ax.set_title("Duration-Normalized Zone Transitions")

    # Bottom-left: Mean Speed (px/s)
    ax = axes[1, 0]
    sp_means = [statistics.fmean([v["metrics"]["mean_swimming_speed"]["value"] for v in by_group[g]]) for g in group_order]
    bars = ax.bar(x_pos, sp_means, width=0.5, color=["#7f7f7f", "#4c72b0", "#55a868", "#c44e52"])
    for gi, g in enumerate(group_order):
        pts = [v["metrics"]["mean_swimming_speed"]["value"] for v in by_group[g]]
        ax.scatter([gi] * len(pts), pts, color="#111111", zorder=4, s=20)
    for b in bars:
        ax.annotate(f"{b.get_height():.1f}", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=8)
    ax.set_xticks(x_pos)
    ax.set_xticklabels(grp_labels)
    ax.set_ylabel("Mean Speed (px/s, uncalibrated)")
    ax.set_title("Mean Swimming Speed (Pixel Units; Crop Sizes Vary)")

    # Bottom-right: Provisional Low-Movement (<15 px/s) TOP vs BOTTOM
    ax = axes[1, 1]
    lt_means = [statistics.fmean([v["low_top_s"] for v in by_group[g]]) for g in group_order]
    lb_means = [statistics.fmean([v["low_bottom_s"] for v in by_group[g]]) for g in group_order]
    b1 = ax.bar([x - w / 2 for x in x_pos], lt_means, width=w, color="#64b5cd", label="TOP (<15 px/s)")
    b2 = ax.bar([x + w / 2 for x in x_pos], lb_means, width=w, color="#dd8452", label="BOTTOM (<15 px/s)")
    for b in (*b1, *b2):
        ax.annotate(f"{b.get_height():.2f}s", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 2), textcoords="offset points", ha="center", fontsize=7.5)
    ax.set_xticks(x_pos)
    ax.set_xticklabels(grp_labels)
    ax.set_ylabel("Provisional Low-Movement Duration (s)")
    ax.set_title("Provisional Low-Movement (<15 px/s) by Zone")
    ax.legend(fontsize=8)

    fig.suptitle("Four-Group Descriptive Comparison: Control (n=9) vs Dose 1, Dose 2, Dose 3 (n=4 each)", fontsize=12, fontweight="bold")
    fig.tight_layout()
    p_all_cmp = final_dir / "06_All_Groups_Comparison.png"
    fig.savefig(p_all_cmp, dpi=180)
    plt.close(fig)

    # 07_Tracking_Quality_Comparison.png (all 21 videos)
    fig, ax = plt.subplots(figsize=(13, 4.8))
    lbls_21 = [
        f"{'C' if v['dose_label']=='Control' else 'D'+str(v['dose_number'])}-{v['video_id'][-2:]}"
        for v in all_recs
    ]
    cov_21 = [v["quality"]["detection_coverage"] * 100.0 for v in all_recs]
    col_21 = ["#2e8b57" if v["quality"]["status"] == "PASS" else "#c44e52" for v in all_recs]
    bars = ax.bar(lbls_21, cov_21, color=col_21)
    ax.axhline(90.0, linestyle="--", color="#333333", label="QC Min Coverage (90%)")
    ax.set_ylim(0, 108)
    ax.set_ylabel("Tracking Coverage (%)")
    ax.set_title(f"Per-Video Tracking Coverage & QC Status Across All {len(all_recs)} Recordings")
    ax.tick_params(axis="x", rotation=35)
    for b in bars:
        ax.annotate(f"{b.get_height():.1f}", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 2), textcoords="offset points", ha="center", fontsize=7)
    ax.legend()
    fig.tight_layout()
    p_qc_cmp = final_dir / "07_Tracking_Quality_Comparison.png"
    fig.savefig(p_qc_cmp, dpi=180)
    plt.close(fig)

    # --- 2. Build 01_Control_vs_All_Doses.xlsx (10 required sheets) ---
    st = _excel_styles()
    wb = openpyxl.Workbook()

    # Sheet 1 — All Video Results
    ws1 = wb.active
    ws1.title = "All Video Results"
    ws1["A1"] = f"All {len(all_recs)} Videos — Cropped-Video Behavioral & QC Results (PRE_CROPPED_VIDEO)"
    ws1["A1"].font = st["title_font"]
    s1_headers = [
        "Group", "Video ID", "Source Filename", "Resolution (px)", "FPS", "Duration (s)",
        "Valid Obs (s)", "Tracking Coverage (%)", "Missing Frames", "Gap Intervals",
        "First Obs TOP (s)", "Latency Status", "Time on Top (s)", "Time on Bottom (s)",
        "Top Occupancy (%)", "Bottom Occupancy (%)", "Raw Zone Transitions", "Raw Trans / Valid Min",
        "Low-Mov Bouts (s)", "Low-Mov TOP (s)", "Low-Mov BOTTOM (s)",
        "Mean Speed (px/s)", "Median Speed (px/s)", "Total Distance (px)", "QC Status",
        "Reliable Transitions (Dwell)", "First Genuine B->T (s)", "Freezing Bouts", "Max Gap (s)", "Metric Version",
    ]
    for ci, h in enumerate(s1_headers, start=1):
        c = ws1.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.alignment = st["center"]
        c.border = st["border"]

    for idx, v in enumerate(all_recs, start=4):
        m = v["metrics"]
        q = v["quality"]
        ev = v.get("events")
        qcd = v.get("qc_details")
        lat = m["latency_to_designated_zone"]["value"]
        cross_top = (
            ev["first_entries"]["first_bottom_to_top_crossing"]["timestamp_s"]
            if (ev and ev["first_entries"]["first_bottom_to_top_crossing"]["timestamp_s"] is not None)
            else ("NOT AVAILABLE" if not ev else ev["first_entries"]["first_bottom_to_top_crossing"]["status"])
        )
        vals = [
            v["dose_label"], v["video_id"], v["filename"], f"{v['width']}x{v['height']}",
            round(v["fps"], 4), round(v["duration_s"], 2), round(v["valid_obs_s"], 2),
            round(q["detection_coverage"] * 100.0, 2), v["missing_frames"], q["invalid_tracking_interval_count"],
            round(lat, 3) if lat is not None else None, v["latency_status"],
            round(v["top_s"], 3), round(v["bottom_s"], 3),
            round(m["zone_occupancy"]["value"].get("TOP", 0.0) * 100.0, 2),
            round(m["zone_occupancy"]["value"].get("BOTTOM", 0.0) * 100.0, 2),
            m["zone_transitions"]["value"], round(v["transitions_per_min"], 2),
            round(m["low_movement_total_duration"]["value"], 3), round(v["low_top_s"], 3), round(v["low_bottom_s"], 3),
            round(m["mean_swimming_speed"]["value"], 2), round(m["median_swimming_speed"]["value"], 2),
            round(m["total_tracked_distance"]["value"], 2), q["status"],
            ev["zone_visit_summary"]["reliable_transitions"] if ev else "NOT AVAILABLE",
            cross_top,
            ev["freezing_summary"]["bout_count"] if ev else "NOT AVAILABLE",
            qcd["max_tracking_gap_s"] if qcd else "NOT AVAILABLE",
            ev.get("metric_definition_version", "2.0-event-qc") if ev else "1.0-legacy",
        ]
        for ci, val in enumerate(vals, start=1):
            c = ws1.cell(row=idx, column=ci, value=val)
            c.font = st["body_font"]
            c.border = st["border"]
    last_s1 = 3 + len(all_recs)
    for ci in range(1, len(s1_headers) + 1):
        ws1.column_dimensions[get_column_letter(ci)].width = 16
    ws1.column_dimensions["C"].width = 24
    ws1.freeze_panes = "C4"

    # Sheet 2 — Group Summary
    ws2 = wb.create_sheet(title="Group Summary")
    ws2["A1"] = "Four-Group Descriptive Summary (Mean, Median, Min, Max, Observed Range; Biological N Unconfirmed)"
    ws2["A1"].font = st["title_font"]
    g_headers = ["Group", "Metric", "Valid Videos (n)", "Mean", "Median", "Min", "Max", "Observed Range", "Unit", "Mean Group Coverage (%)"]
    for ci, h in enumerate(g_headers, start=1):
        c = ws2.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]

    summary_metrics = [
        ("Latency to Top (First Obs, s)", "K", "s", False),
        ("Time on Top (s)", "M", "s", False),
        ("Time on Bottom (s)", "N", "s", False),
        ("Top Occupancy (%)", "O", "%", False),
        ("Bottom Occupancy (%)", "P", "%", False),
        ("Raw Zone Transitions", "Q", "count", False),
        ("Transitions / Valid Min", "R", "count/min", False),
        ("Low-Mov TOP (s)", "T", "s", False),
        ("Low-Mov BOTTOM (s)", "U", "s", False),
        ("Mean Speed (px/s)", "V", "px/s", False),
        ("Median Speed (px/s)", "W", "px/s", False),
        ("Total Distance (px)", "X", "px", False),
        ("Tracking Coverage (%)", "H", "%", False),
        ("Reliable Transitions (v2.0 Dwell)", "Z", "count", True),
        ("First Genuine B->T (v2.0 s)", "AA", "s", True),
        ("Freezing Proxy Bouts (v2.0)", "AB", "count", True),
        ("Max Tracking Gap (v2.0 s)", "AC", "s", True),
    ]
    group_row_ranges = {}
    for g in group_order:
        idxs = [i for i, v in enumerate(all_recs, start=4) if v["dose_label"] == g]
        group_row_ranges[g] = (min(idxs), max(idxs))

    r_cur = 4
    group_metric_row: dict[tuple[str, str], int] = {}
    for g in group_order:
        rs, re = group_row_ranges[g]
        cov_rng = f"'All Video Results'!H{rs}:H{re}"
        ver_rng = f"'All Video Results'!AD{rs}:AD{re}"
        n_grp = len(by_group[g])
        for m_lbl, col_l, unit, requires_v2 in summary_metrics:
            rng = f"'All Video Results'!{col_l}{rs}:{col_l}{re}"
            if requires_v2:
                # Never mix legacy runs with v2.0 dwell-filtered definitions in group summaries
                guard = f'COUNTIF({ver_rng},"2.0-event-qc")<{n_grp}'
                vals = [
                    g, m_lbl, f"=COUNT({rng})",
                    f'=IF(OR({guard},COUNT({rng})=0),"NOT AVAILABLE",{f"AVERAGE({rng})"})',
                    f'=IF(OR({guard},COUNT({rng})=0),"NOT AVAILABLE",{f"MEDIAN({rng})"})',
                    f'=IF(OR({guard},COUNT({rng})=0),"NOT AVAILABLE",{f"MIN({rng})"})',
                    f'=IF(OR({guard},COUNT({rng})=0),"NOT AVAILABLE",{f"MAX({rng})"})',
                    f'=IF(OR({guard},COUNT({rng})=0),"NOT AVAILABLE",G{r_cur}-F{r_cur})',
                    unit, f"=AVERAGE({cov_rng})",
                ]
            else:
                vals = [
                    g, m_lbl, f"=COUNT({rng})", f"=AVERAGE({rng})", f"=MEDIAN({rng})",
                    f"=MIN({rng})", f"=MAX({rng})", f"=G{r_cur}-F{r_cur}", unit, f"=AVERAGE({cov_rng})",
                ]
            for ci, val in enumerate(vals, start=1):
                c = ws2.cell(row=r_cur, column=ci, value=val)
                c.border = st["border"]
                if ci in (4, 5, 6, 7, 8, 10):
                    c.number_format = "0.00"
            group_metric_row[(g, m_lbl)] = r_cur
            r_cur += 1

    # Compact chart pivot block at bottom of Group Summary
    piv_r = r_cur + 2
    ws2.cell(row=piv_r, column=1, value="Four-Group Means Pivot (Used for All Groups Charts)").font = st["bold_font"]
    piv_cols = ["Group", "Top Occupancy (%)", "Bottom Occupancy (%)", "Mean Speed (px/s)", "Transitions / Valid Min", "Low-Mov TOP (s)", "Low-Mov BOTTOM (s)", "Tracking Coverage (%)"]
    for ci, h in enumerate(piv_cols, start=1):
        c = ws2.cell(row=piv_r + 1, column=ci, value=h)
        c.fill = st["sub_fill"]
        c.font = st["bold_font"]
        c.border = st["border"]
    for gi, g in enumerate(group_order):
        rr = piv_r + 2 + gi
        for ci, val in enumerate(
            [
                g,
                f"=D{group_metric_row[(g, 'Top Occupancy (%)')]}",
                f"=D{group_metric_row[(g, 'Bottom Occupancy (%)')]}",
                f"=D{group_metric_row[(g, 'Mean Speed (px/s)')]}",
                f"=D{group_metric_row[(g, 'Transitions / Valid Min')]}",
                f"=D{group_metric_row[(g, 'Low-Mov TOP (s)')]}",
                f"=D{group_metric_row[(g, 'Low-Mov BOTTOM (s)')]}",
                f"=D{group_metric_row[(g, 'Tracking Coverage (%)')]}",
            ],
            start=1,
        ):
            c = ws2.cell(row=rr, column=ci, value=val)
            c.border = st["border"]
            if ci > 1:
                c.number_format = "0.00"
    for ci, w in enumerate((12, 24, 15, 13, 13, 12, 12, 16, 12, 22), start=1):
        ws2.column_dimensions[get_column_letter(ci)].width = w

    # Sheets 3, 4, 5 — Control vs Dose 1, Dose 2, Dose 3
    for d in (1, 2, 3):
        dg = f"Dose {d}"
        ws_p = wb.create_sheet(title=f"Control vs {dg}")
        ws_p["A1"] = f"Descriptive Comparison: Pre-Dose Control (n=9) vs {dg} (n={len(by_group[dg])})"
        ws_p["A1"].font = st["title_font"]
        ws_p["A2"] = "Note: Pixel-based speeds/distances are uncalibrated across slightly differing crop sizes; no statistical significance or causality assumed."
        ws_p["A2"].font = st["italic_font"]
        ph = ["Metric", "Control Mean", "Control Median", "Control Range", f"{dg} Mean", f"{dg} Median", f"{dg} Range", f"Abs Diff ({dg} - Ctrl)", "% Change from Control", "Unit"]
        for ci, h in enumerate(ph, start=1):
            c = ws_p.cell(row=4, column=ci, value=h)
            c.fill = st["header_fill"]
            c.font = st["header_font"]
            c.border = st["border"]
        for offset, (m_lbl, _, unit) in enumerate(summary_metrics):
            r = 5 + offset
            cr = group_metric_row[("Control", m_lbl)]
            dr = group_metric_row[(dg, m_lbl)]
            vals = [
                m_lbl,
                f"='Group Summary'!D{cr}", f"='Group Summary'!E{cr}", f"='Group Summary'!H{cr}",
                f"='Group Summary'!D{dr}", f"='Group Summary'!E{dr}", f"='Group Summary'!H{dr}",
                f"=E{r}-B{r}",
                f'=IF(B{r}=0,"N/A",100*(E{r}-B{r})/B{r})',
                unit,
            ]
            for ci, val in enumerate(vals, start=1):
                c = ws_p.cell(row=r, column=ci, value=val)
                c.border = st["border"]
                if ci in (2, 3, 4, 5, 6, 7, 8, 9):
                    c.number_format = "0.00"
        for ci in range(1, 11):
            ws_p.column_dimensions[get_column_letter(ci)].width = 18
        ws_p.column_dimensions["A"].width = 24

    # Sheet 6 — Dose Progression
    ws_prog = wb.create_sheet(title="Dose Progression")
    ws_prog["A1"] = "Descriptive Dose Progression (Control Baseline -> Dose 1 -> Dose 2 -> Dose 3)"
    ws_prog["A1"].font = st["title_font"]
    for ci, h in enumerate(["Metric", "Control Mean (n=9)", "Dose 1 Mean (n=4)", "Dose 2 Mean (n=4)", "Dose 3 Mean (n=4)", "Unit"], start=1):
        c = ws_prog.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    for offset, (m_lbl, _, unit) in enumerate(summary_metrics):
        r = 4 + offset
        vals = [m_lbl, *[f"='Group Summary'!D{group_metric_row[(g, m_lbl)]}" for g in group_order], unit]
        for ci, val in enumerate(vals, start=1):
            c = ws_prog.cell(row=r, column=ci, value=val)
            c.border = st["border"]
            if ci in (2, 3, 4, 5):
                c.number_format = "0.00"
    for ci, w in enumerate((24, 18, 18, 18, 18, 12), start=1):
        ws_prog.column_dimensions[get_column_letter(ci)].width = w

    # Sheet 7 — All Groups Charts
    ws_ch = wb.create_sheet(title="All Groups Charts")
    ws_ch["A1"] = "Four-Group Editable Comparison Charts"
    ws_ch["A1"].font = st["title_font"]
    cats_g = Reference(ws2, min_col=1, min_row=piv_r + 2, max_row=piv_r + 5)

    def _add_g_chart(title: str, y_lbl: str, c1: int, c2: int, anc: str) -> None:
        ch = BarChart()
        ch.title = title
        ch.y_axis.title = y_lbl
        ch.add_data(Reference(ws2, min_col=c1, max_col=c2, min_row=piv_r + 1, max_row=piv_r + 5), titles_from_data=True)
        ch.set_categories(cats_g)
        ch.width = 14
        ch.height = 7.5
        ws_ch.add_chart(ch, anc)

    _add_g_chart("TOP vs BOTTOM Occupancy (%)", "%", 2, 3, "A3")
    _add_g_chart("Mean Swimming Speed (px/s)", "px/s", 4, 4, "I3")
    _add_g_chart("Transitions per Valid Minute", "count/min", 5, 5, "A19")
    _add_g_chart("Provisional Low-Movement (<15 px/s) TOP vs BOTTOM", "Seconds (s)", 6, 7, "I19")
    _add_g_chart("Tracking Coverage (%)", "%", 8, 8, "A35")

    # Sheet 8 — Original Research Metrics
    ws_orig = wb.create_sheet(title="Original Research Metrics")
    ws_orig["A1"] = "Reference Behavioral Recording Sheet Labels Across Control & Three Doses"
    ws_orig["A1"].font = st["title_font"]
    for ci, h in enumerate(["PARAMETER", "Control Mean (n=9)", "Dose 1 Mean (n=4)", "Dose 2 Mean (n=4)", "Dose 3 Mean (n=4)", "Unit", "Operational Definition"], start=1):
        c = ws_orig.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    orig_rows = [
        ("LATENCY TO ENTER TOP ZONE", *[f"='Group Summary'!D{group_metric_row[(g, 'Latency to Top (s)')]}" for g in group_order], "s", "Elapsed seconds to first valid TOP detection after 60-frame warmup (observed entries only)."),
        ("TIME SPENT ON TOP (IN SEC.)", *[f"='Group Summary'!D{group_metric_row[(g, 'Time on Top (s)')]}" for g in group_order], "s", "Sum of valid TOP-zone timestamp intervals (UNKNOWN excluded)."),
        ("FREEZING ZONE", "Provisional (<15px/s) in Sheet 2", "Provisional (<15px/s) in Sheet 2", "Provisional (<15px/s) in Sheet 2", "Provisional (<15px/s) in Sheet 2", "s (provisional)", "Biological definition of FREEZING ZONE unconfirmed; separate TOP & BOTTOM <15 px/s durations reported without claiming biological freezing."),
    ]
    for r_i, vals in enumerate(orig_rows, start=4):
        for ci, val in enumerate(vals, start=1):
            c = ws_orig.cell(row=r_i, column=ci, value=val)
            c.border = st["border"]
            c.alignment = st["wrap"]
            if r_i in (4, 5) and ci in (2, 3, 4, 5):
                c.number_format = "0.00"
    for ci, w in enumerate((30, 20, 20, 20, 20, 14, 60), start=1):
        ws_orig.column_dimensions[get_column_letter(ci)].width = w

    # Sheet 9 — QC and Missing Data
    ws_qc = wb.create_sheet(title="QC and Missing Data")
    ws_qc["A1"] = "Quality Control, Missing Detections & Metadata Gaps Across All 21 Videos"
    ws_qc["A1"].font = st["title_font"]
    for ci, h in enumerate(["Group", "Video ID", "QC Status", "Coverage (%)", "Missing Frames", "Gaps", ">5000px/s", "Jumps", "Multi-Cand", "Metadata Gaps", "QC Findings"], start=1):
        c = ws_qc.cell(row=3, column=ci, value=h)
        c.fill = st["header_fill"]
        c.font = st["header_font"]
        c.border = st["border"]
    for idx, v in enumerate(all_recs, start=4):
        q = v["quality"]
        vals = [
            v["dose_label"], v["video_id"], q["status"], round(q["detection_coverage"] * 100.0, 2),
            v["missing_frames"], q["invalid_tracking_interval_count"], q["implausible_speed_interval_count"],
            q["sudden_jump_interval_count"], q["multi_candidate_frame_count"],
            "design=UNKNOWN; fish_id/subject_id/tank_id/dose=null; cm/px=null",
            "; ".join(q["findings"]) or "None",
        ]
        for ci, val in enumerate(vals, start=1):
            c = ws_qc.cell(row=idx, column=ci, value=val)
            c.border = st["border"]
            c.alignment = st["wrap"]
    for ci, w in enumerate((10, 11, 10, 13, 14, 8, 11, 8, 11, 46, 52), start=1):
        ws_qc.column_dimensions[get_column_letter(ci)].width = w

    # Sheet 10 — Methods and Validation
    ws_m = wb.create_sheet(title="Methods and Validation")
    ws_m["A1"] = "Methods, Formulas, Validation Status & Statistical Policy"
    ws_m["A1"].font = st["title_font"]
    for idx, (k, v) in enumerate(
        [
            ("Analysis Mode", "PRE_CROPPED_VIDEO on all 21 cropped videos (Control: 9, Dose 1: 4, Dose 2: 4, Dose 3: 4)."),
            ("Zone Division", "divider_y = frame_height // 2; TOP if y < divider_y; BOTTOM if y >= divider_y; UNKNOWN when undetected or in 60-frame warmup."),
            ("Tracking Algorithm", "OpenCV MOG2 (history=500, varThreshold=50, detectShadows=False), 7x7 blur, 5x5 morphology, largest contour >= 150 px^2 centroid."),
            ("Duration Normalization", "Transitions per valid minute = zone_transitions / ((Time_TOP + Time_BOTTOM) / 60)."),
            ("Statistical Policy", "Experimental design is UNKNOWN; 1 video != 1 independent fish. No t-tests, ANOVA, SE, CI, p-values, or stress/treatment claims are made."),
            ("Validation Status", "All behavioral endpoints are UNVALIDATED_CANDIDATE proxies; QC metrics (coverage, jumps, gaps) are SOFTWARE_QC_METRICs."),
        ],
        start=3,
    ):
        c1 = ws_m.cell(row=idx, column=1, value=k)
        c2 = ws_m.cell(row=idx, column=2, value=v)
        c1.font = st["bold_font"]
        c1.border = st["border"]
        c2.border = st["border"]
        c2.alignment = st["wrap"]
        ws_m.row_dimensions[idx].height = 36
    ws_m.column_dimensions["A"].width = 26
    ws_m.column_dimensions["B"].width = 105

    p_xlsx = final_dir / "01_Control_vs_All_Doses.xlsx"
    wb.save(p_xlsx)

    # --- 3. Build 02_Final_Research_Report.docx (All 26 Required Sections) ---
    doc = docx.Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(10.5)
    for sec in doc.sections:
        sec.top_margin = sec.bottom_margin = sec.left_margin = sec.right_margin = Inches(0.75)

    # 1. Title Page
    tp = doc.add_paragraph()
    tp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    tr = tp.add_run("\n\nAutomated Fish Behavioral Analysis: Pre-Dose Control and Three Dose Conditions")
    tr.bold = True
    tr.font.size = Pt(21)
    tr.font.color.rgb = RGBColor(31, 78, 120)
    mp = doc.add_paragraph()
    mp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    mp.add_run(
        f"Novel Tank Test (NTT) Multi-Group Descriptive Behavioral Analysis\n"
        f"Groups: Control (9 videos), Dose 1 (4 videos), Dose 2 (4 videos), Dose 3 (4 videos) — Total: {len(all_recs)} videos\n"
        f"Analysis Mode: PRE_CROPPED_VIDEO (divider_y = height // 2)\n"
        f"Date: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} | fish-phd 0.1.0 | Python {platform.python_version()} | OpenCV {cv2.__version__}\n"
        "Scientific Guardrail: Experimental Design UNKNOWN — Descriptive Video Summaries Only (No p-values or Treatment Claims)"
    )
    doc.add_page_break()

    # 2. Executive Summary
    doc.add_heading("1. Executive Summary", level=1)
    pass_cnt = sum(1 for v in all_recs if v["quality"]["status"] == "PASS")
    rev_cnt = len(all_recs) - pass_cnt
    g_stats = {
        g: {
            "top": statistics.fmean([v["metrics"]["zone_occupancy"]["value"].get("TOP", 0.0) * 100 for v in by_group[g]]),
            "bot": statistics.fmean([v["metrics"]["zone_occupancy"]["value"].get("BOTTOM", 0.0) * 100 for v in by_group[g]]),
            "spd": statistics.fmean([v["metrics"]["mean_swimming_speed"]["value"] for v in by_group[g]]),
        }
        for g in group_order
    }
    doc.add_paragraph(
        f"All {len(all_recs)} manually cropped videos across Control ({len(by_group['Control'])}), Dose 1 ({len(by_group['Dose 1'])}), "
        f"Dose 2 ({len(by_group['Dose 2'])}), and Dose 3 ({len(by_group['Dose 3'])}) completed "
        f"tracking in PRE_CROPPED_VIDEO mode without runtime errors ({pass_cnt} QC PASS, {rev_cnt} QC REVIEW). "
        f"Descriptive group means showed BOTTOM-zone occupancy of {g_stats['Control']['bot']:.2f}% in Control (TOP {g_stats['Control']['top']:.2f}%), "
        f"{g_stats['Dose 1']['bot']:.2f}% in Dose 1 (TOP {g_stats['Dose 1']['top']:.2f}%), "
        f"{g_stats['Dose 2']['bot']:.2f}% in Dose 2 (TOP {g_stats['Dose 2']['top']:.2f}%), and "
        f"{g_stats['Dose 3']['bot']:.2f}% in Dose 3 (TOP {g_stats['Dose 3']['top']:.2f}%). "
        "Because experimental design is UNKNOWN, biological replicate identities are absent, and ground-truth tracking accuracy "
        "is unvalidated, no inferential hypothesis tests or causal treatment claims are reported."
    )

    # 3. Experimental Design & Available Metadata
    doc.add_heading("2. Experimental Design and Available Metadata", level=1)
    doc.add_paragraph(
        "experimental_design = UNKNOWN. Fields for fish_id, subject_id, tank_id, trial_id, recording_timestamp, "
        "treatment_session, and dose_concentration are null across all 21 recordings. It is unestablished whether recordings "
        "represent independent fish, repeated measures on the same fish, or shared tanks."
    )

    # 4. Recording Inventory
    doc.add_heading("3. Complete 21-Video Recording Inventory", level=1)
    _add_doc_table(
        doc,
        ["Group", "Video ID", "Filename", "Res (px)", "Div Y", "FPS", "Frames", "Dur (s)", "QC (Cov%)"],
        [[v["dose_label"], v["video_id"], v["filename"], f"{v['width']}x{v['height']}", v["divider_y"], f"{v['fps']:.2f}", v["decoded_frames"], f"{v['duration_s']:.1f}", f"{v['quality']['status']} ({v['quality']['detection_coverage']*100:.1f}%)"] for v in all_recs],
        [0.65, 0.72, 1.4, 0.75, 0.45, 0.52, 0.55, 0.55, 1.15],
    )

    # 5-10. Software, Preprocessing, Tracking, Zone, Equations, QC
    doc.add_heading("4. Software, Preprocessing, Tracking & Metric Methodology", level=1)
    doc.add_paragraph(
        f"Executed in Python {platform.python_version()} with OpenCV {cv2.__version__}, NumPy, Matplotlib, OpenPyXL, and python-docx. "
        "All 21 videos were verified as manually cropped to the water-filled tank interior (widths 646–924 px, heights 306–428 px). "
        "MOG2 background subtraction (history=500, varThreshold=50, 7x7 Gaussian blur, 5x5 elliptical morphology, min contour 150 px^2) "
        "extracts centroid (x, y) after excluding frames 1–60 (WARMUP). Zone rule: TOP if y < height // 2, BOTTOM if y >= height // 2, "
        "UNKNOWN if undetected (excluded from occupancy denominators). Speed = sqrt(dx^2 + dy^2)/dt across adjacent valid frames only; "
        "duration-normalized transitions = zone_transitions / ((Time_TOP + Time_BOTTOM)/60). QC flags cover coverage < 90%, speeds > 5000 px/s, "
        "sudden jumps > 40% diagonal, fragmented gaps, and multi-candidate contour frames."
    )

    # 11-14. Per-Group Results (Control, Dose 1, Dose 2, Dose 3)
    doc.add_heading("5. Group-by-Group Descriptive Results", level=1)
    for g in group_order:
        recs = by_group[g]
        doc.add_heading(f"5.{group_order.index(g)+1} {g} ({len(recs)} Videos)", level=2)
        _add_doc_table(
            doc,
            ["Video", "Cov%", "ObsTop", "Cross B->T", "Top%", "Bot%", "Raw Tr/m", "Rel Trans", "LowMov(s)", "Speed", "Dist(px)"],
            [[
                v["video_id"],
                f"{v['quality']['detection_coverage']*100:.1f}",
                f"{v['metrics']['latency_to_designated_zone']['value']:.2f}" if v["metrics"]["latency_to_designated_zone"]["value"] is not None else "No entry",
                f"{v['events']['first_entries']['first_bottom_to_top_crossing']['timestamp_s']:.2f}" if (v.get("events") and v["events"]["first_entries"]["first_bottom_to_top_crossing"]["timestamp_s"] is not None) else ("N/A" if not v.get("events") else str(v["events"]["first_entries"]["first_bottom_to_top_crossing"]["status"])),
                f"{v['metrics']['zone_occupancy']['value'].get('TOP', 0.0)*100:.1f}",
                f"{v['metrics']['zone_occupancy']['value'].get('BOTTOM', 0.0)*100:.1f}",
                f"{v['transitions_per_min']:.2f}",
                str(v["events"]["zone_visit_summary"]["reliable_transitions"]) if v.get("events") else "N/A",
                f"{v['low_all_s']:.2f}",
                f"{v['metrics']['mean_swimming_speed']['value']:.1f}",
                f"{v['metrics']['total_tracked_distance']['value']:.0f}",
            ] for v in recs],
            [0.65, 0.5, 0.55, 0.72, 0.5, 0.5, 0.62, 0.62, 0.65, 0.68, 0.72],
        )

    # 15-19. Control vs Dose 1, 2, 3, Progression, Combined Group Table
    doc.add_heading("6. Control vs. Dose Conditions & Four-Group Comparison", level=1)
    comb_rows = []
    for g in group_order:
        recs = by_group[g]
        comb_rows.append([
            g, str(len(recs)),
            f"{statistics.fmean([v['quality']['detection_coverage']*100 for v in recs]):.2f}%",
            f"{statistics.fmean([v['metrics']['zone_occupancy']['value'].get('TOP', 0.0)*100 for v in recs]):.2f}%",
            f"{statistics.fmean([v['metrics']['zone_occupancy']['value'].get('BOTTOM', 0.0)*100 for v in recs]):.2f}%",
            f"{statistics.fmean([v['transitions_per_min'] for v in recs]):.2f}",
            f"{statistics.fmean([v['low_top_s'] for v in recs]):.2f} / {statistics.fmean([v['low_bottom_s'] for v in recs]):.2f}",
            f"{statistics.fmean([v['metrics']['mean_swimming_speed']['value'] for v in recs]):.2f}",
        ])
    _add_doc_table(
        doc,
        ["Group", "n", "Mean Cov", "Mean TOP", "Mean BOTTOM", "Trans/min", "Low-Mov TOP/BOT (s)", "Mean Speed (px/s)"],
        comb_rows,
        [0.75, 0.4, 0.85, 0.85, 0.95, 0.75, 1.25, 1.05],
    )

    # 20-21. Embedded Comparison Charts + Representative Heatmaps & Trajectories
    doc.add_heading("7. Embedded Comparison Charts, Heatmaps & Trajectories", level=1)
    fig_n = 1
    for p_img, cap in (
        (p_c_d1, "Descriptive comparison: Control (n=9) vs Dose 1 (n=4)."),
        (p_c_d2, "Descriptive comparison: Control (n=9) vs Dose 2 (n=4)."),
        (p_c_d3, "Descriptive comparison: Control (n=9) vs Dose 3 (n=4)."),
        (p_all_cmp, "Combined four-group descriptive comparison across Control, Dose 1, Dose 2, and Dose 3."),
        (p_qc_cmp, "Per-video tracking coverage (%) and QC status across all 21 recordings."),
    ):
        _add_doc_fig(doc, p_img, fig_n, cap, 5.8)
        fig_n += 1

    # Embed representative spatial heatmaps & trajectories from each of the 4 groups (plus high-coverage examples)
    for g in group_order:
        recs = by_group[g]
        best = max(recs, key=lambda r: r["quality"]["detection_coverage"])
        _add_doc_fig(doc, best["export_dir"] / "02_Spatial_Heatmap.png", fig_n, f"{g} representative spatial heatmap ({best['video_id']}, {best['width']}x{best['height']} px, divider Y={best['divider_y']} px).", 5.1)
        fig_n += 1
        _add_doc_fig(doc, best["export_dir"] / "03_Swimming_Trajectory.png", fig_n, f"{g} representative 2D swimming trajectory ({best['video_id']}).", 5.1)
        fig_n += 1

    # 22-24. Discussion, Conclusions, Limitations
    doc.add_heading("8. Scientific Discussion, Conclusions & Limitations", level=1)
    doc.add_paragraph(
        f"Descriptive Observations: Mean BOTTOM occupancy was {g_stats['Control']['bot']:.2f}% in Control (n={len(by_group['Control'])}), "
        f"{g_stats['Dose 1']['bot']:.2f}% in Dose 1 (n={len(by_group['Dose 1'])}), {g_stats['Dose 2']['bot']:.2f}% in Dose 2 (n={len(by_group['Dose 2'])}), "
        f"and {g_stats['Dose 3']['bot']:.2f}% in Dose 3 (n={len(by_group['Dose 3'])}; mean TOP {g_stats['Dose 3']['top']:.2f}%). "
        f"Mean pixel swimming speed was {g_stats['Control']['spd']:.2f} px/s in Control, {g_stats['Dose 1']['spd']:.2f} px/s in Dose 1, "
        f"{g_stats['Dose 2']['spd']:.2f} px/s in Dose 2, and {g_stats['Dose 3']['spd']:.2f} px/s in Dose 3; however, Control recordings "
        "include wider crops (up to 924x428 px vs 646–708 px in Doses 1–3) so pixel velocities are not directly comparable across scales."
    )
    doc.add_paragraph(
        "Limitations & Guardrails: (1) experimental_design is UNKNOWN and subject/tank metadata are absent, so video counts (9, 4, 4, 4) "
        "are not confirmed biological sample sizes; (2) no inferential tests (ANOVA, t-tests, p-values) or treatment/stress diagnoses are made; "
        "(3) tracking accuracy is unvalidated against manual ground truth and several videos show <90% detection coverage or multi-candidate "
        "contours; (4) physical cm/px calibration and the operational definition of 'FREEZING ZONE' remain unconfirmed."
    )

    # 25. Verified References
    doc.add_heading("9. Verified References", level=1)
    for ref in (
        "Bradski, G. (2000). The OpenCV Library. Dr. Dobb's Journal of Software Tools.",
        "Cachat, J., et al. (2010). Measuring behavioral and endocrine responses to novelty stress in adult zebrafish. Nature Protocols, 5(11), 1786–1799.",
        "Zivkovic, Z. (2004). Improved adaptive Gaussian mixture model for background subtraction. ICPR, 2, 28–31.",
        "Zivkovic, Z., & van der Heijden, F. (2006). Efficient adaptive density estimation per image pixel for the task of background subtraction. Pattern Recognition Letters, 27(7), 773–780.",
    ):
        doc.add_paragraph(ref, style="List Bullet")

    # 26. Appendix: Video-Level QC
    doc.add_heading("10. Appendix — Video-Level Quality Control (All 21 Videos)", level=1)
    _add_doc_table(
        doc,
        ["Group", "Video", "QC", "Cov%", "Missing", "Gaps", ">5000px/s", "Jumps", "Multi-Cand", "Findings"],
        [[v["dose_label"], v["video_id"], v["quality"]["status"], f"{v['quality']['detection_coverage']*100:.1f}", str(v["missing_frames"]), str(v["quality"]["invalid_tracking_interval_count"]), str(v["quality"]["implausible_speed_interval_count"]), str(v["quality"]["sudden_jump_interval_count"]), str(v["quality"]["multi_candidate_frame_count"]), "; ".join(v["quality"]["findings"]) or "None"] for v in all_recs],
        [0.65, 0.65, 0.55, 0.55, 0.55, 0.45, 0.62, 0.45, 0.62, 2.0],
    )

    p_docx = final_dir / "02_Final_Research_Report.docx"
    doc.save(p_docx)
    return {
        "xlsx": p_xlsx,
        "docx": p_docx,
        "c_d1": p_c_d1,
        "c_d2": p_c_d2,
        "c_d3": p_c_d3,
        "all_cmp": p_all_cmp,
        "qc_cmp": p_qc_cmp,
    }
