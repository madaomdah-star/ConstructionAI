"""Application configuration.

Settings are loaded from environment variables (and an optional ``.env`` file)
using :mod:`pydantic_settings`.  A single cached :class:`Settings` instance is
exposed via :func:`get_settings` so the whole application shares one
consistent, validated configuration object.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root = <repo>/  (this file is <repo>/backend/app/core/config.py)
PROJECT_ROOT: Path = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Strongly-typed application settings.

    Every value has a safe default so the application boots without a ``.env``
    file.  See ``.env.example`` for the full list of tunables.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application ---
    app_name: str = "ConstructionAI"
    app_env: str = "development"
    debug: bool = True
    log_level: str = "INFO"
    api_host: str = "0.0.0.0"
    api_port: int = 8000

    # --- CORS ---
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    # --- Storage ---
    storage_root: str = "."
    upload_dir: str = "uploads"
    output_dir: str = "outputs"
    cache_dir: str = "cache"
    model_dir: str = "models"
    log_dir: str = "logs"

    # --- Upload limits ---
    max_upload_mb: int = 100
    allowed_extensions: str = ".pdf,.dxf,.dwg"

    # --- CAD (DWG conversion) ---
    # Path to the ODA File Converter executable; empty = auto-detect on PATH.
    oda_file_converter: str = ""

    # --- OCR (optional) ---
    ocr_enabled: bool = False
    tesseract_cmd: str = ""

    # --- Engineering defaults ---
    steel_density: float = 7850.0  # kg/m3
    default_concrete_cover_mm: float = 40.0
    rebar_standard: str = "BS8666"

    # --- Formwork (wood) ---
    plywood_sheet_length_mm: float = 2440.0
    plywood_sheet_width_mm: float = 1220.0
    plywood_thickness_mm: float = 18.0
    h20_beam_max_span_mm: float = 3500.0  # primary beam spacing / prop span limit
    prop_max_spacing_mm: float = 1200.0
    prop_max_load_kn: float = 30.0
    formwork_live_load_kpa: float = 1.5  # construction live load (ACI 347 minimum)
    formwork_resin_density: float = 24.0  # kN/m3 fresh concrete unit weight
    plywood_bending_capacity_knm: float = 0.6  # simplified capacity per metre width

    # --- Steel formwork ---
    steel_waler_max_spacing_mm: float = 1200.0
    steel_waler_bending_capacity_knm: float = 5.0
    steel_tie_rod_capacity_kn: float = 150.0
    steel_tie_rod_diameter_mm: float = 15.0
    soldier_max_spacing_mm: float = 1200.0
    steel_formwork_default_rental_days: int = 30

    # --- BOQ default unit rates (illustrative; AED/EGP-agnostic placeholders) ---
    boq_rate_concrete_m3: float = 850.0
    boq_rate_rebar_kg: float = 12.0
    boq_rate_formwork_wood_m2: float = 65.0
    boq_rate_formwork_steel_m2: float = 110.0
    boq_rate_plywood_sheet: float = 145.0
    boq_rate_h20_lm: float = 22.0
    boq_rate_prop_unit: float = 38.0
    boq_rate_waler_lm: float = 28.0
    boq_rate_tie_rod_lm: float = 19.0
    boq_rate_wing_nut_unit: float = 9.0
    boq_rate_scaffold_unit_day: float = 14.0

    # ------------------------------------------------------------------ #
    # Validators
    # ------------------------------------------------------------------ #
    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        upper = value.upper()
        if upper not in allowed:
            raise ValueError(f"log_level must be one of {sorted(allowed)}")
        return upper

    # ------------------------------------------------------------------ #
    # Derived helpers
    # ------------------------------------------------------------------ #
    @property
    def cors_origin_list(self) -> list[str]:
        """CORS origins as a clean list (``*`` collapses to allow-all)."""
        raw = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        return ["*"] if "*" in raw else raw

    @property
    def allowed_extension_set(self) -> set[str]:
        """Lower-cased, dot-prefixed set of accepted upload extensions."""
        exts = set()
        for ext in self.allowed_extensions.split(","):
            ext = ext.strip().lower()
            if not ext:
                continue
            exts.add(ext if ext.startswith(".") else f".{ext}")
        return exts

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def root_path(self) -> Path:
        """Absolute storage root."""
        root = Path(self.storage_root)
        return root if root.is_absolute() else (PROJECT_ROOT / root).resolve()

    def _resolve(self, sub: str) -> Path:
        return (self.root_path / sub).resolve()

    @property
    def uploads_path(self) -> Path:
        return self._resolve(self.upload_dir)

    @property
    def outputs_path(self) -> Path:
        return self._resolve(self.output_dir)

    @property
    def cache_path(self) -> Path:
        return self._resolve(self.cache_dir)

    @property
    def models_path(self) -> Path:
        return self._resolve(self.model_dir)

    @property
    def logs_path(self) -> Path:
        return self._resolve(self.log_dir)

    @property
    def storage_paths(self) -> list[Path]:
        return [
            self.uploads_path,
            self.outputs_path,
            self.cache_path,
            self.models_path,
            self.logs_path,
        ]


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide cached :class:`Settings` instance."""
    return Settings()
