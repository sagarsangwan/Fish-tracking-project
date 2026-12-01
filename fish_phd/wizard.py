from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Callable

from .models import WorkflowError
from .project import FishPhDProject
from .tracking import ANALYSIS_MODE_PRE_CROPPED, DEFAULT_PARAMETERS, OpenCVVideoProcessor


def run_wizard(
    project_path: Path,
    *,
    export_path: Path | None = None,
    input_func: Callable[[str], str] | None = None,
    output_func: Callable[[str], None] | None = None,
    processor_factory: Callable[[str], Any] | None = None,
    parameters: dict[str, Any] | None = None,
    include_final_dashboard: bool = True,
) -> int:
    """Run the automated multi-dose fish tracking workflow.

    The application is fully automated except for dose-folder selection and dose-level decisions.
    Zero biological metadata or calibration prompts are issued; missing metadata is stored as null.
    """
    _input = input_func or input
    _output = output_func or print
    _params = {"analysis_mode": ANALYSIS_MODE_PRE_CROPPED, **(parameters or {})}
    is_pre_cropped = _params.get("analysis_mode") == ANALYSIS_MODE_PRE_CROPPED

    project_path = Path(project_path).resolve()
    resolved_export = Path(export_path).resolve() if export_path else None

    # Auto-migration if legacy state exists in export folder or workspace
    workspace = project_path.parent if project_path.name == ".fish_phd_internal" else project_path
    legacy_state = (workspace / "FISH_PHD_RESULTS" / "project_state.json")
    if legacy_state.exists() and not (project_path / "project_state.json").exists():
        FishPhDProject.migrate_legacy_layout(workspace)
        _output("Migrated legacy internal project state to .fish_phd_internal")

    if (project_path / "project_state.json").exists():
        project = FishPhDProject.open(project_path, export_root=resolved_export)
        _output("Resumed active research project session.")
        if is_pre_cropped:
            stale_doses = project.mark_legacy_runs_stale(
                ANALYSIS_MODE_PRE_CROPPED, clear_dose_folders=True
            )
            if stale_doses:
                _output(
                    f"Marked legacy calibrated runs as stale for Dose(s): {', '.join(map(str, stale_doses))}."
                )
    else:
        project = FishPhDProject.initialize(project_path, export_root=resolved_export)
        _output("Initialized new research project session.")

    incomplete = project.list_incomplete_attempts()
    if incomplete:
        _output(f"Note: {len(incomplete)} interrupted background attempt(s) safely quarantined.")

    if processor_factory is None:
        def default_factory(video_id: str) -> OpenCVVideoProcessor:
            return OpenCVVideoProcessor(
                progress_callback=lambda current, total: _output(
                    f"  [{video_id}] progress: {current}/{total or '?'} frames"
                )
            )
        factory = default_factory
    else:
        factory = processor_factory

    for dose_number in (1, 2, 3):
        while True:
            state = project.status()
            dose = state["doses"][str(dose_number)]

            if dose["status"] == "APPROVED":
                _output(f"Dose {dose_number} is already approved.")
                break

            # 1. Folder selection if not configured
            if not dose.get("folder"):
                folder_prompt = (
                    f"Select cropped Dose {dose_number} folder: "
                    if is_pre_cropped
                    else f"Select Dose {dose_number} folder: "
                )
                while True:
                    folder_str = _input(folder_prompt).strip().strip('"').strip("'")
                    folder = Path(folder_str).resolve()
                    if folder.is_dir():
                        break
                    _output(f"Error: Directory not found: {folder}")
                project.configure_dose(dose_number, folder)
                project.discover_dose(dose_number, prefer_cropped=is_pre_cropped)

            # 2. Process all videos automatically if not already processed in a pending run
            dose = project.status()["doses"][str(dose_number)]
            if dose.get("pending_run_id") is None:
                _output(f"\nProcessing Dose {dose_number} videos sequentially...")
                batch = project.process_dose(
                    dose_number,
                    processor_factory=factory,
                    parameters=_params,
                )
            else:
                batch = project._dose_run_record(dose, dose["pending_run_id"])

            # 3. Exact required interaction checkpoint
            next_target = f"Dose {dose_number + 1}" if dose_number < 3 else "Final Conclusion"
            prompt_text = (
                f"\nDOSE {dose_number} COMPLETE\n\n"
                f"Videos processed: {batch['videos_processed']}\n"
                f"Successful: {batch['successful']}\n"
                f"Failed/QC flagged: {batch['failed_or_qc_flagged']}\n\n"
                f"[1] Proceed to {next_target}\n"
                "[2] Rollback / Reprocess\n"
                "[3] Save and Exit\n"
                "Choose: "
            )
            choice = _input(prompt_text).strip()

            if choice == "1":
                project.approve_dose_run(dose_number)
                _output(f"Dose {dose_number} approved and published to {project.export_root / f'Dose_{dose_number}'}.")
                break
            elif choice == "2":
                dose_state = project.status()["doses"][str(dose_number)]
                approved = [r for r in dose_state.get("runs", []) if r.get("status") == "APPROVED"]
                active = dose_state.get("active_run_id")
                candidates = [r for r in approved if r.get("run_id") != active]
                if candidates:
                    restored_run = project.rollback_dose_run(dose_number)
                    _output(f"Restored previous approved run {restored_run} for Dose {dose_number}.")
                    break
                else:
                    _output(f"Reprocessing Dose {dose_number} in a new version...")
                    batch = project.process_dose(
                        dose_number,
                        processor_factory=factory,
                        parameters=_params,
                    )
            elif choice == "3":
                _output("Session saved.")
                return 0
            else:
                _output("Invalid selection. Please choose 1, 2, or 3.")

    # All three doses complete -> automatically generate Final_Conclusion
    _output("\nAll three doses complete. Generating final conclusions...")
    reports = project.generate_final_reports(include_dashboard=include_final_dashboard)
    _output(f"\nFinal presentation-ready research deliverables published to: {project.export_root / 'Final_Conclusion'}")
    for name in reports:
        _output(f"  {name}")

    return 0
