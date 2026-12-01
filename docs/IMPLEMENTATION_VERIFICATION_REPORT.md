# Implementation Verification Report — Cropped-Video Mode & Phase 1 Archival

**Status:** Phases 1 and 4 (code, calibration bypass, archival, and automated validation) are complete. **Phases 2, 3, and 5 bulk processing are blocked** because all 12 videos currently in the workspace dose folders are still the original uncropped `720 x 1280` recordings (byte-for-byte identical SHA-256 hashes to the October 22 inputs, renamed only).

---

## A. Source-Code Changes

### Modified Files
1. `fish_phd/tracking.py`
   - **Purpose:** Added `PRE_CROPPED_VIDEO` mode as default, calibration/ROI bypass, fixed `height // 2` divider, `"TOP"`/`"BOTTOM"`/`"UNKNOWN"` classification, full-width green divider + zone labels, and retained/extended tracking QC checks.
   - **Key symbols & lines:**
     - `ANALYSIS_MODE_PRE_CROPPED`, `ANALYSIS_MODE_LEGACY_CALIBRATED`, `DEFAULT_PARAMETERS` (`L14-L49`)
     - `resolve_analysis_mode(...)` (`L52-L62`)
     - `OpenCVVideoProcessor.process(...)` (`L71-L390`): calibration bypass (`L80-L90`), `divider_y = height // 2` (`L120-L123`), `"TOP"`/`"BOTTOM"`/`"UNKNOWN"` labeling (`L194`, `L216-L217`), green line & non-obscuring labels (`L255-L296`), jump & multi-candidate QC checks (`L354-L408`).
2. `fish_phd/metrics.py`
   - **Purpose:** Excluded `"UNKNOWN"` and `x/y is None` rows from `zone_occupancy`, `zone_transitions`, and `latency_to_designated_zone`; made `latency_target_zone` matching case-insensitive.
   - **Key symbols & lines:** `compute_video_metrics(...)` (`L124-L195`).
3. `fish_phd/visualization.py`
   - **Purpose:** Fixed the Y-axis double-inversion bug on `trajectory.png`, constrained `spatial_heatmap.png` `hist2d` to cropped frame bounds `[[0, frame_width], [0, frame_height]]`, added `"TOP ZONE"` / `"BOTTOM ZONE"` labels, and fixed zone bar counts for `"TOP"`/`"BOTTOM"`.
   - **Key symbols & lines:** `generate_video_figures(...)` (`L9-L163`).
4. `fish_phd/discovery.py`
   - **Purpose:** Added cropped-folder and cropped-video discovery helpers that prefer edited inputs without modifying or deleting originals.
   - **Key symbols & lines:** `CROPPED_HINT_TOKENS`, `DOSE_DEFAULT_FOLDERS`, `DOSE_FOLDER_KEYWORDS` (`L20-L58`), `select_preferred_video_paths(...)` (`L86-L133`), `discover_dose_folder(...)` (`L136-L170`).
5. `fish_phd/project.py`
   - **Purpose:** Added legacy run staleness marking, safe public-result archival with SHA-256 verification before deletion, cropped discovery with uncropped-legacy guard, and exploratory rollback support.
   - **Key symbols & lines:**
     - `discover_dose(..., prefer_cropped=...)` + uncropped-legacy fingerprint guard (`L280-L380`)
     - `_is_legacy_calibrated_attempt`, `_is_legacy_calibrated_run` (`L434-L465`)
     - `mark_legacy_runs_stale(...)` (`L467-L540`)
     - `archive_legacy_public_results(...)` (`L542-L640`)
     - `rollback_dose_run(...)` (`L880-L940`)
6. `fish_phd/reporting.py`
   - **Purpose:** Included `analysis_mode`, `zone_divider_y_px`, QC jump/multi-contour counts, and geometric divider disclaimer in `08_Video_Report.md`; fixed case/separator matching for `zone_occupancy.BOTTOM` in `04_Occupancy_Comparison.png`.
   - **Key symbols & lines:** `write_video_report`, `_write_single_metric_comparison`.
