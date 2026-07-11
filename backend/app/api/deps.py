"""Shared FastAPI dependencies."""

from __future__ import annotations

from functools import lru_cache

from app.core.config import Settings, get_settings
from app.core.storage import Storage
from app.services.job_manager import JobManager, get_job_manager
from app.services.pipeline import AnalysisPipeline


def get_storage_dep() -> Storage:
    return Storage(get_settings())


@lru_cache
def _pipeline_singleton() -> AnalysisPipeline:
    return AnalysisPipeline(get_settings())


def get_pipeline_dep() -> AnalysisPipeline:
    return _pipeline_singleton()


def get_job_manager_dep() -> JobManager:
    return get_job_manager()


def get_settings_dep() -> Settings:
    return get_settings()
