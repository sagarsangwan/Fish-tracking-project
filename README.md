# Multi-Video PhD Fish Analysis

This application adds a reproducible, approval-driven workflow around the existing OpenCV fish-tracking prototype. It processes one selected video at a time, preserves every completed attempt, and keeps behavioral descriptions separate from tracking QC and biological interpretation.

The legacy scripts and existing videos/results in the repository root are preserved. New work is written only below the project directory supplied to the application, normally `FISH_PHD_RESULTS/`.

## Windows installation

Open PowerShell in this repository:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e .
```

Python 3.10 or newer is supported. If PowerShell blocks activation, the environment can be used without activation:

```powershell
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m fish_phd wizard --project FISH_PHD_RESULTS
```

## Single launch command

```powershell
python -m fish_phd wizard --project FISH_PHD_RESULTS
```

The wizard resumes `project_state.json` when it exists. It never silently reruns completed videos. It asks before processing every video and preserves the required video-level and dose-level approval checkpoints.

## Experimental design guardrail

Every new project starts with:

```text
experimental_design = UNKNOWN
```

Supported values are:

- `UNKNOWN`
- `INDEPENDENT_GROUPS`
- `REPEATED_MEASURES`
- `MIXED_OR_NESTED_DESIGN`

Update the value only after confirming the protocol:

```powershell
python -m fish_phd set-design FISH_PHD_RESULTS REPEATED_MEASURES
```

For independent groups, also record the independent unit and any repeated-recording aggregation rule:

```powershell
python -m fish_phd set-design FISH_PHD_RESULTS INDEPENDENT_GROUPS `
  --independent-unit fish `
  --aggregation-strategy "median per subject within dose"
```

While design remains `UNKNOWN`, final reports permit video-level descriptions but produce no p-values, confidence intervals that assume independence, paired/independent tests, significant-effect claims, dose-response conclusion, or stress ranking.

## Example interactive session

```text
> python -m fish_phd wizard --project FISH_PHD_RESULTS
Initialized project: ...\FISH_PHD_RESULTS
Select Dose 1 folder: ...\1st dose NTT Videos

Detected videos:
  1. Video_001 | VID_....mp4 | 1920x1080 | fps=30.0 | ...

Edit metadata for Video_001? [y/N]: y
Subject ID (unknown is allowed):
Fish ID: F01
Tank ID: T01
...
Process Dose 1 Video_001 now? [y/N]: y
  progress: ...

