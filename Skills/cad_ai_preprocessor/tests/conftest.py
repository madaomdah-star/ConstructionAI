import hashlib
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PROJECT = ROOT / "tests" / "fixtures" / "project"
# CADAI_TEST_OUT lets concurrent test runs use separate output folders
OUT = Path(os.environ.get("CADAI_TEST_OUT", ROOT / "tests" / "_out" / "project_AI_PROJECT"))


def acad_available() -> bool:
    try:
        from cad_ai.env_check import discover_acad_installations
        return any(a.year >= "2027" and a.coreconsole_exe for a in discover_acad_installations())
    except Exception:
        return False


def pytest_configure(config):
    config.addinivalue_line("markers", "acad: requires AutoCAD 2027 Core Console")


def _hashes(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(scope="session")
def pipeline_run():
    """Run the real pipeline twice on the fixture project (fresh, then resume)."""
    if not acad_available():
        pytest.skip("AutoCAD 2027 not available")
    if not PROJECT.is_dir():
        pytest.skip("fixture project missing - run tools/make_fixtures.py")
    from cad_ai.pipeline import Config, Pipeline
    if OUT.exists():
        shutil.rmtree(OUT)
    before = _hashes(PROJECT)
    p1 = Pipeline(Config(project_root=PROJECT, output_dir=OUT, workers=3, resume=False))
    r1 = p1.run()
    p2 = Pipeline(Config(project_root=PROJECT, output_dir=OUT, workers=3, resume=True))
    r2 = p2.run()
    after = _hashes(PROJECT)
    return {"first": (p1, r1), "resume": (p2, r2), "before": before, "after": after, "out": OUT}
