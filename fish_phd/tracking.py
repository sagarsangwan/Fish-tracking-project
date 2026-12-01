from __future__ import annotations

import math
import os
from pathlib import Path
import shutil
from typing import Any

from .metrics import MetricParameters, compute_video_metrics
from .storage import write_csv_atomic, write_json_atomic
from .visualization import generate_video_figures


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

        records: list[dict[str, Any]] = []
        trail: list[tuple[int, int]] = []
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
                            point = (round(x), round(y))
                            trail.append(point)
                            maximum_trail = max(1, round(fps * float(resolved["trail_seconds"])))
                            trail = trail[-maximum_trail:]
                        else:
                            previous_valid = None
                    else:
                        previous_valid = None
                else:
                    previous_valid = None

                if is_pre_cropped:
                    cv2.line(
                        frame,
                        (0, divider_y),
                        (width - 1, divider_y),
                        (0, 255, 0),
                        2,
                    )
                    label_scale = 0.55 if width >= 400 else max(0.3, width / 720.0)
                    label_thickness = 1 if width < 400 else 2
                    top_label_y = max(18, divider_y - 10)
                    bottom_label_y = min(height - 8, divider_y + 22)
                    cv2.putText(
                        frame,
                        "TOP ZONE",
                        (10, top_label_y),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        label_scale,
                        (0, 255, 0),
                        label_thickness,
                    )
                    cv2.putText(
                        frame,
                        "BOTTOM ZONE",
                        (10, bottom_label_y),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        label_scale,
                        (0, 255, 0),
                        label_thickness,
                    )
                else:
                    div_line = resolved.get("dividing_line_px")
                    if div_line and len(div_line) == 2:
                        cv2.line(frame, tuple(div_line[0]), tuple(div_line[1]), (0, 255, 255), 2)
                    else:
                        cv2.line(frame, (0, divider_y), (width, divider_y), (0, 255, 255), 2)
                    if roi_polygon is not None:
                        cv2.polylines(frame, [roi_polygon], True, (255, 255, 0), 2)

                # Draw trajectory trail and fish centroid last so overlays never obscure the fish.
                for index in range(1, len(trail)):
                    cv2.line(frame, trail[index - 1], trail[index], (0, 0, 255), 2)
                if row["x"] is not None:
                    cv2.circle(frame, (round(row["x"]), round(row["y"])), 5, (0, 255, 0), -1)
                cv2.putText(
                    frame,
                    row["detection_status"],
                    (15, 30),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55 if width < 400 else 0.65,
                    (255, 255, 255),
                    1 if width < 400 else 2,
                )
                writer.write(frame)
                records.append(row)
                progress_step = max(1, effective_expected // 100) if effective_expected else 100
                if self._progress_callback and frame_number % progress_step == 0:
                    self._progress_callback(frame_number, effective_expected)
        finally:
            capture.release()
            writer.release()

        scored_records = records[int(resolved["warmup_frames"]):]
        metric_parameters = MetricParameters(
            low_speed_threshold=float(resolved["low_speed_threshold"]),
            high_speed_threshold=float(resolved["high_speed_threshold"]),
            minimum_bout_seconds=float(resolved["minimum_bout_seconds"]),
            exploration_grid_size=int(resolved["exploration_grid_size"]),
            calibration_pixels_per_unit=resolved["calibration_pixels_per_unit"],
            calibration_unit=str(resolved["calibration_unit"]),
            latency_target_zone=str(resolved["latency_target_zone"]),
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
            for name in ("x", "y", "speed", "contour_area_px"):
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
        ]
        write_csv_atomic(attempt_dir / "trajectory.csv", csv_records, trajectory_fields)
        write_json_atomic(attempt_dir / "metrics.json", metrics)
        write_json_atomic(attempt_dir / "quality_report.json", quality)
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
        }
        write_json_atomic(attempt_dir / "run_metadata.json", metadata)
        figures = generate_video_figures(
            records,
            attempt_dir,
            frame_width=width,
            frame_height=height,
            divider_y=divider_y,
            analysis_mode=analysis_mode,
        )
        artifacts = [
            "tracked_output.mp4",
            "trajectory.csv",
            "metrics.json",
            "quality_report.json",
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

