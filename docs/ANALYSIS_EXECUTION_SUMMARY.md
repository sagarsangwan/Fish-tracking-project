# Analysis Execution Summary

**Date:** 2026-11-30  
**Workspace:** `F:\neha phd fish tracking project`

## What Was Completed

1. **Phase 1 — Safe Legacy Cleanup & Archival (Completed)**
   - Archived all 125 legacy full-frame public output files from `FISH_PHD_RESULTS/` into:
     `.fish_phd_internal/archives/legacy_public_results_20261130T060846Z_2b937b58/`
   - Verified every archived file's size and SHA-256 checksum in `archive_manifest.json` before clearing obsolete directories (`Calibration_Review/`, `Dose_1/`, `Dose_2/`, `Dose_3/`, `Final_Conclusion/`) from `FISH_PHD_RESULTS/`.
   - Preserved `FISH_PHD_RESULTS/README.md`, all `.fish_phd_internal/Dose_*/Video_*/attempts/run_001` records, `run_history/`, and all 12 source `.mp4` files.
   - Marked legacy calibrated runs for Doses 1, 2, and 3 as `STALE` in `.fish_phd_internal/project_state.json`.

2. **Phase 4 — Code & Automated Validation (Completed)**
   - Implemented `PRE_CROPPED_VIDEO` mode (`divider_y = height // 2`, `"TOP"` / `"BOTTOM"` / `"UNKNOWN"` labels, calibration/ROI bypass, heatmap & trajectory coordinate fixes, and uncropped-legacy-input safety guard).
   - Executed `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`: **43 / 43 tests passed**.

## Blocker Preventing Phases 2, 3, and 5 Execution

- Every `.mp4` file currently in `1st dose NTT Videos/`, `Dose 2nd NTT videos/`, and `3rd Dose NTT Videos/` (`1st_Dose_video (1..4).mp4`, `2nd_dose_video (1..4).mp4`, `3rd_dose_video (1..4).mp4`) still has resolution **`720 x 1280`** and the **exact same SHA-256 checksum** as the original uncropped October 22 recordings (`VID_*.mp4`).
- No cropped video files exist in the workspace yet.
- Processing stopped before bulk analysis so uncropped `720 x 1280` frames are not misanalyzed with a `Y = 640` half-height divider.
- **Google Docs / DOCX report (Phase 5):** Blocked on cropped-video processing outputs; additionally, no Google Docs plugin account is connected (`antigravity-plugins-official/plugin/gdocs` is available in Marketplace) and `python-docx` is not installed in `.venv`.
