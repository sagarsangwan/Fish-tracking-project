import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from fish_phd import FishPhDProject
from fish_phd.wizard import run_wizard


class SyntheticProcessor:
    processed: list[str] = []

    def __init__(self, video_id: str, *, fail_video: str | None = None) -> None:
        self.video_id = video_id
        self.fail_video = fail_video

    def process(self, input_path, attempt_dir, parameters):
        type(self).processed.append(self.video_id)
        if self.video_id == self.fail_video:
            raise RuntimeError("synthetic per-video failure")
        artifacts = {
            "tracked_video.mp4": b"annotated",
            "frame_metrics.csv": b"frame,timestamp_seconds\n1,0.0\n",
            "behavior_summary.json": b"{}\n",
            "quality_control.json": b'{"status":"PASS"}\n',
            "trajectory.png": b"png",
            "velocity_plot.png": b"png",
            "zone_occupancy.png": b"png",
            "behavior_dashboard.png": b"png",
            "spatial_heatmap.png": b"png",
        }
        for name, content in artifacts.items():
            (attempt_dir / name).write_bytes(content)
        return {
            "artifacts": list(artifacts),
            "quality_control": {"status": "PASS", "findings": []},
            "metrics_summary": {
                "mean_swimming_speed": {"value": 12.0, "unit": "px/s"},
                "total_tracked_distance": {"value": 30.0, "unit": "px"},
                "zone_occupancy": {
                    "value": {"Top": 0.25, "Bottom": 0.75},
                    "unit": "proportion",
                },
                "tracking_detection_coverage": {"value": 0.98, "unit": "proportion"},
            },
        }


def make_dose(base: Path, number: int, names=("b.mp4", "a.mp4")) -> Path:
    folder = base / f"dose-{number}"
    folder.mkdir()
    for name in names:
        (folder / name).write_bytes(f"dose-{number}-{name}".encode())
    return folder


class AutomatedWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        SyntheticProcessor.processed = []

    def test_batch_is_sequential_versioned_and_preserves_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            folder = make_dose(base, 1)
            original = {
                path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in folder.glob("*.mp4")
            }
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, folder)
            videos = project.discover_dose(1)

            batch = project.process_dose(
                1,
                processor_factory=lambda video_id: SyntheticProcessor(video_id),
                parameters={"warmup_frames": 10},
            )

            self.assertEqual([item["relative_path"] for item in videos], ["a.mp4", "b.mp4"])
            self.assertEqual(SyntheticProcessor.processed, ["Video_001", "Video_002"])
            self.assertEqual(batch["videos_processed"], 2)
            self.assertEqual(batch["successful"], 2)
            self.assertEqual(batch["failed_or_qc_flagged"], 0)
            version = base / "results" / "Dose_1" / "versions" / "run_001"
            self.assertTrue((version / "batch_result.json").is_file())
            metadata = json.loads(
                (
                    base
                    / "results"
                    / "Dose_1"
                    / "Video_001"
                    / "attempts"
                    / "run_001"
                    / "metadata.json"
                ).read_text(encoding="utf-8")
            )
            self.assertIsNone(metadata["subject_id"])
            self.assertIsNone(metadata["fish_id"])
            self.assertIsNone(metadata["tank_id"])
            self.assertIsNone(metadata["dose_concentration"])
            self.assertEqual(metadata["experimental_design"], "UNKNOWN")
            project.approve_dose_run(1)
            self.assertTrue((base / "results" / "Dose_1" / "active_run.json").is_file())
            self.assertTrue((base / "results" / "Dose_1" / "Video_001" / "tracked_video.mp4").is_file())
            self.assertTrue((base / "results" / "Dose_1" / "dose_summary.csv").is_file())
            self.assertTrue((base / "results" / "Dose_1" / "dose_dashboard.png").is_file())
            self.assertEqual(
                original,
                {
                    path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in folder.glob("*.mp4")
                },
            )

    def test_failure_does_not_stop_remaining_videos_or_block_dose_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            folder = make_dose(base, 1, ("a.mp4", "b.mp4", "c.mp4"))
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, folder)
            project.discover_dose(1)

            batch = project.process_dose(
                1,
                processor_factory=lambda video_id: SyntheticProcessor(
                    video_id, fail_video="Video_002"
                ),
                parameters={},
            )

            self.assertEqual(SyntheticProcessor.processed, ["Video_001", "Video_002", "Video_003"])
            self.assertEqual(batch["successful"], 2)
            self.assertEqual(batch["failed_or_qc_flagged"], 1)
            project.approve_dose_run(1)
            self.assertEqual(project.status()["doses"]["1"]["status"], "APPROVED")

    def test_reprocessing_creates_new_version_and_rollback_restores_previous(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            folder = make_dose(base, 1, ("fish.mp4",))
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, folder)
            project.discover_dose(1)
            factory = lambda video_id: SyntheticProcessor(video_id)
            project.process_dose(1, processor_factory=factory, parameters={})
            project.approve_dose_run(1)
            project.process_dose(1, processor_factory=factory, parameters={})
            project.approve_dose_run(1)

            restored = project.rollback_dose_run(1)

            self.assertEqual(restored, "run_001")
            self.assertEqual(project.status()["doses"]["1"]["active_run_id"], "run_001")
            self.assertEqual(project.get_video(1, "Video_001")["active_run_id"], "run_001")
            self.assertTrue((base / "results" / "Dose_1" / "versions" / "run_002").is_dir())
            self.assertEqual(project.status()["final_comparison_status"], "STALE")

    def test_normal_wizard_has_only_folder_and_checkpoint_prompts_and_resumes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            folders = [make_dose(base, number, ("fish.mp4",)) for number in (1, 2, 3)]
            project_path = base / "results"
            first_answers = iter([str(folders[0]), "3"])
            first_prompts: list[str] = []
            run_wizard(
                project_path,
                input_func=lambda prompt: first_prompts.append(prompt) or next(first_answers),
                output_func=lambda *_: None,
                processor_factory=lambda video_id: SyntheticProcessor(video_id),
                include_final_dashboard=False,
            )
            self.assertEqual(
                FishPhDProject.open(project_path).status()["doses"]["1"]["status"],
                "PROCESSED",
            )

            resume_answers = iter(["1", str(folders[1]), "1", str(folders[2]), "1"])
            resume_prompts: list[str] = []
            run_wizard(
                project_path,
                input_func=lambda prompt: resume_prompts.append(prompt) or next(resume_answers),
                output_func=lambda *_: None,
                processor_factory=lambda video_id: SyntheticProcessor(video_id),
                include_final_dashboard=False,
            )
            all_prompts = " ".join(first_prompts + resume_prompts).casefold()
            for prohibited in (
                "metadata",
                "subject",
                "fish id",
                "tank",
                "trial",
                "timestamp",
                "treatment",
                "exposure",
                "exclude",
                "process video",
                "parameters",
            ):
                self.assertNotIn(prohibited, all_prompts)
            final = project_path / "Final_Conclusion"
            for name in (
                "dose_comparison.csv",
                "swimming_speed_comparison.png",
                "bottom_occupancy_comparison.png",
                "movement_comparison.png",
                "scientific_findings.md",
                "professor_presentation_report.md",
            ):
                self.assertTrue((final / name).is_file(), name)

    def test_repository_has_direct_app_launcher(self) -> None:
        self.assertTrue((Path(__file__).resolve().parents[1] / "app.py").is_file())


if __name__ == "__main__":
    unittest.main()
