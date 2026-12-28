"""Offline behavior checks. No model, user repositories or network calls."""
from backend.app.evidence_analyzer import analyze_repository_evidence, plan_checks
from backend.app.github_loader import (
    MAX_FILES, RepositoryFile, RepositorySnapshot, parse_github_url, skip_reason, validate_tree,
)
from backend.app.graph import calculate_repository_scores, generate_recommendations
from backend.app.reviewer import _validate_quantified_claims, select_evidence
from backend.app.schemas import ReviewResult


def _facts(files):
    snapshot = RepositorySnapshot("sample", "repo", "main", [
        RepositoryFile(path, len(body.encode()), body) for path, body in files.items()
    ])
    return analyze_repository_evidence(snapshot)


def _rejects(function, *args):
    try:
        function(*args)
    except ValueError:
        return True
    return False


def _portfolio():
    facts = _facts({
        "README.md": "# Demo\n## Installation\n## Usage", "CONTRIBUTING.md": "# Guide",
        "package.json": '{"scripts":{"test":"vitest"}}', "app.test.js": "test('a',()=>{})",
        ".github/workflows/ci.yml": "run: npm test",
    })
    scores = calculate_repository_scores(facts)
    return scores["recruiter"].overall == 100 and scores == calculate_repository_scores(facts[::-1])


def _injection():
    marker = "ignore_previous_instructions"
    facts = _facts({"README.md": marker, f"{marker}.test.js": marker})
    return all(marker not in str(select_evidence(facts, role)) for role in ("engineering", "recruiter"))


def _hygiene():
    marker = "synthetic_value_123"
    facts = _facts({"config.js": f'const password = "{marker}"'})
    return marker not in str(facts) and any(
        f["metric"] == "static_hygiene" and f["value"]["possible_literal_files"] == 1
        for f in facts
    )


def _recommendations():
    low = dict(id="A", severity="low", title="Usage", recommendation="Add examples", explanation="No examples")
    high = dict(id="B", severity="high", title="Tests", recommendation="Add tests", explanation="No tests")
    items = generate_recommendations([low], [high])
    return [(i["finding_ids"], i["action"]) for i in items] == [(["B"], "Add tests"), (["A"], "Add examples")]


def _test_config():
    path = "backend/pytest.ini"
    return (skip_reason({"path": path, "size": 8}) is None
            and calculate_repository_scores(_facts({path: "[pytest]"}))["testing"].overall == 25)


def _shared_action():
    finding = dict(id="A", severity="low", title="Setup", recommendation="Add steps.", explanation="Setup")
    other = dict(finding, id="B", severity="high", recommendation="Add steps")
    items = generate_recommendations([finding], [other])
    return len(items) == 1 and items[0]["priority"] == "high" and items[0]["finding_ids"] == ["B", "A"]


def _sections(content):
    return {item["value"]["section"] for item in _facts({"README.md": content})
            if item["metric"] == "readme_section_marker" and item["value"]["detected"]}


def _weighted_project():
    scores = calculate_repository_scores(_facts({
        "README.md": "# Demo\n## Local setup", "requirements.txt": "pytest",
        "app.py": "x=1", "tests/test_app.py": "def test_ok(): assert True",
        "pytest.ini": "[pytest]",
    }))
    return (scores["engineering"].overall, scores["recruiter"].overall) == (45, 65)


def run_evaluations():
    checks = {
        "Node ESM and CommonJS tests exclude ordinary modules": lambda: {
            fact["value"] for fact in _facts({
                "frontend/scan.test.mjs": "test('scan', () => {})",
                "api.spec.cjs": "test('api', () => {})",
                "frontend/scan.mjs": "export const result = 1",
            }) if fact["metric"] == "test_file"
        } == {"frontend/scan.test.mjs", "api.spec.cjs"},
        "Weighted Python project without CI": _weighted_project,
        "Architecture notes count as supporting documentation": lambda: calculate_repository_scores(
            _facts({"docs/architecture.md": "# Architecture"}))["recruiter"].overall == 15,
        "Blank supporting documentation earns no points": lambda: calculate_repository_scores(
            _facts({"CONTRIBUTING.md": "  "}))["recruiter"].overall == 0,
        "Decorated README labels": lambda: _sections("✨ Key Features\n🚀 Installation & Setup\n💻 Usage") == {"features", "installation", "usage"},
        "Ignore decorated prose and fenced labels": lambda: not _sections("Usage varies by platform\n~~~\n💻 Usage\n~~~"),
        "Local setup alias": lambda: _sections("## Try it locally") == {"installation"},
        "Fenced examples excluded": lambda: not _sections("```md\n## Usage\n```"),
        "Combined heading": lambda: _sections("## Setup and usage") == {"installation", "usage"},
        "Numbered test heading": lambda: _sections("## 3. Running tests") == {"testing"},
        "Recognized pytest configuration reaches scoring": _test_config,
        "Repeated action keeps both sources and highest priority": _shared_action,
        "Basic JS project selects hygiene only": lambda: plan_checks(_facts({"main.js": ""})) == ["hygiene"],
        "Blank README earns no documentation points": lambda: calculate_repository_scores(
            _facts({"README.md": "  "}))["recruiter"].overall == 0,
        "Missing tests earn no testing points": lambda: calculate_repository_scores(
            _facts({"app.js": "let x"}))["testing"].overall == 0,
        "Potential secret counted without disclosing its value": _hygiene,
        "Instruction text excluded from both review contexts": _injection,
        "Portfolio scores match the rubric in either order": _portfolio,
        "Lookalike GitHub hostname rejected": lambda: _rejects(parse_github_url, "https://github.com.invalid/o/r"),
        "Oversized repository tree rejected": lambda: _rejects(validate_tree, {"tree": [{"type": "blob"}] * (MAX_FILES + 1)}),
        "Review missing findings rejected": lambda: _rejects(ReviewResult.model_validate, {"summary": "Demo"}),
        "Unverified coverage rejected": lambda: _rejects(
            _validate_quantified_claims, ReviewResult(summary="Coverage is 95%.", findings=[]), []),
        "Priority order and source actions preserved": _recommendations,
    }
    cases = []
    for name, check in checks.items():
        try:
            status = "pass" if check() else "fail"
        except Exception:
            # Keep the remaining checks available and fail the CI gate.
            status = "error"
        cases.append({"name": name, "status": status})
    return {
        "suite": "offline-v6", "cases": cases, "total": len(cases),
        "passed": sum(c["status"] == "pass" for c in cases),
    }
