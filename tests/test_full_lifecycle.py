"""End-to-end round trip against a real PDF: formwork, BOQ, 3D, IPC.

The sample PDF is operator-supplied (placed at ``data/sample.pdf``). The test
is skipped silently if absent so unit-test suite stays self-contained.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

SAMPLE_PDF = Path(__file__).resolve().parents[1] / "data" / "sample.pdf"


@pytest.mark.skipif(not SAMPLE_PDF.exists(),
                    reason="Real sample PDF not present at data/sample.pdf")
def test_full_pipeline_end_to_end_with_real_pdf() -> None:
    with TestClient(app) as client:
        with SAMPLE_PDF.open("rb") as fh:
            r = client.post(
                "/api/upload",
                files={"file": (SAMPLE_PDF.name, fh, "application/pdf")},
            )
        assert r.status_code == 200, r.text
        job_id = r.json()["job_id"]

        r = client.post(f"/api/process/{job_id}", json={})
        assert r.status_code == 200

        body = {}
        for _ in range(1200):
            r = client.get(f"/api/status/{job_id}")
            body = r.json()
            if body["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        assert body["status"] == "completed", body

        # BBS
        r = client.get(f"/api/bbs/{job_id}")
        assert r.status_code == 200
        assert r.json()["bbs"] is not None

        # Formwork (wood + steel)
        r = client.get(f"/api/formwork/{job_id}")
        assert r.status_code == 200
        fw = r.json()
        assert "wood" in fw and "steel" in fw

        # BOQ
        r = client.get(f"/api/boq/{job_id}")
        assert r.status_code == 200

        # Unified reports
        r = client.get(f"/api/reports/{job_id}")
        assert r.status_code == 200
        assert "bbs" in r.json()["sections"]

        # 3D HTML view
        r = client.get(f"/api/3d/{job_id}?subject=combined")
        assert r.status_code == 200
        assert "<html" in r.text.lower()

        # 3D glTF
        r = client.get(f"/api/3d/{job_id}/gltf?subject=rebar")
        assert r.status_code == 200
        assert r.headers["content-type"] == "model/gltf+json"

        # Downloads
        assert client.get(f"/api/download/{job_id}?format=excel").status_code == 200
        # If BOQ exists, request BOQ Excel + IPC PDF
        boq_body = client.get(f"/api/boq/{job_id}").json().get("boq")
        if boq_body and boq_body.get("rows"):
            r = client.get(f"/api/download/{job_id}/boq?format=excel")
            assert r.status_code == 200
            # IPC: mark first concrete row fully executed
            first_item = boq_body["rows"][0]["item_code"]
            ipc_payload = {
                "certificate_number": 1,
                "period_start": "2026-01-01",
                "period_end": "2026-01-31",
                "contractor": "ABC Contracting",
                "executed": {first_item: boq_body["rows"][0]["quantity"]},
            }
            r = client.post(f"/api/ipc/{job_id}", json=ipc_payload)
            assert r.status_code == 200
            assert r.headers["content-type"] == "application/pdf"
