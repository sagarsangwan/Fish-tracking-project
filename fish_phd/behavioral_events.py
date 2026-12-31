"""Decoupled pure-Python behavioral event, zone visit, temporal window, and QC analytics."""

from __future__ import annotations

import math
from typing import Any


def _row_ts(row: dict[str, Any], fps: float) -> float:
    raw = row.get("timestamp_seconds")
    if raw is not None and raw != "":
        return float(raw)
    return (int(row["frame"]) - 1) / float(fps)


def normalize_zone_label(zone: Any) -> str:
    """Normalize TOP/Top -> TOP, BOTTOM/Bottom -> BOTTOM, else UNKNOWN."""
    if zone is None:
        return "UNKNOWN"
    text = str(zone).strip().upper()
    if text == "TOP":
        return "TOP"
    if text == "BOTTOM":
        return "BOTTOM"
    return "UNKNOWN"


def resolve_hysteresis_px(
    *,
    frame_height: int,
    divider_y: float,
    hysteresis_px: float | None = None,
    hysteresis_fraction: float = 0.025,
) -> float:
    """Compute effective hysteresis half-band (px) around divider_y without locking both zones."""
    if frame_height <= 0:
        return 0.0
    raw = (
        float(hysteresis_px)
        if hysteresis_px is not None
        else max(3.0, float(hysteresis_fraction) * float(frame_height))
    )
    margin_top = max(0.0, float(divider_y) - 0.5)
    margin_bottom = max(0.0, float(frame_height) - float(divider_y) - 0.5)
    max_allowed = max(0.0, min(margin_top, margin_bottom))
    return max(0.0, min(raw, max_allowed))


