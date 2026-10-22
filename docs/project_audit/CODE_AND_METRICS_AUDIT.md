# Code, Tracking, Metrics, and Existing-Result Audit

## Executive findings

The project is a compact, single-fish, motion-based OpenCV prototype. Its files are readable and the CSV aligns structurally with both videos, but the existing biological summary is not reliable enough for scientific inference. The most consequential verified defects are:

1. **The current tracker cannot open the available video.** It hardcodes `edited tank video.mp4`, while the workspace contains `fish_tank_video_1.mp4` (`track_fish.py:5,15-17`).
2. **The analyzer computes 25 fps from rounded timestamps even though the video is 30 fps.** It uses only the first rounded timestamp difference (`analyze_stress.py:13-15`; timestamps are rounded at `track_fish.py:129-138`). This inflates 1,336 freeze frames from 44.53 s to the reported 53.44 s.
3. **The foreground model has no warm-up/burn-in period.** All 39 top detections occur between 0.03 and 2.73 s, while startup velocities include values above 10,000 px/s. The report’s 0.03 s top latency and some darting events are therefore strongly suspected initialization artifacts, not validated fish behavior (`track_fish.py:31-32,51-84`; `stress_assessment_report.json:9,12`).
4. **“Freezing” is a one-frame image-displacement rule, not a validated freezing bout.** Stationary fish may disappear into MOG2 and are then explicitly logged as non-freezing (`track_fish.py:93-94,113-127,129-138`).
5. **The JSON makes an unvalidated biological diagnosis.** Fixed, uncited thresholds produce “High Stress / Acute Anxiety” (`analyze_stress.py:58-101`; `stress_assessment_report.json:2-3`). The code measures proxies; it does not validate physiological stress or anxiety.

## Script-by-script analysis

### `track_fish.py`

**Purpose.** Reads one video, identifies one moving contour per frame, calculates a centroid and simple behavioral telemetry, writes an annotated video and per-frame CSV (`track_fish.py:5-7,15-170`).

**Inputs and assumptions.** A hardcoded MP4 path; one fish; fixed camera/background; whole frame is the arena; the largest foreground object is the fish; top/bottom boundary is exactly half the image height (`track_fish.py:5,24-25,31-35,76-84`). No CLI, configuration file, ROI, calibration, subject metadata, or experiment identifier exists.

**Algorithm.** BGR → grayscale → Gaussian blur → MOG2 background subtraction → morphological opening/closing → external contours → largest contour over 150 px² → centroid from image moments (`track_fish.py:59-84`). This is traditional computer vision, not a trained AI/ML detector.

**Tracking state.** The only state is `prev_centroid`, `current_zone`, counters, and a two-second visualization trail (`track_fish.py:37-49,87-89`). There is no track confidence, association cost, predicted state, object identity, or Kalman filter.

**Outputs.** An `mp4v` annotated MP4 and a seven-column CSV containing frame, rounded timestamp, centroid x/y, velocity, zone, and Boolean freezing (`track_fish.py:27-29,129-170`). Fixed filenames risk overwriting a previous experiment (`track_fish.py:6-7`).

**Important defects and limitations.**

