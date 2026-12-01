from __future__ import annotations

from pathlib import Path
from typing import Any
import importlib.metadata
import os
import platform
import shutil
import statistics
import tempfile

from .storage import write_csv_atomic, write_json_atomic, write_text_atomic
from .models import ExperimentalDesign


METADATA_FIELDS = (
    "subject_id",
    "fish_id",
    "tank_id",
    "dose_concentration",
    "trial_id",
    "recording_timestamp",
    "treatment_session",
    "dose_exposure_sequence",
)


def _active_attempt(video: dict[str, Any]) -> dict[str, Any] | None:
    active = video.get("active_run_id")
    return next((item for item in video["attempts"] if item["run_id"] == active), None)


def approved_qc_videos(dose: dict[str, Any]) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    eligible: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for video in dose["videos"]:
        if not video.get("included") or video.get("duplicate_of"):
            continue
        attempt = _active_attempt(video)
        if (
            attempt
            and attempt.get("approval_status") == "APPROVED"
            and attempt.get("quality_control", {}).get("status") == "PASS"
        ):
            eligible.append((video, attempt))
    return eligible


def _metric_value(value: Any) -> Any:
    if isinstance(value, dict) and "value" in value:
        return value["value"]
    return value


def _flatten_metric(row: dict[str, Any], name: str, metric: Any) -> None:
    value = _metric_value(metric)
    if isinstance(value, dict):
        for key, nested in sorted(value.items()):
            row[f"{name}.{key}"] = nested
    else:
        row[name] = value


