
from unittest.mock import patch

import pytest

from backend.app.graph import (
    analysis_graph,
    calculate_repository_scores,
    generate_recommendations,
)
from backend.app.schemas import ReviewResult


def test_analysis_graph_runs_both_reviewers_and_scores(monkeypatch):
    class FakeFile:
        path = "README.md"
        size = 100
        content = "# Test Repository"

    class FakeSnapshot:
        owner = "test-owner"
        repository = "test-repo"
        default_branch = "main"
        files = [FakeFile()]

    def mock_build_snapshot(url):
        assert url == "https://github.com/test-owner/test-repo"
        return FakeSnapshot()

    engineering_review_result = ReviewResult(
        summary="Engineering review completed.",
        findings=[],
    )
    recruiter_review_result = ReviewResult(
        summary="Recruiter review completed.",
        findings=[],
    )

    monkeypatch.setattr(
        "backend.app.graph.build_repository_snapshot",
        mock_build_snapshot,
    )

    with (
        patch(
            "backend.app.graph.review_engineering",
            return_value=engineering_review_result,
        ) as mock_engineering,
        patch(
            "backend.app.graph.review_recruiter",
            return_value=recruiter_review_result,
        ) as mock_recruiter,
    ):
        result = analysis_graph.invoke(
            {
                "repository_url": "https://github.com/test-owner/test-repo",
                "snapshot": None,
                "evidence": [],
                "findings": [],
                "recruiter_findings": [],
                "scores": {},
                "recommendations": [],
                "status": "",
            }
        )

    assert result["status"] == "completed"
    assert result["report"]["status"] == "completed"
    assert result["report"]["repository_name"] == "test-repo"
    assert result["snapshot"].repository == "test-repo"
    assert result["evidence"]
    assert result["findings"] == []
    assert result["recruiter_findings"] == []
    assert result["recommendations"] == []

    mock_engineering.assert_called_once_with(result["evidence"])
    mock_recruiter.assert_called_once_with(result["evidence"])

    scores = result["scores"]
    assert scores["engineering"]["overall"] == 0
    assert scores["recruiter"]["overall"] == 15
    assert scores["recruiter"]["components"]["readme"]["score"] == 15


def test_repository_scores_award_all_available_points():
    evidence = [
        {
            "category": "repository",
            "metric": "analyzable_file_count",
            "value": 10,
        },
        {
            "category": "documentation",
            "metric": "documentation_file",
            "value": "README.md",
        },
        {
            "category": "documentation",
            "metric": "documentation_file",
            "value": "CONTRIBUTING.md",
        },
        {
            "category": "dependencies",
            "metric": "dependency_file",
            "value": "requirements.txt",
        },
        {
            "category": "testing",
            "metric": "test_file",
            "value": "tests/test_app.py",
        },
        {
            "category": "ci_cd",
            "metric": "configuration_file",
            "value": ".github/workflows/tests.yml",
        },
        {
            "category": "containerization",
            "metric": "configuration_file",
            "value": "Dockerfile",
        },
    ]

    evidence.append({"category": "testing", "metric": "test_setup", "value": {"ci_command_marker": True}})
    evidence.extend(
        {"category": "documentation", "metric": "readme_section_marker",
         "value": {"section": section, "detected": True}}
        for section in ("installation", "usage")
    )
    scores = calculate_repository_scores(evidence)

    assert scores["engineering"].overall == 100
    assert scores["recruiter"].overall == 100

    for review_score in scores.values():
        assert review_score.overall == sum(
            component.score
            for component in review_score.components.values()
        )


def test_repository_scores_are_zero_without_evidence():
    scores = calculate_repository_scores([])

    assert scores["engineering"].overall == 0
    assert scores["recruiter"].overall == 0

    for review_score in scores.values():
        assert all(
            component.score == 0
            for component in review_score.components.values()
        )


def test_repository_scores_award_only_supported_criteria():
    evidence = [
        {
            "category": "repository",
            "metric": "analyzable_file_count",
            "value": 5,
        },
        {
            "category": "documentation",
            "metric": "documentation_file",
            "value": "README.md",
        },
    ]

    scores = calculate_repository_scores(evidence)

    assert scores["engineering"].overall == 10
    assert scores["recruiter"].overall == 25
    assert (
        scores["engineering"]
        .components["repository_organization"]
        .score
        == 10
    )
    assert scores["recruiter"].components["readme"].score == 15