7. `fish_phd/wizard.py`
   - **Purpose:** Defaulted `run_wizard` to `PRE_CROPPED_VIDEO`, automatically marked legacy calibrated runs stale on resume, and kept prompts restricted to cropped folder selection and dose checkpoints.

### Added Files
1. `run_full_analysis.py` — Sequential 3-dose runner defaulting to `PRE_CROPPED_VIDEO` (with `--mode` and `--max-frames` options).
2. `tests/test_cropped_video_mode.py` — Automated verification tests for cropped-video mode, coordinate consistency, archival, and uncropped-input guarding.
3. `docs/IMPLEMENTATION_VERIFICATION_REPORT.md` & `docs/ANALYSIS_EXECUTION_SUMMARY.md` — Verification documentation.

---

## B. Calibration Bypass Verification

- `OpenCVVideoProcessor.process` (`fish_phd/tracking.py:L77-L123`) clears `roi_polygon_px`, `dividing_line_px`, and `zone_divider_y_px` whenever `analysis_mode == "PRE_CROPPED_VIDEO"`, setting `calibration_status = "BYPASSED_PRE_CROPPED_VIDEO"`.
- `divider_y` is computed directly from the opened video's `cv2.CAP_PROP_FRAME_HEIGHT` as `height // 2` (`720x400 -> 200`, `720x1280 -> 640`).
- `zone = "TOP"` if `y < divider_y` else `"BOTTOM"`, and `"UNKNOWN"` when missing or in warmup (`fish_phd/tracking.py:L194, L216-L217`).
- Legacy calibrated runs (`run_001` across Doses 1–3) were marked stale via `FishPhDProject.mark_legacy_runs_stale("PRE_CROPPED_VIDEO", clear_dose_folders=True)` without deleting `.fish_phd_internal/Dose_*/Video_*/attempts/run_001` or `run_history/`.
- All 125 legacy public files from `FISH_PHD_RESULTS/` were archived to `.fish_phd_internal/archives/legacy_public_results_20261130T060846Z_2b937b58/` with SHA-256 verification and `archive_manifest.json` before clearing `FISH_PHD_RESULTS/` down to `README.md`.

---

## C. Actual Processing Execution & Input Blocker

No bulk cropped-video processing was executed because inspection of the workspace dose folders showed all 12 videos are still the uncropped `720 x 1280` recordings:

| Folder | Filename | Dimensions | FPS | Frames | SHA-256 Match to Oct 22 Uncropped Input |
|---|---|---|---|---|---|
| `1st dose NTT Videos` | `1st_Dose_video (1).mp4` | `720 x 1280` | `30.001` | `9005` | Matches `VID_20261017_160744.mp4` |
| `1st dose NTT Videos` | `1st_Dose_video (2).mp4` | `720 x 1280` | `29.998` | `9290` | Matches `VID_20261017_161322.mp4` |
| `1st dose NTT Videos` | `1st_Dose_video (3).mp4` | `720 x 1280` | `29.943` | `9271` | Matches `VID_20261017_162921.mp4` |
| `1st dose NTT Videos` | `1st_Dose_video (4).mp4` | `720 x 1280` | `29.512` | `9170` | Matches `VID_20261017_163945.mp4` |
| `Dose 2nd NTT videos` | `2nd_dose_video (1).mp4` | `720 x 1280` | `29.804` | `9692` | Matches `VID_20261018_145301.mp4` |
| `Dose 2nd NTT videos` | `2nd_dose_video (2).mp4` | `720 x 1280` | `28.268` | `8480` | Matches `VID_20261018_145941.mp4` |
| `Dose 2nd NTT videos` | `2nd_dose_video (3).mp4` | `720 x 1280` | `29.634` | `8875` | Matches `VID_20261018_151220.mp4` |
| `Dose 2nd NTT videos` | `2nd_dose_video (4).mp4` | `720 x 1280` | `24.930` | `7511` | Matches `VID_20261018_152227.mp4` |
| `3rd Dose NTT Videos` | `3rd_dose_video (1).mp4` | `720 x 1280` | `28.794` | `7776` | Matches `_storage_emulated_0_MIUI_ShareMe_VID_20261019_152446.mp4` |
| `3rd Dose NTT Videos` | `3rd_dose_video (2).mp4` | `720 x 1280` | `28.891` | `8694` | Matches `VID_20261019_153749.mp4` |
| `3rd Dose NTT Videos` | `3rd_dose_video (3).mp4` | `720 x 1280` | `28.572` | `8575` | Matches `VID_20261019_154824.mp4` |
| `3rd Dose NTT Videos` | `3rd_dose_video (4).mp4` | `720 x 1280` | `28.782` | `8530` | Matches `VID_20261019_155628.mp4` |

