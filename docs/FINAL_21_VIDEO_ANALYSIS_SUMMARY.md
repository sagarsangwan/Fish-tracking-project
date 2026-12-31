# Final 21-Video Descriptive Analysis Summary (Control vs Dose 1, Dose 2, Dose 3)

> **Statistical Scope (`experimental_design = UNKNOWN`):** Biological replication is unverified (`1 video` cannot be assumed to equal `1 independent fish`). All metrics below are **descriptive recording-level summaries** in cropped pixel/frame units. No p-values, ANOVA, t-tests, SE/CI bars, or stress diagnoses are reported.

## 1. Group-Level Descriptive Summary (Recording Means)

| Group | Videos (`n`) | QC PASS / REVIEW | Mean Coverage (%) | Mean TOP (%) | Mean BOTTOM (%) | Mean TOP (s) | Mean BOTTOM (s) | Observed Top Entries | Mean Latency Among Observed (s) | Mean Transitions | Mean Transitions / valid min | Mean Low-Move TOP (s) | Mean Low-Move BOTTOM (s) | Mean Low-Move Total (s) | Mean Speed (px/s) | Mean Tracked Distance (px) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Control | 9 | 1 / 8 | 85.56 | 23.17 | 76.83 | 59.79 | 195.69 | 8 / 9 (`Video_001`: NO_ENTRY_IN_WINDOW) | 28.83 | 39.22 | 9.45 | 0.68 | 2.08 | 2.76 | 192.57 | 46,933.3 |
| Dose 1 | 4 | 0 / 4 | 89.20 | 33.05 | 66.95 | 90.42 | 182.47 | 4 / 4 | 2.96 | 75.25 | 16.76 | 0.42 | 2.08 | 2.50 | 198.66 | 54,124.5 |
| Dose 2 | 4 | 1 / 3 | 85.84 | 33.01 | 66.99 | 87.00 | 173.65 | 4 / 4 | 20.07 | 76.75 | 17.44 | 0.69 | 1.69 | 2.38 | 167.03 | 42,978.8 |
| Dose 3 | 4 | 1 / 3 | 88.25 | 50.94 | 49.06 | 128.09 | 127.37 | 4 / 4 | 5.71 | 85.75 | 20.77 | 3.08 | 1.13 | 4.22 | 155.99 | 39,120.9 |

## 2. Per-Video Descriptive Metrics Across All 21 Recordings

