import tempfile
import unittest
from pathlib import Path

from fish_phd import ExperimentalDesign, FishPhDProject, WorkflowError


class SuccessfulProcessor:
    def process(self, input_path, attempt_dir, parameters):
        artifact = attempt_dir / "metrics.json"
        artifact.write_text('{"ok": true}\n', encoding="utf-8")
        return {
            "artifacts": ["metrics.json"],
            "quality_control": {"status": "PASS", "findings": []},
            "metrics_summary": {"tracking_detection_coverage": 1.0},
        }


class FailingProcessor:
    def process(self, input_path, attempt_dir, parameters):
        (attempt_dir / "partial.tmp").write_text("partial", encoding="utf-8")
        raise RuntimeError("synthetic processing failure")


class ReviewProcessor(SuccessfulProcessor):
    def process(self, input_path, attempt_dir, parameters):
        result = super().process(input_path, attempt_dir, parameters)
        result["quality_control"] = {"status": "REVIEW", "findings": ["coverage low"]}
        return result


class ProjectWorkflowTests(unittest.TestCase):
    def test_new_project_persists_unknown_design_and_blocks_dose_two(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project_path = Path(tmp) / "FISH_PHD_RESULTS"

            project = FishPhDProject.initialize(project_path)
            reopened = FishPhDProject.open(project_path)

            self.assertEqual(reopened.experimental_design, ExperimentalDesign.UNKNOWN)
            with self.assertRaisesRegex(WorkflowError, "Dose 1 must be approved"):
                reopened.configure_dose(2, Path(tmp) / "dose-2")
            with self.assertRaisesRegex(WorkflowError, "Dose 2 must be approved"):
                reopened.configure_dose(3, Path(tmp) / "dose-3")

    def test_recursive_discovery_assigns_stable_ids_and_marks_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dose = base / "dose-1"
            (dose / "nested").mkdir(parents=True)
            (dose / "fish-a.mp4").write_bytes(b"video-a")
            (dose / "nested" / "fish-b.mov").write_bytes(b"video-b")
            (dose / "nested" / "copy-of-a.avi").write_bytes(b"video-a")
            (dose / "notes.txt").write_text("not a video", encoding="utf-8")
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, dose)

            first = project.discover_dose(1)
            second = FishPhDProject.open(base / "results").discover_dose(1)

            self.assertEqual([item["video_id"] for item in first], ["Video_001", "Video_002", "Video_003"])
            self.assertEqual(
                [item["video_id"] for item in second],
                [item["video_id"] for item in first],
            )
            duplicates = [item for item in first if item["duplicate_of"]]
            self.assertEqual(len(duplicates), 1)
            self.assertFalse(duplicates[0]["included"])

    def test_processing_creates_immutable_attempt_without_auto_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dose = base / "dose-1"
            dose.mkdir()
            raw = dose / "fish.mp4"
            raw.write_bytes(b"raw-video-must-not-change")
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, dose)
            project.discover_dose(1)
            before = raw.read_bytes()

            attempt = project.process_video(
                1,
                "Video_001",
                SuccessfulProcessor(),
                parameters={"warmup_frames": 30},
            )

            self.assertEqual(attempt["run_id"], "run_001")
            self.assertEqual(attempt["approval_status"], "PENDING")
            self.assertIsNone(project.get_video(1, "Video_001")["active_run_id"])
            self.assertTrue(
                (base / "results" / "Dose_1" / "Video_001" / "attempts" / "run_001" / "attempt.json").is_file()
            )
            self.assertEqual(raw.read_bytes(), before)

    def test_each_video_uses_an_isolated_attempt_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dose = base / "dose-1"
            dose.mkdir()
            (dose / "a.mp4").write_bytes(b"raw-a")
            (dose / "b.mp4").write_bytes(b"raw-b")
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, dose)
            project.discover_dose(1)

            project.process_video(1, "Video_001", SuccessfulProcessor(), parameters={})
            project.process_video(1, "Video_002", SuccessfulProcessor(), parameters={})

            first = base / "results" / "Dose_1" / "Video_001" / "attempts" / "run_001"
            second = base / "results" / "Dose_1" / "Video_002" / "attempts" / "run_001"
            self.assertTrue((first / "metrics.json").is_file())
            self.assertTrue((second / "metrics.json").is_file())
            self.assertNotEqual(first, second)

    def test_rejected_retry_never_replaces_active_approved_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dose = base / "dose-1"
            dose.mkdir()
            (dose / "fish.mp4").write_bytes(b"raw")
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, dose)
            project.discover_dose(1)
            first = project.process_video(1, "Video_001", SuccessfulProcessor(), parameters={"threshold": 1})
            project.approve_attempt(1, "Video_001", first["run_id"])
            second = project.process_video(1, "Video_001", SuccessfulProcessor(), parameters={"threshold": 2})

            project.reject_attempt(1, "Video_001", second["run_id"], "Tracking jump")

            video = FishPhDProject.open(base / "results").get_video(1, "Video_001")
            self.assertEqual(video["active_run_id"], "run_001")
            self.assertEqual(video["attempts"][1]["approval_status"], "REJECTED")

    def test_rollback_restores_approved_run_marks_reports_stale_and_can_be_undone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dose = base / "dose-1"
            dose.mkdir()
            (dose / "fish.mp4").write_bytes(b"raw")
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, dose)
            project.discover_dose(1)
            for threshold in (1, 2):
                attempt = project.process_video(
                    1, "Video_001", SuccessfulProcessor(), parameters={"threshold": threshold}
                )
                project.approve_attempt(1, "Video_001", attempt["run_id"])

            project.restore_attempt(1, "Video_001", "run_001")
            self.assertEqual(project.get_video(1, "Video_001")["active_run_id"], "run_001")
            self.assertEqual(project.status()["doses"]["1"]["summary_status"], "STALE")

            project.undo_active_selection(1, "Video_001")
            self.assertEqual(project.get_video(1, "Video_001")["active_run_id"], "run_002")
            self.assertEqual(len(project.get_video(1, "Video_001")["attempts"]), 2)

    def test_failed_processing_preserves_approved_output_and_raw_video(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dose = base / "dose-1"
            dose.mkdir()
            raw = dose / "fish.mp4"
            raw.write_bytes(b"raw")
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, dose)
            project.discover_dose(1)
            approved = project.process_video(1, "Video_001", SuccessfulProcessor(), parameters={})
            project.approve_attempt(1, "Video_001", approved["run_id"])
            before = raw.read_bytes()

            with self.assertRaisesRegex(RuntimeError, "synthetic processing failure"):
                project.process_video(1, "Video_001", FailingProcessor(), parameters={})

            reopened = FishPhDProject.open(base / "results")
            video = reopened.get_video(1, "Video_001")
            self.assertEqual(video["active_run_id"], "run_001")
            self.assertEqual(video["attempts"][1]["status"], "FAILED")
            self.assertEqual(raw.read_bytes(), before)

    def test_dose_approval_requires_all_included_qc_passed_videos_and_unlocks_next_dose(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dose1 = base / "dose-1"
            dose2 = base / "dose-2"
            dose1.mkdir()
            dose2.mkdir()
            (dose1 / "fish.mp4").write_bytes(b"unique")
            (dose1 / "duplicate.mp4").write_bytes(b"unique")
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, dose1)
            videos = project.discover_dose(1)
            included = [item for item in videos if item["included"]]
            self.assertEqual(len(included), 1)
            attempt = project.process_video(
                1, included[0]["video_id"], SuccessfulProcessor(), parameters={}
            )
            project.approve_attempt(1, included[0]["video_id"], attempt["run_id"])

            project.approve_dose(1)
            project.configure_dose(2, dose2)

            reopened = FishPhDProject.open(base / "results")
            self.assertEqual(reopened.status()["doses"]["1"]["status"], "APPROVED")
            self.assertEqual(reopened.status()["doses"]["2"]["status"], "CONFIGURED")

    def test_qc_review_result_cannot_enter_an_approved_dose_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dose = base / "dose-1"
            dose.mkdir()
            (dose / "fish.mp4").write_bytes(b"raw")
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, dose)
            project.discover_dose(1)
            attempt = project.process_video(1, "Video_001", ReviewProcessor(), parameters={})
            project.approve_attempt(1, "Video_001", attempt["run_id"])

            with self.assertRaisesRegex(WorkflowError, "not QC-eligible"):
                project.approve_dose(1)

    def test_video_metadata_can_remain_incomplete_and_exclusion_requires_reason(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dose = base / "dose-1"
            dose.mkdir()
            (dose / "fish.mp4").write_bytes(b"raw")
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, dose)
            project.discover_dose(1)

            project.update_video_metadata(1, "Video_001", fish_id="F-7", tank_id="T-2")
            with self.assertRaisesRegex(WorkflowError, "reason"):
                project.set_video_included(1, "Video_001", False)
            project.set_video_included(1, "Video_001", False, reason="Blurred recording")

            video = FishPhDProject.open(base / "results").get_video(1, "Video_001")
            self.assertEqual(video["fish_id"], "F-7")
            self.assertIsNone(video["subject_id"])
            self.assertFalse(video["included"])

    def test_resume_reports_interrupted_attempt_without_redoing_or_changing_active_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dose = base / "dose-1"
            dose.mkdir()
            (dose / "fish.mp4").write_bytes(b"raw")
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, dose)
            project.discover_dose(1)
            attempt = project.process_video(1, "Video_001", SuccessfulProcessor(), parameters={})
            project.approve_attempt(1, "Video_001", attempt["run_id"])
            interrupted = (
                base
                / "results"
                / "Dose_1"
                / "Video_001"
                / "attempts"
                / ".run_002.incomplete-test"
            )
            interrupted.mkdir()
            (interrupted / "partial.tmp").write_text("partial", encoding="utf-8")

            reopened = FishPhDProject.open(base / "results")

            self.assertEqual(reopened.get_video(1, "Video_001")["active_run_id"], "run_001")
            self.assertEqual(reopened.list_incomplete_attempts(), [str(interrupted.resolve())])
            self.assertTrue(interrupted.exists())

    def test_resume_recovers_completed_attempt_written_before_state_commit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dose = base / "dose-1"
            dose.mkdir()
            raw = dose / "fish.mp4"
            raw.write_bytes(b"raw")
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, dose)
            project.discover_dose(1)
            orphan = (
                base / "results" / "Dose_1" / "Video_001" / "attempts" / "run_001"
            )
            orphan.mkdir()
            record = {
                "run_id": "run_001",
                "dose_number": 1,
                "video_id": "Video_001",
                "input_fingerprint_sha256": project.get_video(1, "Video_001")["fingerprint_sha256"],
                "status": "COMPLETED",
                "approval_status": "PENDING",
                "quality_control": {"status": "PASS", "findings": []},
                "metrics_summary": {},
            }
            import json

            (orphan / "attempt.json").write_text(json.dumps(record), encoding="utf-8")

            reopened = FishPhDProject.open(base / "results")

            attempts = reopened.get_video(1, "Video_001")["attempts"]
            self.assertEqual([item["run_id"] for item in attempts], ["run_001"])
            self.assertIsNone(reopened.get_video(1, "Video_001")["active_run_id"])


if __name__ == "__main__":
    unittest.main()
