# Project Overview and Verified Inventory

> **Historical snapshot note:** the three dose directories were not present when this audit snapshot was produced. They became available during the later implementation phase; see `docs/IMPLEMENTATION_STATUS.md` for the current six-video inventory. The original audit findings below are retained for provenance.

**Audit date:** 2026-10-22  
**Workspace:** `F:\neha phd fish tracking project`  
**Audit mode:** read-only inspection; no implementation files were changed, no model was trained, and no video was decoded frame by frame.

## Scope and availability finding

The requested three experiment folders are **not present in this workspace**. Only one apparent analysis run exists at the workspace root. The only non-environment subdirectory, `trac/`, contains three ToxTrac/zone-definition screenshots and no videos, scripts, tables, subject metadata, or results. `pyenv/` is a Python virtual environment, not an experiment.

Consequently:

- this audit fully covers the one available root-level run and the `trac/` reference images;
- “Experiment 2” and “Experiment 3” cannot be located or audited;
- no treatment/control identity is assigned to any material;
- no cross-experiment result comparison is possible from the supplied workspace.

## Readable workspace tree

```text
fish tracking project/
|-- analyze_stress.py
|-- track_fish.py
|-- visualize_metrics.py
|-- requirements.txt
|-- fish_tank_video_1.mp4
|-- tracked_output.mp4
|-- fish_stress_metrics.csv
|-- stress_assessment_report.json
|-- fish_behavior_dashboard.png
|-- fish_spatial_heatmap.png
|-- PROJECT_EXPLANATION_FOR_PRESENTATION.md
|-- PROJECT_EXPLANATION_FOR_PRESENTATION.txt
|-- trac/
|   |-- Toxtrac-Arena_screenshot_09.09.2026.png
|   |-- top zone.png
|   `-- bottom zone.png
|-- pyenv/                         # bundled virtual environment, 9,438 files
`-- docs/project_audit/            # audit documents only
```

No notebooks (`.ipynb`), trained weights (`.pt`, `.pth`, `.onnx`, `.weights`), model configurations, test suite, package metadata, experiment manifest, calibration file, or source-control metadata were found.

## Experimental data inventory

### Available root-level run (unlabelled)

| Item | Role | Format | Size | Verified metadata / status |
|---|---|---:|---:|---|
| `fish_tank_video_1.mp4` | Apparent raw/input video | MP4, H.264 | 694.949 MiB | 1920 x 1080, 30.000 fps, 9,130 frames, 304.333 s (5:04.333) |
| `tracked_output.mp4` | Processed/annotated output | MP4, MPEG-4 Visual (`mp4v`) | 114.275 MiB | 1920 x 1080, 30.000 fps, 9,130 frames, 304.333 s |
| `fish_stress_metrics.csv` | Per-frame telemetry | CSV | 0.379 MiB | 9,130 data rows, frames 1-9,130, seven columns |
| `stress_assessment_report.json` | Rule-based summary | JSON | 465 B | One classification, one score, nine metrics |
| `fish_behavior_dashboard.png` | Four-panel visualization | PNG | 0.731 MiB | 4,800 x 3,000 |
| `fish_spatial_heatmap.png` | Hexbin occupancy image | PNG | 0.204 MiB | 2,700 x 1,800 |
| `track_fish.py` | Tracking and telemetry stage | Python | 6.4 KiB | OpenCV MOG2/contour pipeline |
| `analyze_stress.py` | Metrics and rule score stage | Python | 4.5 KiB | Pandas/NumPy summary rules |
| `visualize_metrics.py` | Dashboard and heatmap stage | Python | 4.6 KiB | Matplotlib/Seaborn visualization |

The input/output videos have identical geometry, frame count, frame rate, and duration, and the CSV has exactly one row per video frame. These facts support—but do not prove—the hypothesis that the output and CSV came from the available input. Provenance is broken because the current tracker names a different input, `edited tank video.mp4`, which is absent (`track_fish.py:5`).

### `trac/` reference material

| File | Dimensions | Size | What can be verified |
|---|---:|---:|---|
| `trac/Toxtrac-Arena_screenshot_09.09.2026.png` | 848 x 478 | 0.218 MiB | Screenshot of a rectangular arena selection around a tank |
| `trac/top zone.png` | 746 x 341 | 0.103 MiB | Screenshot showing a manually shaded upper zone |
| `trac/bottom zone.png` | 746 x 341 | 0.099 MiB | Screenshot showing a manually shaded lower zone |

These images demonstrate a possible ToxTrac arena/zone setup, but the Python code neither imports ToxTrac data nor reads these images. They are not machine-readable calibration or ROI inputs. Their relationship to `fish_tank_video_1.mp4` is undocumented.

### Missing experiments

| Requested experiment | Located path | Videos | Scripts | Outputs | Audit status |
|---|---|---:|---:|---:|---|
| Experiment 1 | Workspace root (inferred run, not formally labelled) | 2 (one apparent input, one annotated output) | 3 | CSV, JSON, 2 figures | Audited |
| Experiment 2 | **Not found** | Unknown | Unknown | Unknown | Inaccessible / location not supplied |
| Experiment 3 | **Not found** | Unknown | Unknown | Unknown | Inaccessible / location not supplied |

## Other project assets

- `requirements.txt` pins 16 direct and transitive packages, including OpenCV, NumPy, Pandas, Matplotlib, and Seaborn (`requirements.txt:1-16`).
- `pyenv/` contains 9,438 files using about 289.17 MiB. Its launcher is not portable: the bundled `python.exe` points to an unavailable Microsoft Store interpreter in this environment. Keeping a virtual environment inside the research dataset adds bulk without providing reproducibility across machines.
- `PROJECT_EXPLANATION_FOR_PRESENTATION.md` and `.txt` are overlapping but not byte-identical documentation. The Markdown version correctly warns that behaviors are indicators rather than proof of stress (`PROJECT_EXPLANATION_FOR_PRESENTATION.md:43-55`) and that the score is unvalidated (`PROJECT_EXPLANATION_FOR_PRESENTATION.md:101-109`).

