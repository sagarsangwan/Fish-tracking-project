# Automated Test Results

**Date:** 2026-10-22  
**Command:** `python -m unittest discover -s tests -v`  
**Environment:** temporary isolated Python 3.13 virtual environment created outside the research workspace

## Result

- Tests run: **18**
- Passed: **18**
- Failed: **0**
- Errors: **0**
- Skipped: **0**
- Latest elapsed time: approximately **4.1 seconds**

Dependency versions used for the verified run:

- OpenCV 5.0.0.93
- NumPy 2.5.4
- Pandas 3.0.6
- Matplotlib 3.11.2

## Verified software behaviors

- Recursive multi-video discovery and stable IDs.
- Duplicate input detection and exclusion from biological-count logic.
- UNKNOWN experimental design persistence and inferential blocking.
- Dose 2/Dose 3 sequential gates.
- Isolated immutable attempt paths per video.
- Raw-input SHA-256 preservation during processing.
- Failed/rejected attempts do not replace the active approved attempt.
- Restore, rollback, undo, stale dependencies, and persisted resume state.
- Recovery of completed attempts interrupted before the state commit.
- Preservation/reporting of incomplete attempt directories without silent reruns.
- QC-REVIEW results cannot enter an approved dose summary.
- Missing subject metadata is reported without fabricated subjects.
- Exact presentation-timestamp speed calculations and no bridging over detection gaps.
- UNKNOWN design generates descriptive final reports with blank p-value fields and no inferential result.
- A generated 30-frame synthetic video produces an annotated video, trajectory, metric metadata, QC report, and figures without changing the source checksum.

## Interpretation boundary

These results establish tested software behavior on temporary fixtures and a synthetic video. They do **not** establish tracking accuracy on the six research videos, behavioral annotation agreement, or biological validity. No research video was processed during testing.
