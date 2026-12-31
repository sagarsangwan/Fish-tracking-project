from __future__ import annotations

import math
import os
from pathlib import Path
import shutil
from typing import Any

from .behavioral_events import OnlineZoneTransitionTracker, compute_behavioral_events
from .metrics import MetricParameters, compute_video_metrics
from .storage import write_csv_atomic, write_json_atomic
from .visualization import (
    generate_qc_contact_sheet,
    generate_video_figures,
    write_quality_summary_md,
)


ANALYSIS_MODE_PRE_CROPPED = "PRE_CROPPED_VIDEO"
ANALYSIS_MODE_LEGACY_CALIBRATED = "LEGACY_CALIBRATED"
SUPPORTED_ANALYSIS_MODES = {
    ANALYSIS_MODE_PRE_CROPPED,
    ANALYSIS_MODE_LEGACY_CALIBRATED,
    "CALIBRATED",
}


DEFAULT_PARAMETERS: dict[str, Any] = {
    "analysis_mode": ANALYSIS_MODE_PRE_CROPPED,
    "background_history": 500,
    "background_variance_threshold": 50.0,
    "detect_shadows": False,
    "blur_kernel_size": 7,
    "morphology_kernel_size": 5,
    "minimum_contour_area_px": 150.0,
    "warmup_frames": 60,
    "zone_divider_fraction": 0.5,
    "zone_divider_y_px": None,
    "dividing_line_px": None,
    "roi_polygon_px": None,
    "low_speed_threshold": 15.0,
    "high_speed_threshold": 100.0,
    "minimum_bout_seconds": 0.5,
    "exploration_grid_size": 10,
    "calibration_pixels_per_unit": None,
    "calibration_unit": "cm",
    "latency_target_zone": "TOP",
    "minimum_detection_coverage": 0.90,
    "implausible_speed_threshold": 5000.0,
    "max_centroid_jump_fraction": 0.40,
    "max_multi_candidate_rate": 0.25,
    "max_frames": None,
    "trail_seconds": 2.0,
    "max_trail_gap_seconds": 0.35,
    "zone_hysteresis_fraction": 0.025,
    "zone_hysteresis_px": None,
    "minimum_zone_dwell_seconds": 0.25,
    "max_transition_gap_seconds": 1.0,
    "temporal_window_seconds": 30.0,
    "overlay_divider_color_bgr": [0, 255, 255],
    "overlay_show_hud": True,
}


def resolve_analysis_mode(parameters: dict[str, Any]) -> str:
    """Resolve the active analysis mode while preserving legacy calibration callers."""
    explicit_mode = parameters.get("analysis_mode")
    if explicit_mode is None:
        if parameters.get("roi_polygon_px") is not None or parameters.get("dividing_line_px") is not None:
            return ANALYSIS_MODE_LEGACY_CALIBRATED
        return ANALYSIS_MODE_PRE_CROPPED
    mode = str(explicit_mode)
    if mode not in SUPPORTED_ANALYSIS_MODES:
        raise ValueError(f"Unsupported analysis_mode: {mode}")
    return mode


def _draw_outlined_text(
    frame: Any,
    text: str,
    org: tuple[int, int],
    font_scale: float,
    color: tuple[int, int, int],
    thickness: int,
) -> None:
    import cv2

    cv2.putText(
        frame,
        text,
        org,
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        (0, 0, 0),
        thickness + 2,
        cv2.LINE_AA,
    )
    cv2.putText(
        frame,
        text,
        org,
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        color,
        thickness,
        cv2.LINE_AA,
    )


