from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any


SUPPORTED_VIDEO_EXTENSIONS = {
    ".avi",
    ".m4v",
    ".mkv",
    ".mov",
    ".mp4",
    ".mpeg",
    ".mpg",
    ".wmv",
}

CROPPED_HINT_TOKENS = {
    "crop",
    "cropped",
    "edited",
    "edit",
    "trimmed",
    "trim",
    "tank_only",
    "tankonly",
    "cut",
    "clipped",
}

DOSE_DEFAULT_FOLDERS = {
    1: "1st dose NTT Videos",
    2: "Dose 2nd NTT videos",
    3: "3rd Dose NTT Videos",
}

DOSE_FOLDER_KEYWORDS = {
    1: ("dose 1", "dose_1", "dose1", "1st dose", "1st_dose", "first dose"),
    2: ("dose 2", "dose_2", "dose2", "2nd dose", "2nd_dose", "dose 2nd", "second dose"),
    3: ("dose 3", "dose_3", "dose3", "3rd dose", "3rd_dose", "dose 3rd", "third dose"),
}

IGNORED_WORKSPACE_DIRS = {
    ".fish_phd_internal",
    ".git",
    ".venv",
    "__pycache__",
    "docs",
    "dump",
    "fish_phd",
    "fish_phd.egg-info",
    "fish_phd_results",
    "pyenv",
    "tests",
    "trac",
}


def fingerprint_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            digest.update(chunk)
    return digest.hexdigest()


def discover_video_paths(folder: Path) -> list[Path]:
    return sorted(
        (
            path
            for path in folder.rglob("*")
            if path.is_file()
            and path.suffix.casefold() in SUPPORTED_VIDEO_EXTENSIONS
            and not any(part.startswith(".") for part in path.relative_to(folder).parts)
        ),
        key=lambda path: path.relative_to(folder).as_posix().casefold(),
    )


def _has_cropped_hint(path: Path, root: Path | None = None) -> bool:
    rel = path.relative_to(root) if root is not None else path
    tokens = set(re.split(r"[^a-z0-9]+", rel.as_posix().casefold()))
    return bool(tokens & CROPPED_HINT_TOKENS)


def select_preferred_video_paths(
    folder: Path,
    *,
    prefer_cropped: bool = True,
    known_legacy_fingerprints: set[str] | None = None,
) -> list[Path]:
    """Return video paths for a dose folder, preferring cropped/edited videos over originals.

    Never modifies or deletes any files. If both original and cropped/edited versions
    coexist inside the folder, returns only the edited subset and avoids duplicates.
    """
    all_paths = discover_video_paths(folder)
    if not prefer_cropped or len(all_paths) <= 1:
        return all_paths

    # 1. Explicit cropped/edited filename or subfolder indicators
    cropped_tagged = [p for p in all_paths if _has_cropped_hint(p, folder)]
    if cropped_tagged and len(cropped_tagged) < len(all_paths):
        return cropped_tagged

    # 2. Known legacy original SHA-256 fingerprints alongside new files
    if known_legacy_fingerprints:
        non_legacy = [
            p for p in all_paths if fingerprint_file(p) not in known_legacy_fingerprints
        ]
        if non_legacy and len(non_legacy) < len(all_paths):
            return non_legacy

    # 3. Dimension-based fallback if uncropped portrait full-frame (e.g. 720x1280 / 1080x1920)
    #    coexists with cropped videos in the same directory.
    metas = [(p, read_video_metadata(p)) for p in all_paths]
    portrait_originals: list[Path] = []
    cropped_candidates: list[Path] = []
    for path, meta in metas:
        if meta.get("status") != "OK":
            continue
        w = int(meta.get("width_px") or 0)
        h = int(meta.get("height_px") or 0)
        if (w, h) in {(720, 1280), (1080, 1920)}:
            portrait_originals.append(path)
        elif w > 0 and h > 0:
            cropped_candidates.append(path)
    if portrait_originals and cropped_candidates:
        return cropped_candidates

    return all_paths


def discover_dose_folder(
    workspace: Path,
    dose_number: int,
    *,
    prefer_cropped: bool = True,
) -> Path:
    """Discover the best matching dose folder within a workspace."""
    workspace = workspace.resolve()
    keywords = DOSE_FOLDER_KEYWORDS[dose_number]
    candidates: list[tuple[int, Path]] = []
    for entry in workspace.rglob("*"):
        if not entry.is_dir():
            continue
        rel_parts = [part.casefold() for part in entry.relative_to(workspace).parts]
        if any(part in IGNORED_WORKSPACE_DIRS for part in rel_parts):
            continue
        rel_str = " ".join(rel_parts)
        if not any(kw in rel_str for kw in keywords):
            continue
        videos = discover_video_paths(entry)
        if not videos:
            continue
        score = 0
        if prefer_cropped and _has_cropped_hint(entry, workspace):
            score += 100
        # Prefer direct dose folder or direct cropped child over deeply nested paths
        score -= len(rel_parts)
        candidates.append((score, entry))

    if candidates:
        candidates.sort(key=lambda item: (-item[0], item[1].as_posix().casefold()))
        chosen = candidates[0][1]
        if prefer_cropped:
            for sub in sorted(chosen.iterdir(), key=lambda p: p.name.casefold()):
                if sub.is_dir() and _has_cropped_hint(sub, chosen) and discover_video_paths(sub):
                    return sub
        return chosen

    default_path = workspace / DOSE_DEFAULT_FOLDERS[dose_number]
    if default_path.is_dir():
        return default_path
    raise FileNotFoundError(f"Could not discover folder for Dose {dose_number} in {workspace}")


def _has_recognized_container_header(path: Path) -> bool:
    with path.open("rb") as handle:
        header = handle.read(16)
    suffix = path.suffix.casefold()
    if suffix in {".mp4", ".m4v", ".mov"}:
        return len(header) >= 8 and header[4:8] in {b"ftyp", b"moov", b"mdat", b"free"}
    if suffix == ".avi":
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"AVI "
    if suffix == ".mkv":
        return header.startswith(b"\x1aE\xdf\xa3")
    if suffix == ".wmv":
        return header.startswith(b"0&\xb2u\x8ef\xcf\x11\xa6\xd9\x00\xaa\x00b\xcel")
    if suffix in {".mpeg", ".mpg"}:
        return header.startswith((b"\x00\x00\x01\xba", b"\x00\x00\x01\xb3"))
    return True


def read_video_metadata(path: Path) -> dict[str, Any]:
    if not _has_recognized_container_header(path):
        return {
            "status": "UNREADABLE",
            "error": "File extension is supported but the container header is not recognized",
            "size_bytes": path.stat().st_size,
        }
    try:
        import cv2  # type: ignore
    except ImportError:
        return {
            "status": "UNAVAILABLE",
            "error": "OpenCV is not installed",
            "size_bytes": path.stat().st_size,
        }

    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            return {
                "status": "UNREADABLE",
                "error": "OpenCV could not open the video",
                "size_bytes": path.stat().st_size,
            }
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        duration = frames / fps if fps > 0 else None
        return {
            "status": "OK",
            "width_px": width,
            "height_px": height,
            "fps": fps if fps > 0 else None,
            "frame_count": frames,
            "duration_seconds_estimate_from_average_fps": duration,
            "size_bytes": path.stat().st_size,
        }
    finally:
        capture.release()