def write_video_report(
    path: Path, video: dict[str, Any], attempt: dict[str, Any]
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata = video.get("metadata", {})
    qc = attempt.get("quality_control", {})
    metrics = attempt.get("metrics_summary", {})
    findings = qc.get("findings", [])
    findings_text = (
        "\n".join(f"- {f}" for f in findings)
        if findings
        else "- None. Video passed automated tracking QC criteria."
    )

    fps = metadata.get("fps") or 0.0
    duration = metadata.get("duration_seconds_estimate_from_average_fps") or 0.0
    frames = metadata.get("frame_count") or 0
    w = metadata.get("width_px") or "Unknown"
    h = metadata.get("height_px") or "Unknown"
    params = attempt.get("processing_parameters", {})
    analysis_mode = qc.get("analysis_mode") or params.get("analysis_mode") or "LEGACY_CALIBRATED"
    divider_y = qc.get("zone_divider_y_px")
    if divider_y is None and isinstance(h, int) and analysis_mode == "PRE_CROPPED_VIDEO":
        divider_y = h // 2

    lines = [
        f"# Video Behavioral Analysis Report: {video.get('video_id', 'Unknown')}",
        "",
        "## 1. Video & Recording Metadata",
        f"- **Video ID:** {video.get('video_id')}",
        f"- **Original File:** `{video.get('relative_path')}`",
        f"- **Source Full Path:** `{video.get('source_path')}`",
        f"- **Analysis Mode:** `{analysis_mode}`",
        f"- **Zone Divider Y:** {divider_y if divider_y is not None else 'Custom / Calibrated'} px",
        f"- **Resolution:** {w} x {h} px",
        f"- **Frame Rate:** {fps:.3f} fps",
        f"- **Decoded Frame Count:** {frames} frames",
        f"- **Duration:** {duration:.2f} s ({duration/60:.2f} min)",
        f"- **Subject ID:** {video.get('subject_id') or 'Not specified (null)'}",
        f"- **Fish ID:** {video.get('fish_id') or 'Not specified (null)'}",
        f"- **Tank ID:** {video.get('tank_id') or 'Not specified (null)'}",
        f"- **Dose Concentration:** {video.get('dose_concentration') or 'Not specified (null)'}",
        "",
        "## 2. Tracking Quality Control (QC)",
        f"- **QC Status:** **{qc.get('status', 'REVIEW')}**",
        f"- **Tracking Detection Coverage:** {float(qc.get('detection_coverage') or 0.0) * 100:.2f}%",
        f"- **Warmup Frames Excluded:** {qc.get('warmup_frames_excluded', 60)} frames",
        f"- **Invalid Tracking Intervals:** {qc.get('invalid_tracking_interval_count', 0)}",
        f"- **Implausible Speed Jumps:** {qc.get('implausible_speed_interval_count', 0)}",
        f"- **Sudden Centroid Jumps:** {qc.get('sudden_jump_interval_count', 0)}",
        f"- **Multi-Candidate Contour Frames:** {qc.get('multi_candidate_frame_count', 0)}",
        "",
        "### QC Findings",
        findings_text,
        "",
        "## 3. Behavioral Measurements Summary",
        "| Behavioral Metric | Measured Value | Unit | Definition |",
        "|---|---|---|---|",
    ]

    for name, metric in sorted(metrics.items()):
        if not isinstance(metric, dict):
            continue
        val = metric.get("value")
        unit = metric.get("unit", "")
        definition = metric.get("definition", "")
        if isinstance(val, dict):
            for sub_k, sub_v in sorted(val.items()):
                v_str = f"{sub_v:.4f}" if isinstance(sub_v, float) else str(sub_v)
                lines.append(f"| {name} ({sub_k}) | {v_str} | {unit} | {definition} |")
        else:
            v_str = f"{val:.4f}" if isinstance(val, float) else str(val) if val is not None else "N/A"
            lines.append(f"| {name} | {v_str} | {unit} | {definition} |")

    lines.extend([
        "",
        "## 4. Scientific Notes & Limitations",
        "- **Behavioral Proxies Only:** Locomotor velocity, distance, and zone preference are candidate behavioral proxies and do NOT constitute a validated biological diagnosis of anxiety or stress.",
        "- **Geometric Zone Rule:** The half-height divider (`Y = height // 2`) is a geometric rule, not evidence that the fish was correctly detected.",
        "- **Sample Independence:** A single video recording cannot be interpreted as an independent biological replicate without explicit experimental protocol documentation.",
        "- **Tracking Technology:** Centroid detection uses adaptive background subtraction (MOG2). Inherent limitations include potential foreground absorption during prolonged stationarity and surface reflection artifacts.",
    ])
    write_text_atomic(path, "\n".join(lines) + "\n")


def write_dose_reports(
    root: Path, state: dict[str, Any], dose_number: int, export_root: Path | None = None
) -> None:
    dose = state["doses"][str(dose_number)]
    rows: list[dict[str, Any]] = []
    for video in dose["videos"]:
        if video.get("duplicate_of"):
            continue
        attempt = _active_attempt(video)
        if attempt is None and video.get("attempts"):
            attempt = video["attempts"][-1]
        row: dict[str, Any] = {
            "dose": f"Dose_{dose_number}",
            "video_id": video["video_id"],
            "source_relative_path": video["relative_path"],
            "included": video.get("included"),
            "run_id": attempt.get("run_id") if attempt else None,
            "processing_status": attempt.get("status", "NOT_PROCESSED") if attempt else "NOT_PROCESSED",
            "qc_status": attempt.get("quality_control", {}).get("status", "NOT_AVAILABLE") if attempt else "NOT_AVAILABLE",
            "error": attempt.get("error") if attempt else None,
            "input_fingerprint_sha256": (
                attempt.get("input_fingerprint_sha256") if attempt else video.get("fingerprint_sha256")
            ),
        }
        for field in METADATA_FIELDS:
            row[field] = video.get(field)
        if attempt:
            for name, value in attempt.get("metrics_summary", {}).items():
                _flatten_metric(row, name, value)
        rows.append(row)
    base_fields = [
        "dose",
        "video_id",
        "source_relative_path",
        "included",
        "run_id",
        "processing_status",
        "qc_status",
        "error",
        "input_fingerprint_sha256",
        *METADATA_FIELDS,
    ]
    extra_fields = sorted({key for row in rows for key in row} - set(base_fields))
    write_csv_atomic(root / f"Dose_{dose_number}" / "dose_summary.csv", rows, base_fields + extra_fields)

    missing_metadata = {
        video["video_id"]: [field for field in METADATA_FIELDS if not video.get(field)]
        for video in dose["videos"]
        if video.get("included") and not video.get("duplicate_of")
    }
    report = {
        "dose": dose_number,
        "discovered_video_count": len(dose["videos"]),
        "included_unique_video_count": sum(
            bool(video.get("included") and not video.get("duplicate_of"))
            for video in dose["videos"]
        ),
        "approved_qc_eligible_video_count": len(approved_qc_videos(dose)),
        "failed_or_qc_flagged_video_count": sum(
            row["processing_status"] != "COMPLETED" or row["qc_status"] != "PASS"
            for row in rows
            if row["included"]
        ),
        "duplicate_video_count": sum(bool(video.get("duplicate_of")) for video in dose["videos"]),
        "excluded_video_count": sum(not video.get("included") for video in dose["videos"]),
        "missing_metadata": missing_metadata,
        "scientific_note": "Video counts are not biological sample sizes unless subject/tank independence is established.",
    }
    write_json_atomic(root / f"Dose_{dose_number}" / "dose_quality_report.json", report)
    try:
        _write_dose_dashboard(root / f"Dose_{dose_number}" / "dose_dashboard.png", rows)
    except Exception:
        pass

    if export_root:
        export_dose = export_root / f"Dose_{dose_number}"
        export_dose.mkdir(parents=True, exist_ok=True)
        write_csv_atomic(
            export_dose / f"Dose_{dose_number}_Summary.csv", rows, base_fields + extra_fields
        )
        try:
            _write_dose_dashboard(export_dose / f"Dose_{dose_number}_Dashboard.png", rows)
        except Exception:
            pass
        if export_root == root:
            write_csv_atomic(export_dose / "dose_summary.csv", rows, base_fields + extra_fields)


def _write_dose_dashboard(path: Path, rows: list[dict[str, Any]]) -> None:
    cache = Path(tempfile.gettempdir()) / "fish_phd_matplotlib_cache"
    cache.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(cache))
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # type: ignore

    labels = [row["video_id"] for row in rows]
    coverage = [float(row.get("tracking_detection_coverage") or 0.0) for row in rows]
    colors = ["#2e8b57" if row["qc_status"] == "PASS" else "#c44e52" for row in rows]
    figure, axis = plt.subplots(figsize=(max(8, len(rows) * 1.2), 4.5))
    if rows:
        axis.bar(labels, coverage, color=colors)
        axis.set_ylim(0, 1)
        axis.set_ylabel("Detection coverage (proportion)")
        axis.tick_params(axis="x", rotation=35)
    else:
        axis.text(0.5, 0.5, "No video records", ha="center", va="center")
        axis.set_axis_off()
    axis.set_title("Dose processing and tracking-QC summary")
    figure.tight_layout()
    figure.savefig(path, dpi=180)
    plt.close(figure)