def _render_tracking_overlay(
    frame: Any,
    *,
    width: int,
    height: int,
    divider_y: int,
    is_pre_cropped: bool,
    div_color: tuple[int, int, int],
    roi_polygon: Any,
    div_line: Any,
    trail_segments: list[list[tuple[int, int, float]]],
    current_timestamp: float,
    trail_seconds: float,
    row: dict[str, Any],
    hud: dict[str, Any],
    show_hud: bool,
) -> None:
    import cv2

    if is_pre_cropped:
        line_thick = 2 if width < 900 else 3
        cv2.line(frame, (0, divider_y), (width - 1, divider_y), div_color, line_thick)
        lbl_scale = max(0.32, min(0.65, width / 1100.0))
        lbl_thick = 1 if lbl_scale < 0.52 else 2
        top_label_y = max(22, divider_y - 10)
        bottom_label_y = min(height - 46 if (show_hud and height >= 160) else height - 10, divider_y + 22)
        _draw_outlined_text(frame, "TOP ZONE", (10, top_label_y), lbl_scale, div_color, lbl_thick)
        _draw_outlined_text(frame, "BOTTOM ZONE", (10, bottom_label_y), lbl_scale, div_color, lbl_thick)
    else:
        if div_line and len(div_line) == 2:
            cv2.line(frame, tuple(div_line[0]), tuple(div_line[1]), div_color, 2)
        else:
            cv2.line(frame, (0, divider_y), (width - 1, divider_y), div_color, 2)
        if roi_polygon is not None:
            cv2.polylines(frame, [roi_polygon], True, (255, 255, 0), 2)

    # Render gap- & jump-aware orange->red recent swimming trail before centroid dot
    trail_thick = 2 if width < 900 else 3
    span = max(1e-3, float(trail_seconds))
    for seg in trail_segments:
        if len(seg) < 2:
            continue
        for idx in range(1, len(seg)):
            x0, y0, _ = seg[idx - 1]
            x1, y1, t1 = seg[idx]
            recency = max(0.0, min(1.0, 1.0 - (current_timestamp - t1) / span))
            # Orange (0, 165, 255) for older points -> Bright Red (0, 0, 255) for newest point
            color = (0, int(150 * (1.0 - recency)), 255)
            cv2.line(frame, (x0, y0), (x1, y1), color, trail_thick, cv2.LINE_AA)

    if row.get("x") is not None and row.get("y") is not None:
        cx, cy = round(float(row["x"])), round(float(row["y"]))
        r_outer = 5 if width < 900 else 6
        cv2.circle(frame, (cx, cy), r_outer + 2, (255, 255, 255), -1, cv2.LINE_AA)
        cv2.circle(frame, (cx, cy), r_outer, (0, 0, 255), -1, cv2.LINE_AA)

    # Top-left detection status indicator
    det_status = str(row.get("detection_status") or "UNKNOWN")
    if det_status == "DETECTED":
        badge_txt = f"DETECTED [{row.get('stable_zone', row.get('zone', ''))}]"
        badge_col = (120, 255, 120)
    elif det_status == "MISSING":
        badge_txt = "MISSING (LOST DETECTION)"
        badge_col = (80, 160, 255)
    else:
        badge_txt = det_status
        badge_col = (255, 255, 255)
    badge_scale = max(0.35, min(0.62, width / 1150.0))
    badge_thick = 1 if badge_scale < 0.52 else 2
    _draw_outlined_text(frame, badge_txt, (10, 22), badge_scale, badge_col, badge_thick)

    # Adaptive compact translucent bottom HUD (inside cropped frame bounds, zero borders added)
    if show_hud and height >= 160 and width >= 260:
        hud_h = max(34, min(48, int(height * 0.135)))
        y0 = max(0, height - hud_h)
        overlay = frame.copy()
        cv2.rectangle(overlay, (0, y0), (width - 1, height - 1), (15, 20, 28), -1)
        cv2.addWeighted(overlay, 0.62, frame, 0.38, 0.0, frame)

        ft = f"{hud['first_top_entry_s']:.1f}s" if hud["first_top_entry_s"] is not None else "--"
        fb = f"{hud['first_bottom_entry_s']:.1f}s" if hud["first_bottom_entry_s"] is not None else "--"
        line1 = (
            f"TOP TIME: {hud['top_time_s']:.1f}s | BOTTOM TIME: {hud['bottom_time_s']:.1f}s | "
            f"TRANSITIONS: {hud['reliable_transitions']} | LOW-MOVE: {hud['low_movement_s']:.1f}s"
        )
        line2 = f"FIRST TOP ENTRY: {ft} | FIRST BOTTOM ENTRY: {fb}"
        # Auto-fit font scale so both lines strictly stay within (width - 16 px)
        for idx_l, (txt, y_frac, col) in enumerate(
            ((line1, 0.42, (255, 255, 255)), (line2, 0.84, (0, 255, 255)))
        ):
            fs = max(0.30, min(0.50, width / 1450.0))
            while fs > 0.25:
                (tw, _), _ = cv2.getTextSize(txt, cv2.FONT_HERSHEY_SIMPLEX, fs, 1)
                if tw <= width - 16:
                    break
                fs -= 0.03
            cv2.putText(
                frame,
                txt,
                (8, min(height - 4, y0 + int(hud_h * y_frac))),
                cv2.FONT_HERSHEY_SIMPLEX,
                fs,
                col,
                1,
                cv2.LINE_AA,
            )


