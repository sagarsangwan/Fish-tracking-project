# Behavioral Visualization & Event Analysis Update

## 1. Purpose & Scope
This update enhances the existing `fish_phd` tracking, visualization, event extraction, quality control, and Excel/Word reporting pipeline so all **future** processed recordings (across Control, Dose 1, Dose 2, Dose 3) automatically produce upgraded tracked-video HUD overlays, stabilized zone visits, crossing latencies, provisional low-movement bouts, 30-second temporal window statistics, normalized swimming depth profiles, tracking QC contact sheets, and expanded `08_Video_Report.docx` / `09_Video_Metrics.xlsx` deliverables.

- **Prior Analyses Preserved:** Existing completed results for the 21 dataset videos (`Control_Group` 9 + `Dose_1..Dose_3` 12) in `FISH_PHD_RESULTS/` were **not** reprocessed and remain byte-for-byte unchanged (`SMOKE_FISH_PHD_RESULTS_UNCHANGED: True`).
- **Format Policy:** Zero PDFs generated (`DOCX` and `XLSX` only alongside `MP4`, `PNG`, `CSV`, and `MD`).
- **Git Policy:** No git commits or pushes performed.

---

## 2. Source Files Modified & Added

| File | Role | Key Additions / Changes |
|---|---|---|
| `fish_phd/behavioral_events.py` *(NEW)* | Pure-Python event, visit, temporal & QC engine | `_row_ts`, `normalize_zone_label`, `resolve_hysteresis_px`, `OnlineZoneTransitionTracker`, `compute_behavioral_events` |
| `fish_phd/metrics.py` | Video-level metric definitions (`v2.0-event-qc`) | Extended `MetricParameters`; integrated `compute_behavioral_events` separating `zone_transitions` (raw) from `reliable_zone_transitions`, adding `first_observed_top/bottom`, `first_bottom_to_top_crossing`, `first_top_to_bottom_crossing`, `low_movement_mean_bout_duration`, `low_movement_max_bout_duration`, and `max_tracking_gap_seconds` |
| `fish_phd/tracking.py` | Live tracking, video HUD & CSV-only recompute | Added configurable overlay/event defaults to `DEFAULT_PARAMETERS`; added `_draw_outlined_text`, `_render_tracking_overlay`, gap- & jump-broken orange->red recent trail segments, live `OnlineZoneTransitionTracker` HUD, additive CSV columns (`stable_zone`, `normalized_depth_percent`), JSON sidecars (`events.json`, `zone_visits.json`, `temporal_windows.json`, `qc_details.json`, `quality_summary.md`), targeted-seek `qc_contact_sheet.png`, and `recompute_derived_artifacts_from_csv(...)` |
| `fish_phd/visualization.py` | Scientific charts & QC sheet | Added `_setup_matplotlib`, `_plot_broken_series`, `generate_qc_contact_sheet`, `write_quality_summary_md`, and charts `10`–`15` (`behavior_over_time.png`, `zone_occupancy_timeline.png`, `freezing_events_timeline.png`, `first_zone_entry.png`, `freezing_by_zone.png`, `normalized_depth_over_time.png`) |
| `fish_phd/project.py` | Project deliverable exporter | Updated `_export_clean_video_deliverables` to export `10_Behavior_Over_Time.png` through `17_Quality_Summary.md` |
| `fish_phd/control_group.py` | Control group loader & reports | Updated `_export_video_artifacts` (`10`..`17`), `load_control_video_records` (optional `events`/`temporal_windows`/`zone_visits`/`qc_details`), and separated raw vs reliable transitions in `Control_Summary.xlsx` and `Control_Research_Report.docx` (`NOT AVAILABLE` for unrefreshed legacy runs) |
| `fish_phd/package_reports.py` | Per-video & dose XLSX/DOCX builders | Expanded `build_video_excel` (`FRAME-LEVEL DATA` + 5 new editable worksheets `Behavioral Events`, `Temporal Windows`, `Tracking QC`, `Zone Visit Statistics`, `Freezing Statistics`), expanded `build_video_docx` (new tables + auto-embedded `10`–`16` images), and separated v2.0 metrics from legacy metrics in `build_dose_summary_excel` & `build_dose_research_docx` (`NOT AVAILABLE` without definition mixing) |
| `fish_phd/four_group_final.py` | Master 4-group comparison | Separated `Raw Zone Transitions` from `Reliable Transitions (Dwell)` (`metric_definition_version`), displaying `NOT AVAILABLE` when runs lack v2.0 event JSONs |
| `fish_phd/cli.py` | CLI commands | Added `refresh-derived` subcommand to recompute derived metrics, charts (`10`–`16`), and XLSX/DOCX directly from `trajectory.csv` without decoding MP4s |
| `tests/test_cropped_video_mode.py` | Cropped-mode tests | Updated divider check to verify yellow `(0, 255, 255)` BGR divider line |
| `tests/test_behavioral_enhancements.py` *(NEW)* | Automated validation suite | Added 5 targeted integration & unit tests covering hysteresis/dwell, initial occupancy vs crossing, freezing bouts & gap exclusion, 30s windows, normalized depth, video HUD consistency, CSV-only refresh, and legacy `NOT AVAILABLE` isolation |

