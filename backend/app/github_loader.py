import base64
import binascii
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from time import monotonic
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from urllib.parse import quote, urlparse

import httpx

from backend.app.config import get_github_token


BLOB_WORKERS = 3
LOAD_SECONDS = 90
MAX_FILES = 200
MAX_FILE_SIZE = 100 * 1024
MAX_TOTAL_CONTENT_SIZE = 2 * 1024 * 1024

MAX_METADATA_RESPONSE_SIZE = 256 * 1024
MAX_TREE_RESPONSE_SIZE = 2 * 1024 * 1024
MAX_FILE_RESPONSE_SIZE = 256 * 1024

API_BASE_URL = "https://api.github.com"
API_HEADERS = {"Accept": "application/vnd.github+json"}

TEXT_EXTENSIONS = {
    ".py", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx",
    ".java", ".cpp", ".c", ".h", ".cs",
    ".go", ".rs", ".php", ".rb", ".swift", ".kt",
    ".html", ".css", ".scss",
    ".json", ".yaml", ".yml", ".toml", ".xml",
    ".md", ".txt", ".sql", ".sh",
}


@dataclass
class RepositoryFile:
    path: str
    size: int
    content: str


@dataclass
class RepositorySnapshot:
    owner: str
    repository: str
    default_branch: str
    files: list[RepositoryFile]
    skipped: dict[str, int] = field(default_factory=dict)
    hygiene: dict[str, bool] = field(default_factory=dict)


def get_bounded_response(
    url: str,
    *,
    max_response_size: int,
    timeout: int,
    client: httpx.Client | None = None,
) -> httpx.Response:
    """Fetch an HTTP response while enforcing a body-size limit."""
    if max_response_size <= 0:
        raise ValueError("Response-size limit must be positive")

    if not url.startswith(API_BASE_URL + "/"):
        raise ValueError("Expected a GitHub API URL")
    request_headers = API_HEADERS.copy()
    token = get_github_token()
    if token:
        request_headers["Authorization"] = f"Bearer {token}"

    stream = client.stream if client is not None else httpx.stream
    with stream(
        "GET",
        url,
        headers=request_headers,
        timeout=timeout,
        follow_redirects=False,
    ) as response:
        response.raise_for_status()

        content_length = response.headers.get("content-length")

        if content_length is not None:
            try:
                declared_size = int(content_length)
            except ValueError as exc:
                raise ValueError(
                    "Invalid HTTP Content-Length header"
                ) from exc

            if declared_size < 0 or declared_size > max_response_size:
                raise ValueError(
                    "GitHub response exceeds the permitted size limit"
                )

        body = bytearray()

        for chunk in response.iter_bytes():
            if len(body) + len(chunk) > max_response_size:
                raise ValueError(
                    "GitHub response exceeds the permitted size limit"
                )

            body.extend(chunk)

        status_code = response.status_code
        headers = response.headers.copy()
        request = response.request

    # The body contains decoded bytes. Remove headers describing the
    # original encoded or transferred response before rebuilding it.
    headers.pop("content-encoding", None)
    headers.pop("content-length", None)
    headers.pop("transfer-encoding", None)

    return httpx.Response(
        status_code=status_code,
        headers=headers,
        content=bytes(body),
        request=request,
    )


def parse_github_url(repository_url: str) -> tuple[str, str]:
    """Validate a public GitHub repository URL and return owner/repository."""
    if (not isinstance(repository_url, str) or not repository_url
            or any(c.isspace() or c in ";?#" or ord(c) < 32 for c in repository_url)):
        raise ValueError("URL must be a valid GitHub URL")

    try:
        parsed = urlparse(repository_url)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("URL must be a valid GitHub URL") from exc

    hostname = (parsed.hostname or "").lower()

    if (
        parsed.scheme not in {"http", "https"}
        or hostname not in {"github.com", "www.github.com"}
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        or parsed.query
        or parsed.fragment
        or parsed.netloc.lower() not in {"github.com", "www.github.com"}
    ):
        raise ValueError("URL must be a valid GitHub URL")

    parts = parsed.path.strip("/").split("/")

    if (
        len(parts) != 2
        or not all(parts)
        or "%" in parsed.path
        or "\\" in parsed.path
        or any(part in {".", ".."} for part in parts)
    ):
        raise ValueError("URL must point to a GitHub repository")

    owner, repository = parts

    if repository.endswith(".git"):
        repository = repository[:-4]

    valid_chars = set(
        "abcdefghijklmnopqrstuvwxyz"
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        "0123456789-_."
    )

    if (
        not owner
        or not repository
        or not set(owner) <= valid_chars
        or not set(repository) <= valid_chars
        or owner in {".", ".."}
        or repository in {".", ".."}
    ):
        raise ValueError("URL contains an invalid repository name")

    return owner, repository


