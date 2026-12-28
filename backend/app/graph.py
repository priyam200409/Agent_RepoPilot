
import re
from datetime import datetime, timezone
from time import perf_counter
from typing import TypedDict

import httpx

from langgraph.graph import END, START, StateGraph

from backend.app.evidence_analyzer import CHECKS, plan_checks, structure_evidence
from backend.app.github_loader import (
    RepositorySnapshot,
    build_repository_snapshot,
)
from backend.app.reviewer import review_engineering, review_recruiter
from backend.app.schemas import (
    AnalysisReport,
    EvidenceReference,
    Finding,
    Severity,
    Priority,
    ReviewResult,
    ReviewScores,
    ScoreComponent,
    TraceEvent,
)


class RepositoryLoadError(Exception):
    """Raised when a GitHub repository cannot be loaded."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


class AnalysisState(TypedDict):
    repository_url: str
    snapshot: RepositorySnapshot | None
    evidence: list[dict]
    plan: list[str]
    agent_trace: list[TraceEvent]
    review_usage: dict
    engineering_review: dict | None
    recruiter_review: dict | None
    findings: list[dict]
    recruiter_findings: list[dict]
    scores: dict
    recommendations: list[dict]
    report: dict | None
    status: str


def initialize_analysis(state: AnalysisState) -> dict:
    return {
        "status": "initializing",
        "agent_trace": [],
        "review_usage": {},
        "snapshot": None,
        "evidence": [],
        "engineering_review": None,
        "recruiter_review": None,
        "findings": [],
        "recruiter_findings": [],
        "scores": {},
        "recommendations": [],
        "report": None,
    }


def _rate_limit_message(headers):
    message = "GitHub rate limit reached."
    delay = headers.get("retry-after", "")
    if delay.isascii() and delay.isdecimal() and len(delay) <= 8:
        return f"{message} Retry after {delay} seconds."
    reset = headers.get("x-ratelimit-reset", "")
    if headers.get("x-ratelimit-remaining") == "0" and len(reset) <= 10 and reset.isdecimal():
        when = datetime.fromtimestamp(int(reset), timezone.utc)
        return f"{message} Retry after {when:%Y-%m-%d %H:%M:%S} UTC."
    return f"{message} Try later."


def load_repository(state: AnalysisState) -> dict:
    try:
        snapshot = build_repository_snapshot(state["repository_url"])

    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 429 or (
            exc.response.status_code == 403 and (
                exc.response.headers.get("x-ratelimit-remaining") == "0"
                or "retry-after" in exc.response.headers
            )
        ):
            raise RepositoryLoadError(_rate_limit_message(exc.response.headers), 429) from exc
        if exc.response.status_code == 401:
            raise RepositoryLoadError("GitHub authentication failed. Check the server configuration.", 502) from exc
        if exc.response.status_code == 404:
            raise RepositoryLoadError(
                "GitHub repository not found"
            ) from exc

        raise RepositoryLoadError(
            "GitHub API request failed",
            status_code=502,
        ) from exc

    except httpx.TimeoutException as exc:
        raise RepositoryLoadError("GitHub request timed out. Try again later.", 504) from exc

    except httpx.RequestError as exc:
        raise RepositoryLoadError(
            "Unable to connect to GitHub",
            status_code=502,
        ) from exc

    except ValueError as exc:
        message = str(exc)
        if message not in {
            "GitHub repository not found", "Only public GitHub repositories are supported",
            "URL must be a valid GitHub URL", "URL must point to a GitHub repository",
            "URL contains an invalid repository name", "Repository tree is too large to analyze safely",
        }:
            if "file limit" in message or "content-size limit" in message:
                message = "Repository exceeds the file or content limit. Try a smaller project."
            else:
                message = "Could not read the repository snapshot. Check file sizes and encoding."
        raise RepositoryLoadError(message) from exc

    if not snapshot.files:
        raise RepositoryLoadError(
            "No supported files were available for analysis in this repository."
        )

    return {
        "snapshot": snapshot,
        "status": "repository_loaded",
    }


def plan_analysis(state: AnalysisState) -> dict:
    snapshot = state["snapshot"]
    if snapshot is None:
        raise ValueError("Repository snapshot is required")
    evidence = structure_evidence(snapshot)
    return {"evidence": evidence, "plan": plan_checks(evidence)}


def next_check(state: AnalysisState) -> str:
    return state["plan"][0] if state["plan"] else "engineering_review"


def check_node(name: str):
    def run(state: AnalysisState) -> dict:
        facts = CHECKS[name](state["snapshot"])
        return {"evidence": state["evidence"] + facts, "plan": state["plan"][1:]}

    return run


def _report_review(review, facts, role):
    """Keep checklist observations precise and avoid repeating them across roles."""
    by_metric = {item["metric"]: item for item in facts}
    setup = by_metric.get("test_setup")
    readme = by_metric.get("root_readme_inspected")
    ci_marker_only = bool(setup and setup["value"] == {
        "config": False, "package_script": False, "ci_command_marker": True
    })
    missing_guide = bool(readme and readme["value"] is False)
    kept = []
    for finding in review.findings:
        metrics = {ref.metric for ref in finding.evidence}
        text = " ".join((finding.title, finding.explanation, finding.recommendation))
        if (
            metrics <= {"configuration_count", "analyzable_file_count"}
            or _unsupported_inference(text)
            or (ci_marker_only and metrics == {"test_setup"})
            or metrics == {"root_readme_inspected"}
        ):
            continue
        if metrics == {"test_setup"} and setup:
            signals = setup["value"]
            if signals.get("config") and signals.get("ci_command_marker") is False:
                finding = finding.model_copy(update={
                    "title": "Check how tests run in CI",
                    "explanation": "A test configuration was detected. No recognized CI test command was found in the inspected files.",
                    "recommendation": "Check the existing CI steps for your test runner. If tests are not automated, add the verified local test command to CI.",
                })
        if metrics == {"static_hygiene"}:
            flags = by_metric["static_hygiene"]["value"]
            if (flags.get("root_gitignore") is True and flags.get("tracked_env") is False
                    and flags.get("possible_literal_files") == 0 and flags.get("security_policy") is False):
                lock = flags.get("dependency_lock") is False
                finding = finding.model_copy(update={
                    "severity": Severity.MEDIUM if lock else Severity.LOW,
                    "title": "Check security reporting and dependency locking" if lock else "Check security reporting guidance",
                    "explanation": "The snapshot did not show a recognized security policy"
                                   + (" or dependency lock file." if lock else "."),
                    "recommendation": "Check for an organization-wide policy before adding SECURITY.md."
                                      + (" Verify dependency pins and add a lock file if needed." if lock else ""),
                })
        # A missing heading is not proof that instructions are absent.
        if "readme_section_marker" in metrics:
            if role != "recruiter":
                continue
            markers = [fact for fact in facts if fact["metric"] == "readme_section_marker"
                       and fact["value"]["detected"] is False]
            if not markers or any(f.title == "Check README navigation" for f in kept):
                continue
            labels = ", ".join(m["value"]["section"] for m in markers)
            finding = Finding(
                id=finding.id, category="documentation", severity="low",
                title="Check README navigation",
                explanation=f"Unrecognized headings in the inspected sample: {labels}. "
                            "Instructions may appear under other headings.",
                recommendation="Check existing instructions before adding headings or links.",
                evidence=markers,
            )
        if metrics == {"test_file_count", "test_setup"} and (
            by_metric.get("test_file_count", {}).get("value") == 0
        ):
            finding = finding.model_copy(update={
                "title": "Verify test discovery",
                "explanation": "No matching test files were detected in the inspected snapshot.",
                "recommendation": "Check excluded paths and discovery rules. If needed, add a smoke test and document its command.",
            })
        kept.append(finding)

    used = {f.id for f in kept}

    def checklist_id(prefix):
        return next(f"{prefix}-{i}" for i in range(3) if f"{prefix}-{i}" not in used)

    if (len(kept) < 3 and role == "engineering" and ci_marker_only
            and not any(f.category == "testing" for f in kept)):
        kept.append(Finding(
            id=checklist_id("ENG-SETUP"), category="testing", severity="low",
            title="Verify local and CI test commands agree",
            explanation="A test command was detected in CI. The snapshot showed no "
                        "recognized test configuration or package test script.",
            recommendation="Compare documented test commands with CI. Update the guide only if they differ or a command is missing.",
            evidence=[setup],
        ))
    if (len(kept) < 3 and role == "recruiter" and missing_guide
            and not any(f.category == "documentation" for f in kept)):
        kept.append(Finding(
            id=checklist_id("REC-README"), category="documentation", severity="medium",
            title="Check the root README.md",
            explanation="The inspected files did not include a root README.md. "
                        "Documentation may exist elsewhere or in skipped files.",
            recommendation="Check skipped files first. If the project lacks a root guide, "
                           "add a short overview, setup instructions and a usage example.",
            evidence=[readme],
        ))
    # A free-form model summary has no citations. Derive it from inspected facts.
    if role == "engineering":
        counts = {k: v["value"] for k, v in by_metric.items()}
        summary = (
            f"Nonempty test candidates: {counts.get('nonempty_test_file_count', 0)}. "
            f"CI configurations: {counts.get('configuration_count', 0)}. "
            "Tests were not run and coverage was not measured."
        )
    elif missing_guide:
        summary = "No root README.md was inspected. Check skipped files before adding one."
    elif by_metric.get("readme_nonempty", {}).get("value") is False:
        summary = "The inspected root README.md sample was empty."
    else:
        sections = sorted(
            f["value"]["section"] for f in facts
            if f["metric"] == "readme_section_marker" and f["value"]["detected"]
        )
        summary = ("README headings detected: " + ", ".join(sections) + "."
                   if sections else "No recognized setup, usage, feature or testing headings in the README sample.")
    return review.model_copy(update={"summary": summary, "findings": kept})


def _unsupported_inference(text):
    return bool(re.search(
        r"\b(?:basic|some|limited|good|high|poor|low|adequate|strong|extensive|minimal)"
        r"\s+(?:test|code) coverage\b|\b(?:minimal|weak|limited|poor) ci\b"
        r"|\b(?:rely|relies|relying) (?:only|solely) on (?:a )?ci\b",
        text, re.I,
    ))


def engineering_review(state: AnalysisState) -> dict:
    review = review_engineering(state["evidence"])
    review = _report_review(review, state["evidence"], "engineering")
    return {
        "review_usage": {**state.get("review_usage", {}), "engineering": review._usage}
        if review._usage else state.get("review_usage", {}),
        "engineering_review": review.model_dump(mode="json"),
        "findings": [
            finding.model_dump(mode="json")
            for finding in review.findings
        ],
        "status": "engineering_review_completed",
    }


def recruiter_review(state: AnalysisState) -> dict:
    review = review_recruiter(state["evidence"])
    review = _report_review(review, state["evidence"], "recruiter")
    return {
        "review_usage": {**state.get("review_usage", {}), "recruiter": review._usage}
        if review._usage else state.get("review_usage", {}),
        "recruiter_review": review.model_dump(mode="json"),
        "recruiter_findings": [
            finding.model_dump(mode="json")
            for finding in review.findings
        ],
        "status": "recruiter_review_completed",
    }


def _has_metric(
    evidence: list[dict],
    category: str,
    metric: str,
) -> bool:
    return any(
        item.get("category") == category
        and item.get("metric") == metric
        for item in evidence
    )


def _has_documentation(
    evidence: list[dict],
    filename: str,
) -> bool:
    return any(
        item.get("category") == "documentation"
        and item.get("metric") == "documentation_file"
        and item.get("value") == filename
        for item in evidence
    )


def _build_review_scores(
    criteria: dict[str, tuple[int, bool, str, str]],
) -> ReviewScores:
    components = {}

    for name, (
        weight,
        met,
        positive_reason,
        missing_reason,
    ) in criteria.items():
        points = weight if met else 0
        reason = positive_reason if met else missing_reason

        components[name] = ScoreComponent(
            score=points,
            rationale=(
                f"{reason} Earned {points} of {weight} "
                "possible points."
            ),
        )

    return ReviewScores(
        overall=sum(
            component.score
            for component in components.values()
        ),
        components=components,
    )


def calculate_repository_scores(
    evidence: list[dict],
) -> dict[str, ReviewScores]:
    """Calculate reproducible scores from repository evidence."""

    file_count = next(
        (
            item.get("value", 0)
            for item in evidence
            if item.get("category") == "repository"
            and item.get("metric") == "analyzable_file_count"
        ),
        0,
    )

    has_tests = _has_metric(evidence, "testing", "test_file")
    for item in evidence:
        if item.get("metric") == "nonempty_test_file_count" and item.get("value") == 0:
            has_tests = False
    has_ci = _has_metric(evidence, "ci_cd", "configuration_file")
    has_dependencies = _has_metric(
        evidence,
        "dependencies",
        "dependency_file",
    )
    has_container = _has_metric(
        evidence,
        "containerization",
        "configuration_file",
    )
    has_readme = _has_documentation(evidence, "README.md")
    if any(item.get("metric") == "readme_nonempty" and item.get("value") is False
           for item in evidence):
        has_readme = False
    has_additional_docs = (
        _has_documentation(evidence, "CONTRIBUTING.md")
        or _has_documentation(evidence, "CHANGELOG.md")
        or _has_documentation(evidence, "docs/architecture.md")
    )
    has_organized_repository = (
        isinstance(file_count, int)
        and not isinstance(file_count, bool)
        and file_count >= 5
    )

    facts = {(e["category"], e["metric"]): e["value"] for e in evidence}
    setup = facts.get(("testing", "test_setup"), {})
    hygiene = facts.get(("security", "static_hygiene"), {})
    testing = _build_review_scores({
        "nonempty_test_files": (
            40, has_tests and facts.get(("testing", "nonempty_test_file_count"), 0) > 0,
            "Nonempty test candidates detected.", "No nonempty test candidates observed.",
        ),
        "configuration": (
            25, bool(setup.get("config") or setup.get("package_script")),
            "Test configuration or script detected.", "No supported test setup detected.",
        ),
        "ci_test_command": (
            35, bool(setup.get("ci_command_marker")),
            "Test command marker detected in CI.", "No supported test command detected in CI.",
        ),
    })
    security = _build_review_scores({
        "ignore_file": (
            20, hygiene.get("root_gitignore") is True,
            "Root .gitignore detected.", "No root .gitignore observed.",
        ),
        "reporting_policy": (
            20, hygiene.get("security_policy") is True,
            "SECURITY.md detected.", "No security policy file observed.",
        ),
        "dependency_lock": (
            20, hygiene.get("dependency_lock") is True,
            "Lockfile detected.", "No recognized lockfile observed.",
        ),
        "environment_files": (
            20, hygiene.get("tracked_env") is False,
            "No non-template .env filenames observed.", "Check tracked environment filenames.",
        ),
        "literal_check": (
            20, hygiene.get("possible_literal_files") == 0,
            "No matching literal assignments in checked files.",
            "Review possible credential assignments or missing scan data.",
        ),
    })

    sections = {
        e["value"]["section"] for e in evidence
        if e["category"] == "documentation" and e["metric"] == "readme_section_marker"
        and e["value"]["detected"] is True
    }
    engineering = _build_review_scores({
        "test_automation": (
            15, has_tests and bool(setup.get("ci_command_marker")),
            "Test files and a CI test command marker were detected.",
            "Test files and a CI test command were not both observed.",
        ),
        "testing": (
            15,
            has_tests,
            "Test files were detected.",
            "No nonempty test files were detected in the snapshot.",
        ),
        "ci_cd": (
            25,
            has_ci,
            "CI/CD configuration was detected.",
            "No supported CI/CD configuration was detected.",
        ),
        "dependency_management": (
            20,
            has_dependencies,
            "A recognized dependency manifest was detected.",
            "No recognized dependency manifest was detected.",
        ),
        "containerization": (
            15,
            has_container,
            "Container configuration was detected.",
            "No supported container configuration was detected.",
        ),
        "repository_organization": (
            10,
            has_organized_repository,
            "At least five analyzable files were detected.",
            "Fewer than five analyzable files were detected.",
        ),
    })

    recruiter = _build_review_scores({
        "readme": (
            15,
            has_readme,
            "README.md was detected.",
            "A nonempty root README.md was not detected in the snapshot.",
        ),
        "installation": (
            10, has_readme and "installation" in sections,
            "Setup heading detected.", "No recognized setup heading in the README sample.",
        ),
        "usage": (
            10, has_readme and "usage" in sections,
            "Usage heading detected.", "No recognized usage heading in the README sample.",
        ),
        "additional_documentation": (
            15,
            has_additional_docs,
            "Additional project documentation was detected.",
            "No contributor guide, changelog or docs/architecture.md detected.",
        ),
        "dependency_manifest": (
            15,
            has_dependencies,
            "A recognized dependency manifest was detected.",
            "No recognized dependency manifest was detected.",
        ),
        "testing_visibility": (
            15,
            has_tests,
            "Test files were detected.",
            "No nonempty test files were detected in the snapshot.",
        ),
        "ci_cd_visibility": (
            10,
            has_ci,
            "CI/CD configuration was detected.",
            "No supported CI/CD configuration was detected.",
        ),
        "repository_organization": (
            10,
            has_organized_repository,
            "At least five analyzable files were detected.",
            "Fewer than five analyzable files were detected.",
        ),
    })

    return {
        "security": security,
        "testing": testing,
        "engineering": engineering,
        "recruiter": recruiter,
    }


def calculate_scores(state: AnalysisState) -> dict:
    scores = calculate_repository_scores(state["evidence"])

    return {
        "scores": {
            name: score.model_dump(mode="json")
            for name, score in scores.items()
        },
        "status": "scoring_completed",
    }


def generate_recommendations(
    engineering_findings: list[dict],
    recruiter_findings: list[dict],
) -> list[dict]:
    priority_by_severity = {
        "critical": Priority.HIGH,
        "high": Priority.HIGH,
        "medium": Priority.MEDIUM,
        "low": Priority.LOW,
        "info": Priority.LOW,
    }
    recommendations = []

    for index, finding in enumerate(
        [*engineering_findings, *recruiter_findings],
        start=1,
    ):
        severity = str(finding["severity"]).lower()

        if severity not in priority_by_severity:
            raise ValueError(
                f"Unsupported finding severity: {severity}"
            )

        recommendations.append({
            "id": f"REC-{index:03d}",
            "priority": priority_by_severity[severity].value,
            "title": finding["title"],
            "action": finding["recommendation"],
            "rationale": finding["explanation"],
            "finding_ids": [finding["id"]],
        })

    priority_rank = {"high": 0, "medium": 1, "low": 2}

    grouped = {}
    for item in sorted(recommendations, key=lambda r: priority_rank[r["priority"]]):
        key = " ".join(item["action"].casefold().split()).rstrip(".")
        if key in grouped:
            grouped[key]["finding_ids"].extend(item["finding_ids"])
        else:
            grouped[key] = item
    return list(grouped.values())


def build_recommendations(state: AnalysisState) -> dict:
    return {
        "recommendations": generate_recommendations(
            state["findings"],
            state["recruiter_findings"],
        ),
        "status": "recommendations_generated",
    }


def build_analysis_report(state: AnalysisState) -> dict:
    snapshot = state["snapshot"]
    if snapshot is None:
        raise ValueError("Repository snapshot is required")

    scores = state["scores"]
    engineering_scores = ReviewScores.model_validate(
        scores["engineering"]
    )
    recruiter_scores = ReviewScores.model_validate(
        scores["recruiter"]
    )

    report = AnalysisReport(
        review_usage=state.get("review_usage", {}),
        repository_url=state["repository_url"],
        repository_name=snapshot.repository,
        inspection_scope={
            "inspected": len(snapshot.files),
            "skipped": getattr(snapshot, "skipped", {}),
        },
        engineering_review=ReviewResult.model_validate(
            state["engineering_review"]
        ),
        recruiter_review=ReviewResult.model_validate(
            state["recruiter_review"]
        ),
        security_scores=scores["security"],
        testing_scores=scores["testing"],
        engineering_scores=engineering_scores,
        recruiter_scores=recruiter_scores,
        overall_score=(
            engineering_scores.overall
            + recruiter_scores.overall
            + 1
        ) // 2,
        recommendations=state["recommendations"],
        evidence=[
            EvidenceReference.model_validate(item)
            for item in state["evidence"]
        ],
        status="completed",
    )

    return {
        "report": report.model_dump(mode="json"),
        "status": "completed",
    }


SKIP_REASONS = {
    "python_metrics": "No Python files in snapshot",
    "readme": "No root README.md in snapshot",
    "test_content": "No test files in snapshot",
}


def traced(name, node):
    def run(state: AnalysisState) -> dict:
        start = perf_counter()
        update = node(state)
        elapsed = round((perf_counter() - start) * 1000)
        trace = [*state["agent_trace"], TraceEvent(
            step=name, status="completed", duration_ms=elapsed,
        )]
        if name == "plan_analysis":
            for step, reason in SKIP_REASONS.items():
                if step not in update["plan"]:
                    trace.append(TraceEvent(
                        step=step, status="skipped", reason=reason, duration_ms=0,
                    ))
        if name == "build_analysis_report":
            update["report"]["agent_trace"] = [event.model_dump() for event in trace]
        return {**update, "agent_trace": trace}

    return run


def build_analysis_graph():
    graph = StateGraph(AnalysisState)
    graph.add_node("initialize_analysis", initialize_analysis)
    for node in (
        load_repository, plan_analysis, engineering_review, recruiter_review,
        calculate_scores, build_recommendations, build_analysis_report,
    ):
        graph.add_node(node.__name__, traced(node.__name__, node))
    for name in CHECKS:
        graph.add_node(name, traced(name, check_node(name)))

    graph.add_edge(START, "initialize_analysis")
    graph.add_edge("initialize_analysis", "load_repository")
    graph.add_edge("load_repository", "plan_analysis")
    for name in ("plan_analysis", *CHECKS):
        graph.add_conditional_edges(name, next_check, [*CHECKS, "engineering_review"])
    graph.add_edge("engineering_review", "recruiter_review")
    graph.add_edge("recruiter_review", "calculate_scores")
    graph.add_edge("calculate_scores", "build_recommendations")
    graph.add_edge("build_recommendations", "build_analysis_report")
    graph.add_edge("build_analysis_report", END)

    return graph.compile()


analysis_graph = build_analysis_graph()
