import tempfile
import unittest
from pathlib import Path

from fish_phd import FishPhDProject


class StatisticalEligibilityTests(unittest.TestCase):
    def test_unknown_design_blocks_inference_and_does_not_fabricate_subjects(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            dose = base / "dose-1"
            dose.mkdir()
            (dose / "fish.mp4").write_bytes(b"same-input")
            (dose / "copy.mp4").write_bytes(b"same-input")
            project = FishPhDProject.initialize(base / "results")
            project.configure_dose(1, dose)
            project.discover_dose(1)

            eligibility = project.statistical_eligibility()

            self.assertEqual(eligibility["status"], "NOT_ELIGIBLE")
            self.assertFalse(eligibility["inferential_tests_allowed"])
            self.assertIsNone(eligibility["independent_biological_sample_size"])
            self.assertEqual(eligibility["included_unique_video_records"], 1)
            self.assertEqual(eligibility["missing_subject_metadata"], ["Dose_1/Video_001"])
            self.assertNotIn("p_value", eligibility)


if __name__ == "__main__":
    unittest.main()
