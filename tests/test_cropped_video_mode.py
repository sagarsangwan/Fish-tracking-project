"""Automated tests for PRE_CROPPED_VIDEO mode and calibration bypass."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from fish_phd import FishPhDProject
from fish_phd.calibration import TankGeometry, save_calibration
from fish_phd.discovery import discover_dose_folder, select_preferred_video_paths
from fish_phd.metrics import MetricParameters, compute_video_metrics
from fish_phd.wizard import run_wizard


HAS_VIDEO_STACK = all(
    importlib.util.find_spec(name) is not None for name in ("cv2", "numpy", "matplotlib")
)


def _write_synthetic_fish_video(
    output_path: Path,
    *,
    width: int,
    height: int,
    y_positions: list[int | None],
    fps: float = 10.0,
) -> None:
    import cv2
    import numpy as np

    writer = cv2.VideoWriter(
        str(output_path),
        cv2.VideoWriter_fourcc(*"MJPG"),
        fps,
        (width, height),
    )
    assert writer.isOpened(), f"Could not create synthetic video: {output_path}"
    try:
        for idx, y_pos in enumerate(y_positions):
            # Bright water-filled tank background across entire cropped frame
            frame = np.full((height, width, 3), 220, dtype=np.uint8)
            if y_pos is not None:
                x_pos = min(width - 40, 60 + idx * 12)
                cv2.ellipse(
                    frame,
                    (x_pos, int(y_pos)),
                    (16, 8),
                    0,
                    0,
                    360,
                    (20, 20, 20),
                    -1,
                )
            writer.write(frame)
    finally:
        writer.release()


@unittest.skipUnless(HAS_VIDEO_STACK, "OpenCV/NumPy/Matplotlib test stack is not installed")
class CroppedVideoModeTests(unittest.TestCase):
    def test_divider_height_half_for_720x400_and_720x1280(self) -> None:
        import cv2
        from fish_phd.tracking import OpenCVVideoProcessor

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for width, height, expected_div in ((720, 400, 200), (720, 1280, 640)):
                video_path = base / f"cropped_{width}x{height}.avi"
                y_positions = [None] * 5 + [100] * 10
                _write_synthetic_fish_video(
                    video_path,
                    width=width,
                    height=height,
                    y_positions=y_positions,
                )
                attempt_dir = base / f"attempt_{width}x{height}"
                attempt_dir.mkdir()

                OpenCVVideoProcessor().process(
                    video_path,
                    attempt_dir,
                    {
                        "analysis_mode": "PRE_CROPPED_VIDEO",
                        "warmup_frames": 5,
                        "minimum_contour_area_px": 25.0,
                        "minimum_detection_coverage": 0.5,
                    },
                )

                metadata = json.loads((attempt_dir / "run_metadata.json").read_text(encoding="utf-8"))
                metrics = json.loads((attempt_dir / "metrics.json").read_text(encoding="utf-8"))
                quality = json.loads((attempt_dir / "quality_report.json").read_text(encoding="utf-8"))
                self.assertEqual(metadata["analysis_mode"], "PRE_CROPPED_VIDEO")
                self.assertEqual(metadata["frame_width_px"], width)
                self.assertEqual(metadata["frame_height_px"], height)
                self.assertEqual(metadata["zone_divider_y_px"], expected_div)
                self.assertEqual(quality["zone_divider_y_px"], expected_div)
                self.assertEqual(
                    metrics["total_tracked_distance"]["parameters"]["zone_divider_y_px"],
                    expected_div,
                )

                # Verify horizontal green dividing line across full frame width in tracked video
                cap = cv2.VideoCapture(str(attempt_dir / "tracked_output.mp4"))
                self.assertTrue(cap.isOpened())
                ok, frame = cap.read()
                cap.release()
                self.assertTrue(ok)
                self.assertEqual(frame.shape[0], height)
                self.assertEqual(frame.shape[1], width)
                # Verify horizontal yellow dividing line across full frame width in tracked video (BGR: 0, 255, 255)
                left_px = frame[expected_div, 5]
                mid_px = frame[expected_div, width // 2]
                right_px = frame[expected_div, width - 5]
                for px in (left_px, mid_px, right_px):
                    self.assertGreater(int(px[1]), int(px[0]) + 80)
                    self.assertGreater(int(px[2]), int(px[0]) + 80)

    def test_zone_classification_top_bottom_and_unknown_in_400px_video(self) -> None:
        from fish_phd.tracking import OpenCVVideoProcessor

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            video_path = base / "tank_720x400.avi"
            # Frames 1-5: warmup (no fish), 6-10: Y=100 (TOP), 11-12: missing (UNKNOWN), 13-17: Y=300 (BOTTOM)
            y_positions: list[int | None] = (
                [None] * 5 + [100] * 5 + [None] * 2 + [300] * 5
            )
            _write_synthetic_fish_video(
                video_path,
                width=720,
                height=400,
                y_positions=y_positions,
            )
            before_sha = hashlib.sha256(video_path.read_bytes()).hexdigest()
            attempt_dir = base / "attempt"
            attempt_dir.mkdir()

            result = OpenCVVideoProcessor().process(
                video_path,
                attempt_dir,
                {
                    "analysis_mode": "PRE_CROPPED_VIDEO",
                    "warmup_frames": 5,
                    "minimum_contour_area_px": 25.0,
                    "minimum_detection_coverage": 0.5,
                },
            )

            # Original video remains completely untouched
            self.assertEqual(hashlib.sha256(video_path.read_bytes()).hexdigest(), before_sha)

            with (attempt_dir / "trajectory.csv").open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))

            self.assertEqual(len(rows), 17)
            # Warmup frames have UNKNOWN zone
            for row in rows[:5]:
                self.assertEqual(row["detection_status"], "WARMUP")
                self.assertEqual(row["zone"], "UNKNOWN")

            # Y = 100 -> TOP
            for row in rows[5:10]:
                self.assertEqual(row["detection_status"], "DETECTED")
                self.assertAlmostEqual(float(row["y"]), 100.0, delta=3.0)
                self.assertEqual(row["zone"], "TOP")

            # Missing fish -> UNKNOWN (never TOP or BOTTOM)
            for row in rows[10:12]:
                self.assertEqual(row["detection_status"], "MISSING")
                self.assertEqual(row["x"], "")
                self.assertEqual(row["y"], "")
                self.assertEqual(row["zone"], "UNKNOWN")

            # Y = 300 -> BOTTOM
            for row in rows[12:17]:
                self.assertEqual(row["detection_status"], "DETECTED")
                self.assertAlmostEqual(float(row["y"]), 300.0, delta=3.0)
                self.assertEqual(row["zone"], "BOTTOM")

            # Verify every detected coordinate falls strictly within cropped dimensions (0..720, 0..400)
            detected_rows = [r for r in rows if r["detection_status"] == "DETECTED"]
            for row in detected_rows:
                self.assertGreaterEqual(float(row["x"]), 0.0)
                self.assertLessEqual(float(row["x"]), 720.0)
                self.assertGreaterEqual(float(row["y"]), 0.0)
                self.assertLessEqual(float(row["y"]), 400.0)

            # Verify CSV zone counts match metrics.json and occupancy denominator excludes UNKNOWN
            csv_top = sum(1 for r in detected_rows if r["zone"] == "TOP")
            csv_bottom = sum(1 for r in detected_rows if r["zone"] == "BOTTOM")
            self.assertEqual(csv_top, 5)
            self.assertEqual(csv_bottom, 5)

            # Verify metrics exclude UNKNOWN from zone occupancy
            occupancy = result["metrics_summary"]["zone_occupancy"]["value"]
            self.assertIn("TOP", occupancy)
            self.assertIn("BOTTOM", occupancy)
            self.assertNotIn("UNKNOWN", occupancy)
            self.assertAlmostEqual(sum(occupancy.values()), 1.0, places=6)

            # Verify all plots and deliverables are generated cleanly
            for fig_name in (
                "spatial_heatmap.png",
                "trajectory.png",
                "velocity_plot.png",
                "zone_occupancy.png",
                "behavior_dashboard.png",
            ):
                fig_path = attempt_dir / fig_name
                self.assertTrue(fig_path.is_file(), fig_name)
                self.assertGreater(fig_path.stat().st_size, 1000)

    def test_metrics_exclude_unknown_zone_from_occupancy(self) -> None:
        trajectory = [
            {"frame": 1, "timestamp_seconds": 0.0, "x": 100.0, "y": 100.0, "zone": "TOP"},
            {"frame": 2, "timestamp_seconds": 0.1, "x": 105.0, "y": 100.0, "zone": "TOP"},
            {"frame": 3, "timestamp_seconds": 0.2, "x": None, "y": None, "zone": "UNKNOWN"},
            {"frame": 4, "timestamp_seconds": 0.3, "x": 105.0, "y": 300.0, "zone": "BOTTOM"},
            {"frame": 5, "timestamp_seconds": 0.4, "x": 110.0, "y": 300.0, "zone": "BOTTOM"},
        ]
        metrics = compute_video_metrics(
            trajectory,
            fps=10.0,
            frame_width=720,
            frame_height=400,
            parameters=MetricParameters(latency_target_zone="TOP"),
        )
        occupancy = metrics["zone_occupancy"]["value"]
        self.assertEqual(set(occupancy.keys()), {"TOP", "BOTTOM"})
        self.assertAlmostEqual(occupancy["TOP"], 2.0 / 3.0, places=6)
        self.assertAlmostEqual(occupancy["BOTTOM"], 1.0 / 3.0, places=6)
        self.assertEqual(metrics["latency_to_designated_zone"]["value"], 0.0)

    def test_old_calibration_data_is_never_loaded_or_applied_in_pre_cropped_mode(self) -> None:
        from fish_phd.tracking import OpenCVVideoProcessor

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            # Save old calibration polygon & divider at Y=640 on disk
            old_geom = TankGeometry(
                polygon_px=[[200, 250], [500, 250], [500, 900], [200, 900]],
                dividing_line_px=[[200, 640], [500, 640]],
                frame_width=720,
                frame_height=1280,
                status="APPROVED",
            )
            save_calibration(workspace, "1", "Video_001", old_geom)

            dose_dir = workspace / "1st dose NTT Videos cropped"
            dose_dir.mkdir()
            vid_path = dose_dir / "cropped_01.avi"
            # Fish swims at x=60..168, y=100 — OUTSIDE old polygon [200..500, 250..900]
            _write_synthetic_fish_video(
                vid_path,
                width=720,
                height=400,
                y_positions=[None] * 5 + [100] * 10,
            )

            attempt_dir = workspace / "attempt"
            attempt_dir.mkdir()

            # Even if legacy calibration keys are passed alongside PRE_CROPPED_VIDEO, they must be ignored
            OpenCVVideoProcessor().process(
                vid_path,
                attempt_dir,
                {
                    "analysis_mode": "PRE_CROPPED_VIDEO",
                    "roi_polygon_px": old_geom.polygon_px,
                    "dividing_line_px": old_geom.dividing_line_px,
                    "zone_divider_y_px": 640,
                    "warmup_frames": 5,
                    "minimum_contour_area_px": 25.0,
                },
            )

            metadata = json.loads((attempt_dir / "run_metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(metadata["zone_divider_y_px"], 200)
            self.assertIsNone(metadata["parameters"]["roi_polygon_px"])
            self.assertIsNone(metadata["parameters"]["dividing_line_px"])
            self.assertEqual(metadata["parameters"]["calibration_status"], "BYPASSED_PRE_CROPPED_VIDEO")

            with (attempt_dir / "trajectory.csv").open(newline="", encoding="utf-8") as handle:
                detected = [r for r in csv.DictReader(handle) if r["detection_status"] == "DETECTED"]
            # Must detect fish across the full cropped frame, not masked out by old polygon
            self.assertEqual(len(detected), 10)
            self.assertTrue(all(r["zone"] == "TOP" for r in detected))

    def test_cropped_discovery_avoids_originals_and_preserves_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            dose_dir = workspace / "1st dose NTT Videos"
            cropped_sub = dose_dir / "cropped"
            cropped_sub.mkdir(parents=True)

            orig = dose_dir / "VID_original.avi"
            crop = cropped_sub / "VID_original_cropped.avi"
            _write_synthetic_fish_video(orig, width=720, height=1280, y_positions=[600] * 8)
            _write_synthetic_fish_video(crop, width=720, height=400, y_positions=[100] * 8)

            orig_sha = hashlib.sha256(orig.read_bytes()).hexdigest()
            crop_sha = hashlib.sha256(crop.read_bytes()).hexdigest()

            chosen_folder = discover_dose_folder(workspace, 1, prefer_cropped=True)
            self.assertEqual(chosen_folder, cropped_sub)

            selected_from_parent = select_preferred_video_paths(dose_dir, prefer_cropped=True)
            self.assertEqual(selected_from_parent, [crop])
            self.assertEqual(hashlib.sha256(orig.read_bytes()).hexdigest(), orig_sha)
            self.assertEqual(hashlib.sha256(crop.read_bytes()).hexdigest(), crop_sha)

            # Android/gallery .trashed-* files must be ignored without deleting them
            trashed = dose_dir / ".trashed-1798610910-VID_original.mp4"
            trashed.write_bytes(b"trashed-placeholder")
            selected_with_trashed = select_preferred_video_paths(dose_dir, prefer_cropped=True)
            self.assertEqual(selected_with_trashed, [crop])
            self.assertTrue(trashed.is_file())

    def test_legacy_runs_marked_stale_reprocessing_versions_and_wizard_no_calibration_prompts(self) -> None:
        from fish_phd.tracking import OpenCVVideoProcessor

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            internal_dir = workspace / ".fish_phd_internal"
            export_dir = workspace / "FISH_PHD_RESULTS"

            # Set up Dose 1 legacy calibrated run_001
            orig_dir = workspace / "orig_dose1"
            orig_dir.mkdir()
            orig_vid = orig_dir / "fish_orig.avi"
            _write_synthetic_fish_video(orig_vid, width=720, height=1280, y_positions=[None] * 3 + [400] * 6)

            project = FishPhDProject.initialize(internal_dir, export_root=export_dir)
            project.configure_dose(1, orig_dir)
            project.discover_dose(1)
            project.process_dose(
                1,
                processor_factory=lambda _vid: OpenCVVideoProcessor(),
                parameters={
                    "analysis_mode": "LEGACY_CALIBRATED",
                    "roi_polygon_px": [[50, 200], [670, 200], [670, 900], [50, 900]],
                    "dividing_line_px": [[50, 550], [670, 550]],
                    "warmup_frames": 3,
                    "minimum_contour_area_px": 25.0,
                    "minimum_detection_coverage": 0.5,
                },
            )
            project.approve_dose_run(1, allow_exploratory=True)

            # Mark legacy calibrated runs stale for PRE_CROPPED_VIDEO
            stale_doses = project.mark_legacy_runs_stale("PRE_CROPPED_VIDEO")
            self.assertEqual(stale_doses, [1])
            state = project.status()
            self.assertEqual(state["doses"]["1"]["status"], "REVIEW")
            self.assertEqual(state["doses"]["1"]["summary_status"], "STALE")
            self.assertTrue(state["doses"]["1"]["runs"][0]["stale"])
            self.assertEqual(state["final_comparison_status"], "STALE")
            self.assertTrue((export_dir / "STALE_NOTICE.md").is_file())

            # Reprocess with cropped videos -> creates run_002 while preserving run_001
            crop_doses = []
            for d in (1, 2, 3):
                cdir = workspace / f"cropped_dose_{d}"
                cdir.mkdir()
                _write_synthetic_fish_video(
                    cdir / f"dose{d}_cropped.avi",
                    width=720,
                    height=400,
                    y_positions=[None] * 3 + [60 + d * 70] * 6,
                )
                crop_doses.append(cdir)

            answers = iter([str(crop_doses[0]), "1", str(crop_doses[1]), "1", str(crop_doses[2]), "1"])
            prompts: list[str] = []
            rc = run_wizard(
                internal_dir,
                export_path=export_dir,
                input_func=lambda p: prompts.append(p) or next(answers),
                output_func=lambda *_: None,
                processor_factory=lambda _vid: OpenCVVideoProcessor(),
                parameters={
                    "warmup_frames": 3,
                    "minimum_contour_area_px": 25.0,
                    "minimum_detection_coverage": 0.5,
                },
                include_final_dashboard=False,
            )
            self.assertEqual(rc, 0)

            all_prompts = " ".join(prompts).casefold()
            for forbidden in ("calibration", "roi", "fish id", "tank", "subject", "metadata"):
                self.assertNotIn(forbidden, all_prompts)

            # Verify run_001 preserved & run_002 active, and rollback works
            final_project = FishPhDProject.open(internal_dir, export_root=export_dir)
            d1_runs = final_project.status()["doses"]["1"]["runs"]
            self.assertEqual([r["run_id"] for r in d1_runs], ["run_001", "run_002"])
            self.assertEqual(final_project.status()["doses"]["1"]["active_run_id"], "run_002")

            restored = final_project.rollback_dose_run(1)
            self.assertEqual(restored, "run_001")
            self.assertEqual(final_project.status()["doses"]["1"]["active_run_id"], "run_001")

    def test_archive_legacy_public_results_and_refuse_uncropped_legacy_inputs(self) -> None:
        from fish_phd.models import WorkflowError
        from fish_phd.tracking import OpenCVVideoProcessor

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            internal_dir = workspace / ".fish_phd_internal"
            export_dir = workspace / "FISH_PHD_RESULTS"

            orig_dir = workspace / "orig_dose1"
            orig_dir.mkdir()
            orig_vid = orig_dir / "fish_orig.avi"
            _write_synthetic_fish_video(orig_vid, width=720, height=1280, y_positions=[None] * 3 + [400] * 6)
            orig_sha = hashlib.sha256(orig_vid.read_bytes()).hexdigest()

            project = FishPhDProject.initialize(internal_dir, export_root=export_dir)
            project.configure_dose(1, orig_dir)
            project.discover_dose(1)
            project.process_dose(
                1,
                processor_factory=lambda _vid: OpenCVVideoProcessor(),
                parameters={
                    "analysis_mode": "LEGACY_CALIBRATED",
                    "roi_polygon_px": [[50, 200], [670, 200], [670, 900], [50, 900]],
                    "dividing_line_px": [[50, 550], [670, 550]],
                    "warmup_frames": 3,
                    "minimum_contour_area_px": 25.0,
                    "minimum_detection_coverage": 0.5,
                },
            )
            project.approve_dose_run(1, allow_exploratory=True)
            (export_dir / "Calibration_Review").mkdir(parents=True)
            (export_dir / "Calibration_Review" / "sheet.png").write_bytes(b"fake-png")

            archive_info = project.archive_legacy_public_results()
            self.assertGreater(archive_info["archived_count"], 0)
            archive_dir = Path(archive_info["archive_dir"])
            self.assertTrue((archive_dir / "archive_manifest.json").is_file())
            self.assertTrue((archive_dir / "Calibration_Review" / "sheet.png").is_file())
            self.assertTrue((export_dir / "README.md").is_file())
            self.assertFalse((export_dir / "Calibration_Review").exists())
            self.assertFalse((export_dir / "Dose_1").exists())

            project.mark_legacy_runs_stale("PRE_CROPPED_VIDEO", clear_dose_folders=True)
            project.configure_dose(1, orig_dir, allow_exploratory=True)
            with self.assertRaisesRegex(WorkflowError, "uncropped legacy recordings"):
                project.discover_dose(1, prefer_cropped=True)
            self.assertEqual(hashlib.sha256(orig_vid.read_bytes()).hexdigest(), orig_sha)


if __name__ == "__main__":
    unittest.main()