def fetch_repository_metadata(
    owner: str, repository: str, *, client: httpx.Client | None = None,
) -> dict:
    """Fetch and validate repository metadata from GitHub."""
    url = f"{API_BASE_URL}/repos/{owner}/{repository}"

    try:
        response = get_bounded_response(
            url,
            max_response_size=MAX_METADATA_RESPONSE_SIZE,
            client=client,
            timeout=10,
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise ValueError("GitHub repository not found") from exc
        raise

    try:
        data = response.json()
    except ValueError as exc:
        raise ValueError(
            "Invalid repository metadata response from GitHub"
        ) from exc

    if not isinstance(data, dict):
        raise ValueError("Invalid repository metadata from GitHub")

    if data.get("private") is not False or data.get("visibility") != "public":
        raise ValueError("Only public GitHub repositories are supported")

    try:
        repository_owner = data["owner"]["login"]
        repository_name = data["name"]
        default_branch = data["default_branch"]
    except (KeyError, TypeError) as exc:
        raise ValueError(
            "Invalid repository metadata from GitHub"
        ) from exc

    if not all(
        isinstance(value, str) and value
        for value in (
            repository_owner,
            repository_name,
            default_branch,
        )
    ):
        raise ValueError("Invalid repository metadata from GitHub")

    return {
        "owner": repository_owner,
        "repository": repository_name,
        "default_branch": default_branch,
    }


def fetch_repository_tree(
    owner: str,
    repository: str,
    branch: str,
    *,
    client: httpx.Client | None = None,
) -> list[dict]:
    """Fetch the recursive Git tree while enforcing the file-count limit."""
    encoded_branch = quote(branch, safe="")
    url = (
        f"{API_BASE_URL}/repos/{owner}/{repository}"
        f"/git/trees/{encoded_branch}?recursive=1"
    )

    response = get_bounded_response(
        url,
        max_response_size=MAX_TREE_RESPONSE_SIZE,
        client=client,
        timeout=15,
    )

    try:
        data = response.json()
    except ValueError as exc:
        raise ValueError(
            "Invalid repository tree response from GitHub"
        ) from exc

    files = validate_tree(data)
    for item in files:
        if not re.fullmatch(r"[0-9a-f]{40}", str(item.get("sha", ""))):
            raise ValueError("Missing or invalid GitHub file revision")
    return files


def validate_tree(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid repository tree response from GitHub")

    if data.get("truncated"):
        raise ValueError("Repository tree is too large to analyze safely")

    tree = data.get("tree")

    if not isinstance(tree, list):
        raise ValueError("Invalid repository tree response from GitHub")

    files = [
        item
        for item in tree
        if isinstance(item, dict) and item.get("type") == "blob"
    ]

    if len(files) > MAX_FILES:
        raise ValueError(f"Repository exceeds the {MAX_FILES}-file limit")

    return files


def is_text_file(file_path: str) -> bool:
    """Return whether a path uses a supported text-file format."""
    path = PurePosixPath(file_path)

    if path.name.lower() in {"pytest.ini", ".pytest.ini", "tox.ini", "setup.cfg"}:
        return True
    if path.name in {"Dockerfile", "Makefile"}:
        return True

    return path.suffix.lower() in TEXT_EXTENSIONS


EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "node_modules", "dist", "build", "__pycache__",
    ".next", ".pytest_cache", "coverage",
}


def is_env_file(name: str) -> bool:
    return name == ".env" or name.startswith(".env.")


def hygiene_signals(tree: list[dict]) -> dict[str, bool]:
    """Inspect names in the bounded tree without opening excluded files."""
    paths = {
        f["path"].lower() for f in tree
        if isinstance(f.get("path"), str) and f.get("mode") != "120000"
    }
    names = {PurePosixPath(path).name for path in paths}
    return {
        "root_gitignore": ".gitignore" in paths,
        "security_policy": bool(paths & {"security.md", ".github/security.md", "docs/security.md"}),
        "dependency_lock": bool(names & {
            "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "requirements.lock",
            "poetry.lock", "uv.lock", "cargo.lock", "go.sum",
        }),
        "tracked_env": any(
            is_env_file(name) and name not in {".env.example", ".env.sample", ".env.template"}
            for name in names
        ),
    }


def skip_reason(file: dict) -> str | None:
    if not isinstance(file, dict) or not isinstance(file.get("path"), str):
        return "invalid"
    path = file["path"]
    size = file.get("size")
    if type(size) is not int or size < 0 or not path or "\\" in path:
        return "invalid"
    *dirs, name = path.lower().split("/")
    if any(part in {"", ".", ".."} for part in [*dirs, name]):
        return "invalid"
    if file.get("mode") == "120000":
        return "symlink"
    if EXCLUDED_DIRS.intersection(dirs) or name.endswith((".min.js", ".min.css")):
        return "generated"
    if is_env_file(name) or name in {"credentials.json", "secrets.json", "secrets.yaml", "secrets.yml"}:
        return "sensitive"
    if size > MAX_FILE_SIZE:
        return "oversized"
    if not is_text_file(path):
        return "unsupported"
    return None


def filter_analyzable_files(files: list[dict]) -> list[dict]:
    return [file for file in files if skip_reason(file) is None]


def fetch_file_content(
    owner: str,
    repository: str,
    file_path: str,
    revision: str | None = None,
    *,
    client: httpx.Client | None = None,
) -> str:
    """Fetch and strictly decode a bounded UTF-8 file from GitHub."""
    if not isinstance(file_path, str) or not file_path:
        raise ValueError("File path must not be empty")

    url = (
        f"{API_BASE_URL}/repos/{owner}/{repository}"
        + (f"/git/blobs/{revision}" if revision else f"/contents/{quote(file_path, safe='/')}")
    )

    response = get_bounded_response(
        url,
        max_response_size=MAX_FILE_RESPONSE_SIZE,
        client=client,
        timeout=10,
    )

    try:
        data = response.json()
    except ValueError as exc:
        raise ValueError(
            f"Invalid file content response: {file_path}"
        ) from exc

    if not isinstance(data, dict):
        raise ValueError(f"Invalid file content response: {file_path}")

    if revision and data.get("sha") != revision:
        raise ValueError("GitHub file revision mismatch")

    if data.get("encoding") != "base64":
        raise ValueError(f"Unsupported encoding: {file_path}")

    encoded_content = data.get("content")

    if not isinstance(encoded_content, str):
        raise ValueError(f"Invalid file content response: {file_path}")

    normalized_content = "".join(encoded_content.split())
    max_encoded_size = 4 * ((MAX_FILE_SIZE + 2) // 3)

    if len(normalized_content) > max_encoded_size:
        raise ValueError(
            f"File exceeds the {MAX_FILE_SIZE}-byte limit: {file_path}"
        )

    try:
        decoded = base64.b64decode(normalized_content, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(
            f"Invalid Base64 content: {file_path}"
        ) from exc

    if len(decoded) > MAX_FILE_SIZE:
        raise ValueError(
            f"File exceeds the {MAX_FILE_SIZE}-byte limit: {file_path}"
        )

    try:
        return decoded.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(
            f"File is not valid UTF-8: {file_path}"
        ) from exc


def build_repository_snapshot(repository_url: str) -> RepositorySnapshot:
    """Build a bounded snapshot containing analyzable repository files."""
    owner, repository = parse_github_url(repository_url)
    with httpx.Client(follow_redirects=False, limits=httpx.Limits(max_connections=BLOB_WORKERS)) as client:
        return _load_snapshot(owner, repository, client)


def _load_snapshot(owner: str, repository: str, client: httpx.Client) -> RepositorySnapshot:
    deadline = monotonic() + LOAD_SECONDS
    metadata = fetch_repository_metadata(owner, repository, client=client)

    tree = fetch_repository_tree(
        metadata["owner"],
        metadata["repository"],
        metadata["default_branch"],
        client=client,
    )

    skipped = Counter()
    files: list[RepositoryFile] = []
    total_content_size = 0

    # Keep results in tree order. Limit both workers and queued downloads.
    candidates = []
    for item in tree:
        reason = skip_reason(item)
        if reason:
            skipped[reason] += 1
        else:
            candidates.append(item)

    blobs = {}
    with ThreadPoolExecutor(max_workers=BLOB_WORKERS) as workers:
        cursor = 0
        while cursor < len(candidates):
            remaining = MAX_TOTAL_CONTENT_SIZE - total_content_size
            if remaining <= 0:
                skipped["budget"] += len(candidates) - cursor
                break
            if monotonic() >= deadline:
                raise httpx.ReadTimeout("GitHub loading budget exhausted")
            batch = []
            reserved = 0
            for item in candidates[cursor:cursor + BLOB_WORKERS]:
                if batch and reserved + item["size"] > remaining:
                    break
                reserved += item["size"]
                sha = item.get("sha")
                future = blobs.get(sha) if sha else None
                if future is None:
                    future = workers.submit(
                        fetch_file_content, metadata["owner"], metadata["repository"],
                        item["path"], sha, client=client,
                    )
                    if sha:
                        blobs[sha] = future
                batch.append((item, future))

            for item, future in batch:
                content = future.result()
                if monotonic() >= deadline:
                    raise httpx.ReadTimeout("GitHub loading budget exhausted")
                size = len(content.encode("utf-8"))
                total_content_size += size
                if total_content_size > MAX_TOTAL_CONTENT_SIZE:
                    raise ValueError("Repository exceeds the total content-size limit "
                                     f"of {MAX_TOTAL_CONTENT_SIZE} bytes")
                files.append(RepositoryFile(path=item["path"], size=size, content=content))
            cursor += len(batch)

    return RepositorySnapshot(
        owner=metadata["owner"],
        repository=metadata["repository"],
        default_branch=metadata["default_branch"],
        files=files,
        skipped=dict(skipped),
        hygiene=hygiene_signals(tree),
    )
