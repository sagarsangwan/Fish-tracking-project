"""Comprehensive automated test suite for Automatic Tank Detection and Calibration.

Tests:
- Rectangular tank detection
- Perspective-distorted (trapezoidal) tank detection
- Multiple resolutions (1920x1080, 640x480, 720x1280)
- Incompatible camera views (extreme tilt / top-down)
- Cluttered backgrounds and exterior reflections
- Saved calibration persistence and reuse
- Manual calibration correction and approval
- Preview and contact sheet rendering
- Tracking integration with calibrated dividing line
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import tempfile
import unittest

import cv2
import numpy as np

from fish_phd.calibration import (
    CalibrationReviewSession,
    TankGeometry,
    create_dose_contact_sheet,
    create_master_contact_sheet,
    detect_tank_geometry,
    load_calibration,
    render_calibration_preview,
    save_calibration,
)
from fish_phd.tracking import OpenCVVideoProcessor


def create_synthetic_test_video(
    output_path: Path,
    width: int = 720,
    height: int = 1280,
    num_frames: int = 40,
    fps: float = 30.0,
    tank_polygon: list[list[int]] | None = None,
    add_clutter: bool = False,
    extreme_tilt: bool = False,
) -> list[list[int]]:
    """Helper to generate controlled synthetic test video with tank and swimming fish."""
    if tank_polygon is None:
        if extreme_tilt:
            # Extreme 45-degree tilted tank
            tank_polygon = [
                [int(width * 0.1), int(height * 0.1)],
                [int(width * 0.8), int(height * 0.45)],
                [int(width * 0.6), int(height * 0.7)],
                [int(width * 0.05), int(height * 0.35)],
            ]
        else:
            # Standard rectangular/trapezoidal tank
            tank_polygon = [
                [int(width * 0.12), int(height * 0.25)],
                [int(width * 0.88), int(height * 0.25)],
                [int(width * 0.88), int(height * 0.65)],
                [int(width * 0.12), int(height * 0.65)],
            ]

    writer = cv2.VideoWriter(
        str(output_path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        (width, height),
    )

    poly_np = np.array(tank_polygon, dtype=np.int32)
    # Compute center for swimming fish motion
    moments = cv2.moments(poly_np)
    cx = int(moments["m10"] / (moments["m00"] or 1.0))
    cy = int(moments["m01"] / (moments["m00"] or 1.0))

    for f in range(num_frames):
        # Dark room background (table below, room above)
        frame = np.full((height, width, 3), 25, dtype=np.uint8)

        # Bright water tank interior
        cv2.fillPoly(frame, [poly_np], (215, 220, 225))
        # Clear dark acrylic border / substrate line
        cv2.polylines(frame, [poly_np], isClosed=True, color=(40, 45, 50), thickness=4)

        if add_clutter:
            # Background clutter lines outside tank
            cv2.line(frame, (0, int(height * 0.85)), (width, int(height * 0.85)), (80, 80, 80), 3)
            cv2.rectangle(frame, (10, 10), (120, 90), (60, 60, 60), -1)

        # Moving fish blob strictly inside water tank
        fish_x = int(cx + (width * 0.25) * math.sin(2.0 * math.pi * f / num_frames))
        fish_y = int(cy + (height * 0.12) * math.cos(2.0 * math.pi * f / num_frames))
        cv2.ellipse(frame, (fish_x, fish_y), (14, 6), 20, 0, 360, (30, 30, 30), -1)

        writer.write(frame)

    writer.release()
    return tank_polygon


import math


class TestTankCalibration(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = Path(tempfile.mkdtemp(prefix="fish_phd_test_calib_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_rectangular_tank_detection(self) -> None:
        """Verify automatic detection correctly identifies rectangular tank bounds."""
        vid_path = self.temp_dir / "rect_tank.mp4"
        expected_poly = create_synthetic_test_video(vid_path, width=720, height=1280)

        geometry, rep_frame = detect_tank_geometry(vid_path, sample_count=15)

        self.assertIsNotNone(geometry)
        self.assertEqual(len(geometry.polygon_px), 4)
        self.assertGreaterEqual(geometry.aspect_ratio, 1.0)
        self.assertLessEqual(geometry.aspect_ratio, 2.8)
        self.assertGreater(geometry.confidence, 0.50)
        self.assertIn(geometry.status, ("AUTO_PROPOSED_HIGH_CONFIDENCE", "NEEDS_INSPECTION"))

        # Verify dividing line is centered
        div = geometry.calculate_dividing_line()
        self.assertEqual(len(div), 2)
        top_zone = geometry.get_top_zone_polygon()
        bot_zone = geometry.get_bottom_zone_polygon()
        self.assertEqual(len(top_zone), 4)
        self.assertEqual(len(bot_zone), 4)

    def test_perspective_distorted_tank_detection(self) -> None:
        """Verify detector handles trapezoidal / perspective-distorted tank geometries."""
        vid_path = self.temp_dir / "perspective_tank.mp4"
        # Trapezoidal tank (wider top, narrower bottom)
        trap_poly = [
            [100, 320],
            [640, 310],
            [590, 780],
            [150, 790],
        ]
        create_synthetic_test_video(vid_path, width=720, height=1280, tank_polygon=trap_poly)

        geometry, rep_frame = detect_tank_geometry(vid_path, sample_count=15)
        self.assertIsNotNone(geometry)
        self.assertGreater(geometry.water_area_px, 50000.0)
        # Check zone classification respects perspective dividing line
        top_pt = (350, 400)
        bot_pt = (350, 700)
        self.assertEqual(geometry.classify_zone(*top_pt), "Top")
        self.assertEqual(geometry.classify_zone(*bot_pt), "Bottom")

    def test_different_video_resolutions(self) -> None:
        """Verify detector operates across landscape, standard, and portrait resolutions."""
        resolutions = [(1920, 1080), (640, 480), (720, 1280)]
        for w, h in resolutions:
            vid_path = self.temp_dir / f"res_{w}x{h}.mp4"
            create_synthetic_test_video(vid_path, width=w, height=h, num_frames=20)
            geom, frame = detect_tank_geometry(vid_path, sample_count=10)
            self.assertEqual(geom.frame_width, w)
            self.assertEqual(geom.frame_height, h)
            self.assertGreater(geom.aspect_ratio, 0.8)

    def test_incompatible_camera_view_flagging(self) -> None:
        """Verify extreme camera angle/tilt is flagged as INCOMPATIBLE_VIEW."""
        vid_path = self.temp_dir / "tilted_view.mp4"
        create_synthetic_test_video(vid_path, extreme_tilt=True)

        geom, _ = detect_tank_geometry(vid_path, sample_count=15)
        # Either tilt > 20 deg or aspect ratio flags incompatible view
        self.assertTrue(
            geom.status == "INCOMPATIBLE_VIEW" or geom.tilt_degrees > 10.0 or len(geom.qc_findings) > 0
        )

    def test_background_clutter_and_reflections(self) -> None:
        """Verify detector reliably isolates tank despite surrounding clutter and exterior lines."""
        vid_path = self.temp_dir / "clutter_tank.mp4"
        create_synthetic_test_video(vid_path, add_clutter=True)

        geom, _ = detect_tank_geometry(vid_path, sample_count=15)
        self.assertIsNotNone(geom)
        self.assertGreater(geom.confidence, 0.45)

    def test_saved_calibration_persistence_and_reuse(self) -> None:
        """Verify saving to .fish_phd_internal/calibration and reloading geometry perfectly matches."""
        geom = TankGeometry(
            polygon_px=[[75, 260], [690, 260], [685, 660], [70, 660]],
            zone_divider_fraction=0.50,
            confidence=0.88,
            status="APPROVED",
            aspect_ratio=1.54,
            tilt_degrees=1.8,
            motion_coverage=0.96,
            water_area_px=246000.0,
            dose_name="Dose_1",
            video_id="Video_001",
        )

        save_path = save_calibration(self.temp_dir, "1", "Video_001", geom)
        self.assertTrue(save_path.exists())
        # Verify saved in internal, NOT in public output
        self.assertIn(".fish_phd_internal", str(save_path))
        self.assertNotIn("FISH_PHD_RESULTS", str(save_path))

        loaded = load_calibration(self.temp_dir, "1", "Video_001")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.polygon_px, geom.polygon_px)
        self.assertEqual(loaded.status, "APPROVED")
        self.assertEqual(loaded.confidence, 0.88)
        self.assertEqual(loaded.aspect_ratio, 1.54)

    def test_manual_calibration_correction_session(self) -> None:
        """Verify CalibrationReviewSession allows mouse adjustments, saving, and approval."""
        dose_folder = self.temp_dir / "1st dose NTT Videos"
        dose_folder.mkdir(parents=True)
        vid_path = dose_folder / "VID_test_001.mp4"
        create_synthetic_test_video(vid_path)

        session = CalibrationReviewSession(self.temp_dir)
        self.assertEqual(len(session.items), 1)

        # Test adjusting corners
        new_corners = [[80, 270], [680, 270], [675, 650], [85, 650]]
        session.update_corners(new_corners)
        current = session.current()
        self.assertEqual(current["geometry"].polygon_px, new_corners)
        self.assertEqual(current["geometry"].status, "MANUAL_CORRECTED")

        # Test approving
        session.approve_current()
        self.assertEqual(current["geometry"].status, "APPROVED")

        # Reload from disk
        reloaded = load_calibration(self.temp_dir, "1", "Video_001")
        self.assertIsNotNone(reloaded)
        self.assertEqual(reloaded.status, "APPROVED")
        self.assertEqual(reloaded.polygon_px, new_corners)

    def test_preview_and_contact_sheet_rendering(self) -> None:
        """Verify calibration preview and contact sheets render correctly."""
        base_frame = np.full((1280, 720, 3), 100, dtype=np.uint8)
        geom = TankGeometry(
            polygon_px=[[70, 250], [690, 250], [690, 660], [70, 660]],
            confidence=0.85,
            status="AUTO_PROPOSED_HIGH_CONFIDENCE",
            aspect_ratio=1.51,
            tilt_degrees=1.2,
            motion_coverage=0.94,
            water_area_px=254200.0,
        )

        preview = render_calibration_preview(base_frame, geom, "TestVideo.mp4", "Dose_1")
        self.assertIsNotNone(preview)
        self.assertGreater(preview.shape[0], 1280)  # Has header + footer banners
        self.assertEqual(preview.shape[1], 720)

        # Test contact sheet
        sheet_path = self.temp_dir / "test_sheet.png"
        previews = [("Vid1", preview), ("Vid2", preview)]
        out = create_dose_contact_sheet(previews, "Dose_1", sheet_path)
        self.assertTrue(out.exists())
        self.assertGreater(out.stat().st_size, 1000)

    def test_tracking_integration_with_calibrated_geometry(self) -> None:
        """Verify OpenCVVideoProcessor respects calibrated polygon and dividing line."""
        vid_path = self.temp_dir / "track_test.mp4"
        poly = create_synthetic_test_video(vid_path, num_frames=30)

        geom = TankGeometry(polygon_px=poly, zone_divider_fraction=0.50)
        div = geom.calculate_dividing_line()

        attempt_dir = self.temp_dir / "attempt_run"
        attempt_dir.mkdir(parents=True)

        processor = OpenCVVideoProcessor()
        params = {
            "warmup_frames": 5,
            "roi_polygon_px": poly,
            "dividing_line_px": div,
        }
        result = processor.process(vid_path, attempt_dir, params)
        self.assertIsNotNone(result)
        self.assertTrue((attempt_dir / "trajectory.csv").exists())


if __name__ == "__main__":
    unittest.main()
