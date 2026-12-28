
import json
import re
from pathlib import PurePosixPath

from backend.app.github_loader import RepositorySnapshot
from backend.app.python_metrics import python_evidence


DEPENDENCY_FILES = {
    "requirements.txt",
    "pyproject.toml",
    "package.json",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "go.mod",
    "Cargo.toml",
}

TEST_MARKERS = {
    "test",
    "tests",
    "__tests__",
}

TEST_FILE_SUFFIXES = (
    ".test.mjs", ".spec.mjs", ".test.cjs", ".spec.cjs",
    ".test.js",
    ".test.jsx",
    ".test.ts",
    ".test.tsx",
    ".spec.js",
    ".spec.jsx",
    ".spec.ts",
    ".spec.tsx",
)

DOCUMENTATION_FILES = {
    "README.md",
    "CONTRIBUTING.md",
    "CHANGELOG.md",
    "docs/architecture.md",
}

CONTAINER_FILES = {
    "Dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
}

MAX_README_CHARS = 20_000

README_MARKERS = {
    "installation": (
        "installation",
        "install",
        "getting started",
        "setup",
        "set up", "try it locally", "local development", "local setup",
        "installation and setup", "installation guide", "run locally",
    ),
    "usage": (
        "usage",
        "how to use",
        "example",
        "examples",
        "quick start",
        "quickstart", "how to run", "running the app", "usage examples",
    ),
    "features": (
        "features",
        "key features",
        "functionality", "core features", "project features",
    ),
    "testing": (
        "testing",
        "run tests",
        "running tests",
        "test suite", "how to run tests", "running the tests",
    ),
}


def analyze_repository_evidence(
    snapshot: RepositorySnapshot,
) -> list[dict]:
    evidence = structure_evidence(snapshot)
    for step in plan_checks(evidence):
        evidence.extend(CHECKS[step](snapshot))
    return evidence


def structure_evidence(snapshot: RepositorySnapshot) -> list[dict]:
    paths = [PurePosixPath(file.path) for file in snapshot.files]

    evidence = [
        {
            "category": "repository",
            "metric": "analyzable_file_count",
            "value": len(paths),
        },
        {
            "category": "repository",
            "metric": "default_branch",
            "value": snapshot.default_branch,
        },
    ]

    evidence.extend(_documentation_evidence([
        PurePosixPath(file.path) for file in snapshot.files
        if file.content.strip() or file.path.lower() == "readme.md"
    ]))
    evidence.append({
        "category": "documentation",
        "metric": "root_readme_inspected",
        "value": any(path.as_posix().lower() == "readme.md" for path in paths),
    })
    evidence.extend(_dependency_evidence(paths))
    tests = _testing_evidence(paths)
    evidence.extend(tests)
    workflows = _ci_evidence(paths)
    evidence.extend(workflows)
    evidence.extend([
        {"category": "testing", "metric": "test_file_count", "value": len(tests)},
        {"category": "ci_cd", "metric": "configuration_count", "value": len(workflows)},
    ])
    evidence.append(_testing_setup(snapshot, {item["value"] for item in workflows}))
    evidence.extend(_container_evidence(paths))
    evidence.extend(_language_evidence(paths))

    return evidence


def _documentation_evidence(
    paths: list[PurePosixPath],
) -> list[dict]:
    """Detect documentation filenames case-insensitively."""
    names = {path.as_posix().lower() for path in paths}

    return [
        {
            "category": "documentation",
            "metric": "documentation_file",
            "value": filename,
        }
        for filename in sorted(DOCUMENTATION_FILES)
        if filename.lower() in names
    ]


