"""API integration tests: full upload -> process -> results -> bbs -> download round trip."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.schemas.enums import JobStatus


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))
    monkeypatch.setenv("OCR_ENABLED", "false")
    get_settings.cache_clear()

    import app.services.job_manager as job_manager_module

    job_manager_module._job_manager = None

    import app.api.deps as deps_module

    deps_module._pipeline_singleton.cache_clear()

    from app.main import create_app

    app = create_app()
    with TestClient(app) as test_client:
        yield test_client

    get_settings.cache_clear()


def _wait_for_completion(client: TestClient, job_id: str, timeout: float = 10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        response = client.get(f"/api/status/{job_id}")
        body = response.json()
        if body["status"] in (JobStatus.COMPLETED.value, JobStatus.FAILED.value):
            return body
        time.sleep(0.1)
    raise TimeoutError(f"Job {job_id} did not finish within {timeout}s")


def test_full_pipeline_round_trip(client: TestClient, sample_pdf_bytes: bytes) -> None:
    pdf_bytes = sample_pdf_bytes

    upload_resp = client.post(
        "/api/upload", files={"file": ("sample_drawing.pdf", pdf_bytes, "application/pdf")}
    )
    assert upload_resp.status_code == 200
    job_id = upload_resp.json()["job_id"]

    process_resp = client.post(f"/api/process/{job_id}")
    assert process_resp.status_code == 200
    assert process_resp.json()["status"] == JobStatus.QUEUED.value

    status = _wait_for_completion(client, job_id)
    assert status["status"] == JobStatus.COMPLETED.value, status.get("error")

    results_resp = client.get(f"/api/results/{job_id}")
    assert results_resp.status_code == 200
    results = results_resp.json()
    assert len(results["members"]) >= 2
    assert len(results["reinforcement"]) >= 2
    assert results["report"]["confidence_score"] > 0.0

    bbs_resp = client.get(f"/api/bbs/{job_id}")
    assert bbs_resp.status_code == 200
    bbs = bbs_resp.json()["bbs"]
    assert len(bbs["items"]) >= 1

    for fmt, content_type in [
        ("json", "application/json"),
        ("csv", "text/csv"),
        ("excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("pdf", "application/pdf"),
    ]:
        download_resp = client.get(f"/api/download/{job_id}", params={"format": fmt})
        assert download_resp.status_code == 200
        assert download_resp.headers["content-type"].startswith(content_type)
        assert len(download_resp.content) > 0


def test_upload_rejects_wrong_extension(client: TestClient) -> None:
    resp = client.post("/api/upload", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "validation_error"


def test_status_for_unknown_job_is_404(client: TestClient) -> None:
    resp = client.get("/api/status/does-not-exist")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"


def test_process_unknown_job_is_404(client: TestClient) -> None:
    resp = client.post("/api/process/does-not-exist")
    assert resp.status_code == 404


def test_download_before_completion_conflicts(client: TestClient, sample_pdf_bytes: bytes) -> None:
    upload_resp = client.post("/api/upload", files={"file": ("d.pdf", sample_pdf_bytes, "application/pdf")})
    job_id = upload_resp.json()["job_id"]

    resp = client.get(f"/api/download/{job_id}", params={"format": "json"})
    assert resp.status_code == 409


def test_health_endpoint(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
