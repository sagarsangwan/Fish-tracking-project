import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

from fish_phd import FishPhDProject


HAS_MATPLOTLIB = importlib.util.find_spec("matplotlib") is not None


class MetricsProcessor:
    def process(self, input_path, attempt_dir, parameters):
        (attempt_dir / "metrics.json").write_text("{}\n", encoding="utf-8")
        return {
            "artifacts": ["metrics.json"],
            "quality_control": {"status": "PASS", "findings": []},
            "metrics_summary": {
                "mean_swimming_speed": {"value": float(parameters["speed"]), "unit": "px/s"},
                "tracking_detection_coverage": {"value": 0.98, "unit": "proportion"},
            },
        }


class FinalReportingTests(unittest.TestCase):
    def test_unknown_design_generates_descriptive_reports_without_inference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project = FishPhDProject.initialize(base / "results")
            for dose_number, speed in ((1, 10), (2, 20), (3, 30)):
                folder = base / f"dose-{dose_number}"
                folder.mkdir()
                (folder / "fish.mp4").write_bytes(f"raw-{dose_number}".encode())
                project.configure_dose(dose_number, folder)
                project.discover_dose(dose_number)
                attempt = project.process_video(
                    dose_number,
                    "Video_001",
                    MetricsProcessor(),
                    parameters={"speed": speed},
                )
                project.approve_attempt(dose_number, "Video_001", attempt["run_id"])
                project.approve_dose(dose_number)

            outputs = project.generate_final_reports(include_dashboard=HAS_MATPLOTLIB)

            final = base / "results" / "Final_Conclusion"
            eligibility = json.loads((final / "statistical_eligibility.json").read_text())
            with (final / "statistical_results.csv").open(newline="", encoding="utf-8") as handle:
                stats = list(csv.DictReader(handle))
            with (final / "descriptive_dose_comparison.csv").open(newline="", encoding="utf-8") as handle:
                comparison = list(csv.DictReader(handle))
            self.assertEqual(eligibility["status"], "NOT_ELIGIBLE")
            self.assertEqual(stats[0]["status"], "NOT_PERFORMED")
            self.assertEqual(stats[0]["p_value"], "")
            self.assertEqual(len([row for row in comparison if row["metric"] == "mean_swimming_speed"]), 3)
            self.assertIn("scientific_interpretation.md", outputs)
            professor = (final / "professor_presentation_report.md").read_text(encoding="utf-8")
            self.assertIn(
                "Established software and algorithms do not automatically establish the biological validity",
                professor,
            )
            if HAS_MATPLOTLIB:
                self.assertTrue((final / "dose_comparison_dashboard.png").is_file())


if __name__ == "__main__":
    unittest.main()
