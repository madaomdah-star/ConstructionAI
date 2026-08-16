"""Unified formwork facade.

Exposes both wood and steel formwork results for a single job so the API
layer can return one combined artefact.
"""

from __future__ import annotations

from app.core.config import Settings, get_settings
from app.formwork.steel_engine import SteelFormworkEngine
from app.formwork.wood_engine import WoodFormworkEngine
from app.schemas.formwork import FormworkTakeoff
from app.schemas.reinforcement import DetectedMember
from app.schemas.steel_formwork import SteelFormworkTakeoff


class FormworkEngine:
    """Combined formwork orchestrator (wood + steel)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.wood = WoodFormworkEngine(self.settings)
        self.steel = SteelFormworkEngine(self.settings)

    def run(self, job_id: str, members: list[DetectedMember]) -> tuple[
        FormworkTakeoff, SteelFormworkTakeoff
    ]:
        wood_takeoff = self.wood.generate(job_id, members)
        steel_takeoff = self.steel.generate(job_id, members)
        return wood_takeoff, steel_takeoff