- MOG2 begins learning and detecting on frame 1; there is no separate background image or excluded adaptation interval (`track_fish.py:31-32,51-64`).
- The contour area threshold, background parameters, blur, and morphology are fixed pixel-space constants, so behavior changes with resolution and camera scale (`track_fish.py:9-13,31-35,59-68`).
- The largest moving contour may be a reflection, shadow, bubble cluster, tank edge, person, or merged fish (`track_fish.py:70-84`). Shadow detection being disabled does not remove shadows; it prevents MOG2 from labelling them separately (`track_fish.py:31-32`).
- Camera motion changes much of the frame and can dominate the foreground mask. There is no stabilization.
- A stationary or camouflaged fish can be absorbed into the background. When no contour is found, the code holds zone counters internally but writes `zone="Unknown"`, missing coordinates, velocity 0, and `freezing=False` (`track_fish.py:92-94,122-138`). The HUD/terminal counts and CSV-derived counts therefore use different missing-data policies.
- Velocity uses the previous **detected** centroid, not necessarily the previous frame, yet always multiplies by fps (`track_fish.py:113-121`). After a detection gap, it overstates speed because elapsed gap time is ignored.
- Centroids are integer-quantized (`track_fish.py:80-84`); low speeds are sensitive to one-pixel jitter.
- No contour shape, size range, tank mask, temporal proximity, or appearance check rejects false positives.
- Multiple fish cannot retain identities; the code chooses only one largest contour.
- Writer creation is not checked for failure (`track_fish.py:27-29`).
- Resources are not protected by `try/finally`; an exception can leave video handles open.

### `analyze_stress.py`

**Purpose.** Loads the telemetry CSV, recalculates summary proxies, derives a custom 0-100 additive score, assigns a verbal class, and writes JSON (`analyze_stress.py:5-10,17-121`).

**Inputs.** A fixed filename and at least a `velocity_px_sec` column are checked (`analyze_stress.py:5,8-10`). All other subsequently used columns are assumed and can raise unhelpful errors. Column types, monotonic frame IDs, coordinate bounds, missingness, and parameter provenance are not validated.

**Critical timing defect.** FPS is calculated as `1 / (timestamp[1] - timestamp[0])` (`analyze_stress.py:13-15`). The tracker rounds times to two decimals (`track_fish.py:129-138`); at 30 fps the sequence alternates 0.03/0.04 s increments. The first two stored times are 0.03 and 0.07, so the analyzer infers 25 fps. It should use recorded metadata or frame/time regression without prior rounding.

**Outputs.** The JSON stores a classification, integer score, duration, bottom percentage, freezing seconds/percentage, top latency, transitions, mean pixel velocity, dart episodes, and a habituation Boolean (`analyze_stress.py:103-121`). It omits thresholds, inferred fps, missing-detection rate, software/parameter version, source video, and confidence/QC status.

**Scientific limitations.**

- Thresholds and score weights are hardcoded without citations or dataset calibration (`analyze_stress.py:44-101`).
- “Erratic darting” is defined relative to the same run’s mean, so outliers raise the threshold and recordings are not measured on a fixed interpretable scale (`analyze_stress.py:44-47`).
- “Habituated” means only that the raw number of top frames is greater in half 2 than half 1 (`analyze_stress.py:49-56`). It is not a habituation model, ignores trajectory/time trends and detection coverage, and has no uncertainty.
- Freeze percentage uses all frames as its denominator, including undetected frames that the tracker forces to `False` (`analyze_stress.py:36-39`; `track_fish.py:122-138`).
- Bottom dwelling excludes Unknown frames (`analyze_stress.py:17-25`), but freezing percentage includes them; denominators are inconsistent.
- `latency_to_top` is serialized using truthiness, so a legitimate numeric zero would become the string `"Never"` (`analyze_stress.py:112`).
- `max_velocity` and `dart_frames` are calculated but not exported (`analyze_stress.py:41-47`).
- Diagnostic terms “acute anxiety” and “normal/baseline” overstate what an unvalidated movement rule can establish (`analyze_stress.py:95-101`).

### `visualize_metrics.py`

**Purpose.** Reads the telemetry CSV and creates a trajectory/depth/velocity/occupancy dashboard plus a hexbin spatial density image (`visualize_metrics.py:6-15,30-181`).

**Algorithm and outputs.** It drops missing centroids for spatial plots, reconstructs a divider, draws time series, scatters framewise freeze flags, creates a zone pie chart, and produces a 35-bin hexbin map (`visualize_metrics.py:10-28,34-180`).

**Defects and limitations.**