class OnlineZoneTransitionTracker:
    """Frame-by-frame behavioral state machine shared between live HUD and batch CSV analytics.

    Computes:
    - Raw TOP / BOTTOM / UNKNOWN labels (y < divider_y vs y >= divider_y)
    - Hysteresis- + dwell- + gap-stabilized zone labels (stable_zone)
    - First observed occupancy vs first genuine crossing timestamps
    - Zone visit intervals (INITIAL_OCCUPANCY, CROSSING, POST_GAP_REACQUISITION)
    - Provisional low-movement / freezing proxy bouts (strictly gap-excluding)
    """

    def __init__(
        self,
        *,
        divider_y: float,
        frame_width: int,
        frame_height: int,
        fps: float,
        hysteresis_px: float | None = None,
        hysteresis_fraction: float = 0.025,
        minimum_dwell_seconds: float = 0.25,
        max_transition_gap_seconds: float = 1.0,
        max_centroid_jump_fraction: float = 0.40,
        implausible_speed_threshold: float = 5000.0,
        low_speed_threshold: float = 15.0,
        minimum_bout_seconds: float = 0.5,
    ) -> None:
        self.divider_y = float(divider_y)
        self.frame_width = int(frame_width)
        self.frame_height = int(frame_height)
        self.fps = float(fps)
        self.hysteresis_px = resolve_hysteresis_px(
            frame_height=self.frame_height,
            divider_y=self.divider_y,
            hysteresis_px=hysteresis_px,
            hysteresis_fraction=hysteresis_fraction,
        )
        self.minimum_dwell_seconds = max(0.0, float(minimum_dwell_seconds))
        self.max_transition_gap_seconds = max(0.0, float(max_transition_gap_seconds))
        self.max_jump_px = float(max_centroid_jump_fraction) * math.hypot(
            self.frame_width, self.frame_height
        )
        self.implausible_speed_threshold = float(implausible_speed_threshold)
        self.low_speed_threshold = float(low_speed_threshold)
        self.minimum_bout_seconds = max(0.0, float(minimum_bout_seconds))

        # Cumulative live metrics (scored frames only)
        self.scored_frame_count = 0
        self.valid_frame_count = 0
        self.raw_top_s = 0.0
        self.raw_bottom_s = 0.0
        self.stable_top_s = 0.0
        self.stable_bottom_s = 0.0
        self.raw_transitions = 0
        self.reliable_transitions = 0

        # First observed vs first genuine crossing
        self.first_observed_top_s: float | None = None
        self.first_observed_bottom_s: float | None = None
        self.initial_stable_zone: str | None = None
        self.first_bottom_to_top_crossing_s: float | None = None
        self.first_top_to_bottom_crossing_s: float | None = None

        # Zone state machine
        self.confirmed_zone: str | None = None
        self._init_pending_zone: str | None = None
        self._init_pending_start_t: float | None = None
        self._pending_zone: str | None = None
        self._pending_start_t: float | None = None
        self._pending_start_frame: int | None = None

        # Visit tracking
        self.zone_visits: list[dict[str, Any]] = []
        self._active_visit: dict[str, Any] | None = None

        # Provisional low-movement bout tracking
        self.freezing_events: list[dict[str, Any]] = []
        self._active_bout: dict[str, Any] | None = None
        self.completed_bout_duration_s = 0.0
        self.completed_bout_top_s = 0.0
        self.completed_bout_bottom_s = 0.0

        # Previous scored state for dt attribution and jump/gap detection
        self._prev_scored_row: dict[str, Any] | None = None
        self._prev_valid_raw: tuple[int, float, float, float, str] | None = None  # (frame, t, x, y, raw_zone)
        self._prev_valid_for_gap: tuple[int, float] | None = None

        # QC intervals
        self.missing_intervals: list[dict[str, Any]] = []
        self._active_missing: dict[str, Any] | None = None
        self.suspicious_jumps: list[dict[str, Any]] = []
        self.jump_rejected_transitions = 0
        self.gap_suppressed_transitions = 0

    def _clear_side(self, y: float) -> str | None:
        if y < self.divider_y - self.hysteresis_px:
            return "TOP"
        if y >= self.divider_y + self.hysteresis_px:
            return "BOTTOM"
        return None

    def _open_visit(
        self,
        *,
        zone: str,
        entry_type: str,
        timestamp_s: float,
        frame_num: int,
    ) -> None:
        self._active_visit = {
            "visit_id": len(self.zone_visits) + 1,
            "zone": zone,
            "entry_type": entry_type,
            "entry_timestamp_s": round(timestamp_s, 6),
            "exit_timestamp_s": round(timestamp_s, 6),
            "duration_s": 0.0,
            "start_frame": frame_num,
            "end_frame": frame_num,
            "valid_frames": 1,
            "total_frames_in_span": 1,
            "detection_coverage": 1.0,
            "gap_interrupted": False,
            "validity": "VALID",
        }

    def _close_active_visit(self, exit_timestamp_s: float, end_frame: int, *, gap_interrupted: bool = False) -> None:
        if self._active_visit is None:
            return
        v = self._active_visit
        v["exit_timestamp_s"] = round(max(float(v["entry_timestamp_s"]), exit_timestamp_s), 6)
        v["duration_s"] = round(max(0.0, v["exit_timestamp_s"] - float(v["entry_timestamp_s"])), 6)
        v["end_frame"] = max(int(v["start_frame"]), end_frame)
        span = max(1, int(v["end_frame"]) - int(v["start_frame"]) + 1)
        v["total_frames_in_span"] = span
        cov = min(1.0, float(v["valid_frames"]) / float(span))
        v["detection_coverage"] = round(cov, 6)
        v["gap_interrupted"] = bool(gap_interrupted)
        if cov < 0.70:
            v["validity"] = "LOW_COVERAGE"
        elif gap_interrupted:
            v["validity"] = "GAP_INTERRUPTED"
        else:
            v["validity"] = "VALID"
        self.zone_visits.append(v)
        self._active_visit = None

    def _close_active_bout(self) -> None:
        if self._active_bout is None:
            return
        b = self._active_bout
        self._active_bout = None
        dur = float(b["duration_s"])
        if dur + 1e-12 < self.minimum_bout_seconds:
            return
        top_t = float(b["zone_dt"]["TOP"])
        bot_t = float(b["zone_dt"]["BOTTOM"])
        predom = "TOP" if top_t > bot_t else "BOTTOM"
        valid_frames = int(b["valid_frames"])
        span_frames = max(1, int(b["end_frame"]) - int(b["start_frame"]) + 1)
        cov = min(1.0, valid_frames / float(span_frames))
        event = {
            "event_id": len(self.freezing_events) + 1,
            "start_timestamp_s": round(float(b["start_timestamp_s"]), 6),
            "end_timestamp_s": round(float(b["end_timestamp_s"]), 6),
            "duration_s": round(dur, 6),
            "start_frame": int(b["start_frame"]),
            "end_frame": int(b["end_frame"]),
            "zone_at_onset": b["zone_at_onset"],
            "predominant_zone": predom,
            "duration_in_top_s": round(top_t, 6),
            "duration_in_bottom_s": round(bot_t, 6),
            "valid_tracking_coverage": round(cov, 6),
            "qc_status": "VALID_TRACKED_PROXY" if cov >= 0.90 else "LOW_COVERAGE_PROXY",
            "validation_label": "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY",
        }
        self.freezing_events.append(event)
        self.completed_bout_duration_s += dur
        self.completed_bout_top_s += top_t
        self.completed_bout_bottom_s += bot_t

    def _close_active_missing(self) -> None:
        if self._active_missing is None:
            return
        m = self._active_missing
        m["duration_s"] = round(max(0.0, float(m["end_timestamp_s"]) - float(m["start_timestamp_s"])), 6)
        self.missing_intervals.append(m)
        self._active_missing = None

    def current_low_movement_total_s(self) -> float:
        total = self.completed_bout_duration_s
        if self._active_bout is not None and float(self._active_bout["duration_s"]) + 1e-12 >= self.minimum_bout_seconds:
            total += float(self._active_bout["duration_s"])
        return total

    def step(self, row: dict[str, Any], *, is_scored: bool = True) -> dict[str, Any]:
        """Process one frame row (scored or warmup) and return updated behavioral fields + HUD snapshot."""
        frame_num = int(row["frame"])
        ts = _row_ts(row, self.fps)
        x_val = float(row["x"]) if row.get("x") is not None and row.get("x") != "" else None
        y_val = float(row["y"]) if row.get("y") is not None and row.get("y") != "" else None
        valid = x_val is not None and y_val is not None

        if not is_scored:
            norm_depth = (
                round(100.0 * y_val / float(self.frame_height), 6)
                if valid and self.frame_height > 0
                else None
            )
            return {
                "raw_zone": normalize_zone_label(row.get("zone")) if valid else "UNKNOWN",
                "stable_zone": "UNKNOWN",
                "normalized_depth_percent": norm_depth,
                "hud": self.hud_snapshot(detection_status=str(row.get("detection_status") or "WARMUP")),
            }

        self.scored_frame_count += 1

        # Attribute previous scored frame's dt using exact presentation-timestamp difference
        dt_prev = 0.0
        if self._prev_scored_row is not None:
            prev_t = float(self._prev_scored_row["timestamp_seconds"])
            dt_prev = max(0.0, ts - prev_t)
            if dt_prev > 0 and self._prev_scored_row.get("_valid"):
                prev_raw = self._prev_scored_row.get("_raw_zone", "UNKNOWN")
                if prev_raw == "TOP":
                    self.raw_top_s += dt_prev
                elif prev_raw == "BOTTOM":
                    self.raw_bottom_s += dt_prev
                prev_stable = self._prev_scored_row.get("_stable_zone", "UNKNOWN")
                if prev_stable == "TOP":
                    self.stable_top_s += dt_prev
                elif prev_stable == "BOTTOM":
                    self.stable_bottom_s += dt_prev

        if not valid:
            # Missing detection terminates any active provisional low-movement bout
            # and any unconfirmed pending crossing.
            self._close_active_bout()
            self._pending_zone = None
            self._pending_start_t = None
            self._pending_start_frame = None
            if self._active_missing is None:
                self._active_missing = {
                    "interval_id": len(self.missing_intervals) + 1,
                    "start_frame": frame_num,
                    "end_frame": frame_num,
                    "start_timestamp_s": round(ts, 6),
                    "end_timestamp_s": round(ts, 6),
                    "duration_s": 0.0,
                    "frame_count": 1,
                }
            else:
                self._active_missing["end_frame"] = frame_num
                self._active_missing["end_timestamp_s"] = round(ts, 6)
                self._active_missing["frame_count"] += 1

            self._prev_scored_row = {
                "frame": frame_num,
                "timestamp_seconds": ts,
                "_valid": False,
                "_raw_zone": "UNKNOWN",
                "_stable_zone": "UNKNOWN",
            }
            return {
                "raw_zone": "UNKNOWN",
                "stable_zone": "UNKNOWN",
                "normalized_depth_percent": None,
                "hud": self.hud_snapshot(detection_status="MISSING"),
            }

        # Valid scored detection
        self.valid_frame_count += 1
        assert x_val is not None and y_val is not None
        raw_zone = "TOP" if y_val < self.divider_y else "BOTTOM"
        norm_depth = round(100.0 * y_val / float(self.frame_height), 6) if self.frame_height > 0 else None

        # Close active missing-detection gap interval, tracking gap duration
        gap_elapsed = 0.0
        if self._active_missing is not None:
            gap_elapsed = max(0.0, ts - float(self._active_missing["start_timestamp_s"]))
            self._close_active_missing()
        elif self._prev_valid_for_gap is not None and frame_num > self._prev_valid_for_gap[0] + 1:
            gap_elapsed = max(0.0, ts - self._prev_valid_for_gap[1])

        # Adjacent valid frame speed & jump check
        speed_val = float(row["speed"]) if row.get("speed") is not None and row.get("speed") != "" else None
        is_suspicious_jump = False
        if self._prev_valid_raw is not None and frame_num == self._prev_valid_raw[0] + 1:
            _, prev_t, px, py, prev_raw = self._prev_valid_raw
            step_elapsed = ts - prev_t
            dist_px = math.hypot(x_val - px, y_val - py)
            if speed_val is None and step_elapsed > 0:
                speed_val = dist_px / step_elapsed
            if dist_px > self.max_jump_px or (
                speed_val is not None and speed_val > self.implausible_speed_threshold
            ):
                is_suspicious_jump = True
                self.suspicious_jumps.append(
                    {
                        "frame": frame_num,
                        "timestamp_seconds": round(ts, 6),
                        "displacement_px": round(dist_px, 3),
                        "speed_px_s": round(speed_val, 3) if speed_val is not None else None,
                    }
                )
            if raw_zone != prev_raw:
                self.raw_transitions += 1

        # First observed TOP / BOTTOM detection (strictly valid detections)
        if raw_zone == "TOP" and self.first_observed_top_s is None:
            self.first_observed_top_s = ts
        if raw_zone == "BOTTOM" and self.first_observed_bottom_s is None:
            self.first_observed_bottom_s = ts

        # Stabilized zone state machine (hysteresis + minimum dwell + gap + jump guard)
        clear_side = self._clear_side(y_val)
        long_gap = gap_elapsed > self.max_transition_gap_seconds
        if self.confirmed_zone is None:
            if clear_side is not None:
                self.confirmed_zone = clear_side
                self.initial_stable_zone = clear_side
                self._open_visit(
                    zone=clear_side,
                    entry_type="INITIAL_OCCUPANCY",
                    timestamp_s=ts,
                    frame_num=frame_num,
                )
                self._init_pending_zone = None
                self._init_pending_start_t = None
            else:
                if self._init_pending_zone != raw_zone:
                    self._init_pending_zone = raw_zone
                    self._init_pending_start_t = ts
                elif (
                    self._init_pending_start_t is not None
                    and (ts - self._init_pending_start_t) + 1e-9 >= self.minimum_dwell_seconds
                ):
                    self.confirmed_zone = raw_zone
                    self.initial_stable_zone = raw_zone
                    self._open_visit(
                        zone=raw_zone,
                        entry_type="INITIAL_OCCUPANCY",
                        timestamp_s=self._init_pending_start_t,
                        frame_num=frame_num,
                    )
                    self._init_pending_zone = None
                    self._init_pending_start_t = None
        else:
            if long_gap or is_suspicious_jump:
                # Never bridge missing gaps > threshold or sudden jump spikes into transitions
                if clear_side is not None and clear_side != self.confirmed_zone:
                    if long_gap:
                        self.gap_suppressed_transitions += 1
                    if is_suspicious_jump:
                        self.jump_rejected_transitions += 1
                self._pending_zone = None
                self._pending_start_t = None
                self._pending_start_frame = None
                if long_gap and clear_side is not None and clear_side != self.confirmed_zone:
                    # Re-anchor cleanly post-gap without crediting a crossing transition
                    self._close_active_visit(
                        self._prev_valid_for_gap[1] if self._prev_valid_for_gap else ts,
                        self._prev_valid_for_gap[0] if self._prev_valid_for_gap else frame_num,
                        gap_interrupted=True,
                    )
                    self.confirmed_zone = clear_side
                    self._open_visit(
                        zone=clear_side,
                        entry_type="POST_GAP_REACQUISITION",
                        timestamp_s=ts,
                        frame_num=frame_num,
                    )
            else:
                target = "BOTTOM" if self.confirmed_zone == "TOP" else "TOP"
                if clear_side == target:
                    if self._pending_zone != target:
                        self._pending_zone = target
                        self._pending_start_t = ts
                        self._pending_start_frame = frame_num
                    dwell_elapsed = ts - float(self._pending_start_t)
                    if dwell_elapsed + 1e-9 >= self.minimum_dwell_seconds:
                        crossing_t = float(self._pending_start_t)
                        crossing_f = int(self._pending_start_frame or frame_num)
                        self._close_active_visit(crossing_t, max(crossing_f - 1, 1), gap_interrupted=False)
                        self.confirmed_zone = target
                        self.reliable_transitions += 1
                        if target == "TOP" and self.first_bottom_to_top_crossing_s is None:
                            self.first_bottom_to_top_crossing_s = crossing_t
                        elif target == "BOTTOM" and self.first_top_to_bottom_crossing_s is None:
                            self.first_top_to_bottom_crossing_s = crossing_t
                        self._open_visit(
                            zone=target,
                            entry_type="CROSSING",
                            timestamp_s=crossing_t,
                            frame_num=crossing_f,
                        )
                        if self._active_visit is not None:
                            self._active_visit["end_frame"] = frame_num
                            self._active_visit["exit_timestamp_s"] = round(ts, 6)
                            self._active_visit["valid_frames"] += max(0, frame_num - crossing_f)
                        self._pending_zone = None
                        self._pending_start_t = None
                        self._pending_start_frame = None
                elif clear_side == self.confirmed_zone:
                    self._pending_zone = None
                    self._pending_start_t = None
                    self._pending_start_frame = None

                if self._active_visit is not None and self._active_visit["zone"] == self.confirmed_zone:
                    self._active_visit["end_frame"] = frame_num
                    self._active_visit["exit_timestamp_s"] = round(ts, 6)
                    if self._active_visit["start_frame"] != frame_num:
                        self._active_visit["valid_frames"] += 1

        # Provisional low-movement / freezing proxy bout update
        stable_for_frame = self.confirmed_zone if self.confirmed_zone is not None else raw_zone
        if (
            self._prev_valid_raw is not None
            and frame_num == self._prev_valid_raw[0] + 1
            and speed_val is not None
            and not is_suspicious_jump
            and speed_val < self.low_speed_threshold
        ):
            _, prev_t, _, _, _ = self._prev_valid_raw
            seg_dt = max(0.0, ts - prev_t)
            if self._active_bout is None:
                self._active_bout = {
                    "start_timestamp_s": prev_t,
                    "end_timestamp_s": ts,
                    "duration_s": seg_dt,
                    "start_frame": frame_num - 1,
                    "end_frame": frame_num,
                    "valid_frames": 2,
                    "zone_at_onset": stable_for_frame,
                    "zone_dt": {"TOP": 0.0, "BOTTOM": 0.0},
                }
            else:
                self._active_bout["end_timestamp_s"] = ts
                self._active_bout["duration_s"] += seg_dt
                self._active_bout["end_frame"] = frame_num
                self._active_bout["valid_frames"] += 1
            self._active_bout["zone_dt"][stable_for_frame] += seg_dt
        else:
            self._close_active_bout()

        self._prev_valid_raw = (frame_num, ts, x_val, y_val, raw_zone)
        self._prev_valid_for_gap = (frame_num, ts)
        self._prev_scored_row = {
            "frame": frame_num,
            "timestamp_seconds": ts,
            "_valid": True,
            "_raw_zone": raw_zone,
            "_stable_zone": stable_for_frame,
        }
        return {
            "raw_zone": raw_zone,
            "stable_zone": stable_for_frame,
            "normalized_depth_percent": norm_depth,
            "hud": self.hud_snapshot(detection_status="DETECTED"),
        }

    def finalize(self) -> None:
        """Close any open bouts, visits, and missing intervals at end of recording."""
        self._close_active_bout()
        self._close_active_missing()
        if self.confirmed_zone is None and self._init_pending_zone is not None and self._init_pending_start_t is not None:
            # Handle ultra-short clips where the fish remained strictly inside the midline deadband.
            self.confirmed_zone = self._init_pending_zone
            self.initial_stable_zone = self._init_pending_zone
            end_t = float(self._prev_valid_for_gap[1]) if self._prev_valid_for_gap else self._init_pending_start_t
            end_f = int(self._prev_valid_for_gap[0]) if self._prev_valid_for_gap else 1
            self._open_visit(
                zone=self._init_pending_zone,
                entry_type="INITIAL_OCCUPANCY",
                timestamp_s=self._init_pending_start_t,
                frame_num=end_f,
            )
            self._close_active_visit(end_t, end_f, gap_interrupted=False)
        elif self._active_visit is not None:
            end_t = float(self._prev_valid_for_gap[1]) if self._prev_valid_for_gap else float(self._active_visit["exit_timestamp_s"])
            end_f = int(self._prev_valid_for_gap[0]) if self._prev_valid_for_gap else int(self._active_visit["end_frame"])
            self._close_active_visit(end_t, end_f, gap_interrupted=False)

    def hud_snapshot(self, *, detection_status: str) -> dict[str, Any]:
        """Current live HUD numbers consistent with offline exported behavioral event metrics."""
        return {
            "detection_status": detection_status,
            "top_time_s": round(self.raw_top_s, 1),
            "bottom_time_s": round(self.raw_bottom_s, 1),
            "reliable_transitions": int(self.reliable_transitions),
            "raw_transitions": int(self.raw_transitions),
            "low_movement_s": round(self.current_low_movement_total_s(), 1),
            "first_top_entry_s": round(self.first_bottom_to_top_crossing_s, 1)
            if self.first_bottom_to_top_crossing_s is not None
            else None,
            "first_bottom_entry_s": round(self.first_top_to_bottom_crossing_s, 1)
            if self.first_top_to_bottom_crossing_s is not None
            else None,
            "first_observed_top_s": round(self.first_observed_top_s, 1)
            if self.first_observed_top_s is not None
            else None,
            "first_observed_bottom_s": round(self.first_observed_bottom_s, 1)
            if self.first_observed_bottom_s is not None
            else None,
            "initial_stable_zone": self.initial_stable_zone,
        }