class OpenCVVideoProcessor:
    """Corrected single-target MOG2 baseline used for one immutable attempt."""

    def __init__(self, progress_callback=None) -> None:
        self._progress_callback = progress_callback

    def process(
        self, input_path: Path, attempt_dir: Path, parameters: dict[str, Any]
    ) -> dict[str, Any]:
        import cv2
        import numpy as np

        analysis_mode = resolve_analysis_mode(parameters)
        is_pre_cropped = analysis_mode == ANALYSIS_MODE_PRE_CROPPED
        resolved = {**DEFAULT_PARAMETERS, **parameters, "analysis_mode": analysis_mode}
        if is_pre_cropped:
            # Never load or apply prior tank polygons, perspective dividers, or full-frame ROI coordinates.
            resolved["roi_polygon_px"] = None
            resolved["dividing_line_px"] = None
            resolved["zone_divider_y_px"] = None
            resolved["zone_divider_fraction"] = 0.5
            resolved["calibration_status"] = "BYPASSED_PRE_CROPPED_VIDEO"
            resolved.pop("calibration_confidence", None)
            resolved.pop("calibration_qc_findings", None)
            if "latency_target_zone" not in parameters:
                resolved["latency_target_zone"] = "TOP"
        elif "latency_target_zone" not in parameters:
            resolved["latency_target_zone"] = "Top"
        self._validate_parameters(resolved)
        capture = cv2.VideoCapture(str(input_path))
        if not capture.isOpened():
            raise RuntimeError(f"Cannot open video: {input_path}")
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        expected_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if fps <= 0 or width <= 0 or height <= 0:
            capture.release()
            raise RuntimeError("Video metadata is invalid; fps and dimensions must be positive")

        output_video = attempt_dir / "tracked_output.mp4"
        writer = cv2.VideoWriter(
            str(output_video), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height)
        )
        if not writer.isOpened():
            capture.release()
            raise RuntimeError("Could not create the annotated output video")

        subtractor = cv2.createBackgroundSubtractorMOG2(
            history=int(resolved["background_history"]),
            varThreshold=float(resolved["background_variance_threshold"]),
            detectShadows=bool(resolved["detect_shadows"]),
        )
        kernel_size = int(resolved["morphology_kernel_size"])
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
        if is_pre_cropped:
            divider_y = height // 2
            roi_mask = None
            roi_polygon = None
        else:
            divider_y = (
                int(resolved["zone_divider_y_px"])
                if resolved["zone_divider_y_px"] is not None
                else int(height * float(resolved["zone_divider_fraction"]))
            )
            roi_mask = None
            roi_polygon = None
            if resolved["roi_polygon_px"]:
                roi_polygon = np.asarray(resolved["roi_polygon_px"], dtype=np.int32)
                roi_mask = np.zeros((height, width), dtype=np.uint8)
                cv2.fillPoly(roi_mask, [roi_polygon], 255)
        if not 0 < divider_y < height:
            capture.release()
            writer.release()
            raise ValueError("Configured zone divider must fall inside the video frame")

        max_frames_limit = int(resolved["max_frames"]) if resolved.get("max_frames") is not None else None
        effective_expected = (
            min(expected_frames, max_frames_limit)
            if (max_frames_limit is not None and expected_frames)
            else expected_frames
        )

        max_jump_px = float(resolved["max_centroid_jump_fraction"]) * math.hypot(width, height)
        online_tracker = OnlineZoneTransitionTracker(
            divider_y=divider_y,
            frame_width=width,
            frame_height=height,
            fps=fps,
            hysteresis_px=resolved.get("zone_hysteresis_px"),
            hysteresis_fraction=float(resolved["zone_hysteresis_fraction"]),
            minimum_dwell_seconds=float(resolved["minimum_zone_dwell_seconds"]),
            max_transition_gap_seconds=float(resolved["max_transition_gap_seconds"]),
            max_centroid_jump_fraction=float(resolved["max_centroid_jump_fraction"]),
            implausible_speed_threshold=float(resolved["implausible_speed_threshold"]),
            low_speed_threshold=float(resolved["low_speed_threshold"]),
            minimum_bout_seconds=float(resolved["minimum_bout_seconds"]),
        )
        div_color = tuple(int(c) for c in resolved.get("overlay_divider_color_bgr", [0, 255, 255]))

        records: list[dict[str, Any]] = []
        trail_segments: list[list[tuple[int, int, float]]] = []
        previous_valid: tuple[int, float, float] | None = None
        previous_timestamp: float | None = None
        timestamp_source_counts = {"container_position": 0, "fps_fallback": 0}
        frame_number = 0
        try:
            while True:
                if max_frames_limit is not None and frame_number >= max_frames_limit:
                    break
                ok, frame = capture.read()
                if not ok:
                    break
                frame_number += 1
                position_seconds = float(capture.get(cv2.CAP_PROP_POS_MSEC)) / 1000.0
                if (
                    math.isfinite(position_seconds)
                    and position_seconds >= 0
                    and (previous_timestamp is None or position_seconds > previous_timestamp)
                ):
                    timestamp = position_seconds
                    timestamp_source = "container_position"
                else:
                    timestamp = (
                        (frame_number - 1) / fps
                        if previous_timestamp is None
                        else previous_timestamp + (1.0 / fps)
                    )
                    timestamp_source = "fps_fallback"
                previous_timestamp = timestamp
                timestamp_source_counts[timestamp_source] += 1
                gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
                blur_size = int(resolved["blur_kernel_size"])
                blurred = cv2.GaussianBlur(gray, (blur_size, blur_size), 0)
                foreground = subtractor.apply(blurred)
                if roi_mask is not None:
                    foreground = cv2.bitwise_and(foreground, roi_mask)
                foreground = cv2.morphologyEx(foreground, cv2.MORPH_OPEN, kernel, iterations=1)
                foreground = cv2.morphologyEx(foreground, cv2.MORPH_CLOSE, kernel, iterations=2)

                row: dict[str, Any] = {
                    "frame": frame_number,
                    "timestamp_seconds": timestamp,
                    "timestamp_source": timestamp_source,
                    "x": None,
                    "y": None,
                    "zone": "UNKNOWN" if is_pre_cropped else None,
                    "speed": None,
                    "contour_area_px": None,
                    "candidate_count": 0,
                    "detection_status": "WARMUP" if frame_number <= int(resolved["warmup_frames"]) else "MISSING",
                    "stable_zone": "UNKNOWN",
                    "normalized_depth_percent": None,
                }
                if frame_number > int(resolved["warmup_frames"]):
                    contours, _ = cv2.findContours(
                        foreground, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
                    )
                    candidates = [
                        contour
                        for contour in contours
                        if cv2.contourArea(contour) >= float(resolved["minimum_contour_area_px"])
                    ]
                    row["candidate_count"] = len(candidates)
                    if candidates:
                        contour = max(candidates, key=cv2.contourArea)
                        moments = cv2.moments(contour)
                        if moments["m00"]:
                            x = float(moments["m10"] / moments["m00"])
                            y = float(moments["m01"] / moments["m00"])
                            if is_pre_cropped:
                                zone = "TOP" if y < divider_y else "BOTTOM"
                            else:
                                div_line = resolved.get("dividing_line_px")
                                if div_line and len(div_line) == 2:
                                    (lx, ly), (rx, ry) = div_line[0], div_line[1]
                                    div_y = ly + (x - lx) * (ry - ly) / (rx - lx) if abs(rx - lx) > 1e-4 else (ly + ry) / 2.0
                                    zone = "Top" if y < div_y else "Bottom"
                                else:
                                    zone = "Top" if y < divider_y else "Bottom"
                            row.update(
                                {
                                    "x": x,
                                    "y": y,
                                    "zone": zone,
                                    "contour_area_px": float(cv2.contourArea(contour)),
                                    "detection_status": "DETECTED",
                                }
                            )
                            if previous_valid and previous_valid[0] == frame_number - 1:
                                previous_row = records[-1]
                                elapsed = timestamp - float(previous_row["timestamp_seconds"])
                                if elapsed > 0:
                                    row["speed"] = math.hypot(
                                        x - previous_valid[1], y - previous_valid[2]
                                    ) / elapsed
                            previous_valid = (frame_number, x, y)
                            point = (round(x), round(y), timestamp)
                            max_trail_gap = float(resolved["max_trail_gap_seconds"])
                            if (
                                trail_segments
                                and trail_segments[-1]
                                and (timestamp - trail_segments[-1][-1][2]) <= max_trail_gap
                                and math.hypot(
                                    point[0] - trail_segments[-1][-1][0],
                                    point[1] - trail_segments[-1][-1][1],
                                )
                                <= max_jump_px
                            ):
                                trail_segments[-1].append(point)
                            else:
                                trail_segments.append([point])
                        else:
                            previous_valid = None
                    else:
                        previous_valid = None
                else:
                    previous_valid = None

                cutoff_t = timestamp - float(resolved["trail_seconds"])
                pruned_segments: list[list[tuple[int, int, float]]] = []
                for seg in trail_segments:
                    kept = [pt for pt in seg if pt[2] >= cutoff_t]
                    if kept:
                        pruned_segments.append(kept)
                trail_segments = pruned_segments

                step_res = online_tracker.step(
                    row,
                    is_scored=(frame_number > int(resolved["warmup_frames"])),
                )
                row["stable_zone"] = step_res["stable_zone"]
                row["normalized_depth_percent"] = step_res["normalized_depth_percent"]

                _render_tracking_overlay(
                    frame,
                    width=width,
                    height=height,
                    divider_y=divider_y,
                    is_pre_cropped=is_pre_cropped,
                    div_color=div_color,
                    roi_polygon=roi_polygon,
                    div_line=resolved.get("dividing_line_px"),
                    trail_segments=trail_segments,
                    current_timestamp=timestamp,
                    trail_seconds=float(resolved["trail_seconds"]),
                    row=row,
                    hud=step_res["hud"],
                    show_hud=bool(resolved.get("overlay_show_hud", True)),
                )
                writer.write(frame)
                records.append(row)
                progress_step = max(1, effective_expected // 100) if effective_expected else 100
                if self._progress_callback and frame_number % progress_step == 0:
                    self._progress_callback(frame_number, effective_expected)
        finally:
            capture.release()
            writer.release()

        online_tracker.finalize()
        scored_records = records[int(resolved["warmup_frames"]):]
        metric_parameters = MetricParameters(
            low_speed_threshold=float(resolved["low_speed_threshold"]),
            high_speed_threshold=float(resolved["high_speed_threshold"]),
            minimum_bout_seconds=float(resolved["minimum_bout_seconds"]),
            exploration_grid_size=int(resolved["exploration_grid_size"]),
            calibration_pixels_per_unit=resolved["calibration_pixels_per_unit"],
            calibration_unit=str(resolved["calibration_unit"]),
            latency_target_zone=str(resolved["latency_target_zone"]),
            zone_hysteresis_fraction=float(resolved["zone_hysteresis_fraction"]),
            zone_hysteresis_px=resolved.get("zone_hysteresis_px"),
            minimum_zone_dwell_seconds=float(resolved["minimum_zone_dwell_seconds"]),
            max_transition_gap_seconds=float(resolved["max_transition_gap_seconds"]),
            max_centroid_jump_fraction=float(resolved["max_centroid_jump_fraction"]),
            implausible_speed_threshold=float(resolved["implausible_speed_threshold"]),
            temporal_window_seconds=float(resolved["temporal_window_seconds"]),
            divider_y_px=float(divider_y),
        )
        metrics = compute_video_metrics(
            scored_records,
            fps=fps,
            frame_width=width,
            frame_height=height,
            parameters=metric_parameters,
            context_parameters={
                "analysis_mode": analysis_mode,
                "zone_divider_y_px": divider_y,
                "roi_polygon_px": resolved["roi_polygon_px"],
                "warmup_frames_excluded": int(resolved["warmup_frames"]),
                "timestamp_policy": "container position with explicit average-fps fallback",
            },
        )
        events_payload = compute_behavioral_events(
            scored_records,
            fps=fps,
            frame_width=width,
            frame_height=height,
            divider_y=divider_y,
            hysteresis_px=resolved.get("zone_hysteresis_px"),
            hysteresis_fraction=float(resolved["zone_hysteresis_fraction"]),
            minimum_dwell_seconds=float(resolved["minimum_zone_dwell_seconds"]),
            max_transition_gap_seconds=float(resolved["max_transition_gap_seconds"]),
            max_centroid_jump_fraction=float(resolved["max_centroid_jump_fraction"]),
            implausible_speed_threshold=float(resolved["implausible_speed_threshold"]),
            low_speed_threshold=float(resolved["low_speed_threshold"]),
            minimum_bout_seconds=float(resolved["minimum_bout_seconds"]),
            temporal_window_seconds=float(resolved["temporal_window_seconds"]),
        )
        coverage = float(metrics["tracking_detection_coverage"]["value"])
        implausible = sum(
            row.get("speed") is not None
            and float(row["speed"]) > float(resolved["implausible_speed_threshold"])
            for row in scored_records
        )
        max_jump_px = float(resolved["max_centroid_jump_fraction"]) * math.hypot(width, height)
        sudden_jumps = 0
        prev_scored: dict[str, Any] | None = None
        for row in scored_records:
            if row.get("x") is not None and row.get("y") is not None:
                if prev_scored is not None and int(row["frame"]) == int(prev_scored["frame"]) + 1:
                    dist = math.hypot(
                        float(row["x"]) - float(prev_scored["x"]),
                        float(row["y"]) - float(prev_scored["y"]),
                    )
                    if dist > max_jump_px:
                        sudden_jumps += 1
                prev_scored = row
            else:
                prev_scored = None
        multi_candidate_frames = sum(
            1 for row in scored_records if int(row.get("candidate_count") or 0) > 1
        )
        multi_candidate_rate = (
            multi_candidate_frames / len(scored_records) if scored_records else 0.0
        )
        invalid_intervals = int(metrics["invalid_tracking_interval_count"]["value"])

        findings: list[str] = []
        if coverage < float(resolved["minimum_detection_coverage"]):
            findings.append(
                f"Detection coverage {coverage:.3f} is below the configured minimum "
                f"{float(resolved['minimum_detection_coverage']):.3f}."
            )
        if implausible:
            findings.append(f"{implausible} adjacent intervals exceeded the implausible-speed threshold.")
        if sudden_jumps:
            findings.append(
                f"{sudden_jumps} adjacent frames had sudden centroid jumps exceeding {max_jump_px:.1f} px."
            )
        if multi_candidate_rate > float(resolved["max_multi_candidate_rate"]):
            findings.append(
                f"Multiple competing contours detected in {multi_candidate_frames}/{len(scored_records)} "
                f"frames ({multi_candidate_rate:.1%}), indicating potential false contours or noise."
            )
        if len(scored_records) >= 100 and invalid_intervals > max(10, int(0.05 * len(scored_records))):
            findings.append(
                f"Trajectory fragmented across {invalid_intervals} missing-detection gap intervals."
            )
        if effective_expected and effective_expected != frame_number:
            findings.append(
                f"Decoded frame count {frame_number} differs from expected count {effective_expected}."
            )
        qc_status = "PASS" if not findings else "REVIEW"
        quality = {
            "status": qc_status,
            "analysis_mode": analysis_mode,
            "zone_divider_y_px": divider_y,
            "findings": findings,
            "detection_coverage": coverage,
            "invalid_tracking_interval_count": invalid_intervals,
            "implausible_speed_interval_count": implausible,
            "sudden_jump_interval_count": sudden_jumps,
            "multi_candidate_frame_count": multi_candidate_frames,
            "multi_candidate_rate": round(multi_candidate_rate, 6),
            "warmup_frames_excluded": int(resolved["warmup_frames"]),
            "zone_divider_note": "The half-height divider is a geometric rule, not evidence that the fish was correctly detected.",
        }

        csv_records = []
        for row in records:
            serialized = dict(row)
            serialized["timestamp_seconds"] = f"{float(row['timestamp_seconds']):.9f}"
            for name in ("x", "y", "speed", "contour_area_px", "normalized_depth_percent"):
                if serialized[name] is not None:
                    serialized[name] = f"{float(serialized[name]):.6f}"
            csv_records.append(serialized)
        trajectory_fields = [
            "frame",
            "timestamp_seconds",
            "timestamp_source",
            "x",
            "y",
            "zone",
            "speed",
            "contour_area_px",
            "candidate_count",
            "detection_status",
            "stable_zone",
            "normalized_depth_percent",
        ]
        write_csv_atomic(attempt_dir / "trajectory.csv", csv_records, trajectory_fields)
        write_json_atomic(attempt_dir / "metrics.json", metrics)
        write_json_atomic(attempt_dir / "quality_report.json", quality)
        write_json_atomic(
            attempt_dir / "events.json",
            {
                "metric_definition_version": events_payload["metric_definition_version"],
                "parameters": events_payload["parameters"],
                "first_entries": events_payload["first_entries"],
                "zone_visit_summary": events_payload["zone_visit_summary"],
                "freezing_summary": events_payload["freezing_summary"],
                "freezing_events": events_payload["freezing_events"],
                "normalized_depth_summary": events_payload["normalized_depth_summary"],
            },
        )
        write_json_atomic(attempt_dir / "zone_visits.json", {"zone_visits": events_payload["zone_visits"]})
        write_json_atomic(attempt_dir / "temporal_windows.json", {"temporal_windows": events_payload["temporal_windows"]})
        write_json_atomic(attempt_dir / "qc_details.json", events_payload["qc_details"])
        write_quality_summary_md(
            attempt_dir / "quality_summary.md",
            video_id=attempt_dir.parent.parent.name if attempt_dir.parent.name == "attempts" else input_path.stem,
            source_name=input_path.name,
            quality=quality,
            qc_details=events_payload["qc_details"],
        )
        metadata = {
            "input_path": str(input_path.resolve()),
            "analysis_mode": analysis_mode,
            "zone_divider_y_px": divider_y,
            "fps": fps,
            "frame_width_px": width,
            "frame_height_px": height,
            "header_frame_count": expected_frames,
            "decoded_frame_count": frame_number,
            "duration_seconds_estimate_from_average_fps": frame_number / fps,
            "last_frame_timestamp_seconds": records[-1]["timestamp_seconds"] if records else None,
            "timestamp_definition": "OpenCV container position timestamp when monotonic; otherwise prior timestamp plus 1 / authoritative average fps",
            "timestamp_source_frame_counts": timestamp_source_counts,
            "annotated_video_timing": "Constant-rate visualization written at the source container average fps; behavioral timing uses recorded trajectory timestamps.",
            "parameters": resolved,
            "algorithm": "OpenCV MOG2, morphology, largest eligible external contour, moment centroid",
            "opencv_version": cv2.__version__,
            "metric_definition_version": events_payload["metric_definition_version"],
        }
        write_json_atomic(attempt_dir / "run_metadata.json", metadata)
        figures = generate_video_figures(
            records,
            attempt_dir,
            frame_width=width,
            frame_height=height,
            divider_y=divider_y,
            analysis_mode=analysis_mode,
            events_payload=events_payload,
            source_name=input_path.name,
        )
        generate_qc_contact_sheet(
            input_path,
            attempt_dir / "qc_contact_sheet.png",
            qc_details=events_payload["qc_details"],
            quality=quality,
            frame_width=width,
            frame_height=height,
            divider_y=divider_y,
            source_name=input_path.name,
        )
        artifacts = [
            "tracked_output.mp4",
            "trajectory.csv",
            "metrics.json",
            "quality_report.json",
            "events.json",
            "zone_visits.json",
            "temporal_windows.json",
            "qc_details.json",
            "quality_summary.md",
            "qc_contact_sheet.png",
            "run_metadata.json",
            *figures,
        ]
        # Create alias files for external consumers and test compatibility
        for primary, alias in (
            ("tracked_output.mp4", "tracked_video.mp4"),
            ("trajectory.csv", "frame_metrics.csv"),
            ("metrics.json", "behavior_summary.json"),
            ("quality_report.json", "quality_control.json"),
        ):
            src = attempt_dir / primary
            dst = attempt_dir / alias
            if src.exists() and not dst.exists():
                try:
                    os.link(src, dst)
                except OSError:
                    shutil.copy2(src, dst)
                artifacts.append(alias)
        return {
            "artifacts": artifacts,
            "quality_control": quality,
            "metrics_summary": metrics,
            "software_versions": {
                "opencv_version": cv2.__version__,
                "numpy_version": np.__version__,
            },
        }

    @staticmethod
    def _validate_parameters(parameters: dict[str, Any]) -> None:
        for name in ("blur_kernel_size", "morphology_kernel_size"):
            value = int(parameters[name])
            if value <= 0 or value % 2 == 0:
                raise ValueError(f"{name} must be a positive odd integer")
        if int(parameters["warmup_frames"]) < 0:
            raise ValueError("warmup_frames cannot be negative")
        if not 0 < float(parameters["zone_divider_fraction"]) < 1:
            raise ValueError("zone_divider_fraction must be between 0 and 1")
        if not 0 <= float(parameters["minimum_detection_coverage"]) <= 1:
            raise ValueError("minimum_detection_coverage must be between 0 and 1")
        if float(parameters["minimum_contour_area_px"]) <= 0:
            raise ValueError("minimum_contour_area_px must be positive")
        if float(parameters["low_speed_threshold"]) < 0:
            raise ValueError("low_speed_threshold cannot be negative")
        if float(parameters["high_speed_threshold"]) <= float(
            parameters["low_speed_threshold"]
        ):
            raise ValueError("high_speed_threshold must exceed low_speed_threshold")
        if float(parameters["minimum_bout_seconds"]) <= 0:
            raise ValueError("minimum_bout_seconds must be positive")
        if float(parameters.get("zone_hysteresis_fraction", 0.025)) < 0:
            raise ValueError("zone_hysteresis_fraction cannot be negative")
        if float(parameters.get("minimum_zone_dwell_seconds", 0.25)) < 0:
            raise ValueError("minimum_zone_dwell_seconds cannot be negative")
        if float(parameters.get("max_transition_gap_seconds", 1.0)) < 0:
            raise ValueError("max_transition_gap_seconds cannot be negative")
        if float(parameters.get("max_trail_gap_seconds", 0.35)) < 0:
            raise ValueError("max_trail_gap_seconds cannot be negative")
        if float(parameters.get("temporal_window_seconds", 30.0)) <= 0:
            raise ValueError("temporal_window_seconds must be positive")
        calibration = parameters.get("calibration_pixels_per_unit")
        if calibration is not None and float(calibration) <= 0:
            raise ValueError("calibration_pixels_per_unit must be positive")
        max_frames = parameters.get("max_frames")
        if max_frames is not None and int(max_frames) <= 0:
            raise ValueError("max_frames must be positive when provided")
        polygon = parameters.get("roi_polygon_px")
        if polygon is not None and (
            not isinstance(polygon, list)
            or len(polygon) < 3
            or any(not isinstance(point, list) or len(point) != 2 for point in polygon)
        ):
            raise ValueError("roi_polygon_px must contain at least three [x, y] points")
        div_line = parameters.get("dividing_line_px")
        if div_line is not None and (
            not isinstance(div_line, list)
            or len(div_line) != 2
            or any(not isinstance(point, list) or len(point) != 2 for point in div_line)
        ):
            raise ValueError("dividing_line_px must contain two [x, y] points")


def recompute_derived_artifacts_from_csv(
    attempt_dir: Path,
    *,
    video_id: str | None = None,
    parameter_overrides: dict[str, Any] | None = None,
    use_source_video_for_qc_sheet: bool = False,
) -> dict[str, Any]:
    """Recompute derived behavioral events, metrics, and charts directly from trajectory.csv without decoding video."""
    import csv
    import json

    csv_path = attempt_dir / "trajectory.csv"
    if not csv_path.is_file():
        raise FileNotFoundError(f"Missing trajectory.csv in {attempt_dir}")
    meta = json.loads((attempt_dir / "run_metadata.json").read_text(encoding="utf-8"))
    quality = json.loads((attempt_dir / "quality_report.json").read_text(encoding="utf-8"))
    resolved = {**DEFAULT_PARAMETERS, **(meta.get("parameters") or {}), **(parameter_overrides or {})}
    width = int(meta["frame_width_px"])
    height = int(meta["frame_height_px"])
    fps = float(meta["fps"])
    divider_y = int(meta["zone_divider_y_px"])
    analysis_mode = str(meta.get("analysis_mode") or ANALYSIS_MODE_PRE_CROPPED)
    warmup = int(quality.get("warmup_frames_excluded", resolved["warmup_frames"]))
    input_path = Path(meta["input_path"]) if meta.get("input_path") else None
    source_name = input_path.name if input_path else attempt_dir.name

    records: list[dict[str, Any]] = []
    with csv_path.open(newline="", encoding="utf-8") as handle:
        for r in csv.DictReader(handle):
            records.append(
                {
                    "frame": int(r["frame"]),
                    "timestamp_seconds": float(r["timestamp_seconds"]),
                    "timestamp_source": r.get("timestamp_source", "fps_fallback"),
                    "x": float(r["x"]) if r.get("x") else None,
                    "y": float(r["y"]) if r.get("y") else None,
                    "zone": r.get("zone") or "UNKNOWN",
                    "speed": float(r["speed"]) if r.get("speed") else None,
                    "contour_area_px": float(r["contour_area_px"]) if r.get("contour_area_px") else None,
                    "candidate_count": int(r.get("candidate_count") or 0),
                    "detection_status": r.get("detection_status", "MISSING"),
                }
            )

    scored_records = records[warmup:]
    metric_parameters = MetricParameters(
        low_speed_threshold=float(resolved["low_speed_threshold"]),
        high_speed_threshold=float(resolved["high_speed_threshold"]),
        minimum_bout_seconds=float(resolved["minimum_bout_seconds"]),
        exploration_grid_size=int(resolved["exploration_grid_size"]),
        calibration_pixels_per_unit=resolved.get("calibration_pixels_per_unit"),
        calibration_unit=str(resolved.get("calibration_unit", "cm")),
        latency_target_zone=str(resolved.get("latency_target_zone", "TOP")),
        zone_hysteresis_fraction=float(resolved["zone_hysteresis_fraction"]),
        zone_hysteresis_px=resolved.get("zone_hysteresis_px"),
        minimum_zone_dwell_seconds=float(resolved["minimum_zone_dwell_seconds"]),
        max_transition_gap_seconds=float(resolved["max_transition_gap_seconds"]),
        max_centroid_jump_fraction=float(resolved["max_centroid_jump_fraction"]),
        implausible_speed_threshold=float(resolved["implausible_speed_threshold"]),
        temporal_window_seconds=float(resolved["temporal_window_seconds"]),
        divider_y_px=float(divider_y),
    )
    metrics = compute_video_metrics(
        scored_records,
        fps=fps,
        frame_width=width,
        frame_height=height,
        parameters=metric_parameters,
        context_parameters={
            "analysis_mode": analysis_mode,
            "zone_divider_y_px": divider_y,
            "roi_polygon_px": resolved.get("roi_polygon_px"),
            "warmup_frames_excluded": warmup,
            "timestamp_policy": "container position with explicit average-fps fallback",
        },
    )
    events_payload = compute_behavioral_events(
        scored_records,
        fps=fps,
        frame_width=width,
        frame_height=height,
        divider_y=divider_y,
        hysteresis_px=resolved.get("zone_hysteresis_px"),
        hysteresis_fraction=float(resolved["zone_hysteresis_fraction"]),
        minimum_dwell_seconds=float(resolved["minimum_zone_dwell_seconds"]),
        max_transition_gap_seconds=float(resolved["max_transition_gap_seconds"]),
        max_centroid_jump_fraction=float(resolved["max_centroid_jump_fraction"]),
        implausible_speed_threshold=float(resolved["implausible_speed_threshold"]),
        low_speed_threshold=float(resolved["low_speed_threshold"]),
        minimum_bout_seconds=float(resolved["minimum_bout_seconds"]),
        temporal_window_seconds=float(resolved["temporal_window_seconds"]),
    )
    write_json_atomic(attempt_dir / "metrics.json", metrics)
    write_json_atomic(
        attempt_dir / "events.json",
        {
            "metric_definition_version": events_payload["metric_definition_version"],
            "parameters": events_payload["parameters"],
            "first_entries": events_payload["first_entries"],
            "zone_visit_summary": events_payload["zone_visit_summary"],
            "freezing_summary": events_payload["freezing_summary"],
            "freezing_events": events_payload["freezing_events"],
            "normalized_depth_summary": events_payload["normalized_depth_summary"],
        },
    )
    write_json_atomic(attempt_dir / "zone_visits.json", {"zone_visits": events_payload["zone_visits"]})
    write_json_atomic(attempt_dir / "temporal_windows.json", {"temporal_windows": events_payload["temporal_windows"]})
    write_json_atomic(attempt_dir / "qc_details.json", events_payload["qc_details"])
    write_quality_summary_md(
        attempt_dir / "quality_summary.md",
        video_id=video_id or (attempt_dir.parent.parent.name if attempt_dir.parent.name == "attempts" else source_name),
        source_name=source_name,
        quality=quality,
        qc_details=events_payload["qc_details"],
    )
    figures = generate_video_figures(
        records,
        attempt_dir,
        frame_width=width,
        frame_height=height,
        divider_y=divider_y,
        analysis_mode=analysis_mode,
        events_payload=events_payload,
        source_name=source_name,
    )
    generate_qc_contact_sheet(
        input_path if use_source_video_for_qc_sheet else None,
        attempt_dir / "qc_contact_sheet.png",
        qc_details=events_payload["qc_details"],
        quality=quality,
        frame_width=width,
        frame_height=height,
        divider_y=divider_y,
        source_name=source_name,
    )
    return {
        "metrics": metrics,
        "events_payload": events_payload,
        "figures": [*figures, "qc_contact_sheet.png"],
    }

