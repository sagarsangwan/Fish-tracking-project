"""Automated tests for behavioral visualization, event reliability, temporal windows, depth, QC, and reports."""

from __future__ import annotations

import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from fish_phd.behavioral_events import OnlineZoneTransitionTracker, compute_behavioral_events
from fish_phd.control_group import _summarize_csv_metrics
from fish_phd.metrics import MetricParameters, compute_video_metrics
from fish_phd.package_reports import build_dose_summary_excel, build_video_docx, build_video_excel

HAS_STACK = all(
    importlib.util.find_spec(name) is not None
    for name in ("cv2", "numpy", "matplotlib", "openpyxl", "docx")
)


def _synthetic_trajectory_with_events() -> list[dict]:
    """Create a 10 fps scored trajectory (40s = 400 frames) in 720x400 px crop (divider_y = 200)."""
    rows: list[dict] = []
    for idx in range(400):
        fn = idx + 1
        t = idx * 0.1
        # 0-4.9s (frames 1-50): stable BOTTOM moving smoothly at 30 px/s (> 15 px/s)
        if idx < 50:
            x, y = 100.0 + idx * 3.0, 300.0
            zone, stat = "BOTTOM", "DETECTED"
        # 5.0-5.4s (frames 51-55): boundary jitter around divider_y=200 (+/- 4px inside 10px hysteresis band)
        elif idx < 55:
            x = 250.0 + (idx - 50) * 3.0
            y = 197.0 if idx % 2 == 0 else 203.0
            zone, stat = ("TOP" if y < 200 else "BOTTOM"), "DETECTED"
        # 5.5-5.6s (frames 56-57): brief 0.2s (<0.25s dwell) excursion just above hysteresis
        elif idx < 57:
            x, y = 265.0 + (idx - 55) * 3.0, 150.0
            zone, stat = "TOP", "DETECTED"
        # 5.7-9.9s (frames 58-100): firmly back in BOTTOM moving at 30 px/s
        elif idx < 100:
            x, y = 271.0 + (idx - 57) * 3.0, 300.0
            zone, stat = "BOTTOM", "DETECTED"
        # 10.0-19.9s (frames 101-200): genuine crossing to TOP (stays >= 0.25s) with stationary bout 12.0-15.0s
        elif idx < 200:
            if 120 <= idx <= 150:
                x, y = 260.0, 100.0  # 0 px/s for 3.0s -> qualifying provisional freezing proxy bout
            elif idx < 120:
                x, y = 260.0 - (120 - idx) * 3.0, 100.0
            else:
                x, y = 260.0 + (idx - 150) * 3.0, 100.0
            zone, stat = "TOP", "DETECTED"
        # 20.0-22.9s (frames 201-230): long missing-detection gap (3.0s) while fish moves from TOP -> BOTTOM
        elif idx < 230:
            x, y = None, None
            zone, stat = "UNKNOWN", "MISSING"
        # 23.0-29.9s (frames 231-300): reappears in BOTTOM moving at 30 px/s (NOT a crossing after 3.0s gap)
        elif idx < 300:
            x, y = 200.0 + (idx - 230) * 3.0, 310.0
            zone, stat = "BOTTOM", "DETECTED"
        # 30.0-34.9s (frames 301-350): genuine crossing BOTTOM -> TOP, then 35.0-39.9s genuine TOP -> BOTTOM crossing
        elif idx < 350:
            x, y = 410.0 + (idx - 300) * 3.0, 80.0
            zone, stat = "TOP", "DETECTED"
        else:
            x, y = 560.0 - (idx - 350) * 3.0, 320.0
            zone, stat = "BOTTOM", "DETECTED"
        rows.append(
            {
                "frame": fn,
                "timestamp_seconds": t,
                "x": x,
                "y": y,
                "zone": zone,
                "speed": None,
                "candidate_count": 1 if stat == "DETECTED" else 0,
                "detection_status": stat,
            }
        )
    return rows


