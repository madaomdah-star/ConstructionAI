"""3D drawing export schemas.

The drawings engine produces lightweight, self-contained 3D views of two
artefacts:
- The rebar cage (each scheduled bar as a cylinder with its real diameter,
  length and shape).
- The formwork layout (plywood sheets, H20 beams, walers, soldiers, props,
  tie rods).

Two export formats are supported out of the box and require NO third-party
deps so the platform stays offline-first:
- ISO-SVG: an isometric wireframe drawing embedded in a single HTML page,
  suitable for review/QA without any viewer dependency.
- glTF 2.0 JSON: standard mesh export that loads in any modern viewer (Three.
  js, Babylon.js, online viewers, Blender).
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class ThreeDSceneBox(BaseModel):
    """Axis-aligned bounding box of the 3D scene (mm)."""

    x_min: float = 0.0
    y_min: float = 0.0
    z_min: float = 0.0
    x_max: float = 0.0
    y_max: float = 0.0
    z_max: float = 0.0


class ThreeDScene(BaseModel):
    """A self-contained 3D scene description suitable for several exporters.

    Members are kept as primitives (boxes / cylinders) so we can emit either
    glTF meshes or SVG isometric projections without coupling to Three.js.
    """

    job_id: str
    subject: str = Field(description="'rebar' | 'formwork' | 'combined'.")
    boxes: list["ThreeDPrimitiveBox"] = Field(default_factory=list)
    cylinders: list["ThreeDPrimitiveCylinder"] = Field(default_factory=list)
    labels: list["ThreeDLabel"] = Field(default_factory=list)
    units: str = "mm"
    bounds: ThreeDSceneBox = Field(default_factory=ThreeDSceneBox)


class ThreeDPrimitiveBox(BaseModel):
    label: str | None = None
    role: str | None = Field(default=None, description="plywood|waler|soldier|prop|member_outline|…")
    cx: float
    cy: float
    cz: float
    dx: float
    dy: float
    dz: float
    color: str = "#9aa6b2"


class ThreeDPrimitiveCylinder(BaseModel):
    label: str | None = None
    role: str = "rebar"
    x1: float
    y1: float
    z1: float
    x2: float
    y2: float
    z2: float
    radius_mm: float
    color: str = "#d8231d"


class ThreeDLabel(BaseModel):
    text: str
    x: float
    y: float
    z: float


class ThreeDExport(BaseModel):
    """Hold generated export artefacts + their file paths relative to the job."""

    job_id: str
    subject: str
    svg_path: str | None = None
    html_path: str | None = None
    gltf_path: str | None = None
    bounds: ThreeDSceneBox


ThreeDScene.model_rebuild()