## Technologies and methods actually used

Implemented:

- Python, OpenCV, NumPy, Pandas, Matplotlib, and Seaborn.
- Grayscale conversion and Gaussian blur (`track_fish.py:59-61`).
- MOG2 adaptive background subtraction, with shadow detection disabled (`track_fish.py:31-32,63-64`).
- Morphological opening and closing with a 5 x 5 elliptical kernel (`track_fish.py:34-35,66-68`).
- External contour extraction and largest-contour selection above 150 px² (`track_fish.py:70-84`).
- Single centroid computed from spatial moments (`track_fish.py:80-84`).
- A frame-centre horizontal top/bottom split (`track_fish.py:24-25,98-106`).
- Simple displacement-derived velocity, framewise threshold “freezing,” zone transitions, and rule-based post hoc metrics.
- Annotated video, CSV telemetry, JSON summary, trajectory/depth/velocity/occupancy dashboard, and hexbin heatmap.

Not implemented:

- YOLO or any trained detector; segmentation model; optical flow; Kalman filter; pose estimation; identity-preserving multi-object tracking; ByteTrack; DeepSORT; LSTM/GRU/Transformer; behavioral classifier; anomaly model; statistical group comparison; ground-truth scoring; uncertainty estimates; or automatic physical calibration.

## Verified end-to-end workflow

```mermaid
flowchart TD
    A[Expected video: edited tank video.mp4\nABSENT] -. hardcoded path .-> B[OpenCV frame reader]
    A2[Available: fish_tank_video_1.mp4\n1920x1080, 30 fps, 9130 frames] -. provenance not recorded .-> B
    B --> C[Grayscale + 7x7 Gaussian blur]
    C --> D[MOG2 foreground mask\nhistory 500, threshold 50]
    D --> E[Morphological open + close]
    E --> F[Largest external contour\narea greater than 150 px²]
    F --> G[Centroid from image moments]
    G --> H[Top/bottom zone and px/s velocity]
    H --> I[Framewise freeze flag below 15 px/s]
    H --> J[tracked_output.mp4]
    H --> K[fish_stress_metrics.csv]
    K --> L[Rule-based analysis]
    L --> M[stress_assessment_report.json]
    K --> N[Visualization]
    N --> O[Dashboard PNG]
    N --> P[Hexbin heatmap PNG]
    Q[Calibration, metadata, ground truth, QC]:::missing
    R[Group statistics / validated stress inference]:::missing
    Q -. missing .-> H
    M -. not validated .-> R
    classDef missing fill:#fff3cd,stroke:#b58900,color:#333;
```

## Pipeline stages

| Stage | Input | Algorithm | Output | Verified limitation |
|---|---|---|---|---|
| Video ingest | Hardcoded MP4 path | `cv2.VideoCapture` | Frames and header metadata | Current named input is absent (`track_fish.py:5,15-22`) |
| Preprocessing | BGR frame | grayscale + 7 x 7 Gaussian blur | blurred grayscale | No ROI/cropping; tank exterior/reflections remain eligible (`track_fish.py:59-61`) |
| Foreground extraction | blurred frame | MOG2 | binary foreground mask | No warm-up exclusion; stationary fish can be absorbed into background (`track_fish.py:31-32,63-64`) |
| Noise cleanup | mask | opening once, closing twice | cleaned mask | Fixed kernel/settings; no experiment-specific calibration (`track_fish.py:34-35,66-68`) |
| Detection | cleaned mask | largest external contour >150 px² | one contour | Any larger reflection/shadow/disturbance can replace the fish (`track_fish.py:70-84`) |
| Tracking | contour | moment centroid; last detected point retained | centroid sequence | No identity model, motion prediction, confidence, or gap-aware velocity (`track_fish.py:80-85,113-123`) |
| Feature extraction | centroid and fps | zones, velocity, freeze flag, transitions | per-frame records | Pixel units; framewise freeze; missing detections logged as Unknown (`track_fish.py:91-138`) |
| Visualization | frames / CSV | overlays and Matplotlib plots | MP4/PNGs | Plot divider is reconstructed from detections, not stored calibration (`visualize_metrics.py:17-28`) |
| Summary inference | CSV | fixed thresholds and additive score | JSON report | Unvalidated score is labelled as stress/anxiety (`analyze_stress.py:44-101`) |
| Statistical analysis | — | **Not implemented** | — | No subject/group metadata, replication, uncertainty, or hypothesis test |

## Current inputs and outputs

The tracker expects a single fixed-camera, single-fish MP4. It assumes the fish is the largest moving foreground contour and the biologically meaningful arena is the entire 1920 x 1080 image. The only spatial unit is pixels; there is no tank length/depth, homography, lens correction, or pixel-to-centimetre factor.

Outputs are written to fixed root-level names (`track_fish.py:5-7`, `analyze_stress.py:5-6`, `visualize_metrics.py:6-8`). Running another video without manually moving files would overwrite prior results. No run ID, subject ID, treatment, replicate, date, parameter snapshot, software version, or checksum is embedded in any output.

## Inventory limitations

- Video metadata was read from MP4 container headers only; frames were not exhaustively decoded.
- Raw/processed labels are inferred from filenames and content role, not from an experiment manifest.
- Existing output values can be checked for arithmetic consistency, but tracking accuracy cannot be established without manual annotations and sampled frame review.
- The absent second and third experiments prevent assessment of setup consistency, algorithm consistency, or group comparability.