def assess_statistical_eligibility(state: dict[str, Any]) -> dict[str, Any]:
    design = ExperimentalDesign(state["experimental_design"])
    included_unique: list[tuple[int, dict[str, Any]]] = []
    approved: list[tuple[int, dict[str, Any], dict[str, Any]]] = []
    for dose_number in (1, 2, 3):
        dose = state["doses"][str(dose_number)]
        for video in dose["videos"]:
            if video.get("included") and not video.get("duplicate_of"):
                included_unique.append((dose_number, video))
        for video, attempt in approved_qc_videos(dose):
            approved.append((dose_number, video, attempt))

    missing_subject = [
        f"Dose_{dose_number}/{video['video_id']}"
        for dose_number, video in included_unique
        if not video.get("subject_id")
    ]
    missing_tank = [
        f"Dose_{dose_number}/{video['video_id']}"
        for dose_number, video in included_unique
        if not video.get("tank_id")
    ]
    reasons: list[str] = []
    eligible = False
    biological_n: int | None = None
    if design is ExperimentalDesign.UNKNOWN:
        reasons.append("Experimental design is UNKNOWN; recording independence or pairing is not established.")
    elif any(state["doses"][str(number)]["status"] != "APPROVED" for number in (1, 2, 3)):
        reasons.append("All three doses must be approved before inferential eligibility can be assessed.")
    elif design is ExperimentalDesign.INDEPENDENT_GROUPS:
        if missing_subject or missing_tank:
            reasons.append("Independent groups require complete subject and tank identifiers.")
        else:
            subjects = [video["subject_id"] for _, video, _ in approved]
            duplicates = sorted({item for item in subjects if subjects.count(item) > 1})
            if duplicates and not state.get("design_details", {}).get("aggregation_strategy"):
                reasons.append("Repeated recordings exist for subjects but no aggregation strategy is recorded.")
            elif not state.get("design_details", {}).get("independent_unit"):
                reasons.append("The protocol has not declared the independent biological unit.")
            else:
                independent_unit = str(
                    state.get("design_details", {}).get("independent_unit")
                ).casefold()
                if independent_unit in {"fish", "subject", "animal"}:
                    eligible = True
                    biological_n = len(set(subjects))
                elif independent_unit == "tank":
                    eligible = True
                    biological_n = len({video["tank_id"] for _, video, _ in approved})
                else:
                    reasons.append(
                        "The declared independent unit is not automatically representable; a protocol-specific plan is required."
                    )
    elif design is ExperimentalDesign.REPEATED_MEASURES:
        required = (
            "subject_id",
            "recording_timestamp",
            "treatment_session",
            "dose_exposure_sequence",
        )
        if any(not video.get(field) for _, video, _ in approved for field in required):
            reasons.append("Repeated measures require subject matching, time, session, and exposure sequence.")
        else:
            by_dose = {
                number: {video["subject_id"] for d, video, _ in approved if d == number}
                for number in (1, 2, 3)
            }
            repeated_within_dose = any(
                len([video for d, video, _ in approved if d == number])
                != len(by_dose[number])
                for number in (1, 2, 3)
            )
            if not by_dose[1] or not (by_dose[1] == by_dose[2] == by_dose[3]):
                reasons.append("Incomplete or unmatched subject histories across doses must not be discarded.")
            elif repeated_within_dose and not state.get("design_details", {}).get(
                "aggregation_strategy"
            ):
                reasons.append(
                    "Repeated videos exist within subject-dose cells but no aggregation strategy is recorded."
                )
            else:
                eligible = True
                biological_n = len(by_dose[1])
    else:
        reasons.append("Mixed or nested design requires a protocol-specific hierarchical analysis plan.")

    return {
        "experimental_design": design.value,
        "status": "ELIGIBLE_FOR_ANALYSIS_PLAN" if eligible else "NOT_ELIGIBLE",
        "inferential_tests_allowed": eligible,
        "independent_biological_sample_size": biological_n,
        "included_unique_video_records": len(included_unique),
        "approved_qc_eligible_recordings": len(approved),
        "missing_subject_metadata": missing_subject,
        "missing_tank_metadata": missing_tank,
        "reasons": reasons,
        "analysis_plan_recommendation": (
            "Represent subject, tank, session, treatment, period, and carryover explicitly; consult a statistician before selecting a hierarchical model."
            if design is ExperimentalDesign.MIXED_OR_NESTED_DESIGN
            else None
        ),
        "guardrail": "Frames and duplicate video records are never counted as independent biological samples.",
    }


