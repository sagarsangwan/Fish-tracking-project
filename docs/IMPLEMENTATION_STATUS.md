# Multi-Video Implementation Status

**Updated:** 2026-10-22

The earlier audit captured the workspace before the three dose directories were available. During implementation, the following folders were present and inspected by video-header metadata only. No research video was processed.

| Logical dose | Workspace folder | Videos found | Header metadata |
|---|---|---:|---|
| Dose 1 | `1st dose NTT Videos/` | 1 | `VID_20261017_162921.mp4`: 720×1280, average 29.9428 fps, 9,271 frames, about 309.624 s |
| Dose 2 | `Dose 2nd NTT videos/` | 2 | `VID_20261018_145301.mp4`: 720×1280, average 29.8045 fps, 9,692 frames, about 325.186 s; `VID_20261018_145941.mp4`: 720×1280, average 28.2679 fps, 8,480 frames, about 299.987 s |
| Dose 3 | `3rd Dose NTT Videos/` | 3 | `_storage_emulated_0_MIUI_ShareMe_VID_20261019_152446.mp4`: 720×1280, average 28.7942 fps, 7,776 frames, about 270.055 s; `VID_20261019_153749.mp4`: 720×1280, average 28.8914 fps, 8,694 frames, about 300.920 s; `VID_20261019_155628.mp4`: 720×1280, average 28.7824 fps, 8,530 frames, about 296.362 s |

The non-integer and differing average frame rates make it unsafe to assume a universal 30 fps. The implemented tracker therefore uses monotonic per-frame container-position timestamps when available and records any average-fps fallback explicitly.

Subject relationships, tank identities, trial identities, exposure sequence, treatment sessions, dose concentrations, and repeated-measure status remain unknown. Folder placement alone is not used to infer any of them.

## Delivered implementation

- Persisted `UNKNOWN`/independent/repeated/mixed design configuration.
- Recursive discovery, SHA-256 duplicate detection, stable video IDs, optional metadata, and inclusion/exclusion state.
- Sequential dose gates and one-video-at-a-time processing.
- Immutable attempt directories, atomic state writes, active-result selection, approval/rejection, rollback, undo, and interrupted-write reconciliation.
- Corrected timing, explicit warm-up exclusion, missing-gap-safe metrics, candidate movement bouts, QC, figures, and no stress/anxiety score.
- Approved/QC-only dose summaries, descriptive comparisons, conservative statistical eligibility, and professor-ready reports.
- Interactive wizard plus granular CLI commands.
- Automated public-interface and synthetic-video tests.

## Approval checkpoint

`FISH_PHD_RESULTS/` has deliberately not been initialized against these dose folders and none of the six research videos has been analyzed. Launching the wizard begins the required user-approved sequence:

```powershell
python -m fish_phd wizard --project FISH_PHD_RESULTS
```