- The true divider (`height // 2`) is not stored. The plot infers it as the smallest detected bottom-zone y coordinate (`visualize_metrics.py:17-28`). If detections never approach the boundary, the drawn divider is wrong.
- Trajectory lines join successive valid rows even across missing-detection gaps, making interpolated jumps look observed (`visualize_metrics.py:34-42`).
- The heatmap colorbar says “Dwell Time,” but values are frame counts, not seconds, and exclude missing detections (`visualize_metrics.py:157-166`).
- Axis bounds use detected extrema rather than the tank/video frame, visually cropping unsampled space (`visualize_metrics.py:17-21`).
- `explode=(0.03, 0.03)` assumes exactly two represented zones; a run with only one valid zone can fail (`visualize_metrics.py:138-150`).
- `seaborn` and NumPy are imported but unused (`visualize_metrics.py:2,4`).
- No QC panel shows detection confidence, contour area, mask quality, missingness, or excluded frames.

## Exact metric definitions

Let frame index be \(i=1,\ldots,N\), video fps be \(f\), detected centroid be \(p_i=(x_i,y_i)\), and image height be \(H\). The implementation uses the following definitions.

| Metric | Implemented? | Exact implemented formula / rule | Units | Code location | Main limitation |
|---|---|---|---|---|---|
| Timestamp | Yes | \(t_i=i/f\), then rounded to 0.01 s in CSV | s | `track_fish.py:56-57,129-138` | Rounding destroys exact 30 fps increments and causes analyzer fps error |
| Centroid | Yes | \(x=M_{10}/M_{00}, y=M_{01}/M_{00}\), truncated to integers | px | `track_fish.py:80-84` | Largest moving contour is assumed to be fish; no uncertainty |
| Instant velocity | Yes | \(v_i=f\lVert p_i-p_{prev-detected}\rVert_2\) | px/s | `track_fish.py:113-121` | Wrong over detection gaps; no physical calibration; sensitive to false jumps |
| Movement distance | No summary | Per-step distance exists only transiently as `dist`; no cumulative/path metric is saved | px | `track_fish.py:113-116` | Cannot report total distance from summary without recalculation; gaps unresolved |
| Acceleration | No | — | — | — | Not implemented |
| Top/bottom zone | Yes | Top if \(y < \lfloor H/2\rfloor\), else Bottom | category | `track_fish.py:24-25,98-106` | Full-frame midpoint is not a calibrated tank midpoint/ROI |
| Zone occupancy | Yes | Analyze: counts of valid Top/Bottom rows; bottom % = Bottom/(Top+Bottom) x 100 | frames, %, derived s | `analyze_stress.py:17-25` | Excludes Unknown; time conversion uses wrong inferred fps |
| Zone transitions | Yes | Filter to Top/Bottom, then count adjacent label changes | count | `analyze_stress.py:31-34` | Concatenates across missing rows; boundary jitter can overcount |
| Latency to top | Yes | Timestamp of first row labelled Top; otherwise None | s | `analyze_stress.py:27-29` | No acclimation/start-event definition; startup foreground artifact contaminates result |
| Freezing | Yes, proxy only | A detected frame is `True` when previous detection exists and \(v_i<15\) px/s | frame Boolean | `track_fish.py:12-13,113-121` | No minimum bout length; absent/stationary fish is marked false, not freezing |
| Total freezing | Yes | number of `True` rows divided by analyzer-inferred fps | s | `analyze_stress.py:36-39` | Existing report divides by 25 instead of true 30 fps |
| Erratic dart threshold | Yes, proxy only | \(T=\max(3\bar v,100)\); high frame if \(v_i>T\) | px/s | `analyze_stress.py:41-47` | Self-referential, not species/calibration based; false centroid jumps dominate |
| Dart episode | Yes, proxy only | count False→True threshold crossings | count | `analyze_stress.py:44-47` | No minimum duration, refractory period, smoothing, or validation |
| Habituation | Yes, weak proxy | `top_count(second half) > top_count(first half)` | Boolean | `analyze_stress.py:49-56` | Does not measure a trend or distinguish exploration from detection artifacts |
| Spatial exploration | Partial visualization | trajectory and occupied hexagons only | px / frame frequency | `visualize_metrics.py:34-70,157-180` | No quantitative area coverage, entropy, or arena normalization |
| Heatmap density | Yes | count of valid centroids per hexagonal bin | frames/bin | `visualize_metrics.py:157-166` | Label implies time; frame frequency is not converted or normalized |
| Stress score | Yes, unvalidated | Add bottom 0/10/25/40 + freeze 0/10/20/30 + latency 0/5/10/15 + dart 0/8/15 | arbitrary points, 0-100 | `analyze_stress.py:58-94` | Custom uncited weights/cutoffs; not a validated stress measurement |
| Stress class | Yes, unvalidated | score >=65 High; >=35 Moderate; else Low | category | `analyze_stress.py:95-101` | Diagnostic language unsupported by validation/control evidence |

