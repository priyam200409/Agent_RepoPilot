
import httpx
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.schemas import ReviewResult


client = TestClient(app)


def test_health():
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_analyze_repository(monkeypatch):
    class File:
        path = "main.py"
        size = 100
        content = "print('hello')"

    class Snapshot:
        owner = "test-owner"
        repository = "test-repo"
        default_branch = "main"
        files = [File()]

    monkeypatch.setattr(
        "backend.app.graph.build_repository_snapshot",
        lambda url: Snapshot(),
    )
    review = ReviewResult(summary="Review completed.", findings=[])

    with (
        patch("backend.app.graph.review_engineering", return_value=review),
        patch("backend.app.graph.review_recruiter", return_value=review),
    ):
        response = client.post(
            "/api/analyze",
            json={"repository_url": "https://github.com/test-owner/test-repo"},
        )

    assert response.status_code == 200
    report = response.json()
    assert report["status"] == "completed"
    assert report["inspection_scope"] == {"inspected": 1, "skipped": {}}
    assert report["repository_name"] == "test-repo"
    assert "engineering_review" in report
    assert "recruiter_review" in report
    assert "engineering_scores" in report
    assert report["testing_scores"]["overall"] == 0
    assert "components" in report["security_scores"]
    assert "recommendations" in report
    skipped = {
        event["step"] for event in report["agent_trace"]
        if event["status"] == "skipped"
    }
    assert skipped == {"readme", "test_content"}
    assert "print('hello')" not in response.text


def test_analyze_invalid_repository(monkeypatch):
    def fail_loading(url):
        raise ValueError("GitHub repository not found")

    monkeypatch.setattr(
        "backend.app.graph.build_repository_snapshot",
        fail_loading,
    )
    response = client.post(
        "/api/analyze",
        json={"repository_url": "https://github.com/test-owner/missing"},
    )

    assert response.status_code == 400
    assert response.json() == {"detail": "GitHub repository not found"}


def test_analyze_empty_url():
    response = client.post("/api/analyze", json={"repository_url": ""})
    assert response.status_code == 422


def test_analyze_github_http_error_returns_controlled_client_error(
    monkeypatch,
):
    request = httpx.Request(
        "GET",
        "https://api.github.com/repos/test-owner/test-repo",
    )
    response = httpx.Response(503, request=request)
    http_error = httpx.HTTPStatusError(
        "GitHub service unavailable",
        request=request,
        response=response,
    )

    def fail_loading(url):
        raise http_error

    monkeypatch.setattr(
        "backend.app.graph.build_repository_snapshot",
        fail_loading,
    )

    result = client.post(
        "/api/analyze",
        json={
            "repository_url": "https://github.com/test-owner/test-repo"
        },
    )

    assert result.status_code == 502
    assert result.json()["detail"] == "GitHub API request failed"


def test_empty_snapshot_stops_before_ai_review():
    from backend.app.github_loader import RepositorySnapshot

    snapshot = RepositorySnapshot("demo", "empty", "main", [], {"unsupported": 2})
    with (
        patch("backend.app.graph.build_repository_snapshot", return_value=snapshot),
        patch("backend.app.graph.review_engineering") as engineering,
        patch("backend.app.graph.review_recruiter") as recruiter,
    ):
        response = client.post(
            "/api/analyze", json={"repository_url": "https://github.com/demo/empty"}
        )

    assert response.status_code == 400
    assert "No supported files" in response.json()["detail"]
    engineering.assert_not_called()
    recruiter.assert_not_called()


def test_review_errors_do_not_expose_provider_details():
    from groq import APITimeoutError, GroqError
    from backend.app.reviewer import ReviewUnavailable

    request = httpx.Request("POST", "https://example.org/private")
    for error, status in [
        (APITimeoutError(request=request), 504),
        (ReviewUnavailable("private"), 503),
        (GroqError("private"), 502),
        (ValueError("private"), 502),
    ]:
        with patch("backend.app.main.analysis_graph.invoke", side_effect=error):
            response = client.post(
                "/api/analyze", json={"repository_url": "https://github.com/demo/example"}
            )
        assert response.status_code == status
        assert "private" not in response.text


def test_evaluation_endpoint_is_offline_and_reports_real_results():
    from backend.app.evaluations import run_evaluations

    with patch("backend.app.reviewer.Groq") as model, patch("httpx.stream") as network:
        response = client.get("/api/evaluations")
        assert response.status_code == 200
        assert response.json() == run_evaluations()
        model.assert_not_called()
        network.assert_not_called()


def test_github_timeout_and_rate_limit_are_distinct():
    request = httpx.Request("GET", "https://api.github.com/private")
    limited = httpx.Response(403, request=request, headers={"x-ratelimit-remaining": "0"})
    for error, status in [
        (httpx.ReadTimeout("private", request=request), 504),
        (httpx.HTTPStatusError("private", request=request, response=limited), 429),
    ]:
        with patch("backend.app.graph.build_repository_snapshot", side_effect=error):
            response = client.post(
                "/api/analyze", json={"repository_url": "https://github.com/demo/example"}
            )
        assert response.status_code == status
        assert "private" not in response.text


def test_capacity_guard_and_request_limits_stop_before_graph():
    from threading import BoundedSemaphore

    url = "https://github.com/demo/example"
    with patch("backend.app.main.analysis_graph.invoke") as invoke:
        with patch("backend.app.main._slots", BoundedSemaphore(0)):
            assert client.post("/api/analyze", json={"repository_url": url}).status_code == 429
        for body in [{"repository_url": url, "prompt": "override"}, {"repository_url": url * 30}]:
            assert client.post("/api/analyze", json=body).status_code == 422
        invoke.assert_not_called()
