"""Filesystem storage management.

Owns the runtime directory layout (``uploads/``, ``outputs/``, ``cache/``,
``models/``, ``logs/``) and provides safe, per-job path helpers.  All paths are
resolved against the configured storage root and guarded against path traversal.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from app.core.config import Settings, get_settings
from app.core.exceptions import NotFoundError, ValidationError
from app.core.logging import get_logger

logger = get_logger(__name__)


class Storage:
    """Thin, testable wrapper around the on-disk storage layout."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #
    def ensure_directories(self) -> None:
        """Create every top-level storage directory if missing."""
        for path in self.settings.storage_paths:
            path.mkdir(parents=True, exist_ok=True)
        logger.debug("Storage directories ensured under %s", self.settings.root_path)

    # ------------------------------------------------------------------ #
    # Upload paths
    # ------------------------------------------------------------------ #
    def upload_path(self, job_id: str, filename: str) -> Path:
        """Return the destination path for an uploaded file for *job_id*."""
        safe_name = self._safe_filename(filename)
        job_dir = self.settings.uploads_path / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        return job_dir / safe_name

    def find_upload(self, job_id: str) -> Path:
        """Return the single uploaded file for *job_id* (raises if absent)."""
        job_dir = self.settings.uploads_path / job_id
        if job_dir.is_dir():
            for candidate in sorted(job_dir.iterdir()):
                if candidate.is_file():
                    return candidate
        raise NotFoundError(f"No uploaded file found for job '{job_id}'")

    # ------------------------------------------------------------------ #
    # Output paths
    # ------------------------------------------------------------------ #
    def output_dir(self, job_id: str) -> Path:
        """Return (creating if needed) the output directory for *job_id*."""
        path = self.settings.outputs_path / job_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def output_path(self, job_id: str, filename: str) -> Path:
        return self.output_dir(job_id) / self._safe_filename(filename)

    def resolve_output(self, job_id: str, filename: str) -> Path:
        """Resolve an existing output file, guarding against traversal."""
        target = self.output_path(job_id, filename)
        if not target.is_file():
            raise NotFoundError(f"Output '{filename}' not found for job '{job_id}'")
        return target

    # ------------------------------------------------------------------ #
    # Cleanup
    # ------------------------------------------------------------------ #
    def purge_job(self, job_id: str) -> None:
        """Delete all upload and output artefacts for *job_id*."""
        for base in (self.settings.uploads_path, self.settings.outputs_path):
            target = base / job_id
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)

    # ------------------------------------------------------------------ #
    # Internals
    # ------------------------------------------------------------------ #
    @staticmethod
    def _safe_filename(filename: str) -> str:
        """Strip directory components; reject empty / traversal names."""
        name = Path(filename).name.strip()
        if not name or name in {".", ".."}:
            raise ValidationError("Invalid filename")
        return name