class BehavioralEnhancementsTests(unittest.TestCase):
    def test_first_observation_vs_genuine_crossing_and_initial_occupancy(self) -> None:
        # Fish starts in TOP, stays 2s, crosses to BOTTOM at 2.0s, never crosses back to TOP
        traj = []
        for i in range(40):
            y = 80.0 if i < 20 else 320.0
            traj.append(
                {
                    "frame": i + 1,
                    "timestamp_seconds": i * 0.1,
                    "x": 100.0 + i * 2.0,
                    "y": y,
                    "zone": "TOP" if y < 200 else "BOTTOM",
                    "candidate_count": 1,
                    "detection_status": "DETECTED",
                }
            )
        ev = compute_behavioral_events(traj, fps=10.0, frame_width=720, frame_height=400, divider_y=200.0)
        fe = ev["first_entries"]
        self.assertEqual(fe["initial_stable_zone"], "TOP")
        self.assertEqual(fe["first_observed_top"]["timestamp_s"], 0.0)
        self.assertEqual(fe["first_observed_top"]["status"], "OBSERVED")
        self.assertEqual(fe["first_observed_bottom"]["timestamp_s"], 2.0)
        self.assertIsNone(fe["first_bottom_to_top_crossing"]["timestamp_s"])
        self.assertEqual(fe["first_bottom_to_top_crossing"]["status"], "NOT OBSERVED (INITIAL OCCUPANCY ONLY)")
        self.assertAlmostEqual(fe["first_top_to_bottom_crossing"]["timestamp_s"], 2.0, places=3)
        self.assertEqual(ev["zone_visit_summary"]["reliable_transitions"], 1)

    def test_insufficient_tracking_vs_not_observed_states(self) -> None:
        empty_traj = [
            {"frame": i + 1, "timestamp_seconds": i * 0.1, "x": None, "y": None, "zone": "UNKNOWN", "detection_status": "MISSING"}
            for i in range(10)
        ]
        ev_empty = compute_behavioral_events(empty_traj, fps=10.0, frame_width=720, frame_height=400, divider_y=200.0)
        self.assertEqual(ev_empty["first_entries"]["first_observed_top"]["status"], "UNKNOWN")
        self.assertEqual(ev_empty["first_entries"]["first_bottom_to_top_crossing"]["status"], "UNKNOWN")

        bottom_only = [
            {"frame": i + 1, "timestamp_seconds": i * 0.1, "x": 100.0, "y": 300.0, "zone": "BOTTOM", "detection_status": "DETECTED"}
            for i in range(10)
        ]
        ev_bot = compute_behavioral_events(bottom_only, fps=10.0, frame_width=720, frame_height=400, divider_y=200.0)
        self.assertEqual(ev_bot["first_entries"]["first_observed_top"]["status"], "NOT OBSERVED")
        self.assertEqual(ev_bot["first_entries"]["first_bottom_to_top_crossing"]["status"], "NOT OBSERVED")

    def test_hysteresis_dwell_gap_freezing_windows_and_depth(self) -> None:
        traj = _synthetic_trajectory_with_events()
        metrics = compute_video_metrics(
            traj,
            fps=10.0,
            frame_width=720,
            frame_height=400,
            parameters=MetricParameters(latency_target_zone="TOP"),
            context_parameters={"zone_divider_y_px": 200},
        )
        ev = compute_behavioral_events(traj, fps=10.0, frame_width=720, frame_height=400, divider_y=200.0)

        # Jitter + short <0.25s excursion inflate raw transitions, whereas reliable ignores both + 3.0s gap!
        self.assertGreater(metrics["zone_transitions"]["value"], metrics["reliable_zone_transitions"]["value"])
        # Expected genuine crossings: 10.0s (B->T), 30.0s (B->T), 35.0s (T->B) = 3 genuine crossings (20s->23s gap skipped!)
        self.assertEqual(ev["zone_visit_summary"]["reliable_transitions"], 3)
        self.assertGreaterEqual(ev["zone_visit_summary"]["gap_suppressed_transitions"], 1)
        self.assertAlmostEqual(ev["first_entries"]["first_bottom_to_top_crossing"]["timestamp_s"], 10.0, places=3)
        self.assertAlmostEqual(ev["first_entries"]["first_top_to_bottom_crossing"]["timestamp_s"], 35.0, places=3)
        # First observed TOP happened at jitter frame 51 (t=5.0s), distinct from first genuine crossing (10.0s)!
        self.assertAlmostEqual(ev["first_entries"]["first_observed_top"]["timestamp_s"], 5.0, places=3)

        # Freezing bout: stationary frames 120..150 (3.0s) in TOP; missing gap 200..229 NOT counted!
        fs = ev["freezing_summary"]
        self.assertEqual(fs["validation_label"], "PROVISIONAL LOW-MOVEMENT / FREEZING PROXY")
        self.assertEqual(fs["bout_count"], 1)
        self.assertAlmostEqual(fs["total_duration_s"], 3.0, places=2)
        self.assertEqual(ev["freezing_events"][0]["predominant_zone"], "TOP")

        # Missing gap duration
        self.assertEqual(ev["qc_details"]["missing_interval_count"], 1)
        self.assertAlmostEqual(ev["qc_details"]["max_tracking_gap_s"], 2.9, places=1)

        # 30s Temporal windows (40s total -> 2 windows: 0-30s and 30-40s)
        tw = ev["temporal_windows"]
        self.assertEqual(len(tw), 2)
        self.assertAlmostEqual(sum(w["low_movement_duration_s"] for w in tw), fs["total_duration_s"], places=2)

        # Normalized depth = 100 * y / 400 (frame idx 0 has y=300 -> 75%, gap frame idx 200 -> None)
        self.assertAlmostEqual(ev["frame_annotations"][0]["normalized_depth_percent"], 75.0, places=3)
        self.assertIsNone(ev["frame_annotations"][200]["normalized_depth_percent"])

    @unittest.skipUnless(HAS_STACK, "OpenCV/NumPy/Matplotlib/openpyxl/python-docx stack required")
    def test_video_hud_charts_reports_and_csv_refresh_without_decode(self) -> None:
        import cv2
        import docx
        import numpy as np
        import openpyxl

        from fish_phd.tracking import OpenCVVideoProcessor, recompute_derived_artifacts_from_csv

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            video_path = base / "hud_test_640x360.avi"
            width, height = 640, 360
            fps = 10.0
            writer = cv2.VideoWriter(str(video_path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (width, height))
            self.assertTrue(writer.isOpened())
            # 5 warmup, 15 BOTTOM (y=270), 5 missing (0.5s), 15 TOP (y=90) -> total 40 frames
            for idx in range(40):
                frame = np.full((height, width, 3), 215, dtype=np.uint8)
                if 5 <= idx < 20:
                    cv2.ellipse(frame, (100 + idx * 8, 270), (14, 7), 0, 0, 360, (15, 15, 15), -1)
                elif 25 <= idx < 40:
                    cv2.ellipse(frame, (100 + idx * 8, 90), (14, 7), 0, 0, 360, (15, 15, 15), -1)
                writer.write(frame)
            writer.release()

            attempt_dir = base / "attempt"
            attempt_dir.mkdir()
            res = OpenCVVideoProcessor().process(
                video_path,
                attempt_dir,
                {
                    "analysis_mode": "PRE_CROPPED_VIDEO",
                    "warmup_frames": 5,
                    "minimum_contour_area_px": 25.0,
                    "minimum_detection_coverage": 0.5,
                    "max_transition_gap_seconds": 1.0,
                    "minimum_zone_dwell_seconds": 0.25,
                },
            )

            # Check aspect ratio preserved (no black borders added) and yellow divider rendered
            cap = cv2.VideoCapture(str(attempt_dir / "tracked_output.mp4"))
            self.assertTrue(cap.isOpened())
            out_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            out_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            out_n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            cap.release()
            self.assertEqual((out_w, out_h, out_n), (width, height, 40))

            # Verify live OnlineZoneTransitionTracker HUD agrees with offline CSV/event metrics
            with (attempt_dir / "trajectory.csv").open(newline="", encoding="utf-8") as fh:
                csv_rows = list(csv.DictReader(fh))
            self.assertIn("stable_zone", csv_rows[0])
            self.assertIn("normalized_depth_percent", csv_rows[0])

            ev_json = json.loads((attempt_dir / "events.json").read_text(encoding="utf-8"))
            tracker = OnlineZoneTransitionTracker(divider_y=height // 2, frame_width=width, frame_height=height, fps=fps)
            for idx_r, r in enumerate(csv_rows):
                tracker.step(
                    {
                        "frame": int(r["frame"]),
                        "timestamp_seconds": float(r["timestamp_seconds"]),
                        "x": float(r["x"]) if r["x"] else None,
                        "y": float(r["y"]) if r["y"] else None,
                        "zone": r["zone"],
                        "speed": float(r["speed"]) if r["speed"] else None,
                        "detection_status": r["detection_status"],
                    },
                    is_scored=(idx_r >= 5),
                )
            tracker.finalize()
            self.assertEqual(
                tracker.hud_snapshot(detection_status="DETECTED")["reliable_transitions"],
                ev_json["zone_visit_summary"]["reliable_transitions"],
            )

            # Verify all new PNG artifacts exist
            for fn in (
                "behavior_over_time.png",
                "zone_occupancy_timeline.png",
                "freezing_events_timeline.png",
                "first_zone_entry.png",
                "freezing_by_zone.png",
                "normalized_depth_over_time.png",
                "qc_contact_sheet.png",
            ):
                self.assertTrue((attempt_dir / fn).is_file(), fn)

            # Build per-video XLSX (9 sheets) and DOCX (embedded figures) in export_dir
            exp_dir = base / "export" / "Dose_1" / "Video_001"
            exp_dir.mkdir(parents=True)
            for src_n, dst_n in (
                ("spatial_heatmap.png", "02_Spatial_Heatmap.png"),
                ("trajectory.png", "03_Swimming_Trajectory.png"),
                ("velocity_plot.png", "04_Swimming_Speed.png"),
                ("zone_occupancy.png", "05_Zone_Occupancy.png"),
                ("behavior_dashboard.png", "06_Behavior_Dashboard.png"),
                ("behavior_over_time.png", "10_Behavior_Over_Time.png"),
                ("zone_occupancy_timeline.png", "11_Zone_Occupancy_Timeline.png"),
                ("freezing_events_timeline.png", "12_Freezing_Events_Timeline.png"),
                ("first_zone_entry.png", "13_First_Zone_Entry.png"),
                ("freezing_by_zone.png", "14_Freezing_By_Zone.png"),
                ("normalized_depth_over_time.png", "15_Normalized_Depth_Over_Time.png"),
                ("qc_contact_sheet.png", "16_QC_Contact_Sheet.png"),
            ):
                (exp_dir / dst_n).write_bytes((attempt_dir / src_n).read_bytes())

            extra = _summarize_csv_metrics(csv_rows, 5, res["metrics_summary"], res["quality_control"])
            vid_rec = {
                "dose_label": "Dose 1",
                "video_id": "Video_001",
                "filename": video_path.name,
                "sha256": "0" * 64,
                "width": width,
                "height": height,
                "divider_y": height // 2,
                "fps": fps,
                "decoded_frames": 40,
                "duration_s": float(csv_rows[-1]["timestamp_seconds"]),
                "warmup_frames": 5,
                "metrics": res["metrics_summary"],
                "quality": res["quality_control"],
                "events": ev_json,
                "temporal_windows": json.loads((attempt_dir / "temporal_windows.json").read_text(encoding="utf-8"))["temporal_windows"],
                "zone_visits": json.loads((attempt_dir / "zone_visits.json").read_text(encoding="utf-8"))["zone_visits"],
                "qc_details": json.loads((attempt_dir / "qc_details.json").read_text(encoding="utf-8")),
                "rows": csv_rows,
                "export_dir": exp_dir,
                **extra,
            }
            xlsx_p = build_video_excel(vid_rec, exp_dir / "09_Video_Metrics.xlsx")
            docx_p = build_video_docx(vid_rec, exp_dir / "08_Video_Report.docx")

            wb = openpyxl.load_workbook(xlsx_p)
            for req_sheet in (
                "Behavioral Events",
                "Temporal Windows",
                "Tracking QC",
                "Zone Visit Statistics",
                "Freezing Statistics",
            ):
                self.assertIn(req_sheet, wb.sheetnames)
            wb.close()

            d = docx.Document(docx_p)
            self.assertGreaterEqual(len(d.inline_shapes), 12)

            # Test decoupled CSV-only refresh after deleting source video
            video_path.unlink()
            refreshed = recompute_derived_artifacts_from_csv(attempt_dir, video_id="Video_001")
            self.assertIn("behavior_over_time.png", refreshed["figures"])
            self.assertTrue((attempt_dir / "qc_contact_sheet.png").is_file())

    @unittest.skipUnless(HAS_STACK, "OpenCV/NumPy/Matplotlib/openpyxl stack required")
    def test_dose_summary_marks_legacy_runs_not_available_without_mixing(self) -> None:
        import openpyxl

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            int_root = base / "internal"
            exp_root = base / "export"
            att = int_root / "Dose_1" / "Video_001" / "attempts" / "run_002"
            att.mkdir(parents=True)
            exp_v = exp_root / "Dose_1" / "Video_001"
            exp_v.mkdir(parents=True)
            (exp_v / "07_Frame_Metrics.csv").write_text(
                "frame,timestamp_seconds,timestamp_source,x,y,zone,speed,contour_area_px,candidate_count,detection_status\n"
                "1,0.0,fps_fallback,100.0,300.0,BOTTOM,,200,1,DETECTED\n"
                "2,0.1,fps_fallback,100.0,100.0,TOP,2000.0,200,1,DETECTED\n",
                encoding="utf-8",
            )
            (att / "attempt.json").write_text(json.dumps({"status": "COMPLETED", "run_id": "run_002", "input_fingerprint_sha256": "abc"}), encoding="utf-8")
            (att / "run_metadata.json").write_text(json.dumps({"analysis_mode": "PRE_CROPPED_VIDEO", "input_path": "v1.mp4", "frame_width_px": 720, "frame_height_px": 400, "zone_divider_y_px": 200, "fps": 10.0, "decoded_frame_count": 2}), encoding="utf-8")
            (att / "quality_report.json").write_text(json.dumps({"status": "PASS", "detection_coverage": 1.0, "warmup_frames_excluded": 0, "invalid_tracking_interval_count": 0, "implausible_speed_interval_count": 0, "sudden_jump_interval_count": 0, "multi_candidate_frame_count": 0, "findings": []}), encoding="utf-8")
            (att / "metrics.json").write_text(
                json.dumps(
                    {
                        "latency_to_designated_zone": {"value": 0.1},
                        "zone_occupancy": {"value": {"TOP": 0.5, "BOTTOM": 0.5}},
                        "zone_transitions": {"value": 1},
                        "low_movement_total_duration": {"value": 0.0},
                        "mean_swimming_speed": {"value": 2000.0},
                        "total_tracked_distance": {"value": 200.0},
                    }
                ),
                encoding="utf-8",
            )
            out_xlsx = build_dose_summary_excel(int_root, exp_root, 1, exp_root / "Dose_1" / "Dose_1_Summary.xlsx")
            wb = openpyxl.load_workbook(out_xlsx, data_only=False)
            ws_vid = wb["Video-by-Video Comparison"]
            # Row 17 = Reliable Zone Transitions -> must say NOT AVAILABLE on legacy run
            self.assertEqual(ws_vid["A17"].value, "Reliable Zone Transitions (Hysteresis+Dwell)")
            self.assertEqual(ws_vid["B17"].value, "NOT AVAILABLE")
            wb.close()


if __name__ == "__main__":
    unittest.main()