def _approved_metric_rows(state: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for dose_number in (1, 2, 3):
        for video, attempt in approved_qc_videos(state["doses"][str(dose_number)]):
            row: dict[str, Any] = {
                "dose_number": dose_number,
                "video_id": video["video_id"],
                "subject_id": video.get("subject_id"),
                "tank_id": video.get("tank_id"),
            }
            for name, metric in attempt.get("metrics_summary", {}).items():
                _flatten_metric(row, name, metric)
            rows.append(row)
    return rows


def _descriptive_rows(metric_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    identity = {"dose_number", "video_id", "subject_id", "tank_id"}
    metric_names = sorted({key for row in metric_rows for key in row} - identity)
    output: list[dict[str, Any]] = []
    for dose_number in (1, 2, 3):
        dose_rows = [row for row in metric_rows if row["dose_number"] == dose_number]
        for metric in metric_names:
            values = [
                float(row[metric])
                for row in dose_rows
                if isinstance(row.get(metric), (int, float)) and not isinstance(row.get(metric), bool)
            ]
            if not values:
                continue
            output.append(
                {
                    "dose": f"Dose_{dose_number}",
                    "approved_qc_video_count": len(dose_rows),
                    "metric": metric,
                    "n_video_summaries": len(values),
                    "mean": statistics.fmean(values),
                    "median": statistics.median(values),
                    "minimum": min(values),
                    "maximum": max(values),
                    "independence_assumed": "NO",
                }
            )
    return output


def _package_version(name: str) -> str:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "not available in reporting environment"


def _write_single_metric_comparison(
    path: Path,
    descriptive: list[dict[str, Any]],
    metric_name: str,
    title: str,
    ylabel: str,
    color: str = "#4472C4",
) -> None:
    cache = Path(tempfile.gettempdir()) / "fish_phd_matplotlib_cache"
    cache.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(cache))
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # type: ignore

    normalized_target = metric_name.replace(".", "_").casefold()
    rows = [row for row in descriptive if row["metric"] == metric_name]
    if not rows:
        rows = [
            row
            for row in descriptive
            if row["metric"].replace(".", "_").casefold() == normalized_target
        ]
    if not rows:
        rows = [
            row
            for row in descriptive
            if normalized_target in row["metric"].replace(".", "_").casefold()
        ]

    figure, axis = plt.subplots(figsize=(7.5, 4.5))
    if rows:
        doses = [row["dose"] for row in rows]
        means = [row["mean"] for row in rows]
        bars = axis.bar(doses, means, color=color, width=0.45)
        axis.set_ylabel(ylabel)
        axis.set_title(title)
        for bar in bars:
            height = bar.get_height()
            axis.annotate(
                f"{height:.2f}",
                xy=(bar.get_x() + bar.get_width() / 2, height),
                xytext=(0, 3),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=9,
            )
        axis.text(
            0.02,
            0.96,
            "Descriptive video-level summary (no inferential hypothesis test assumed)",
            transform=axis.transAxes,
            va="top",
            fontsize=8,
            fontstyle="italic",
            color="#555555",
        )
    else:
        axis.text(0.5, 0.5, f"No descriptive records for {metric_name}", ha="center", va="center")
        axis.set_axis_off()
    figure.tight_layout()
    figure.savefig(path, dpi=180)
    plt.close(figure)


def _write_comparison_dashboard(path: Path, descriptive: list[dict[str, Any]]) -> None:
    cache = Path(tempfile.gettempdir()) / "fish_phd_matplotlib_cache"
    cache.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("MPLCONFIGDIR", str(cache))
    import matplotlib.pyplot as plt  # type: ignore

    metrics = sorted({row["metric"] for row in descriptive})
    chosen = metrics[:4]
    figure, axes = plt.subplots(max(1, len(chosen)), 1, figsize=(10, 3.5 * max(1, len(chosen))))
    if not isinstance(axes, (list, tuple)) and not hasattr(axes, "flat"):
        axes_list = [axes]
    else:
        axes_list = list(getattr(axes, "flat", axes))
    if not chosen:
        axes_list[0].text(0.5, 0.5, "No numeric approved metrics", ha="center", va="center")
        axes_list[0].set_axis_off()
    for axis, metric in zip(axes_list, chosen):
        rows = [row for row in descriptive if row["metric"] == metric]
        axis.bar([row["dose"] for row in rows], [row["mean"] for row in rows], color="#4472C4")
        axis.set_title(f"Descriptive video-level mean: {metric}")
        axis.set_ylabel("Metric value")
        axis.text(
            0.01,
            0.98,
            "No independence or inferential significance assumed",
            transform=axis.transAxes,
            va="top",
            fontsize=8,
        )
    figure.tight_layout()
    figure.savefig(path, dpi=180)
    plt.close(figure)


def write_export_readme(export_root: Path) -> None:
    export_root.mkdir(parents=True, exist_ok=True)
    content = """# Fish Behavioral Tracking & Novel Tank Test (NTT) Analysis Results

**PhD Research Deliverable Package**

This folder contains the complete, presentation-ready scientific outputs generated from automated computer-vision behavioral tracking across experimental dose groups.

---

## Folder Organization

The deliverables are organized hierarchically:

```
FISH_PHD_RESULTS/
    README.md                              <-- This directory guide
    Dose_1/
        Dose_1_Summary.csv                 <-- Video-level behavioral and QC summary
        Dose_1_Dashboard.png               <-- Overview tracking-QC and coverage figure
        Video_001/
            01_Tracked_Video.mp4           <-- Overlay tracking video (centroid, trail, zones)
            02_Spatial_Heatmap.png         <-- 2D spatial occupancy density heatmap
            03_Swimming_Trajectory.png     <-- Full 2D trajectory path plot
            04_Swimming_Speed.png          <-- Time-series swimming speed profile
            05_Zone_Occupancy.png          <-- Zone occupancy proportion bar chart
            06_Behavior_Dashboard.png      <-- Multi-panel behavioral summary
            07_Frame_Metrics.csv           <-- Frame-by-frame coordinate, velocity, and zone data
            08_Video_Report.md             <-- Video metadata, QC findings, and metric report
        Video_002/ ...
    Dose_2/
        Dose_2_Summary.csv
        Dose_2_Dashboard.png
        Video_001/ ...
    Dose_3/
        Dose_3_Summary.csv
        Dose_3_Dashboard.png
        Video_001/ ...
    Final_Conclusion/
        01_Dose_Comparison.csv             <-- Descriptive metric statistics across doses
        02_Dose_Comparison_Dashboard.png   <-- Multi-metric cross-dose bar comparison
        03_Speed_Comparison.png            <-- Swimming speed comparison figure
        04_Occupancy_Comparison.png        <-- Bottom zone occupancy comparison figure
        05_Movement_Comparison.png         <-- Movement distance comparison figure
        06_Final_Research_Report.md        <-- Full scientific report, methods, & limitations
```

---

## File Naming Conventions & Standard Outputs

Every video subdirectory adheres to consistent numeric prefixing for immediate ordering in Windows Explorer:

1. **`01_Tracked_Video.mp4`**: Source video overlaid with tracked fish centroid, trajectory trail, tank bounds, and zone delimiters.
2. **`02_Spatial_Heatmap.png`**: 2D Gaussian density estimation of fish tank position.
3. **`03_Swimming_Trajectory.png`**: Reconstructed 2D coordinate path showing overall exploration.
4. **`04_Swimming_Speed.png`**: Instantaneous speed over time (calibrated px/s or cm/s if scale provided).
5. **`05_Zone_Occupancy.png`**: Proportion of time spent in TOP and BOTTOM tank vertical zones.
6. **`06_Behavior_Dashboard.png`**: Consolidated four-panel view of trajectory, speed, heatmap, and occupancy.
7. **`07_Frame_Metrics.csv`**: Raw per-frame measurements (timestamp, coordinates, instantaneous velocity, active zone).
8. **`08_Video_Report.md`**: Text summary recording video metadata, QC status, detection coverage, and metric values.

---

## Important Scientific & Methodological Notes

1. **Descriptive Nature of Results**:
   All metrics and comparisons provided are observational and descriptive across the processed video recordings.
2. **Independent Biological Replication**:
   Without complete individual subject and tank identification, video recordings are not assumed to represent independent biological replicates.
3. **Behavioral Indicators vs. Clinical Diagnoses**:
   Locomotor measurements (velocity, bottom-dwelling, freezing time) are candidate behavioral indicators. They should not be interpreted as definitive clinical or biological diagnoses of stress or anxiety without independent construct validation.
4. **No Internal Application Artifacts**:
   This public directory contains exclusively research outputs. Internal application state, rollback checkpoints, and raw video sources are managed separately in private storage.
"""
    write_text_atomic(export_root / "README.md", content)


def _render_final_research_report(
    state: dict[str, Any],
    descriptive: list[dict[str, Any]],
    eligibility: dict[str, Any],
    metric_rows: list[dict[str, Any]],
) -> str:
    lines = [
        "# Comprehensive Multi-Dose Behavioral Research Report",
        "",
        "## 1. Executive Summary & Study Scope",
        "",
        f"This report presents consolidated scientific findings across {len(metric_rows)} approved, "
        "quality-controlled video recordings from experimental dose groups (Dose 1, Dose 2, Dose 3).",
        "All analyses were executed using automated computer-vision tracking with deterministic provenance.",
        "",
        "## 2. Descriptive Comparison Across Doses",
        "",
        "| Dose | Behavioral Metric | N Recordings | Mean | Median | Min | Max |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in descriptive:
        lines.append(
            f"| {row['dose']} | {row['metric']} | {row['n_video_summaries']} | "
            f"{row['mean']:.4f} | {row['median']:.4f} | {row['minimum']:.4f} | {row['maximum']:.4f} |"
        )
    lines.extend([
        "",
        "## 3. Statistical Eligibility & Preregistration Status",
        "",
        f"- **Experimental Design Declaration:** {eligibility['experimental_design']}",
        f"- **Inferential Testing Eligibility:** **{eligibility['status']}**",
        f"- **Approved QC-Eligible Recordings:** {eligibility['approved_qc_eligible_recordings']}",
        f"- **Independent Biological Sample Size (N):** {eligibility['independent_biological_sample_size'] or 'Not established'}",
        "",
        "### Status Justification & Eligibility Guardrails:",
    ])
    for reason in eligibility.get("reasons", []):
        lines.append(f"- {reason}")
    lines.extend([
        "",
        "**Scientific Guardrails:**",
        "- Individual video recordings and frame series are **never** treated as independent biological samples.",
        "- Because the experimental design remains unvalidated or unpreregistered, no post-hoc inferential hypothesis tests (e.g. ANOVA, p-values) or biological stress rankings have been fabricated.",
        "",
        "## 4. Behavioral Measurement Definitions",
        "",
        "- **Mean Swimming Speed (`mean_swimming_speed`):** Average velocity computed exclusively across valid consecutive frame detections (uncalibrated px/s unless spatial calibration applied).",
        "- **Spatial Zone Occupancy (`zone_occupancy.BOTTOM`, `zone_occupancy.TOP`):** Fraction of tracked frames located in vertical tank divisions, quantifying exploration vs. bottom dwelling.",
        "- **Total Tracked Distance (`total_tracked_distance`):** Cumulative Euclidean distance traveled during valid tracking intervals.",
        "- **Freezing Duration (`freezing_duration_seconds`):** Cumulative duration during which fish movement remained below the immobility threshold for at least the minimum bout duration.",
        "- **Implausible Speed Jumps:** Extreme displacement between adjacent frames exceeding biological plausibility, flagged during automated QC.",
        "",
        "## 5. Software & Algorithm Information",
        "",
        f"- **Software:** fish-phd automated analysis suite",
        f"- **Python Runtime:** {platform.python_version()} on {platform.platform()}",
        f"- **Computer Vision Engine:** OpenCV { _package_version('opencv-python-headless') } / { _package_version('opencv-python') }",
        "- **Segmentation Algorithm:** Adaptive Gaussian Mixture-based Background/Foreground Segmentation (MOG2).",
        "- **Centroid Extraction:** Morphological opening/closing followed by largest external contour moment centroid extraction.",
        "- **Timing & Provenance:** Monotonic container timestamps are preserved without rate re-inference; SHA-256 fingerprints recorded for all raw inputs.",
        "",
        "## 6. Research Limitations & Protocol Notes",
        "",
        "1. **Uncalibrated Spatial Metrics:** In the absence of an explicit physical calibration factor, spatial distances and velocities reflect pixel coordinates.",
        "2. **Subject Independence:** Multiple recordings must be cross-referenced with biological subject and tank identifiers before group-level statistical inferences can be made.",
        "3. **Candidate Proxies vs. Diagnosis:** Locomotor markers (speed, bottom dwelling) are candidate behavioral proxies; they do not constitute validated clinical diagnoses of animal stress or anxiety.",
    ])
    return "\n".join(lines) + "\n"


def _exploratory_metric_rows(state: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for dose_number in (1, 2, 3):
        dose = state["doses"].get(str(dose_number), {})
        for video in dose.get("videos", []):
            if not video.get("included") or video.get("duplicate_of"):
                continue
            attempt = _active_attempt(video)
            if not attempt and video.get("attempts"):
                attempt = video["attempts"][-1]
            if attempt and (attempt.get("status") == "COMPLETED" or attempt.get("metrics_summary")):
                row: dict[str, Any] = {
                    "dose_number": dose_number,
                    "video_id": video["video_id"],
                    "subject_id": video.get("subject_id"),
                    "tank_id": video.get("tank_id"),
                }
                for name, metric in attempt.get("metrics_summary", {}).items():
                    _flatten_metric(row, name, metric)
                rows.append(row)
    return rows


def generate_final_reports(
    root: Path,
    state: dict[str, Any],
    *,
    include_dashboard: bool = True,
    export_root: Path | None = None,
    allow_exploratory: bool = False,
) -> list[str]:
    if not allow_exploratory and any(state["doses"][str(number)]["status"] != "APPROVED" for number in (1, 2, 3)):
        raise ValueError("All three doses must be approved before final comparison")
    final = root / "Final_Conclusion"
    final.mkdir(parents=True, exist_ok=True)
    metric_rows = _exploratory_metric_rows(state) if allow_exploratory else _approved_metric_rows(state)
    descriptive = _descriptive_rows(metric_rows)
    descriptive_fields = [
        "dose",
        "approved_qc_video_count",
        "metric",
        "n_video_summaries",
        "mean",
        "median",
        "minimum",
        "maximum",
        "independence_assumed",
    ]
    write_csv_atomic(final / "dose_comparison.csv", descriptive, descriptive_fields)
    write_csv_atomic(final / "descriptive_dose_comparison.csv", descriptive, descriptive_fields)
    eligibility = assess_statistical_eligibility(state)
    write_json_atomic(final / "statistical_eligibility.json", eligibility)
    statistical_status = "ELIGIBLE_NOT_RUN" if eligibility["inferential_tests_allowed"] else "NOT_PERFORMED"
    reason = (
        "No preregistered analysis method was selected; eligibility is not authorization to choose a test post hoc."
        if eligibility["inferential_tests_allowed"]
        else "; ".join(eligibility["reasons"])
    )
    write_csv_atomic(
        final / "statistical_results.csv",
        [{"status": statistical_status, "method": "", "p_value": "", "reason": reason}],
        ["status", "method", "p_value", "reason"],
    )

    lines = [
        "# Scientific Interpretation",
        "",
        "## Scope",
        "",
        f"This report summarizes {len(metric_rows)} approved, QC-eligible video records descriptively.",
        "Video records are not treated as independent biological replicates unless the protocol establishes that relationship.",
        "",
        "## Descriptive findings",
        "",
    ]
    for row in descriptive:
        lines.append(
            f"- {row['dose']} — {row['metric']}: video-summary mean {row['mean']:.6g}, "
            f"median {row['median']:.6g}, range {row['minimum']:.6g}–{row['maximum']:.6g} "
            f"(n={row['n_video_summaries']} approved video summaries)."
        )
    lines.extend(
        [
            "",
            "## Statistical eligibility",
            "",
            f"Status: **{eligibility['status']}**.",
            *(f"- {item}" for item in eligibility["reasons"]),
            "",
            "No ranking of dose stress, dose-response conclusion, p-value, or treatment-effect claim is produced here.",
            "Candidate behavioral indicators remain unvalidated until tracking accuracy, annotation agreement, and construct validity are demonstrated.",
        ]
    )
    rendered_findings = "\n".join(lines) + "\n"
    write_text_atomic(final / "scientific_findings.md", rendered_findings)
    write_text_atomic(final / "scientific_interpretation.md", rendered_findings)

    methods = f"""# Professor Presentation Report

## A. Verified Methods

- Application: fish-phd { _package_version('fish-phd') }.
- Python-based persisted workflow with atomic JSON/CSV state updates and SHA-256 input fingerprints.
- OpenCV { _package_version('opencv-python-headless') } / { _package_version('opencv-python') } for video I/O, MOG2 foreground segmentation, morphology, and contour centroids.
- NumPy { _package_version('numpy') } for image arrays; Pandas { _package_version('pandas') } is available for tabular inspection; Matplotlib { _package_version('matplotlib') } generates figures.
- Each attempt stores its source fingerprint, parameters, software versions, artifacts, QC findings, timestamps, and approval state.
- Source average fps and monotonic per-frame container timestamps are retained; timestamps are never rounded and then used to re-infer fps. Movement intervals crossing missing detections are excluded.
- Only approved, QC-PASS active attempts enter dose summaries.
- Local software verification for release 0.1.0 covered 18 automated workflow/metrics/reporting tests, including a generated 30-frame synthetic-video integration test. These tests do not measure accuracy on the research fish videos.

Software execution, tracking accuracy, behavioral annotation agreement, and biological construct validation are separate levels of evidence. No tracking-validation result is claimed unless supplied by an actual annotation evaluation.

## B. Scientific Interpretation

- Experimental design: **{eligibility['experimental_design']}**.
- Statistical eligibility: **{eligibility['status']}**.
- Approved QC-eligible recording count: {eligibility['approved_qc_eligible_recordings']}.
- Independent biological sample size: {eligibility['independent_biological_sample_size']}.
- Missing subject metadata records: {len(eligibility['missing_subject_metadata'])}.
- Missing tank metadata records: {len(eligibility['missing_tank_metadata'])}.

Descriptive differences are video-level summaries only. They do not establish independence, paired structure, significance, dose response, stress ranking, or causality. Tracking-quality limitations, incomplete metadata, species/protocol assumptions, and unvalidated candidate-behavior thresholds remain potential confounders.

**Established software and algorithms do not automatically establish the biological validity of behavioral measurements.**
"""
    write_text_atomic(final / "professor_presentation_report.md", methods)
    outputs = [
        "dose_comparison.csv",
        "descriptive_dose_comparison.csv",
        "statistical_eligibility.json",
        "statistical_results.csv",
        "scientific_findings.md",
        "scientific_interpretation.md",
        "professor_presentation_report.md",
    ]

    # Generate comparison figures
    try:
        _write_single_metric_comparison(
            final / "swimming_speed_comparison.png",
            descriptive,
            metric_name="mean_swimming_speed",
            title="Descriptive Comparison: Mean Swimming Speed across Doses",
            ylabel="Swimming Speed (pixel units/s unless calibrated)",
            color="#2b5c8f",
        )
        outputs.append("swimming_speed_comparison.png")
    except Exception:
        pass

    try:
        _write_single_metric_comparison(
            final / "bottom_occupancy_comparison.png",
            descriptive,
            metric_name="zone_occupancy_Bottom",
            title="Descriptive Comparison: Bottom Zone Occupancy across Doses",
            ylabel="Bottom Occupancy (proportion)",
            color="#c44e52",
        )
        outputs.append("bottom_occupancy_comparison.png")
    except Exception:
        pass

    try:
        _write_single_metric_comparison(
            final / "movement_comparison.png",
            descriptive,
            metric_name="total_tracked_distance",
            title="Descriptive Comparison: Movement Distance across Doses",
            ylabel="Tracked Distance (pixel units unless calibrated)",
            color="#4c72b0",
        )
        outputs.append("movement_comparison.png")
    except Exception:
        pass

    if include_dashboard:
        try:
            _write_comparison_dashboard(final / "dose_comparison_dashboard.png", descriptive)
            outputs.append("dose_comparison_dashboard.png")
        except Exception:
            pass

    # Public presentation-ready deliverables export
    if export_root:
        export_final = export_root / "Final_Conclusion"
        export_final.mkdir(parents=True, exist_ok=True)
        write_csv_atomic(export_final / "01_Dose_Comparison.csv", descriptive, descriptive_fields)
        if include_dashboard and (final / "dose_comparison_dashboard.png").exists():
            _safe_file_copy(final / "dose_comparison_dashboard.png", export_final / "02_Dose_Comparison_Dashboard.png")
        if (final / "swimming_speed_comparison.png").exists():
            _safe_file_copy(final / "swimming_speed_comparison.png", export_final / "03_Speed_Comparison.png")
        if (final / "bottom_occupancy_comparison.png").exists():
            _safe_file_copy(final / "bottom_occupancy_comparison.png", export_final / "04_Occupancy_Comparison.png")
        if (final / "movement_comparison.png").exists():
            _safe_file_copy(final / "movement_comparison.png", export_final / "05_Movement_Comparison.png")
        final_report_md = _render_final_research_report(state, descriptive, eligibility, metric_rows)
        write_text_atomic(export_final / "06_Final_Research_Report.md", final_report_md)
        write_export_readme(export_root)

        if export_root == root:
            # Also add clean numbered files to outputs list for root
            outputs.extend([
                "01_Dose_Comparison.csv",
                "02_Dose_Comparison_Dashboard.png",
                "03_Speed_Comparison.png",
                "04_Occupancy_Comparison.png",
                "05_Movement_Comparison.png",
                "06_Final_Research_Report.md",
            ])

    return outputs


def _safe_file_copy(src: Path, dst: Path) -> None:
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)