def compute_behavioral_events(
    scored_records: list[dict[str, Any]],
    *,
    fps: float,
    frame_width: int,
    frame_height: int,
    divider_y: float,
    hysteresis_px: float | None = None,
    hysteresis_fraction: float = 0.025,
    minimum_dwell_seconds: float = 0.25,
    max_transition_gap_seconds: float = 1.0,
    max_centroid_jump_fraction: float = 0.40,
    implausible_speed_threshold: float = 5000.0,
    low_speed_threshold: float = 15.0,
    minimum_bout_seconds: float = 0.5,
    temporal_window_seconds: float = 30.0,
) -> dict[str, Any]:
    """Compute complete derived events, visits, freezing bouts, temporal windows, depth, and QC details."""
    if temporal_window_seconds <= 0:
        raise ValueError("temporal_window_seconds must be positive")
    tracker = OnlineZoneTransitionTracker(
        divider_y=divider_y,
        frame_width=frame_width,
        frame_height=frame_height,
        fps=fps,
        hysteresis_px=hysteresis_px,
        hysteresis_fraction=hysteresis_fraction,
        minimum_dwell_seconds=minimum_dwell_seconds,
        max_transition_gap_seconds=max_transition_gap_seconds,
        max_centroid_jump_fraction=max_centroid_jump_fraction,
        implausible_speed_threshold=implausible_speed_threshold,
        low_speed_threshold=low_speed_threshold,
        minimum_bout_seconds=minimum_bout_seconds,
    )
    frame_enriched: list[dict[str, Any]] = []
    for row in scored_records:
        res = tracker.step(row, is_scored=True)
        frame_enriched.append(res)
    tracker.finalize()

    insufficient_tracking = tracker.valid_frame_count == 0

    def _obs_entry(val: float | None) -> dict[str, Any]:
        if insufficient_tracking:
            return {"timestamp_s": None, "status": "UNKNOWN"}
        if val is None:
            return {"timestamp_s": None, "status": "NOT OBSERVED"}
        return {"timestamp_s": round(val, 6), "status": "OBSERVED"}

    def _cross_entry(val: float | None, zone_name: str) -> dict[str, Any]:
        if insufficient_tracking:
            return {"timestamp_s": None, "status": "UNKNOWN"}
        if val is not None:
            return {"timestamp_s": round(val, 6), "status": "OBSERVED"}
        if tracker.initial_stable_zone == zone_name:
            return {"timestamp_s": None, "status": "NOT OBSERVED (INITIAL OCCUPANCY ONLY)"}
        return {"timestamp_s": None, "status": "NOT OBSERVED"}

    first_entries = {
        "initial_stable_zone": tracker.initial_stable_zone or "UNKNOWN",
        "first_observed_top": _obs_entry(tracker.first_observed_top_s),
        "first_observed_bottom": _obs_entry(tracker.first_observed_bottom_s),
        "first_bottom_to_top_crossing": _cross_entry(tracker.first_bottom_to_top_crossing_s, "TOP"),
        "first_top_to_bottom_crossing": _cross_entry(tracker.first_top_to_bottom_crossing_s, "BOTTOM"),
    }

    top_visits = [v for v in tracker.zone_visits if v["zone"] == "TOP"]
    bottom_visits = [v for v in tracker.zone_visits if v["zone"] == "BOTTOM"]
    top_crossings = [v for v in top_visits if v["entry_type"] == "CROSSING"]
    bottom_crossings = [v for v in bottom_visits if v["entry_type"] == "CROSSING"]

    zone_visit_summary = {
        "reliable_transitions": int(tracker.reliable_transitions),
        "raw_transitions": int(tracker.raw_transitions),
        "gap_suppressed_transitions": int(tracker.gap_suppressed_transitions),
        "jump_rejected_transitions": int(tracker.jump_rejected_transitions),
        "top_visits_total": len(top_visits),
        "bottom_visits_total": len(bottom_visits),
        "top_entries_from_opposite": len(top_crossings),
        "bottom_entries_from_opposite": len(bottom_crossings),
        "mean_top_visit_duration_s": round(
            sum(v["duration_s"] for v in top_visits) / len(top_visits), 6
        )
        if top_visits
        else None,
        "longest_top_visit_duration_s": round(
            max(v["duration_s"] for v in top_visits), 6
        )
        if top_visits
        else None,
        "mean_bottom_visit_duration_s": round(
            sum(v["duration_s"] for v in bottom_visits) / len(bottom_visits), 6
        )
        if bottom_visits
        else None,
        "longest_bottom_visit_duration_s": round(
            max(v["duration_s"] for v in bottom_visits), 6
        )
        if bottom_visits
        else None,
    }

    # Freezing summary
    bouts = tracker.freezing_events
    bout_durs = [float(b["duration_s"]) for b in bouts]
    top_bouts = [b for b in bouts if b["predominant_zone"] == "TOP"]
    bottom_bouts = [b for b in bouts if b["predominant_zone"] == "BOTTOM"]
    freezing_summary = {
        "validation_label": "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY",
        "low_speed_threshold_px_s": float(low_speed_threshold),
        "minimum_bout_seconds": float(minimum_bout_seconds),
        "total_duration_s": round(sum(bout_durs), 6),
        "bout_count": len(bouts),
        "mean_bout_duration_s": round(sum(bout_durs) / len(bout_durs), 6) if bout_durs else 0.0,
        "max_bout_duration_s": round(max(bout_durs), 6) if bout_durs else 0.0,
        "duration_in_top_s": round(sum(float(b["duration_in_top_s"]) for b in bouts), 6),
        "duration_in_bottom_s": round(sum(float(b["duration_in_bottom_s"]) for b in bouts), 6),
        "bouts_predominantly_top": len(top_bouts),
        "bouts_predominantly_bottom": len(bottom_bouts),
    }

    # Temporal window binning (configurable default 30.0 s over scored observation timeline)
    temporal_windows: list[dict[str, Any]] = []
    if scored_records:
        t0 = _row_ts(scored_records[0], fps)
        t_end = _row_ts(scored_records[-1], fps)
        span_total = max(0.0, t_end - t0)
        n_windows = max(1, int(math.ceil((span_total + 1e-9) / temporal_window_seconds)))
        crossings_ts = [
            float(v["entry_timestamp_s"])
            for v in tracker.zone_visits
            if v["entry_type"] == "CROSSING"
        ]
        # Build per-interval bout low-movement durations strictly from qualifying bouts
        bout_intervals_mask: set[int] = set()
        for b in bouts:
            for fn in range(int(b["start_frame"]) + 1, int(b["end_frame"]) + 1):
                bout_intervals_mask.add(fn)

        for w_idx in range(n_windows):
            w_start = t0 + w_idx * temporal_window_seconds
            w_end = t0 + (w_idx + 1) * temporal_window_seconds
            w_rows = [
                r
                for r in scored_records
                if (w_start - 1e-9 <= _row_ts(r, fps) < w_end - 1e-9)
                or (
                    w_idx == n_windows - 1
                    and w_start - 1e-9 <= _row_ts(r, fps) <= t_end + 1e-9
                )
            ]
            w_valid = [r for r in w_rows if r.get("x") is not None and r.get("y") is not None]
            w_cov = (len(w_valid) / len(w_rows) * 100.0) if w_rows else 0.0

            w_top_s = 0.0
            w_bot_s = 0.0
            w_dist = 0.0
            w_spd_dt = 0.0
            w_low_s = 0.0
            # Evaluate transitions/durations across pairs starting in this window
            w_frames_set = {int(r["frame"]) for r in w_rows}
            for idx_r in range(len(scored_records) - 1):
                cur = scored_records[idx_r]
                nxt = scored_records[idx_r + 1]
                cur_f = int(cur["frame"])
                if cur_f not in w_frames_set:
                    continue
                cur_t = _row_ts(cur, fps)
                nxt_t = _row_ts(nxt, fps)
                dt = max(0.0, nxt_t - cur_t)
                if dt <= 0:
                    continue
                c_valid = cur.get("x") is not None and cur.get("y") is not None
                if c_valid:
                    z = normalize_zone_label(cur.get("zone"))
                    if z == "TOP":
                        w_top_s += dt
                    elif z == "BOTTOM":
                        w_bot_s += dt
                n_valid = nxt.get("x") is not None and nxt.get("y") is not None
                if c_valid and n_valid and int(nxt["frame"]) == cur_f + 1:
                    dx = float(nxt["x"]) - float(cur["x"])
                    dy = float(nxt["y"]) - float(cur["y"])
                    w_dist += math.hypot(dx, dy)
                    w_spd_dt += dt
                    if int(nxt["frame"]) in bout_intervals_mask:
                        w_low_s += dt

            valid_zone_s = w_top_s + w_bot_s
            top_pct = (100.0 * w_top_s / valid_zone_s) if valid_zone_s > 0 else None
            bot_pct = (100.0 * w_bot_s / valid_zone_s) if valid_zone_s > 0 else None
            mean_spd = (w_dist / w_spd_dt) if w_spd_dt > 0 else None
            w_entries = sum(1 for ct in crossings_ts if w_start - 1e-9 <= ct < w_end - 1e-9)

            temporal_windows.append(
                {
                    "window_index": w_idx + 1,
                    "start_s": round(w_start, 3),
                    "end_s": round(min(w_end, t_end), 3),
                    "scored_frames": len(w_rows),
                    "valid_frames": len(w_valid),
                    "tracking_coverage_pct": round(w_cov, 2),
                    "top_occupancy_pct": round(top_pct, 2) if top_pct is not None else None,
                    "bottom_occupancy_pct": round(bot_pct, 2) if bot_pct is not None else None,
                    "mean_speed_px_s": round(mean_spd, 2) if mean_spd is not None else None,
                    "distance_px": round(w_dist, 2),
                    "low_movement_duration_s": round(w_low_s, 3),
                    "zone_entries": int(w_entries),
                }
            )

    missing_intervals = tracker.missing_intervals
    max_gap_s = max((float(m["duration_s"]) for m in missing_intervals), default=0.0)
    multi_cand_frames = [
        {"frame": int(r["frame"]), "timestamp_seconds": round(_row_ts(r, fps), 3), "candidate_count": int(r.get("candidate_count") or 0)}
        for r in scored_records
        if int(r.get("candidate_count") or 0) > 1
    ]
    qc_details = {
        "missing_interval_count": len(missing_intervals),
        "missing_intervals": missing_intervals,
        "max_tracking_gap_s": round(max_gap_s, 6),
        "suspicious_jump_count": len(tracker.suspicious_jumps),
        "suspicious_jumps": tracker.suspicious_jumps,
        "multi_candidate_frame_count": len(multi_cand_frames),
        "worst_multi_candidate_frames": sorted(
            multi_cand_frames, key=lambda x: x["candidate_count"], reverse=True
        )[:10],
        "invalid_measurement_intervals": [
            *[
                {
                    "type": "MISSING_DETECTION_GAP",
                    "start_frame": m["start_frame"],
                    "end_frame": m["end_frame"],
                    "start_timestamp_s": m["start_timestamp_s"],
                    "end_timestamp_s": m["end_timestamp_s"],
                    "duration_s": m["duration_s"],
                }
                for m in missing_intervals
            ],
            *[
                {
                    "type": "SUSPICIOUS_CENTROID_JUMP",
                    "start_frame": j["frame"] - 1,
                    "end_frame": j["frame"],
                    "start_timestamp_s": j["timestamp_seconds"],
                    "end_timestamp_s": j["timestamp_seconds"],
                    "duration_s": 0.0,
                    "displacement_px": j["displacement_px"],
                }
                for j in tracker.suspicious_jumps
            ],
        ],
    }

    valid_depths = [fe["normalized_depth_percent"] for fe in frame_enriched if fe["normalized_depth_percent"] is not None]
    normalized_depth_summary = {
        "formula": "100 * centroid_y / frame_height (0%=top of water crop, 100%=bottom)",
        "calibration_status": "UNVALIDATED_2D_IMAGE_COORDINATE",
        "valid_depth_samples": len(valid_depths),
        "mean_depth_percent": round(sum(valid_depths) / len(valid_depths), 4) if valid_depths else None,
        "min_depth_percent": round(min(valid_depths), 4) if valid_depths else None,
        "max_depth_percent": round(max(valid_depths), 4) if valid_depths else None,
    }

    return {
        "metric_definition_version": "2.0-event-qc",
        "parameters": {
            "divider_y": divider_y,
            "hysteresis_px": round(tracker.hysteresis_px, 4),
            "hysteresis_fraction": hysteresis_fraction,
            "minimum_dwell_seconds": minimum_dwell_seconds,
            "max_transition_gap_seconds": max_transition_gap_seconds,
            "low_speed_threshold_px_s": low_speed_threshold,
            "minimum_bout_seconds": minimum_bout_seconds,
            "temporal_window_seconds": temporal_window_seconds,
        },
        "first_entries": first_entries,
        "zone_visit_summary": zone_visit_summary,
        "zone_visits": tracker.zone_visits,
        "freezing_summary": freezing_summary,
        "freezing_events": tracker.freezing_events,
        "temporal_windows": temporal_windows,
        "qc_details": qc_details,
        "normalized_depth_summary": normalized_depth_summary,
        "frame_annotations": frame_enriched,
    }