def _readme_evidence(snapshot: RepositorySnapshot) -> list[dict]:
    """Extract bounded README markers without judging documentation quality."""
    readme = next(
        (
            file
            for file in snapshot.files
            if PurePosixPath(file.path).as_posix().lower() == "readme.md"
        ),
        None,
    )

    if readme is None:
        return []

    content = readme.content[:MAX_README_CHARS]
    lines = []
    fence = None
    for line in content.lower().splitlines():
        line = line.strip()
        if line.startswith(("```", "~~~")):
            if fence is None:
                fence = line[:3]
            elif line.startswith(fence):
                fence = None
        elif fence is None:
            lines.append(line)
    headings = set()
    # Match whole standalone labels, including decorated plain-text READMEs.
    labels = {
        re.sub(r"^[^\w]+", "", line).strip(" *:#_").replace(" & ", " and ")
        for line in lines
    }
    for i, line in enumerate(lines):
        atx = re.match(r"^#{1,6}\s+(.+)", line)
        if atx:
            title = atx.group(1)
        elif i and re.fullmatch(r"=+|-+", line) and lines[i - 1]:
            title = lines[i - 1]
        else:
            continue
        title = re.sub(r"^[^a-z0-9]+", "", title)
        title = re.sub(r"^\d+[.)]\s*", "", title)
        title = title.strip(" *:#_").replace(" & ", " and ")
        headings.add(title)
        if title in {"installation and usage", "setup and usage", "installation & usage"}:
            headings.update({"installation", "usage"})

    evidence = [
        {
            "category": "documentation",
            "metric": "readme_content_characters",
            "value": len(content),
        },
        {
            "category": "documentation",
            "metric": "readme_nonempty",
            "value": bool(content.strip()),
        },
        {
            "category": "documentation",
            "metric": "readme_has_heading",
            "value": bool(headings),
        },
    ]

    if labels & {"installation and usage", "setup and usage"}:
        labels.update({"installation", "usage"})
    for section, phrases in README_MARKERS.items():
        evidence.append(
            {
                "category": "documentation",
                "metric": "readme_section_marker",
                "value": {
                    "section": section,
                    "detected": any(
                        phrase in headings or phrase in labels for phrase in phrases
                    ),
                },
            }
        )

    return evidence


def _dependency_evidence(
    paths: list[PurePosixPath],
) -> list[dict]:
    names = {path.name.lower() for path in paths}

    return [
        {
            "category": "dependencies",
            "metric": "dependency_file",
            "value": filename.lower(),
        }
        for filename in sorted(DEPENDENCY_FILES)
        if filename.lower() in names
    ]


def _is_test_file(path: PurePosixPath) -> bool:
    """Recognize common Python, JavaScript, and TypeScript test patterns."""
    if path.suffix.lower() not in {
        ".py", ".mjs", ".cjs", ".js", ".jsx", ".ts", ".tsx", ".go", ".java", ".kt",
        ".rs", ".cpp", ".c", ".cs", ".php", ".rb", ".swift",
    }:
        return False
    if path.name.lower() in {"__init__.py", "conftest.py"}:
        return False
    if any(
        part.lower() in TEST_MARKERS
        for part in path.parts[:-1]
    ):
        return True

    filename = path.name.lower()

    return (
        filename.startswith("test_")
        or filename.endswith(("_test.py", "_test.go"))
        or filename.endswith(TEST_FILE_SUFFIXES)
    )


def _testing_evidence(
    paths: list[PurePosixPath],
) -> list[dict]:
    test_paths = [
        path.as_posix()
        for path in paths
        if _is_test_file(path)
    ]

    return [
        {
            "category": "testing",
            "metric": "test_file",
            "value": path,
        }
        for path in sorted(test_paths)
    ]


def _ci_evidence(
    paths: list[PurePosixPath],
) -> list[dict]:
    found = {
        path.as_posix()
        for path in paths
        if path.as_posix() in {".gitlab-ci.yml", ".circleci/config.yml"}
        or (
            path.parent == PurePosixPath(".github/workflows")
            and path.suffix in {".yaml", ".yml"}
        )
    }

    return [
        {
            "category": "ci_cd",
            "metric": "configuration_file",
            "value": path,
        }
        for path in sorted(found)
    ]


