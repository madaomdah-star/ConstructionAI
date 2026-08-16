"""Tests for the 3D drawings engine (scene, SVG, glTF)."""

from __future__ import annotations

import json

from app.core.config import Settings
from app.drawings.engine import DrawingsEngine
from app.drawings.gltf_exporter import GLTFExporter
from app.drawings.scene_builder import SceneBuilder
from app.drawings.svg_exporter import SVGExporter
from app.schemas.bbs import BarBendingSchedule, BBSItem
from app.schemas.enums import MemberType
from app.schemas.reinforcement import DetectedMember


def _settings(tmp_path) -> Settings:
    return Settings(storage_root=str(tmp_path))


def _members() -> list[DetectedMember]:
    return [DetectedMember(member_id="b1", member_type=MemberType.BEAM, label="B1",
                           span_length_mm=5000, width_mm=300, depth_mm=600)]


def _bbs() -> BarBendingSchedule:
    return BarBendingSchedule(job_id="j", items=[
        BBSItem(bar_mark="B1-01", member="B1", member_type="beam", diameter_mm=16,
                shape_code="00", steel_grade="T", cutting_length_mm=5000, quantity=4,
                total_length_m=20.0, unit_weight_kg_per_m=1.58, total_weight_kg=31.6),
    ])


def test_scene_builder_formwork_boxes() -> None:
    scene = SceneBuilder().build("j", "formwork", _members())
    assert len(scene.boxes) == 1
    assert scene.bounds.x_max > scene.bounds.x_min


def test_scene_builder_rebar_cylinders() -> None:
    scene = SceneBuilder().build("j", "rebar", _members(), _bbs())
    assert len(scene.cylinders) > 0
    assert all(c.radius_mm > 0 for c in scene.cylinders)


def test_svg_exporter_produces_svg() -> None:
    scene = SceneBuilder().build("j", "combined", _members(), _bbs())
    svg = SVGExporter().to_svg(scene)
    assert svg.startswith("<svg")
    assert "line" in svg
    html = SVGExporter().to_html(scene)
    assert "<html" in html


def test_gltf_exporter_valid_json() -> None:
    scene = SceneBuilder().build("j", "combined", _members(), _bbs())
    doc = json.loads(GLTFExporter().to_json(scene))
    assert doc["asset"]["version"] == "2.0"
    assert doc["meshes"]
    assert doc["buffers"][0]["uri"].startswith("data:application/octet-stream;base64,")


def test_engine_writes_files(tmp_path) -> None:
    export = DrawingsEngine(_settings(tmp_path)).generate("j", "combined", _members(), _bbs())
    from pathlib import Path

    assert Path(export.html_path).exists()
    assert Path(export.gltf_path).exists()