| Group | Video ID | Coverage (%) | QC | Valid Obs (s) | TOP (%) | BOTTOM (%) | Latency (s) | Latency Status | Transitions | Trans / min | Low-Move Top (s) | Low-Move Bottom (s) | Mean Speed (px/s) | Distance (px) |
|---|---|---:|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|
| Control | Video_001 | 91.13 | REVIEW | 272.46 | 0.00 | 100.00 | No entry | `NO_ENTRY_IN_WINDOW` | 0 | 0.00 | 0.00 | 4.10 | 168.70 | 45,450.2 |
| Control | Video_002 | 91.79 | REVIEW | 276.49 | 0.13 | 99.87 | 2.37 | `OBSERVED_ENTRY` | 2 | 0.43 | 0.00 | 2.83 | 165.06 | 44,943.9 |
| Control | Video_003 | 86.41 | REVIEW | 256.49 | 14.30 | 85.70 | 83.51 | `OBSERVED_ENTRY` | 35 | 8.19 | 0.20 | 0.83 | 234.92 | 57,913.4 |
| Control | Video_004 | 61.09 | REVIEW | 182.73 | 9.49 | 90.51 | 72.17 | `OBSERVED_ENTRY` | 38 | 12.48 | 1.57 | 2.40 | 252.79 | 41,556.8 |
| Control | Video_005 | 91.65 | PASS | 273.09 | 53.67 | 46.33 | 2.59 | `OBSERVED_ENTRY` | 64 | 14.06 | 0.60 | 0.57 | 217.77 | 57,800.8 |
| Control | Video_006 | 84.01 | REVIEW | 251.12 | 41.97 | 58.03 | 2.48 | `OBSERVED_ENTRY` | 61 | 14.57 | 0.87 | 1.07 | 185.46 | 45,199.8 |
| Control | Video_007 | 91.54 | REVIEW | 273.49 | 25.18 | 74.82 | 2.43 | `OBSERVED_ENTRY` | 37 | 8.12 | 1.67 | 4.40 | 142.05 | 38,263.0 |
| Control | Video_008 | 84.97 | REVIEW | 253.72 | 46.70 | 53.30 | 56.59 | `OBSERVED_ENTRY` | 73 | 17.26 | 0.93 | 0.57 | 190.97 | 46,778.8 |
| Control | Video_009 | 87.47 | REVIEW | 259.79 | 17.12 | 82.88 | 8.53 | `OBSERVED_ENTRY` | 43 | 9.93 | 0.30 | 1.97 | 175.41 | 44,493.2 |
| Dose 1 | Video_001 | 75.11 | REVIEW | 223.92 | 40.19 | 59.81 | 2.02 | `OBSERVED_ENTRY` | 88 | 23.58 | 0.77 | 2.27 | 192.88 | 41,325.5 |
| Dose 1 | Video_002 | 99.10 | REVIEW | 304.89 | 31.00 | 69.00 | 5.60 | `OBSERVED_ENTRY` | 90 | 17.71 | 0.43 | 1.07 | 256.48 | 78,009.4 |
| Dose 1 | Video_003 | 83.50 | REVIEW | 256.82 | 19.21 | 80.79 | 2.00 | `OBSERVED_ENTRY` | 43 | 10.05 | 0.10 | 4.13 | 168.63 | 43,211.4 |
| Dose 1 | Video_004 | 99.11 | REVIEW | 305.92 | 41.78 | 58.22 | 2.20 | `OBSERVED_ENTRY` | 80 | 15.69 | 0.37 | 0.87 | 176.65 | 53,951.8 |
| Dose 2 | Video_001 | 76.08 | REVIEW | 245.99 | 30.77 | 69.23 | 2.01 | `OBSERVED_ENTRY` | 66 | 16.10 | 0.70 | 1.57 | 150.71 | 35,510.1 |
| Dose 2 | Video_002 | 97.32 | PASS | 289.95 | 40.45 | 59.55 | 2.19 | `OBSERVED_ENTRY` | 103 | 21.31 | 0.63 | 1.83 | 215.30 | 61,860.1 |
| Dose 2 | Video_003 | 83.30 | REVIEW | 247.06 | 22.85 | 77.15 | 28.03 | `OBSERVED_ENTRY` | 40 | 9.71 | 0.33 | 1.30 | 132.63 | 32,085.6 |
| Dose 2 | Video_004 | 86.67 | REVIEW | 259.59 | 37.96 | 62.04 | 48.03 | `OBSERVED_ENTRY` | 98 | 22.65 | 1.10 | 2.07 | 169.46 | 42,459.6 |
| Dose 3 | Video_001 | 90.76 | REVIEW | 243.06 | 34.00 | 66.00 | 2.20 | `OBSERVED_ENTRY` | 68 | 16.79 | 1.40 | 2.90 | 169.17 | 40,146.8 |
| Dose 3 | Video_002 | 89.83 | REVIEW | 268.39 | 56.56 | 43.44 | 6.90 | `OBSERVED_ENTRY` | 58 | 12.97 | 2.63 | 0.63 | 129.20 | 34,216.0 |
| Dose 3 | Video_003 | 96.43 | PASS | 287.32 | 39.61 | 60.39 | 11.65 | `OBSERVED_ENTRY` | 84 | 17.54 | 0.87 | 0.63 | 176.07 | 50,265.1 |
| Dose 3 | Video_004 | 76.00 | REVIEW | 223.07 | 73.58 | 26.42 | 2.11 | `OBSERVED_ENTRY` | 133 | 35.77 | 7.43 | 0.37 | 149.51 | 31,855.9 |

## 3. Descriptive Comparison Highlights & Methodological Caveats
- **TOP vs. BOTTOM Occupancy Progression:** Recording-mean TOP zone occupancy increased descriptively from **23.17%** in Control (`n=9`) to **33.05%** in Dose 1 (`n=4`) and **33.01%** in Dose 2 (`n=4`), reaching **50.94%** in Dose 3 (`n=4`). Individual Control recordings spanned **0.00%** (`Video_001`) to **53.67%** (`Video_005`).
- **Duration-Normalized Transitions:** Transitions per valid tracked minute rose descriptively from **9.45/min** (Control) to **16.76/min** (Dose 1), **17.44/min** (Dose 2), and **20.77/min** (Dose 3).
- **Latency to TOP Zone:** In Control, **8 of 9** videos entered the TOP zone (mean **28.83 s** among those 8; range **2.37–83.51 s**), while `Video_001` recorded **0** TOP detections (`NO_ENTRY_IN_WINDOW`, 91.13% coverage). All **12** Dose 1–3 videos entered the TOP zone (group means among observed entries: **2.96 s** in Dose 1, **20.07 s** in Dose 2, **5.71 s** in Dose 3).
- **Speed & Crop Scale Caveat:** Because cropped tank dimensions differ across recordings (`646x310` to `924x428` px) without physical cm calibration, speed (`px/s`) and total tracked distance (`px`) are reported uncalibrated. Mean swimming speed was **192.57 px/s** (Control), **198.66 px/s** (Dose 1), **167.03 px/s** (Dose 2), and **155.99 px/s** (Dose 3).
- **QC & Detection Coverage:** Across all 21 recordings, **3 videos** received `PASS` (`Control/Video_005`, `Dose_2/Video_002`, `Dose_3/Video_003`) and **18** received `REVIEW` (primarily transient dropouts, warmup exclusion, or multi-candidate frames; lowest coverage was `Control/Video_004` at **61.09%**). Review flags are retained transparently alongside all deliverables in `01_Control_vs_All_Doses.xlsx` (`QC and Missing Data` sheet) and `07_Tracking_Quality_Comparison.png`.