def _container_evidence(
    paths: list[PurePosixPath],
) -> list[dict]:
    names = {path.name.lower() for path in paths}

    return [
        {
            "category": "containerization",
            "metric": "configuration_file",
            "value": filename.lower(),
        }
        for filename in sorted(CONTAINER_FILES)
        if filename.lower() in names
    ]


def _language_evidence(
    paths: list[PurePosixPath],
) -> list[dict]:
    extensions: dict[str, int] = {}

    for path in paths:
        suffix = path.suffix.lower()

        if suffix:
            extensions[suffix] = extensions.get(suffix, 0) + 1

    return [
        {
            "category": "language",
            "metric": "file_extension_count",
            "value": {
                "extension": extension,
                "count": count,
            },
        }
        for extension, count in sorted(extensions.items())
    ]


_TEST_COMMAND = re.compile(
    r"^(?:python3? -m )?(?:pytest|unittest)\b|^(?:npm|pnpm|yarn) (?:run )?test\b"
    r"|^(?:npx )?(?:vitest|jest)\b|^node --test\b|^go test\b"
)


def _testing_setup(snapshot, workflows):
    configured = ci_command = test_script = False
    for file in snapshot.files:
        name = PurePosixPath(file.path).name.lower()
        content = file.content.strip()
        if name in {"pytest.ini", ".pytest.ini", "pyproject.toml", "setup.cfg", "tox.ini"}:
            configured |= bool(re.search(r"(?m)^\s*\[(?:tool\.pytest(?:\.ini_options)?|tool:pytest|pytest)\]", content))
        if re.fullmatch(r"(?:jest|vitest)\.config\.(?:[cm]?js|ts|json)", name) and content:
            configured = True
        if name == "package.json":
            try:
                data = json.loads(content)
            except (ValueError, RecursionError):
                continue
            scripts = data.get("scripts") if isinstance(data, dict) else None
            command = scripts.get("test") if isinstance(scripts, dict) else None
            if isinstance(command, str) and _TEST_COMMAND.match(command.strip()):
                test_script = True
        if file.path in workflows:
            for line in content.splitlines():
                command = re.sub(r"^(?:-\s+)?(?:run:\s*)?", "", line.strip())
                if _TEST_COMMAND.match(command):
                    ci_command = True

    return {"category": "testing", "metric": "test_setup", "value": {
        "config": configured, "package_script": test_script, "ci_command_marker": ci_command,
    }}


def _test_content_evidence(snapshot: RepositorySnapshot) -> list[dict]:
    count = sum(
        1 for file in snapshot.files
        if _is_test_file(PurePosixPath(file.path)) and file.content.strip()
    )
    return [{"category": "testing", "metric": "nonempty_test_file_count", "value": count}]


_LITERAL = re.compile(
    r"""(?i)^\s*(?:(?:export|const|let|var)\s+)?["']?(?:api[_-]?key|password|access_token|secret_key)["']?\s*[:=]\s*["']([a-z0-9_./+=-]{12,})["']"""
)


def _hygiene_evidence(snapshot):
    flagged = 0
    for file in snapshot.files:
        if file.path.lower().endswith((".md", ".txt")):
            continue
        for line in file.content.splitlines():
            match = _LITERAL.match(line)
            if match and not match[1].lower().startswith(("example", "placeholder", "your_", "dummy")):
                flagged += 1
                break
    return [{
        "category": "security", "metric": "static_hygiene",
        "value": {**getattr(snapshot, "hygiene", {}), "possible_literal_files": flagged},
    }]


CHECKS = {"hygiene": _hygiene_evidence, "python_metrics": python_evidence, "readme": _readme_evidence, "test_content": _test_content_evidence}


def plan_checks(evidence: list[dict]) -> list[str]:
    steps = ["hygiene"]
    if any(item["metric"] == "file_extension_count" and item["value"]["extension"] == ".py"
           for item in evidence):
        steps.append("python_metrics")
    if any(item["metric"] == "documentation_file" and item["value"] == "README.md"
           for item in evidence):
        steps.append("readme")
    if any(item["metric"] == "test_file" for item in evidence):
        steps.append("test_content")
    return steps
