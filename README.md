# Automated Fish Behavioral Tracking & Multi-Dose Analysis

A robust Python/OpenCV computer-vision behavioral analysis framework engineered for Novel Tank Test (NTT) experiments across multiple dose cohorts. The system provides automated video discovery, multi-video sequential tracking, deterministic quality control, immutable attempt versioning, approval/rollback workflows, and complete separation between private execution state and presentation-ready research deliverables.

---

## Technology Stack

- **Runtime & Environment:** Python 3.10+ (tested on Python 3.13)
- **Computer Vision:** OpenCV (`opencv-python` / `opencv-python-headless`) for video I/O, Gaussian Mixture-based Foreground/Background Segmentation (MOG2), morphological noise filtration, contour centroid extraction, and annotated video rendering
- **Numerical Computing & Scientific Figures:** NumPy, Matplotlib
- **Tabular Data & Serialization:** CSV (RFC 4180 format), Atomic JSON persistence with SHA-256 file checksums
- **Workflow & Testing:** Standard library `unittest`, standalone `app.py` launcher, and `fish_phd` modular CLI

---

## Key Features

1. **Clean Workspace Separation:**
   - **Private Workspace (`.fish_phd_internal/`):** Houses immutable run histories, intermediate attempts, rollback snapshots, audit trails, and machine-readable JSON states.
   - **Public Deliverables (`FISH_PHD_RESULTS/`):** Presentation-ready folder structure containing clean numbered scientific figures (`01_` through `08_`), video summaries, and cross-dose comparison reports. Can be directly shared with researchers without exposing internal logs.
2. **Deterministic Multi-Video Processing:**
   - Recursively discovers videos in dose directories.
   - Assigns stable, deterministic IDs (`Video_001`, `Video_002`, ...).
   - Preserves native container timestamps per frame without frame-rate re-inference.
   - Detects and handles duplicate input files via cryptographic fingerprints.
3. **Automated Quality Control (QC):**
   - Measures detection coverage, gap frequencies, and implausible inter-frame speed jumps.
   - Rejects or flags tracking failures automatically; prevents QC-failed attempts from polluting dose summaries.
4. **Approval & Non-Destructive Rollback:**
   - Every processing run produces an immutable versioned record (`run_001`, `run_002`).
   - Dose-level checkpoint allows approving, rolling back to an earlier approved run, or reprocessing.
   - Raw source videos and historical attempts are never overwritten or deleted.
5. **Scientific Guardrails & Preregistration Awareness:**
   - Evaluates statistical eligibility based on experimental design (defaults to `UNKNOWN`).
   - Prevents unwarranted inferential hypothesis tests (p-values, ANOVA) or clinical stress/anxiety claims without validated biological replication and preregistration.

---

## Installation

### Prerequisites
- Python 3.10 or newer (tested with Python 3.13)
- Windows PowerShell or command prompt

### Setup Virtual Environment

```powershell
# Create virtual environment
python -m venv .venv

# Activate environment (PowerShell)
.\.venv\Scripts\Activate.ps1

# Upgrade pip and install package in editable mode
python -m pip install --upgrade pip
python -m pip install -e .
```

*Note: If PowerShell script execution policies block script activation, you can run commands directly using the environment interpreter:*
```powershell
.\.venv\Scripts\python.exe -m pip install -e .
```

---

## Running the Application

### Single Launch Command
To launch the interactive multi-dose analysis wizard:

```powershell
python app.py
```

Or using the virtual environment directly:

```powershell
.\.venv\Scripts\python.exe app.py
```

### Command-Line Interface (CLI) Alternative
Advanced users can also invoke the workflow or individual tasks via the CLI:

```powershell
python -m fish_phd wizard --project .fish_phd_internal --export FISH_PHD_RESULTS
```

---

## Analysis Workflow

The workflow proceeds sequentially through Dose 1, Dose 2, and Dose 3:

```mermaid
flowchart TD
    Start([Launch app.py]) --> D1[Select Dose 1 Folder]
    D1 --> P1[Automated Discovery & Sequential Tracking]
    P1 --> CP1{Dose 1 Checkpoint<br>[1] Proceed<br>[2] Rollback<br>[3] Save & Exit}
    CP1 -- Proceed --> D2[Select Dose 2 Folder]
    CP1 -- Rollback --> R1[Restore / Reprocess Dose 1] --> P1
    D2 --> P2[Automated Discovery & Sequential Tracking]
    P2 --> CP2{Dose 2 Checkpoint<br>[1] Proceed<br>[2] Rollback<br>[3] Save & Exit}
    CP2 -- Proceed --> D3[Select Dose 3 Folder]
    CP2 -- Rollback --> R2[Restore / Reprocess Dose 2] --> P2
    D3 --> P3[Automated Discovery & Sequential Tracking]
    P3 --> CP3{Dose 3 Checkpoint<br>[1] Proceed<br>[2] Rollback<br>[3] Save & Exit}
    CP3 -- Proceed --> FC[Generate Final Cross-Dose Deliverables]
    FC --> Done([Ready for Delivery])
```

1. **Folder Selection:** Enter the folder path for Dose 1 (e.g., `1st dose NTT Videos`).
2. **Automated Tracking:** The system discovers all videos, extracts container properties, tracks fish centroids using background subtraction (MOG2), computes speed and zone metrics, and produces visual dashboards.
3. **Interaction Checkpoint:**
   ```text
   DOSE 1 COMPLETE

   Videos processed: 2
   Successful: 2
   Failed/QC flagged: 0

   [1] Proceed to Dose 2
   [2] Rollback / Reprocess
   [3] Save and Exit
   Choose: 
   ```