### Stress-score thresholds exactly as coded

| Component | Condition | Points |
|---|---|---:|
| Bottom dwell | >75%, >60%, >50%, otherwise | 40, 25, 10, 0 |
| Freezing | >20%, >10%, >5%, otherwise | 30, 20, 10, 0 |
| Top latency | never, >60 s, >30 s, otherwise | 15, 10, 5, 0 |
| Dart episodes | >=5, >=2, otherwise | 15, 8, 0 |

No threshold is configurable at runtime, connected to species/tank scale, or accompanied by a citation, calibration dataset, sensitivity analysis, or uncertainty interval.

## Existing output verification

### Structural consistency

- Both MP4s: 1920 x 1080, 30.000 fps, 9,130 video samples, 304.333 s.
- CSV: 9,130 rows; frame IDs 1-9,130 are unique, sequential, and complete; no duplicate full rows.
- CSV timestamps span 0.03-304.33 s. Rounded step sizes are 0.03 s (6,086 occurrences) and 0.04 s (3,043 occurrences), exactly the pattern that makes a single-difference fps estimate unsafe.
- All 9,119 valid coordinates are within 1920 x 1080 and are consistent with a y=540 divider.
- There are 11 Unknown rows (0.1205%) in five missing-detection runs; the longest is five frames.

### Existing values and arithmetic

| Output field / property | Stored value | Recomputed from CSV | Assessment |
|---|---:|---:|---|
| Duration | 304.33 s | last timestamp 304.33 s; container 304.333 s | Consistent |
| Top rows | not in JSON | 39 (0.43% of valid rows) | All occur by 2.73 s; startup contamination is plausible |
| Bottom rows | not in JSON | 9,080 (99.57% of valid rows) | Arithmetic consistent; biological validity unverified |
| Bottom dwell | 99.57% | 9,080 / 9,119 = 99.57% | Consistent with analyzer’s valid-row denominator |
| Freezing frames | not in JSON | 1,336 (14.633% of all rows) | 1,085 bouts by framewise rule; 914 are single-frame bouts |
| Freezing time | 53.44 s | 1,336 / **25** = 53.44 s | Internally reproduces bug; correct conversion at 30 fps is 44.53 s |
| Top latency | 0.03 s | first Top row at 0.03 s | Arithmetic consistent; likely MOG2 startup artifact, not validated entry |
| Transitions | 13 | 13 valid-zone changes | Consistent; manual frame validation absent |
| Mean velocity | 369.79 px/s | 369.7948 px/s | Consistent but uncalibrated and outlier-sensitive |
| Dart threshold | not stored | max(3 x 369.7948,100)=1,109.38 px/s | Reproduces code |
| Dart frames | not stored | 454 | Calculated but omitted from JSON |
| Dart episodes | 367 | 367 rising edges | Consistent with rule; likely fragmented/noisy |
| Habituated | false | Top rows 39 in half 1, 0 in half 2 | Reproduces rule; does not validate habituation |
| Stress score | 75 | bottom 40 + freeze 20 + latency 0 + darts 15 | Arithmetically consistent; scientifically unvalidated |

