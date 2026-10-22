import unittest

from fish_phd.metrics import MetricParameters, compute_video_metrics


class VideoMetricsTests(unittest.TestCase):
    def test_metrics_use_exact_fps_and_do_not_bridge_missing_detections(self) -> None:
        trajectory = [
            {"frame": 1, "x": 0.0, "y": 8.0, "zone": "Bottom"},
            {"frame": 2, "x": 0.5, "y": 8.0, "zone": "Bottom"},
            {"frame": 3, "x": None, "y": None, "zone": None},
            {"frame": 4, "x": 0.5, "y": 2.0, "zone": "Top"},
            {"frame": 5, "x": 5.5, "y": 2.0, "zone": "Top"},
        ]
        parameters = MetricParameters(
            low_speed_threshold=10.0,
            high_speed_threshold=40.0,
            minimum_bout_seconds=0.1,
            exploration_grid_size=2,
        )

        result = compute_video_metrics(
            trajectory,
            fps=10.0,
            frame_width=10,
            frame_height=10,
            parameters=parameters,
        )

        self.assertEqual(result["tracking_detection_coverage"]["value"], 0.8)
        self.assertEqual(result["invalid_tracking_interval_count"]["value"], 1)
        self.assertEqual(result["total_tracked_distance"]["value"], 5.5)
        self.assertEqual(result["mean_swimming_speed"]["value"], 27.5)
        self.assertEqual(result["median_swimming_speed"]["value"], 27.5)
        self.assertEqual(result["latency_to_designated_zone"]["value"], 0.3)
        self.assertEqual(result["zone_transitions"]["value"], 0)
        self.assertEqual(result["low_movement_bouts"]["value"], 1)
        self.assertEqual(result["high_speed_bouts"]["value"], 1)
        self.assertEqual(
            result["total_tracked_distance"]["scientific_validation_status"],
            "UNVALIDATED_CANDIDATE",
        )

    def test_speed_uses_per_frame_timestamps_when_video_timing_is_variable(self) -> None:
        trajectory = [
            {"frame": 1, "timestamp_seconds": 0.0, "x": 0.0, "y": 8.0, "zone": "Bottom"},
            {"frame": 2, "timestamp_seconds": 0.2, "x": 1.0, "y": 8.0, "zone": "Bottom"},
            {"frame": 3, "timestamp_seconds": 0.3, "x": 2.0, "y": 8.0, "zone": "Bottom"},
        ]

        result = compute_video_metrics(
            trajectory,
            fps=10.0,
            frame_width=10,
            frame_height=10,
        )

        self.assertEqual(result["mean_swimming_speed"]["value"], 6.666667)
        self.assertEqual(result["median_swimming_speed"]["value"], 7.5)


if __name__ == "__main__":
    unittest.main()