def test_recommendations_prioritize_high_severity_findings():
    engineering_findings = [
        {
            "id": "ENG-001",
            "severity": "medium",
            "title": "Add automated tests",
            "recommendation": "Add tests for critical application paths.",
            "explanation": "No test files were detected.",
        },
    ]
    recruiter_findings = [
        {
            "id": "REC-FIND-001",
            "severity": "high",
            "title": "Improve project documentation",
            "recommendation": "Document setup and usage.",
            "explanation": "The repository needs clearer setup guidance.",
        },
    ]

    recommendations = generate_recommendations(
        engineering_findings,
        recruiter_findings,
    )

    assert recommendations[0]["priority"] == "high"
    assert recommendations[0]["finding_ids"] == ["REC-FIND-001"]
    assert recommendations[1]["priority"] == "medium"
    assert recommendations[1]["finding_ids"] == ["ENG-001"]


def test_recommendations_are_empty_without_findings():
    assert generate_recommendations([], []) == []


def test_recommendations_reject_unknown_severity():
    findings = [
        {
            "id": "ENG-001",
            "severity": "urgent",
            "title": "Review configuration",
            "recommendation": "Inspect the configuration.",
            "explanation": "A review is required.",
        },
    ]

    with pytest.raises(ValueError, match="Unsupported finding severity"):
        generate_recommendations(findings, [])


def test_testing_score_rationale_only_claims_test_file_presence():
    evidence = [
        {
            "category": "testing",
            "metric": "test_file",
            "value": "tests/test_app.py",
        }
    ]

    scores = calculate_repository_scores(evidence)
    rationale = scores["engineering"].components["testing"].rationale.lower()

    assert "test files were detected" in rationale
    assert "coverage" not in rationale
    assert "test quality" not in rationale


def test_ci_score_rationale_does_not_claim_workflow_success():
    evidence = [
        {
            "category": "ci_cd",
            "metric": "configuration_file",
            "value": ".github/workflows/ci.yml",
        }
    ]

    scores = calculate_repository_scores(evidence)
    rationale = scores["engineering"].components["ci_cd"].rationale.lower()

    assert "configuration was detected" in rationale
    assert "workflow passed" not in rationale
    assert "ci succeeded" not in rationale


def test_readme_score_rationale_only_claims_readme_presence():
    evidence = [
        {
            "category": "documentation",
            "metric": "documentation_file",
            "value": "README.md",
        }
    ]

    scores = calculate_repository_scores(evidence)
    rationale = scores["recruiter"].components["readme"].rationale.lower()

    assert "readme.md was detected" in rationale
    assert "comprehensive documentation" not in rationale
    assert "documentation quality was verified" not in rationale


@pytest.mark.parametrize("readme,tests", [(False, False), (True, False), (False, True), (True, True)])
def test_planned_checks_match_snapshot(readme, tests):
    from backend.app.evidence_analyzer import analyze_repository_evidence
    from backend.app.github_loader import RepositoryFile, RepositorySnapshot

    files = [RepositoryFile("main.py", 1, "x")]
    if readme:
        files.append(RepositoryFile("README.md", 1, " "))
    if tests:
        files.append(RepositoryFile("test_app.py", 0, ""))
    snapshot = RepositorySnapshot("owner", "repo", "main", files)
    review = ReviewResult(summary="Review completed.", findings=[])
    with (
        patch("backend.app.graph.build_repository_snapshot", return_value=snapshot),
        patch("backend.app.graph.review_engineering", return_value=review),
        patch("backend.app.graph.review_recruiter", return_value=review),
    ):
        result = analysis_graph.invoke({"repository_url": "https://github.com/owner/repo"})

    assert result["evidence"] == analyze_repository_evidence(snapshot)
    metrics = [item["metric"] for item in result["evidence"]]
    assert metrics.count("readme_nonempty") == int(readme)
    assert metrics.count("nonempty_test_file_count") == int(tests)
    assert result["report"]["engineering_scores"]["overall"] == 0
    assert result["report"]["recruiter_scores"]["overall"] == 0

    trace = result["report"]["agent_trace"]
    steps = {event["step"]: event for event in trace}
    assert len(trace) == len(steps) == 11
    assert steps["hygiene"]["status"] == "completed"
    assert steps["python_metrics"]["status"] == "completed"
    assert trace[-1]["step"] == "build_analysis_report"
    for name, ran in (("readme", readme), ("test_content", tests)):
        assert steps[name]["status"] == ("completed" if ran else "skipped")
        assert bool(steps[name]["reason"]) == (not ran)
    assert all(event["duration_ms"] >= 0 for event in trace)


def test_hygiene_score_is_limited_to_observed_checks():
    facts = {"root_gitignore": True, "tracked_env": True, "dependency_lock": True,
             "security_policy": True, "possible_literal_files": 1}
    evidence = [{"category": "security", "metric": "static_hygiene", "value": facts}]
    assert calculate_repository_scores(evidence)["security"].overall == 60
    facts.update(tracked_env=False, possible_literal_files=0)
    assert calculate_repository_scores(evidence)["security"].overall == 100
    assert calculate_repository_scores([])["security"].overall == 0