### Suspicious distributions and logical concerns

- Velocity range is 0-25,883.59 px/s; median 218.40, 95th percentile 1,100.23, 99th percentile 2,697.31. There are 521 frames above 1,000 px/s and 23 above 5,000 px/s.
- Of consecutive detected-frame movements, 75 exceed 100 px in one frame and eight exceed 500 px. The maximum is 862.79 px in one frame. Such jumps need manual confirmation; they can be false-object switches.
- The initial CSV rows jump among distant centroids with velocities 10,946.34, 10,755.62, 4,173.88, and 18,757.27 px/s. The dashboard visibly shows long startup trajectory lines and a dense bottom track thereafter.
- All top rows occur in the first 2.73 s and all subsequent 301.6 s are classified Bottom except Unknown rows. This may be real, but it is also the exact interval most vulnerable to background-model initialization.
- The 1,336 freeze frames form 1,085 runs; 914 runs contain only one frame (0.033 s). Calling these biological freezing “episodes” would be indefensible without a minimum duration definition and smoothing.
- The report’s classification at `stress_assessment_report.json:2-3` is a deterministic restatement of custom code, not independent evidence.

## Failure-mode analysis

| Condition | Expected current behavior | Consequence |
|---|---|---|
| Fish stops moving | MOG2 may absorb it; no contour | Unknown position, velocity 0, but `freezing=False`; freezing is underestimated or fragmented |
| Reflection/shadow moves | Can become largest foreground contour | Centroid jump, false velocity/dart, wrong zone |
| Bubble/noise larger than 150 px² | Eligible if largest | False detection |
| Camera vibration/repositioning | Large foreground across frame | Catastrophic false contour/velocity; no stabilization or rejection |
| Fish overlaps tank edge or similar tone | Fragmented/absent foreground | Lost detection or centroid bias |
| Two fish overlap/separate | Only largest contour retained | Identity and individual metrics impossible |
| Occlusion | `prev_centroid` persists through gap | Reappearance displacement multiplied by one-frame fps; speed inflated |
| Boundary jitter around y=540 | Alternating zone labels | Inflated transition count; no hysteresis |
| Different resolution/tank scale | Same pixel thresholds retained | Non-comparable freeze/detection rules |
| Lighting drift | MOG2 adapts, foreground changes | Time-dependent detection bias confounded with behavior |

## Reproducibility and software-engineering audit

- No functions/classes or `if __name__ == "__main__"`; importing a script executes the full workload.
- No CLI/configuration layer, schema, manifest, logging, progress reporting, test suite, or deterministic run record.
- Hardcoded root filenames make batch/multi-experiment use unsafe and overwrite-prone (`track_fish.py:5-7`; `analyze_stress.py:5-6`; `visualize_metrics.py:6-8`).
- The analysis stage discards source fps and detector settings rather than receiving structured metadata.
- `requirements.txt` is pinned, but the checked-in environment is machine-specific and broken after relocation; environment contents include transitive packages rather than a documented supported Python version.
- There is no separation between detection, tracking, feature extraction, inference, QC, and reporting, which limits unit testing and makes parameter provenance opaque.
- No automated validation compares CSV row count to decoded output frames, flags impossible velocities, or blocks biological classification when QC fails.

## What cannot be validated from the available files

- Whether each centroid is on the fish, because there is no ground-truth annotation.
- Whether the full video frame equals the valid tank arena.
- Whether the two videos depict the same recording, despite matching container metadata.
- Whether top/bottom zones correspond to a protocol-specific water-column boundary.
- Whether 15 px/s or any score threshold is biologically appropriate.
- Accuracy, precision, recall, identity consistency, tracking error, or false-positive rate.
- Comparability or treatment effects across three experiments, because two experiments and all group metadata are absent.
