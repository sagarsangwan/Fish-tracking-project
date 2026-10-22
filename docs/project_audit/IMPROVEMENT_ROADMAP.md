# Prioritized Improvement Roadmap

No changes in this roadmap have been implemented. Complexity estimates are relative: **S** (hours to a few days), **M** (several days to weeks), **L** (weeks to months plus data collection/annotation).

## Priority summary

1. **P0 — stop invalid timing and biological classification:** preserve exact fps/time, exclude or initialize startup correctly, make missingness explicit, and remove diagnostic claims until validated.
2. **P1 — establish measurement reliability:** arena calibration, gap-aware tracking, robust bouts, manual ground truth, and QC gates.
3. **P2 — make experiments reproducible and comparable:** manifest-driven batch architecture, metadata, immutable run outputs, tests, and statistical analysis at the subject/tank level.
4. **P3 — add ML only where baseline evidence shows it helps:** segmentation/detection or temporal classification evaluated against held-out annotations.

## P0 — critical correctness and scientific-validity problems

| Improvement | Current problem and evidence | Proposed correction | Relevant files | Benefit | Complexity | Validation |
|---|---|---|---|---|---|---|
| Preserve authoritative timing | Analyzer infers 25 fps from the first pair of 2-decimal timestamps, while video is 30 fps (`analyze_stress.py:13-15`; `track_fish.py:129-138`) | Store exact `frame/fps`, fps, frame count, and source metadata in a run manifest; compute durations from frame counts or unrounded time | `track_fish.py`, `analyze_stress.py` | Correct time/speed conversions; fixes 53.44 s vs 44.53 s freeze discrepancy | S | Unit tests at 24/25/29.97/30/60 fps; compare with container duration |
| Make current run reproducible | Tracker expects missing `edited tank video.mp4` (`track_fish.py:5`) | CLI/config input path; validate existence; write source checksum/path into outputs | `track_fish.py` | Removes provenance ambiguity and immediate run failure | S | Smoke test using a tiny fixture; manifest/output linkage test |
| Handle background initialization | MOG2 starts at frame 1; all Top detections occur by 2.73 s (`track_fish.py:31-32,51-84`) | Use a known empty-background frame/video or defined warm-up; do not score warm-up; record excluded interval | `track_fish.py` | Prevents startup foreground from contaminating latency/velocity/darts | S-M | Manually annotate startup; compare false detections and feature stability with/without warm-up |
| Remove unsupported diagnosis | Custom rules emit “High Stress / Acute Anxiety” (`analyze_stress.py:58-101`) | Rename output to unvalidated behavioral-proxy summary; disable categorical stress score by default until construct validation | `analyze_stress.py`, JSON/report docs | Prevents overclaiming and unsafe scientific interpretation | S | Review output language against protocol; require validation flag before score display |
| Correct missing-data semantics | Undetected frames become velocity 0 but freezing false; zone holding differs between HUD and CSV (`track_fish.py:122-138`) | Represent detection status explicitly; use NA for position-derived metrics; define one missing-data policy; report coverage | `track_fish.py`, `analyze_stress.py` | Stops denominator and behavior bias | S-M | Synthetic gap tests; missingness tables; manual review of loss intervals |
| Add QC fail/hold rules | Extreme jumps and 367 darts are accepted without warning | Flag warm-up, detection coverage, implausible displacement, contour anomalies, and boundary jitter; suppress inference when QC fails | all stages | Converts silent failure into auditable exclusion/review | M | Seed known failures; confirm reports fail closed with reasons |

## P1 — tracking and behavioral-analysis reliability

