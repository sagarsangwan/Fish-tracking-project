from __future__ import annotations

import math
import statistics
from dataclasses import asdict, dataclass
from typing import Any, Iterable

from .behavioral_events import compute_behavioral_events


@dataclass(frozen=True)
class MetricParameters:
    low_speed_threshold: float = 15.0
    high_speed_threshold: float = 100.0
    minimum_bout_seconds: float = 0.5
    exploration_grid_size: int = 10
    calibration_pixels_per_unit: float | None = None
    calibration_unit: str = "cm"
    latency_target_zone: str = "Top"
    zone_hysteresis_fraction: float = 0.025
    zone_hysteresis_px: float | None = None
    minimum_zone_dwell_seconds: float = 0.25
    max_transition_gap_seconds: float = 1.0
    max_centroid_jump_fraction: float = 0.40
    implausible_speed_threshold: float = 5000.0
    temporal_window_seconds: float = 30.0
    divider_y_px: float | None = None


def _metric(
    value: Any,
    *,
    definition: str,
    unit: str,
    parameters: dict[str, Any],
    denominator: str,
    quality: str,
    calibration: str,
    validation: str = "UNVALIDATED_CANDIDATE",
) -> dict[str, Any]:
    return {
        "value": value,
        "definition": definition,
        "unit": unit,
        "parameters": parameters,
        "valid_data_denominator": denominator,
        "tracking_quality_status": quality,
        "calibration_status": calibration,
        "scientific_validation_status": validation,
    }


def _bout_durations(flags: Iterable[tuple[int, bool, float]]) -> list[float]:
    durations: list[float] = []
    current = 0.0
    previous_frame: int | None = None
    for frame, enabled, duration in flags:
        if enabled and (previous_frame is None or frame == previous_frame + 1):
            current += duration
        elif enabled:
            if current:
                durations.append(current)
            current = duration
        else:
            if current:
                durations.append(current)
            current = 0.0
        previous_frame = frame
    if current:
        durations.append(current)
    return durations


