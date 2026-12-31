"""Per-video scientific plots, behavioral event timelines, normalized depth, and QC contact sheets."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
from typing import Any


def _setup_matplotlib():
    cache = Path(tempfile.gettempdir()) / "fish_phd_matplotlib_cache"
    cache.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(cache))
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def _plot_broken_series(ax, rows: list[dict[str, Any]], y_extractor, *, color: str = "#2b5c8f", linewidth: float = 0.85, label: str | None = None) -> bool:
    """Plot continuous detected segments, breaking lines across missing-detection gaps."""
    xs_seg: list[float] = []
    ys_seg: list[float] = []
    prev_frame: int | None = None
    plotted = False
    first_lbl = label
    for row in rows:
        fn = int(row["frame"])
        val = y_extractor(row)
        valid = row.get("x") is not None and row.get("y") is not None and val is not None
        if not valid:
            if xs_seg:
                ax.plot(xs_seg, ys_seg, color=color, linewidth=linewidth, label=first_lbl)
                first_lbl = None
                plotted = True
                xs_seg, ys_seg = [], []
            prev_frame = None
            continue
        if prev_frame is not None and fn != prev_frame + 1 and xs_seg:
            ax.plot(xs_seg, ys_seg, color=color, linewidth=linewidth, label=first_lbl)
            first_lbl = None
            plotted = True
            xs_seg, ys_seg = [], []
        xs_seg.append(float(row["timestamp_seconds"]))
        ys_seg.append(float(val))
        prev_frame = fn
    if xs_seg:
        ax.plot(xs_seg, ys_seg, color=color, linewidth=linewidth, label=first_lbl)
        plotted = True
    return plotted


def generate_video_figures(
    records: list[dict[str, Any]],
    output_dir: Path,
    *,
    frame_width: int,
    frame_height: int,
    divider_y: int,
    analysis_mode: str = "PRE_CROPPED_VIDEO",
    events_payload: dict[str, Any] | None = None,
    source_name: str = "",
) -> list[str]:
    """Generate existing figures (02-06) plus extended behavioral/temporal/QC charts (10-15)."""
    plt = _setup_matplotlib()
    from matplotlib.patches import Patch

    valid = [row for row in records if row.get("x") is not None and row.get("y") is not None]
    times = [float(row["timestamp_seconds"]) for row in valid]
    xs = [float(row["x"]) for row in valid]
    ys = [float(row["y"]) for row in valid]
    speed_rows = [row for row in records if row.get("speed") is not None]

    top_label = "TOP" if analysis_mode == "PRE_CROPPED_VIDEO" else "Top"
    bottom_label = "BOTTOM" if analysis_mode == "PRE_CROPPED_VIDEO" else "Bottom"
    counts = {
        top_label: sum(str(row.get("zone", "")).upper() == "TOP" for row in valid),
        bottom_label: sum(str(row.get("zone", "")).upper() == "BOTTOM" for row in valid),
    }

    top_text_y = max(frame_height * 0.06, divider_y * 0.5)
    bottom_text_y = min(frame_height * 0.94, divider_y + (frame_height - divider_y) * 0.5)
    text_x = frame_width * 0.02
    src_tag = f" | {source_name}" if source_name else ""

    # --- Existing 5 figures ---
    figure, axes = plt.subplots(2, 2, figsize=(13, 8))
    trajectory, depth, speed_axis, zones = axes.flat
    if valid:
        trajectory.plot(xs, ys, linewidth=0.7, color="#2b5c8f")
        trajectory.scatter(xs[0], ys[0], color="green", label="First valid", zorder=3)
        trajectory.scatter(xs[-1], ys[-1], color="darkred", label="Last valid", zorder=3)
        _plot_broken_series(depth, records, lambda r: r.get("y"), color="#2b5c8f", linewidth=0.8)
    else:
        trajectory.text(0.5, 0.5, "No valid centroids", ha="center", va="center", transform=trajectory.transAxes)
        depth.text(0.5, 0.5, "No valid centroids", ha="center", va="center", transform=depth.transAxes)
    for axis in (trajectory, depth):
        axis.axhline(divider_y, linestyle="--", color="crimson", label=f"Zone divider (Y={divider_y})")
        axis.set_ylim(frame_height, 0)
    trajectory.set_xlim(0, frame_width)
    trajectory.text(text_x, top_text_y, "TOP ZONE", color="#1b7837", fontsize=8, fontweight="bold", alpha=0.85)
    trajectory.text(text_x, bottom_text_y, "BOTTOM ZONE", color="#1b7837", fontsize=8, fontweight="bold", alpha=0.85)
    trajectory.set_title("Tracked centroid trajectory")
    trajectory.set_xlabel("X (pixels)")
    trajectory.set_ylabel("Y (pixels)")
    trajectory.legend(loc="best")
    depth.set_title("Vertical position over exact video time")
    depth.set_xlabel("Time (seconds)")
    depth.set_ylabel("Y (pixels)")
    if speed_rows:
        speed_axis.plot(
            [float(row["timestamp_seconds"]) for row in speed_rows],
            [float(row["speed"]) for row in speed_rows],
            linewidth=0.7,
            color="#333333",
        )
    else:
        speed_axis.text(0.5, 0.5, "No valid adjacent intervals", ha="center", va="center", transform=speed_axis.transAxes)
    speed_axis.set_title("Gap-aware swimming speed")
    speed_axis.set_xlabel("Time (seconds)")
    speed_axis.set_ylabel("Speed (pixel units/second unless calibrated)")
    zones.bar(counts.keys(), counts.values(), color=["#4c72b0", "#c44e52"])
    zones.set_title("Valid detected frames by zone")
    zones.set_ylabel("Frame count")
    figure.tight_layout()
    dashboard = output_dir / "behavior_dashboard.png"
    figure.savefig(dashboard, dpi=180)
    plt.close(figure)

    heatmap_figure, heatmap_axis = plt.subplots(figsize=(9, 6))
    if valid:
        histogram = heatmap_axis.hist2d(
            xs,
            ys,
            bins=35,
            range=[[0, frame_width], [0, frame_height]],
            cmap="YlOrRd",
        )
        heatmap_figure.colorbar(histogram[3], ax=heatmap_axis, label="Valid detected frame count")
    else:
        heatmap_axis.text(0.5, 0.5, "No valid centroids", ha="center", va="center", transform=heatmap_axis.transAxes)
    heatmap_axis.axhline(divider_y, linestyle="--", color="black", label=f"Zone divider (Y={divider_y})")
    heatmap_axis.set_xlim(0, frame_width)
    heatmap_axis.set_ylim(frame_height, 0)
    heatmap_axis.text(text_x, top_text_y, "TOP ZONE", color="#006400", fontsize=9, fontweight="bold")
    heatmap_axis.text(text_x, bottom_text_y, "BOTTOM ZONE", color="#006400", fontsize=9, fontweight="bold")
    heatmap_axis.set_title(f"Spatial detection density ({frame_width}x{frame_height}, divider Y={divider_y}){src_tag}")
    heatmap_axis.set_xlabel("X (pixels)")
    heatmap_axis.set_ylabel("Y (pixels)")
    heatmap_axis.legend(loc="best")
    heatmap_figure.tight_layout()
    heatmap = output_dir / "spatial_heatmap.png"
    heatmap_figure.savefig(heatmap, dpi=180)
    plt.close(heatmap_figure)

    traj_fig, traj_ax = plt.subplots(figsize=(8, 6))
    if valid:
        traj_ax.plot(xs, ys, linewidth=0.8, color="#2b5c8f")
        traj_ax.scatter(xs[0], ys[0], color="green", label="Start", zorder=3)
        traj_ax.scatter(xs[-1], ys[-1], color="darkred", label="End", zorder=3)
    else:
        traj_ax.text(0.5, 0.5, "No valid centroids", ha="center", va="center", transform=traj_ax.transAxes)
    traj_ax.axhline(divider_y, linestyle="--", color="crimson", label=f"Zone divider (Y={divider_y})")
    traj_ax.set_xlim(0, frame_width)
    traj_ax.set_ylim(frame_height, 0)
    traj_ax.text(text_x, top_text_y, "TOP ZONE", color="#1b7837", fontsize=9, fontweight="bold")
    traj_ax.text(text_x, bottom_text_y, "BOTTOM ZONE", color="#1b7837", fontsize=9, fontweight="bold")
    traj_ax.set_title(f"Fish Swimming Trajectory (divider Y={divider_y}){src_tag}")
    traj_ax.set_xlabel("X coordinate (pixels)")
    traj_ax.set_ylabel("Y coordinate (pixels)")
    traj_ax.legend(loc="best")
    traj_fig.tight_layout()
    traj_path = output_dir / "trajectory.png"
    traj_fig.savefig(traj_path, dpi=180)
    plt.close(traj_fig)

    vel_fig, vel_ax = plt.subplots(figsize=(9, 4.5))
    if speed_rows:
        vel_ax.plot(
            [float(row["timestamp_seconds"]) for row in speed_rows],
            [float(row["speed"]) for row in speed_rows],
            linewidth=0.8,
            color="#2b5c8f",
        )
    else:
        vel_ax.text(0.5, 0.5, "No valid speed data", ha="center", va="center", transform=vel_ax.transAxes)
    vel_ax.set_title(f"Instantaneous Swimming Speed Over Time{src_tag}")
    vel_ax.set_xlabel("Video Time (seconds)")
    vel_ax.set_ylabel("Speed (pixels/s unless calibrated)")
    vel_fig.tight_layout()
    vel_path = output_dir / "velocity_plot.png"
    vel_fig.savefig(vel_path, dpi=180)
    plt.close(vel_fig)

    zone_fig, zone_ax = plt.subplots(figsize=(6, 4.5))
    zone_ax.bar(counts.keys(), counts.values(), color=["#4c72b0", "#c44e52"], width=0.45)
    zone_ax.set_title(f"Spatial Zone Occupancy (Detected Frames){src_tag}")
    zone_ax.set_ylabel("Frame Count")
    zone_fig.tight_layout()
    zone_path = output_dir / "zone_occupancy.png"
    zone_fig.savefig(zone_path, dpi=180)
    plt.close(zone_fig)

    generated = [dashboard.name, heatmap.name, traj_path.name, vel_path.name, zone_path.name]
    if events_payload is None:
        return generated

    # --- Extended Behavioral, Temporal, & Depth Charts (10..15) ---
    scored_t0 = float(records[0]["timestamp_seconds"]) if records else 0.0
    scored_t1 = float(records[-1]["timestamp_seconds"]) if records else 1.0
    qc_det = events_payload.get("qc_details", {})
    missing_ints = qc_det.get("missing_intervals", [])

    # 10_Behavior_Over_Time.png (internal filename behavior_over_time.png)
    windows = events_payload.get("temporal_windows", [])
    fig_w, ax_w = plt.subplots(2, 2, figsize=(13, 8))
    a1, a2, a3, a4 = ax_w.flat
    if windows:
        w_lbls = [f"{int(w['start_s'])}-{int(w['end_s'])}s" for w in windows]
        wx = list(range(len(windows)))
        top_pcts = [w["top_occupancy_pct"] if w["top_occupancy_pct"] is not None else 0.0 for w in windows]
        bot_pcts = [w["bottom_occupancy_pct"] if w["bottom_occupancy_pct"] is not None else 0.0 for w in windows]
        a1.bar([i - 0.18 for i in wx], top_pcts, width=0.35, label="TOP (%)", color="#4c72b0")
        a1.bar([i + 0.18 for i in wx], bot_pcts, width=0.35, label="BOTTOM (%)", color="#c44e52")
        a1.set_xticks(wx)
        a1.set_xticklabels(w_lbls, rotation=35, ha="right", fontsize=8)
        a1.set_ylim(0, 108)
        a1.set_ylabel("Occupancy (%)")
        a1.set_title("TOP vs BOTTOM Occupancy Over Time Windows")
        a1.legend(loc="best")

        spds = [w["mean_speed_px_s"] if w["mean_speed_px_s"] is not None else 0.0 for w in windows]
        dists = [w["distance_px"] for w in windows]
        a2.plot(wx, spds, marker="o", color="#2b5c8f", label="Mean Speed (px/s)")
        a2.set_xticks(wx)
        a2.set_xticklabels(w_lbls, rotation=35, ha="right", fontsize=8)
        a2.set_ylabel("Mean Speed (px/s)", color="#2b5c8f")
        a2_r = a2.twinx()
        a2_r.bar(wx, dists, alpha=0.25, color="#55a868", label="Distance (px)")
        a2_r.set_ylabel("Distance (px)", color="#2e7d32")
        a2.set_title("Mean Speed & Tracked Distance per Window")

        low_durs = [w["low_movement_duration_s"] for w in windows]
        entries = [w["zone_entries"] for w in windows]
        a3.bar(wx, low_durs, color="#dd8452", alpha=0.85, label="Low-Move Proxy (s)")
        a3.set_xticks(wx)
        a3.set_xticklabels(w_lbls, rotation=35, ha="right", fontsize=8)
        a3.set_ylim(0, max(0.5, max(low_durs + [0.0]) * 1.25))
        a3.set_ylabel("Provisional Low-Move (s)")
        a3_r = a3.twinx()
        a3_r.plot(wx, entries, marker="s", color="#111111", label="Reliable Zone Entries")
        a3_r.set_ylim(0, max(1.0, max(entries + [0]) * 1.25))
        a3_r.set_ylabel("Reliable Crossings (count)")
        a3.set_title("Low-Movement Proxy & Reliable Zone Entries")

        covs = [w["tracking_coverage_pct"] for w in windows]
        a4.bar(wx, covs, color=["#2e8b57" if c >= 90.0 else "#c44e52" for c in covs])
        a4.axhline(90.0, linestyle="--", color="#333333", label="QC 90% threshold")
        a4.set_xticks(wx)
        a4.set_xticklabels(w_lbls, rotation=35, ha="right", fontsize=8)
        a4.set_ylim(0, 108)
        a4.set_ylabel("Tracking Coverage (%)")
        a4.set_title("Detection Coverage per Time Window")
        a4.legend(loc="best")
    else:
        for ax in (a1, a2, a3, a4):
            ax.text(0.5, 0.5, "No temporal window data", ha="center", va="center", transform=ax.transAxes)
    win_sec = events_payload.get("parameters", {}).get("temporal_window_seconds", 30.0)
    fig_w.suptitle(f"Temporal Behavioral Profile ({win_sec:.0f}s Windows){src_tag}", fontsize=13, fontweight="bold")
    fig_w.tight_layout()
    p_bot = output_dir / "behavior_over_time.png"
    fig_w.savefig(p_bot, dpi=180)
    plt.close(fig_w)
    generated.append(p_bot.name)

    # 11_Zone_Occupancy_Timeline.png (zone_occupancy_timeline.png)
    fig_zt, ax_zt = plt.subplots(figsize=(11, 4.2))
    visits = events_payload.get("zone_visits", [])
    for v in visits:
        col = "#4c72b0" if v["zone"] == "TOP" else "#c44e52"
        y0 = 1.05 if v["zone"] == "TOP" else 0.05
        dur = max(0.05, float(v["exit_timestamp_s"]) - float(v["entry_timestamp_s"]))
        ax_zt.broken_barh([(float(v["entry_timestamp_s"]), dur)], (y0, 0.8), facecolors=col, alpha=0.82)
    for mi in missing_ints:
        dur = max(0.05, float(mi["end_timestamp_s"]) - float(mi["start_timestamp_s"]))
        ax_zt.broken_barh([(float(mi["start_timestamp_s"]), dur)], (0.0, 2.0), facecolors="#cccccc", hatch="//", edgecolor="#777777", alpha=0.6)
    fe = events_payload.get("first_entries", {})
    ft_cross = fe.get("first_bottom_to_top_crossing", {}).get("timestamp_s")
    fb_cross = fe.get("first_top_to_bottom_crossing", {}).get("timestamp_s")
    if ft_cross is not None:
        ax_zt.axvline(ft_cross, color="#0b5394", linestyle="--", linewidth=1.6, label=f"First B->T Crossing ({ft_cross:.2f}s)")
    if fb_cross is not None:
        ax_zt.axvline(fb_cross, color="#990000", linestyle=":", linewidth=1.6, label=f"First T->B Crossing ({fb_cross:.2f}s)")
    ax_zt.set_xlim(scored_t0, max(scored_t0 + 0.1, scored_t1))
    ax_zt.set_ylim(0, 2.0)
    ax_zt.set_yticks([0.45, 1.45])
    ax_zt.set_yticklabels(["BOTTOM ZONE", "TOP ZONE"])
    ax_zt.set_xlabel("Video Time (seconds)")
    ax_zt.set_title(f"Stabilized Zone Occupancy & Crossing Timeline{src_tag}")
    legend_handles = [
        Patch(facecolor="#4c72b0", label="TOP Visit"),
        Patch(facecolor="#c44e52", label="BOTTOM Visit"),
        Patch(facecolor="#cccccc", hatch="//", edgecolor="#777777", label="Missing / UNKNOWN Gap"),
    ]
    handles, labels = ax_zt.get_legend_handles_labels()
    ax_zt.legend(handles=legend_handles + handles, loc="upper right", fontsize=8, ncol=2)
    fig_zt.tight_layout()
    p_zt = output_dir / "zone_occupancy_timeline.png"
    fig_zt.savefig(p_zt, dpi=180)
    plt.close(fig_zt)
    generated.append(p_zt.name)

    # 12_Freezing_Events_Timeline.png (freezing_events_timeline.png)
    fig_ft, ax_ft = plt.subplots(figsize=(11, 4.2))
    bouts = events_payload.get("freezing_events", [])
    fs = events_payload.get("freezing_summary", {})
    for mi in missing_ints:
        dur = max(0.05, float(mi["end_timestamp_s"]) - float(mi["start_timestamp_s"]))
        ax_ft.broken_barh([(float(mi["start_timestamp_s"]), dur)], (0.0, 2.0), facecolors="#d9d9d9", hatch="xx", edgecolor="#666666", alpha=0.65)
    for b in bouts:
        col = "#4c72b0" if b["predominant_zone"] == "TOP" else "#c44e52"
        y0 = 1.05 if b["predominant_zone"] == "TOP" else 0.05
        dur = max(0.05, float(b["duration_s"]))
        ax_ft.broken_barh([(float(b["start_timestamp_s"]), dur)], (y0, 0.8), facecolors=col, edgecolor="#111111", linewidth=0.6)
    if not bouts:
        ax_ft.text(0.5, 0.5, "No qualifying low-movement proxy bouts detected", ha="center", va="center", transform=ax_ft.transAxes, fontsize=10, bbox={"facecolor": "white", "alpha": 0.85})
    ax_ft.set_xlim(scored_t0, max(scored_t0 + 0.1, scored_t1))
    ax_ft.set_ylim(0, 2.0)
    ax_ft.set_yticks([0.45, 1.45])
    ax_ft.set_yticklabels(["BOTTOM ZONE", "TOP ZONE"])
    ax_ft.set_xlabel("Video Time (seconds)")
    ax_ft.set_title(
        f"PROVISIONAL Low-Movement / Freezing Proxy Timeline (<{fs.get('low_speed_threshold_px_s', 15.0):.1f} px/s, "
        f">={fs.get('minimum_bout_seconds', 0.5):.2f}s){src_tag}\n"
        f"Bouts: {fs.get('bout_count', 0)} | Total: {fs.get('total_duration_s', 0.0):.2f}s | "
        f"Mean: {fs.get('mean_bout_duration_s', 0.0):.2f}s | Max: {fs.get('max_bout_duration_s', 0.0):.2f}s"
    )
    ax_ft.legend(
        handles=[
            Patch(facecolor="#4c72b0", edgecolor="#111111", label="Low-Mov Bout (Predom TOP)"),
            Patch(facecolor="#c44e52", edgecolor="#111111", label="Low-Mov Bout (Predom BOTTOM)"),
            Patch(facecolor="#d9d9d9", hatch="xx", edgecolor="#666666", label="Missing Detection (NOT Freezing)"),
        ],
        loc="upper right",
        fontsize=8,
    )
    fig_ft.tight_layout()
    p_ft = output_dir / "freezing_events_timeline.png"
    fig_ft.savefig(p_ft, dpi=180)
    plt.close(fig_ft)
    generated.append(p_ft.name)

    # 13_First_Zone_Entry.png (first_zone_entry.png)
    fig_fe, ax_fe = plt.subplots(figsize=(8.8, 4.4))
    items = [
        ("First Observed TOP", fe.get("first_observed_top", {}), "#4c72b0"),
        ("First Observed BOTTOM", fe.get("first_observed_bottom", {}), "#c44e52"),
        ("First Crossing BOTTOM -> TOP", fe.get("first_bottom_to_top_crossing", {}), "#1f78b4"),
        ("First Crossing TOP -> BOTTOM", fe.get("first_top_to_bottom_crossing", {}), "#b22222"),
    ]
    y_pos = list(range(len(items)))
    vals = [float(info["timestamp_s"]) if info.get("timestamp_s") is not None else 0.0 for _, info, _ in items]
    cols_fe = [col if info.get("timestamp_s") is not None else "#bdbdbd" for _, info, col in items]
    ax_fe.barh(y_pos, vals, color=cols_fe, height=0.52)
    max_x = max([v for v in vals if v > 0] + [1.0]) * 1.32
    ax_fe.set_xlim(0, max_x)
    for idx_i, (_, info, _) in enumerate(items):
        ts_val = info.get("timestamp_s")
        st_lbl = info.get("status", "UNKNOWN")
        txt = f"{ts_val:.2f} s ({st_lbl})" if ts_val is not None else st_lbl
        ax_fe.text((ts_val if ts_val is not None else 0.0) + max_x * 0.02, idx_i, txt, va="center", fontsize=9)
    ax_fe.set_yticks(y_pos)
    ax_fe.set_yticklabels([lbl for lbl, _, _ in items])
    ax_fe.invert_yaxis()
    ax_fe.set_xlabel("Video Time (seconds)")
    ax_fe.set_title(
        f"First Observed Occupancy vs First Genuine Crossing\nInit Zone: {fe.get('initial_stable_zone', 'UNKNOWN')}{src_tag}",
        fontsize=10.5,
    )
    fig_fe.tight_layout()
    p_fe = output_dir / "first_zone_entry.png"
    fig_fe.savefig(p_fe, dpi=180)
    plt.close(fig_fe)
    generated.append(p_fe.name)

    # 14_Freezing_By_Zone.png (freezing_by_zone.png)
    fig_fz, axes_fz = plt.subplots(1, 2, figsize=(9.5, 4.3))
    z_names = ["TOP", "BOTTOM"]
    z_durs = [float(fs.get("duration_in_top_s", 0.0)), float(fs.get("duration_in_bottom_s", 0.0))]
    z_cnts = [int(fs.get("bouts_predominantly_top", 0)), int(fs.get("bouts_predominantly_bottom", 0))]
    b_d = axes_fz[0].bar(z_names, z_durs, color=["#4c72b0", "#c44e52"], width=0.45)
    for b in b_d:
        axes_fz[0].annotate(f"{b.get_height():.2f}s", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=9)
    axes_fz[0].set_ylim(0, max(1.0, max(z_durs) * 1.2))
    axes_fz[0].set_ylabel("Duration (seconds)")
    axes_fz[0].set_title("Total Low-Movement Duration by Zone")
    b_c = axes_fz[1].bar(z_names, z_cnts, color=["#4c72b0", "#c44e52"], width=0.45)
    for b in b_c:
        axes_fz[1].annotate(f"{int(b.get_height())}", (b.get_x() + b.get_width() / 2, b.get_height()), xytext=(0, 3), textcoords="offset points", ha="center", fontsize=9)
    axes_fz[1].set_ylim(0, max(1.0, max(z_cnts) * 1.2))
    axes_fz[1].set_ylabel("Qualifying Bout Count")
    axes_fz[1].set_title("Qualifying Bouts by Predominant Zone")
    fig_fz.suptitle(
        f"PROVISIONAL Low-Movement / Freezing Proxy by Zone (Total {fs.get('total_duration_s', 0.0):.2f}s, {fs.get('bout_count', 0)} bouts){src_tag}",
        fontsize=11,
        fontweight="bold",
    )
    fig_fz.tight_layout()
    p_fz = output_dir / "freezing_by_zone.png"
    fig_fz.savefig(p_fz, dpi=180)
    plt.close(fig_fz)
    generated.append(p_fz.name)

    # 15_Normalized_Depth_Over_Time.png (normalized_depth_over_time.png)
    fig_nd, ax_nd = plt.subplots(figsize=(10.5, 4.4))
    has_depth = _plot_broken_series(
        ax_nd,
        records,
        lambda r: (100.0 * float(r["y"]) / float(frame_height)) if (r.get("y") is not None and frame_height > 0) else None,
        color="#1f4e78",
        linewidth=0.8,
        label="Normalized Depth (%)",
    )
    for mi in missing_ints:
        ax_nd.axvspan(float(mi["start_timestamp_s"]), float(mi["end_timestamp_s"]), color="#d9d9d9", alpha=0.5)
    if not has_depth:
        ax_nd.text(0.5, 0.5, "No valid centroid depth samples", ha="center", va="center", transform=ax_nd.transAxes)
    ax_nd.axhline(50.0, linestyle="--", color="crimson", linewidth=1.2, label="50% Midline (TOP < 50%, BOTTOM >= 50%)")
    ax_nd.set_ylim(100.0, 0.0)
    ax_nd.set_xlim(scored_t0, max(scored_t0 + 0.1, scored_t1))
    ax_nd.set_xlabel("Video Time (seconds)")
    ax_nd.set_ylabel("Normalized Depth (% of Crop Height)")
    ax_nd.set_title(
        f"Normalized Swimming Depth Over Time (Uncalibrated 2D Image %)\n0% = Top Water Edge, 100% = Bottom{src_tag}",
        fontsize=10.5,
    )
    ax_nd.legend(loc="best", fontsize=8)
    fig_nd.tight_layout()
    p_nd = output_dir / "normalized_depth_over_time.png"
    fig_nd.savefig(p_nd, dpi=180)
    plt.close(fig_nd)
    generated.append(p_nd.name)

    return generated


def generate_qc_contact_sheet(
    input_path: Path | None,
    output_path: Path,
    *,
    qc_details: dict[str, Any],
    quality: dict[str, Any],
    frame_width: int,
    frame_height: int,
    divider_y: int,
    source_name: str = "",
) -> Path:
    """Generate 16_QC_Contact_Sheet.png via targeted random-access seeks on warning/failure frames."""
    plt = _setup_matplotlib()

    samples: list[tuple[int, str]] = []
    seen_frames: set[int] = set()

    for m in sorted(qc_details.get("missing_intervals", []), key=lambda x: x["duration_s"], reverse=True)[:3]:
        mid_f = (int(m["start_frame"]) + int(m["end_frame"])) // 2
        if mid_f not in seen_frames:
            samples.append((mid_f, f"MISSING GAP #{m['interval_id']} ({m['duration_s']:.2f}s, {m['frame_count']}f)"))
            seen_frames.add(mid_f)
    for j in sorted(qc_details.get("suspicious_jumps", []), key=lambda x: x["displacement_px"], reverse=True)[:2]:
        jf = int(j["frame"])
        if jf not in seen_frames:
            samples.append((jf, f"SUDDEN JUMP frame {jf} ({j['displacement_px']:.0f}px)"))
            seen_frames.add(jf)
    for mc in qc_details.get("worst_multi_candidate_frames", [])[:2]:
        mf = int(mc["frame"])
        if mf not in seen_frames:
            samples.append((mf, f"MULTI-CANDIDATE ({mc['candidate_count']} contours)"))
            seen_frames.add(mf)
        if len(samples) >= 6:
            break

    samples = samples[:6]
    if not samples or input_path is None or not input_path.is_file():
        fig, ax = plt.subplots(figsize=(9, 3.6))
        ax.axis("off")
        cov = float(quality.get("detection_coverage", 0.0)) * 100.0
        msg = (
            f"Tracking QC Inspection Sheet — {source_name or 'Recording'}\n\n"
            f"QC Status: {quality.get('status', 'UNKNOWN')} | Coverage: {cov:.2f}% | "
            f"Missing Intervals: {qc_details.get('missing_interval_count', 0)} (Max Gap: {qc_details.get('max_tracking_gap_s', 0.0):.2f}s)\n"
            f"Suspicious Jumps: {qc_details.get('suspicious_jump_count', 0)} | Multi-Candidate Frames: {qc_details.get('multi_candidate_frame_count', 0)}\n\n"
        )
        if not samples:
            msg += "No missing-detection gaps, suspicious centroid jumps, or multi-candidate warnings occurred."
        else:
            msg += "Sampled QC warning frames unavailable for thumbnail extraction (CSV-only refresh or source video absent)."
        ax.text(0.5, 0.5, msg, ha="center", va="center", fontsize=10, bbox={"facecolor": "#f5f7fa", "edgecolor": "#1f4e78", "pad": 12})
        fig.tight_layout()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(output_path, dpi=160)
        plt.close(fig)
        return output_path

    import cv2

    cap = cv2.VideoCapture(str(input_path))
    cols = min(3, len(samples))
    rows_n = (len(samples) + cols - 1) // cols
    fig, axes = plt.subplots(rows_n, cols, figsize=(4.5 * cols, 3.1 * rows_n))
    if rows_n * cols == 1:
        axes_list = [axes]
    else:
        axes_list = list(axes.flat)

    try:
        for ax, (fnum, label) in zip(axes_list, samples):
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, fnum - 1))
            ok, img = cap.read()
            if ok and img is not None:
                rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                ax.imshow(rgb)
                ax.axhline(divider_y, color="yellow", linestyle="--", linewidth=1.0)
            else:
                ax.text(0.5, 0.5, f"Unreadable frame {fnum}", ha="center", va="center")
            ax.set_title(f"Frame {fnum}: {label}", fontsize=8.5)
            ax.axis("off")
    finally:
        cap.release()

    for ax in axes_list[len(samples):]:
        ax.axis("off")

    fig.suptitle(
        f"QC Inspection Sheet: {source_name} ({frame_width}x{frame_height}, Status={quality.get('status')})",
        fontsize=11,
        fontweight="bold",
    )
    fig.tight_layout()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=160)
    plt.close(fig)
    return output_path


def write_quality_summary_md(
    output_path: Path,
    *,
    video_id: str,
    source_name: str,
    quality: dict[str, Any],
    qc_details: dict[str, Any],
) -> Path:
    """Write human-readable QC summary highlighting gaps, jumps, and ground-truth caveat."""
    cov = float(quality.get("detection_coverage", 0.0)) * 100.0
    lines = [
        f"# Tracking Quality Summary: {video_id} ({source_name})",
        "",
        f"- **QC Status:** {quality.get('status', 'REVIEW')}",
        f"- **Detection Coverage:** {cov:.2f}%",
        f"- **Missing-Detection Intervals:** {qc_details.get('missing_interval_count', 0)}",
        f"- **Maximum Tracking Gap:** {qc_details.get('max_tracking_gap_s', 0.0):.3f} s",
        f"- **Suspicious Centroid Jumps:** {qc_details.get('suspicious_jump_count', 0)}",
        f"- **Multi-Candidate Frames (>1 contour):** {qc_details.get('multi_candidate_frame_count', 0)}",
        "",
        "## Automated Findings",
    ]
    findings = quality.get("findings") or []
    lines.extend([f"- {f}" for f in findings] if findings else ["- None."])
    lines.extend([
        "",
        "## Representative Invalid / Warning Intervals",
        "| Type | Frames | Start (s) | End (s) | Duration (s) |",
        "|---|---|---:|---:|---:|",
    ])
    invs = qc_details.get("invalid_measurement_intervals", [])
    if invs:
        for inv in invs[:25]:
            lines.append(
                f"| {inv['type']} | {inv['start_frame']}-{inv['end_frame']} | {inv['start_timestamp_s']:.2f} | {inv['end_timestamp_s']:.2f} | {inv['duration_s']:.3f} |"
            )
    else:
        lines.append("| NONE | - | - | - | 0.000 |")
    lines.extend([
        "",
        "> **Validation Caveat:** Coverage, gap durations, and jump flags are software heuristics, not manually annotated tracking accuracy.",
    ])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_path
