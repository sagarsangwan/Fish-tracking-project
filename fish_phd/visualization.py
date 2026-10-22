from __future__ import annotations

from pathlib import Path
from typing import Any
import os
import tempfile


def generate_video_figures(
    records: list[dict[str, Any]],
    output_dir: Path,
    *,
    frame_width: int,
    frame_height: int,
    divider_y: int,
) -> list[str]:
    cache = Path(tempfile.gettempdir()) / "fish_phd_matplotlib_cache"
    cache.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(cache))
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    valid = [row for row in records if row.get("x") is not None and row.get("y") is not None]
    times = [float(row["timestamp_seconds"]) for row in valid]
    xs = [float(row["x"]) for row in valid]
    ys = [float(row["y"]) for row in valid]
    speed_rows = [row for row in records if row.get("speed") is not None]

    figure, axes = plt.subplots(2, 2, figsize=(13, 8))
    trajectory, depth, speed_axis, zones = axes.flat
    if valid:
        trajectory.plot(xs, ys, linewidth=0.7, color="#2b5c8f")
        trajectory.scatter(xs[0], ys[0], color="green", label="First valid", zorder=3)
        trajectory.scatter(xs[-1], ys[-1], color="darkred", label="Last valid", zorder=3)
        depth.plot(times, ys, linewidth=0.8)
    else:
        trajectory.text(0.5, 0.5, "No valid centroids", ha="center", va="center")
        depth.text(0.5, 0.5, "No valid centroids", ha="center", va="center")
    for axis in (trajectory, depth):
        axis.axhline(divider_y, linestyle="--", color="crimson", label="Zone divider")
        axis.invert_yaxis()
    trajectory.set_xlim(0, frame_width)
    trajectory.set_ylim(frame_height, 0)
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
        speed_axis.text(0.5, 0.5, "No valid adjacent intervals", ha="center", va="center")
    speed_axis.set_title("Gap-aware swimming speed")
    speed_axis.set_xlabel("Time (seconds)")
    speed_axis.set_ylabel("Speed (pixel units/second unless calibrated)")
    counts = {
        name: sum(row.get("zone") == name for row in valid) for name in ("Top", "Bottom")
    }
    zones.bar(counts.keys(), counts.values(), color=["#4c72b0", "#c44e52"])
    zones.set_title("Valid detected frames by zone")
    zones.set_ylabel("Frame count")
    figure.tight_layout()
    dashboard = output_dir / "behavior_dashboard.png"
    figure.savefig(dashboard, dpi=180)
    plt.close(figure)

    heatmap_figure, heatmap_axis = plt.subplots(figsize=(9, 6))
    if valid:
        histogram = heatmap_axis.hist2d(xs, ys, bins=35, cmap="YlOrRd")
        heatmap_figure.colorbar(histogram[3], ax=heatmap_axis, label="Valid detected frame count")
    else:
        heatmap_axis.text(0.5, 0.5, "No valid centroids", ha="center", va="center")
    heatmap_axis.axhline(divider_y, linestyle="--", color="black", label="Zone divider")
    heatmap_axis.set_xlim(0, frame_width)
    heatmap_axis.set_ylim(frame_height, 0)
    heatmap_axis.set_title("Spatial detection density")
    heatmap_axis.set_xlabel("X (pixels)")
    heatmap_axis.set_ylabel("Y (pixels)")
    heatmap_axis.legend(loc="best")
    heatmap_figure.tight_layout()
    heatmap = output_dir / "spatial_heatmap.png"
    heatmap_figure.savefig(heatmap, dpi=180)
    plt.close(heatmap_figure)
    return [dashboard.name, heatmap.name]
