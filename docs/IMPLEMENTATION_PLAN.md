# Multi-Video Fish Analysis Implementation Plan

The existing root scripts and research artifacts remain preserved as the audited legacy baseline. The new implementation is additive.

## Confirmed public seams

1. `python -m fish_phd` command-line and interactive workflow.
2. `FishPhDProject` persisted project facade for discovery, processing, approvals, rollback, resume, and reporting.
3. `OpenCVVideoProcessor.process(...)` for one immutable video attempt.
4. `compute_video_metrics(...)` for trajectory-to-metric calculations independent of video decoding.

Tests exercise these public interfaces rather than private helpers.

## Files

- `fish_phd/models.py`: enumerations and versioned project schema.
- `fish_phd/storage.py`: atomic JSON/CSV writes, checksums, and portable paths.
- `fish_phd/discovery.py`: recursive discovery, duplicate detection, stable IDs, and video metadata.
- `fish_phd/metrics.py`: exact-timing, gap-aware video-level behavioral candidates and metric provenance.
- `fish_phd/tracking.py`: corrected OpenCV/MOG2 baseline and per-attempt artifacts/QC.
- `fish_phd/project.py`: persisted workflow, immutable attempts, approvals, rollback/undo, sequential-dose gates, and stale dependencies.
- `fish_phd/reporting.py`: approved-only descriptive summaries, statistical eligibility, and professor-ready reports.
- `fish_phd/wizard.py`, `fish_phd/cli.py`, `fish_phd/__main__.py`: interactive and scripted application entry points.
- `tests/`: workflow, recovery, metrics, discovery, and synthetic-video tests.
- `pyproject.toml`, `requirements.txt`, `README.md`: installation, dependencies, launch command, example session, output layout, and scientific limits.

## Delivery order

Configuration/state -> discovery -> metrics/tracking -> attempt approvals/rollback -> dose approvals/resume -> descriptive comparison -> statistical eligibility -> reporting -> full automated verification.
