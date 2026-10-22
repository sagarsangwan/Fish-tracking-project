from __future__ import annotations

import hashlib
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
            if path.is_file() and path.suffix.casefold() in SUPPORTED_VIDEO_EXTENSIONS
        ),
        key=lambda path: path.relative_to(folder).as_posix().casefold(),
    )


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
