"""Automatic Tank Detection, Zone Calibration, and Review System for Fish PhD.

Provides automated multi-frame tank boundary estimation, perspective-aware
top/bottom zone calculation, measurable QC assessments, presentation-ready
previews, contact sheets, and an interactive review/correction tool.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import math
import os
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

from .discovery import discover_video_paths
from .storage import read_json, write_json_atomic


# Dose folder mapping convention
DOSE_FOLDER_MAPPING: dict[str, str] = {
    "1": "1st dose NTT Videos",
    "2": "Dose 2nd NTT videos",
    "3": "3rd Dose NTT Videos",
}


@dataclass
class TankGeometry:
    """Represents detected or user-corrected tank boundaries and zones."""

    polygon_px: list[list[int]]  # 4 corners: [[tl_x, tl_y], [tr_x, tr_y], [br_x, br_y], [bl_x, bl_y]]
    zone_divider_fraction: float = 0.50
    dividing_line_px: list[list[int]] | None = None  # [[lx, ly], [rx, ry]]
    confidence: float = 0.0  # 0.0 to 1.0
    status: str = "AUTO_PROPOSED_HIGH_CONFIDENCE"
    qc_findings: list[str] = field(default_factory=list)
    aspect_ratio: float = 0.0
    tilt_degrees: float = 0.0
    motion_coverage: float = 0.0
    water_area_px: float = 0.0
    frame_width: int = 720
    frame_height: int = 1280
    video_rel_path: str = ""
    dose_name: str = ""
    video_id: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.dividing_line_px is None and len(self.polygon_px) == 4:
            self.dividing_line_px = self.calculate_dividing_line(self.zone_divider_fraction)

    def calculate_dividing_line(self, fraction: float | None = None) -> list[list[int]]:
        """Calculate dividing line connecting left and right edges at fraction (0.0 to 1.0)."""
        if fraction is None:
            fraction = self.zone_divider_fraction
        if len(self.polygon_px) != 4:
            return [[0, int(self.frame_height * fraction)], [self.frame_width, int(self.frame_height * fraction)]]

        tl, tr, br, bl = [np.array(pt, dtype=np.float32) for pt in self.polygon_px]
        # Left edge point: from tl to bl
        left_pt = (1.0 - fraction) * tl + fraction * bl
        # Right edge point: from tr to br
        right_pt = (1.0 - fraction) * tr + fraction * br
        return [
            [int(round(left_pt[0])), int(round(left_pt[1]))],
            [int(round(right_pt[0])), int(round(right_pt[1]))],
        ]

    def get_top_zone_polygon(self) -> list[list[int]]:
        """Returns the quadrilateral polygon defining the top water zone."""
        if len(self.polygon_px) != 4:
            return []
        div = self.dividing_line_px or self.calculate_dividing_line()
        tl = self.polygon_px[0]
        tr = self.polygon_px[1]
        return [tl, tr, div[1], div[0]]

    def get_bottom_zone_polygon(self) -> list[list[int]]:
        """Returns the quadrilateral polygon defining the bottom water zone."""
        if len(self.polygon_px) != 4:
            return []
        div = self.dividing_line_px or self.calculate_dividing_line()
        br = self.polygon_px[2]
        bl = self.polygon_px[3]
        return [div[0], div[1], br, bl]

    def classify_zone(self, x: float, y: float) -> str | None:
        """Classifies point (x, y) as 'Top', 'Bottom', or None if outside tank polygon."""
        pt = (float(x), float(y))
        poly = np.array(self.polygon_px, dtype=np.int32)
        if cv2.pointPolygonTest(poly, pt, False) < 0:
            return None

        div = self.dividing_line_px or self.calculate_dividing_line()
        (x1, y1), (x2, y2) = div[0], div[1]
        if abs(x2 - x1) < 1e-4:
            return "Top" if y < (y1 + y2) / 2.0 else "Bottom"

        div_y_at_x = y1 + (x - x1) * (y2 - y1) / (x2 - x1)
        return "Top" if y < div_y_at_x else "Bottom"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TankGeometry":
        clean = dict(data)
        return cls(**clean)


def detect_tank_geometry(
    video_path: Path,
    sample_count: int = 25,
) -> tuple[TankGeometry, np.ndarray]:
    """Inspect video across beginning, middle, and end to automatically detect tank geometry.

    Uses temporal median filtering, motion variance accumulation, gradient edge drop,
    and Hough line detection to identify visible tank boundaries and top/bottom zones.
    """
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise RuntimeError(f"Could not open video: {video_path}")

    total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))

    if total_frames <= 0 or width <= 0 or height <= 0:
        capture.release()
        raise RuntimeError(f"Invalid video metadata for {video_path}")

    # Sample uniformly between 5% and 95% of total frames
    step_indices = np.linspace(
        max(1, int(total_frames * 0.05)),
        max(1, int(total_frames * 0.95)),
        sample_count,
        dtype=int,
    )

    frames: list[np.ndarray] = []
    diffs: list[np.ndarray] = []
    prev_gray: np.ndarray | None = None

    for idx in step_indices:
        capture.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
        ok, frame = capture.read()
        if ok and frame is not None:
            frames.append(frame)
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            if prev_gray is not None:
                diffs.append(cv2.absdiff(gray, prev_gray))
            prev_gray = gray

    capture.release()

    if not frames:
        raise RuntimeError(f"Could not read any frames from {video_path}")

    # Representative clear frame
    rep_frame = frames[min(3, len(frames) - 1)].copy()

    # 1. Temporal median frame - completely eliminates swimming fish, leaves tank structure
    median_bgr = np.median(frames, axis=0).astype(np.uint8)
    median_gray = cv2.cvtColor(median_bgr, cv2.COLOR_BGR2GRAY)
    blurred_median = cv2.GaussianBlur(median_gray, (9, 9), 0)

    # 2. Temporal motion accumulation - highlights where fish swimming is physically confined
    motion_sum = np.sum(diffs, axis=0) if diffs else np.zeros((height, width), dtype=np.float32)
    # Mask outer borders to avoid camera shake / vignette artifacts
    border_cut = max(15, int(width * 0.03))
    motion_sum[:border_cut, :] = 0
    motion_sum[-border_cut:, :] = 0
    motion_sum[:, :border_cut] = 0
    motion_sum[:, -border_cut:] = 0

    p90 = np.percentile(motion_sum, 90)
    p98 = np.percentile(motion_sum, 98)
    motion_mask = motion_sum > max(12.0, p90 * 0.4)
    mot_y, mot_x = np.where(motion_mask)

    if len(mot_y) > 50:
        mot_y_min, mot_y_max = int(np.percentile(mot_y, 2)), int(np.percentile(mot_y, 98))
        mot_x_min, mot_x_max = int(np.percentile(mot_x, 2)), int(np.percentile(mot_x, 98))
    else:
        # Fallback to sensible geometric priors if fish had very little motion during samples
        mot_y_min, mot_y_max = int(height * 0.20), int(height * 0.65)
        mot_x_min, mot_x_max = int(width * 0.08), int(width * 0.92)

    # 3. Tank Floor Detection (Water Substrate / Bottom)
    # In NTT setups, the brightly lit tank ends at the substrate and transitions into the dark table
    mid_w = width // 2
    strip_w = max(50, int(width * 0.20))
    center_strip = blurred_median[:, mid_w - strip_w : mid_w + strip_w]
    row_profile = np.mean(center_strip, axis=1)

    # Negative gradient of row intensity (drop from bright water to dark table)
    diff_y = np.diff(row_profile)
    diff_y_smooth = np.convolve(diff_y, np.ones(9) / 9.0, mode="same")

    # Search window for tank floor
    floor_search_min = max(int(height * 0.40), mot_y_min + 150)
    floor_search_max = min(int(height * 0.75), height - 40)
    floor_candidates = [
        y for y in range(floor_search_min, floor_search_max) if diff_y_smooth[y] < -1.0
    ]
    if floor_candidates:
        best_floor_y = floor_candidates[int(np.argmin([diff_y_smooth[y] for y in floor_candidates]))]
    else:
        # Fallback to Sobel edge
        sobel_y_strip = np.abs(cv2.Sobel(center_strip, cv2.CV_64F, 0, 1, ksize=3))
        sobel_y_prof = np.mean(sobel_y_strip, axis=1)
        best_floor_y = floor_search_min + int(np.argmax(sobel_y_prof[floor_search_min:floor_search_max]))

    # 4. Water Meniscus / Surface Detection (Top of Water Column)
    # Search between height * 0.12 and best_floor_y - 120
    sobel_y = np.abs(cv2.Sobel(center_strip, cv2.CV_64F, 0, 1, ksize=3))
    sobel_prof = np.mean(sobel_y, axis=1)

    surf_search_min = max(int(height * 0.12), 30)
    surf_search_max = min(int(height * 0.45), best_floor_y - 150)
    surf_candidates = [
        y for y in range(surf_search_min, surf_search_max) if sobel_prof[y] > 4.0
    ]
    if surf_candidates:
        best_surf_y = surf_candidates[int(np.argmax([sobel_prof[y] for y in surf_candidates]))]
    else:
        best_surf_y = max(mot_y_min, int(height * 0.20))

    # 5. Left and Right Acrylic Wall Detection
    water_roi = blurred_median[best_surf_y:best_floor_y, :]
    sobel_x = np.abs(cv2.Sobel(water_roi, cv2.CV_64F, 1, 0, ksize=3))
    sobel_x_prof = np.mean(sobel_x, axis=0)

    # Left wall search (between 15px and 30% width)
    left_search_max = min(int(width * 0.35), mot_x_min + 40)
    left_cands = [x for x in range(15, left_search_max) if sobel_x_prof[x] > 3.0]
    best_left_x = left_cands[int(np.argmax([sobel_x_prof[x] for x in left_cands]))] if left_cands else max(25, mot_x_min)

    # Right wall search (between 65% width and width - 15px)
    right_search_min = max(int(width * 0.65), mot_x_max - 40)
    right_cands = [x for x in range(right_search_min, width - 15) if sobel_x_prof[x] > 3.0]
    best_right_x = right_cands[int(np.argmax([sobel_x_prof[x] for x in right_cands]))] if right_cands else min(width - 25, mot_x_max)

    # 6. Perspective and Tilt Refinement via Hough Line Analysis
    canny = cv2.Canny(blurred_median, 35, 110)
    hough_lines = cv2.HoughLinesP(
        canny, 1, np.pi / 180, threshold=45, minLineLength=50, maxLineGap=20
    )

    tl = [best_left_x, best_surf_y]
    tr = [best_right_x, best_surf_y]
    br = [best_right_x, best_floor_y]
    bl = [best_left_x, best_floor_y]

    top_tilt_deg = 0.0
    bot_tilt_deg = 0.0
    left_tilt_deg = 0.0
    right_tilt_deg = 0.0

    if hough_lines is not None:
        flat_lines = hough_lines.reshape(-1, 4)
        # Top line segments near best_surf_y
        top_lines = [
            l for l in flat_lines
            if abs(l[1] - best_surf_y) < 25 and abs(l[3] - best_surf_y) < 25 and abs(l[2] - l[0]) > 40
        ]
        # Bottom line segments near best_floor_y
        bot_lines = [
            l for l in flat_lines
            if abs(l[1] - best_floor_y) < 25 and abs(l[3] - best_floor_y) < 25 and abs(l[2] - l[0]) > 40
        ]
        # Left wall segments near best_left_x
        left_lines = [
            l for l in flat_lines
            if abs(l[0] - best_left_x) < 25 and abs(l[2] - best_left_x) < 25 and abs(l[3] - l[1]) > 40
        ]
        # Right wall segments near best_right_x
        right_lines = [
            l for l in flat_lines
            if abs(l[0] - best_right_x) < 25 and abs(l[2] - best_right_x) < 25 and abs(l[3] - l[1]) > 40
        ]

        if top_lines:
            dx_sum = sum(l[2] - l[0] for l in top_lines)
            dy_sum = sum(l[3] - l[1] for l in top_lines)
            slope_top = dy_sum / (dx_sum or 1.0)
            top_tilt_deg = abs(math.atan(slope_top) * 180.0 / math.pi)
            if top_tilt_deg < 15.0:
                y_top_mean = sum(l[1] + l[3] for l in top_lines) / (2.0 * len(top_lines))
                x_center = width / 2.0
                tl[1] = int(round(np.clip(y_top_mean + slope_top * (tl[0] - x_center), 10, height - 10)))
                tr[1] = int(round(np.clip(y_top_mean + slope_top * (tr[0] - x_center), 10, height - 10)))

        if bot_lines:
            dx_sum = sum(l[2] - l[0] for l in bot_lines)
            dy_sum = sum(l[3] - l[1] for l in bot_lines)
            slope_bot = dy_sum / (dx_sum or 1.0)
            bot_tilt_deg = abs(math.atan(slope_bot) * 180.0 / math.pi)
            if bot_tilt_deg < 15.0:
                y_bot_mean = sum(l[1] + l[3] for l in bot_lines) / (2.0 * len(bot_lines))
                x_center = width / 2.0
                bl[1] = int(round(np.clip(y_bot_mean + slope_bot * (bl[0] - x_center), 10, height - 10)))
                br[1] = int(round(np.clip(y_bot_mean + slope_bot * (br[0] - x_center), 10, height - 10)))

        if left_lines:
            dx_sum = sum(l[2] - l[0] for l in left_lines)
            dy_sum = sum(l[3] - l[1] for l in left_lines)
            slope_left_inv = dx_sum / (dy_sum or 1.0)
            left_tilt_deg = abs(math.atan(slope_left_inv) * 180.0 / math.pi)
            if left_tilt_deg < 15.0:
                x_left_mean = sum(l[0] + l[2] for l in left_lines) / (2.0 * len(left_lines))
                y_center = (best_surf_y + best_floor_y) / 2.0
                tl[0] = int(round(np.clip(x_left_mean + slope_left_inv * (tl[1] - y_center), 5, width - 10)))
                bl[0] = int(round(np.clip(x_left_mean + slope_left_inv * (bl[1] - y_center), 5, width - 10)))

        if right_lines:
            dx_sum = sum(l[2] - l[0] for l in right_lines)
            dy_sum = sum(l[3] - l[1] for l in right_lines)
            slope_right_inv = dx_sum / (dy_sum or 1.0)
            right_tilt_deg = abs(math.atan(slope_right_inv) * 180.0 / math.pi)
            if right_tilt_deg < 15.0:
                x_right_mean = sum(l[0] + l[2] for l in right_lines) / (2.0 * len(right_lines))
                y_center = (best_surf_y + best_floor_y) / 2.0
                tr[0] = int(round(np.clip(x_right_mean + slope_right_inv * (tr[1] - y_center), 5, width - 10)))
                br[0] = int(round(np.clip(x_right_mean + slope_right_inv * (br[1] - y_center), 5, width - 10)))

    polygon_px = [tl, tr, br, bl]

    # 7. Measurable Geometric Consistency & QC Checks
    poly_np = np.array(polygon_px, dtype=np.int32)
    water_area = float(cv2.contourArea(poly_np))
    frame_area = float(width * height)
    area_fraction = water_area / (frame_area or 1.0)

    # Average width and height
    top_w = np.hypot(tr[0] - tl[0], tr[1] - tl[1])
    bot_w = np.hypot(br[0] - bl[0], br[1] - bl[1])
    left_h = np.hypot(bl[0] - tl[0], bl[1] - tl[1])
    right_h = np.hypot(br[0] - tr[0], br[1] - tr[1])
    mean_w = (top_w + bot_w) / 2.0
    mean_h = (left_h + right_h) / 2.0
    aspect_ratio = mean_w / max(1.0, mean_h)

    # Overall apparatus orientation via minAreaRect on illuminated region
    apparatus_tilt_deg = 0.0
    _, bright_thresh = cv2.threshold(blurred_median, 50, 255, cv2.THRESH_BINARY)
    cnts, _ = cv2.findContours(bright_thresh, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if cnts:
        large_cnts = [c for c in cnts if cv2.contourArea(c) > 0.04 * frame_area]
        if large_cnts:
            best_c = max(large_cnts, key=cv2.contourArea)
            rect = cv2.minAreaRect(best_c)
            ang = abs(rect[2])
            apparatus_tilt_deg = float(min(ang, abs(90.0 - ang)))

    max_tilt = max(top_tilt_deg, bot_tilt_deg, left_tilt_deg, right_tilt_deg, apparatus_tilt_deg)

    # Motion containment ratio
    tank_mask = np.zeros((height, width), dtype=np.uint8)
    cv2.fillPoly(tank_mask, [poly_np], 255)
    total_motion = np.sum(motion_sum[motion_mask])
    inside_motion = np.sum(motion_sum[np.logical_and(motion_mask, tank_mask > 0)])
    motion_coverage = float(inside_motion / (total_motion or 1.0)) if total_motion > 0 else 1.0

    # Edge gradient alignment score
    poly_perimeter_mask = np.zeros((height, width), dtype=np.uint8)
    cv2.polylines(poly_perimeter_mask, [poly_np], isClosed=True, color=255, thickness=5)
    edge_alignment = float(np.mean(canny[poly_perimeter_mask > 0])) / 255.0

    # Measurable QC findings
    qc_findings: list[str] = []
    if aspect_ratio < 0.9 or aspect_ratio > 3.0:
        qc_findings.append(f"Implausible aspect ratio: {aspect_ratio:.2f} (expected NTT 1.1-2.5)")
    if max_tilt > 12.0:
        qc_findings.append(f"Noticeable camera or tank tilt: {max_tilt:.1f}°")
    if area_fraction < 0.10:
        qc_findings.append(f"Tank area too small relative to frame: {area_fraction:.1%}")
    if motion_coverage < 0.80:
        qc_findings.append(f"Motion coverage low: {motion_coverage:.1%} of movement inside boundary")

    # Honest Confidence Calculation
    # Combines motion containment (35%), aspect ratio normalcy (25%), edge alignment (20%), and tilt penalty (20%)
    aspect_score = 1.0 - min(1.0, abs(aspect_ratio - 1.6) / 1.0)
    tilt_score = max(0.0, 1.0 - (max_tilt / 15.0))
    motion_score = np.clip(motion_coverage, 0.0, 1.0)
    edge_score = np.clip(edge_alignment * 2.5, 0.0, 1.0)

    confidence = float(
        0.35 * motion_score
        + 0.25 * aspect_score
        + 0.20 * tilt_score
        + 0.20 * edge_score
    )
    confidence = float(np.clip(confidence, 0.0, 1.0))

    # Incompatible view assessment
    if max_tilt > 20.0 or aspect_ratio < 0.6 or aspect_ratio > 4.0:
        status = "INCOMPATIBLE_VIEW"
        qc_findings.append("Camera view unsuitable for vertical top/bottom occupancy analysis")
    elif confidence >= 0.72 and not any("Implausible" in f for f in qc_findings):
        status = "AUTO_PROPOSED_HIGH_CONFIDENCE"
    else:
        status = "NEEDS_INSPECTION"

    geometry = TankGeometry(
        polygon_px=polygon_px,
        zone_divider_fraction=0.50,
        confidence=round(confidence, 3),
        status=status,
        qc_findings=qc_findings,
        aspect_ratio=round(aspect_ratio, 2),
        tilt_degrees=round(max_tilt, 1),
        motion_coverage=round(motion_coverage, 3),
        water_area_px=round(water_area, 1),
        frame_width=width,
        frame_height=height,
        video_rel_path=video_path.name,
    )
    return geometry, rep_frame


def render_calibration_preview(
    base_frame: np.ndarray,
    geometry: TankGeometry,
    video_name: str,
    dose_name: str,
) -> np.ndarray:
    """Render a high-contrast calibration preview image with zones, divider line, handles, and QC banner."""
    canvas = base_frame.copy()
    h, w = canvas.shape[:2]

    # 1. Zone overlays
    overlay = canvas.copy()
    top_poly = np.array(geometry.get_top_zone_polygon(), dtype=np.int32)
    bot_poly = np.array(geometry.get_bottom_zone_polygon(), dtype=np.int32)

    # Cyan overlay for Top Zone (BGR: (255, 200, 0))
    if len(top_poly) >= 3:
        cv2.fillPoly(overlay, [top_poly], (255, 180, 0))
    # Warm Red/Orange overlay for Bottom Zone (BGR: (0, 100, 255))
    if len(bot_poly) >= 3:
        cv2.fillPoly(overlay, [bot_poly], (0, 90, 230))

    # Blend overlay with original frame (alpha = 0.28)
    cv2.addWeighted(overlay, 0.28, canvas, 0.72, 0, canvas)

    # 2. Tank boundary line (bright neon cyan/green)
    tank_poly = np.array(geometry.polygon_px, dtype=np.int32)
    cv2.polylines(canvas, [tank_poly], isClosed=True, color=(0, 255, 255), thickness=3)

    # 3. Dividing line (bright yellow)
    div_line = geometry.calculate_dividing_line()
    pt1, pt2 = tuple(div_line[0]), tuple(div_line[1])
    cv2.line(canvas, pt1, pt2, (0, 255, 0), 3)

    # Dividing line label
    div_mid_x = (pt1[0] + pt2[0]) // 2
    div_mid_y = (pt1[1] + pt2[1]) // 2
    label_text = f"ZONE DIVIDER ({geometry.zone_divider_fraction:.0%})"
    (tw, th), _ = cv2.getTextSize(label_text, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
    cv2.rectangle(
        canvas,
        (div_mid_x - tw // 2 - 6, div_mid_y - th - 6),
        (div_mid_x + tw // 2 + 6, div_mid_y + 6),
        (0, 0, 0),
        -1,
    )
    cv2.putText(
        canvas,
        label_text,
        (div_mid_x - tw // 2, div_mid_y - 2),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.6,
        (0, 255, 0),
        2,
    )

    # 4. Corner Handles & Coordinate labels
    corner_names = ["TL", "TR", "BR", "BL"]
    for idx, pt in enumerate(geometry.polygon_px):
        cx, cy = int(pt[0]), int(pt[1])
        cv2.circle(canvas, (cx, cy), 8, (0, 0, 255), -1)
        cv2.circle(canvas, (cx, cy), 10, (255, 255, 255), 2)
        coord_str = f"{corner_names[idx]} ({cx},{cy})"
        offset_y = -14 if "T" in corner_names[idx] else 24
        offset_x = -30 if "L" in corner_names[idx] else -10
        cv2.putText(
            canvas,
            coord_str,
            (max(10, cx + offset_x), cy + offset_y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            2,
        )

    # 5. Zone tags in water volume
    if len(top_poly) >= 4:
        top_cy = int((top_poly[0][1] + top_poly[2][1]) / 2)
        top_cx = int((top_poly[0][0] + top_poly[1][0]) / 2)
        cv2.putText(
            canvas,
            "TOP ZONE",
            (top_cx - 65, top_cy),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (255, 255, 255),
            2,
        )
    if len(bot_poly) >= 4:
        bot_cy = int((bot_poly[0][1] + bot_poly[2][1]) / 2)
        bot_cx = int((bot_poly[0][0] + bot_poly[1][0]) / 2)
        cv2.putText(
            canvas,
            "BOTTOM ZONE",
            (bot_cx - 85, bot_cy),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8,
            (255, 255, 255),
            2,
        )

    # 6. Top Header Banner
    header_h = 75
    banner = np.zeros((header_h, w, 3), dtype=np.uint8)
    banner[:] = (20, 24, 28)
    cv2.line(banner, (0, header_h - 1), (w, header_h - 1), (80, 90, 100), 1)

    title_text = f"[{dose_name}] {video_name}"
    cv2.putText(
        banner,
        title_text,
        (15, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.75,
        (255, 255, 255),
        2,
    )

    # Status Badge
    badge_color = (0, 200, 0) if "HIGH" in geometry.status or "APPROVED" in geometry.status else (0, 165, 255)
    if "INCOMPATIBLE" in geometry.status or "FAILED" in geometry.status:
        badge_color = (0, 0, 255)
    status_label = f"STATUS: {geometry.status} ({geometry.confidence * 100:.1f}% CONF)"
    cv2.putText(
        banner,
        status_label,
        (15, 58),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.65,
        badge_color,
        2,
    )

    # 7. Bottom Footer Banner (QC Metrics & Warnings)
    footer_h = 80 if geometry.qc_findings else 55
    footer = np.zeros((footer_h, w, 3), dtype=np.uint8)
    footer[:] = (20, 24, 28)
    cv2.line(footer, (0, 0), (w, 0), (80, 90, 100), 1)

    qc_summary = (
        f"Aspect: {geometry.aspect_ratio:.2f} | "
        f"Tilt: {geometry.tilt_degrees:.1f}deg | "
        f"Motion Contained: {geometry.motion_coverage * 100:.1f}% | "
        f"Water Area: {int(geometry.water_area_px):,} px"
    )
    cv2.putText(
        footer,
        qc_summary,
        (15, 26),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (200, 220, 240),
        1,
    )

    if geometry.qc_findings:
        warn_text = "QC NOTE: " + "; ".join(geometry.qc_findings[:2])
        cv2.putText(
            footer,
            warn_text,
            (15, 56),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.50,
            (0, 165, 255),
            1,
        )

    # Stack Header + Canvas + Footer
    final_img = np.vstack([banner, canvas, footer])
    return final_img


def create_dose_contact_sheet(
    previews: list[tuple[str, np.ndarray]],
    dose_name: str,
    output_path: Path,
) -> Path:
    """Create a contact sheet showing all video previews in a dose grid."""
    if not previews:
        raise ValueError(f"No previews provided for {dose_name}")

    count = len(previews)
    cols = 2
    rows = math.ceil(count / cols)

    # Target thumbnail size (scaled down proportionally for crisp display)
    sample_h, sample_w = previews[0][1].shape[:2]
    thumb_w = 480
    scale = thumb_w / float(sample_w)
    thumb_h = int(round(sample_h * scale))

    header_height = 80
    margin = 15
    sheet_w = cols * thumb_w + (cols + 1) * margin
    sheet_h = header_height + rows * thumb_h + (rows + 1) * margin

    sheet = np.zeros((sheet_h, sheet_w, 3), dtype=np.uint8)
    sheet[:] = (15, 18, 22)

    # Sheet Header
    header_box = np.zeros((header_height, sheet_w, 3), dtype=np.uint8)
    header_box[:] = (28, 35, 45)
    cv2.line(header_box, (0, header_height - 1), (sheet_w, header_height - 1), (0, 180, 255), 2)
    cv2.putText(
        header_box,
        f"CALIBRATION REVIEW CONTACT SHEET - {dose_name.upper()}",
        (margin, 35),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.85,
        (255, 255, 255),
        2,
    )
    subhead = f"Total Videos: {count} | Blue: Top Zone | Red: Bottom Zone | Green: Tank Boundary"
    cv2.putText(
        header_box,
        subhead,
        (margin, 65),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (0, 220, 255),
        1,
    )
    sheet[0:header_height, :] = header_box

    # Arrange thumbnails
    for i, (vname, preview_img) in enumerate(previews):
        r = i // cols
        c = i % cols
        x = margin + c * (thumb_w + margin)
        y = header_height + margin + r * (thumb_h + margin)
        resized = cv2.resize(preview_img, (thumb_w, thumb_h), interpolation=cv2.INTER_AREA)
        sheet[y : y + thumb_h, x : x + thumb_w] = resized

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(output_path), sheet)
    return output_path


def create_master_contact_sheet(
    dose_previews: dict[str, list[tuple[str, np.ndarray]]],
    output_path: Path,
) -> Path:
    """Combine previews across all doses into a master 3-dose overview sheet."""
    # Build 3 columns (Dose 1, Dose 2, Dose 3)
    doses = ["Dose_1", "Dose_2", "Dose_3"]
    thumb_w = 360
    sample_preview = next(iter(next(iter(dose_previews.values()))))[1]
    sample_h, sample_w = sample_preview.shape[:2]
    scale = thumb_w / float(sample_w)
    thumb_h = int(round(sample_h * scale))

    max_rows = max(len(dose_previews.get(d, [])) for d in doses)
    cols = 3
    margin = 15
    header_h = 90
    sheet_w = cols * thumb_w + (cols + 1) * margin
    sheet_h = header_h + max_rows * thumb_h + (max_rows + 1) * margin

    sheet = np.zeros((sheet_h, sheet_w, 3), dtype=np.uint8)
    sheet[:] = (12, 15, 18)

    # Master Header
    cv2.putText(
        sheet,
        "ALL EXPERIMENTAL DOSES — TANK CALIBRATION MASTER OVERVIEW",
        (margin, 38),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.9,
        (255, 255, 255),
        2,
    )
    cv2.putText(
        sheet,
        "Automated Detection Verification Sheet across Dose 1, Dose 2, and Dose 3",
        (margin, 70),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.58,
        (0, 220, 255),
        1,
    )

    for col_idx, d in enumerate(doses):
        vids = dose_previews.get(d, [])
        for row_idx, (vname, preview_img) in enumerate(vids):
            x = margin + col_idx * (thumb_w + margin)
            y = header_h + margin + row_idx * (thumb_h + margin)
            resized = cv2.resize(preview_img, (thumb_w, thumb_h), interpolation=cv2.INTER_AREA)
            sheet[y : y + thumb_h, x : x + thumb_w] = resized

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(output_path), sheet)
    return output_path


def save_calibration(
    workspace_root: Path,
    dose_id: str,
    video_id: str,
    geometry: TankGeometry,
) -> Path:
    """Save calibration geometry JSON strictly inside internal directory (.fish_phd_internal)."""
    internal_dir = workspace_root.resolve() / ".fish_phd_internal" / "calibration" / f"Dose_{dose_id}"
    internal_dir.mkdir(parents=True, exist_ok=True)
    save_path = internal_dir / f"{video_id}.json"
    write_json_atomic(save_path, geometry.to_dict())
    return save_path


def load_calibration(
    workspace_root: Path,
    dose_id: str,
    video_id: str,
) -> TankGeometry | None:
    """Load calibration geometry from internal directory if available."""
    save_path = workspace_root.resolve() / ".fish_phd_internal" / "calibration" / f"Dose_{dose_id}" / f"{video_id}.json"
    if not save_path.exists():
        return None
    data = read_json(save_path)
    return TankGeometry.from_dict(data)


def batch_calibrate_workspace(workspace_root: Path) -> dict[str, Any]:
    """Execute Stage 1, Stage 2, and Stage 3 across all experimental videos in workspace.

    - Discovers videos in the 3 dose folders without prompting.
    - Performs multi-frame tank boundary detection.
    - Proposes top/bottom zones and dividing line.
    - Computes measurable QC consistency metrics.
    - Saves internal JSON states in .fish_phd_internal/calibration/.
    - Renders preview PNGs in FISH_PHD_RESULTS/Calibration_Review/Dose_{n}/.
    - Creates dose contact sheets and master contact sheet.
    """
    workspace = workspace_root.resolve()
    results_dir = workspace / "FISH_PHD_RESULTS" / "Calibration_Review"
    results_dir.mkdir(parents=True, exist_ok=True)

    summary: dict[str, Any] = {
        "total_videos_detected": 0,
        "calibrations_proposed": 0,
        "high_confidence_count": 0,
        "needs_inspection_count": 0,
        "incompatible_view_count": 0,
        "doses": {},
        "contact_sheets": [],
        "master_contact_sheet": None,
    }

    all_previews_by_dose: dict[str, list[tuple[str, np.ndarray]]] = {}

    for dose_num in ("1", "2", "3"):
        folder_name = DOSE_FOLDER_MAPPING[dose_num]
        dose_folder = workspace / folder_name
        dose_label = f"Dose_{dose_num}"
        dose_previews_dir = results_dir / dose_label
        dose_previews_dir.mkdir(parents=True, exist_ok=True)

        if not dose_folder.exists():
            continue

        video_paths = discover_video_paths(dose_folder)
        dose_summary: dict[str, Any] = {
            "folder": str(dose_folder),
            "video_count": len(video_paths),
            "videos": [],
        }
        previews_for_dose: list[tuple[str, np.ndarray]] = []

        for idx, vpath in enumerate(video_paths, start=1):
            video_id = f"Video_{idx:03d}"
            summary["total_videos_detected"] += 1

            # Check if existing calibration is saved
            existing = load_calibration(workspace, dose_num, video_id)
            if existing is not None:
                geometry = existing
                # Read representative frame
                cap = cv2.VideoCapture(str(vpath))
                cap.set(cv2.CAP_PROP_POS_FRAMES, 300)
                ok, rep_frame = cap.read()
                cap.release()
                if not ok or rep_frame is None:
                    rep_frame = np.zeros((1280, 720, 3), dtype=np.uint8)
            else:
                geometry, rep_frame = detect_tank_geometry(vpath)
                geometry.dose_name = dose_label
                geometry.video_id = video_id
                save_calibration(workspace, dose_num, video_id, geometry)

            summary["calibrations_proposed"] += 1
            if geometry.status == "AUTO_PROPOSED_HIGH_CONFIDENCE" or geometry.status == "APPROVED":
                summary["high_confidence_count"] += 1
            elif geometry.status == "INCOMPATIBLE_VIEW":
                summary["incompatible_view_count"] += 1
            else:
                summary["needs_inspection_count"] += 1

            # Render preview image
            preview_img = render_calibration_preview(rep_frame, geometry, vpath.name, dose_label)
            preview_filename = f"{video_id}_Preview.png"
            preview_path = dose_previews_dir / preview_filename
            cv2.imwrite(str(preview_path), preview_img)

            previews_for_dose.append((vpath.name, preview_img))
            dose_summary["videos"].append({
                "video_id": video_id,
                "file_name": vpath.name,
                "status": geometry.status,
                "confidence": geometry.confidence,
                "aspect_ratio": geometry.aspect_ratio,
                "tilt_degrees": geometry.tilt_degrees,
                "motion_coverage": geometry.motion_coverage,
                "preview_path": str(preview_path),
                "qc_findings": geometry.qc_findings,
            })

        # Generate contact sheet for this dose
        if previews_for_dose:
            contact_path = results_dir / f"{dose_label}_ContactSheet.png"
            create_dose_contact_sheet(previews_for_dose, dose_label, contact_path)
            summary["contact_sheets"].append(str(contact_path))
            all_previews_by_dose[dose_label] = previews_for_dose

        summary["doses"][dose_label] = dose_summary

    # Generate master contact sheet across all doses
    if all_previews_by_dose:
        master_path = results_dir / "All_Doses_Master_ContactSheet.png"
        create_master_contact_sheet(all_previews_by_dose, master_path)
        summary["master_contact_sheet"] = str(master_path)

    return summary


# --- Stage 4: Calibration Review & Correction Interface ---

class CalibrationReviewSession:
    """Session controller for reviewing and manually correcting calibrations."""

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root.resolve()
        self.items: list[dict[str, Any]] = []
        self._load_items()
        self.current_index = 0

    def _load_items(self) -> None:
        self.items.clear()
        for dose_num in ("1", "2", "3"):
            folder_name = DOSE_FOLDER_MAPPING[dose_num]
            dose_folder = self.workspace_root / folder_name
            if not dose_folder.exists():
                continue
            video_paths = discover_video_paths(dose_folder)
            for idx, vpath in enumerate(video_paths, start=1):
                vid = f"Video_{idx:03d}"
                geom = load_calibration(self.workspace_root, dose_num, vid)
                if geom is None:
                    # Run auto detection if not yet generated
                    geom, _ = detect_tank_geometry(vpath)
                    geom.dose_name = f"Dose_{dose_num}"
                    geom.video_id = vid
                    save_calibration(self.workspace_root, dose_num, vid, geom)
                self.items.append({
                    "dose_id": dose_num,
                    "video_id": vid,
                    "video_path": vpath,
                    "geometry": geom,
                })

    def current(self) -> dict[str, Any] | None:
        if not self.items:
            return None
        return self.items[self.current_index]

    def next_video(self) -> None:
        if self.items:
            self.current_index = (self.current_index + 1) % len(self.items)

    def prev_video(self) -> None:
        if self.items:
            self.current_index = (self.current_index - 1) % len(self.items)

    def approve_current(self) -> None:
        item = self.current()
        if item:
            geom: TankGeometry = item["geometry"]
            geom.status = "APPROVED"
            save_calibration(self.workspace_root, item["dose_id"], item["video_id"], geom)
            self._update_preview(item)

    def update_corners(self, corners: list[list[int]]) -> None:
        item = self.current()
        if item and len(corners) == 4:
            geom: TankGeometry = item["geometry"]
            geom.polygon_px = corners
            geom.dividing_line_px = geom.calculate_dividing_line()
            geom.status = "MANUAL_CORRECTED"
            save_calibration(self.workspace_root, item["dose_id"], item["video_id"], geom)
            self._update_preview(item)

    def update_divider_fraction(self, fraction: float) -> None:
        item = self.current()
        if item:
            geom: TankGeometry = item["geometry"]
            geom.zone_divider_fraction = float(np.clip(fraction, 0.1, 0.9))
            geom.dividing_line_px = geom.calculate_dividing_line()
            geom.status = "MANUAL_CORRECTED"
            save_calibration(self.workspace_root, item["dose_id"], item["video_id"], geom)
            self._update_preview(item)

    def reset_current(self) -> None:
        item = self.current()
        if item:
            geom, _ = detect_tank_geometry(item["video_path"])
            geom.dose_name = f"Dose_{item['dose_id']}"
            geom.video_id = item["video_id"]
            item["geometry"] = geom
            save_calibration(self.workspace_root, item["dose_id"], item["video_id"], geom)
            self._update_preview(item)

    def _update_preview(self, item: dict[str, Any]) -> None:
        cap = cv2.VideoCapture(str(item["video_path"]))
        cap.set(cv2.CAP_PROP_POS_FRAMES, 300)
        ok, frame = cap.read()
        cap.release()
        if ok and frame is not None:
            preview_img = render_calibration_preview(
                frame, item["geometry"], item["video_path"].name, f"Dose_{item['dose_id']}"
            )
            out_path = (
                self.workspace_root
                / "FISH_PHD_RESULTS"
                / "Calibration_Review"
                / f"Dose_{item['dose_id']}"
                / f"{item['video_id']}_Preview.png"
            )
            out_path.parent.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(out_path), preview_img)


def launch_review_gui(workspace_root: Path) -> None:
    """Interactive OpenCV GUI allowing mouse-driven calibration review and corner adjustments."""
    session = CalibrationReviewSession(workspace_root)
    if not session.items:
        print("No videos found to calibrate.")
        return

    window_name = "Fish PhD — Tank Calibration Review (Drag corners / [A] Approve / [S] Save / [N] Next / [Q] Quit)"
    try:
        cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(window_name, 900, 950)
    except Exception as exc:
        print(f"Could not open graphical window (headless environment): {exc}")
        return

    active_drag_idx: int | None = None
    drag_divider = False

    def mouse_callback(event: int, x: int, y: int, flags: int, param: Any) -> None:
        nonlocal active_drag_idx, drag_divider
        item = session.current()
        if not item:
            return
        geom: TankGeometry = item["geometry"]
        # Account for 75px header banner in preview coordinates
        img_y = y - 75

        if event == cv2.EVENT_LBUTTONDOWN:
            # Check corners
            for i, pt in enumerate(geom.polygon_px):
                if np.hypot(x - pt[0], img_y - pt[1]) < 25:
                    active_drag_idx = i
                    return
            # Check divider
            div = geom.calculate_dividing_line()
            mx, my = (div[0][0] + div[1][0]) // 2, (div[0][1] + div[1][1]) // 2
            if np.hypot(x - mx, img_y - my) < 30:
                drag_divider = True
                return

        elif event == cv2.EVENT_MOUSEMOVE:
            if active_drag_idx is not None:
                geom.polygon_px[active_drag_idx] = [int(x), int(img_y)]
                geom.dividing_line_px = geom.calculate_dividing_line()
            elif drag_divider:
                tl_y = geom.polygon_px[0][1]
                bl_y = geom.polygon_px[3][1]
                if bl_y > tl_y:
                    new_frac = float(np.clip((img_y - tl_y) / (bl_y - tl_y), 0.1, 0.9))
                    geom.zone_divider_fraction = new_frac
                    geom.dividing_line_px = geom.calculate_dividing_line()

        elif event == cv2.EVENT_LBUTTONUP:
            if active_drag_idx is not None or drag_divider:
                geom.status = "MANUAL_CORRECTED"
                session.update_corners(geom.polygon_px)
                active_drag_idx = None
                drag_divider = False

    cv2.setMouseCallback(window_name, mouse_callback)

    while True:
        item = session.current()
        if not item:
            break

        # Load frame
        cap = cv2.VideoCapture(str(item["video_path"]))
        cap.set(cv2.CAP_PROP_POS_FRAMES, 300)
        ok, frame = cap.read()
        cap.release()
        if not ok or frame is None:
            frame = np.zeros((1280, 720, 3), dtype=np.uint8)

        preview = render_calibration_preview(
            frame, item["geometry"], item["video_path"].name, f"Dose_{item['dose_id']}"
        )

        # Show GUI instructions overlay at bottom
        info_str = f"Video {session.current_index + 1}/{len(session.items)} | [A] Approve | [S] Save | [N] Next | [P] Prev | [R] Reset | [Q] Quit"
        cv2.putText(preview, info_str, (15, preview.shape[0] - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (0, 255, 255), 1)

        cv2.imshow(window_name, preview)
        key = cv2.waitKey(30) & 0xFF
        if key in (ord("q"), ord("Q"), 27):  # Q or Esc
            break
        elif key in (ord("n"), ord("N"), 83):  # N or Right Arrow
            session.next_video()
        elif key in (ord("p"), ord("P"), 81):  # P or Left Arrow
            session.prev_video()
        elif key in (ord("a"), ord("A")):
            session.approve_current()
            print(f"Approved: Dose {item['dose_id']} - {item['video_id']}")
        elif key in (ord("s"), ord("S")):
            session.update_corners(item["geometry"].polygon_px)
            print(f"Saved: Dose {item['dose_id']} - {item['video_id']}")
        elif key in (ord("r"), ord("R")):
            session.reset_current()
            print(f"Reset: Dose {item['dose_id']} - {item['video_id']}")

    cv2.destroyAllWindows()


if __name__ == "__main__":
    import sys
    workspace = Path(__file__).resolve().parent.parent
    if len(sys.argv) > 1 and sys.argv[1] == "gui":
        launch_review_gui(workspace)
    else:
        results = batch_calibrate_workspace(workspace)
        print(json.dumps(results, indent=2))
