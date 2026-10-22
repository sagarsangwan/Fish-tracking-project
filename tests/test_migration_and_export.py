from __future__ import annotations

import csv
from pathlib import Path
import shutil
import tempfile
import unittest

from fish_phd.models import ExperimentalDesign
from fish_phd.project import FishPhDProject
from tests.test_automated_workflow import SyntheticProcessor, make_dose


class MigrationAndExportTests(unittest.TestCase):
    def test_migration_moves_internal_state_and_cleans_public_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            legacy_dir = workspace / "FISH_PHD_RESULTS"
            internal_dir = workspace / ".fish_phd_internal"

            # Create legacy structure
            legacy_project = FishPhDProject.initialize(legacy_dir)
            dose_folder = make_dose(workspace, 1, ("fish1.mp4", "fish2.mp4"))
            legacy_project.configure_dose(1, dose_folder)
            legacy_project.discover_dose(1)

            self.assertTrue((legacy_dir / "project_state.json").exists())
            self.assertTrue((legacy_dir / "run_history").exists())

            # Perform safe migration
            migrated = FishPhDProject.migrate_legacy_layout(workspace)
            self.assertTrue(migrated)

            # Internal state must exist in private directory
            self.assertTrue((internal_dir / "project_state.json").exists())
            self.assertTrue((internal_dir / "run_history").exists())
            self.assertTrue((internal_dir / "Dose_1").exists())

            # Public directory must be clean of internal state
            self.assertFalse((legacy_dir / "project_state.json").exists())
            self.assertFalse((legacy_dir / "run_history").exists())
            self.assertTrue((legacy_dir / "README.md").exists())

            # Resuming project from internal directory
            resumed = FishPhDProject.open(internal_dir, export_root=legacy_dir)
            self.assertEqual(resumed.status()["doses"]["1"]["status"], "DISCOVERED")
            self.assertEqual(len(resumed.status()["doses"]["1"]["videos"]), 2)
            self.assertEqual(resumed.export_root, legacy_dir.resolve())

    def test_public_export_cleanliness_and_exact_naming(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            internal_dir = workspace / ".fish_phd_internal"
            export_dir = workspace / "FISH_PHD_RESULTS"

            project = FishPhDProject.initialize(internal_dir, export_root=export_dir)
            dose1 = make_dose(workspace, 1, ("fish1.mp4", "fish2.mp4"))
            project.configure_dose(1, dose1)
            project.discover_dose(1)

            factory = lambda video_id: SyntheticProcessor(video_id)
            project.process_dose(1, processor_factory=factory, parameters={})
            project.approve_dose_run(1)

            # Check export directory layout for Dose 1
            export_dose = export_dir / "Dose_1"
            self.assertTrue(export_dose.is_dir())
            self.assertTrue((export_dose / "Dose_1_Summary.csv").is_file())
            self.assertTrue((export_dose / "Dose_1_Dashboard.png").is_file())
            self.assertFalse((export_dose / "dose_quality_report.json").exists())
            self.assertFalse((export_dose / "versions").exists())

            # Check exact video deliverables in Video_001
            v1_dir = export_dose / "Video_001"
            expected_deliverables = [
                "01_Tracked_Video.mp4",
                "02_Spatial_Heatmap.png",
                "03_Swimming_Trajectory.png",
                "04_Swimming_Speed.png",
                "05_Zone_Occupancy.png",
                "06_Behavior_Dashboard.png",
                "07_Frame_Metrics.csv",
                "08_Video_Report.md",
            ]
            for filename in expected_deliverables:
                file_path = v1_dir / filename
                self.assertTrue(file_path.is_file(), f"Missing deliverable: {filename}")
                self.assertGreater(file_path.stat().st_size, 0)

            # Ensure NO internal json or attempts in public video directory
            for path in v1_dir.iterdir():
                self.assertFalse(path.name.endswith(".json"), f"Internal JSON exposed: {path.name}")
                self.assertFalse(path.is_dir(), f"Unexpected directory in public video export: {path.name}")

            # Verify report contents
            report_text = (v1_dir / "08_Video_Report.md").read_text(encoding="utf-8")
            self.assertIn("Video Behavioral Analysis Report", report_text)
            self.assertIn("Tracking Quality Control (QC)", report_text)
            self.assertIn("PASS", report_text)

    def test_multi_dose_lifecycle_final_conclusion_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            internal_dir = workspace / ".fish_phd_internal"
            export_dir = workspace / "FISH_PHD_RESULTS"

            project = FishPhDProject.initialize(internal_dir, export_root=export_dir)
            factory = lambda video_id: SyntheticProcessor(video_id)

            # Process all 3 doses
            for dose_num in (1, 2, 3):
                dose_folder = make_dose(workspace, dose_num, ("fish_a.mp4", "fish_b.mp4"))
                project.configure_dose(dose_num, dose_folder)
                project.discover_dose(dose_num)
                project.process_dose(dose_num, processor_factory=factory, parameters={})
                project.approve_dose_run(dose_num)

            # Generate final conclusion
            project.generate_final_reports(include_dashboard=True)

            # Verify Final_Conclusion in export_dir
            final_dir = export_dir / "Final_Conclusion"
            self.assertTrue(final_dir.is_dir())
            expected_final = [
                "01_Dose_Comparison.csv",
                "02_Dose_Comparison_Dashboard.png",
                "03_Speed_Comparison.png",
                "04_Occupancy_Comparison.png",
                "05_Movement_Comparison.png",
                "06_Final_Research_Report.md",
            ]
            for filename in expected_final:
                p = final_dir / filename
                self.assertTrue(p.is_file(), f"Missing final conclusion output: {filename}")
                self.assertGreater(p.stat().st_size, 0)

            # Ensure NO JSON files in public Final_Conclusion
            for p in final_dir.iterdir():
                self.assertFalse(p.name.endswith(".json"), f"JSON exposed in Final_Conclusion: {p.name}")

            # Verify export root README.md
            readme_path = export_dir / "README.md"
            self.assertTrue(readme_path.is_file())
            self.assertIn("Fish Behavioral Tracking", readme_path.read_text(encoding="utf-8"))

            # Reprocess Dose 1 and verify rollback cleans/updates export
            project.process_dose(1, processor_factory=factory, parameters={})
            project.approve_dose_run(1)

            # Roll back Dose 1
            restored_run = project.rollback_dose_run(1)
            self.assertEqual(restored_run, "run_001")

            # Final conclusion must be invalidated and removed from export until regenerated
            self.assertFalse(final_dir.exists())
            self.assertEqual(project.status()["final_comparison_status"], "STALE")

            # Regenerate final conclusion after rollback
            project.generate_final_reports(include_dashboard=True)
            self.assertTrue(final_dir.is_dir())
            self.assertTrue((final_dir / "06_Final_Research_Report.md").is_file())

    def test_export_portability_independent_of_application(self) -> None:
        """Verify that public export deliverables can be copied anywhere and read without Python code."""
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            internal_dir = workspace / ".fish_phd_internal"
            export_dir = workspace / "FISH_PHD_RESULTS"
            external_drive = workspace / "Researcher_USB_Drive"

            project = FishPhDProject.initialize(internal_dir, export_root=export_dir)
            dose1 = make_dose(workspace, 1, ("recording.mp4",))
            project.configure_dose(1, dose1)
            project.discover_dose(1)
            project.process_dose(1, processor_factory=lambda vid: SyntheticProcessor(vid), parameters={})
            project.approve_dose_run(1)

            # Copy export deliverables to standalone external location
            shutil.copytree(export_dir, external_drive)

            # Verify researcher can inspect without internal dependencies
            self.assertTrue((external_drive / "README.md").is_file())
            summary_csv = external_drive / "Dose_1" / "Dose_1_Summary.csv"
            self.assertTrue(summary_csv.is_file())
            with summary_csv.open("r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]["video_id"], "Video_001")

            frame_csv = external_drive / "Dose_1" / "Video_001" / "07_Frame_Metrics.csv"
            self.assertTrue(frame_csv.is_file())
            with frame_csv.open("r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)
                self.assertGreater(len(rows), 0)