@pytest.mark.parametrize("headers, expected", [
    ({"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1700000000"}, "2023-11-14 22:13:20 UTC"),
    ({"retry-after": "45"}, "45 seconds"),
    ({"retry-after": "untrusted"}, "Try later"),
])
def test_github_limit_only_reports_validated_retry_details(headers, expected):
    from backend.app.graph import _rate_limit_message

    message = _rate_limit_message(headers)
    assert expected in message
    assert "untrusted" not in message


def test_report_avoids_count_inferences_and_duplicate_setup_actions(monkeypatch):
    from backend.app.github_loader import RepositoryFile, RepositorySnapshot
    from backend.app.evidence_analyzer import analyze_repository_evidence

    snapshot = RepositorySnapshot("demo", "sample", "main", [
        RepositoryFile(".github/workflows/ci.yml", 15, "run: npm test"),
        RepositoryFile("app.test.js", 5, "test()"),
        RepositoryFile("frontend/README.md", 4, "Demo"),
    ])
    facts = {item["metric"]: item for item in analyze_repository_evidence(snapshot)}
    assert facts["root_readme_inspected"]["value"] is False

    def response(role):
        third = "static_hygiene" if role == "ENG" else "analyzable_file_count"
        metrics = ["configuration_count", "test_setup", third]
        return ReviewResult(summary="Basic test coverage and minimal CI.", findings=[
            dict(id=f"{role}-{i}", category=facts[key]["category"], severity="low",
                 title=key, explanation="Observed in snapshot.", evidence=[facts[key]],
                 recommendation="Check the project.")
            for i, key in enumerate(metrics)
        ])

    monkeypatch.setattr("backend.app.graph.build_repository_snapshot", lambda _: snapshot)
    with (
        patch("backend.app.graph.review_engineering", return_value=response("ENG")),
        patch("backend.app.graph.review_recruiter", return_value=response("REC")),
    ):
        report = analysis_graph.invoke({"repository_url": "https://github.com/demo/sample"})["report"]
    reviews = [report["engineering_review"], report["recruiter_review"]]
    findings = [f for review in reviews for f in review["findings"]]
    assert sorted(f["evidence"][0]["metric"] for f in findings) == [
        "root_readme_inspected", "static_hygiene", "test_setup"
    ]
    assert all("basic test coverage" not in r["summary"].lower() for r in reviews)
    assert all("minimal ci" not in r["summary"].lower() for r in reviews)
    assert len(report["recommendations"]) == 3
    assert {a["finding_ids"][0] for a in report["recommendations"]} == {f["id"] for f in findings}


def test_root_readme_signal_is_explicit_when_inspected():
    from backend.app.github_loader import RepositoryFile, RepositorySnapshot
    from backend.app.evidence_analyzer import structure_evidence

    facts = structure_evidence(RepositorySnapshot("demo", "sample", "main", [
        RepositoryFile("Readme.md", 0, "")
    ]))
    assert any(f["metric"] == "root_readme_inspected" and f["value"] is True for f in facts)


def test_configured_tests_without_ci_do_not_require_a_package_script():
    from backend.app.graph import _report_review
    from backend.app.schemas import ReviewResult

    facts = [{"category": "testing", "metric": "test_setup", "value": {
        "config": True, "package_script": False, "ci_command_marker": False,
    }}]
    review = ReviewResult(summary="Example", findings=[dict(
        id="REC-001", category="testing", severity="low", title="Test setup",
        explanation="Test configuration present.", recommendation="Add a package script.",
        evidence=facts,
    )])
    result = _report_review(review, facts, "recruiter").findings[0]
    assert "CI" in result.recommendation
    assert "package script" not in result.recommendation
    assert result.evidence == review.findings[0].evidence


def test_hygiene_checklist_does_not_inherit_unverified_critical_severity():
    from backend.app.graph import _report_review
    from backend.app.schemas import ReviewResult

    for locked, expected in ((True, "low"), (False, "medium")):
        facts = [{"category": "security", "metric": "static_hygiene", "value": {
            "root_gitignore": True, "tracked_env": False, "possible_literal_files": 0,
            "security_policy": False, "dependency_lock": locked,
        }}]
        review = ReviewResult(summary="Example", findings=[dict(
            id="ENG-001", category="security", severity="critical", title="Check policy",
            explanation="No policy found.", recommendation="Check the policy.", evidence=facts,
        )])
        result = _report_review(review, facts, "engineering")
        assert result.findings[0].severity.value == expected