Running `PRE_CROPPED_VIDEO` (`divider_y = 640`) on these uncropped `720 x 1280` frames would place the divider at the tank floor (`Y ≈ 652`), invalidating zone classification.

---

## D. Output Correctness (Synthetic Verification Only)

Verified on synthetic `720 x 400` and `720 x 1280` test videos in `tests/test_cropped_video_mode.py`:
- `720 x 400` yields `divider_y = 200`; `720 x 1280` yields `divider_y = 640`.
- `Y = 100` -> `TOP`; `Y = 300` -> `BOTTOM`; missing/warmup -> `UNKNOWN`.
- Detected `(x, y)` coordinates fall within `[0, width] x [0, height]` and match across `trajectory.csv`, `metrics.json`, `tracked_output.mp4` overlay, and generated PNG figures.
- Real cropped-video outputs: **not yet generated** (awaiting cropped video inputs).

---

## E. Tests

- Command: `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
- Result: **43 tests ran, 43 passed, 0 failed, 0 skipped.**
- Added tests in `tests/test_cropped_video_mode.py`:
  1. `test_divider_height_half_for_720x400_and_720x1280`
  2. `test_zone_classification_top_bottom_and_unknown_in_400px_video`
  3. `test_metrics_exclude_unknown_zone_from_occupancy`
  4. `test_old_calibration_data_is_never_loaded_or_applied_in_pre_cropped_mode`
  5. `test_cropped_discovery_avoids_originals_and_preserves_files`
  6. `test_legacy_runs_marked_stale_reprocessing_versions_and_wizard_no_calibration_prompts`
  7. `test_archive_legacy_public_results_and_refuse_uncropped_legacy_inputs`

---

## F. Scientific Limitations

- Tracking accuracy on real fish videos remains unvalidated against manual ground-truth annotations.
- Experimental design remains `UNKNOWN`, and per-video `subject_id`, `fish_id`, `tank_id`, and `dose_concentration` metadata are unset (`null`).
- Physical spatial calibration (`calibration_pixels_per_unit`) is `null`; measurements are in pixel units (`px`, `px/s`).
- The half-height divider (`height // 2`) is a geometric rule, not evidence of correct fish detection; behavioral metrics remain unvalidated candidate proxies.

---

## G. Research Report Delivery

- **Google Docs / DOCX report:** **Not yet generated.**
  - No Google Docs plugin/account is connected in Antigravity (`antigravity-plugins-official/plugin/gdocs` is available in Marketplace but not installed/authenticated), and `python-docx` is not currently installed in `.venv`.
  - Real experimental figures/tables cannot be embedded until the cropped videos are provided and processed across all 3 doses.

---

## H. Git Status

- Branch: `main` (ahead 1 of `origin/main`)
- Uncommitted modified files: `fish_phd/discovery.py`, `fish_phd/metrics.py`, `fish_phd/project.py`, `fish_phd/reporting.py`, `fish_phd/tracking.py`, `fish_phd/visualization.py`, `fish_phd/wizard.py`
- Uncommitted untracked files: `run_full_analysis.py`, `tests/test_cropped_video_mode.py`, `docs/IMPLEMENTATION_VERIFICATION_REPORT.md`, `docs/ANALYSIS_EXECUTION_SUMMARY.md`
- Changes are **not committed** and **not pushed** to GitHub.