| Improvement | Current problem and evidence | Proposed correction | Relevant files | Benefit | Complexity | Validation |
|---|---|---|---|---|---|---|
| Calibrated arena ROI | Whole frame/midpoint is assumed; `trac/` screenshots are unused (`track_fish.py:24-25`) | Store an arena polygon, water-column zone boundaries, and optional exclusion masks in machine-readable config | tracker/config | Excludes tank exterior/reflections and makes zones protocol-defined | M | Overlay inspection; zone accuracy versus manual labels |
| Physical/perspective calibration | Speed is px/s; threshold changes with camera/tank scale (`track_fish.py:12-13,113-116`) | Calibrate cm/pixel for planar view or use homography/body-length normalization; document refraction assumptions | calibration module | Enables interpretable and cross-video distance/speed | M | Calibration-object error across arena; repeatability after camera repositioning |
| Gap-aware single-target tracker | Last detection is treated as one-frame predecessor (`track_fish.py:113-121`) | Track frame/time delta; use gating and optionally a Kalman filter; never bridge long gaps silently | tracking module | Reduces false velocities and contour switches | M | Centroid error, gap recovery, false-jump rate on annotated clips |
| Better candidate filtering | Largest >150 px² contour is fish by assumption (`track_fish.py:76-84`) | Apply ROI, area range, shape/appearance, temporal proximity, and maximum-speed gates; retain confidence and contour area | detection/tracking modules | More robust to bubbles/reflections/shadows | M | Detection precision/recall by failure condition |
| Scientifically defined freeze bouts | One frame below 15 px/s counts; 914/1,085 runs are one frame (`track_fish.py:113-119`) | Predefine threshold in physical/body-length units, smoothing, minimum duration, gap tolerance, and visibility policy | features module | Produces behaviorally interpretable bouts | M | Event precision/recall and duration error versus blinded manual scoring |
| Robust dart/erratic metric | Threshold is max(3x within-run mean,100) (`analyze_stress.py:44-47`) | Predefine speed/acceleration/turn-angle features, smoothing, minimum bout, refractory interval; separate tracking outliers | features module | Distinguishes bursts from centroid noise | M | Event detection metrics and outlier sensitivity analysis |
| Zone hysteresis | Single-pixel boundary changes can count transitions | Use a dead band/minimum dwell on each side and score complete crossings | features module | Prevents boundary-jitter inflation | S | Synthetic boundary oscillation tests; manual crossing comparison |
| Tracking ground truth | No accuracy evidence exists | Blinded stratified centroid/mask/zone annotations across time and failure modes | new `annotations/` and evaluation tooling | Quantifies whether metrics are trustworthy | L | Held-out error report with CIs and predefined acceptance thresholds |
| Store detector diagnostics | CSV omits contour area/mask quality/confidence | Store visibility, contour area, candidate count, confidence, gap length, QC flags | tracker/schema | Enables audit, filtering, and failure analysis | M | Schema tests and review dashboard |

## P2 — multi-experiment standardization and statistical analysis

| Improvement | Current problem and evidence | Proposed correction | Relevant files | Benefit | Complexity | Validation |
|---|---|---|---|---|---|---|
| Manifest-driven project layout | Experiments 2/3 absent; root filenames are ambiguous and overwrite-prone (`track_fish.py:5-7`) | One immutable directory per run plus project manifest mapping subject, tank, group, trial, input, parameters, and outputs | new config/layout | Safe batch operation and traceability | M | Process two fixture runs; verify no collision and complete lineage |
| Modular package | Scripts execute at import and mix responsibilities | Separate `io`, `calibration`, `detection`, `tracking`, `features`, `qc`, `reporting`, and CLI modules | all Python | Testability and controlled interfaces | M | Unit/integration tests; import without side effects |
| Parameter/config provenance | Constants are hardcoded (`track_fish.py:5-13,31-35`) | Versioned YAML/JSON schema; copy resolved config and code/environment versions into each run | config + reporting | Reproducibility and sensitivity analysis | M | Round-trip schema tests; manifest hash verification |
| Explicit output schema | CSV/JSON omit fps, units, missingness, thresholds | Versioned tidy tables plus metadata/QC JSON; physical and pixel values clearly named | tracker/analyzer | Prevents unit and denominator ambiguity | M | Schema validation and backward-compatibility tests |
| Automated test suite | No tests exist | Synthetic frames/trajectories, short fixture videos, golden summaries, property tests for time/zone/bouts | new tests | Prevents recurrence of timing and edge-case bugs | M | CI on supported Python versions |
| Environment reproducibility | Checked-in `pyenv/` is 289 MiB and nonportable | Declare Python range and direct dependencies; lock environment; exclude virtual env/generated results from source | requirements/project metadata | Portable installation and smaller project | S-M | Clean-machine install and reproducible smoke run |
| Statistical analysis plan | Frames are summarized without subjects/groups or inference | Pre-specify primary outcomes; model fish/tank/trial, repeated measures, batch and covariates; report effect sizes/CIs | new stats stage | Supports defensible group conclusions | L | Simulation/power analysis; blinded analysis; assumption diagnostics |
| Data governance | No raw/derived distinction or checksums | Read-only raw inputs; checksums; provenance graph; output retention/version policy | project layout | Prevents accidental overwrite and unverifiable data changes | M | Integrity audit and deliberate-collision tests |

## P3 — advanced AI/ML opportunities

Adopt these only after a labelled baseline dataset and acceptance criteria exist. A complex model is not automatically better than a calibrated classical pipeline.

