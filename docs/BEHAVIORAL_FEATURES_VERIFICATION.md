# Behavioral Features Implementation Verification Report

## 1. Exact Mathematical Definitions & Algorithmic Guarantees

1. **Pre-Cropped Coordinate & Raw vs Stabilized Zone Rule:**
   - Frame midpoint: `divider_y = frame_height // 2`.
   - **Raw per-frame `zone`** (`07_Frame_Metrics.csv`): `TOP` if `centroid_y < divider_y`, `BOTTOM` if `centroid_y >= divider_y`, `UNKNOWN` during warmup or missing detection. Preserved intact alongside additive column `stable_zone`.
   - **Hysteresis half-band (`h_px`):** `h_px = min(h_raw, min(divider_y - 0.5, frame_height - divider_y - 0.5))` where `h_raw = zone_hysteresis_px` if set, else `max(3.0, 0.025 * frame_height)`.
   - **Reliable Transition (`CROSSING`):** A transition from confirmed zone $Z$ to opposite zone $Z'$ requires:
     1. Valid centroid clearly outside hysteresis band ($y < \text{divider\_y} - h_{px}$ for `TOP`, $y \ge \text{divider\_y} + h_{px}$ for `BOTTOM`),
     2. Continuous valid residence on the clear opposite side for duration $\ge \text{minimum\_zone\_dwell\_seconds}$ (`0.25 s`),
     3. Intervening missing-detection gap $\le \text{max\_transition\_gap\_seconds}$ (`1.0 s`), and
     4. Rejection of single-frame centroid jumps $> 0.40 \times \sqrt{W^2 + H^2}$ or speed $> 5000\text{ px/s}$.
   - **Long Gap Handling:** Opposite-zone reappearance after a gap $> \text{max\_transition\_gap\_seconds}$ closes the prior visit as `GAP_INTERRUPTED` and opens a `POST_GAP_REACQUISITION` visit without incrementing `reliable_zone_transitions` or fabricating a crossing timestamp.

2. **First Observed Occupancy vs First Genuine Crossing:**
   - `first_observed_top` / `first_observed_bottom`: First valid post-warmup detection with raw `zone == TOP` or `BOTTOM`. Status is `OBSERVED`, `NOT OBSERVED` (valid tracking exists but zone never seen), or `UNKNOWN` (0 valid detections).
   - `first_bottom_to_top_crossing` / `first_top_to_bottom_crossing`: Timestamp (`pending_start_t`) of the first dwell-verified `CROSSING` from an established opposite zone. Initial occupancy in a zone yields `NOT OBSERVED (INITIAL OCCUPANCY ONLY)` unless the fish exits and genuinely re-enters later.

3. **Provisional Freezing / Low-Movement Bouts (`PROVISIONAL LOW-MOVEMENT / FREEZING PROXY`):**
   - Contiguous adjacent valid frames (`frame == prev_frame + 1`) with instantaneous speed $< \text{low\_speed\_threshold}$ (`15.0 px/s`) and total unbroken duration $\ge \text{minimum\_bout\_seconds}$ (`0.5 s`).
   - Missing frames immediately close/reject any incomplete segment; missing detections **never** contribute to freezing counts or durations.
   - Each event records `event_id`, `start_timestamp_s`, `end_timestamp_s`, `duration_s`, `zone_at_onset`, `predominant_zone`, `duration_in_top_s`, `duration_in_bottom_s`, `valid_tracking_coverage`, and `qc_status`.

4. **Temporal Behavior Windows (Default `30.0 s`):**
   - Partitions the scored timestamp span $[t_0, t_{\text{end}}]$ into disjoint windows $[t_0 + kW, t_0 + (k+1)W)$ (final window closed on $[w_{\text{start}}, t_{\text{end}}]$), computing per-window `top_occupancy_pct`, `bottom_occupancy_pct`, `mean_speed_px_s`, `distance_px`, `low_movement_duration_s`, `zone_entries`, and `tracking_coverage_pct`.

5. **Normalized Swimming Depth (Pre-Cropped 2D Image Coordinates):**
   - $\text{normalized\_depth\_percent} = 100 \times \frac{\text{centroid\_y}}{\text{frame\_height}}$ for detected frames (`0%` = top water boundary, `100%` = bottom, `None`/empty for `MISSING`/`WARMUP`). Explicitly documented as uncalibrated 2D pixel depth, not physical cm depth.

