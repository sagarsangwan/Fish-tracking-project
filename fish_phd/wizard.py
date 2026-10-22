from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from .models import WorkflowError
from .project import FishPhDProject
from .tracking import DEFAULT_PARAMETERS, OpenCVVideoProcessor


def _answer(prompt: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default is not None else ""
    value = input(f"{prompt}{suffix}: ").strip()
    return value if value else (default or "")


def _yes(prompt: str, default: bool = False) -> bool:
    marker = "Y/n" if default else "y/N"
    value = input(f"{prompt} [{marker}]: ").strip().casefold()
    if not value:
        return default
    return value in {"y", "yes"}


def _show_videos(videos: list[dict[str, Any]]) -> None:
    print("\nDetected videos:")
    for index, video in enumerate(videos, 1):
        metadata = video.get("metadata", {})
        dimensions = (
            f"{metadata.get('width_px')}x{metadata.get('height_px')}"
            if metadata.get("status") == "OK"
            else metadata.get("status", "UNKNOWN")
        )
        print(
            f"  {index}. {video['video_id']} | {video['relative_path']} | {dimensions} | "
            f"fps={metadata.get('fps')} | frames={metadata.get('frame_count')} | "
            f"included={video['included']} | duplicate_of={video.get('duplicate_of')}"
        )


def _edit_metadata(project: FishPhDProject, dose: int, video: dict[str, Any]) -> None:
    if not _yes(f"Edit metadata for {video['video_id']}?", default=False):
        return
    values = {}
    for field, label in (
        ("subject_id", "Subject ID (unknown is allowed)"),
        ("fish_id", "Fish ID"),
        ("tank_id", "Tank ID"),
        ("trial_id", "Trial ID"),
        ("recording_timestamp", "Recording timestamp"),
        ("treatment_session", "Treatment session"),
        ("dose_exposure_sequence", "Dose exposure sequence"),
    ):
        values[field] = _answer(label, video.get(field) or "") or None
    project.update_video_metadata(dose, video["video_id"], **values)


def _processing_parameters() -> dict[str, Any]:
    print("\nDefault processing parameters:")
    print(json.dumps(DEFAULT_PARAMETERS, indent=2))
    print("ROI may be supplied as roi_polygon_px: [[x1,y1], ...].")
    text = _answer("JSON overrides or path to JSON file (blank keeps defaults)", "")
    if not text:
        return {}
    path = Path(text)
    payload = json.loads(path.read_text(encoding="utf-8") if path.is_file() else text)
    if not isinstance(payload, dict):
        raise WorkflowError("Parameter overrides must be a JSON object")
    return payload


def _open_artifacts(project: FishPhDProject, attempt: dict[str, Any]) -> None:
    previewable = [
        project.root / relative
        for relative in attempt.get("output_artifact_paths", [])
        if Path(relative).suffix.casefold() in {".mp4", ".png"}
    ]
    if not previewable:
        print("No previewable artifacts were recorded.")
        return
    for path in previewable:
        print(f"  {path}")
    if not _yes("Open these files with the operating system?", default=False):
        return
    for path in previewable:
        try:
            if sys.platform == "win32":
                os.startfile(path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError as error:
            print(f"Could not open {path}: {error}")


def _review_attempt(
    project: FishPhDProject, dose: int, video_id: str, attempt: dict[str, Any]
) -> str:
    print("\nQuality control:")
    print(json.dumps(attempt.get("quality_control", {}), indent=2))
    print("Artifacts:")
    for path in attempt.get("output_artifact_paths", []):
        print(f"  {project.root / path}")
    while True:
        print(
            "\n1 Approve result\n2 Preview video/figures\n3 Retry with parameters\n"
            "4 Restore previous accepted run\n5 Exclude video\n6 Save session and exit"
        )
        choice = _answer("Choose", "2")
        if choice == "1":
            project.approve_attempt(dose, video_id, attempt["run_id"])
            return "APPROVED"
        if choice == "2":
            _open_artifacts(project, attempt)
        elif choice == "3":
            reason = _answer("Reason for retry", "Parameter adjustment")
            project.reject_attempt(dose, video_id, attempt["run_id"], reason)
            return "RETRY"
        elif choice == "4":
            video = project.get_video(dose, video_id)
            approved = [
                item for item in video["attempts"] if item.get("approval_status") == "APPROVED"
            ]
            if not approved:
                print("No earlier approved runs are available.")
                continue
            for item in approved:
                print(f"  {item['run_id']}: {item['processing_parameters']}")
            run_id = _answer("Run ID to restore")
            project.restore_attempt(dose, video_id, run_id)
            return "RESTORED"
        elif choice == "5":
            reason = _answer("Exclusion reason")
            project.set_video_included(dose, video_id, False, reason=reason)
            return "EXCLUDED"
        elif choice == "6":
            return "EXIT"


def _process_video(project: FishPhDProject, dose: int, video_id: str) -> bool:
    while True:
        parameters = _processing_parameters()
        if not _yes(f"Process Dose {dose} {video_id} now?", default=False):
            return True
        processor = OpenCVVideoProcessor(
            progress_callback=lambda current, total: print(
                f"  progress: {current}/{total or '?'} frames", end="\r", flush=True
            )
        )
        try:
            attempt = project.process_video(
                dose, video_id, processor, parameters=parameters
            )
        except Exception as error:
            print(f"\nProcessing failed safely: {error}")
            if _yes("Retry this video?", default=False):
                continue
            return True
        print()
        action = _review_attempt(project, dose, video_id, attempt)
        if action == "RETRY":
            continue
        return action != "EXIT"


def _dose_review(project: FishPhDProject, dose: int) -> bool:
    while True:
        print(
            f"\nDose {dose} review:\n1 Approve dose\n2 Review videos\n"
            "3 Reprocess selected video\n4 Roll back approval\n5 Save and exit"
        )
        choice = _answer("Choose", "1")
        if choice == "1":
            try:
                project.approve_dose(dose)
                print(f"Dose {dose} approved; summary and QC report written.")
                return True
            except WorkflowError as error:
                print(error)
        elif choice == "2":
            _show_videos(project.status()["doses"][str(dose)]["videos"])
        elif choice == "3":
            video_id = _answer("Video ID")
            if not _process_video(project, dose, video_id):
                return False
        elif choice == "4":
            reason = _answer("Dose-approval rollback reason")
            try:
                project.rollback_dose_approval(dose, reason)
            except WorkflowError as error:
                print(error)
        elif choice == "5":
            return False


def run_wizard(project_path: Path) -> int:
    project_path = project_path.resolve()
    if (project_path / "project_state.json").exists():
        project = FishPhDProject.open(project_path)
        print(f"Resumed persisted project: {project_path}")
    else:
        project = FishPhDProject.initialize(project_path)
        print(f"Initialized project: {project_path}")
    incomplete = project.list_incomplete_attempts()
    if incomplete:
        print("Interrupted attempt directories detected; they were preserved and not rerun:")
        for item in incomplete:
            print(f"  {item}")

    for dose_number in (1, 2, 3):
        current = project.status()["doses"][str(dose_number)]
        if current["status"] == "APPROVED":
            print(f"Dose {dose_number} is already approved; continuing from persisted state.")
            continue
        if not current["folder"]:
            folder = Path(_answer(f"Select Dose {dose_number} folder")).resolve()
            project.configure_dose(dose_number, folder)
        videos = project.discover_dose(dose_number)
        _show_videos(videos)
        for video in videos:
            _edit_metadata(project, dose_number, video)
            if video.get("duplicate_of"):
                continue
            if video["included"] and _yes(f"Exclude {video['video_id']}?", default=False):
                reason = _answer("Exclusion reason")
                project.set_video_included(
                    dose_number, video["video_id"], False, reason=reason
                )
        for video in project.status()["doses"][str(dose_number)]["videos"]:
            if not video["included"] or video.get("duplicate_of"):
                continue
            if video.get("active_run_id"):
                print(f"{video['video_id']} already has active {video['active_run_id']}; not reprocessing.")
                continue
            if not _process_video(project, dose_number, video["video_id"]):
                print(f"Session saved at {project_path}")
                return 0
        if not _dose_review(project, dose_number):
            print(f"Session saved at {project_path}")
            return 0

    print("\nAll three doses are approved.")
    print(json.dumps(project.statistical_eligibility(), indent=2))
    if _yes("Generate final descriptive comparison and professor reports?", default=True):
        for name in project.generate_final_reports():
            print(f"  {project.root / 'Final_Conclusion' / name}")
    return 0