---

## 3. Tracked Video Overlay Upgrades (`PRE_CROPPED_VIDEO`)
- **Full-Width Yellow Divider:** Drawn at `divider_y = frame_height // 2` in BGR `(0, 255, 255)`.
- **Zone Labels:** `TOP ZONE` above and `BOTTOM ZONE` below `divider_y` with black text outline for legibility across crops (`646x310` to `924x428+`) without adding black borders (`width x height` aspect ratio preserved).
- **Gap- & Jump-Aware Trajectory Trail:** Recent points within `trail_seconds` (default `2.0 s`) render in an **orange-to-red** gradient (`(0, 150*(1-recency), 255)`), automatically breaking segments whenever `dt > max_trail_gap_seconds` (`0.35 s`) or displacement exceeds `max_centroid_jump_fraction * frame_diagonal`.
- **Distinct Centroid & Status Badge:** Filled red dot inside a white halo ring drawn after the trail; top-left detection indicator (`DETECTED [TOP/BOTTOM]`, `MISSING (LOST DETECTION)`, or `WARMUP`).
- **Adaptive Compact Bottom HUD:** Two-line dark translucent bar (`alpha = 0.62`, within cropped frame bounds) driven by the identical `OnlineZoneTransitionTracker` instance used for exported event JSONs:
  - Line 1: `TOP TIME: XX.Xs | BOTTOM TIME: XX.Xs | TRANSITIONS: N | LOW-MOVE: XX.Xs`
  - Line 2: `FIRST TOP ENTRY: <XX.Xs | --> | FIRST BOTTOM ENTRY: <XX.Xs | -->`

---

## 4. Provisional Engineering Parameters & Scientific Definitions
All thresholds are **provisional engineering defaults** (unvalidated biologically) and configurable via `DEFAULT_PARAMETERS` / `MetricParameters`:
- `zone_hysteresis_fraction = 0.025` (half-band `max(3.0, 0.025 * frame_height)` px around `divider_y`, overrideable via `zone_hysteresis_px`)
- `minimum_zone_dwell_seconds = 0.25 s` (continuous clear-side dwell required before confirming a genuine zone transition)
- `max_transition_gap_seconds = 1.0 s` (opposite-zone detections across gaps `> 1.0 s` are recorded as `POST_GAP_REACQUISITION`, not `CROSSING`)
- `max_trail_gap_seconds = 0.35 s`
- `temporal_window_seconds = 30.0 s`
- `low_speed_threshold = 15.0 px/s`, `minimum_bout_seconds = 0.5 s` (**`PROVISIONAL LOW-MOVEMENT / FREEZING PROXY`**; missing detections strictly excluded)

### Output Numbering (`10`–`17` on future runs / refreshes)
- `10_Behavior_Over_Time.png`
- `11_Zone_Occupancy_Timeline.png`
- `12_Freezing_Events_Timeline.png`
- `13_First_Zone_Entry.png`
- `14_Freezing_By_Zone.png`
- `15_Normalized_Depth_Over_Time.png`
- `16_QC_Contact_Sheet.png`
- `17_Quality_Summary.md`
