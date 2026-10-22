from __future__ import annotations

from datetime import datetime, timezone
import copy
import platform
import shutil
import uuid
from pathlib import Path
from typing import Any, Protocol

from .discovery import discover_video_paths, fingerprint_file, read_video_metadata
from .models import ExperimentalDesign, WorkflowError
from .storage import read_json, write_json_atomic


SCHEMA_VERSION = 1
SOFTWARE_VERSION = "0.1.0"
VIDEO_METADATA_FIELDS = {
    "fish_id",
    "subject_id",
    "tank_id",
    "trial_id",
    "recording_timestamp",
    "treatment_session",
    "dose_exposure_sequence",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class VideoProcessor(Protocol):
    def process(
        self, input_path: Path, attempt_dir: Path, parameters: dict[str, Any]
    ) -> dict[str, Any]: ...


class FishPhDProject:
    """Persisted application facade for a sequential three-dose project."""

    def __init__(self, root: Path, state: dict[str, Any]) -> None:
        self.root = root.resolve()
        self._state = state

    @property
    def experimental_design(self) -> ExperimentalDesign:
        return ExperimentalDesign(self._state["experimental_design"])

    @classmethod
    def initialize(cls, root: Path) -> "FishPhDProject":
        resolved = root.resolve()
        state_path = resolved / "project_state.json"
        if state_path.exists():
            raise WorkflowError(f"Project already exists: {resolved}")
        state = {
            "schema_version": SCHEMA_VERSION,
            "experimental_design": ExperimentalDesign.UNKNOWN.value,
            "design_details": {
                "independent_unit": None,
                "aggregation_strategy": None,
            },
            "created_at": utc_now(),
            "updated_at": utc_now(),
            "doses": {
                str(number): {
                    "folder": None,
                    "status": "NOT_CONFIGURED",
                    "summary_status": "MISSING",
                    "videos": [],
                }
                for number in (1, 2, 3)
            },
            "final_comparison_status": "MISSING",
        }
        project = cls(resolved, state)
        project._save()
        (resolved / "run_history").mkdir(parents=True, exist_ok=True)
        for name, empty in (
            ("manifest.json", {"schema_version": SCHEMA_VERSION, "attempts": []}),
            ("approvals.json", {"events": []}),
            ("rollback_events.json", {"events": []}),
        ):
            write_json_atomic(resolved / "run_history" / name, empty)
        return project

    @classmethod
    def open(cls, root: Path) -> "FishPhDProject":
        resolved = root.resolve()
        state_path = resolved / "project_state.json"
        if not state_path.exists():
            raise WorkflowError(f"No project state found at: {resolved}")
        project = cls(resolved, read_json(state_path))
        if project._reconcile_completed_attempts():
            project._save()
        return project

    def configure_dose(self, dose_number: int, folder: Path) -> None:
        self._require_dose_number(dose_number)
        current = self._state["doses"][str(dose_number)]
        if current["status"] == "APPROVED":
            raise WorkflowError("Roll back dose approval before changing its source folder")
        for prior_number in range(dose_number - 1, 0, -1):
            prior = self._state["doses"][str(prior_number)]
            if prior["status"] != "APPROVED":
                raise WorkflowError(f"Dose {prior_number} must be approved first")
        source = folder.resolve()
        if not source.is_dir():
            raise WorkflowError(f"Dose folder does not exist: {source}")
        dose = self._state["doses"][str(dose_number)]
        dose["folder"] = str(source)
        dose["status"] = "CONFIGURED"
        dose["summary_status"] = "MISSING"
        self._state["updated_at"] = utc_now()
        self._save()

    def discover_dose(self, dose_number: int) -> list[dict[str, Any]]:
        self._require_dose_number(dose_number)
        dose = self._state["doses"][str(dose_number)]
        if dose["status"] == "APPROVED":
            raise WorkflowError("Roll back dose approval before rediscovering videos")
        if not dose["folder"]:
            raise WorkflowError(f"Dose {dose_number} is not configured")
        source = Path(dose["folder"])
        existing_by_path = {item["relative_path"]: item for item in dose["videos"]}
        next_number = max(
            (int(item["video_id"].split("_")[-1]) for item in dose["videos"]),
            default=0,
        )
        discovered: list[dict[str, Any]] = []
        fingerprint_owner: dict[str, str] = {}
        for other_number in (1, 2, 3):
            if other_number == dose_number:
                continue
            for other in self._state["doses"][str(other_number)].get("videos", []):
                if other.get("fingerprint_sha256") and not other.get("duplicate_of"):
                    fingerprint_owner.setdefault(
                        other["fingerprint_sha256"],
                        f"Dose_{other_number}/{other['video_id']}",
                    )
        seen_paths: set[str] = set()
        for path in discover_video_paths(source):
            relative = path.relative_to(source).as_posix()
            seen_paths.add(relative)
            fingerprint = fingerprint_file(path)
            prior = existing_by_path.get(relative)
            if prior is None:
                next_number += 1
                prior = {
                    "video_id": f"Video_{next_number:03d}",
                    "relative_path": relative,
                    "source_path": str(path.resolve()),
                    "fingerprint_sha256": fingerprint,
                    "included": True,
                    "exclusion_reason": None,
                    "duplicate_of": None,
                    "fish_id": None,
                    "subject_id": None,
                    "tank_id": None,
                    "trial_id": None,
                    "recording_timestamp": None,
                    "treatment_session": None,
                    "dose_exposure_sequence": None,
                    "metadata": read_video_metadata(path),
                    "attempts": [],
                    "active_run_id": None,
                    "approval_status": "PENDING",
                    "available": True,
                }
            else:
                prior["source_path"] = str(path.resolve())
                prior["fingerprint_sha256"] = fingerprint
                prior["metadata"] = read_video_metadata(path)
                prior["available"] = True
            duplicate_of = fingerprint_owner.get(fingerprint)
            prior["duplicate_of"] = duplicate_of
            if duplicate_of and not prior.get("exclusion_reason"):
                prior["included"] = False
                prior["exclusion_reason"] = f"Duplicate input of {duplicate_of}"
            else:
                fingerprint_owner[fingerprint] = f"Dose_{dose_number}/{prior['video_id']}"
            discovered.append(prior)
            output = self.root / f"Dose_{dose_number}" / prior["video_id"] / "attempts"
            output.mkdir(parents=True, exist_ok=True)
        for relative, prior in existing_by_path.items():
            if relative not in seen_paths:
                prior["available"] = False
                prior["metadata"] = {
                    "status": "MISSING",
                    "error": "Previously discovered source file is no longer present",
                }
                discovered.append(prior)
        dose["videos"] = sorted(discovered, key=lambda item: item["video_id"])
        dose["status"] = "DISCOVERED"
        dose["summary_status"] = "STALE"
        self._state["updated_at"] = utc_now()
        self._save()
        return [dict(item) for item in dose["videos"]]

    def get_video(self, dose_number: int, video_id: str) -> dict[str, Any]:
        return copy.deepcopy(self._video_record(dose_number, video_id))

    def status(self) -> dict[str, Any]:
        return copy.deepcopy(self._state)

    def list_incomplete_attempts(self) -> list[str]:
        return sorted(
            str(path.resolve())
            for path in self.root.glob("Dose_*/Video_*/attempts/.run_*.incomplete-*")
            if path.is_dir()
        )

    def statistical_eligibility(self) -> dict[str, Any]:
        from .reporting import assess_statistical_eligibility

        return assess_statistical_eligibility(self._state)

    def generate_final_reports(self, *, include_dashboard: bool = True) -> list[str]:
        from .reporting import generate_final_reports

        try:
            outputs = generate_final_reports(
                self.root, self._state, include_dashboard=include_dashboard
            )
        except ValueError as error:
            raise WorkflowError(str(error)) from error
        self._state["final_comparison_status"] = "FRESH"
        self._state["updated_at"] = utc_now()
        self._save()
        return outputs

    def set_experimental_design(
        self,
        design: ExperimentalDesign,
        *,
        independent_unit: str | None = None,
        aggregation_strategy: str | None = None,
    ) -> None:
        self._state["experimental_design"] = ExperimentalDesign(design).value
        self._state["design_details"] = {
            "independent_unit": independent_unit,
            "aggregation_strategy": aggregation_strategy,
        }
        self._state["final_comparison_status"] = "STALE"
        self._state["updated_at"] = utc_now()
        self._save()

    def update_video_metadata(
        self, dose_number: int, video_id: str, **metadata: Any
    ) -> None:
        unknown = set(metadata) - VIDEO_METADATA_FIELDS
        if unknown:
            raise WorkflowError(f"Unsupported video metadata fields: {sorted(unknown)}")
        video = self._video_record(dose_number, video_id)
        for field, value in metadata.items():
            video[field] = value if value != "" else None
        self._mark_dose_changed(dose_number)
        self._save()

    def set_video_included(
        self,
        dose_number: int,
        video_id: str,
        included: bool,
        *,
        reason: str | None = None,
    ) -> None:
        video = self._video_record(dose_number, video_id)
        if not included and not (reason and reason.strip()):
            raise WorkflowError("An exclusion reason is required")
        if included and video.get("duplicate_of"):
            raise WorkflowError("Duplicate inputs cannot be included as independent records")
        video["included"] = included
        video["exclusion_reason"] = None if included else reason.strip()
        self._mark_dose_changed(dose_number)
        self._save()

    def _mark_dose_changed(self, dose_number: int) -> None:
        dose = self._state["doses"][str(dose_number)]
        if dose["status"] == "APPROVED":
            dose["status"] = "REVIEW"
        dose["summary_status"] = "STALE"
        self._state["final_comparison_status"] = "STALE"
        self._state["updated_at"] = utc_now()

    def process_video(
        self,
        dose_number: int,
        video_id: str,
        processor: VideoProcessor,
        *,
        parameters: dict[str, Any],
    ) -> dict[str, Any]:
        video = self._video_record(dose_number, video_id)
        if not video["included"]:
            raise WorkflowError(f"{video_id} is excluded and cannot be processed")
        input_path = Path(video["source_path"])
        if not input_path.is_file():
            raise WorkflowError(f"Input video is missing: {input_path}")
        current_fingerprint = fingerprint_file(input_path)
        if current_fingerprint != video["fingerprint_sha256"]:
            raise WorkflowError("Input fingerprint changed since discovery; rediscover before processing")

        attempt_number = max(
            (int(item["run_id"].split("_")[-1]) for item in video["attempts"]),
            default=0,
        ) + 1
        run_id = f"run_{attempt_number:03d}"
        attempts_root = self.root / f"Dose_{dose_number}" / video_id / "attempts"
        final_dir = attempts_root / run_id
        if final_dir.exists():
            raise WorkflowError(f"Immutable attempt already exists: {final_dir}")
        stage_dir = attempts_root / f".{run_id}.incomplete-{uuid.uuid4().hex}"
        stage_dir.mkdir(parents=True, exist_ok=False)
        created_at = utc_now()
        base_record: dict[str, Any] = {
            "run_id": run_id,
            "attempt_uid": str(uuid.uuid4()),
            "dose_number": dose_number,
            "video_id": video_id,
            "input_path": str(input_path.resolve()),
            "input_fingerprint_sha256": current_fingerprint,
            "processing_parameters": copy.deepcopy(parameters),
            "software": {
                "fish_phd_version": SOFTWARE_VERSION,
                "python_version": platform.python_version(),
                "platform": platform.platform(),
            },
            "created_at": created_at,
            "approval_status": "PENDING",
        }
        try:
            result = processor.process(input_path, stage_dir, copy.deepcopy(parameters))
            after_fingerprint = fingerprint_file(input_path)
            if after_fingerprint != current_fingerprint:
                raise WorkflowError("Raw input changed during processing")
            artifact_names = [str(Path(name).as_posix()) for name in result.get("artifacts", [])]
            missing = [name for name in artifact_names if not (stage_dir / name).is_file()]
            if missing:
                raise WorkflowError(f"Processor did not create declared artifacts: {missing}")
            record = {
                **base_record,
                "software": {
                    **base_record["software"],
                    **result.get("software_versions", {}),
                },
                "status": "COMPLETED",
                "output_artifact_paths": [
                    str((final_dir / name).relative_to(self.root).as_posix())
                    for name in artifact_names
                ],
                "quality_control": result.get(
                    "quality_control", {"status": "REVIEW", "findings": ["QC not provided"]}
                ),
                "metrics_summary": result.get("metrics_summary", {}),
                "completed_at": utc_now(),
            }
            write_json_atomic(stage_dir / "attempt.json", record)
            stage_dir.replace(final_dir)
        except BaseException as error:
            failure = {
                **base_record,
                "status": "FAILED",
                "approval_status": "REJECTED",
                "output_artifact_paths": [],
                "quality_control": {"status": "FAIL", "findings": [str(error)]},
                "metrics_summary": {},
                "completed_at": utc_now(),
                "error": f"{type(error).__name__}: {error}",
            }
            try:
                write_json_atomic(stage_dir / "attempt.json", failure)
                stage_dir.replace(final_dir)
                video["attempts"].append(failure)
                self._append_history("manifest.json", "attempts", failure)
                self._save()
            except BaseException:
                shutil.rmtree(stage_dir, ignore_errors=True)
            raise

        video["attempts"].append(record)
        if video["active_run_id"] is None:
            video["approval_status"] = "PENDING"
        self._state["updated_at"] = utc_now()
        self._append_history("manifest.json", "attempts", record)
        self._save()
        return copy.deepcopy(record)

    def approve_attempt(self, dose_number: int, video_id: str, run_id: str) -> None:
        video = self._video_record(dose_number, video_id)
        attempt = self._attempt_record(video, run_id)
        if attempt["status"] != "COMPLETED":
            raise WorkflowError("Only completed attempts can be approved")
        if attempt.get("quality_control", {}).get("status") == "FAIL":
            raise WorkflowError("A QC-failed attempt cannot be approved")
        previous = video["active_run_id"]
        attempt["approval_status"] = "APPROVED"
        video["active_run_id"] = run_id
        video["approval_status"] = "APPROVED"
        self._write_active_result(dose_number, video, previous)
        self._invalidate_downstream(dose_number)
        event = {
            "timestamp": utc_now(),
            "action": "APPROVE_ATTEMPT",
            "dose_number": dose_number,
            "video_id": video_id,
            "run_id": run_id,
            "previous_active_run_id": previous,
        }
        self._append_history("approvals.json", "events", event)
        self._save()

    def reject_attempt(
        self, dose_number: int, video_id: str, run_id: str, reason: str
    ) -> None:
        if not reason.strip():
            raise WorkflowError("A rejection reason is required")
        video = self._video_record(dose_number, video_id)
        attempt = self._attempt_record(video, run_id)
        if video["active_run_id"] == run_id:
            raise WorkflowError("Restore another approved run before rejecting the active run")
        attempt["approval_status"] = "REJECTED"
        attempt["rejection_reason"] = reason.strip()
        event = {
            "timestamp": utc_now(),
            "action": "REJECT_ATTEMPT",
            "dose_number": dose_number,
            "video_id": video_id,
            "run_id": run_id,
            "reason": reason.strip(),
        }
        self._append_history("approvals.json", "events", event)
        self._state["updated_at"] = utc_now()
        self._save()

    def restore_attempt(self, dose_number: int, video_id: str, run_id: str) -> None:
        video = self._video_record(dose_number, video_id)
        attempt = self._attempt_record(video, run_id)
        if attempt.get("approval_status") != "APPROVED":
            raise WorkflowError("Only a previously approved attempt can be restored")
        previous = video["active_run_id"]
        if previous == run_id:
            return
        video["active_run_id"] = run_id
        video["approval_status"] = "APPROVED"
        self._write_active_result(dose_number, video, previous)
        self._invalidate_downstream(dose_number)
        self._append_history(
            "rollback_events.json",
            "events",
            {
                "timestamp": utc_now(),
                "action": "RESTORE_ATTEMPT",
                "dose_number": dose_number,
                "video_id": video_id,
                "from_run_id": previous,
                "to_run_id": run_id,
            },
        )
        self._save()

    def approve_dose(self, dose_number: int) -> None:
        self._require_dose_number(dose_number)
        dose = self._state["doses"][str(dose_number)]
        included = [
            video
            for video in dose["videos"]
            if video.get("included") and not video.get("duplicate_of")
        ]
        if not included:
            raise WorkflowError(f"Dose {dose_number} has no included unique videos")
        problems: list[str] = []
        for video in included:
            active = video.get("active_run_id")
            attempt = next(
                (item for item in video["attempts"] if item["run_id"] == active), None
            )
            if not attempt or attempt.get("approval_status") != "APPROVED":
                problems.append(f"{video['video_id']} has no approved active result")
            elif attempt.get("quality_control", {}).get("status") != "PASS":
                problems.append(f"{video['video_id']} is not QC-eligible")
        if problems:
            raise WorkflowError("Dose cannot be approved: " + "; ".join(problems))
        from .reporting import write_dose_reports

        write_dose_reports(self.root, self._state, dose_number)
        dose["status"] = "APPROVED"
        dose["summary_status"] = "FRESH"
        self._state["final_comparison_status"] = "STALE"
        event = {
            "timestamp": utc_now(),
            "action": "APPROVE_DOSE",
            "dose_number": dose_number,
            "approved_video_ids": [video["video_id"] for video in included],
        }
        self._append_history("approvals.json", "events", event)
        self._state["updated_at"] = utc_now()
        self._save()

    def rollback_dose_approval(self, dose_number: int, reason: str) -> None:
        self._require_dose_number(dose_number)
        if not reason.strip():
            raise WorkflowError("A rollback reason is required")
        dose = self._state["doses"][str(dose_number)]
        if dose["status"] != "APPROVED":
            raise WorkflowError(f"Dose {dose_number} is not approved")
        dose["status"] = "REVIEW"
        dose["summary_status"] = "STALE"
        self._state["final_comparison_status"] = "STALE"
        self._append_history(
            "rollback_events.json",
            "events",
            {
                "timestamp": utc_now(),
                "action": "ROLLBACK_DOSE_APPROVAL",
                "dose_number": dose_number,
                "reason": reason.strip(),
            },
        )
        self._state["updated_at"] = utc_now()
        self._save()

    def undo_active_selection(self, dose_number: int, video_id: str) -> None:
        video = self._video_record(dose_number, video_id)
        path = self.root / f"Dose_{dose_number}" / video_id / "active_result.json"
        if not path.exists():
            raise WorkflowError("There is no active-result selection to undo")
        active_payload = read_json(path)
        history = list(active_payload.get("selection_history", []))
        if not history:
            raise WorkflowError("There is no earlier active-result selection to undo")
        restored = history.pop()
        attempt = self._attempt_record(video, restored)
        if attempt.get("approval_status") != "APPROVED":
            raise WorkflowError("The prior selection is no longer approved")
        previous = video["active_run_id"]
        video["active_run_id"] = restored
        video["approval_status"] = "APPROVED"
        write_json_atomic(
            path,
            {
                "video_id": video_id,
                "active_run_id": restored,
                "selection_history": history,
                "updated_at": utc_now(),
            },
        )
        self._invalidate_downstream(dose_number)
        self._append_history(
            "rollback_events.json",
            "events",
            {
                "timestamp": utc_now(),
                "action": "UNDO_ACTIVE_SELECTION",
                "dose_number": dose_number,
                "video_id": video_id,
                "from_run_id": previous,
                "to_run_id": restored,
            },
        )
        self._save()

    def _write_active_result(
        self, dose_number: int, video: dict[str, Any], previous: str | None
    ) -> None:
        path = self.root / f"Dose_{dose_number}" / video["video_id"] / "active_result.json"
        history: list[str] = []
        if path.exists():
            history = read_json(path).get("selection_history", [])
        if previous and previous != video["active_run_id"]:
            history.append(previous)
        write_json_atomic(
            path,
            {
                "video_id": video["video_id"],
                "active_run_id": video["active_run_id"],
                "selection_history": history,
                "updated_at": utc_now(),
            },
        )

    def _invalidate_downstream(self, dose_number: int) -> None:
        dose = self._state["doses"][str(dose_number)]
        if dose["status"] == "APPROVED":
            dose["status"] = "REVIEW"
        dose["summary_status"] = "STALE"
        self._state["final_comparison_status"] = "STALE"
        self._state["updated_at"] = utc_now()

    @staticmethod
    def _attempt_record(video: dict[str, Any], run_id: str) -> dict[str, Any]:
        for attempt in video["attempts"]:
            if attempt["run_id"] == run_id:
                return attempt
        raise WorkflowError(f"Unknown attempt: {run_id}")

    def _append_history(self, filename: str, key: str, event: dict[str, Any]) -> None:
        path = self.root / "run_history" / filename
        payload = read_json(path)
        payload[key].append(copy.deepcopy(event))
        write_json_atomic(path, payload)

    def _reconcile_completed_attempts(self) -> bool:
        changed = False
        manifest_path = self.root / "run_history" / "manifest.json"
        manifest = read_json(manifest_path) if manifest_path.exists() else {
            "schema_version": SCHEMA_VERSION,
            "attempts": [],
        }
        manifest_keys = {
            (item.get("dose_number"), item.get("video_id"), item.get("run_id"))
            for item in manifest["attempts"]
        }
        for dose_number in (1, 2, 3):
            for video in self._state["doses"][str(dose_number)].get("videos", []):
                registered = {item["run_id"] for item in video.get("attempts", [])}
                attempts_root = self.root / f"Dose_{dose_number}" / video["video_id"] / "attempts"
                for attempt_file in sorted(attempts_root.glob("run_*/attempt.json")):
                    record = read_json(attempt_file)
                    run_id = record.get("run_id")
                    if (
                        not run_id
                        or record.get("dose_number") != dose_number
                        or record.get("video_id") != video["video_id"]
                    ):
                        continue
                    if run_id not in registered:
                        video.setdefault("attempts", []).append(record)
                        registered.add(run_id)
                        changed = True
                    key = (dose_number, video["video_id"], run_id)
                    if key not in manifest_keys:
                        manifest["attempts"].append(record)
                        manifest_keys.add(key)
                        changed = True
                video["attempts"].sort(key=lambda item: item["run_id"])
                active_path = self.root / f"Dose_{dose_number}" / video["video_id"] / "active_result.json"
                if active_path.exists():
                    active = read_json(active_path).get("active_run_id")
                    attempt = next(
                        (item for item in video["attempts"] if item["run_id"] == active), None
                    )
                    if attempt and video.get("active_run_id") != active:
                        video["active_run_id"] = active
                        video["approval_status"] = "APPROVED"
                        attempt["approval_status"] = "APPROVED"
                        changed = True
        if changed:
            write_json_atomic(manifest_path, manifest)
            self._state["updated_at"] = utc_now()
        return changed

    def _video_record(self, dose_number: int, video_id: str) -> dict[str, Any]:
        self._require_dose_number(dose_number)
        for video in self._state["doses"][str(dose_number)]["videos"]:
            if video["video_id"] == video_id:
                return video
        raise WorkflowError(f"Unknown video ID for Dose {dose_number}: {video_id}")

    @staticmethod
    def _require_dose_number(number: int) -> None:
        if number not in (1, 2, 3):
            raise WorkflowError("Dose number must be 1, 2, or 3")

    def _save(self) -> None:
        write_json_atomic(self.root / "project_state.json", self._state)