1 Approve result
2 Preview video/figures
3 Retry with parameters
4 Restore previous accepted run
5 Exclude video
6 Save session and exit
Choose [2]: 2
```

Blank subject/tank fields remain null; the program does not invent identities. Preview lists the exact artifacts and can open them only when the user confirms.

## Useful scripted commands

```powershell
python -m fish_phd init FISH_PHD_RESULTS
python -m fish_phd status FISH_PHD_RESULTS
python -m fish_phd discover FISH_PHD_RESULTS 1 "1st dose NTT Videos"
python -m fish_phd metadata FISH_PHD_RESULTS 1 Video_001 --fish-id F01 --tank-id T01
python -m fish_phd process FISH_PHD_RESULTS 1 Video_001 --parameters processing.json
python -m fish_phd approve-run FISH_PHD_RESULTS 1 Video_001 run_001
python -m fish_phd approve-dose FISH_PHD_RESULTS 1
python -m fish_phd restore-run FISH_PHD_RESULTS 1 Video_001 run_001
python -m fish_phd undo-selection FISH_PHD_RESULTS 1 Video_001
python -m fish_phd report FISH_PHD_RESULTS
```

Dose 2 cannot be configured before Dose 1 approval; Dose 3 cannot be configured before Dose 2 approval.

## Processing parameters

Pass overrides as a JSON object or a JSON-file path. Important defaults include:

```json
{
  "background_history": 500,
  "background_variance_threshold": 50.0,
  "detect_shadows": false,
  "blur_kernel_size": 7,
  "morphology_kernel_size": 5,
  "minimum_contour_area_px": 150.0,
  "warmup_frames": 60,
  "zone_divider_fraction": 0.5,
  "zone_divider_y_px": null,
  "roi_polygon_px": null,
  "low_speed_threshold": 15.0,
  "high_speed_threshold": 100.0,
  "minimum_bout_seconds": 0.5,
  "exploration_grid_size": 10,
  "calibration_pixels_per_unit": null,
  "calibration_unit": "cm",
  "latency_target_zone": "Top",
  "minimum_detection_coverage": 0.9,
  "implausible_speed_threshold": 5000.0
}
```

The default 60-frame warm-up is excluded from behavioral summaries. A protocol-specific ROI can be supplied as pixel vertices, for example `[[50,50],[1800,50],[1800,1000],[50,1000]]`. Parameters remain candidate settings until validated on annotations.

## Corrected metrics

- Authoritative average video fps is stored directly. Monotonic container-position timestamps are used per frame when available, with `1/fps` progression only as an explicit fallback; fps is never reconstructed from rounded CSV timestamps.
- The annotated MP4 is a constant-rate visualization written at the source average fps. Behavioral metrics use the trajectory timestamps, not annotated-video playback timing.
- Distance and speed use only adjacent frames with valid detections. Missing gaps are not bridged.
- Total distance, mean/median speed, time-weighted zone occupancy, transitions, latency to the configured target zone, low/high-speed bouts, grid exploration, detection coverage, and invalid tracking runs are generated.
- Each metric records its definition, unit, parameters, valid-data denominator, tracking-quality status, calibration status, and scientific-validation status.
- Pixel metrics remain pixel metrics unless `calibration_pixels_per_unit` is supplied.
- No stress/anxiety score is generated. Low/high movement outputs are labelled unvalidated candidate indicators.

## Output layout

```text
FISH_PHD_RESULTS/
|-- project_state.json
|-- Dose_1/
|   |-- Video_001/
|   |   |-- attempts/
|   |   |   |-- run_001/
|   |   |   |   |-- attempt.json
|   |   |   |   |-- tracked_output.mp4
|   |   |   |   |-- trajectory.csv
|   |   |   |   |-- metrics.json
|   |   |   |   |-- quality_report.json
|   |   |   |   |-- run_metadata.json
|   |   |   |   |-- behavior_dashboard.png
|   |   |   |   `-- spatial_heatmap.png
|   |   |   `-- run_002/ ...
|   |   `-- active_result.json
|   |-- dose_summary.csv
|   `-- dose_quality_report.json
|-- Dose_2/ ...
|-- Dose_3/ ...
|-- Final_Conclusion/
|   |-- descriptive_dose_comparison.csv
|   |-- dose_comparison_dashboard.png
|   |-- statistical_eligibility.json
|   |-- statistical_results.csv
|   |-- scientific_interpretation.md
|   `-- professor_presentation_report.md
`-- run_history/
    |-- manifest.json
    |-- approvals.json
    `-- rollback_events.json
```

Completed attempt directories are never overwritten. Approval or rollback only changes the active-result reference and approval histories. Selecting a different active attempt marks dependent dose/final reports stale. Hidden `.run_*.incomplete-*` directories are reported at resume and are neither deleted nor silently rerun.

## Automated tests

Run the full suite:

```powershell
python -m unittest discover -s tests -v
```

The suite covers recursive multi-video discovery, stable IDs, duplicate exclusion, raw checksums, isolated attempt directories, processing failures, rejection/approval, rollback and undo, stale reports, interrupted-write recovery, persisted resume state, dose-order gates, approved/QC-only summaries, UNKNOWN-design statistical blocking, missing subject metadata, exact trajectory metrics, and a generated 30-frame synthetic-video OpenCV integration test.

Latest local verification on 2026-10-22: **18 tests passed, 0 failed, 0 skipped** under Python 3.13 with OpenCV 5.0.0.93, NumPy 2.5.4, Pandas 3.0.6, and Matplotlib 3.11.2. This verifies software behavior on temporary data; it is not experimental tracking-accuracy or biological validation.

## Scientific limitations

- MOG2 detects moving foreground, not fish identity. Reflections, lighting changes, camera motion, tank edges, bubbles, and stationary fish remain known failure modes.
- One video is not automatically one fish or one independent replicate.
- Dose folder names do not establish concentration, treatment assignment, pairing, or independence.
- Candidate low/high-movement bouts require species-, assay-, camera-, and calibration-specific validation.
- Tracking execution is not tracking accuracy. Accuracy requires blinded manual centroid/mask/zone annotations.
- Behavioral agreement requires a defined ethogram and inter-annotator assessment.
- Biological stress validity requires an appropriate experimental design, controls, replication, and convergent evidence.
- No automated result should be described as a treatment effect until statistical eligibility and the protocol-specific analysis plan are confirmed.
- Project-state updates are designed for one researcher/process at a time; concurrent writers are not supported.

**Established software and algorithms do not automatically establish the biological validity of behavioral measurements.**
