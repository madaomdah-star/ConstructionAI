"""Offline unit tests (no AutoCAD required).

Integration tests against real DWGs run through ``python cli.py selftest``
and the fixture-project pipeline run; these cover the pure logic so the
suite can run anywhere.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cad_ai.acad_session import minify_lisp, parse_console_messages, parse_probe_tsv
from cad_ai.findings import Finding, Severity
from cad_ai.outputs import safe_name, slug_for, write_json
from cad_ai.scanner import category_of, file_id_for
from cad_ai.statuses import StageStatus, worst
from cad_ai.text_quality import assess, clean_text
from cad_ai.transforms import (apply, compose, decompose_2d, insert_matrix,
                               is_finite_matrix, unit_factor)


# ------------------------------------------------------------- transforms

def test_insert_matrix_translation_only():
    import numpy as np
    m = insert_matrix((100.0, 50.0, 0.0))
    p = apply(m, (13.0, -7.0, 0.0))
    assert np.allclose(p, (113.0, 43.0, 0.0))


def test_insert_matrix_rotation90():
    import numpy as np
    m = insert_matrix((0.0, 0.0, 0.0), rotation_rad=math.pi / 2)
    p = apply(m, (1.0, 0.0, 0.0))
    assert np.allclose(p[:2], (0.0, 1.0), atol=1e-12)


def test_insert_matrix_nonuniform_scale():
    import numpy as np
    m = insert_matrix((0.0, 0.0, 0.0), sx=2.0, sy=3.0)
    p = apply(m, (1.0, 1.0, 0.0))
    assert np.allclose(p[:2], (2.0, 3.0))


def test_nested_composition_matches_manual():
    import numpy as np
    child = insert_matrix((10.0, 0.0, 0.0), sx=2.0, sy=2.0)
    parent = insert_matrix((100.0, 100.0, 0.0), rotation_rad=math.pi / 2)
    m = compose(parent, child)
    p = apply(m, (1.0, 0.0, 0.0))
    # child: (1,0)->(2,0)+t -> (12,0); parent: rotate 90 -> (0,12) + (100,100)
    assert np.allclose(p[:2], (100.0, 112.0), atol=1e-9)
    d = decompose_2d(m)
    assert d["translation"][0] == pytest.approx(100.0)


def test_unit_factor_mm_to_inch():
    assert unit_factor(4, 1) == pytest.approx(1 / 25.4)
    assert unit_factor(4, 4) == pytest.approx(1.0)
    assert unit_factor(0, 4) is None  # unitless host: unknown, not guessed


def test_non_finite_detected():
    import numpy as np
    m = np.eye(4)
    m[1, 1] = float("nan")
    assert not is_finite_matrix(m)


# --------------------------------------------------------------- statuses

def test_worst_status_ordering():
    assert worst([StageStatus.VERIFIED, StageStatus.VERIFIED_WITH_WARNINGS]) is \
        StageStatus.VERIFIED_WITH_WARNINGS
    assert worst([StageStatus.VERIFIED, StageStatus.INCOMPLETE]) is StageStatus.INCOMPLETE
    assert worst([StageStatus.REQUIRES_REVIEW, StageStatus.FAILED]) is StageStatus.FAILED
    assert worst([]) is StageStatus.FAILED


# --------------------------------------------------------------- findings

def test_finding_requires_explanation():
    with pytest.raises(ValueError):
        Finding(stage="x", severity=Severity.WARNING, code="X", message="",
                expected="a", found="b", why_it_matters="c", affected={},
                auto_resolvable=False, requires_review=True, affects_ai_reliability=True)


# ---------------------------------------------------------------- scanner

def test_category_and_file_id(tmp_path):
    assert category_of(Path("a/PLAN.DWG")) == "dwg"
    assert category_of(Path("x/pointcloud.RCP")) == "point_cloud"
    assert file_id_for("a/b.dwg") == file_id_for("A/B.DWG") != file_id_for("a/c.dwg")


def test_scanner_duplicate_detection(tmp_path):
    from cad_ai.scanner import _detect_duplicates, FileRecord

    def rec(name, sub, h):
        return FileRecord(file_id=file_id_for(f"{sub}/{name}"), filename=name,
                          full_path=str(tmp_path / sub / name), rel_path=f"{sub}/{name}",
                          ext=".dwg", category="dwg", size_bytes=10,
                          created_utc=0, modified_utc=0, sha256=h, access_status="OK")
    reps = _detect_duplicates([
        rec("A.dwg", "x", "h1"), rec("B.dwg", "y", "h1"),   # same content, diff name
        rec("A.dwg", "z", "h2"), rec("A.dwg", "w", "h3"),   # same name, diff content
    ])
    assert len(reps.identical_content) == 1
    assert len(reps.same_name_diff_content) == 1
    assert len(reps.duplicate_files) == 1


# ------------------------------------------------------------ text_quality

def test_clean_mtext_codes_and_arabic():
    raw = "\\A1;R.C. WALL\\P250mm"
    clean = clean_text(raw, "MTEXT")
    assert clean == "R.C. WALL\n250mm"
    ar = clean_text("جدار خرساني", "TEXT")
    assert ar == "جدار خرساني"
    assert not assess("جدار خرساني", ar)


def test_text_issues_flagged():
    # nothing left after cleaning -> EMPTY_TEXT
    assert any(i.code == "EMPTY_TEXT" for i in assess("\\P\\P", ""))
    # U+FFFD in raw -> encoding loss flagged
    assert any(i.code == "REPLACEMENT_CHARACTER"
               for i in assess("bad � char", "bad  char"))
    # mojibake sample -> GARBLED_ENCODING
    assert any(i.code == "GARBLED_ENCODING"
               for i in assess("Ã©tÃ©", "Ã©tÃ©"))


# ------------------------------------------------------------- lisp minify

def test_minify_lisp_forms_and_comments():
    forms = minify_lisp('(defun a (x) ; comment\n  (car x))\n(setq y "semi;colon")')
    assert forms == ['(defun a (x) (car x))', '(setq y "semi;colon")']


def test_minify_lisp_rejects_unbalanced():
    with pytest.raises(ValueError):
        minify_lisp("(defun a (x) (car x)")


# ------------------------------------------------------- console messages

def test_parse_console_messages():
    out = ('Resolve Xref "GRID": .\\GRID.dwg\n'
           '"GRID" loaded: D:\\proj\\GRID.dwg\n'
           '"GHOST.dwg" cannot be found.\n'
           'Substituting [simplex.shx] for [OpenSans-Regular.ttf].\n'
           'Breaking circular reference from "A" to "B".\n')
    m = parse_console_messages(out)
    assert m["xref_resolve"][0]["name"] == "GRID"
    assert m["xref_loaded"][0]["path"].lower().endswith("grid.dwg")
    assert "GHOST.dwg" in m["xref_not_found"]
    assert m["font_substitutions"][0]["original"] == "OpenSans-Regular.ttf"
    assert m["circular_broken"][0]["name"] == "A"


# ------------------------------------------------------------ probe parser

def test_probe_tsv_roundtrip(tmp_path):
    tsv = tmp_path / "probe.tsv"
    tsv.write_text(
        "BEGIN\nH\tINSUNITS\t4\n"
        "LAYER\tS-WALL\t1\tContinuous\t-3\t0\t1\t21\t\n"
        "BLOCK\tGRID\t36\t.\\\\GRID.dwg\t0,0,0\t5\tLINE=5\t1A\n"
        "E\t1\tLINE\tModel\tS-WALL\nE\t2\tCIRCLE\tModel\tS-WALL\n"
        "T\t3\tTEXT\tR.C. WALL\n"
        "I\t9\tGRID\t0,0,0\t1\t1\t1\t0\t0,0,1\t0\tModel\n"
        "END\t2\n", encoding="utf-8")
    facts = parse_probe_tsv(tsv)
    assert facts.complete and not facts.errors
    assert facts.header["INSUNITS"] == "4"
    assert facts.layers[0]["name"] == "S-WALL"
    assert facts.blocks[0]["is_xref"] and facts.blocks[0]["is_resolved"]
    assert facts.type_counts() == {"LINE": 1, "CIRCLE": 1}
    assert facts.inserts[0]["name"] == "GRID"


def test_probe_tsv_missing_end_flagged(tmp_path):
    tsv = tmp_path / "probe.tsv"
    tsv.write_text("BEGIN\nE\t1\tLINE\tModel\t0\n", encoding="utf-8")
    facts = parse_probe_tsv(tsv)
    assert not facts.complete and facts.errors


# ---------------------------------------------------------------- outputs

def test_slug_unique_and_safe(tmp_path):
    taken: set[str] = set()
    a = slug_for("01_ARCH/SIMPLE.dwg", taken)
    b = slug_for("02_XREF/SIMPLE.dwg", taken)
    assert a != b and "SIMPLE" in a and "SIMPLE" in b
    assert safe_name("مخطط#1") != ""


def test_write_json_rejects_non_finite(tmp_path):
    bad = write_json(tmp_path / "x.json", {"v": float("inf")})
    doc = (tmp_path / "x.json").read_text(encoding="utf-8")
    assert "null" in doc and bad  # NaN/Inf become null and are reported