| Method | Limitation addressed | Required input/annotations | Output | Evaluation | Complexity | Justified now? |
|---|---|---|---|---|---|---|
| YOLO-style detector | Fish lost when stationary; background/reflection dependence | Diverse frames with fish bounding boxes, including occlusion/lighting/zone extremes; train/validation/test split by fish/video | box + confidence per fish | mAP plus centroid/zone accuracy and failure-stratified recall; compare with MOG2 | M-L | Potentially, if appearance is consistent and stationary-fish loss is confirmed |
| Instance/semantic segmentation | Need body mask/shape; reflections and merged foreground | Pixel masks on representative frames | fish mask, centroid, area/orientation | IoU/Dice, centroid error, zone metrics, runtime | L | Strong option if shape/orientation matters; annotation cost is high |
| ByteTrack or similar MOT | Identity preservation with multiple fish or intermittent detections | Reliable detector outputs; multi-fish videos with track IDs | trajectories with IDs | HOTA/IDF1/MOTA, ID switches, fragmentation | M-L | Not justified for the current documented single-fish case; simple gated tracker first |
| Pose estimation | Tail/body kinematics, posture-based freezing/turns | Landmark annotations (head, body, tail points) across poses | body keypoints and derived kinematics | keypoint error, visibility robustness, behavior feature reliability | L | Only if hypotheses require posture/tail beat, not just centroid/zone |
| Temporal classifier (TCN/LSTM/GRU/Transformer) | Handcrafted bout rules may miss temporal patterns | Expert-labelled behavior clips with subject-wise splits and sufficient examples per class | per-frame/bout behavior probabilities | macro F1, event F1, calibration, held-out fish/generalization | L | Not yet; labels and operational behavior definitions are absent |
| Unsupervised behavioral clustering | Exploratory ethogram discovery | Validated pose/kinematic time series across many fish/conditions | clusters/embeddings | stability, reproducibility, expert interpretability, held-out consistency | L | Later exploratory work; cannot substitute for construct validation |
| Anomaly detection | Automated tracking QC | Clean validated trajectories plus known failure examples | anomaly/QC score | recall at controlled false-positive rate; failure coverage | M | Useful after clean baseline data exist; keep separate from stress inference |

## Recommended target architecture

```mermaid
flowchart LR
    A[Immutable raw videos] --> B[Experiment manifest\nsubject/group/trial/setup]
    C[Versioned config\nROI/calibration/thresholds] --> D[Validated ingest]
    B --> D
    A --> D
    D --> E[Detection]
    E --> F[Gap-aware tracking]
    F --> G[QC + confidence\nfail/hold gate]
    G -->|pass| H[Calibrated feature extraction]
    G -->|review| I[Manual QC/annotation]
    I --> F
    H --> J[Per-run tidy outputs\nmetadata + provenance]
    J --> K[Blinded subject-level statistics]
    K --> L[Figures and cautious interpretation]
    M[Ground truth] --> N[Tracking/behavior evaluation]
    E --> N
    F --> N
    H --> N
```

### Suggested directory model

```text
project/
|-- pyproject.toml
|-- configs/
|   |-- assay.yaml
|   `-- schema.json
|-- data/
|   |-- raw/<experiment>/<subject>/<trial>.mp4
|   |-- annotations/
|   `-- manifests/experiments.csv
|-- src/fish_tracking/
|   |-- ingest.py
|   |-- calibration.py
|   |-- detection.py
|   |-- tracking.py
|   |-- features.py
|   |-- qc.py
|   `-- reporting.py
|-- runs/<run_id>/
|   |-- resolved_config.json
|   |-- provenance.json
|   |-- tracks.parquet
|   |-- features.csv
|   |-- qc.json
|   `-- figures/
`-- tests/
```

## Validation strategy

### 1. Define acceptance criteria before changes

Examples should be protocol-specific, but include thresholds for visible-frame detection coverage, median/95th-percentile centroid error, zone accuracy, crossing event F1, freeze/dart event F1, missing-run length, and maximum tolerated false-jump rate. Predefine what causes a run to fail QC.

### 2. Build a stratified labelled dataset

Sample clips/frames across videos, subjects, treatments (while annotators remain blinded), time segments, zones, speeds, stationary periods, crossings, reflections, occlusions, and lighting conditions. Keep whole fish/videos separated between train/tuning/test sets to prevent leakage.

### 3. Validate in layers

- **Ingest:** fps/frame count/duration and dropped-frame handling.
- **Detection:** precision/recall, visibility-conditioned recall, mask/box quality.
- **Tracking:** centroid error, false jumps, gap recovery, identity metrics if needed.
- **Features:** exact synthetic trajectory calculations and event matching to manual scores.
- **Biological interpretation:** association with preregistered controls/outcomes, independent of tracker tuning data.
- **Statistics:** simulated-data recovery, unit-of-analysis checks, residual/assumption diagnostics.

### 4. Test edge cases

Cover empty/no-fish video, one-zone-only recordings, no detections, fps missing/variable, camera shake, lighting step, long stationary interval, boundary oscillation, occlusion/reappearance, multiple contours, corrupted frames, and interrupted output writes.

### 5. Compare baselines fairly

Evaluate the improved classical method and any ML model on the same held-out annotations, by video/subject rather than random frames. Compare accuracy, failure modes, runtime, annotation burden, hardware requirements, and reproducibility. Prefer the simplest method that meets predefined scientific accuracy.

## Five highest-value next actions

1. Correct timing/provenance and rerun only after preserving the original outputs as immutable evidence.
2. Manually annotate startup and a stratified sample to determine whether current centroids track the fish at all.
3. Define the arena, physical calibration, missing-data policy, and operational freeze/dart bout definitions with the biological protocol.
4. Replace fixed filenames with a manifest-driven per-run output structure before adding the missing experiments.
5. Validate automated features against blinded manual scoring and only then design subject-level group statistics or consider ML.
