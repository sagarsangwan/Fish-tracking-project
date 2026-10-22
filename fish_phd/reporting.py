from __future__ import annotations

from pathlib import Path
from typing import Any
import importlib.metadata
import statistics
import os
import tempfile

from .storage import write_csv_atomic, write_json_atomic, write_text_atomic
from .models import ExperimentalDesign


METADATA_FIELDS = (
    "subject_id",
    "fish_id",
    "tank_id",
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


def write_dose_reports(root: Path, state: dict[str, Any], dose_number: int) -> None:
    dose = state["doses"][str(dose_number)]
    rows: list[dict[str, Any]] = []
    for video, attempt in approved_qc_videos(dose):
        row: dict[str, Any] = {
            "dose": f"Dose_{dose_number}",
            "video_id": video["video_id"],
            "source_relative_path": video["relative_path"],
            "run_id": attempt["run_id"],
            "input_fingerprint_sha256": attempt["input_fingerprint_sha256"],
        }
        for field in METADATA_FIELDS:
            row[field] = video.get(field)
        for name, value in attempt.get("metrics_summary", {}).items():
            _flatten_metric(row, name, value)
        rows.append(row)
    base_fields = [
        "dose",
        "video_id",
        "source_relative_path",
        "run_id",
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
        "approved_qc_eligible_video_count": len(rows),
        "duplicate_video_count": sum(bool(video.get("duplicate_of")) for video in dose["videos"]),
        "excluded_video_count": sum(not video.get("included") for video in dose["videos"]),
        "missing_metadata": missing_metadata,
        "scientific_note": "Video counts are not biological sample sizes unless subject/tank independence is established.",
    }
    write_json_atomic(root / f"Dose_{dose_number}" / "dose_quality_report.json", report)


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


def generate_final_reports(
    root: Path, state: dict[str, Any], *, include_dashboard: bool = True
) -> list[str]:
    if any(state["doses"][str(number)]["status"] != "APPROVED" for number in (1, 2, 3)):
        raise ValueError("All three doses must be approved before final comparison")
    final = root / "Final_Conclusion"
    final.mkdir(parents=True, exist_ok=True)
    metric_rows = _approved_metric_rows(state)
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
    write_text_atomic(final / "scientific_interpretation.md", "\n".join(lines) + "\n")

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
        "descriptive_dose_comparison.csv",
        "statistical_eligibility.json",
        "statistical_results.csv",
        "scientific_interpretation.md",
        "professor_presentation_report.md",
    ]
    if include_dashboard:
        _write_comparison_dashboard(final / "dose_comparison_dashboard.png", descriptive)
        outputs.append("dose_comparison_dashboard.png")
    return outputs
