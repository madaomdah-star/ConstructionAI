"""3D drawings engine facade.

Builds a scene from analysis results and writes SVG/HTML/glTF artefacts to the
job's output directory, returning a :class:`ThreeDExport` with file paths.
"""

from __future__ import annotations

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.core.storage import Storage
from app.drawings.gltf_exporter import GLTFExporter
from app.drawings.scene_builder import SceneBuilder
from app.drawings.svg_exporter import SVGExporter
from app.schemas.bbs import BarBendingSchedule
from app.schemas.drawings import ThreeDExport
from app.schemas.reinforcement import DetectedMember

logger = get_logger(__name__)


class DrawingsEngine:
    """Generates 3D drawing exports for a job."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.storage = Storage(self.settings)
        self.builder = SceneBuilder()
        self.svg = SVGExporter()
        self.gltf = GLTFExporter()

    def generate(
        self,
        job_id: str,
        subject: str,
        members: list[DetectedMember],
        bbs: BarBendingSchedule | None = None,
    ) -> ThreeDExport:
        scene = self.builder.build(job_id, subject, members, bbs)

        html_name = f"3d_{subject}.html"
        gltf_name = f"3d_{subject}.gltf"
        html_path = self.storage.output_path(job_id, html_name)
        gltf_path = self.storage.output_path(job_id, gltf_name)

        html_path.write_text(self.svg.to_html(scene), encoding="utf-8")
        gltf_path.write_text(self.gltf.to_json(scene), encoding="utf-8")

        logger.info("3D %s export written for job %s", subject, job_id)
        return ThreeDExport(
            job_id=job_id,
            subject=subject,
            html_path=str(html_path),
            gltf_path=str(gltf_path),
            bounds=scene.bounds,
        )
