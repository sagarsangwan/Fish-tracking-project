# Final Analysis Summary (Doses 1, 2, and 3 — Pre-Cropped Video Mode)

**Mode:** `PRE_CROPPED_VIDEO` (`divider_y = frame_height // 2`)  
**Total Videos Processed:** 12 / 12 (0 runtime failures; 2 `QC PASS`, 10 `QC REVIEW`)  
**Experimental Design:** `UNKNOWN` (descriptive video-level summaries only; no inferential p-values or treatment claims)

---

## Measured Metrics by Video

| Dose | Video ID | Cov (%) | Missing | Gaps | >5000px/s | Jumps | Multi-Cand | QC | Latency Top (s) | TOP (%) | BOTTOM (%) | Mean Speed (px/s) | Total Dist (px) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Dose 1 | `Video_001` | 75.11 | 2226 | 290 | 12 | 6 | 468 | REVIEW | 2.02 | 40.19 | 59.81 | 192.88 | 41325.5 |
| Dose 1 | `Video_002` | 99.10 | 83 | 22 | 5 | 0 | 506 | REVIEW | 5.60 | 31.00 | 69.00 | 256.48 | 78009.4 |
| Dose 1 | `Video_003` | 83.50 | 1520 | 17 | 4 | 0 | 103 | REVIEW | 2.00 | 19.21 | 80.79 | 168.63 | 43211.4 |
| Dose 1 | `Video_004` | 99.11 | 81 | 15 | 2 | 0 | 1038 | REVIEW | 2.20 | 41.78 | 58.22 | 176.65 | 53951.8 |
| Dose 2 | `Video_001` | 76.08 | 2304 | 310 | 0 | 0 | 791 | REVIEW | 2.01 | 30.77 | 69.23 | 150.71 | 35510.1 |
| Dose 2 | `Video_002` | 97.32 | 219 | 71 | 0 | 0 | 1872 | PASS | 2.19 | 40.45 | 59.55 | 215.30 | 61860.1 |
| Dose 2 | `Video_003` | 83.30 | 1472 | 151 | 0 | 0 | 748 | REVIEW | 28.03 | 22.85 | 77.15 | 132.63 | 32085.6 |
| Dose 2 | `Video_004` | 86.67 | 967 | 184 | 0 | 0 | 1050 | REVIEW | 48.03 | 37.96 | 62.04 | 169.46 | 42459.6 |
| Dose 3 | `Video_001` | 90.76 | 709 | 158 | 1 | 0 | 1024 | REVIEW | 2.20 | 34.00 | 66.00 | 169.17 | 40146.8 |
| Dose 3 | `Video_002` | 89.83 | 877 | 101 | 0 | 0 | 781 | REVIEW | 6.90 | 56.56 | 43.44 | 129.20 | 34216.0 |
| Dose 3 | `Video_003` | 96.43 | 303 | 44 | 0 | 0 | 2034 | PASS | 11.65 | 39.61 | 60.39 | 176.07 | 50265.1 |
| Dose 3 | `Video_004` | 76.00 | 2030 | 291 | 0 | 0 | 1011 | REVIEW | 2.11 | 73.58 | 26.42 | 149.51 | 31855.9 |

## Dose-Level Descriptive Means (`n=4` Videos Each; Not Biological `N`)

- **Dose 1:** Mean coverage 89.20% | Mean TOP 33.05% / BOTTOM 66.95% | Mean speed 198.66 px/s | Mean distance 54,124.5 px
- **Dose 2:** Mean coverage 85.84% | Mean TOP 33.01% / BOTTOM 66.99% | Mean speed 167.02 px/s | Mean distance 42,978.9 px
- **Dose 3:** Mean coverage 88.26% | Mean TOP 50.94% / BOTTOM 49.06% | Mean speed 155.99 px/s | Mean distance 39,121.0 px

All metrics are descriptive, uncalibrated pixel-space observations and must not be interpreted as statistically significant treatment effects or validated anxiety/stress diagnoses.