def compute_video_metrics(
    trajectory: list[dict[str, Any]],
    *,
    fps: float,
    frame_width: int,
    frame_height: int,
    parameters: MetricParameters | None = None,
    context_parameters: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Calculate descriptive video metrics without treating frames as replicates.

    Distance and speed include only adjacent frames with valid detections. Missing
    gaps are never silently bridged.
    """
    if fps <= 0:
        raise ValueError("fps must be greater than zero")
    if frame_width <= 0 or frame_height <= 0:
        raise ValueError("frame dimensions must be greater than zero")
    params = parameters or MetricParameters()
    if params.exploration_grid_size <= 0:
        raise ValueError("exploration_grid_size must be greater than zero")

    total_frames = len(trajectory)
    valid_rows = [
        row for row in trajectory if row.get("x") is not None and row.get("y") is not None
    ]
    coverage = len(valid_rows) / total_frames if total_frames else 0.0
    quality = "PASS" if coverage >= 0.90 else "REVIEW"
    calibrated = params.calibration_pixels_per_unit is not None
    calibration = "CALIBRATED" if calibrated else "PIXEL_ONLY"
    distance_unit = params.calibration_unit if calibrated else "px"
    speed_unit = f"{distance_unit}/s"
    scale = params.calibration_pixels_per_unit if calibrated else 1.0
    if scale is None or scale <= 0:
        raise ValueError("calibration_pixels_per_unit must be greater than zero")

    invalid_runs = 0
    in_invalid_run = False
    distances: list[float] = []
    speeds: list[tuple[int, float, float]] = []
    transitions = 0
    previous: dict[str, Any] | None = None
    occupied_cells: set[tuple[int, int]] = set()
    zone_counts: dict[str, int] = {}

    grid = params.exploration_grid_size
    for row in trajectory:
        valid = row.get("x") is not None and row.get("y") is not None
        if not valid:
            if not in_invalid_run:
                invalid_runs += 1
            in_invalid_run = True
            previous = None
            continue
        in_invalid_run = False
        x = float(row["x"])
        y = float(row["y"])
        cell_x = min(grid - 1, max(0, int(x / frame_width * grid)))
        cell_y = min(grid - 1, max(0, int(y / frame_height * grid)))
        occupied_cells.add((cell_x, cell_y))
        zone = row.get("zone")
        zone_str = str(zone) if zone is not None else ""
        has_valid_zone = bool(zone_str) and zone_str.upper() != "UNKNOWN"
        if has_valid_zone:
            zone_counts[zone_str] = zone_counts.get(zone_str, 0) + 1
        if previous is not None and int(row["frame"]) == int(previous["frame"]) + 1:
            dx = x - float(previous["x"])
            dy = y - float(previous["y"])
            distance_pixels = math.hypot(dx, dy)
            distance = distance_pixels / scale
            current_time = float(
                row.get("timestamp_seconds", (int(row["frame"]) - 1) / fps)
            )
            previous_time = float(
                previous.get(
                    "timestamp_seconds", (int(previous["frame"]) - 1) / fps
                )
            )
            elapsed = current_time - previous_time
            if elapsed > 0:
                distances.append(distance)
                speeds.append((int(row["frame"]), distance / elapsed, elapsed))
            prev_zone = previous.get("zone")
            prev_zone_str = str(prev_zone) if prev_zone is not None else ""
            if (
                has_valid_zone
                and prev_zone_str
                and prev_zone_str.upper() != "UNKNOWN"
                and zone_str != prev_zone_str
            ):
                transitions += 1
        previous = row

    valid_zone_frames = sum(zone_counts.values())
    zone_durations: dict[str, float] = {}
    for current, following in zip(trajectory, trajectory[1:]):
        if current.get("x") is None or current.get("y") is None:
            continue
        zone = current.get("zone")
        if not zone or str(zone).upper() == "UNKNOWN":
            continue
        current_time = float(
            current.get("timestamp_seconds", (int(current["frame"]) - 1) / fps)
        )
        following_time = float(
            following.get("timestamp_seconds", (int(following["frame"]) - 1) / fps)
        )
        duration = following_time - current_time
        if duration > 0:
            zone_durations[str(zone)] = zone_durations.get(str(zone), 0.0) + duration
    valid_zone_seconds = sum(zone_durations.values())
    occupancy = (
        {
            zone: duration / valid_zone_seconds
            for zone, duration in sorted(zone_durations.items())
        }
        if valid_zone_seconds
        else {}
    )
    target_zone_norm = params.latency_target_zone.casefold()
    latency_row = next(
        (
            row
            for row in trajectory
            if row.get("x") is not None
            and row.get("y") is not None
            and row.get("zone") is not None
            and str(row["zone"]).upper() != "UNKNOWN"
            and str(row["zone"]).casefold() == target_zone_norm
        ),
        None,
    )
    latency = (
        float(
            latency_row.get(
                "timestamp_seconds", (int(latency_row["frame"]) - 1) / fps
            )
        )
        if latency_row
        else None
    )

    low_durations = [
        duration
        for duration in _bout_durations(
            (frame, speed < params.low_speed_threshold, elapsed)
            for frame, speed, elapsed in speeds
        )
        if duration + 1e-12 >= params.minimum_bout_seconds
    ]
    high_durations = [
        duration
        for duration in _bout_durations(
            (frame, speed > params.high_speed_threshold, elapsed)
            for frame, speed, elapsed in speeds
        )
        if duration + 1e-12 >= params.minimum_bout_seconds
    ]
    shared_parameters = {
        **asdict(params),
        "metric_definition_version": "2.0-event-qc",
        **(context_parameters or {}),
    }
    speed_denominator = f"{len(speeds)} adjacent valid detection intervals"
    coordinate_denominator = (
        f"{len(valid_rows)} detected frames of {total_frames} scoring-eligible frames"
    )
    divider_y = (
        float(params.divider_y_px)
        if params.divider_y_px is not None
        else float((context_parameters or {}).get("zone_divider_y_px") or (frame_height // 2))
    )
    events_payload = compute_behavioral_events(
        trajectory,
        fps=fps,
        frame_width=frame_width,
        frame_height=frame_height,
        divider_y=divider_y,
        hysteresis_px=params.zone_hysteresis_px,
        hysteresis_fraction=params.zone_hysteresis_fraction,
        minimum_dwell_seconds=params.minimum_zone_dwell_seconds,
        max_transition_gap_seconds=params.max_transition_gap_seconds,
        max_centroid_jump_fraction=params.max_centroid_jump_fraction,
        implausible_speed_threshold=params.implausible_speed_threshold,
        low_speed_threshold=params.low_speed_threshold,
        minimum_bout_seconds=params.minimum_bout_seconds,
        temporal_window_seconds=params.temporal_window_seconds,
    )
    fe = events_payload["first_entries"]
    zvs = events_payload["zone_visit_summary"]
    fs = events_payload["freezing_summary"]
    qc_det = events_payload["qc_details"]

    result = {
        "total_tracked_distance": _metric(
            round(sum(distances), 6),
            definition="Sum of Euclidean displacements between adjacent frames with valid detections; gaps are excluded.",
            unit=distance_unit,
            parameters=shared_parameters,
            denominator=speed_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "mean_swimming_speed": _metric(
            round(sum(distances) / sum(elapsed for _, _, elapsed in speeds), 6)
            if speeds
            else None,
            definition="Total adjacent-valid-frame distance divided by the summed valid presentation-timestamp intervals (time-weighted mean speed).",
            unit=speed_unit,
            parameters=shared_parameters,
            denominator=speed_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "median_swimming_speed": _metric(
            round(statistics.median(speed for _, speed, _ in speeds), 6) if speeds else None,
            definition="Median of adjacent-valid-frame displacement divided by its presentation-timestamp interval.",
            unit=speed_unit,
            parameters=shared_parameters,
            denominator=speed_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "zone_occupancy": _metric(
            occupancy,
            definition="Presentation-time duration assigned to each valid named zone divided by total valid zone-labelled duration; the final frame has no assumed trailing duration.",
            unit="proportion",
            parameters=shared_parameters,
            denominator=f"{valid_zone_seconds:.9f} seconds across {valid_zone_frames} valid zone-labelled frames",
            quality=quality,
            calibration=calibration,
        ),
        "zone_transitions": _metric(
            transitions,
            definition="Raw frame-to-frame named-zone switches across consecutive valid frames (unfiltered for boundary hysteresis or dwell).",
            unit="count",
            parameters=shared_parameters,
            denominator=speed_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "raw_zone_transitions": _metric(
            transitions,
            definition="Alias for raw frame-to-frame named-zone switches across consecutive valid frames (unfiltered).",
            unit="count",
            parameters=shared_parameters,
            denominator=speed_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "reliable_zone_transitions": _metric(
            zvs["reliable_transitions"],
            definition="Hysteresis- and minimum-dwell-filtered zone crossings between TOP and BOTTOM excluding missing gaps and implausible centroid jumps.",
            unit="count",
            parameters=shared_parameters,
            denominator=speed_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "first_observed_top": _metric(
            fe["first_observed_top"]["timestamp_s"],
            definition="Timestamp of first valid TOP detection (initial occupancy or subsequent appearance).",
            unit="s",
            parameters=shared_parameters,
            denominator=coordinate_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "first_observed_bottom": _metric(
            fe["first_observed_bottom"]["timestamp_s"],
            definition="Timestamp of first valid BOTTOM detection (initial occupancy or subsequent appearance).",
            unit="s",
            parameters=shared_parameters,
            denominator=coordinate_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "first_bottom_to_top_crossing": _metric(
            fe["first_bottom_to_top_crossing"]["timestamp_s"],
            definition="Timestamp of first dwell-verified entry into TOP from an established BOTTOM visit (excludes initial TOP occupancy).",
            unit="s",
            parameters=shared_parameters,
            denominator=coordinate_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "first_top_to_bottom_crossing": _metric(
            fe["first_top_to_bottom_crossing"]["timestamp_s"],
            definition="Timestamp of first dwell-verified entry into BOTTOM from an established TOP visit (excludes initial BOTTOM occupancy).",
            unit="s",
            parameters=shared_parameters,
            denominator=coordinate_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "latency_to_designated_zone": _metric(
            round(latency, 6) if latency is not None else None,
            definition=f"Elapsed time from frame 1 (time zero) to the first valid {params.latency_target_zone}-zone detection.",
            unit="s",
            parameters=shared_parameters,
            denominator=coordinate_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "low_movement_bouts": _metric(
            len(low_durations),
            definition="Count of contiguous adjacent-valid intervals below the configured speed threshold and minimum duration (PROVISIONAL LOW-MOVEMENT / FREEZING PROXY).",
            unit="count",
            parameters=shared_parameters,
            denominator=speed_denominator,
            quality=quality,
            calibration=calibration,
            validation="PROVISIONAL_UNVALIDATED_PROXY",
        ),
        "low_movement_total_duration": _metric(
            round(sum(low_durations), 6),
            definition="Sum of durations of qualifying low-movement bouts (PROVISIONAL LOW-MOVEMENT / FREEZING PROXY).",
            unit="s",
            parameters=shared_parameters,
            denominator=speed_denominator,
            quality=quality,
            calibration=calibration,
            validation="PROVISIONAL_UNVALIDATED_PROXY",
        ),
        "low_movement_mean_bout_duration": _metric(
            fs["mean_bout_duration_s"],
            definition="Mean duration of qualifying provisional low-movement bouts.",
            unit="s",
            parameters=shared_parameters,
            denominator=speed_denominator,
            quality=quality,
            calibration=calibration,
            validation="PROVISIONAL_UNVALIDATED_PROXY",
        ),
        "low_movement_max_bout_duration": _metric(
            fs["max_bout_duration_s"],
            definition="Maximum duration among qualifying provisional low-movement bouts.",
            unit="s",
            parameters=shared_parameters,
            denominator=speed_denominator,
            quality=quality,
            calibration=calibration,
            validation="PROVISIONAL_UNVALIDATED_PROXY",
        ),
        "high_speed_bouts": _metric(
            len(high_durations),
            definition="Count of contiguous adjacent-valid intervals above the configured speed threshold and minimum duration.",
            unit="count",
            parameters=shared_parameters,
            denominator=speed_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "high_speed_total_duration": _metric(
            round(sum(high_durations), 6),
            definition="Sum of durations of qualifying high-speed bouts.",
            unit="s",
            parameters=shared_parameters,
            denominator=speed_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "spatial_exploration": _metric(
            round(len(occupied_cells) / (grid * grid), 6),
            definition="Fraction of equal image-grid cells containing at least one valid centroid.",
            unit="proportion of image grid",
            parameters=shared_parameters,
            denominator=coordinate_denominator,
            quality=quality,
            calibration=calibration,
        ),
        "tracking_detection_coverage": _metric(
            round(coverage, 6),
            definition="Scoring-eligible frames with a valid centroid divided by all scoring-eligible frames after configured exclusions.",
            unit="proportion",
            parameters=shared_parameters,
            denominator=f"{total_frames} scoring-eligible frames",
            quality=quality,
            calibration=calibration,
            validation="SOFTWARE_QC_METRIC",
        ),
        "invalid_tracking_interval_count": _metric(
            invalid_runs,
            definition="Count of contiguous runs without a valid centroid detection among scoring-eligible frames.",
            unit="count",
            parameters=shared_parameters,
            denominator=f"{total_frames} scoring-eligible frames",
            quality=quality,
            calibration=calibration,
            validation="SOFTWARE_QC_METRIC",
        ),
        "max_tracking_gap_seconds": _metric(
            qc_det["max_tracking_gap_s"],
            definition="Longest contiguous missing-detection interval duration across scored frames.",
            unit="s",
            parameters=shared_parameters,
            denominator=f"{total_frames} scoring-eligible frames",
            quality=quality,
            calibration=calibration,
            validation="SOFTWARE_QC_METRIC",
        ),
    }
    for name, metric in result.items():
        metric["name"] = name
    return result