4. **Repeat for Dose 2 and Dose 3:** Dose order is enforced by strict validation gates.
5. **Automatic Final Synthesis:** Upon Dose 3 approval, cross-dose comparative figures and the comprehensive research report are automatically synthesized into `FISH_PHD_RESULTS/Final_Conclusion/`.

---

## Directory Organization: Internal State vs. Public Deliverables

### Public Deliverables Directory (`FISH_PHD_RESULTS/`)
This directory contains only research deliverables formatted for Windows Explorer navigation. No internal JSON files, logs, or attempt histories are placed here.

```
FISH_PHD_RESULTS/
|-- README.md                              <-- Directory navigation & metric interpretation guide
|-- Dose_1/
|   |-- Dose_1_Summary.csv                 <-- Video-level behavioral and QC summary
|   |-- Dose_1_Dashboard.png               <-- Overview tracking coverage & QC status
|   |-- Video_001/
|   |   |-- 01_Tracked_Video.mp4           <-- Overlay video (centroid, trail, zones)
|   |   |-- 02_Spatial_Heatmap.png         <-- 2D spatial occupancy density heatmap
|   |   |-- 03_Swimming_Trajectory.png     <-- Full 2D trajectory reconstruction
|   |   |-- 04_Swimming_Speed.png          <-- Time-series swimming speed profile
|   |   |-- 05_Zone_Occupancy.png          <-- Zone occupancy proportion bar chart
|   |   |-- 06_Behavior_Dashboard.png      <-- Consolidated multi-panel summary
|   |   |-- 07_Frame_Metrics.csv           <-- Frame-by-frame coordinate & velocity data
|   |   `-- 08_Video_Report.md             <-- Video metadata, QC findings, & metrics
|   `-- Video_002/ ...
|-- Dose_2/ ...
|-- Dose_3/ ...
`-- Final_Conclusion/
    |-- 01_Dose_Comparison.csv             <-- Descriptive metric statistics across doses
    |-- 02_Dose_Comparison_Dashboard.png   <-- Multi-metric cross-dose bar comparison
    |-- 03_Speed_Comparison.png            <-- Swimming speed comparison chart
    |-- 04_Occupancy_Comparison.png        <-- Bottom zone occupancy comparison chart
    |-- 05_Movement_Comparison.png         <-- Movement distance comparison chart
    `-- 06_Final_Research_Report.md        <-- Full scientific report, methods, & limitations
```

### Private Internal State (`.fish_phd_internal/`)
This directory is hidden and preserves application state, run histories, and rollback checkpoints:
- `project_state.json`: Master project state with dose statuses and video registrations.
- `run_history/`: Append-only event logs (`manifest.json`, `approvals.json`, `rollback_events.json`).
- `Dose_X/Video_YYY/attempts/`: Immutable processing runs (`run_001`, `run_002`).

---

## Automated Test Suite

The test suite validates pipeline integrity, edge cases, state migrations, and mathematical accuracy using synthetic video fixtures and isolated temporary directories without altering actual research videos.

Execute tests via:
```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### Test Coverage Highlights
- **Automated Workflow (`test_automated_workflow.py`):** Multi-video batching, error tolerance, non-interactive wizard checkpoints, and launcher verification.
- **Migration & Clean Export (`test_migration_and_export.py`):** Migration from legacy layouts, public export cleanliness, per-video numbered deliverables, rollback re-export, and export portability.
- **Workflow & Rollback (`test_project_workflow.py`):** Isolated attempt directory creation, gatekeeper rules, atomic approvals, and rollback restoration.
- **Metrics & Timing (`test_metrics.py`):** Exact container FPS timing, non-bridged missing detection intervals, and monotonic time calculations.
- **Statistical Eligibility (`test_statistical_eligibility.py`):** Guardrails preventing unpreregistered post-hoc tests on UNKNOWN experimental designs.
- **Integration (`test_tracking_integration.py`):** OpenCV MOG2 pipeline execution on synthetic video fixtures.

---

## Scientific Limitations & Methodological Guardrails

1. **Observational & Descriptive Summaries:**
   - All comparisons produced by the system are observational summaries across processed video files.
   - Differences in swimming speed, distance, or bottom occupancy must not be interpreted as statistically significant treatment effects unless authorized by a preregistered statistical analysis plan.
2. **Subject Independence:**
   - A video file does not automatically represent an independent biological replicate. Without explicit individual subject and tank identification, recordings cannot be assumed to be independent.
3. **Behavioral Markers vs. Clinical Diagnoses:**
   - Locomotor metrics (velocity, freezing bouts, bottom-dwelling) are candidate behavioral proxies. They do not constitute validated biological diagnoses of animal stress, anxiety, or neurotoxicity without construct validation.
4. **Computer Vision Constraints:**
   - MOG2 background subtraction tracks moving foreground contours, not fish identity. Surface reflections, rapid lighting fluctuations, bubble streams, and prolonged stationary bouts are potential confounders.
5. **Physical Calibration:**
   - In the absence of an explicit physical calibration factor (`calibration_pixels_per_unit`), spatial measurements and velocities reflect pixel units.
