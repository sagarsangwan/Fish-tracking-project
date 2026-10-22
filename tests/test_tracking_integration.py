import csv
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


HAS_VIDEO_STACK = all(
    importlib.util.find_spec(name) is not None for name in ("cv2", "numpy", "matplotlib")
)


@unittest.skipUnless(HAS_VIDEO_STACK, "OpenCV/NumPy/Matplotlib test stack is not installed")
class TrackingIntegrationTests(unittest.TestCase):
    def test_synthetic_video_produces_isolated_artifacts_with_exact_timing(self) -> None:
        import cv2
        import numpy as np

        from fish_phd.tracking import OpenCVVideoProcessor

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "synthetic.avi"
            writer = cv2.VideoWriter(
                str(source), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (64, 48)
            )
            self.assertTrue(writer.isOpened())
            for frame_index in range(30):
                frame = np.zeros((48, 64, 3), dtype=np.uint8)
                if frame_index >= 5:
                    x = min(50, 5 + frame_index)
                    cv2.rectangle(frame, (x, 30), (x + 6, 36), (255, 255, 255), -1)
                writer.write(frame)
            writer.release()
            before = hashlib.sha256(source.read_bytes()).hexdigest()
            output = base / "attempt"
            output.mkdir()

            result = OpenCVVideoProcessor().process(
                source,
                output,
                {
                    "warmup_frames": 5,
                    "minimum_contour_area_px": 5,
                    "minimum_detection_coverage": 0.5,
                    "low_speed_threshold": 5.0,
                    "high_speed_threshold": 100.0,
                    "minimum_bout_seconds": 0.2,
                },
            )

            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)
            for artifact in result["artifacts"]:
                self.assertTrue((output / artifact).is_file(), artifact)
            with (output / "trajectory.csv").open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            metadata = json.loads((output / "run_metadata.json").read_text(encoding="utf-8"))
            self.assertEqual(len(rows), 30)
            self.assertEqual(float(rows[0]["timestamp_seconds"]), 0.0)
            self.assertEqual(float(rows[1]["timestamp_seconds"]), 0.1)
            self.assertAlmostEqual(metadata["fps"], 10.0, places=3)
            self.assertNotIn("stress_score", result["metrics_summary"])


if __name__ == "__main__":
    unittest.main()
