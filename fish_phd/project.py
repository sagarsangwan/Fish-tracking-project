from __future__ import annotations

from datetime import datetime, timezone
import copy
import os
import platform
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable, Protocol

from .discovery import (
    discover_video_paths,
    fingerprint_file,
    read_video_metadata,
    select_preferred_video_paths,
)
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

    def __init__(self, root: Path, state: dict[str, Any], export_root: Path | None = None) -> None:
        self.root = root.resolve()
        self._state = state
        if export_root is not None:
            self.export_root = export_root.resolve()
            self._state["export_root"] = str(self.export_root)
        elif self._state.get("export_root"):
            self.export_root = Path(self._state["export_root"]).resolve()
        else:
            self.export_root = self.root

    @property
    def experimental_design(self) -> ExperimentalDesign:
        return ExperimentalDesign(self._state["experimental_design"])

    @classmethod
    def initialize(cls, root: Path, export_root: Path | None = None) -> "FishPhDProject":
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
            "export_root": str(export_root.resolve()) if export_root else None,
            "doses": {
                str(number): {
                    "folder": None,
                    "status": "NOT_CONFIGURED",
                    "summary_status": "MISSING",
                    "videos": [],
                    "runs": [],
                    "active_run_id": None,
                    "pending_run_id": None,
                }
                for number in (1, 2, 3)
            },
            "final_comparison_status": "MISSING",
        }
        project = cls(resolved, state, export_root=export_root)
        project._save()
        if export_root:
            from .reporting import write_export_readme

            write_export_readme(export_root)
        (resolved / "run_history").mkdir(parents=True, exist_ok=True)
        for name, empty in (
            ("manifest.json", {"schema_version": SCHEMA_VERSION, "attempts": []}),
            ("approvals.json", {"events": []}),
            ("rollback_events.json", {"events": []}),
        ):
            write_json_atomic(resolved / "run_history" / name, empty)
        return project

    @classmethod
    def open(cls, root: Path, export_root: Path | None = None) -> "FishPhDProject":
        resolved = root.resolve()
        state_path = resolved / "project_state.json"
        if not state_path.exists():
            raise WorkflowError(f"No project state found at: {resolved}")
        project = cls(resolved, read_json(state_path), export_root=export_root)
        project._normalize_state()
        if project._reconcile_completed_attempts():
            project._save()
        return project

    @classmethod
    def migrate_legacy_layout(
        cls,
        workspace_root: Path,
        legacy_dir_name: str = "FISH_PHD_RESULTS",
        internal_dir_name: str = ".fish_phd_internal",
    ) -> bool:
        """Safely migrate legacy FISH_PHD_RESULTS internal state to .fish_phd_internal.

        Preserves original state in a backup during migration, validates migration,
        and leaves FISH_PHD_RESULTS clean containing only presentation-ready deliverables.
        """
        workspace = workspace_root.resolve()
        legacy_path = workspace / legacy_dir_name
        internal_path = workspace / internal_dir_name

        legacy_state_file = legacy_path / "project_state.json"
        internal_state_file = internal_path / "project_state.json"

        # If legacy state does not exist:
        if not legacy_state_file.exists():
            if internal_state_file.exists():
                return True
            return False

        # 1. Read and validate current legacy state
        state = read_json(legacy_state_file)
        if not isinstance(state, dict) or "doses" not in state:
            raise WorkflowError(f"Invalid legacy state at {legacy_state_file}")

        # 2. Create safety backup
        backup_dir = workspace / ".migration_backup"
        if backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
        shutil.copytree(legacy_path, backup_dir)

        try:
            # 3. Ensure internal path exists
            internal_path.mkdir(parents=True, exist_ok=True)

            # 4. Copy/relocate internal state
            state["export_root"] = str(legacy_path)
            state["updated_at"] = utc_now()
            write_json_atomic(internal_state_file, state)

            if (legacy_path / "run_history").exists():
                dest_hist = internal_path / "run_history"
                if dest_hist.exists():
                    shutil.rmtree(dest_hist)
                shutil.copytree(legacy_path / "run_history", dest_hist)

            for dose_num in (1, 2, 3):
                legacy_dose = legacy_path / f"Dose_{dose_num}"
                if not legacy_dose.exists():
                    continue
                internal_dose = internal_path / f"Dose_{dose_num}"
                internal_dose.mkdir(parents=True, exist_ok=True)

                for fn in ("active_run.json", "dose_quality_report.json"):
                    src = legacy_dose / fn
                    if src.exists():
                        shutil.copy2(src, internal_dose / fn)

                if (legacy_dose / "versions").exists():
                    dest_versions = internal_dose / "versions"
                    if dest_versions.exists():
                        shutil.rmtree(dest_versions)
                    shutil.copytree(legacy_dose / "versions", dest_versions)

                for video_dir in legacy_dose.glob("Video_*"):
                    if not video_dir.is_dir():
                        continue
                    v_name = video_dir.name
                    internal_v = internal_dose / v_name
                    internal_v.mkdir(parents=True, exist_ok=True)

                    if (video_dir / "active_result.json").exists():
                        shutil.copy2(video_dir / "active_result.json", internal_v / "active_result.json")

                    if (video_dir / "attempts").exists():
                        dest_attempts = internal_v / "attempts"
                        if dest_attempts.exists():
                            shutil.rmtree(dest_attempts)
                        shutil.copytree(video_dir / "attempts", dest_attempts)

            # 5. Validate that project opens and operates from internal_path
            migrated_project = cls.open(internal_path, export_root=legacy_path)
            migrated_status = migrated_project.status()
            if len(migrated_status.get("doses", {})) != 3:
                raise WorkflowError("Migration validation failed: doses missing in status")

            # 6. Clean internal state from legacy_path
            if legacy_state_file.exists():
                legacy_state_file.unlink()
            if (legacy_path / "run_history").exists():
                shutil.rmtree(legacy_path / "run_history", ignore_errors=True)

            for dose_num in (1, 2, 3):
                legacy_dose = legacy_path / f"Dose_{dose_num}"
                if not legacy_dose.exists():
                    continue
                for fn in ("active_run.json", "dose_quality_report.json"):
                    f = legacy_dose / fn
                    if f.exists():
                        f.unlink()
                if (legacy_dose / "versions").exists():
                    shutil.rmtree(legacy_dose / "versions", ignore_errors=True)
                for video_dir in list(legacy_dose.glob("Video_*")):
                    if not video_dir.is_dir():
                        continue
                    if (video_dir / "active_result.json").exists():
                        (video_dir / "active_result.json").unlink()
                    if (video_dir / "attempts").exists():
                        shutil.rmtree(video_dir / "attempts", ignore_errors=True)
                    for internal_fn in ("metadata.json", "attempt.json", "run_metadata.json", "quality_report.json", "metrics.json"):
                        f = video_dir / internal_fn
                        if f.exists():
                            f.unlink()
                    # Remove empty video folder
                    if not any(video_dir.iterdir()):
                        shutil.rmtree(video_dir, ignore_errors=True)

            from .reporting import write_export_readme
            write_export_readme(legacy_path)

            # 7. Remove backup upon verified success
            shutil.rmtree(backup_dir, ignore_errors=True)
            return True

        except Exception as exc:
            # Restore from backup on failure
            if backup_dir.exists():
                shutil.rmtree(legacy_path, ignore_errors=True)
                shutil.copytree(backup_dir, legacy_path)
                shutil.rmtree(backup_dir, ignore_errors=True)
            raise WorkflowError(f"Migration failed and was rolled back: {exc}") from exc


    def configure_dose(
        self, dose_number: int, folder: Path, *, allow_exploratory: bool = False
    ) -> None:
        self._require_dose_number(dose_number)
        current = self._state["doses"][str(dose_number)]
        if current["status"] == "APPROVED" and not allow_exploratory:
            raise WorkflowError("Roll back dose approval before changing its source folder")
        if not allow_exploratory:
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

    def discover_dose(
        self, dose_number: int, *, prefer_cropped: bool = False
    ) -> list[dict[str, Any]]:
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
        known_legacy_fingerprints: set[str] = set()
        if prefer_cropped:
            for item in dose["videos"]:
                for attempt in item.get("attempts", []):
                    if self._is_legacy_calibrated_attempt(attempt):
                        fp = attempt.get("input_fingerprint_sha256") or item.get("fingerprint_sha256")
                        if fp:
                            known_legacy_fingerprints.add(str(fp))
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
        candidate_paths = (
            select_preferred_video_paths(
                source,
                prefer_cropped=True,
                known_legacy_fingerprints=known_legacy_fingerprints,
            )
            if prefer_cropped
            else discover_video_paths(source)
        )
        if prefer_cropped and known_legacy_fingerprints and candidate_paths:
            candidate_fps = [(p, fingerprint_file(p)) for p in candidate_paths]
            if all(fp in known_legacy_fingerprints for _, fp in candidate_fps):
                names = ", ".join(p.name for p, _ in candidate_fps)
                raise WorkflowError(
                    f"Dose {dose_number} folder '{source}' contains only uncropped legacy recordings "
                    f"matching prior full-frame calibration inputs ({names}). Provide the cropped videos first."
                )
        candidate_relatives = {path.relative_to(source).as_posix() for path in candidate_paths}
        reusable_legacy_slots: list[dict[str, Any]] = []
        if prefer_cropped:
            reusable_legacy_slots = [
                item
                for item in sorted(dose["videos"], key=lambda v: v["video_id"])
                if item["relative_path"] not in candidate_relatives
                and (
                    not item.get("attempts")
                    or all(self._is_legacy_calibrated_attempt(att) for att in item["attempts"])
                )
            ]
        reused_video_ids: set[str] = set()
        for path in candidate_paths:
            relative = path.relative_to(source).as_posix()
            seen_paths.add(relative)
            fingerprint = fingerprint_file(path)
            prior = existing_by_path.get(relative)
            if prior is None and reusable_legacy_slots:
                prior = reusable_legacy_slots.pop(0)
                reused_video_ids.add(prior["video_id"])
                prior["relative_path"] = relative
                prior["source_path"] = str(path.resolve())
                prior["fingerprint_sha256"] = fingerprint
                prior["included"] = True
                prior["exclusion_reason"] = None
                prior["duplicate_of"] = None
                prior["metadata"] = read_video_metadata(path)
                prior["active_run_id"] = None
                prior["approval_status"] = "PENDING"
                prior["available"] = True
            elif prior is None:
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
            if relative not in seen_paths and prior["video_id"] not in reused_video_ids:
                prior["available"] = False
                if prefer_cropped:
                    prior["included"] = False
                    prior["exclusion_reason"] = "Superseded by cropped video input"
                prior["metadata"] = {
                    "status": "MISSING",
                    "error": "Previously discovered source file is no longer present in active input set",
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

    def generate_final_reports(
        self, *, include_dashboard: bool = True, allow_exploratory: bool = False
    ) -> list[str]:
        from .reporting import generate_final_reports

        try:
            outputs = generate_final_reports(
                self.root,
                self._state,
                include_dashboard=include_dashboard,
                export_root=self.export_root,
                allow_exploratory=allow_exploratory,
            )
        except ValueError as error:
            raise WorkflowError(str(error)) from error
        self._state["final_comparison_status"] = "FRESH"
        self._state["updated_at"] = utc_now()
        self._save()
        if self.export_root:
            stale_notice = self.export_root / "STALE_NOTICE.md"
            stale_notice.unlink(missing_ok=True)
        return outputs

    @staticmethod
    def _is_legacy_calibrated_attempt(attempt: dict[str, Any]) -> bool:
        params = attempt.get("processing_parameters") or {}
        mode = params.get("analysis_mode")
        if mode == "PRE_CROPPED_VIDEO":
            return False
        if mode in {"LEGACY_CALIBRATED", "CALIBRATED"}:
            return True
        if params.get("roi_polygon_px") is not None or params.get("dividing_line_px") is not None:
            return True
        cal_status = str(params.get("calibration_status") or "")
        return bool(cal_status and cal_status != "BYPASSED_PRE_CROPPED_VIDEO")

    @classmethod
    def _is_legacy_calibrated_run(cls, dose: dict[str, Any], run_record: dict[str, Any]) -> bool:
        params = run_record.get("processing_parameters") or {}
        if params.get("analysis_mode") == "PRE_CROPPED_VIDEO":
            return False
        if params.get("type") == "per_video_calibrated_geometry":
            return True
        if params.get("roi_polygon_px") is not None or params.get("dividing_line_px") is not None:
            return True
        for item in run_record.get("video_results", []):
            vid_id = item.get("video_id")
            att_id = item.get("attempt_run_id")
            video = next((v for v in dose.get("videos", []) if v.get("video_id") == vid_id), None)
            if not video:
                continue
            attempt = next((a for a in video.get("attempts", []) if a.get("run_id") == att_id), None)
            if attempt and cls._is_legacy_calibrated_attempt(attempt):
                return True
        return False

    def mark_legacy_runs_stale(
        self,
        target_mode: str = "PRE_CROPPED_VIDEO",
        *,
        clear_dose_folders: bool = False,
    ) -> list[int]:
        """Mark older calibrated dose runs/summaries stale without overwriting history."""
        if target_mode != "PRE_CROPPED_VIDEO":
            return []
        marked_doses: list[int] = []
        for dose_number in (1, 2, 3):
            dose = self._state["doses"][str(dose_number)]
            active_id = dose.get("active_run_id")
            pending_id = dose.get("pending_run_id")
            active_run = next((r for r in dose.get("runs", []) if r.get("run_id") == active_id), None)
            pending_run = next((r for r in dose.get("runs", []) if r.get("run_id") == pending_id), None)

            legacy_active = active_run is not None and self._is_legacy_calibrated_run(dose, active_run)
            legacy_pending = pending_run is not None and self._is_legacy_calibrated_run(dose, pending_run)
            if not (legacy_active or legacy_pending):
                continue

            already_marked = (
                dose.get("summary_status") == "STALE"
                and dose.get("status") != "APPROVED"
                and (not legacy_active or active_run.get("stale") is True)
                and (not legacy_pending or pending_run.get("stale") is True)
                and (not clear_dose_folders or dose.get("folder") is None)
            )
            if already_marked:
                continue

            for run in dose.get("runs", []):
                if self._is_legacy_calibrated_run(dose, run):
                    run["stale"] = True
                    run["stale_reason"] = f"Legacy calibration superseded by {target_mode} mode"

            if dose.get("status") == "APPROVED":
                dose["status"] = "REVIEW"
            dose["summary_status"] = "STALE"
            dose["stale_reason"] = f"Legacy calibration superseded by {target_mode} mode"
            if legacy_pending:
                dose["pending_run_id"] = None
            if clear_dose_folders and dose.get("folder"):
                dose["legacy_folder"] = dose["folder"]
                dose["folder"] = None
            marked_doses.append(dose_number)

        if marked_doses:
            self._state["final_comparison_status"] = "STALE"
            self._state["updated_at"] = utc_now()
            self._append_history(
                "approvals.json",
                "events",
                {
                    "timestamp": utc_now(),
                    "action": "MARK_LEGACY_CALIBRATED_RUNS_STALE",
                    "target_mode": target_mode,
                    "doses": marked_doses,
                },
            )
            self._save()
            if self.export_root:
                from .storage import write_text_atomic

                notice = (
                    "# Legacy Calibration Outputs Marked Stale\n\n"
                    "Previous outputs in `FISH_PHD_RESULTS/` were generated with legacy full-frame tank calibration.\n"
                    f"Affected doses: {', '.join(f'Dose_{d}' for d in marked_doses)}.\n\n"
                    "Historical attempts remain preserved in `.fish_phd_internal/` for rollback.\n"
                    "New `PRE_CROPPED_VIDEO` processing runs will create fresh attempts and update deliverables.\n"
                )
                write_text_atomic(self.export_root / "STALE_NOTICE.md", notice)
        return marked_doses

    def archive_legacy_public_results(
        self,
        *,
        reason: str = "Legacy automatic calibration and full-frame outputs archived before PRE_CROPPED_VIDEO workflow",
        preserve_names: tuple[str, ...] = ("README.md",),
    ) -> dict[str, Any]:
        """Safely archive obsolete public outputs into .fish_phd_internal/archives and verify before clearing."""
        if not self.export_root or not self.export_root.exists():
            return {"archived_count": 0, "archive_dir": None, "manifest_path": None}

        entries = [
            entry
            for entry in sorted(self.export_root.iterdir(), key=lambda p: p.name.casefold())
            if entry.name not in preserve_names
        ]
        if not entries:
            return {"archived_count": 0, "archive_dir": None, "manifest_path": None}

        timestamp_slug = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        archive_dir = self.root / "archives" / f"legacy_public_results_{timestamp_slug}_{uuid.uuid4().hex[:8]}"
        archive_dir.mkdir(parents=True, exist_ok=False)

        archived_files: list[dict[str, Any]] = []
        for entry in entries:
            dest = archive_dir / entry.name
            if entry.is_dir():
                shutil.copytree(entry, dest)
                for src_file in sorted(entry.rglob("*")):
                    if src_file.is_file():
                        rel = src_file.relative_to(self.export_root).as_posix()
                        dst_file = archive_dir / rel
                        archived_files.append(
                            {
                                "original_path": str(src_file.resolve()),
                                "archive_path": str(dst_file.resolve()),
                                "relative_path": rel,
                                "size_bytes": src_file.stat().st_size,
                                "sha256": fingerprint_file(src_file),
                            }
                        )
            elif entry.is_file():
                shutil.copy2(entry, dest)
                rel = entry.relative_to(self.export_root).as_posix()
                archived_files.append(
                    {
                        "original_path": str(entry.resolve()),
                        "archive_path": str(dest.resolve()),
                        "relative_path": rel,
                        "size_bytes": entry.stat().st_size,
                        "sha256": fingerprint_file(entry),
                    }
                )

        # Verify completeness and integrity of every archived file BEFORE deleting anything
        for item in archived_files:
            dst = Path(item["archive_path"])
            if not dst.is_file():
                raise WorkflowError(f"Archive verification failed: missing file {dst}")
            if dst.stat().st_size != item["size_bytes"]:
                raise WorkflowError(f"Archive verification failed: size mismatch for {dst}")
            if fingerprint_file(dst) != item["sha256"]:
                raise WorkflowError(f"Archive verification failed: checksum mismatch for {dst}")

        manifest = {
            "archived_at_utc": utc_now(),
            "reason": reason,
            "export_root": str(self.export_root.resolve()),
            "archive_dir": str(archive_dir.resolve()),
            "preserved_root_files": list(preserve_names),
            "file_count": len(archived_files),
            "files": archived_files,
        }
        manifest_path = archive_dir / "archive_manifest.json"
        write_json_atomic(manifest_path, manifest)
        if not manifest_path.is_file():
            raise WorkflowError("Archive verification failed: manifest could not be written")

        # Only after archive verification passes, remove obsolete entries from public export_root
        for entry in entries:
            if entry.is_dir():
                shutil.rmtree(entry)
            elif entry.is_file():
                entry.unlink()

        self._append_history(
            "approvals.json",
            "events",
            {
                "timestamp": utc_now(),
                "action": "ARCHIVE_LEGACY_PUBLIC_RESULTS",
                "archive_dir": str(archive_dir.resolve()),
                "file_count": len(archived_files),
                "reason": reason,
            },
        )
        return {
            "archived_count": len(archived_files),
            "archive_dir": str(archive_dir.resolve()),
            "manifest_path": str(manifest_path.resolve()),
        }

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
            metadata = {
                "original_filename": input_path.name,
                "original_absolute_path": str(input_path.resolve()),
                "file_checksum_sha256": current_fingerprint,
                "dose_folder": self._state["doses"][str(dose_number)]["folder"],
                "dose_number": dose_number,
                "video_id": video_id,
                "analysis_mode": parameters.get("analysis_mode"),
                "subject_id": video.get("subject_id"),
                "fish_id": video.get("fish_id"),
                "tank_id": video.get("tank_id"),
                "dose_concentration": video.get("dose_concentration"),
                "experimental_design": self._state["experimental_design"],
                "extracted_video_metadata": copy.deepcopy(video.get("metadata", {})),
                "processing_date_time_utc": utc_now(),
                "software": copy.deepcopy(base_record["software"]),
                "algorithm_version": SOFTWARE_VERSION,
                "processing_parameters": copy.deepcopy(parameters),
            }
            write_json_atomic(stage_dir / "metadata.json", metadata)
            if "metadata.json" not in artifact_names:
                artifact_names.append("metadata.json")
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
        if self.export_root and record.get("status") == "COMPLETED":
            self._export_clean_video_deliverables(dose_number, video, record)
        return copy.deepcopy(record)

    def process_dose(
        self,
        dose_number: int,
        *,
        processor_factory: Callable[[str], VideoProcessor],
        parameters: dict[str, Any] | Callable[[str], dict[str, Any]],
    ) -> dict[str, Any]:
        """Process every eligible video sequentially into a new immutable dose run."""
        self._require_dose_number(dose_number)
        dose = self._state["doses"][str(dose_number)]
        if not dose.get("folder"):
            raise WorkflowError(f"Dose {dose_number} is not configured")
        eligible = [
            video
            for video in dose.get("videos", [])
            if video.get("included") and not video.get("duplicate_of") and video.get("available", True)
        ]
        if not eligible:
            raise WorkflowError(f"Dose {dose_number} has no processable unique videos")
        next_number = max(
            (int(item["run_id"].split("_")[-1]) for item in dose.get("runs", [])),
            default=0,
        ) + 1
        dose_run_id = f"run_{next_number:03d}"
        version_dir = self.root / f"Dose_{dose_number}" / "versions" / dose_run_id
        version_dir.mkdir(parents=True, exist_ok=False)
        results: list[dict[str, Any]] = []
        for video in eligible:
            try:
                vid_params = parameters(video["video_id"]) if callable(parameters) else parameters
                attempt = self.process_video(
                    dose_number,
                    video["video_id"],
                    processor_factory(video["video_id"]),
                    parameters=vid_params,
                )
                qc_status = attempt.get("quality_control", {}).get("status", "REVIEW")
                results.append(
                    {
                        "video_id": video["video_id"],
                        "relative_path": video["relative_path"],
                        "attempt_run_id": attempt["run_id"],
                        "processing_status": "COMPLETED",
                        "qc_status": qc_status,
                        "error": None,
                    }
                )
            except Exception as error:
                refreshed = self._video_record(dose_number, video["video_id"])
                latest = refreshed.get("attempts", [])[-1] if refreshed.get("attempts") else {}
                results.append(
                    {
                        "video_id": video["video_id"],
                        "relative_path": video["relative_path"],
                        "attempt_run_id": latest.get("run_id"),
                        "processing_status": "FAILED",
                        "qc_status": "FAIL",
                        "error": f"{type(error).__name__}: {error}",
                    }
                )
        successful = sum(
            item["processing_status"] == "COMPLETED" and item["qc_status"] == "PASS"
            for item in results
        )
        batch = {
            "run_id": dose_run_id,
            "dose_number": dose_number,
            "status": "PENDING_APPROVAL",
            "created_at": utc_now(),
            "processing_parameters": (
                copy.deepcopy(parameters)
                if not callable(parameters)
                else {"type": "per_video_parameters"}
            ),
            "videos_processed": len(results),
            "successful": successful,
            "failed_or_qc_flagged": len(results) - successful,
            "video_results": results,
        }
        write_json_atomic(version_dir / "batch_result.json", batch)
        dose.setdefault("runs", []).append(batch)
        dose["pending_run_id"] = dose_run_id
        dose["status"] = "PROCESSED"
        dose["summary_status"] = "FRESH"
        self._state["final_comparison_status"] = "STALE"
        self._state["updated_at"] = utc_now()
        self._save()
        if self.export_root:
            from .reporting import write_dose_reports
            write_dose_reports(self.root, self._state, dose_number, export_root=self.export_root)
        return copy.deepcopy(batch)

    def approve_dose_run(
        self, dose_number: int, *, allow_exploratory: bool = False
    ) -> dict[str, Any]:
        """Approve results from the pending dose run and retain all flagged failures."""
        self._require_dose_number(dose_number)
        dose = self._state["doses"][str(dose_number)]
        pending = dose.get("pending_run_id")
        if not pending:
            raise WorkflowError(f"Dose {dose_number} has no processed run awaiting approval")
        batch = self._dose_run_record(dose, pending)
        approved_ids: list[str] = []
        for item in batch["video_results"]:
            if item["processing_status"] != "COMPLETED":
                continue
            if not allow_exploratory and item["qc_status"] != "PASS":
                continue
            self.approve_attempt(
                dose_number, item["video_id"], item["attempt_run_id"]
            )
            approved_ids.append(item["video_id"])
            self._publish_active_artifacts(dose_number, item["video_id"])

        from .reporting import write_dose_reports

        dose = self._state["doses"][str(dose_number)]
        write_dose_reports(self.root, self._state, dose_number, export_root=self.export_root)
        previous = dose.get("active_run_id")
        batch["status"] = "APPROVED"
        batch["approved_at"] = utc_now()
        batch["approved_video_ids"] = approved_ids
        write_json_atomic(
            self.root / f"Dose_{dose_number}" / "versions" / pending / "batch_result.json",
            batch,
        )
        history: list[str] = []
        active_path = self.root / f"Dose_{dose_number}" / "active_run.json"
        if active_path.exists():
            history = list(read_json(active_path).get("selection_history", []))
        if previous and previous != pending:
            history.append(previous)
        write_json_atomic(
            active_path,
            {
                "dose_number": dose_number,
                "active_run_id": pending,
                "selection_history": history,
                "updated_at": utc_now(),
            },
        )
        dose["active_run_id"] = pending
        dose["pending_run_id"] = None
        dose["status"] = "APPROVED"
        dose["summary_status"] = "FRESH"
        self._state["final_comparison_status"] = "STALE"
        self._append_history(
            "approvals.json",
            "events",
            {
                "timestamp": utc_now(),
                "action": "APPROVE_DOSE_RUN",
                "dose_number": dose_number,
                "run_id": pending,
                "approved_video_ids": approved_ids,
                "flagged_video_count": batch["failed_or_qc_flagged"],
            },
        )
        self._state["updated_at"] = utc_now()
        self._save()
        return copy.deepcopy(batch)

    def rollback_dose_run(self, dose_number: int) -> str:
        """Restore the dose version approved immediately before the active version."""
        self._require_dose_number(dose_number)
        dose = self._state["doses"][str(dose_number)]
        active = dose.get("active_run_id")
        approved = [item for item in dose.get("runs", []) if item.get("status") == "APPROVED"]
        candidates = [item for item in approved if item["run_id"] != active]
        if not candidates:
            raise WorkflowError("No earlier approved dose version is available for rollback")
        target = candidates[-1]
        approved_set = set(target.get("approved_video_ids", []))
        for item in target["video_results"]:
            if item["processing_status"] == "COMPLETED" and (
                item["qc_status"] == "PASS" or item["video_id"] in approved_set
            ):
                self.restore_attempt(
                    dose_number, item["video_id"], item["attempt_run_id"]
                )
                self._publish_active_artifacts(dose_number, item["video_id"])
        dose = self._state["doses"][str(dose_number)]
        previous = dose.get("active_run_id")
        dose["active_run_id"] = target["run_id"]
        dose["pending_run_id"] = None
        dose["status"] = "APPROVED"
        dose["summary_status"] = "FRESH"
        self._state["final_comparison_status"] = "STALE"
        write_json_atomic(
            self.root / f"Dose_{dose_number}" / "active_run.json",
            {
                "dose_number": dose_number,
                "active_run_id": target["run_id"],
                "selection_history": [previous] if previous else [],
                "updated_at": utc_now(),
            },
        )
        from .reporting import write_dose_reports

        write_dose_reports(self.root, self._state, dose_number, export_root=self.export_root)
        if self.export_root and (self.export_root / "Final_Conclusion").exists():
            shutil.rmtree(self.export_root / "Final_Conclusion", ignore_errors=True)
        self._append_history(
            "rollback_events.json",
            "events",
            {
                "timestamp": utc_now(),
                "action": "ROLLBACK_DOSE_RUN",
                "dose_number": dose_number,
                "from_run_id": previous,
                "to_run_id": target["run_id"],
            },
        )
        self._state["updated_at"] = utc_now()
        self._save()
        return target["run_id"]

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

        write_dose_reports(self.root, self._state, dose_number, export_root=self.export_root)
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
        if self.export_root and (self.export_root / "Final_Conclusion").exists():
            shutil.rmtree(self.export_root / "Final_Conclusion", ignore_errors=True)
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

    def _publish_active_artifacts(self, dose_number: int, video_id: str) -> None:
        """Expose the active immutable attempt through the simple Video_NNN layout and public deliverables."""
        video = self._video_record(dose_number, video_id)
        attempt = self._attempt_record(video, video["active_run_id"])
        video_dir = self.root / f"Dose_{dose_number}" / video_id
        video_dir.mkdir(parents=True, exist_ok=True)
        for relative in attempt.get("output_artifact_paths", []):
            source = self.root / relative
            destination = video_dir / Path(relative).name
            if destination.exists():
                destination.unlink()
            try:
                os.link(source, destination)
            except OSError:
                shutil.copy2(source, destination)
        if self.export_root:
            from .reporting import write_export_readme

            write_export_readme(self.export_root)
            self._export_clean_video_deliverables(dose_number, video, attempt)

    def _export_clean_video_deliverables(
        self, dose_number: int, video: dict[str, Any], attempt: dict[str, Any]
    ) -> None:
        video_id = video["video_id"]
        export_dose_dir = self.export_root / f"Dose_{dose_number}"
        export_video_dir = export_dose_dir / video_id
        export_video_dir.mkdir(parents=True, exist_ok=True)

        run_dir = self.root / f"Dose_{dose_number}" / video_id / "attempts" / attempt["run_id"]

        file_mapping = [
            (("tracked_video.mp4", "tracked_output.mp4"), "01_Tracked_Video.mp4"),
            (("spatial_heatmap.png",), "02_Spatial_Heatmap.png"),
            (("trajectory.png",), "03_Swimming_Trajectory.png"),
            (("velocity_plot.png",), "04_Swimming_Speed.png"),
            (("zone_occupancy.png",), "05_Zone_Occupancy.png"),
            (("behavior_dashboard.png",), "06_Behavior_Dashboard.png"),
            (("frame_metrics.csv", "trajectory.csv"), "07_Frame_Metrics.csv"),
            (("behavior_over_time.png",), "10_Behavior_Over_Time.png"),
            (("zone_occupancy_timeline.png",), "11_Zone_Occupancy_Timeline.png"),
            (("freezing_events_timeline.png",), "12_Freezing_Events_Timeline.png"),
            (("first_zone_entry.png",), "13_First_Zone_Entry.png"),
            (("freezing_by_zone.png",), "14_Freezing_By_Zone.png"),
            (("normalized_depth_over_time.png",), "15_Normalized_Depth_Over_Time.png"),
            (("qc_contact_sheet.png",), "16_QC_Contact_Sheet.png"),
            (("quality_summary.md",), "17_Quality_Summary.md"),
        ]

        for src_candidates, dst_name in file_mapping:
            found = None
            for candidate in src_candidates:
                p = run_dir / candidate
                if p.exists():
                    found = p
                    break
                for rel in attempt.get("output_artifact_paths", []):
                    if Path(rel).name == candidate and (self.root / rel).exists():
                        found = self.root / rel
                        break
                if found:
                    break
            if found:
                dst = export_video_dir / dst_name
                if dst.exists():
                    dst.unlink()
                try:
                    os.link(found, dst)
                except OSError:
                    shutil.copy2(found, dst)

        from .reporting import write_video_report
        write_video_report(export_video_dir / "08_Video_Report.md", video, attempt)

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

    @staticmethod
    def _dose_run_record(dose: dict[str, Any], run_id: str) -> dict[str, Any]:
        for run in dose.get("runs", []):
            if run["run_id"] == run_id:
                return run
        raise WorkflowError(f"Unknown dose run: {run_id}")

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

    def _normalize_state(self) -> None:
        """Add fields introduced after schema 1 without invalidating existing projects."""
        changed = False
        for number in (1, 2, 3):
            dose = self._state["doses"][str(number)]
            for key, default in (
                ("runs", []),
                ("active_run_id", None),
                ("pending_run_id", None),
            ):
                if key not in dose:
                    dose[key] = copy.deepcopy(default)
                    changed = True
        if changed:
            self._state["updated_at"] = utc_now()
            self._save()

    @staticmethod
    def _require_dose_number(number: int) -> None:
        if number not in (1, 2, 3):
            raise WorkflowError("Dose number must be 1, 2, or 3")

    def _save(self) -> None:
        write_json_atomic(self.root / "project_state.json", self._state)