6. **Backward Compatibility & Metric Version Separation:**
   - Attempts processed under the new pipeline emit `metric_definition_version = "2.0-event-qc"` and sidecars `events.json`, `temporal_windows.json`, `zone_visits.json`, `qc_details.json`.
   - Prior unrefreshed `v1.0-legacy` runs display `NOT AVAILABLE` in group/final workbooks and DOCX tables, and Excel group summaries enforce `COUNTIF(ver_rng,"2.0-event-qc") < n_grp` so old raw transitions and new dwell-filtered transitions are never averaged together.
   - `recompute_derived_artifacts_from_csv(...)` and `python -m fish_phd refresh-derived ...` recompute all derived metrics, PNGs `10`–`16`, DOCX, and XLSX strictly from validated CSV trajectories without re-decoding source videos.

---

## 2. Automated Test Suite Results
- **Command:** `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
- **Outcome:** **`Ran 48 tests in 66.449s` — `OK`** (`0` failures, `0` errors, `0` skipped)
- **New Verification Coverage (`tests/test_behavioral_enhancements.py`):**
  1. `test_first_observation_vs_genuine_crossing_and_initial_occupancy`
  2. `test_insufficient_tracking_vs_not_observed_states`
  3. `test_hysteresis_dwell_gap_freezing_windows_and_depth` (verified raw vs reliable transition counts, gap suppression across a 3.0 s missing gap, 3.0 s stationary bout detection excluding gaps, 2 x 30 s temporal windows summing cleanly to `total_duration_s`, and `75.0%` normalized depth)
  4. `test_video_hud_charts_reports_and_csv_refresh_without_decode` (verified preserved `640x360` video dimensions, live `OnlineZoneTransitionTracker` HUD parity with exported JSON, all 7 new charts, 9-sheet XLSX, `12`-shape DOCX, and CSV-only recompute after removing the source video)
  5. `test_dose_summary_marks_legacy_runs_not_available_without_mixing`

---

## 3. Isolated Real-Video Smoke Test Verification
- **Input Video:** `NTT videos Control Group/video (5).mp4` (`678x320`, `divider_y = 160 px`, `max_frames = 1200`, `23.35 fps`)
- **Output Location:** Temporary scratch workspace (`smoke_test_out/`), keeping `FISH_PHD_RESULTS/` completely untouched (`SMOKE_FISH_PHD_RESULTS_UNCHANGED: True`).
- **Observed Smoke Outputs:**
  - `decoded_frames = 1200`, `detection_coverage = 93.77%`, `qc_status = PASS`
  - `initial_stable_zone = TOP`
  - `first_observed_top = 2.592633 s` (`OBSERVED`)
  - `first_observed_bottom = 4.2593 s` (`OBSERVED`)
  - `first_top_to_bottom_crossing = 4.3593 s` (`OBSERVED`)
  - `first_bottom_to_top_crossing = 10.359 s` (`OBSERVED`, cleanly distinguished from initial TOP occupancy at `2.59 s`)
  - `raw_transitions = 16` vs `reliable_transitions = 12` (`top_visits_total = 7`, `bottom_visits_total = 6`)
  - `temporal_windows = 2` (`2-32s` and `32-52s`)
  - `freezing_summary`: `0` qualifying bouts `>= 0.5 s` below `15.0 px/s` (`PROVISIONAL LOW-MOVEMENT / FREEZING PROXY`)
  - `09_Video_Metrics.xlsx`: `9` sheets (`BEHAVIORAL SUMMARY`, `FRAME-LEVEL DATA`, `CHARTS`, `METHODS AND LIMITATIONS`, `Behavioral Events`, `Temporal Windows`, `Tracking QC`, `Zone Visit Statistics`, `Freezing Statistics`), `6` Excel charts
  - `08_Video_Report.docx`: `12` embedded `inline_shapes` (visually verified `10_Behavior_Over_Time.png` .. `16_QC_Contact_Sheet.png` and tracked video HUD preview frames `200`, `600`, `1000`)

---

## 4. Scientific Limitations & Pending Validation
1. **Unvalidated Behavioral Thresholds:** `low_speed_threshold = 15.0 px/s`, `minimum_bout_seconds = 0.5 s`, `zone_hysteresis_fraction = 0.025`, and `minimum_zone_dwell_seconds = 0.25 s` are provisional engineering criteria; biological freezing / thigmotaxis / anxiety inference requires manual observer ethogram calibration.
2. **Uncalibrated Spatial Units:** Pixel-space velocities (`px/s`), displacements (`px`), and `normalized_depth_percent` depend on camera crop bounds and framing and cannot be equated directly across differing tank crops without physical ruler calibration.
3. **No Ground-Truth Tracking Accuracy:** Software detection coverage (`%`), missing-gap counts, and jump warnings quantify internal tracker continuity rather than true precision/recall against manual frame annotations.
4. **Historical Dataset Unchanged:** The previously generated 21-video dataset in `FISH_PHD_RESULTS/` uses `v1.0-legacy` outputs; it was intentionally preserved unchanged (`NOT AVAILABLE` shown for new event/visit fields unless explicitly refreshed later via CSV recomputation).
